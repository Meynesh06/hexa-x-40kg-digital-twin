#!/usr/bin/env python3
"""Draw the compact winged drone from compact/drawing.json, weigh it and check it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python compact/build.py [--no-views | --self-test [1/3]]

Writes compact/cad/compact.FCStd, compact.step, *.png and compact/results/cad.json, cad.md. --self-test spoils the drawing in
several ways and writes nothing; each time the check meant for it must fail. It takes two minutes; 1/3, 2/3 and 3/3 can run side by side.

mm and kg. Drawn level, as in cruise: x forward, y left, z up. Standing and hovering, the aircraft is tipped back by the rotor lean, so
that "up" is the direction UP. Aerofoil, tail, weighing and joint measuring come from winged/build.py with this design's numbers put in
their place; the stronger saddles, ribs and pod frames come from the best design of the 21 kg frame loop.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
WINGED = HERE.parent / "winged"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


size = load("compact_sizing", HERE / "sizing.py")        # this folder's limits, parts and formulas
sr, given, limit = size.sr, size.given, size.limit
seven = load("seven", WINGED / "build.py")
guards = load("guards", WINGED / "guards.py")
kit, np, Part, vec, box, rod = seven.kit, seven.np, seven.Part, seven.vec, seven.box, seven.rod

NEW = json.loads((HERE / "drawing.json").read_text())
STRESS = json.loads((WINGED / "stress.json").read_text())
FLOWN = sr.fly(NEW["design"])
ROTOR, PACK = sr.FITTED[NEW["design"]["rotor"]], size.D["batteries"][NEW["design"]["battery"]]
PROP = 2000 * ROTOR.radius
LEAN = math.radians(NEW["design"]["lean_deg"])
UP = vec(math.sin(LEAN), 0, math.cos(LEAN))              # straight up when standing or hovering; also the rotor axes
LEVEL = vec(math.cos(LEAN), 0, -math.sin(LEAN))          # forwards along the ground when standing
G = 9.80665

# Put this design's numbers where winged/build.py looks for its own.
seven.R, seven.D = size.sz.R, size.D
seven.CAD = {**seven.CAD, **NEW["cad"]}
seven.BOXES_IN = {**seven.BOXES_IN, **NEW["boxes"]}
cad = seven.cad
seven.SIZED = {"span_m": NEW["design"]["span_m"], "tail_arm_m": FLOWN["tail_arm_m"], "tailplane_m2": FLOWN["tailplane_m2"], "fin_m2": FLOWN["fin_m2"], "takeoff_kg": FLOWN["takeoff_kg"]}
seven.SPAN, seven.CHORD = 1000 * NEW["design"]["span_m"], 1000 * FLOWN["wing_area_m2"] / NEW["design"]["span_m"]
seven.BALANCE = given("balance_point")
seven.NOSE_EDGE, seven.TAIL_EDGE = seven.BALANCE * seven.CHORD, (seven.BALANCE - 1) * seven.CHORD
seven.SPAR_X, seven.CENTRE = seven.NOSE_EDGE - 0.30 * seven.CHORD, cad("centre_section_half_mm")
seven.BOOM_Y = 1000 * given("body_width_m") / 2 + cad("propeller_gap_mm") + PROP / 2
BOOM_Y = seven.BOOM_Y
made, bought, tube, MASS, DISCS = seven.made, seven.bought, seven.tube, seven.MASS, seven.DISCS
HUBS = {}


def cloth_density(name):
    """layup_C_W is C mm of carbon in a wall W mm thick; the rest is foam. Weights as in winged/stress.json."""
    value = lambda k: STRESS["materials"]["layup"][k]["value"]  # noqa: E731
    carbon, wall = (float(v) for v in name.split("_")[1:])
    return (value("laminate_density_kg_m3") * carbon + value("foam_density_kg_m3") * (wall - carbon) + 1000 * value("extra_kg_m2")) / wall


class Weights(dict):
    def __missing__(self, name):
        if name.startswith("layup_"):
            return cloth_density(name)
        return NEW["materials"][name]["density_kg_m3"]


seven.MATERIALS = Weights(seven.MATERIALS)


FAIRINGS = ("fairing", "leg_fairing", "leg_foam_tail", "pod_nose", "pod_tail", "sensor_nose", "sensor_tail", "parachute_fairing")
_group = seven.group
seven.group = lambda name: "fairings" if name.startswith(FAIRINGS) else "patches under the wing" if name.startswith("patch") else _group(name)


def target(name):
    return NEW["targets"][name]["value"]


def along(point, direction):
    return point.dot(direction)


def boom():
    return cad("boom_tube_mm")


def back():
    return cad("backbone_tube_mm")


# ---------------------------------------------------------------- streamlined shapes

def strut(chord, thick, count=24):
    """A symmetric aerofoil as points: distance back from the front edge, half height."""
    upper = []
    for i in range(count + 1):
        x = (1 - math.cos(math.pi * i / count)) / 2
        upper.append((chord * x, 5 * thick * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)))
    upper[-1] = (chord, 0.5)                              # a 1 mm thick back edge
    return upper + [(a, -h) for a, h in reversed(upper) if h > 0]


def sleeve(form, start, end, inset=0.0):
    """An aerofoil (length along the wind, thickness) pulled along a leaning rod, with the rod at 30% of its length and the back edge
    downwind. inset: the hollow left inside a wall that is this thick all round."""
    chord = form[0]
    corners = [start + LEVEL * (0.3 * chord - a) + vec(0, h, 0) for a, h in strut(*form)]
    face = Part.Face(Part.makePolygon(corners + corners[:1]))
    return (face.makeOffset2D(-inset, 2) if inset else face).extrude(end - start)


def nose(x, long, wide, low, top, hold, wall, way=1, count=9):
    """A hollow end for a box that starts at x: rounded if way is 1, tapered to a blunt point if -1. hold: the height that stays put as it narrows."""
    scale = lambda s: math.sqrt(1 - 0.96 * s * s) if way > 0 else 1 - 0.8 * s ** 1.5  # noqa: E731
    stops = [i / count for i in range(count + 1)]
    wall *= 1.07 if way > 0 else 1                            # the rounded end is made of flats, which pinch the wall at their edges

    def steep(i, reach):                                      # how fast a side comes in beside stop i, on its steeper side
        sides = [(stops[j], stops[j + 1]) for j in (i - 1, i) if 0 <= j < count]
        return max(abs(scale(p) - scale(q)) / (q - p) for p, q in sides) * reach / long

    def ring(s, inset):                                       # a side that slopes needs a deeper inset for the same wall
        i = min(range(count + 1), key=lambda j: abs(stops[j] - s))
        d = [inset * math.hypot(1, steep(i, r)) for r in (wide / 2, hold - low, top - hold)]
        k, px = scale(s), x + way * s * long
        return [vec(px, -k * wide / 2 + d[0], hold + k * (low - hold) + d[1]), vec(px, k * wide / 2 - d[0], hold + k * (low - hold) + d[1]),
                vec(px, k * wide / 2 - d[0], hold + k * (top - hold) - d[2]), vec(px, -k * wide / 2 + d[0], hold + k * (top - hold) - d[2])]

    def solid(rings):
        face = lambda *p: Part.Face(Part.makePolygon([*p, p[0]]))  # noqa: E731
        faces = [face(*rings[0]), face(*rings[-1])]
        for p, q in zip(rings, rings[1:]):
            for i in range(4):
                j = (i + 1) % 4
                faces += [face(p[i], p[j], q[j]), face(p[i], q[j], q[i])]
        made_solid = Part.Solid(Part.makeShell(faces))
        return made_solid if made_solid.Volume > 0 else made_solid.reversed()
    last = 1 - wall / long
    inner = [ring(s, wall) for s in stops if s < last - 0.02] + [ring(last, wall)]
    inner = [r for r in inner if r[1].y > 1 and r[2].z - r[1].z > 1]
    inner[0] = [p + vec(-way, 0, 0) for p in inner[0]]          # through the open end
    return solid([ring(s, 0) for s in stops]).cut(solid(inner)).removeSplitter()


# ---------------------------------------------------------------- wing

def wing():
    """Three pieces. The centre has two ribs under each boom saddle and three under the tail tube's; the spar is one sold size, joined by metal sleeves inside."""
    c, skin, x = seven.CHORD, seven.SKIN, seven.SPAR_X
    outer, inner, z = seven.section(c), seven.section(c, skin), seven.spar_z()
    spar, tip, half, t = cad("spar_centre_tube_mm"), seven.SPAN / 2, seven.CENTRE, cad("rib_mm")
    tube("spar_centre", spar, (x, -half, z), (x, half, z))
    for name, (y0, y1) in {"centre": (-half, half), "left": (half, tip), "right": (-tip, -half)}.items():
        made(f"wing_skin_{name}", seven.slab(outer, seven.NOSE_EDGE, y0, y1).cut(seven.slab(inner, seven.NOSE_EDGE, y0 - 1, y1 + 1)), cad("centre_skin") if name == "centre" else cad("outer_skin"), "cover")
    long, bore = cad("spar_sleeve_mm")
    for side, s in (("left", 1), ("right", -1)):
        tube(f"spar_{side}", spar, (x, s * half, z), (x, s * tip, z))
        made(f"spar_sleeve_{side}", seven.pipe(spar[1] / 2, bore / 2, vec(x, s * (half - long / 2), z), vec(x, s * (half + long / 2), z)), kit.ALU)
        kit.join(f"spar_sleeve_{side}", "spar_centre", "slides in and is pinned")
        kit.join(f"spar_sleeve_{side}", f"spar_{side}", "slides in and is pinned")
    apart = cad("rib_pair_mm") / 2
    places = [("centre", y) for y in (-half, -BOOM_Y - apart - t / 2, -BOOM_Y + apart - t / 2, -apart - t / 2, -t / 2, apart - t / 2, BOOM_Y - apart - t / 2, BOOM_Y + apart - t / 2, half - t)]
    for side, s in (("left", 1), ("right", -1)):
        places += [(side, y if s > 0 else -y - t) for y in np.linspace(half, tip - t, cad("ribs_per_outer_wing"))]
    for i, (panel, y0) in enumerate(places):
        name = f"rib_{panel}_{i}"
        made(name, seven.slab(inner, seven.NOSE_EDGE, y0, y0 + t).cut(rod(spar[0] / 2, vec(x, y0 - 1, z), vec(x, y0 + t + 1, z))), cad("centre_rib") if panel == "centre" else cad("outer_rib"), "equipment_tray")
        kit.join(name, f"wing_skin_{panel}", "bonded")
        kit.join(name, f"spar_{panel}", "bonded")
    for side, s in (("left", 1), ("right", -1)):
        ends = [n for n in kit.PARTS if n.startswith("rib_") and abs(abs(seven.edge(n, side)) - half) < 0.01]
        kit.join(*ends, "pressed together")
        rib = [n for n in kit.PARTS if n.startswith(f"rib_{side}")][1]
        b = kit.corners_of(kit.PARTS[rib]["shape"])
        face = b[1][1] if s > 0 else b[0][1]
        a, w, h = cad("wing_servo_mm")
        bought(f"servo_{side}", box(-20 - a / 2, -20 + a / 2, *sorted((face, face + s * w)), z - h / 2, z + h / 2), *cad("wing_servo_kg"))
        kit.join(rib, f"servo_{side}", "screwed")


