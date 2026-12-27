#!/usr/bin/env python3
"""Stress test of the four-rotor winged drone as drawn by winged/shared_build.py.

    P=/Applications/FreeCAD.app/Contents/Resources/bin/python
    $P winged/stress.py --self-test     known answers, a second solver (CalculiX) and hand checks
    $P winged/stress.py                 every load case, coarse and finer mesh

Writes winged/results/stress.json, stress.md and stress.svg. Loads and strengths: winged/stress.json.

The solver is cad/rev5/fea.py, used unchanged. The model builds itself from the drawing in winged/shared_build.py: carbon tubes are beams, every
other made part is meshed, parts glued together share one mesh, and every contact between parts becomes a joint. No part can be left out, and nothing holds the aircraft: each load is balanced by the weight of its own parts. Linear, small movements.
Outer wing skins are weight only, so the spar carries the outer wing alone. Unit loads are solved once; every case is a sum of them.
Axes: x forward, y left, z up, aircraft level. UP is straight up when it stands or hovers.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ProcessPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "cad" / "rev5")]
import fea  # noqa: E402
import numpy as np  # noqa: E402
import shared_build as sb  # noqa: E402

IN = json.loads((HERE / "stress.json").read_text())
cad, seven, V = sb.cad, sb.seven, fea.App.Vector
FACTOR = seven.limit("strength_safety_factor")
UP, LEVEL, LEFT = np.array(sb.UP), np.array(sb.LEVEL), np.array([0.0, 1.0, 0.0])
FACETS = 13             # half the drawing's; only the rounded nose of the wing differs, by a millimetre or two
SIZE = {"coarse": {"fitting": 5.0, "pod": 14.0, "wing": 22.0, "seat": 9.0}, "finer": {"fitting": 3.5, "pod": 10.0, "wing": 14.0, "seat": 6.0}}
BASIS = ["thrust front_left", "thrust front_right", "thrust rear_left", "thrust rear_right"] + [f"foot {f} {d}" for f in ("front_left", "front_right", "tail") for d in ("up", "ahead", "left")] + \
        ["lift", "tailplane up", "fin left", "parachute x", "parachute y", "parachute z", "left tip up", "right tip up"]
COLUMN = {n: i for i, n in enumerate(BASIS)}


def load(name):
    return IN["loads"][name]["value"]


def data(material, what):
    return IN["materials"][material][what]["value"]


def use(module):
    """Test the drawing made by another copy of shared_build.py."""
    global sb, cad, seven
    sb, cad, seven = module, module.cad, module.seven


def read_drawing():
    """Draw the aircraft in memory, balanced as shared_build.py's main() does, and hand over what the test needs.

    The wing's outline is drawn with half its usual facets, as each needs its own row of elements."""
    usual = seven.section.__defaults__
    seven.section.__defaults__ = (usual[0], FACETS)
    shift, front, kit = 0.0, -sb.rotor_reach(), seven.kit
    for _ in range(6):
        places = sb.build(shift, front)
        mass = seven.weigh()
        x = mass["balance_mm"][0]
        off = sb.along(sb.vec(*mass["balance_mm"]), sb.LEVEL) - sum(sb.along(h, sb.LEVEL) for h in sb.HUBS.values()) / 4
        if abs(x) < 0.5 and abs(off) < 0.5:
            break
        moved = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf")) or i["name"] in cad("equipment_places"))
        shift -= x * mass["total_kg"] / moved
        front += 2 * off / sb.LEVEL.x
    seven.section.__defaults__ = usual
    return {"parts": dict(kit.PARTS), "joints": [(a, b, kind) for a, b, kind, _ in kit.INTENDED], "mass": mass, "ground": places["ground"], "hubs": {k: list(v) for k, v in sb.HUBS.items()}, "places": places}


def property_of(material, what):
    """what: modulus_mpa, strength_mpa or density_kg_m3."""
    material = "aluminium" if material == seven.kit.ALU else material
    if not material.startswith("layup_"):
        return data(material, what)
    carbon, wall = (float(v) for v in material.split("_")[1:])
    if what == "density_kg_m3":
        return (data("layup", "laminate_density_kg_m3") * carbon + data("layup", "foam_density_kg_m3") * (wall - carbon) + 1000 * data("layup", "extra_kg_m2")) / wall
    return data("layup", "laminate_" + what) * carbon / wall


def off_axis(x, point, direction):
    d = x - np.asarray(point, float)
    direction = np.asarray(direction, float) / np.linalg.norm(direction)
    return np.linalg.norm(d - np.outer(d @ direction, direction), axis=1), d @ direction


KEPT = {}


def keep_factors():
    """In a worker: factorise each part once and use it for both passes."""
    make = fea.Factor

    def factor(part):
        if part.name not in KEPT:
            KEPT[part.name] = make(part)
        return KEPT[part.name]
    fea.Factor = factor


class Crew:
    """A few single workers. Each part always goes to the same one, the heaviest shared out first."""

    def __init__(self, count=4):
        self.workers = [ProcessPoolExecutor(1, initializer=keep_factors) for _ in range(count)]
        self.whose, self.load = {}, [0.0] * count

    def map(self, work, jobs):
        jobs = list(jobs)
        for part in sorted((j[0] for j in jobs), key=lambda p: -len(p.x)):
            if part.name not in self.whose:
                k = int(np.argmin(self.load))
                self.whose[part.name] = k
                self.load[k] += len(part.x) ** 1.5
        return [f.result() for f in [self.workers[self.whose[j[0].name]].submit(work, j) for j in jobs]]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for w in self.workers:
            w.shutdown()


