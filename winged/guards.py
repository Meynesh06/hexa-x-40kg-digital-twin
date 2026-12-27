#!/usr/bin/env python3
"""Guards against drawings that score well but could not be built, bought or used in the field.

    /Applications/FreeCAD.app/Contents/Resources/bin/python winged/guards.py --self-test

check(parts, joints, mass, landings) returns rows of (what, result, needed, passes). mm and kg. Strength, balance and overlaps are
checked elsewhere. A guard that cannot read its evidence fails. The limits belong to the owner: change them here only on his word.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)
import Part  # noqa: E402

import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

# name: (value, "sourced" or "proposed", reason or source)
LIMITS = {
    "tube_sizes_mm": ([(5, 3), (6, 4), (7, 5), (8, 6), (10, 9), (10, 8), (12, 11), (12, 10), (14, 12), (15, 12), (16, 14), (18, 16), (18, 15), (20, 18), (20, 17), (22, 20),
                       (25, 23), (25, 22), (30, 27), (35, 32), (40, 37), (50, 47), (60, 57)],
                      "sourced", "Outside and inside. Each has its own product page at easycomposites.co.uk (woven-finish and roll-wrapped metric), read 2026-12-27. Other shops may sell more; add one only with its page"),
    "tube_length_mm": (2000, "sourced", "Longest length on the same pages"),
    "printed_box_mm": ((375, 370, 274), "sourced", "Largest PA12 part, materialise.com/en/industrial/3d-printing-materials/pa12-mjf"),
    "wall_printed_mm": (1.5, "proposed", "The same page allows 1.0 for any part; half as much again for parts that carry load"),
    "wall_aluminium_mm": (1.5, "proposed", "Thinner walls shake and bend under the cutter"),
    "wall_carbon_tube_mm": (1.0, "proposed", "Thinner tubes are sold, but dent in a clamp or in the field"),
    "wall_cloth_mm": (2.0, "proposed", "Cloth both sides of the thinnest practical foam, about 1.5"),
    "flat_mm": ((1.0, 10.0), "proposed", "Carbon plate and glass strip are bought flat, in about these thicknesses"),
    "thin_patch_mm2": (25, "proposed", "Smaller thin spots are sharp edges, not walls"),
    "thin_patch_cloth": (0.05, "proposed", "Share of a cloth part's surface: the back edges of wing and tail taper to a point"),
    "layup_cloth_mm": ((0.2, 2.0), "proposed", "One light cloth each side, up to about four heavy ones each side"),
    "layup_total_mm": ((2.0, 12.0), "proposed", "Thicker foam does not follow the wing's curve"),
    "layup_foam_mm": (1.0, "proposed", "Thinnest foam sheet that can be handled"),
    "drawn_as_named": (0.10, "proposed", "Largest difference between the drawn thickness and the thickness in the material's name"),
    "clear_normal_mm": (30, "proposed", "Asked for with this file: stones and stubble under the payload"),
    "clear_hard_mm": (10, "proposed", "Asked for with this file: nothing but legs may be hit"),
    "bond_mm2": (200, "proposed", "Holds about 1 kN at the 8 MPa of winged/stress.json with its factor of 1.5; less is also hard to glue well"),
    "clamp_turns_thin": (1.0, "proposed", "Clamp length over tube diameter, counted as if all round, for walls under 1.5: the wall is crushed locally"),
    "clamp_turns": (0.5, "proposed", "The same for walls of 1.5 and more"),
    "clamp_mm2": (200, "proposed", "Clamps on anything but a tube; as for glue"),
    "bolted_mm2": (100, "proposed", "The bearing face of two M4 washers"),
    "density_kg_m3": ({"carbon_tube": (1450, 1650), "carbon_plate": (1450, 1650), "aluminium": (2650, 2850), "printed": (950, 1150), "glass_strip": (1750, 2100), "skin": (280, 420), "rib": (180, 420)},
                      "proposed", "Handbook values, a few per cent either way. Skin and rib: cloth, glue and foam worked out by hand"),
    "undrawn_share": (0.04, "proposed", "Wires, bolts and glue are not drawn. Less than this share of the total weight means they were left out"),
    "different_parts": (30, "proposed", "About 25 today and 5 to spare. Each one more is another mould or program, and another spare to carry"),
    "legs": (3, "proposed", "Fewer cannot stand"),
}
NEEDED = ["wing_skin_centre", "spar_centre", "spar_left", "spar_right", "boom_left", "boom_right", "tailplane", "fin", "payload", "battery_1", "parachute",
          "motor_front_left", "motor_front_right", "motor_rear_left", "motor_rear_right"]
JOINTS = {"bonded", "bolted", "clamped", "screwed", "strapped", "slides in and is pinned", "pressed together", "quarter-turn, no tool", "two pins, no tool"}
CLOTH = {"skin": 2.5, "rib": 5.0}                       # total thickness, mm
ALU = ("aluminium", "al6061_t651_plate")                # the second is kit.ALU
TOUCH = 0.1                                             # mm, as in cad/rev5/build.py
PAYLOAD_KG = json.loads((Path(__file__).resolve().parent / "requirements.json").read_text())["payload_mass_kg"]["value"]


def lim(name):
    return LIMITS[name][0]


def layup(material):
    """(cloth, total) in mm from layup_C_W, or None."""
    m = re.fullmatch(r"layup_(\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)", material or "")
    return (float(m[1]), float(m[2])) if m else None


def kind(material):
    return "aluminium" if material in ALU else "layup" if layup(material) else material


def made(parts):
    return {n: p for n, p in parts.items() if not p["bought"] and n != "payload"}


def is_leg(name):
    return name.startswith(("leg", "foot"))


def row(what, faults, fine, needed):
    return what, "; ".join(faults[:6]) + (f"; and {len(faults) - 6} more" if len(faults) > 6 else "") if faults else fine, needed, not faults


def groups(names, links):
    """Sets of names that hang together."""
    left, out = set(names), []
    while left:
        group, grown = {left.pop()}, True
        while grown:
            more = {y for a, b in links for x, y in ((a, b), (b, a)) if x in group and y in left}
            group, left, grown = group | more, left - more, bool(more)
        out.append(group)
    return out


# ---------------------------------------------------------------- measuring shapes

def thicknesses(shape, step=5.0, most=2500):
    """Rays go straight into the solid from points spread evenly over its surface, each to the first face it meets.
    Returns (thickness per point, whether the face met is within 45 degrees of parallel, mm2 per point). Holes and hollows count as faces."""
    points, triangles = shape.tessellate(0.03)
    p = np.array([tuple(q) for q in points])
    a, b, c = (p[np.array(triangles)[:, i]] for i in range(3))
    normal = np.cross(b - a, c - a)
    area = np.linalg.norm(normal, axis=1) / 2
    keep = area > 1e-9
    a, b, c, normal, area = a[keep], b[keep], c[keep], normal[keep] / (2 * area[keep, None]), area[keep]
    if np.einsum("ij,ij->i", a, normal * area[:, None]).sum() < 0:          # make the normals point outwards
        normal = -normal
    each = max(step, area.sum() / most)
    count = max(int(area.sum() / each), 50)
    each = area.sum() / count
    pick = np.minimum(np.searchsorted(np.cumsum(area), (np.arange(count) + 0.5) * each), len(area) - 1)
    u, v = np.sqrt((np.arange(count) * 0.754877666 + 0.5) % 1), (np.arange(count) * 0.569840291 + 0.5) % 1       # fixed, evenly spread
    start = a[pick] + (u * (1 - v))[:, None] * (b - a)[pick] + (u * v)[:, None] * (c - a)[pick]
    way = -normal[pick]
    deep, facing = np.full(count, np.inf), np.zeros(count, bool)
    e1, e2 = b - a, c - a
    for i in range(0, count, 200):
        o, d = start[i:i + 200, None], way[i:i + 200, None]
        h = np.cross(d, e2)
        det = (e1 * h).sum(2)
        with np.errstate(all="ignore"):
            s = o - a
            x = (s * h).sum(2) / det
            q = np.cross(s, e1)
            y, t = (d * q).sum(2) / det, (e2 * q).sum(2) / det
            hit = (np.abs(det) > 1e-12) & (x >= -1e-7) & (y >= -1e-7) & (x + y <= 1 + 1e-7) & (t > 1e-3)
        t = np.where(hit, t, np.inf)
        first = t.argmin(1)
        deep[i:i + 200] = t[np.arange(len(t)), first]
        facing[i:i + 200] = (way[i:i + 200] * normal[first]).sum(1) > 0.7
    return deep, facing & np.isfinite(deep), each


def wall(measured, patch):
    """Thinnest wall: the thickness that more than `patch` mm2 of surface is at or under."""
    deep, facing, each = measured
    if np.isfinite(deep).mean() < 0.98:
        raise ValueError("the surface is not closed")
    thin = np.sort(deep[facing])
    return float(thin[min(int(patch / each), len(thin) - 1)])


def tube_size(shape):
    """(outside, inside, length) of a plain round tube, small cross holes allowed; ValueError for anything else."""
    faces = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
    if not faces:
        raise ValueError("not a round tube")
    big = max(faces, key=lambda f: f.Surface.Radius).Surface
    radii = sorted({round(f.Surface.Radius, 2) for f in faces if f.Surface.Axis.cross(big.Axis).Length < 1e-4 and (f.Surface.Center - big.Center).cross(big.Axis).Length < 0.01})
    if len(radii) != 2:
        raise ValueError(f"{len(radii)} round faces on its axis instead of 2")
    along = [v.Point.dot(big.Axis) for v in shape.Vertexes]
    long, (inner, outer) = max(along) - min(along), radii
    if abs(shape.Volume / (math.pi * (outer ** 2 - inner ** 2) * long) - 1) > 0.05:
        raise ValueError("more than 5% of the tube is cut away or added")
    return 2 * outer, 2 * inner, long


def flat_thickness(shape):
    """Thickness of a flat sheet: volume over its largest flat face; ValueError if there is no equal face that far behind it."""
    planes = [f for f in shape.Faces if f.Surface.TypeId == "Part::GeomPlane"]
    top = max(planes, key=lambda f: f.Area, default=None)
    if top is None:
        raise ValueError("not flat")
    t, n = shape.Volume / top.Area, top.Surface.Axis
    for f in planes:
        if f.Surface.Axis.cross(n).Length < 1e-4 and abs(abs((f.Surface.Position - top.Surface.Position).dot(n)) - t) < 0.1 * t and f.Area > 0.9 * top.Area:
            return t
    raise ValueError("not a flat sheet of one thickness")


# ---------------------------------------------------------------- guards: each returns one row

def known_materials(parts):
    bad, (c0, c1), (w0, w1) = [], lim("layup_cloth_mm"), lim("layup_total_mm")
    for n, p in made(parts).items():
        m = layup(p["material"])
        if not m and kind(p["material"]) not in lim("density_kg_m3"):
            bad.append(f"{n}: {p['material']} is not known")
        elif m and not (c0 <= m[0] <= c1 and w0 <= m[1] <= w1 and m[1] - m[0] >= lim("layup_foam_mm") - 1e-9):
            bad.append(f"{n}: {m[0]:g} mm of cloth in a {m[1]:g} mm wall cannot be made")
    return row("materials", bad, "all known", f"a listed material; cloth {c0:g} to {c1:g} mm in all, wall {w0:g} to {w1:g}, foam at least {lim('layup_foam_mm'):g}")


def whole_pieces(parts):
    bad = []
    for n, p in made(parts).items():
        s = p["shape"]
        if len(s.Solids) != 1 or not s.isValid() or not s.Volume > 0:
            bad.append(f"{n} is {len(s.Solids)} solids or damaged")
        elif len(s.Solids[0].Shells) > 1 and kind(p["material"]) not in ("skin", "rib", "layup"):
            bad.append(f"{n} has a sealed hollow inside")
    return row("every made part is one piece, without a hollow no tool can reach", bad, "all", "one solid; sealed hollows only in cloth over foam")


def walls(parts):
    bad, seen, least = [], {}, {"printed": lim("wall_printed_mm"), "aluminium": lim("wall_aluminium_mm"), "carbon_tube": lim("wall_carbon_tube_mm")}
    lowest = {}
    for n, p in made(parts).items():
        s, k = p["shape"], kind(p["material"])
        try:
            if k == "carbon_tube":
                a, b, _ = tube_size(s)
                t, need = (a - b) / 2, least[k]
            elif k in ("carbon_plate", "glass_strip"):
                t, need = flat_thickness(s), lim("flat_mm")[0]
                if t > lim("flat_mm")[1] + 0.01:
                    bad.append(f"{n} {t:.1f} thick, not sold")
                measured = wall(thicknesses(s), lim("thin_patch_mm2"))     # a hole close to an edge
                t = min(t, measured)
            else:
                key = (k, p["material"], round(s.Volume, 1), round(s.Area, 1))     # copies are measured once
                if key not in seen:
                    m = thicknesses(s)
                    seen[key] = wall(m, lim("thin_patch_cloth") * s.Area if k not in least else lim("thin_patch_mm2")), float(np.median(m[0]))
                t, usual = seen[key]
                need = least.get(k, lim("wall_cloth_mm"))
                said = CLOTH.get(k) or (layup(p["material"]) or (0, 0))[1]
                if said and abs(usual - said) > lim("drawn_as_named") * said:
                    bad.append(f"{n} is drawn {usual:.1f} thick but its material is {said:g}")
        except ValueError as e:
            bad.append(f"{n}: {e}")
            continue
        lowest[k] = min(lowest.get(k, 1e9), t)
        if not t >= need - 0.01:
            bad.append(f"{n} {t:.2f}, needs {need:g}")
    return row("thinnest wall, mm", bad, ", ".join(f"{k} {t:.2f}" for k, t in lowest.items()),
               f"printed {least['printed']:g}, aluminium {least['aluminium']:g}, tube {least['carbon_tube']:g}, cloth over foam {lim('wall_cloth_mm'):g} and as its material says, flat plate and strip {lim('flat_mm')[0]:g} to {lim('flat_mm')[1]:g}")


def stock_sizes(parts):
    bad, used = [], set()
    for n, p in made(parts).items():
        k = kind(p["material"])
        if k == "carbon_tube":
            try:
                a, b, long = tube_size(p["shape"])
            except ValueError as e:
                bad.append(f"{n}: {e}")
                continue
            used.add(f"{a:g}/{b:g}")
            if not any(abs(a - x) < 0.02 and abs(b - y) < 0.02 for x, y in lim("tube_sizes_mm")):
                bad.append(f"{n} {a:g}/{b:g} not on the list")
            if long > lim("tube_length_mm") + 0.1:
                bad.append(f"{n} {long:.0f} long")
        elif k == "printed":
            b = p["shape"].BoundBox
            if any(x > y + 0.1 for x, y in zip(sorted((b.XLength, b.YLength, b.ZLength), reverse=True), lim("printed_box_mm"))):
                bad.append(f"{n} {b.XLength:.0f} x {b.YLength:.0f} x {b.ZLength:.0f} does not fit the printer")
    return row("tubes are sold in this size, printed parts fit the printer", bad, "tubes " + ", ".join(sorted(used)),
               "outside/inside " + ", ".join(f"{a}/{b}" for a, b in lim("tube_sizes_mm")) + f"; up to {lim('tube_length_mm')} long; print up to " + " x ".join(map(str, lim("printed_box_mm"))))


def landing(landings):
    bad, said = [], []
    for case, name in (("normal landing", "clear_normal_mm"), ("hard landing on all legs", "clear_hard_mm")):
        clear = landings.get(case, {}).get("clear_mm")
        if not isinstance(clear, (int, float)) or not math.isfinite(clear):
            bad.append(f"{case}: no result")
        else:
            (said if clear >= lim(name) else bad).append(f"{case} {clear:.0f}")
    return row("lowest part over the ground while landing, legs aside, mm", bad, ", ".join(said), f"normal {lim('clear_normal_mm')}, hard {lim('clear_hard_mm')}")


def joint_areas(parts, joints):
    bad = [] if joints else ["no joints given"]
    for j in joints:
        a, b, area, what = j["a"], j["b"], j["contact_area_mm2"], j["type"]
        name = f"{a} to {b}"
        if what not in JOINTS or a not in parts or b not in parts:
            bad.append(f"{name}: unknown joint or part ({what})")
            continue
        need = {"bonded": lim("bond_mm2"), "bolted": lim("bolted_mm2"), "clamped": lim("clamp_mm2")}.get(what, 0)
        if what == "clamped":
            for p in (parts[a], parts[b]):
                if p["material"] == "carbon_tube":
                    try:
                        size, inner, _ = tube_size(p["shape"])
                    except ValueError:
                        bad.append(f"{name}: tube not readable")
                        continue
                    need = max(need, math.pi * size ** 2 * lim("clamp_turns_thin" if size - inner < 2.99 else "clamp_turns"))
        if not (area >= need - 0.01 and area > 0):                 # areas come rounded to 0.001
            bad.append(f"{name}, {what}, {area:.0f} mm2, needs {need:.0f}")
    return row("joints are large enough", bad, f"all {len(joints)}", f"glue {lim('bond_mm2')} mm2, bolts {lim('bolted_mm2')}, clamps as long as {lim('clamp_turns_thin'):g} tube diameter ({lim('clamp_turns'):g} for walls of 1.5 and more)")


def legs_come_off(parts, joints):
    names = [n for n in parts if is_leg(n)]
    sets = groups(names, [(j["a"], j["b"]) for j in joints])
    bad = [] if len(sets) >= lim("legs") else [f"only {len(sets)} legs"]
    for g in sorted(sets, key=min):
        out = [j for j in joints if (j["a"] in g) != (j["b"] in g)]
        glued = [j for j in out if j["type"] == "bonded"]
        if not any(n.startswith("foot") for n in g):
            bad.append(f"{min(g)} has no foot, so it is not a leg")
        if not out or glued:
            bad.append(f"{min(g)} is " + (f"glued to {', '.join(j['b'] if j['a'] in g else j['a'] for j in glued)}" if out else "joined to nothing"))
    return row("legs come off without cutting glue", bad, f"all {len(sets)}", f"at least {lim('legs')} legs, each with a foot, and no glue between leg and aircraft")


def frame_alone(parts, joints):
    """Bought boxes must not hold the frame together, or a bracket could be passed off as bought and escape every check."""
    names = set(made(parts))
    sets = sorted(groups(names, [(j["a"], j["b"]) for j in joints if j["gap_mm"] <= TOUCH and j["contact_area_mm2"] > 0]), key=lambda g: (len(g), min(g)))
    bad = [f"{min(g)} hangs on bought parts or nothing" for g in sets[:-1]] + [f"{n} is bought but marked as frame" for n, p in parts.items() if p["bought"] and p["structural"]]
    bad += [f"{n} is marked as not frame" for n in names if not parts[n]["structural"]]
    return row("the made parts hold together without the bought ones", bad, "yes", "yes, and every made part counted as frame")


def weights(parts, mass):
    bad, items = [], {}
    for i in mass["items"]:
        if i["name"] in items:
            bad.append(f"{i['name']} weighed twice")
        items[i["name"]] = i
        if not (i["kg"] > 0 and i["tolerance_kg"] >= 0):
            bad.append(f"{i['name']} weighs {i['kg']} with a tolerance of {i['tolerance_kg']}")
    bad += [f"{n} not weighed" for n in parts if n not in items]
    for n, p in made(parts).items():
        c = layup(p["material"])
        # cloth 1500, foam 60 to 110 kg/m3, glue up to 0.25 kg/m2
        low, high = ((1500 * c[0] + 60 * (c[1] - c[0])) / c[1], (1600 * c[0] + 110 * (c[1] - c[0]) + 250) / c[1]) if c else lim("density_kg_m3").get(kind(p["material"]), (math.inf, 0))
        if n in items and p["shape"].Volume > 0 and not low <= (d := items[n]["kg"] / p["shape"].Volume * 1e9) <= high:
            bad.append(f"{n} {d:.0f} kg/m3, {p['material']} is {low:.0f} to {high:.0f}")
    total, extra = sum(i["kg"] for i in mass["items"]), sum(i["kg"] for i in mass["items"] if i["name"] not in parts)
    worst = total + sum(i["tolerance_kg"] for i in mass["items"])
    if not (abs(total - mass["total_kg"]) < 0.01 and abs(worst - mass["worst_case_kg"]) < 0.01):
        bad.append(f"the list adds up to {total:.2f} and {worst:.2f} kg, not {mass['total_kg']:.2f} and {mass['worst_case_kg']:.2f}")
    if not extra >= lim("undrawn_share") * total:
        bad.append(f"only {extra:.2f} kg for wires, bolts and glue")
    if "payload" in items and not items["payload"]["kg"] >= PAYLOAD_KG:
        bad.append(f"payload {items['payload']['kg']:g} kg")
    return row("weights fit volumes and materials", bad, f"all, {extra:.2f} kg not drawn", f"usual density of each material; every part weighed; payload {PAYLOAD_KG:g} kg; wires, bolts and glue at least {lim('undrawn_share'):.0%}")


def nothing_missing(parts):
    bad = [n for n in NEEDED if n not in parts or not parts[n]["shape"].Volume > 0]
    return row("needed parts are there", [f"{n} missing" for n in bad], f"all {len(NEEDED)}", ", ".join(NEEDED))


def different_parts(parts):
    # the same material, volume and surface to 0.1% is one part; left and right mirror images count once
    kinds = []
    for n, p in made(parts).items():
        s = p["shape"]
        if not any(m == p["material"] and abs(v - s.Volume) <= 1e-3 * v and abs(a - s.Area) <= 1e-3 * a for m, v, a in kinds):
            kinds.append((p["material"], s.Volume, s.Area))
    ok = 0 < len(kinds) <= lim("different_parts")
    return "different made parts", str(len(kinds)), f"at most {lim('different_parts')}", ok


def check(parts, joints, mass, landings):
    rows = []
    for guard, given in ((known_materials, (parts,)), (whole_pieces, (parts,)), (walls, (parts,)), (stock_sizes, (parts,)), (landing, (landings,)), (joint_areas, (parts, joints)),
                         (legs_come_off, (parts, joints)), (frame_alone, (parts, joints)), (weights, (parts, mass)), (nothing_missing, (parts,)), (different_parts, (parts,))):
        try:
            rows.append(guard(*given))
        except Exception as e:                          # evidence that cannot be read is never a pass
            rows.append((guard.__name__.replace("_", " "), f"could not be checked: {type(e).__name__}: {e}", "readable evidence", False))
    return rows


# ---------------------------------------------------------------- self-test

def self_test():
    V = FreeCAD.Vector

    def cube(a, b, c):
        return Part.makeBox(a, b, c)

    def tube(a, b, long):
        return Part.makeCylinder(a / 2, long).cut(Part.makeCylinder(b / 2, long))

    def hole(shape, x, y, r):
        return shape.cut(Part.makeCylinder(r, 99, V(x, y, -9)))

    def part(shape, material=None, bought=None):
        return {"shape": shape, "material": material, "bought": bought, "structural": material is not None, "role": "test"}
    dense = {"carbon_tube": 1530, "printed": 1010, "aluminium": 2700, "al6061_t651_plate": 2700, "carbon_plate": 1520, "glass_strip": 1900, "skin": 328, "rib": 300, "layup_0.6_4": 330}

    def good():
        parts = {n: part(cube(50, 50, 50), None, "motor") for n in NEEDED if n.startswith(("motor", "battery", "parachute"))}
        parts["payload"] = part(cube(90, 90, 90))
        for n in NEEDED:
            if n.startswith(("spar", "boom")):
                parts[n] = part(tube(30, 27, 900), "carbon_tube")
            elif n not in parts:
                parts[n] = part(cube(300, 200, 2.5), "skin")
        parts.update({"bracket": part(hole(cube(60, 40, 6), 20, 20, 5), "al6061_t651_plate"), "plate": part(cube(90, 60, 2), "carbon_plate"), "strip": part(cube(300, 30, 4), "glass_strip"), "shelf": part(cube(200, 90, 4), "layup_0.6_4")})
        joints = [("bracket", n, "bolted") for n in parts if n != "bracket"]
        for i in range(3):
            parts.update({f"leg_{i}": part(tube(20, 17, 300), "carbon_tube"), f"foot_{i}": part(cube(30, 30, 8), "printed")})
            joints += [(f"leg_{i}", f"foot_{i}", "bonded"), (f"leg_{i}", "bracket", "clamped")]
        joints = [{"a": a, "b": b, "type": t, "contact_area_mm2": 1500.0, "gap_mm": 0.0} for a, b, t in joints]
        return parts, joints, None, {"normal landing": {"clear_mm": 30.0, "push_n": 1, "g": 1}, "hard landing on all legs": {"clear_mm": 10.0, "push_n": 1, "g": 1}}

    def weigh(parts):
        items = [{"name": n, "kg": 3.0 if n == "payload" else 1.0 if p["bought"] else p["shape"].Volume * dense.get(p["material"], 1000) * 1e-9, "tolerance_kg": 0.0} for n, p in parts.items()]
        items.append({"name": "wires", "kg": 1.0, "tolerance_kg": 0.1})
        total = sum(i["kg"] for i in items)
        return {"items": items, "total_kg": total, "worst_case_kg": total + 0.1}

    def shape(name, s, material):
        return lambda p, j, m, l: p.update({name: part(s, material)})

    def joint(a, b, **new):
        return lambda p, j, m, l: next(x for x in j if {x["a"], x["b"]} == {a, b}).update(new)

    def item(name, **new):
        return lambda p, j, m, l: next(x for x in m["items"] if x["name"] == name).update(new)
    sealed = cube(40, 40, 40).cut(Part.makeBox(20, 20, 20, V(10, 10, 10)))
    bads = [
        (known_materials, "unknown material", shape("plate", cube(90, 60, 2), "titanium")),
        (known_materials, "no material", shape("plate", cube(90, 60, 2), None)),
        (known_materials, "3 mm of cloth", shape("shelf", cube(200, 90, 5), "layup_3_5")),
        (known_materials, "no room for foam", shape("shelf", cube(200, 90, 2), "layup_1.5_2")),
        (whole_pieces, "sealed hollow", shape("bracket", sealed, "aluminium")),
        (whole_pieces, "two loose lumps", shape("bracket", Part.makeCompound([cube(9, 9, 9), Part.makeBox(9, 9, 9, V(50, 0, 0))]), "aluminium")),
        (walls, "1 mm printed wall", shape("bracket", cube(40, 40, 1), "printed")),
        (walls, "hole 0.8 mm from the edge", shape("bracket", hole(cube(60, 40, 6), 20, 5.8, 5), "aluminium")),
        (walls, "0.5 mm tube", shape("boom_left", tube(12, 11, 900), "carbon_tube")),
        (walls, "1 mm skin", shape("fin", cube(300, 200, 1), "skin")),
        (walls, "4 mm lay-up drawn 8 mm thick", shape("shelf", cube(200, 90, 8), "layup_0.6_4")),
        (walls, "carbon plate that is not flat", shape("plate", cube(90, 60, 2).fuse(cube(2, 60, 50)).removeSplitter(), "carbon_plate")),
        (walls, "25 mm glass strip", shape("strip", cube(300, 30, 25), "glass_strip")),
        (stock_sizes, "31/27 tube", shape("boom_left", tube(31, 27, 900), "carbon_tube")),
        (stock_sizes, "2.5 m tube", shape("boom_left", tube(30, 27, 2500), "carbon_tube")),
        (stock_sizes, "tube thickened in the middle", shape("boom_left", tube(30, 27, 900).fuse(tube(34, 30, 100)).removeSplitter(), "carbon_tube")),
        (stock_sizes, "500 mm print", shape("bracket", cube(500, 40, 6), "printed")),
        (landing, "29 mm in a normal landing", lambda p, j, m, l: l["normal landing"].update(clear_mm=29.0)),
        (landing, "touches in a hard landing", lambda p, j, m, l: l["hard landing on all legs"].update(clear_mm=-5.0)),
        (landing, "hard landing missing", lambda p, j, m, l: l.pop("hard landing on all legs")),
        (landing, "not a number", lambda p, j, m, l: l["normal landing"].update(clear_mm=float("nan"))),
        (joint_areas, "90 mm2 of glue", joint("leg_0", "foot_0", contact_area_mm2=90.0)),
        (joint_areas, "5 mm clamp on a tube", joint("leg_0", "bracket", contact_area_mm2=314.0)),
        (joint_areas, "invented joint", joint("leg_0", "bracket", type="welded")),
        (legs_come_off, "glued leg", joint("leg_0", "bracket", type="bonded")),
        (legs_come_off, "beam called a leg", shape("leg_beam", tube(20, 17, 300), "carbon_tube")),
        (legs_come_off, "two legs", lambda p, j, m, l: [p.pop(n) for n in ("leg_0", "foot_0")] and j.__setitem__(slice(None), [x for x in j if x["a"] != "leg_0"])),
        (frame_alone, "bracket passed off as bought", lambda p, j, m, l: p["bracket"].update(material=None, bought="motor", structural=False)),
        (weights, "weightless plate", item("plate", kg=0.001)),
        (weights, "part left off the list", lambda p, j, m, l: m["items"].remove(next(i for i in m["items"] if i["name"] == "plate"))),
        (weights, "total too low", lambda p, j, m, l: m.update(total_kg=m["total_kg"] - 1)),
        (weights, "2 kg payload", item("payload", kg=2.0)),
        (weights, "wires forgotten", lambda p, j, m, l: item("wires", kg=0.1)(p, j, m, l)),
        (nothing_missing, "no parachute", lambda p, j, m, l: p.pop("parachute")),
        (different_parts, "25 more different parts", lambda p, j, m, l: p.update({f"block_{i}": part(cube(20 + i, 20, 20), "printed") for i in range(25)})),
    ]
    order = [known_materials, whole_pieces, walls, stock_sizes, landing, joint_areas, legs_come_off, frame_alone, weights, nothing_missing, different_parts]
    p, j, _, l = good()
    rows = check(p, j, weigh(p), l)
    wrong = [f"the good example fails: {r[0]}: {r[1]}" for r in rows if not r[3]]
    print("good example:", "passes all" if not wrong else "FAILS", len(rows), "guards")
    for guard, what, spoil in bads:
        p, j, _, l = good()
        m = weigh(p)
        spoil(p, j, m, l)
        r = check(p, j, m, l)[order.index(guard)]
        caught = not r[3] and "could not be checked" not in r[1]
        print("caught" if caught else "MISSED", "|", what, "|", r[0], "|", r[1])
        wrong += [] if caught else [what]
    wrong += [f"no bad example for {g.__name__}" for g in order if g not in [b[0] for b in bads]]
    empty = check({}, [], {}, {})
    if any(r[3] for r in empty if r[0] in ("needed parts are there", "joints are large enough", "different made parts")) or not any("could not" in r[1] for r in empty):
        wrong.append("missing evidence passes")
    # measured against walls known by hand: 3 mm round post wall, 2 mm between a hole and a face
    for s, true in ((tube(28, 22, 60), 3.0), (hole(cube(60, 40, 6), 20, 7, 5), 2.0)):
        got = wall(thicknesses(s), lim("thin_patch_mm2"))
        print(f"wall by hand {true:g}, measured {got:.2f}")
        wrong += [] if abs(got - true) < 0.25 else [f"wall {true} measured {got}"]
    print("\nLimits, for the owner to decide")
    for k, (v, basis, why) in LIMITS.items():
        print(f"- {k}: {v} ({basis}). {why}")
    print("\nself-test", "passes" if not wrong else "FAILS: " + "; ".join(wrong))
    return not wrong


if __name__ == "__main__":
    if "--self-test" not in sys.argv:
        sys.exit("run with --self-test; the loop calls check()")
    sys.exit(0 if self_test() else 1)