def patch(name, x, y):
    """Extra cloth glued under the wing's skin where a saddle sits, so that the push spreads out. Returns the wing with it."""
    long, wide = cad("patch_middle_mm" if "middle" in name else "patch_mm")
    cloth = cad("patch_middle_skin" if "middle" in name else "patch_skin")
    thick = float(cloth.split("_")[2])
    bare = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, y - wide / 2, y + wide / 2)
    x = min(x, seven.NOSE_EDGE - 12 - long / 2)
    thick *= 1.02                                         # the wing curves, which thins a wall measured straight up
    grown = seven.slab(seven.section(seven.CHORD, -thick), seven.NOSE_EDGE, y - wide / 2, y + wide / 2)
    piece = grown.cut(bare).common(box(x - long / 2, x + long / 2, y - wide, y + wide, -60, 60))
    made(f"patch_{name}", min(piece.Solids, key=lambda s: s.CenterOfGravity.z), cloth, "cover")
    kit.join(f"patch_{name}", "wing_skin_centre", "bonded")
    return bare.fuse(kit.PARTS[f"patch_{name}"]["shape"])


def wrapped(name, x, y, pipe_size, z, length, width, wrap, material):
    """A block between the patch under the wing and a tube, going right round the tube, with the lower corners taken off."""
    whole = patch(name, x, y)
    r = pipe_size[0] / 2
    block = box(x - length / 2, x + length / 2, y - width / 2, y + width / 2, z, 25).cut(whole)
    low, side, cut = z - r - wrap, max(width / 2, r + wrap), 0.55 * r
    under = [vec(0, y - side, z), vec(0, y - side, low + cut), vec(0, y - side + cut, low), vec(0, y + side - cut, low), vec(0, y + side, low + cut), vec(0, y + side, z)]
    under = Part.Face(Part.makePolygon(under + under[:1])).extrude(vec(length, 0, 0)).translated(vec(x - length / 2, 0, 0))
    block = min(block.Solids, key=lambda s: s.CenterOfGravity.z).fuse(under)
    made(name, block.cut(rod(r, vec(x - length, y, z), vec(x + length, y, z))).removeSplitter(), kit.ALU if material == "aluminium" else material, "equipment_tray")


# ---------------------------------------------------------------- rotors on leaning posts

def rotor_reach():
    """x of the rear hubs, set by the gap to the wing's back edge. The front hubs are placed to balance the hover."""
    return seven.TAIL_EDGE - cad("rotor_behind_wing_mm") - PROP / 2 * math.cos(LEAN)


def post_height(length):
    """From the boom's middle to the hub, along the lean."""
    return boom()[0] / 2 + cad("clamp_wall_mm") + length + cad("pad_mm")[1] + cad("lift_motor_mm")[1]


def post(name, side, y, hub_x, length):
    """A ring on the boom, a post leaning with the rotor and a pad square to it."""
    r, wall, long, z = boom()[0] / 2, cad("clamp_wall_mm"), cad("clamp_length_mm"), cad("boom_z_mm")
    across, high = cad("lift_motor_mm")
    pad, thick = cad("pad_mm")
    total = post_height(length) - high
    x = hub_x - (total + high) * UP.x
    base = vec(x, y, z)
    outer, inner = cad("post_tube_mm")
    foot = base + UP * total
    ring = rod(r + wall, vec(x - long / 2, y, z), vec(x + long / 2, y, z))
    solid = ring.fuse([rod(outer / 2, base, base + UP * (total - thick)), rod(pad / 2, foot - UP * thick, foot)])
    hollow = rod(inner / 2, base + UP * (r + wall + 6), foot + UP)
    made(f"mount_{name}", solid.cut([hollow, rod(r, vec(x - 200, y, z), vec(x + 200, y, z))]).removeSplitter(), kit.ALU)
    kit.join(f"mount_{name}", f"boom_{side}", "clamped")
    kg = ROTOR.motor_kg + ROTOR.controller_kg + ROTOR.propeller_kg
    top = foot + UP * high
    blade = Part.makeBox(PROP, 24, 5, vec(-PROP / 2, -12, 0))
    blade.Placement = FreeCAD.Placement(top, FreeCAD.Rotation(vec(0, 1, 0), NEW["design"]["lean_deg"]))
    bought(f"motor_{name}", rod(across / 2, foot, top).fuse(blade), kg, 0.03 * kg, "motor")
    kit.join(f"mount_{name}", f"motor_{name}", "bolted")
    if name.startswith("rear"):
        form = cad("post_fairing_mm")
        a, b = base + UP * (r + wall + 2 + form[0] * 0.3 * math.tan(LEAN)), foot - UP * (thick + 1)
        made(f"fairing_post_{name}", sleeve(form, a, b).cut(rod(outer / 2, base, foot)), "fairing_foam", "cover")
        kit.join(f"fairing_post_{name}", f"mount_{name}", "bonded")
    DISCS[f"rotor, {name.replace('_', ' ')}"] = (rod(PROP / 2, top - UP * 7, top + UP * 13), (f"motor_{name}", f"mount_{name}", f"fairing_post_{name}"))
    HUBS[name] = top