class Mixed(fea.Part):
    """Parts glued together, meshed as one, each element with its own stiffness and weight."""

    def __init__(self, name, x, els, surface, of, names, modulus, density):
        super().__init__(name, x, els, max(modulus), 0.3, 1.0, surface=surface)
        self.of, self.names = of, names                        # which drawn part each element belongs to
        self.stiff, self.heavy, self.use = np.asarray(modulus)[of] / self.E, np.asarray(density)[of], None

    def points(self):
        by = {None: 1.0, "stiff": getattr(self, "stiff", 1.0), "heavy": getattr(self, "heavy", 1.0)}[getattr(self, "use", None)]
        return [(n, dn, w * by) for n, dn, w in super().points()]

    def stiffness(self):
        self.use = "stiff"
        k = super().stiffness()
        self.use = None
        return k

    def body_field(self, columns):
        self.use = "heavy"
        f = super().body_field(columns)
        self.use = None
        return f

    def mass(self):
        self.use = "heavy"
        kg = self.volume()
        self.use = None
        return kg

    def stress_in(self, u, part):
        """Nodes of one drawn part and their stresses for every column of u, averaged over its own elements only: (node, 6, column)."""
        mine = self.of == part
        els, d = self.els[mine], self.laws()[0] * self.stiff[mine][0]
        ue = u.reshape(len(self.x), 3, -1)[els].reshape(len(els), 30, -1)
        g = np.array([np.einsum("ij,ejk->eik", d, self.strain(dn[mine], n) @ ue, optimize=True) for n, dn, _ in self.points()])
        corner = np.tensordot(np.linalg.inv(fea.TET_L), g, 1)
        full = np.concatenate([corner, [(corner[i] + corner[j]) / 2 for i, j in fea.TET_EDGE]])
        nodes, back = np.unique(els, return_inverse=True)
        back = back.reshape(els.shape)
        gather = fea.sp.csr_matrix((np.ones(els.size), (back.T.ravel(), np.arange(els.size))), (len(nodes), els.size))
        flat = gather @ full.reshape(els.size, -1) / np.bincount(back.ravel())[:, None]
        return nodes, flat.reshape(len(nodes), 6, -1)


SOLO, WEIGHT_ONLY = 60.0, ("tailplane", "fin")          # largest patch, mm, that one joint spring may stand for; parts taken as stiff bodies
OUTER = ("rib_left", "rib_right", "wing_skin_left", "wing_skin_right", "servo_left", "servo_right")      # carried by the outer spars alone


def contact(a, b):
    """Points spread over the faces where two parts touch, with the area each stands for."""
    kit = sb.kit
    near = kit.corners_of(b) + np.array([[-kit.TOUCH], [kit.TOUCH]])
    faces = [g for g in b.Faces if kit.box_gap(kit.corners_of(g), kit.corners_of(a)) < kit.TOUCH]
    points, areas = [], []
    for f in a.Faces:
        if kit.box_gap(kit.corners_of(f), near):
            continue
        for g in faces:
            if kit.box_gap(kit.corners_of(f), kit.corners_of(g)) < kit.TOUCH and kit.same_surface(f, g):
                for c in f.common(g).Faces:
                    x, tri = c.tessellate(0.3)
                    todo = [np.array([list(x[i]) for i in t]) for t in tri]
                    while todo:
                        t = todo.pop()
                        side = [np.linalg.norm(t[i] - t[i - 1]) for i in range(3)]
                        i = int(np.argmax(side))
                        if side[i] > 6:                       # halve the longest side
                            m = (t[i] + t[i - 1]) / 2
                            todo += [np.array([t[i - 2], t[i - 1], m]), np.array([t[i - 2], m, t[i]])]
                        else:
                            points.append(t.mean(0))
                            areas.append(np.linalg.norm(np.cross(t[1] - t[0], t[2] - t[0])) / 2)
    return np.array(points), np.array(areas)