def rotors_and_booms(front_hub_x):
    ends, z = {}, cad("boom_z_mm")
    rows = (("front", front_hub_x, cad("front_post_mm")), ("rear", rotor_reach(), cad("rear_post_mm")))
    spots = {end: hub_x - post_height(length) * UP.x for end, hub_x, length in rows}
    a, b = spots["rear"] - cad("motor_edge_mm"), spots["front"] + cad("motor_edge_mm")
    for side, s in (("left", 1), ("right", -1)):
        y = s * BOOM_Y
        tube(f"boom_{side}", boom(), (a, y, z), (b, y, z))
        for end, hub_x, length in rows:
            post(f"{end}_{side}", side, y, hub_x, length)
        for end, x in (("front", 0.62 * seven.NOSE_EDGE), ("rear", 0.5 * seven.TAIL_EDGE)):
            name = f"saddle_{side}_{end}"
            wrapped(name, x, y, boom(), z, *cad(f"boom_saddle_{end}"))
            kit.join(name, f"boom_{side}", "clamped")
            kit.join(name, f"patch_{name}", "bolted")
        ends[side] = (a, b)
    return ends


# ---------------------------------------------------------------- tail, legs, pod and parachute

def tail():
    front, rear = cad("tail_tube_mm")
    z = cad("backbone_z_mm")
    tube("backbone_rear", back(), (rear, 0, z), (front, 0, z))
    for end, x in zip(("front", "rear"), cad("tail_saddle_at_mm")):
        wrapped(f"saddle_middle_{end}", x, 0, back(), z, *cad(f"tail_saddle_{end}"))
        kit.join(f"saddle_middle_{end}", "backbone_rear", "clamped")
        kit.join(f"saddle_middle_{end}", f"patch_saddle_middle_{end}", "bolted")
    seven.BACK_Z, seven.BACK = z, back()
    seven.tail()
    # Two tail servos here, one for the elevator and one for the rudder; winged/build.py draws three.
    del kit.PARTS["servo_tail_3"], MASS["servo_tail_3"]
    kit.INTENDED[:] = [j for j in kit.INTENDED if "servo_tail_3" not in j[:2]]
    # Skins equally thick all round; winged/build.py thins them towards the edges. The tailplane is open at its tips, the fin at its top.
    skin = cad("tail_skin_mm")
    fin, plane = kit.PARTS["fin"], kit.PARTS["tailplane"]
    foot = min((f for f in fin["shape"].Faces if abs(f.normalAt(0, 0).z) > 0.99), key=lambda f: f.CenterOfMass.z)
    high = fin["shape"].BoundBox.ZLength
    inside = foot.makeOffset2D(-skin, 2)
    fin["shape"] = foot.extrude(vec(0, 0, high)).cut(inside.extrude(vec(0, 0, high)).translated(vec(0, 0, skin)))
    end = min((f for f in plane["shape"].Faces if abs(f.normalAt(0, 0).y) > 0.99), key=lambda f: f.CenterOfMass.y)
    fin["material"] = plane["material"] = cad("outer_skin")
    end, wide = Part.Face(end.OuterWire), plane["shape"].BoundBox.YLength
    plane["shape"] = end.extrude(vec(0, wide, 0)).cut(end.makeOffset2D(-skin, 2).extrude(vec(0, wide, 0)))


def leg_clamp(name, on, base, pipe_size, start, bore, form):
    """A metal ring on a tube with a round socket under it, upright when the aircraft stands, and a solid neck between the two."""
    long, ring, wall, deep = form
    r, low = pipe_size[0] / 2, start + deep
    body = rod(r + ring, base - vec(long / 2, 0, 0), base + vec(long / 2, 0, 0)).fuse([
        rod(bore / 2 + wall, base, base - UP * low), box(base.x - long / 2, base.x + long / 2, base.y - r - ring, base.y + r + ring, base.z - r - ring - 4, base.z)])
    shape = body.cut([rod(r, base - vec(200, 0, 0), base + vec(200, 0, 0)), rod(bore / 2, base - UP * start, base - UP * (low + 1))])
    made(f"leg_clamp_{name}", max(shape.removeSplitter().Solids, key=lambda q: q.Volume), kit.ALU, "equipment_tray")
    kit.join(f"leg_clamp_{name}", on, "clamped")
    return low


def foot(name, at, length, slider, plate=None):
    """A printed cup glued round the end of the slider, on a round pad or on a plate."""
    pad = plate or rod(17, at(length - 8), at(length))
    made(f"foot_{name}", pad.fuse(rod(slider / 2 + 2.5, at(length - 24), at(length - 6))).cut(rod(slider / 2, at(length - 25), at(length - 8))).removeSplitter(), "printed", "equipment_tray")
    kit.join(f"foot_{name}", f"leg_{name}", "bonded")


def sliding(name, at, start, top, end, length, guide, slider):
    """The guide, the slider in it, the disc on the slider's top and the cap on the guide's end that keep it straight."""
    w, s = guide[0] / 2, slider[0] / 2
    made(f"leg_guide_{name}", seven.pipe(w, guide[1] / 2, at(start), at(end)), "carbon_tube", "arm_tube")
    made(f"leg_piston_{name}", rod(guide[1] / 2, at(top - 10), at(top)).fuse(rod(slider[1] / 2, at(top - 1), at(top + 12))).cut(rod(slider[1] / 2 - 2.5, at(top - 7), at(top + 13))), kit.ALU, "equipment_tray")
    made(f"leg_{name}", seven.pipe(s, slider[1] / 2, at(top), at(length - 8)), "carbon_tube", "arm_tube")
    made(f"leg_collar_{name}", rod(w + 2, at(end - 14), at(end + 4)).cut([rod(w, at(end - 15), at(end)), rod(s, at(end - 1), at(end + 5))]), kit.ALU, "equipment_tray")
    for a, b, kind in ((f"leg_clamp_{name}", f"leg_guide_{name}", "bonded"), (f"leg_piston_{name}", f"leg_guide_{name}", "slides"), (f"leg_piston_{name}", f"leg_{name}", "bonded"),
                       (f"leg_collar_{name}", f"leg_guide_{name}", "bonded"), (f"leg_collar_{name}", f"leg_{name}", "slides")):
        kit.join(a, b, kind)
    return length - 8 - end - 4                                        # how far it can slide in


def legs():
    """Three sliding legs. In front the foam sits inside the guide; at the tail it goes round the leg and is its fairing too.
    Returns the ground's height along UP and the feet."""
    slider, guide = cad("leg_slider_tube_mm"), cad("leg_guide_tube_mm")
    w = guide[0] / 2
    begin = lambda size_: (size_[0] / 2 + 3 + w * math.sin(LEAN)) / math.cos(LEAN)  # noqa: E731  (the leaning leg's top corner stays clear of the tube)
    x, high = cad("tail_skid_mm")
    base = vec(x, 0, cad("backbone_z_mm"))
    length, start = back()[0] / 2 + high, begin(back())
    at = lambda d: base - UP * d  # noqa: E731
    top = start + cad("tail_leg_travel_mm") + 10
    end = top + cad("tail_leg_overlap_mm")
    low = leg_clamp("tail", "backbone_rear", base, back(), start, guide[0], cad("leg_clamp_tail_mm"))
    LEG["tail"] = min(sliding("tail", at, start, top, end, length, guide, slider), top - 10 - start)
    form = cad("tail_leg_foam_mm")
    made("leg_plate_tail", sleeve(form, at(low + 1), at(low + 5)).cut(rod(w, at(0), at(length))), "printed", "equipment_tray")
    made("leg_foam_tail", sleeve(form, at(low + 5), at(length - 8)).cut(rod(w + 2.5, at(0), at(length))), "tail_foam", "cover")
    foot("tail", at, length, slider[0], sleeve(form, at(length - 8), at(length - 4)).fuse(rod(17, at(length - 8), at(length))))
    for a, b, kind in (("leg_plate_tail", "leg_guide_tail", "bonded"), ("leg_foam_tail", "leg_plate_tail", "rests"), ("leg_foam_tail", "foot_tail", "rests")):
        kit.join(a, b, kind)
    ground, feet = along(at(length), UP), [at(length)]
    foam, start = cad("leg_foam_mm"), begin(boom())
    for side, s in (("left", 1), ("right", -1)):
        n, base = f"front_{side}", vec(cad("front_leg_x_mm"), s * BOOM_Y, cad("boom_z_mm"))
        at = lambda d, base=base: base - UP * d  # noqa: E731
        length = along(base, UP) - ground
        top = start + foam + 10                                        # the foam rests on the clamp's floor and on the piston
        end = top + cad("leg_overlap_mm")
        low = leg_clamp(n, f"boom_{side}", base, boom(), start, guide[0], cad("leg_clamp_front_mm"))
        LEG["front"] = sliding(n, at, start, top, end, length, guide, slider)
        made(f"leg_foam_{n}", rod(guide[1] / 2, at(start), at(start + foam)), "foam_column", "arm_tube")
        kit.join(f"leg_foam_{n}", f"leg_guide_{n}", "slides")
        kit.join(f"leg_piston_{n}", f"leg_foam_{n}", "rests")
        foot(n, at, length, slider[0])
        # Two sleeves: one on the guide, and a hollow one on the slider that passes over it when the leg slides in.
        made(f"leg_fairing_upper_{n}", sleeve(cad("leg_fairing_upper_mm"), at(low + 2), at(end - 16)).cut(rod(w, at(0), at(end))), "fairing_foam", "cover")
        form, wall = cad("leg_fairing_lower_mm"), float(cad("fairing_skin").split("_")[2])
        shell = sleeve(form, at(end - 26), at(length - 9)).cut(sleeve(form, at(end - 27), at(length - 8), wall))
        made(f"leg_fairing_lower_{n}", shell, cad("fairing_skin"), "cover")
        made(f"leg_fairing_floor_{n}", sleeve(form, at(length - 13), at(length - 9), wall).cut(rod(slider[0] / 2 + 2.5, at(end), at(length))), cad("outer_rib"), "equipment_tray")
        for a, b in ((f"leg_fairing_upper_{n}", f"leg_guide_{n}"), (f"leg_fairing_floor_{n}", f"foot_{n}"), (f"leg_fairing_floor_{n}", f"leg_fairing_lower_{n}")):
            kit.join(a, b, "bonded")
        feet.append(at(length))
    return ground, feet


LEG = {}


def pod(shift):
    wide, high = cad("pod_inside_mm")
    wall, bay, rear, frame = cad("pod_wall_mm"), cad("pod_battery_bay_mm"), cad("pod_rear_length_mm"), cad("pod_frame_mm")
    z, r = cad("backbone_z_mm"), back()[0] / 2
    x1 = cad("pod_front_mm") + shift
    x0 = x1 - bay - rear
    top = z - r - cad("pod_drop_mm")
    ceiling, floor = top - wall, top - wall - high
    under = floor - wall
    made("pod", box(x0 - wall, x1, -wide / 2 - wall, wide / 2 + wall, under, top).cut(box(x0, x1 + 1, -wide / 2, wide / 2, floor, ceiling)), cad("pod_skin"), "cover")
    thin = float(cad("fairing_skin").split("_")[2])
    out, mid_z = wide + 2 * wall, (under + top) / 2
    made("pod_nose", nose(x1, cad("pod_nose_mm"), out, under, top, mid_z, thin), cad("fairing_skin"), "cover")
    made("pod_tail", nose(x0 - wall, cad("pod_tail_mm"), out, under, top, top, thin, -1), cad("fairing_skin"), "cover")
    kit.join("pod", "pod_nose", "quarter-turn, no tool")
    kit.join("pod", "pod_tail", "bonded")
    long, across = cad("hanger_mm")
    for end, x in (("front", x0 + rear - frame), ("rear", x0)):        # one behind the battery, one against the back wall
        made(f"pod_frame_{end}", box(x, x + frame, -wide / 2, wide / 2, floor, ceiling), cad("pod_frame"), "equipment_tray")
        kit.join(f"pod_frame_{end}", "pod", "bonded")
        mid = x + frame / 2 if end == "front" else x0 + long / 2 - 2
        made(f"pod_hanger_{end}", box(mid - long / 2, mid + long / 2, -across / 2, across / 2, top, z).cut(rod(r, vec(mid - 90, 0, z), vec(mid + 90, 0, z))), "printed", "equipment_tray")
        kit.join(f"pod_hanger_{end}", "backbone_rear", "clamped")
        kit.join(f"pod_hanger_{end}", "pod", "bolted")
    a, b, h = (s + 5 for s in cad("battery_mm"))
    side = -b / 2 + cad("battery_aside_mm")
    bought("battery_1", box(x1 - 2 - a, x1 - 2, side, side + b, floor, floor + h), PACK["mass_kg"], PACK["mass_tolerance_kg"], "battery_pack")
    kit.join("battery_1", "pod", "strapped")
    spare, worst, _, _ = sr.CHOICES["backup_battery_kg"]
    a, c, h = cad("backup_battery_mm")
    bought("battery_backup", box(x1 - 2 - a, x1 - 2, side + b + 2, side + b + 2 + c, floor, floor + h), spare, worst - spare, "battery_pack")
    kit.join("battery_backup", "pod", "strapped")
    shelf = floor + cad("shelf_height_mm")
    made("shelf", box(x0 + frame, x0 + rear - frame, -wide / 2, wide / 2, shelf, shelf + 2), cad("shelf_skin"), "equipment_tray")
    for other in ("pod", "pod_frame_front", "pod_frame_rear"):
        kit.join("shelf", other, "bonded")
    levels = {"floor": (floor, "pod"), "shelf": (shelf + 2, "shelf"), "under": (under, "pod")}
    plate = cad("payload_plate_mm")
    behind = -plate[0] / 2 - 2                            # where the sensor's tapered tail starts
    for name, (key, level, dx, y, _) in cad("equipment_places").items():
        p = seven.BOXES_IN[key]
        a, b, h = p["size_mm"]
        if level == "behind sensor":                      # hangs from the pod's floor inside the sensor's tail
            on, shape = "pod", box(behind - dx - a, behind - dx, y - b / 2, y + b / 2, under - h, under)
            looks_out = rod(max(a, b) / 2 + 1, vec(behind - dx - a / 2, y, under - h), vec(behind - dx - a / 2, y, under - 400)).fuse(box(behind - dx - a - 1, behind - dx + 1, y - b / 2 - 1, y + b / 2 + 1, under - h, under + 1))
        elif level == "behind pod":                       # on the pod's back wall, inside its tail
            on, shape = "pod", box(x0 - wall - h, x0 - wall, y - b / 2, y + b / 2, mid_z - a / 2, mid_z + a / 2)
        else:
            base, on = levels[level]
            low = base - h if level == "under" else base
            shape = box(x0 + dx, x0 + dx + a, y - b / 2, y + b / 2, low, low + h)
        bought(name, shape, p["mass_kg"], p["mass_tolerance_kg"])
        kit.join(name, on, "screwed")
    a, b, t = cad("payload_plate_mm")
    made("payload_plate", box(-a / 2, a / 2, -b / 2, b / 2, under - t, under), "carbon_plate")
    kit.join("payload_plate", "pod", "bolted")
    a, b, h = size.D["sensors"]["lidar_and_camera"]["size_mm"]
    kit.add("payload", box(-a / 2, a / 2, -b / 2, b / 2, under - t - h, under - t), "payload", "payload", structural=False)
    MASS["payload"] = (limit("payload_mass_kg"), 0.0)
    kit.join("payload", "payload_plate", "two pins, no tool")
    for name, x, long, way in (("sensor_nose", -behind, cad("sensor_nose_mm"), 1), ("sensor_tail", behind, cad("sensor_tail_mm"), -1)):
        shell = nose(x, long, b, under - t - h, under, under, thin, way)
        made(name, shell.cut(looks_out) if way < 0 else shell, cad("fairing_skin"), "cover")
        kit.join(name, "pod", "bonded")
    return vec(0, 0, under - t - h)


def antennas():
    """Flat antennas under the wing's upper skin, inside. Carbon blocks their signal: the skin above each has to be glass cloth."""
    p = seven.BOXES_IN["gnss_antenna"]
    a, b, h = p["size_mm"]
    for i, (x, y) in enumerate(cad("antenna_places_mm")):
        inside = seven.slab(seven.section(seven.CHORD, seven.SKIN), seven.NOSE_EDGE, y - b / 2, y + b / 2).common(box(x - a / 2, x + a / 2, y - b, y + b, -50, 80))
        top = inside.BoundBox.ZMax
        bought(f"satellite_antenna_{i + 1}", inside.common(box(x - a, x + a, y - b, y + b, top - h, 80)), p["mass_kg"], p["mass_tolerance_kg"])
        kit.join(f"satellite_antenna_{i + 1}", "wing_skin_centre", "bonded")