def patches(points, areas):
    """Split a large contact into patches of at most SOLO mm; slivers join their neighbour."""
    low = points.min(0)
    count = np.maximum(1, np.ceil(np.ptp(points, axis=0) / SOLO - 1e-6))
    step = np.maximum(np.ptp(points, axis=0) / count, 1e-6)
    cell = np.minimum((points - low) // step, count - 1).astype(int) @ [10000, 100, 1]
    keep = {c: areas[cell == c].sum() for c in np.unique(cell)}
    big = [c for c in keep if keep[c] > 0.3 * np.mean(list(keep.values()))]
    middle = np.array([np.average(points[cell == c], axis=0, weights=areas[cell == c]) for c in big])
    for c in set(keep) - set(big):
        cell[cell == c] = big[int(np.argmin(np.linalg.norm(middle - points[cell == c].mean(0), axis=1)))]
    return [cell == c for c in big]


class Frame:
    """The whole aircraft, built from the parts and contacts of the drawing. No list of fittings: whatever is drawn is tested."""

    def __init__(self, work, size, drawing=None):
        self.work, self.size, self.model = work, SIZE[size], fea.Model()
        self.draw = drawing or read_drawing()
        d = self.draw
        self.items = {i["name"]: i for i in d["mass"]["items"]}
        self.kg, self.centre, self.ground = d["mass"]["worst_case_kg"], np.array(d["mass"]["balance_mm"]), d["ground"]
        self.scale = self.kg / d["mass"]["total_kg"]
        self.shape = {n: p["shape"] for n, p in d["parts"].items()}
        self.material = {n: p["material"] for n, p in d["parts"].items()}
        self.at, self.points, self.glue, self.tubes, self.where = {}, [], [], {}, {}
        self.sort()
        self.outer_wing()
        self.make_joints()
        self.make_tubes()
        self.make_loads()
        for node, kg, p in self.points:
            for j in range(3):
                e = np.eye(3)[j]
                self.model.push(len(BASIS) + j, node, np.r_[-kg * e, 0, 0, 0], p)
                self.model.push(len(BASIS) + 3 + j, node, np.r_[-kg * np.cross(e, p / 1000), 0, 0, 0], p)
        self.model.support = [(self.at["spar_centre 0"], k) for k in range(6)]

    # -- what each part is

    def sort(self):
        self.outer = [n for n in self.shape if n.startswith(OUTER)]
        self.tube_names = [n for n, m in self.material.items() if m == "carbon_tube"]
        self.rigid = [n for n, m in self.material.items() if (m is None or n in WEIGHT_ONLY) and n not in self.outer]
        solid = [n for n in self.shape if n not in self.outer + self.tube_names + self.rigid]
        for n in self.rigid:
            self.at[n] = self.model.node(self.items[n]["at_mm"])
            self.weigh(self.at[n], n)
        self.axis = {}
        for n in self.tube_names:
            round_faces = [f.Surface for f in self.shape[n].Faces if f.Surface.TypeId == "Part::GeomCylinder"]
            big = max(round_faces, key=lambda s: s.Radius)
            way = np.array(big.Axis)
            inner = [s.Radius for s in round_faces if s.Radius < big.Radius - 0.4 and s.Axis.cross(big.Axis).Length < 1e-6 and (s.Center - big.Center).cross(big.Axis).Length < 1e-3]
            start = np.array(big.Center)
            along = [(np.array(v.Point) - start) @ way for v in self.shape[n].Vertexes]
            self.axis[n] = (start + way * min(along), way, max(along) - min(along), 2 * big.Radius, 2 * max(inner))
        # parts glued to one another become one mesh
        group = {n: n for n in solid}

        def top(n):
            while group[n] != n:
                n = group[n]
            return n
        for a, b, kind in self.draw["joints"]:
            if kind == "bonded" and a in group and b in group:
                group[top(a)] = top(b)
        together = {}
        for n in solid:
            together.setdefault(top(n), []).append(n)
        for names in together.values():
            part = self.mesh(names)
            for n in names:
                self.where[n] = part

    def mesh(self, names):
        shapes = [self.shape[n] for n in names]
        cloth = [n for n in names if self.material[n] in ("skin", "rib") or self.material[n].startswith("layup")]
        size = self.size["wing"] if "wing_skin_centre" in names else self.size["pod"] if cloth else self.size["seat"] if sum(s.Volume for s in shapes) > 150000 else self.size["fitting"]
        whole = shapes[0] if len(shapes) == 1 else fea.Occ.makeCompound(shapes[0].generalFuse(shapes[1:])[0].Solids)
        brep, msh = (self.work / f"{names[0]}.{k}" for k in ("brep", "msh"))
        whole.exportBrep(str(brep))
        x, els, surf = fea.gmsh(brep, msh, 3, size, 10)
        # which solid each element came from
        lines = msh.read_text().split("\n")
        i = lines.index("$Elements")
        tags = np.array([int(w[4]) for w in (l.split() for l in lines[i + 2:i + 2 + int(lines[i + 1])]) if w[1] == "11"])
        assert len(tags) == len(els)
        of = np.zeros(len(els), int)
        for tag in np.unique(tags):
            here = np.nonzero(tags == tag)[0]
            p = V(*x[els[here[len(here) // 2], :4]].mean(0))
            of[here] = next(k for k, s in enumerate(shapes) if s.isInside(p, 0.02, True))
        part = Mixed("+".join(names) if len(names) < 4 else names[0] + " and glued parts", x, els, surf, of, names, [property_of(self.material[n], "modulus_mpa") for n in names], [1.0] * len(names))
        size_of = np.array([sum(w[of == k].sum() for _, _, w in part.points()) for k in range(len(names))])
        part.heavy = (np.array([self.items[n]["kg"] for n in names]) * self.scale / size_of)[of]
        part.skin = np.unique(surf)
        part.finder = {k: (np.intersect1d(np.unique(els[of == k]), part.skin)) for k in range(len(names))}
        self.model.parts[part.name] = part
        return part

    def weigh(self, node, name, share=1.0, at=None):
        self.points.append((node, self.items[name]["kg"] * self.scale * share, np.array(self.items[name]["at_mm"] if at is None else at, float)))

    # -- joints

    def on_tube(self, name, spot):
        """Node of a tube at the given distance along it, to the nearest mm."""
        key = f"{name} {round(spot)}"
        if key not in self.at:
            start, way, long, *_ = self.axis[name]
            self.at[key] = self.model.node(start + way * min(max(spot, 0), long))
            self.spots.setdefault(name, {})[round(spot)] = self.at[key]
        return self.at[key]

    def hold(self, name, points, node):
        """Tie the surface of a meshed part around the given points to a node."""
        part = self.where[name]
        own = part.finder[part.names.index(name)]
        tree = fea.cKDTree(part.x[own])
        nodes = own[np.unique(tree.query(points)[1])]
        if len(nodes) < 6 or np.linalg.svd(part.x[nodes] - part.x[nodes].mean(0), compute_uv=False)[1] < 2:
            nodes = own[np.unique(np.r_[tree.query(points)[1], tree.query(points.mean(0), 10)[1]])]
        part.connect(nodes, points.mean(0), node)
        return part, len(part.rows) - 1

    def make_joints(self):
        self.spots = getattr(self, "spots", {})
        self.joined = []
        for a, b, kind in self.draw["joints"]:
            if a in self.outer or b in self.outer:
                continue
            same = a in self.where and b in self.where and self.where[a] is self.where[b]
            if same:
                continue
            points, areas = contact(self.shape[a], self.shape[b])
            assert len(points), f"{a} and {b} do not touch"
            stiff = a in self.rigid or b in self.rigid
            for k, pick in enumerate([np.ones(len(points), bool)] if stiff else patches(points, areas)):
                p, w = points[pick], areas[pick]
                middle = np.average(p, axis=0, weights=w)
                ends = []
                for n in (a, b):
                    if n in self.rigid:
                        ends.append(self.at[n])
                    elif n in self.axis:
                        start, way, *_ = self.axis[n]
                        ends.append(self.on_tube(n, (middle - start) @ way))
                    else:
                        ends.append(None)
                if ends == [None, None]:
                    ends[1] = self.model.node(middle)
                spring = ends[0] if ends[0] is not None else ends[1]
                if None in ends or (a in self.where and b in self.where):
                    held = [self.hold(n, p, spring) for n in (a, b) if n in self.where]
                    for part, row in held:
                        self.joined.append((a, b, kind, part.name, row, w.sum(), math.sqrt(np.average(((p - middle) ** 2).sum(1), weights=w)), middle))
                    if len(held) == 1 and None not in ends:
                        self.model.link(ends[0], ends[1], fea.FULL, np.eye(3), f"{a} - {b}")
                else:
                    self.model.link(ends[0], ends[1], fea.FULL, np.eye(3), f"{a} - {b}")
                    self.joined.append((a, b, kind, None, len(self.model.links) - 1, w.sum(), math.sqrt(np.average(((p - middle) ** 2).sum(1), weights=w)), middle))

    def outer_wing(self):
        """Lift and weight along the wing, all given to the spars."""
        self.spots = {}
        half, tip = seven.CENTRE, seven.SPAN / 2
        along = lambda n, y: (np.array([0, y, 0]) - self.axis[n][0])[1] * self.axis[n][1][1]  # noqa: E731
        self.on_tube("spar_centre", along("spar_centre", 0))
        self.at["spar_centre 0"] = self.on_tube("spar_centre", along("spar_centre", 0))
        lift = []
        ribs = sorted({round(abs(self.items[n]["at_mm"][1]), 1) for n in self.outer if n.startswith("rib")})
        edges = [half] + [(p + q) / 2 for p, q in zip(ribs, ribs[1:])] + [tip]
        for side, s in (("left", 1), ("right", -1)):
            tube = f"spar_{side}"
            for y, y0, y1 in zip(ribs, edges, edges[1:]):
                node = self.on_tube(tube, along(tube, s * y))
                self.weigh(node, f"wing_skin_{side}", (y1 - y0) / (tip - half), (self.items[f"wing_skin_{side}"]["at_mm"][0], s * (y0 + y1) / 2, seven.spar_z()))
                lift.append((node, s * (y0 + y1) / 2, y1 - y0))
                for n in self.outer:
                    if n.startswith(("rib", "servo")) and n.split("_")[1] == side and min(ribs, key=lambda q: abs(q - abs(self.items[n]["at_mm"][1]))) == y:
                        self.weigh(node, n)
            self.at[f"tip {side}"] = node
        cuts = [0.0, half / 5, 0.6 * half, half]
        for s in (1, -1):
            for y0, y1 in zip(cuts, cuts[1:]):
                y = s * (y0 + y1) / 2
                lift.append((self.on_tube("spar_centre", along("spar_centre", y)), y, y1 - y0))
        whole = np.array([math.sqrt(1 - (y / tip) ** 2) * w for _, y, w in lift])
        self.lift_at = [(node, share, y) for (node, y, _), share in zip(lift, whole / whole.sum())]

    def make_tubes(self):
        for n in self.tube_names:
            start, way, long, outside, inside = self.axis[n]
            for end in (0, long):
                self.on_tube(n, end)
            s = fea.tube_section(outside, inside, data("carbon_tube", "modulus_mpa"), data("carbon_tube", "shear_modulus_mpa"))
            spots = sorted(self.spots[n].items())
            self.tubes[n] = (len(self.model.beams), len(spots) - 1, s)
            for (_, i), (_, j) in zip(spots, spots[1:]):
                self.model.beam(i, j, s, n)
            x = [k for k, _ in spots]
            for q, (k, i) in enumerate(spots):
                share = ((x[q + 1] - k if q + 1 < len(x) else 0) + (k - x[q - 1] if q else 0)) / 2 / (x[-1] - x[0])
                self.weigh(i, n, share, start + way * k)

    def make_loads(self):
        push = lambda name, node, way, at: self.model.push(COLUMN[name], node, np.r_[way, 0, 0, 0], at)  # noqa: E731
        for n in ("front_left", "front_right", "rear_left", "rear_right"):
            push(f"thrust {n}", self.at[f"motor_{n}"], UP, np.array(self.draw["hubs"][n]))
        self.feet = {}
        for n in ("front_left", "front_right", "tail"):            # a leg may stand on several feet: they share its push equally
            stands = [p for p in self.shape if p.startswith(f"foot_{n}")]
            for foot in stands:
                part = self.where[foot]
                own = part.finder[part.names.index(foot)]
                low = own[part.x[own] @ UP < self.ground + 1.5]
                node = self.at[foot + " ground"] = self.model.node(part.x[low].mean(0))
                part.connect(low, self.model.x[node], node)
                self.feet.setdefault(f"foot {n}", []).append(node)
                for word, way in (("up", UP), ("ahead", LEVEL), ("left", LEFT)):
                    push(f"foot {n} {word}", node, way / len(stands), self.model.x[node])
        for node, share, y in self.lift_at:
            push("lift", node, np.array([0, 0, share]), (0.17 * seven.CHORD, y, seven.spar_z()))
        quarter = -1000 * sb.FLOWN["tail_arm_m"]
        push("tailplane up", self.at["tailplane"], np.array([0, 0, 1.0]), (quarter, 0, 0))
        push("fin left", self.at["fin"], LEFT, (quarter, 0, self.items["fin"]["at_mm"][2]))
        canister = np.array(self.items["parachute"]["at_mm"])
        bottom = canister - UP * (canister @ UP - min(np.array(v.Point) @ UP for v in self.shape["parachute"].Vertexes))
        for j, d in enumerate("xyz"):
            push(f"parachute {d}", self.at["parachute"], np.eye(3)[j], bottom)
        for side in ("left", "right"):
            push(f"{side} tip up", self.at[f"tip {side}"], np.array([0, 0, 1.0]), self.model.x[self.at[f"tip {side}"]])
        for i in self.draw["mass"]["items"]:                   # wires, bolts and glue have a weight but no part
            if i["name"] not in self.shape:
                self.weigh(self.at["spar_centre 0"], i["name"])

    # -- answers

    def solve(self):
        in_turn, fea.in_turn = fea.in_turn, lambda pool, work, jobs: pool.map(work, jobs)
        try:
            with Crew() as crew:
                self.model.solve(len(BASIS), crew)
        finally:
            fea.in_turn = in_turn
        self.stress = {}
        for n, p in self.model.parts.items():                  # sharp inside corners grow without limit as the mesh gets finer: read 2 mm away
            corner = p.inside_corners()
            far = np.ones(len(p.x), bool) if not len(corner) else fea.cKDTree(p.x[corner]).query(p.x)[0] > 2.0
            for k, name in enumerate(p.names):
                nodes, found = p.stress_in(self.model.u[n], k)
                self.stress[name] = (p.x[nodes][far[nodes]], found[far[nodes]])
        return self

    def moved(self, node, column):
        """How far a node moves against the average of all the weight, taken as a stiff body. mm per N."""
        q = self.model.q[:, column].reshape(-1, 6)
        rows, seen, w = [], [], []
        for n, kg, p in self.points:
            d = p - self.model.x[n]
            rows.append(np.hstack([np.eye(3), -fea.skew(p)]))
            seen.append(q[n, :3] + np.cross(q[n, 3:], d))
            w.append(np.full(3, math.sqrt(kg)))
        w = np.concatenate(w)
        body = np.linalg.lstsq(np.vstack(rows) * w[:, None], np.concatenate(seen) * w, rcond=None)[0]
        return q[node, :3] - (body[:3] + np.cross(body[3:], self.model.x[node]))

    def landing(self, shares, speed):
        """Case for a touchdown. shares: part of the upward push on each foot column, and sideways push with it. The frame is the only
        spring; the rotors are taken to carry the weight until the feet touch."""
        ways = {"up": UP, "ahead": LEVEL, "left": LEFT}
        c, total, give = np.zeros(len(BASIS)), np.zeros(6), 0.0
        feet = [(self.feet[k.rsplit(" ", 1)[0]], ways[k.rsplit(" ", 1)[1]], COLUMN[k], v) for k, v in shares.items()]
        for nodes, way, column, v in feet:
            c[column] = v
            for node in nodes:
                total += v / len(nodes) * np.r_[way, np.cross(self.model.x[node], way)]
                give += v / len(nodes) * way @ sum(u * self.moved(node, j) for _, _, j, u in feet)      # mm per N
        a = np.linalg.solve(self.model.inertia_matrix, -total)                                      # m/s2 and rad/s2 per N
        heavy = 1 / sum(v / len(nodes) * way @ (a[:3] + np.cross(a[3:], self.model.x[node] / 1000)) for nodes, way, _, v in feet for node in nodes)     # kg the push feels
        push = speed * math.sqrt(heavy / (give / 1000))
        return c * push, {"push_n": push, "g": push / (self.kg * 9.80665), "gives_mm": push * give, "clear_mm": self.clearance(c * push, feet)}

    def clearance(self, case, feet):
        """Smallest height over the ground, at the deepest point, of anything but legs and feet."""
        q = (self.model.q @ case).reshape(-1, 6)
        up = [(node, v / len(nodes)) for nodes, way, _, v in feet if way is UP for node in nodes]
        ground = sum(v * q[node, :3] @ UP for node, v in up) / sum(v for _, v in up)
        best = (1e9, None)
        for p in self.model.parts.values():
            u = self.model.u[p.name] @ case
            height = p.x @ UP - self.ground + u.reshape(-1, 3) @ UP - ground
            for k, name in enumerate(p.names):
                if not name.startswith(("leg", "foot")):
                    best = min(best, (float(height[p.finder[k]].min()), name))
        for name in self.rigid:
            if name.startswith("motor"):
                continue
            b, node = self.shape[name].BoundBox, self.at[name]
            for corner in ((x, y, z) for x in (b.XMin, b.XMax) for y in (b.YMin, b.YMax) for z in (b.ZMin, b.ZMax)):
                d = np.array(corner) - self.model.x[node]
                best = min(best, (float(np.array(corner) @ UP - self.ground + (q[node, :3] + np.cross(q[node, 3:], d)) @ UP - ground), name))
        for name, (first, count, tube) in self.tubes.items():
            if not name.startswith("leg"):
                for b in range(first, first + count):
                    for node in self.model.beams[b][:2]:
                        best = min(best, (float(self.model.x[node] @ UP - tube["r"] - self.ground + q[node, :3] @ UP - ground), name))
        return best[0]

    def cases(self):
        """Every load case as amounts of the unit loads, and what the landings came to."""
        w = self.kg * 9.80665
        centre = self.centre
        out, notes = {}, {}

        def add(name, amounts):
            out[name] = np.zeros(len(BASIS))
            for k, v in amounts.items():
                out[name][COLUMN[k]] = v
        quarter, tail = 0.17 * seven.CHORD - centre[0], -1000 * sb.FLOWN["tail_arm_m"] - centre[0]
        lift = load("pull_up_g") * w / (1 - quarter / tail)                                          # wing and tailplane share it so that nothing turns
        add("hard pull-up in cruise", {"lift": lift, "tailplane up": load("pull_up_g") * w - lift})
        cold = seven.kit.rev5.density_kg_m3(0, seven.limit("temperature_min_c")) / sb.ROTOR.bench
        full = sb.ROTOR.rows[-1][0] / 1000 * 9.80665 * cold
        motors = [b for b in BASIS if b.startswith("thrust")]
        add("full thrust", {n: full for n in motors})
        add("full thrust, one motor stopped", {n: full for n in motors[1:]})
        q = 0.5 * 1.2 * load("tail_speed_m_s") ** 2 * load("tail_lift_coefficient")
        add("tailplane at full deflection", {"lift": w, "tailplane up": -q * sb.FLOWN["tailplane_m2"]})
        add("fin at full deflection", {"lift": w, "fin left": q * sb.FLOWN["fin_m2"]})
        ahead = {n: (np.mean([self.model.x[k] for k in self.feet[f"foot {n}"]], 0) - centre) @ LEVEL for n in ("front_left", "tail")}
        back = ahead["front_left"] / (ahead["front_left"] - ahead["tail"])                           # the tail foot's share when nothing turns
        level = {"foot front_left up": (1 - back) / 2, "foot front_right up": (1 - back) / 2, "foot tail up": back}
        one = {"foot front_left up": 1.0, "foot front_left left": load("side_share")}
        for name, shares, speed in (("normal landing", level, "landing_m_s"), ("hard landing on all legs", level, "hard_landing_m_s"), ("hard landing on one front leg", one, "hard_landing_m_s")):
            out[name], notes[name] = self.landing(shares, load(speed))
        a, n = math.radians(load("parachute_angle_deg")), load("parachute_opening_n")
        pull = n * (math.cos(a) * UP - math.sin(a) * LEVEL)
        add("parachute opening", {f"parachute {d}": pull[j] for j, d in enumerate("xyz")})
        add("parachute landing", {k: v * load("parachute_landing_g") * w for k, v in level.items()})
        add("lifted by the wing tips", {f"{s} tip up": load("handling_factor") * w / 2 for s in ("left", "right")})
        return out, notes

    def held_in_crash(self):
        """The battery, the payload and all that carries them, up to the wing: what must hold when the legs have broken."""
        beside = {}
        for a, b, _ in self.draw["joints"]:
            beside.setdefault(a, []).append(b)
            beside.setdefault(b, []).append(a)
        found, todo = set(), ["battery_1", "payload"]
        while todo:
            n = todo.pop()
            if n not in found and not n.startswith(("wing", "rib_", "spar", "boom", "leg", "foot", "tail", "fin")):
                found.add(n)
                todo += beside.get(n, [])
        return found

    def check(self):
        """Reserve of every part in every case: strength over 1.5 x stress. Below 1 fails."""
        cases, notes = self.cases()
        rows, crash = [], self.held_in_crash()

        def add(part, case, kind, stress, strength, place):
            if case == "parachute landing" and part not in crash:
                return                                         # the legs and what holds them may break
            rows.append({"part": part, "case": case, "kind": kind, "stress_mpa": float(stress), "strength_mpa": strength, "reserve": float(strength / (FACTOR * max(stress, 1e-9))), "at_mm": [round(float(v)) for v in place]})
        for name, (x, s) in self.stress.items():
            strength = property_of(self.material[name], "strength_mpa")
            for case, c in cases.items():
                size = fea.von_mises(s @ c)
                i = int(np.argmax(size))
                add(name, case, "stress", size[i], strength, x[i])
        for name, (first, count, s) in self.tubes.items():
            ends = [(self.model.beam_forces(b), self.model.beams[b][:2]) for b in range(first, first + count)]
            for case, c in cases.items():
                worst = {"bending": (0, ends[0][1][0]), "twist": (0, ends[0][1][0])}
                for f, nodes in ends:
                    for e in (0, 1):
                        n, v1, v2, t, m1, m2 = f[e] @ c
                        for kind, v in (("bending", abs(n) / s["A"] + math.hypot(m1, m2) * s["r"] / s["I"]), ("twist", abs(t) * s["r"] / (2 * s["I"]) + 2 * math.hypot(v1, v2) / s["A"])):
                            if v > worst[kind][0]:
                                worst[kind] = (v, nodes[e])
                add(name, case, "bending", worst["bending"][0], data("carbon_tube", "strength_mpa"), self.model.x[worst["bending"][1]])
                add(name, case, "twist", worst["twist"][0], data("carbon_tube", "shear_strength_mpa"), self.model.x[worst["twist"][1]])
        for a, b, kind, part, row, area, reach, place in self.joined:
            if kind == "bonded":
                f = self.force(part, row)
                axis = self.axis[a][1] if a in self.axis else self.axis[b][1] if b in self.axis else None      # a glued tube twists out; bending is carried by pressure on its sides
                for case, c in cases.items():
                    v = f @ c
                    turn = abs(v[3:] @ axis) if axis is not None else np.linalg.norm(v[3:])
                    add(a if a in self.where else b, case, "glue", np.linalg.norm(v[:3]) / area + turn / (area * max(reach, 1)), data("glue", "strength_mpa"), place)
        return rows, cases, notes

    def force(self, part, row):
        """Force and moment in a joint, for the unit loads."""
        return self.model.force[part][row] if part else self.model.link_force(row)

    def joints(self, cases):
        """Largest force and moment each joint must carry, with the safety factor."""
        out = {}
        for a, b, kind, part, row, *_ in self.joined:
            f = self.force(part, row)
            q = out.setdefault((a, b), {"a": a, "b": b, "type": kind, "force_n": 0.0, "moment_nm": 0.0, "force_case": "", "moment_case": ""})
            for case, c in cases.items():
                if case != "parachute landing":
                    v = f @ c * FACTOR
                    for what, size in (("force", np.linalg.norm(v[:3])), ("moment", np.linalg.norm(v[3:]) / 1000)):
                        key = what + ("_n" if what == "force" else "_nm")
                        if size > q[key]:
                            q[key], q[what + "_case"] = float(size), case
        return list(out.values())

    def vibration(self):
        """Natural frequencies of the free aircraft, Hz, and which place moves most."""
        from scipy.linalg import eigh
        m = self.model
        n = 6 * len(m.x)
        k, mass = np.zeros((n, n)), np.zeros((n, n))
        for i, j, s, _ in m.beams:
            d = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
            k[np.ix_(d, d)] += fea.beam_stiffness(m.x[i], m.x[j], s)
        for i, j, kl, t, _ in m.links:
            b = np.hstack([-t @ fea.offset(m.x[j] - m.x[i]), t])
            d = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
            k[np.ix_(d, d)] += b.T @ (kl[:, None] * b)
        lumps = list(self.points)
        for p in m.parts.values():
            h = np.zeros((6 * len(p.rows), n))
            for r, ((_, at, turn, _), i) in enumerate(zip(p.rows, p.nodes_of)):
                h[6 * r:6 * r + 6, 6 * i:6 * i + 6] = turn @ fea.offset(at - m.x[i])
                lumps.append((i, p.mass() / len(p.rows), p.x.mean(0)))
            k += h.T @ m.reduced[p.name][0] @ h
        for i, kg, at in lumps:
            o = fea.offset(np.asarray(at) - m.x[i])[:3]
            mass[6 * i:6 * i + 6, 6 * i:6 * i + 6] += o.T @ o * kg / 1000                                  # tonnes, so that N, mm and s agree
        mass += np.diag(np.tile([1e-9] * 3 + [1e-6] * 3, len(m.x)))
        w, shape = eigh((k + k.T) / 2, mass, subset_by_value=[-1.0, (2 * math.pi * 60) ** 2])
        names, out = {v: q for q, v in self.at.items()}, []
        for v, x in zip(w, shape.T):
            hz = math.sqrt(max(v, 0)) / (2 * math.pi)
            if hz > 2.5:                                       # slower ones are the whole aircraft floating off, plus rounding
                move = np.linalg.norm(x.reshape(-1, 6)[:, :3], axis=1)
                motors = max(move[self.at[q]] for q in self.at if q.startswith("motor_"))
                out.append({"hz": hz, "moves_most": names.get(int(np.argmax(move)), "a joint near " + min(names.values(), key=lambda q: np.linalg.norm(m.x[self.at[q]] - m.x[int(np.argmax(move))]))), "motors_share": float(motors / move.max())})
        return out


def rpm():
    """Rotor speeds in cruise and hover, turns a second, over cautious to optimistic inputs."""
    runs = [sb.FLOWN] + [sb.shared_rotors.again(sb.FLOWN, c) for c in ("cautious", "optimistic")]
    return {k: (min(r[f"{k}_rpm"] for r in runs) / 60, max(r[f"{k}_rpm"] for r in runs) / 60) for k in ("cruise", "hover")}


def self_test():
    with tempfile.TemporaryDirectory() as folder:
        assert all(r["pass"] for r in fea.validate(Path(folder)))
        f = Frame(Path(folder), "coarse").solve()
        kg = -f.model.inertia_matrix[2, 2]
        print(f"weight in the model {kg:.3f} kg, drawing {f.kg:.3f} kg")
        assert math.isclose(kg, f.kg, rel_tol=1e-3)
        cases, _ = f.cases()
        left = np.abs(f.model.reactions @ np.array(list(cases.values())).T).max(1)
        print(f"left over on the support: {left[:3].max():.2g} N and {left[3:].max():.2g} N mm")
        assert left[:3].max() < 0.5 and left[3:].max() < 100
        # Rear part of the boom at full thrust, by hand: thrust less what motor, mount and tube need to speed up, times the arm.
        c = cases["full thrust"]
        a = 4 * c[0] * UP / kg
        first, count, tube = f.tubes["boom_left"]
        c_rear = f.items["saddle_left_rear"]["at_mm"][0]
        b = min(range(first, first + count), key=lambda i: abs(f.model.x[f.model.beams[i][1]][0] - c_rear))
        end = 1 if f.model.x[f.model.beams[b][1]][0] > f.model.x[f.model.beams[b][0]][0] else 0
        root = f.model.x[f.model.beams[b][end]]
        hand = np.cross(np.array(f.draw["hubs"]["rear_left"]) - root, c[0] * UP)
        for name in ("motor_rear_left", "mount_rear_left"):
            hand -= np.cross(np.array(f.items[name]["at_mm"]) - root, f.items[name]["kg"] * f.scale * a)
        got = np.linalg.norm(f.model.beam_forces(b)[end][4:] @ c)
        print(f"boom at the rear saddle, full thrust: {got / 1000:.1f} N m here, {abs(hand[1]) / 1000:.1f} by hand")
        assert math.isclose(got, abs(hand[1]), rel_tol=0.08)
        # Wing at the joint in the pull-up: lift outside it, less the weight it carries.
        c = cases["hard pull-up in cruise"]
        y0, g = seven.CENTRE, load("pull_up_g") * 9.80665
        hand = sum(c[COLUMN["lift"]] * share * (y - y0) for n, share, y in f.lift_at if y > y0)
        hand -= sum(m * g * (p[1] - y0) for n, m, p in f.points if p[1] > y0)
        first, count, _ = f.tubes["spar_left"]
        got = max(np.linalg.norm(f.model.beam_forces(i)[e][4:] @ c) for i in range(first, first + count) for e in (0, 1) if abs(abs(f.model.x[f.model.beams[i][e]][1]) - y0) < 30)
        print(f"wing joint in the pull-up: {got / 1000:.1f} N m here, {hand / 1000:.1f} by hand")
        assert math.isclose(got, hand, rel_tol=0.08)
    print("self-test passed")
    return f


FLIGHT = ("hard pull-up in cruise", "full thrust", "full thrust, one motor stopped", "tailplane at full deflection", "fin at full deflection")
LABELS = {"wing_skin_centre": "wing centre, skin", "rib_centre": "wing centre, ribs", "saddle_middle": "saddles, tail tube", "saddle_parachute": "parachute seat", "saddle": "saddles, booms", "tail_saddle": "saddle, tail",
          "mount": "motor mounts", "leg_clamp": "leg clamps", "leg": "legs", "foot": "feet", "boom": "booms", "backbone": "tail tube", "spar_centre": "wing spar, centre", "spar": "wing spar, outer", "pod_hanger": "pod hangers", "pod": "pod shell"}


def kind_of(part):
    """Like parts under one name: from the list, or else the part's name without its side or number."""
    known = [k for k in sorted(LABELS, key=len, reverse=True) if part.startswith(k)]
    return LABELS[known[0]] if known else " ".join(w for w in part.split("_") if w not in ("left", "right", "front", "rear") and not w.isdigit())


def lowest(rows, key):
    out = {}
    for r in rows:
        k = key(r)
        if k not in out or r["reserve"] < out[k]["reserve"]:
            out[k] = r
    return out


def report(fine, coarse, f, notes, cases, modes, unknowns):
    worst, before = lowest(fine, lambda r: kind_of(r["part"])), lowest(coarse, lambda r: kind_of(r["part"]))
    flying = lowest([r for r in fine if r["case"] in FLIGHT], lambda r: kind_of(r["part"]))
    by_case = lowest(fine, lambda r: r["case"])
    order = sorted(worst, key=lambda k: worst[k]["reserve"])
    table = lowest(fine, lambda r: (kind_of(r["part"]), r["case"]))
    unsettled = [k for k in order if not 0.75 < worst[k]["reserve"] / before[k]["reserve"] < 1.33]
    weak = [k for k in order if worst[k]["reserve"] < 1]
    turns = rpm()
    shake = [m for m in modes if m["motors_share"] > 0.2 and any(lo / 1.15 <= m["hz"] <= hi * 1.15 for lo, hi in turns.values())]
    joints = f.joints(cases)
    data = {"inputs": {p: sb.kit.sha256(p) for p in ("winged/stress.json", "winged/stress.py", "winged/shared_build.py", "winged/shared_design.json", "winged/design.json", "winged/requirements.json", "cad/rev5/fea.py")},
            "score": worst[order[0]]["reserve"], "weak_kinds": len(weak), "kinds": len(order), "worst_by_kind": worst, "worst_by_kind_coarse_mesh": {k: v["reserve"] for k, v in before.items()}, "reserve_by_kind_and_case": {k: {c: table[k, c]["reserve"] for c in cases if (k, c) in table} for k in order}, "not_settled_between_meshes": unsettled, "worst_in_flight": flying, "worst_by_case": by_case,
            "landings": notes, "natural_frequencies": modes, "rotor_turns_a_second": turns, "close_to_rotor_speed": shake, "joints": joints, "unknowns": unknowns}
    folder = HERE / "results"
    (folder / "stress.json").write_text(json.dumps(tidy(data), indent=1) + "\n")
    out = ["# Stress test of the four-rotor winged drone as drawn", "", "Generated by `winged/stress.py`; do not edit. Nothing in the design was changed. Calculated only; nothing has been tested by hand or in the air.", "",
           f"**Reserve = strength / ({FACTOR:g} x stress). Below 1 fails.** {len(weak)} of {len(order)} kinds of part fall below 1 somewhere. The lowest is the {order[0]}, at {worst[order[0]]['reserve']:.2f}.", "",
           "| Part | Lowest reserve | In | Stress and strength, MPa | Lowest in flight | Coarser mesh |", "|---|---:|---|---:|---:|---:|"]
    for k in order:
        r = worst[k]
        b = "**" if r["reserve"] < 1 else ""
        out.append(f"| {k} | {b}{r['reserve']:.2f}{b} | {r['case']}, {r['kind']} | {r['stress_mpa']:.0f} of {r['strength_mpa']:.0f} | {flying[k]['reserve']:.2f} | {before[k]['reserve']:.2f} |")
    out += ["", "## By load case", "", "| Case | Weakest part | Reserve | Kinds of part below 1 |", "|---|---|---:|---:|"]
    for c in cases:
        r = by_case[c]
        out.append(f"| {c} | {kind_of(r['part'])} | {r['reserve']:.2f} | {len({kind_of(q['part']) for q in fine if q['case'] == c and q['reserve'] < 1})} |")
    short = {"hard pull-up in cruise": "pull-up", "full thrust": "thrust", "full thrust, one motor stopped": "motor stopped", "tailplane at full deflection": "tailplane", "fin at full deflection": "fin", "normal landing": "normal landing", "hard landing on all legs": "hard landing",
             "hard landing on one front leg": "one leg", "parachute opening": "parachute opens", "parachute landing": "parachute lands", "lifted by the wing tips": "lifted"}
    out += ["", "## Every part in every case", "", "| Part | " + " | ".join(short[c] for c in cases) + " |", "|---|" + "---:|" * len(cases)]
    for k in order:
        cells = [table[k, c]["reserve"] if (k, c) in table else None for c in cases]
        out.append(f"| {k} | " + " | ".join("" if v is None else f"**{v:.2f}**" if v < 1 else "over 10" if v > 10 else f"{v:.1f}" for v in cells) + " |")
    if unsettled:
        out += ["", f"Not settled: the figure for {' and '.join(unsettled)} changes by more than a third between the two meshes, so take it as weak, not as a number."]
    out += ["", "In the parachute landing only the pod, its hangers and the tube and saddles that hold them are judged; the legs may break.", "", "## Landing", "", "The frame is the only spring: the legs have no give of their own.", "", "| Landing | Push on the legs, N | Deceleration, g | Frame gives, mm | Lowest part clears the ground by, mm |", "|---|---:|---:|---:|---:|"]
    out += [f"| {k} | {v['push_n']:.0f} | {v['g']:.1f} | {v['gives_mm']:.0f} | {v['clear_mm']:.0f} |" for k, v in notes.items()]
    out += ["", "## Vibration", "", f"Rotors turn {turns['cruise'][0]:.0f} to {turns['cruise'][1]:.0f} times a second in cruise and {turns['hover'][0]:.0f} to {turns['hover'][1]:.0f} in hover. Natural frequencies within 15% of that in which the motors move:", ""]
    out += [f"- {m['hz']:.1f} Hz: {m['moves_most']} moves most, the motors {100 * m['motors_share']:.0f}% as much" for m in shake] or ["- none"]
    out += ["", "All of them below 60 Hz, with how far the motors move against the place that moves most: " + ", ".join(f"{m['hz']:.1f} ({100 * m['motors_share']:.0f}%)" for m in modes) + "."]
    low = [m for m in modes if m["hz"] < 10]
    out += ["", f"The slowest are {', '.join(format(m['hz'], '.1f') for m in low[:5])} Hz. The autopilot's own corrections act at up to about 2 Hz.", "", "## What the joints must carry", "", "The drawing shows clamps and seats but no bolts yet. Largest force and moment each must carry, with the safety factor, leaving out the parachute landing:", "", "| Joint | Force, N | In | Moment, N m | In |", "|---|---:|---|---:|---|"]
    best = {}
    for j in joints:
        q = best.setdefault((kind_of(j["a"]), kind_of(j["b"])), dict(j))
        for w, case in (("force_n", "force_case"), ("moment_nm", "moment_case")):
            if j[w] > q[w]:
                q[w], q[case] = j[w], j[case]
    out += [f"| {a} to {b} | {q['force_n']:.0f} | {q['force_case']} | {q['moment_nm']:.0f} | {q['moment_case']} |" for (a, b), q in sorted(best.items(), key=lambda x: -x[1]["force_n"]) if q["force_n"] > 100 or q["moment_nm"] > 10]
    out += ["", "![Reserves](stress.svg)", "", "## What this rests on", "",
            "- **Printed parts, skins, ribs and glue use assumed strengths** (`winged/stress.json` marks each). Tubes use the 450 MPa of the sizing. A real figure could move these reserves by a third or more.",
            "- Skins and ribs are cloth over foam, treated as an even material with the carbon spread through the thickness. That is fair for pulling and shearing in their own plane, and pessimistic for bending across it: by hand, up to about 3 times. The pod shell bends across its wall at the hangers, so its true reserves may be up to 3 times higher; those below 0.3 would still fail.",
            "- The outer wing's skin is counted as weight only. The middle of the wing, skin and ribs, is modelled in full.",
            "- Linear: a reserve of 0.1 means redesign, not how it breaks. Stresses within 2 mm of sharp inside corners are left out.",
            "- Not checked: crushing of the 1 mm tube walls under clamps, bolts, buckling of skins, fatigue, propellers.",
            "- A landing is taken as one push at the feet with the rotors carrying the weight until then."]
    page = "\n".join(out) + "\n"
    (folder / "stress.md").write_text(page)
    print(page)
    chart(order, worst, flying, folder / "stress.svg")


def tidy(x):
    if isinstance(x, dict):
        return {k: tidy(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [tidy(v) for v in x]
    return float(f"{x:.5g}") if isinstance(x, (float, np.floating)) else int(x) if isinstance(x, np.integer) else x


def chart(order, worst, flying, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams["svg.hashsalt"] = "stress"
    fig, a = plt.subplots(figsize=(9, 5.6))
    y = np.arange(len(order))[::-1]
    low, fly = ([min(max(r[k]["reserve"], 0.03), 30) for k in order] for r in (worst, flying))
    a.hlines(y, low, fly, color="#cbd5e1", lw=2, zorder=1)
    a.scatter(low, y, color=["#dc2626" if v < 1 else "#2563eb" for v in low], s=55, zorder=3)
    a.scatter(fly, y, facecolor="white", edgecolor="#0f172a", s=45, zorder=2)
    a.axvline(1, color="black", lw=1, ls="--")
    a.set(xscale="log", yticks=y, yticklabels=order, xlabel="reserve: strength over 1.5 x stress (log scale)", title="Weakest point of each kind of part. Filled: any case. Open: in flight only")
    a.set_xticks([0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20], ["0.05", "0.1", "0.2", "0.5", "1", "2", "5", "10", "20"])
    a.minorticks_off()
    a.spines[["top", "right"]].set_visible(False)
    a.text(0.97, len(order) - 0.35, "fails ", ha="right", va="center")
    fig.tight_layout()
    fig.savefig(path, metadata={"Date": None})


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--self-test", action="store_true")
    say = ask.parse_args()
    began = time.time()
    f = self_test()
    coarse, _, _ = f.check()
    print(f"coarse mesh done, {time.time() - began:.0f} s", flush=True)
    if say.self_test:
        return
    drawing = f.draw
    del f
    with tempfile.TemporaryDirectory() as folder:
        f = Frame(Path(folder), "finer", drawing).solve()
    fine, cases, notes = f.check()
    report(fine, coarse, f, notes, cases, f.vibration(), f.model.unknowns)
    print(f"{time.time() - began:.0f} s")


if __name__ == "__main__":
    main()