def parachute():
    """A canister on the wing over the balance point, pointing straight up when hovering."""
    across, long = cad("parachute_mm")
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -200, 200)
    start, wall = vec(0, 0, 0) + UP * cad("parachute_seat_mm"), cad("seat_wall_mm")
    seat = rod(across / 2 - 8, vec(0, 0, 0), start).cut([whole, rod(across / 2 - 8 - wall, vec(0, 0, 0) - UP * 60, start - UP * wall)])
    made("saddle_parachute", max(seat.Solids, key=lambda s: s.CenterOfGravity.dot(UP)), "printed", "equipment_tray")
    value, worst, _, _ = sr.CHOICES["parachute_kg"]
    bought("parachute", rod(across / 2, start, start + UP * long), value, worst - value)
    kit.join("saddle_parachute", "wing_skin_centre", "bolted")
    kit.join("saddle_parachute", "parachute", "bolted")
    form = cad("parachute_fairing_mm")
    thin = float(cad("fairing_skin").split("_")[2])
    top = start + UP * (long - 20)                       # the canister stands 20 mm proud, so that the canopy clears the lid when it leaves in cruise
    shell = sleeve(form, UP * -40, top).cut([sleeve(form, UP * -41, top + UP, thin), whole])
    made("parachute_fairing", max(shell.Solids, key=lambda s: s.CenterOfGravity.dot(UP)), cad("fairing_skin"), "cover")
    made("parachute_fairing_lid", sleeve(form, top - UP * thin, top, thin).cut(rod(across / 2, start, top + UP)), cad("fairing_skin"), "cover")
    kit.join("parachute_fairing", "wing_skin_centre", "bonded")
    kit.join("parachute_fairing_lid", "parachute_fairing", "bonded")
    return start + UP * long


def build(shift, front_hub_x):
    for store in (kit.PARTS, kit.BOLTS, MASS, DISCS, HUBS):
        store.clear()
    kit.INTENDED.clear()
    seven.UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    wing()
    booms = rotors_and_booms(front_hub_x)
    tail()
    ground, feet = legs()
    eye = pod(shift)
    mouth = parachute()
    antennas()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return {"booms": booms, "ground": ground, "feet": feet, "eye": eye, "mouth": mouth}


def balanced():
    """Move the pod for balance in cruise and the front rotors for balance in hover."""
    shift, front = 0.0, -rotor_reach()
    for _ in range(8):
        places = build(shift, front)
        mass = seven.weigh()
        x = mass["balance_mm"][0]
        off = along(vec(*mass["balance_mm"]), LEVEL) - sum(along(h, LEVEL) for h in HUBS.values()) / 4
        if abs(x) < 0.5 and abs(off) < 0.5:
            break
        moved = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf")) or i["name"] in cad("equipment_places") and i["name"] != "rangefinder")
        shift -= x * mass["total_kg"] / moved
        front += 2 * off / LEVEL.x
    seven.SIZED["takeoff_kg"] = mass["worst_case_kg"]                  # the hand checks carry the drawn worst case
    places["pod_front"] = cad("pod_front_mm") + shift
    return places, mass


# ---------------------------------------------------------------- checks

def free(shape, skip=()):
    """Parts and rotor discs that a shape runs into."""
    here = kit.corners_of(shape)
    found = [n for n, p in kit.PARTS.items() if n not in skip and kit.box_gap(here, kit.BOXES[n]) == 0 and shape.common(p["shape"]).Volume > 1]
    return found + [n for n, (disc, _) in DISCS.items() if shape.common(disc).Volume > 1]


def tip_over(centre, feet, ground):
    """Smallest angle at which the aircraft, standing on its feet, falls over an edge between two of them. Degrees."""
    flat = lambda p: np.array([along(p, LEVEL), p.y])  # noqa: E731
    height = along(centre, UP) - ground
    c, corners = flat(centre), [flat(f) for f in feet]
    middle, angles = sum(corners) / len(corners), []
    for p, q in zip(corners, corners[1:] + corners[:1]):
        side = np.array([-(q - p)[1], (q - p)[0]]) / np.linalg.norm(q - p)
        side = side if (middle - p) @ side > 0 else -side
        angles.append(math.degrees(math.atan2((c - p) @ side, height)))
    return min(angles)


def second_moment(pipe_size):
    return math.pi / 64 * (pipe_size[0] ** 4 - pipe_size[1] ** 4)


def tube_checks(places, mass):
    """By hand: bending stress x 1.5 in each main tube, MPa, and how fast each boom end shakes, turns a second."""
    a, b = places["booms"]["left"]
    saddles = 0.62 * seven.NOSE_EDGE, 0.5 * seven.TAIL_EDGE
    seven.BOOM, seven.BACK = boom(), back()
    seven.MOTORS = {"front_left": (b, 0), "rear_left": (a, 0), "nose": (saddles[0], 0), "tail": (saddles[1], 0)}
    seven.MOTOR = {"rows": ROTOR.rows, "bench_temperature_c": size.D["lift_motors"][NEW["design"]["rotor"]]["bench_temperature_c"]}
    stress = {k: v for k, v in seven.tube_stress().items() if not k.startswith("backbone")}
    # Tail at full deflection at 25 m/s: lift coefficient 0.8 on the tailplane, carried to the rear saddle.
    push = 0.5 * 1.225 * 25 ** 2 * 0.8 * FLOWN["tailplane_m2"]
    arm = 1000 * FLOWN["tail_arm_m"] + cad("tail_saddle_at_mm")[1]
    stress["tail tube, tail at full deflection"] = limit("strength_safety_factor") * push * arm / (second_moment(back()) / (back()[0] / 2))
    stiff = STRESS["materials"]["carbon_tube"]["modulus_mpa"]["value"]
    items = {i["name"]: i for i in mass["items"]}
    shakes = {}
    for end, root, sign in (("front", saddles[0], 1), ("rear", saddles[1], -1)):
        reach = abs(HUBS[f"{end}_left"].x - root)
        shape = lambda x: (3 * (x / reach) ** 2 - (x / reach) ** 3) / 2  # noqa: B023,E731  (how a cantilever bends under an end load)
        on = [i for n, i in items.items() if "left" in n and n.startswith(("motor", "mount", "leg", "foot")) and (i["at_mm"][0] - root) * sign > 0]
        place = lambda i: cad("front_leg_x_mm") if i["name"].startswith(("leg", "foot")) else i["at_mm"][0]  # noqa: E731  (a leg moves with its clamp)
        moving = sum(i["kg"] * shape(min(reach, abs(place(i) - root))) ** 2 for i in on)
        moving += 0.236 * seven.MATERIALS["carbon_tube"] * 1e-9 * math.pi / 4 * (boom()[0] ** 2 - boom()[1] ** 2) * reach
        shakes[f"{end} boom end"] = math.sqrt(1000 * 3 * stiff * second_moment(boom()) / reach ** 3 / moving) / (2 * math.pi)
    return stress, shakes


def pieces(places):
    b = kit.BOXES
    span = lambda *names: float((np.max([b[n][1] for n in names], 0) - np.min([b[n][0] for n in names], 0)).max())  # noqa: E731
    a, c = places["booms"]["left"]
    c = max(c, HUBS["front_left"].x + cad("lift_motor_mm")[0] / 2 * math.cos(LEAN))      # the front motor overhangs the tube
    top = along(vec(cad("front_leg_x_mm"), 0, cad("boom_z_mm")), UP)
    return {"wing centre": span("wing_skin_centre"), "left wing with its spar and sleeve": span("wing_skin_left", "spar_left", "spar_sleeve_left"), "right wing with its spar and sleeve": span("wing_skin_right", "spar_right", "spar_sleeve_right"),
            "boom with its motors, propellers off": c - a, "tail with its tube": span("backbone_rear", "tailplane"), "pod": span("pod"), "front leg": top - places["ground"]}


def heights(ground):
    """Each part's lowest point above the ground and its reach along the ground, with the aircraft standing. Legs left out."""
    out = {}
    for n, p in kit.PARTS.items():
        if not n.startswith(("leg", "foot")):
            turned = p["shape"].copy()
            turned.rotate(vec(0, 0, 0), vec(0, 1, 0), -NEW["design"]["lean_deg"])
            b = turned.BoundBox
            out[n] = (b.ZMin - ground, b.XMin, b.XMax)
    return out


def drag_areas():
    """Drag over air pressure for each group of drawn parts, m2, by hand: frontal area x a coefficient from drawing.json."""
    c = {k: v["value"] for k, v in NEW["drag"].items() if k != "_about"}
    b = kit.BOXES
    front = lambda n: (b[n][1][1] - b[n][0][1]) * (b[n][1][2] - b[n][0][2])  # noqa: E731
    long = lambda n: kit.PARTS[n]["shape"].BoundBox.ZLength  # noqa: E731
    wide, (post, _) = cad("lift_motor_mm"), cad("post_tube_mm")
    guide = cad("leg_guide_tube_mm")[0]
    upper, lower, chute = cad("leg_fairing_upper_mm")[1], cad("leg_fairing_lower_mm")[1], cad("parachute_fairing_mm")[1]
    mm2 = {"wing and tail": 1e6 * c["surfaces"] * (FLOWN["wing_area_m2"] + FLOWN["tailplane_m2"] + FLOWN["fin_m2"]),
           "pod": c["faired_box"] * front("pod"), "sensor": c["faired_box"] * front("payload"),
           "front legs": 2 * (c["streamlined_rod"] * (upper * long("leg_fairing_upper_front_left") + lower * long("leg_fairing_lower_front_left")) + c["round_rod"] * (guide + 4) * 50),
           "tail leg": c["streamlined_rod"] * cad("tail_leg_foam_mm")[1] * long("leg_foam_tail") + c["round_rod"] * 30 * 40,
           "parachute": c["streamlined_tall"] * chute * (b["parachute_fairing"][1][2] - b["parachute_fairing"][0][2]) + c["short_cylinder"] * cad("parachute_mm")[0] * 20, "motors": 4 * c["short_cylinder"] * wide[0] * wide[1],
           "rotor posts": 2 * (c["round_rod"] * post * cad("front_post_mm") + c["streamlined_rod"] * cad("post_fairing_mm")[1] * cad("rear_post_mm")), "mounts under the wing": c["flat_box"] * sum(front(n) for n in b if n.startswith("saddle_") and "parachute" not in n) / 2,
           "tubes along the wind": c["tube_skin"] * math.pi * sum(size_[0] * kit.PARTS[n]["shape"].BoundBox.XLength for n, size_ in (("boom_left", boom()), ("boom_right", boom()), ("backbone_rear", back())))}
    out = {k: v * 1e-6 for k, v in mm2.items()}
    return {**out, "where parts meet": c["joining_share"] * sum(out.values())}


def range_as_drawn(kg, area):
    """Survey line, km, with the drawn weight and the drag of the drawn shapes in place of the sizing's assumptions."""
    d = NEW["design"]
    body = {**sr.aircraft(d["rotor"], d["battery"], d["battery_count"], d["span_m"], d["stall_m_s"]), "mass": kg}
    held, sensor = sr.CHOICES["parasitic_drag"], size.D["assumptions"]["hanging_sensor_drag_area_m2"]
    sr.CHOICES["parasitic_drag"] = (area / body["wing"],) * 3 + ("drawn",)
    size.D["assumptions"]["hanging_sensor_drag_area_m2"] = {"value": 0.0}
    try:
        r = sr.fly(d, body=body)
    finally:
        sr.CHOICES["parasitic_drag"], size.D["assumptions"]["hanging_sensor_drag_area_m2"] = held, sensor
    return (r["survey_km"], r["flight_min"], r["stall_now_m_s"]) if r else (0.0, 0.0, float("nan"))


def bent(places, high):
    """Clearance left when all legs are fully in and the tail tube is bent as far as its strength allows. (mm, part, mm of bending)"""
    front, skid = along(places["feet"][1], LEVEL), along(places["feet"][0], LEVEL)
    arm = cad("tail_saddle_at_mm")[1] - cad("tail_skid_mm")[0]
    stiff = STRESS["materials"]["carbon_tube"]["modulus_mpa"]["value"]
    flex = given("spar_strength_mpa") / limit("strength_safety_factor") * arm ** 2 / (3 * stiff * back()[0] / 2)
    slide = cad("tail_leg_travel_mm")
    sink = lambda x: slide + flex + (cad("leg_travel_mm") - slide - flex) * (x - skid) / (front - skid)  # noqa: E731
    tail = ("backbone", "tail", "fin", "servo_tail")          # these bend up with the tube: they sink only as far as the leg slides
    left = {n: h - (slide if n.startswith(tail) else max(sink(a), sink(b))) for n, (h, a, b) in high.items()}
    worst = min(left, key=left.get)
    return left[worst], worst, flex


def check(mass, joints, overlaps, places):
    linked, grown = {next(iter(kit.PARTS))}, True
    good = [j for j in joints if j["gap_mm"] <= kit.TOUCH and j["contact_area_mm2"] > 0]
    while grown:
        grown = False
        for j in good:
            if (j["a"] in linked) != (j["b"] in linked):
                linked |= {j["a"], j["b"]}
                grown = True
    loose = sorted(set(kit.PARTS) - linked)
    gaps = {}
    for name, (disc, own) in DISCS.items():
        gap, near = kit.nearest(disc, [n for n in kit.PARTS if n not in own])
        for other, (shape, _) in DISCS.items():
            if other != name:
                gap, near = min((gap, near), (disc.distToShape(shape)[0], other))
        gaps[name] = {"gap_mm": float(gap), "nearest": near}
    worst = min(gaps, key=lambda k: gaps[k]["gap_mm"])
    ground = places["ground"]
    full, empty = vec(*mass["balance_mm"]), vec(*mass["balance_without_payload_mm"])
    middle = sum(along(h, LEVEL) for h in HUBS.values()) / len(HUBS)
    hover = {k: along(c, LEVEL) - middle for k, c in (("with", full), ("without", empty))}
    low = min(along(h, UP) for h in HUBS.values()) - ground              # the discs are level when standing
    tips = {k: tip_over(c, places["feet"], ground) for k, c in (("with", full), ("without", empty))}
    high = heights(ground)
    lowest = min(high, key=lambda n: high[n][0])
    left, touches, flex = bent(places, high)
    b = kit.BOXES["battery_1"]
    way = box(b[1][0] + 0.1, b[1][0] + 400, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] + 0.5, b[1][2] - 0.5)
    blocked = [f"{m} in front of the battery" for m in free(way, ("pod_nose", "battery_1"))]
    b = kit.BOXES["payload"]
    way = box(b[0][0] + 0.5, b[1][0] - 0.5, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] - 100, b[0][2] - 0.1)
    blocked += [f"{m} under the payload" for m in free(way, ("payload",))]
    half, long = target("sensor_view_deg"), 1500
    seen = free(Part.makeCone(1, long * math.tan(math.radians(half)), long, places["eye"] - vec(0, 0, 1), vec(0, 0, -1)), ("payload",))
    across, reach = cad("parachute_way_mm")
    chute = {state: free(rod(across / 2, places["mouth"] + UP, places["mouth"] + d * reach), ("parachute",)) for state, d in (("hovering", UP), ("cruising", (UP + vec(0, 0, 1)).normalize()))}
    size_of = pieces(places)
    most = max(size_of, key=size_of.get)
    stress, shakes = tube_checks(places, mass)
    hard = max(stress, key=stress.get)
    strength, turns, away = given("spar_strength_mpa"), FLOWN["cruise_rpm"] / 60, target("boom_away_from_rotor")
    near = min(shakes, key=lambda k: abs(shakes[k] / turns - 1))
    drag = drag_areas()
    flown, heavy = (range_as_drawn(mass[k], sum(drag.values())) for k in ("total_kg", "worst_case_kg"))
    hoped = sr.CHOICES["parasitic_drag"][0] * FLOWN["wing_area_m2"] + given("hanging_sensor_drag_area_m2")
    say = lambda d: "clear" if not any(d.values()) else "; ".join(f"{k}: {', '.join(v)}" for k, v in d.items() if v)  # noqa: E731
    gap, clear = target("propeller_gap_mm"), target("rotor_above_ground_mm")
    rows = [
        ("parts joined to the frame", f"{len(linked)} of {len(kit.PARTS)}" + (f"; loose: {', '.join(loose)}" if loose else ""), "all", not loose),
        ("overlapping parts", str(len(overlaps)) + (": " + ", ".join(f"{o['a']} and {o['b']}" for o in overlaps[:6]) if overlaps else ""), "0", not overlaps),
        ("worst-case weight, kg", f"{mass['worst_case_kg']:.2f}", f"at most {target('worst_case_kg'):g}", mass["worst_case_kg"] <= target("worst_case_kg")),
        ("balance point in cruise, mm forward of where the wing needs it", f"{full.x:.0f} with payload, {empty.x:.0f} without", "within 20", max(abs(full.x), abs(empty.x)) <= 20),
        ("balance point in hover, mm forward of the rotors' centre", f"{hover['with']:.0f} with payload, {hover['without']:.0f} without", "within 20", max(map(abs, hover.values())) <= 20),
        ("sideways balance, mm", f"{full.y:.0f}", "within 20", abs(full.y) <= 20),
        ("smallest rotor gap, mm", f"{gaps[worst]['gap_mm']:.0f}, {worst} to {gaps[worst]['nearest']}", f"at least {gap:g}", gaps[worst]["gap_mm"] >= gap - 0.01),
        ("lowest rotor above the ground, mm", f"{low:.0f}", f"at least {clear:g}", low >= clear),
        ("tips over when standing, degrees", f"{tips['with']:.0f} with payload, {tips['without']:.0f} without", f"at least {target('tip_over_deg'):g}", min(tips.values()) >= target("tip_over_deg")),
        ("lowest part above the ground, legs aside, mm", f"{high[lowest][0]:.0f}, {lowest}; payload {high['payload'][0]:.0f}", f"at least {target('under_payload_mm'):g}", high[lowest][0] >= target("under_payload_mm")),
        ("the same with the legs fully in and the tail tube bent, mm", f"{left:.0f}, {touches}", f"at least {target('clear_when_legs_bend_mm'):g}", left >= target("clear_when_legs_bend_mm")),
        ("legs have room to slide, mm", f"front {LEG['front']:.0f}, tail {LEG['tail']:.0f}", f"at least {cad('leg_travel_mm'):g} and {cad('tail_leg_travel_mm'):g}", LEG["front"] >= cad("leg_travel_mm") - 0.01 and LEG["tail"] >= cad("tail_leg_travel_mm") - 0.01),
        ("stall speed with the drawn weight, m/s", f"{flown[2]:.1f}; {heavy[2]:.1f} at the worst-case weight", f"at most {limit('stall_speed_max_m_s'):g}", flown[2] <= limit("stall_speed_max_m_s") + 1e-6),
        (f"sensor's view, {half:g} degrees either side of straight down", ", ".join(seen) or "clear", "clear", not seen),
        ("parachute's way out", say(chute), "clear", not any(chute.values())),
        ("way out for battery and payload", "clear" if not blocked else "; ".join(blocked), "clear, no tools", not blocked),
        ("longest carried piece, m", f"{size_of[most] / 1000:.2f}, {most}", f"at most {limit('longest_carried_piece_m'):g}", size_of[most] <= 1000 * limit("longest_carried_piece_m") + 0.01),
        ("highest tube bending stress by hand x 1.5, MPa", f"{stress[hard]:.0f}, {hard}", f"at most {strength:g}", stress[hard] <= strength),
        ("booms away from the rotors' cruise speed, turns a second", f"{shakes[near]:.0f}, {near}, against {turns:.0f}", f"at least {100 * away:g}% apart", abs(shakes[near] / turns - 1) >= away),
        ("survey line with the drawn weight and drag, km", f"{flown[0]:.0f}; {heavy[0]:.0f} at the worst-case weight", f"at least {limit('survey_line_min_km'):g}", flown[0] >= limit("survey_line_min_km")),
        guards.walls(kit.PARTS), guards.stock_sizes(kit.PARTS)]
    return rows, {"rotor_gaps": gaps, "pieces_mm": size_of, "tube_stress_mpa": stress, "boom_turns_a_second": shakes, "rotor_turns_a_second": {"cruise": turns, "hover": FLOWN["hover_rpm"] / 60},
                  "tail_tube_bends_mm": flex, "hubs_mm": {k: list(v) for k, v in HUBS.items()}, "ground_along_up_mm": ground, "pod_front_mm": places["pod_front"],
                  "drag_area_m2": drag, "drag_area_assumed_by_sizing_m2": hoped, "as_drawn": {k: {"survey_km": v[0], "flight_min": v[1], "stall_m_s": v[2]} for k, v in (("nominal", flown), ("worst case", heavy))}}


# ---------------------------------------------------------------- self-test

SPOILT = [      # (what is done, which check must fail, dimensions changed)
    ("heavy ribs", "worst-case weight", {"centre_rib": "layup_2_4", "undrawn_kg": {"lead": [2.0, 0, 0]}}),
    ("short rear posts", "smallest rotor gap", {"rear_post_mm": 60}),
    ("short tail skid", "lowest part above the ground", {"tail_skid_mm": [-680, 140]}),
    ("legs that slide too far", "the same with the legs fully in", {"leg_travel_mm": 330}),
    ("foam too long for the leg", "legs have room to slide", {"leg_foam_mm": 330}),
    ("soft booms", "booms away from the rotors", {"boom_tube_mm": [25, 22], "boom_z_mm": -26}),
    ("thin spar", "highest tube bending stress", {"spar_centre_tube_mm": [20, 18], "spar_outer_tube_mm": [20, 18], "spar_sleeve_mm": [70, 14]}),
    ("a tube nobody sells", "tubes are sold", {"backbone_tube_mm": [26, 24]}),
    ("long tail tube", "longest carried piece", {"tail_tube_mm": [500, -1005]}),
    ("battery drawn too wide", "overlapping parts", {"battery_aside_mm": 0}),
    ("lights left hanging in the air", "parts joined", {"equipment_places": {**cad("equipment_places"), "lights": ["lights", "under", -300, 0, False]}}),
    ("small wing", "stall speed", {"undrawn_kg": {"lead": [2.0, 0, 0]}}),
    ("thin motor clamps", "thinnest wall", {"clamp_wall_mm": 1.0}),
    ("sensor that needs 60 degrees", "sensor's view", {"target sensor_view_deg": 60}),
    ("parachute low and wide", "parachute's way out", {"parachute_mm": [100, 30], "parachute_way_mm": [900, 1000]}),
    ("fat leg sleeves", "survey line with the drawn", {"leg_fairing_lower_mm": [300, 110]}),
    ("battery all on one side", "sideways balance", {"battery_aside_mm": -90}),
    ("narrow stance", "tips over", {"front_leg_x_mm": 100}),
]


def self_test(part):
    """part: "2/3" runs the second of three shares, so that shares can run side by side."""
    share, shares = (int(v) for v in part.split("/"))
    kept, held, missed = dict(seven.CAD), json.loads(json.dumps(NEW["targets"])), []
    # Given the sizing's own weight and drag, the range must be the sizing's; three times the drag must cost a good part of it.
    clean = sr.CHOICES["parasitic_drag"][0] * FLOWN["wing_area_m2"] + given("hanging_sensor_drag_area_m2")
    assert math.isclose(range_as_drawn(FLOWN["takeoff_kg"], clean)[0], FLOWN["survey_km"], rel_tol=0.001)
    assert range_as_drawn(FLOWN["takeoff_kg"], 3 * clean)[0] < 0.6 * FLOWN["survey_km"]
    for what, name, change in SPOILT[share - 1::shares]:
        seven.CAD = {**kept, **{k: {"value": v} for k, v in change.items() if not k.startswith("target ")}}
        NEW["targets"] = {**held, **{k[7:]: {"value": v} for k, v in change.items() if k.startswith("target ")}}
        try:
            places, mass = balanced()
            rows, _ = check(mass, kit.measure_joints(), kit.measure_overlaps()[0], places)
            ok, said = next((not r[3], r[1]) for r in rows if r[0].startswith(name))
        except Exception as e:  # noqa: BLE001  (a drawing that crashes proves nothing about the check)
            ok, said = False, f"could not be drawn or checked: {type(e).__name__}: {e}"
        missed += [] if ok else [what]
        print(f"{'caught' if ok else 'MISSED'}  {what}: {name}: {said}", flush=True)
    seven.CAD, NEW["targets"] = kept, held
    if missed:
        sys.exit(f"self-test failed: {', '.join(missed)}")
    print(f"self-test passed, share {part}")


# ---------------------------------------------------------------- output

def heat():
    """Which onboard parts are rated for the hottest day, in words."""
    parts = {k: v.get("temperature_max_c") for k, v in NEW["boxes"].items() if k != "_about"}
    hot = limit("temperature_max_c")
    short = [k for k, v in parts.items() if v is not None and v < hot]
    unknown = [k for k, v in parts.items() if v is None]
    return f"**Heat, {hot:g} C day:** " + (f"too low a rating: {', '.join(short)}. " if short else "no part has a published limit below it. ") + f"No limit found for: {', '.join(k.replace('_', ' ') for k in unknown)}."


def page(rows, mass, more):
    out = ["# First drawing of the compact winged drone", "", "Generated by `compact/build.py`; do not edit. Bolts, glue, hinges and wires are allowances. Nothing has been stress-tested or flown.", "",
           f"{sum(bool(r[3]) for r in rows)} of {len(rows)} checks pass.", "", "| Check | Result | Needed | |", "|---|---|---|---|"] + [f"| {a} | {b} | {c} | {'passes' if ok else '**FAILS**'} |" for a, b, c, ok in rows]
    out += ["", "## Weight", "", "| Item | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in sorted(mass["groups_kg"].items(), key=lambda x: -x[1])]
    out += [f"| **Nominal** | **{mass['total_kg']:.2f}** |", f"| **Worst case** | **{mass['worst_case_kg']:.2f}** |", "", f"The sizing expected {FLOWN['takeoff_kg']:.2f} kg, with the battery already at its heaviest.", "",
            "The onboard boxes, servos, parachute and backup battery are real parts, listed in `compact/drawing.json`. The motor outline, the sensor's quick-release, bolts, glue and cases for the bare boards are still allowances.", "",
            heat(), "",
            "## By hand", "", "| Tube | Bending stress x 1.5, MPa |", "|---|---:|"] + [f"| {k} | {v:.0f} |" for k, v in more["tube_stress_mpa"].items()]
    out += ["", f"Boom ends shake {', '.join(f'{v:.0f} ({k})' for k, v in more['boom_turns_a_second'].items())} times a second. The rotors turn {more['rotor_turns_a_second']['cruise']:.0f} times a second in cruise and {more['rotor_turns_a_second']['hover']:.0f} in hover. "
            "Each boom is taken as fixed at its wing mount, which the full stress test must check.", "",
            f"Landing at 3 m/s with {cad('leg_travel_mm'):g} mm of leg travel: about {(1 + 9 / (2 * G * cad('leg_travel_mm') / 1000)) / 0.65:.1f} g, if the foam gives 65% of its peak force on average. The foam is a placeholder.", "",
            "## Drag of the drawn shapes, by hand", "", "| Parts | Drag area, cm2 | Share |", "|---|---:|---:|"] + [f"| {k} | {1e4 * v:.0f} | {v / sum(more['drag_area_m2'].values()):.0%} |" for k, v in sorted(more["drag_area_m2"].items(), key=lambda x: -x[1])]
    out += [f"| **Total** | **{1e4 * sum(more['drag_area_m2'].values()):.0f}** | |", f"| Assumed by the sizing | {1e4 * more['drag_area_assumed_by_sizing_m2']:.0f} | |", "", "Drag from making lift is added separately. The coefficients are handbook guesses in `compact/drawing.json`.", "",
            f"Stall speed: {more['as_drawn']['nominal']['stall_m_s']:.1f} m/s at the nominal weight, {more['as_drawn']['worst case']['stall_m_s']:.1f} at the worst case, against a limit of {limit('stall_speed_max_m_s'):g}.", "",
            "![Whole aircraft](../cad/iso.png)", "", "![Standing](../cad/standing.png)", "", "![Cruising](../cad/side.png)", "", "![From above](../cad/top.png)", "", "![Inside the pod](../cad/pod.png)"]
    return "\n".join(out) + "\n"


def views(places):
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    names = list(kit.PARTS)
    centre = [-250, 0, -60]
    labels = [("Wing, three pieces", mid("wing_skin_left", 0, 0.3, 1)), ("Rotor, 4 off: lifts and pulls", mid("motor_front_right")), ("Rear rotor on a post", mid("mount_rear_left")), ("Parachute", mid("parachute", 0, 0, 0.8)), ("Tail", mid("tailplane", 0, 0.6, 1)),
              ("Pod: battery and electronics", mid("pod", 0.5, -1, 0)), ("LiDAR and camera", mid("payload", 0.5, -1, -0.5)), ("Sliding leg, foam inside", mid("leg_guide_front_right")), ("Boom", mid("boom_right", -0.4))]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 900).parts(names), "iso", "Compact winged drone, level as in cruise. Front is to the right", labels)
    top = kit.Picture((0, 0, -1), (0, 1, 0), (centre[0], 0, 0), 1330, (1500, 1150)).parts(names)
    side = kit.Picture((0, 1, 0), (0, 0, 1), centre, 560, (1700, 850)).parts(names)
    stand = kit.Picture((0, 1, 0), tuple(UP), centre, 600, (1700, 850)).parts(names)
    for shape, _ in DISCS.values():
        for picture in (top, side, stand):
            picture.put(shape, "motor and propeller", 0.15)
    b = kit.BOXES
    front, rear = max(b[n][1][0] for n in names), min(b[n][0][0] for n in names)
    kit.one(top, "top", "From above. Front is to the right", [], [(vec(0, -seven.SPAN / 2, 0), vec(0, seven.SPAN / 2, 0), f"{seven.SPAN:.0f} span", (-1250, 0, 0)), (vec(rear, 0, 0), vec(front, 0, 0), f"{front - rear:.0f} long", (0, -1270, 0))])
    view = Part.makeCone(1, 400 * math.tan(math.radians(target("sensor_view_deg"))), 400, places["eye"], vec(0, 0, -1))
    side.put(view, "payload sensor", 0.15)
    kit.one(side, "side", "Cruising, from the right. Front is to the right. Blue: what the sensor sees", [("Front rotors", mid("motor_front_right")), ("Rear rotors", mid("motor_rear_right")), ("Parachute", mid("parachute")), ("LiDAR and camera", mid("payload")), ("Tail", mid("fin"))])
    line = [places["feet"][0] + LEVEL * a for a in (-250, 1700)]
    ground = Part.makeBox((line[1] - line[0]).Length, 2000, 4, vec(0, -1000, -4))
    ground.Placement = FreeCAD.Placement(line[0], FreeCAD.Rotation(vec(0, 1, 0), NEW["design"]["lean_deg"]))
    stand.put(ground, "printed tray")
    kit.one(stand, "standing", f"Standing, tipped back {NEW['design']['lean_deg']} degrees, rotors level", [("Sliding tail leg in its foam", mid("leg_foam_tail")), ("Sliding front legs", mid("leg_front_right")), ("LiDAR and camera", mid("payload")), ("Parachute", mid("parachute"))])
    inside = [n for n in names if n.startswith(("battery", "shelf", "pod_frame", "pod_hanger", "backbone", "saddle_middle", "payload")) or n in cad("equipment_places")]
    b = kit.BOXES["pod"]
    where = [(b[0][0] + b[1][0]) / 2, 0, (b[0][2] + b[1][2]) / 2 - 30]
    label = {"battery_1": "Main battery", "battery_backup": "Backup battery", "flight_controller": "Flight controller", "small_computer": "Small computer", "power_board": "Power board", "power_module": "Power module", "sensor_converter": "Sensor power", "video_link": "Radio", "rangefinder": "Height sensor", "payload": "LiDAR and camera"}
    kit.one(kit.Picture((-0.5, 1, -0.55), (0, 0, 1), where, 210).parts(inside, cut=box(b[0][0] - 30, b[1][0] + 30, -200, 200, -400, 40)), "pod", "Inside the pod, shell left out. Front is to the right", [(t, mid(n)) for n, t in label.items()])


def main():
    places, mass = balanced()
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    rows, more = check(mass, joints, overlaps, places)
    (HERE / "cad").mkdir(exist_ok=True)
    kit.CAD_FILE, kit.STEP_FILE = "compact/cad/compact.FCStd", "compact/cad/compact.step"
    kit.save_cad()

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, (float, np.floating)) else x
    bad = [j for j in joints if j["gap_mm"] > kit.TOUCH or j["contact_area_mm2"] <= 0]
    used = ("compact/drawing.json", "compact/design.json", "compact/requirements.json", "compact/build.py", "compact/sizing.py", "winged/build.py", "winged/design.json", "winged/guards.py", "winged/stress.json", "winged/shared_rotors.py", "winged/sizing.py", "cad/rev5/build.py", "design/parts.json")
    data = {"inputs": {f: kit.sha256(f) for f in used}, "cad_sha256": kit.sha256(kit.CAD_FILE), "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, **more,
            "joints": joints, "bad_joints": bad, "overlaps": overlaps, "pairs_checked": pairs}
    (HERE / "results" / "cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    text = page(rows, mass, more)
    (HERE / "results" / "cad.md").write_text(text)
    print(text.split("![Whole")[0])
    for j in bad:
        print("BAD JOINT", j["a"], j["b"], j["type"], "gap", j["gap_mm"], "contact", j["contact_area_mm2"])
    if "--no-views" not in sys.argv:
        views(places)


if __name__ == "__main__":
    self_test(next((a for a in sys.argv if a[:1].isdigit()), "1/1")) if "--self-test" in sys.argv else main()
