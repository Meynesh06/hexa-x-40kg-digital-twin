#!/usr/bin/env python3
"""Draw the winged drone from winged/results/sizing.json, weigh it and check that it fits together.

    /Applications/FreeCAD.app/Contents/Resources/bin/python winged/build.py [--no-views]

Writes winged/cad/ (FCStd, STEP, pictures) and winged/results/cad.json, cad.md.

mm and kg. x forward, y left, z up; the origin is the balance point, at the height of the wing's chord line. A first drawing:
bolts, glue, hinges and wires are allowances, not parts. Joints, gaps, overlaps and volumes are measured from the solids by the
same code as the six-rotor drawing, cad/rev5/build.py.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_spec = importlib.util.spec_from_file_location("kit", ROOT / "cad/rev5/build.py")
kit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kit)
np, Part, vec, box, rod, pipe = kit.np, kit.Part, kit.vec, kit.box, kit.rod, kit.pipe

R, D = (json.loads((HERE / f"{n}.json").read_text()) for n in ("requirements", "design"))
SIZED = json.loads((HERE / "results/sizing.json").read_text())["chosen"]["expected"]
BOXES_IN = json.loads((ROOT / "design/parts.json").read_text())
CAD = D["cad"]


def limit(name):
    return R[name]["value"]


def cad(name):
    return CAD[name]["value"]


SPAN, CHORD = 1000 * SIZED["span_m"], 1000 * SIZED["wing_area_m2"] / SIZED["span_m"]
BALANCE = D["assumptions"]["balance_point"]["value"]
NOSE_EDGE, TAIL_EDGE = BALANCE * CHORD, (BALANCE - 1) * CHORD           # x of the wing's front and back edges
MOTOR, PACK = D["lift_motors"][SIZED["motor"]], D["batteries"][SIZED["battery"]]
PROP = 1000 * MOTOR["propeller_m"]
MOTORS = {n: (1000 * x, 1000 * y) for n, (x, y) in zip(("front_left", "rear_right", "front_right", "rear_left", "nose", "tail"), SIZED["motors_at_m"])}
SKIN = cad("skin_layup")["thickness_mm"]
MASS = {}            # bought parts and allowances: kg and tolerance, by part name
UNDRAWN = []         # (what, kg, tolerance, x)


def made(name, shape, material, role="frame"):
    kit.add(name, shape, name, role, material)


def bought(name, shape, kg, tolerance, role="equipment"):
    kit.add(name, shape, name, role, bought="motor", structural=False)
    MASS[name] = (kg, tolerance)


def tube(name, size, start, end, material="carbon_tube", role="arm_tube"):
    made(name, pipe(size[0] / 2, size[1] / 2, vec(*start), vec(*end)), material, role)


# ---------------------------------------------------------------- aerofoil

def section(chord, inset=0.0, count=26):
    """NACA 4412 outline as points (distance back from the front edge, height). inset: the hollow inside the skin."""
    m, p, t = 0.04, 0.4, 0.12
    upper, lower = [], []
    for i in range(count + 1):
        x = (1 - math.cos(math.pi * i / count)) / 2
        half = 5 * t * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
        camber = m / p ** 2 * (2 * p * x - x * x) if x < p else m / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x * x)
        top, bottom = chord * (camber + half) - inset, chord * (camber - half) + inset
        if not inset or (top - bottom > 2 and chord * x > inset):
            upper.append((chord * x, top))
            lower.append((chord * x, bottom))
    if not inset:                      # a 1 mm thick back edge
        upper[-1], lower[-1] = (chord, 0.5), (chord, -0.5)
    return upper + [q for q in reversed(lower) if q not in upper]


def slab(points, front, y0, y1, z=0.0):
    """An aerofoil outline pulled along the span."""
    corners = [vec(front - a, y0, z + b) for a, b in points]
    return Part.Face(Part.makePolygon(corners + corners[:1])).extrude(vec(0, y1 - y0, 0))


def symmetric(chord, thickness, inset=0.0):
    """A plain tapered plate for the tail: flat faces, pointed ends."""
    h = thickness / 2 - inset
    a = inset * 4
    return [(a, 0), (chord * 0.25, h), (chord * 0.6, h), (chord - a * 1.5, 0), (chord * 0.6, -h), (chord * 0.25, -h)]


# ---------------------------------------------------------------- wing

SPAR_X = NOSE_EDGE - 0.30 * CHORD
CENTRE = cad("centre_section_half_mm")
BOOM_Y, BOOM_Z, BACK_Z = MOTORS["front_left"][1], cad("boom_z_mm"), cad("backbone_z_mm")
BOOM, BACK = cad("boom_tube_mm"), cad("backbone_tube_mm")


def spar_z():
    pts = section(CHORD)
    near = sorted(pts, key=lambda q: abs(q[0] - 0.30 * CHORD))[:2]
    return sum(q[1] for q in near) / 2


def wing():
    outer, inner = section(CHORD), section(CHORD, SKIN)
    z = spar_z()
    big, small = cad("spar_centre_tube_mm"), cad("spar_outer_tube_mm")
    tip, overlap = SPAN / 2, cad("spar_overlap_mm")
    tube("spar_centre", big, (SPAR_X, -CENTRE, z), (SPAR_X, CENTRE, z))
    panels = {"centre": (-CENTRE, CENTRE), "left": (CENTRE, tip), "right": (-tip, -CENTRE)}
    for name, (y0, y1) in panels.items():
        made(f"wing_skin_{name}", slab(outer, NOSE_EDGE, y0, y1).cut(slab(inner, NOSE_EDGE, y0 - 1, y1 + 1)), "skin", "cover")
    for side, s in (("left", 1), ("right", -1)):
        tube(f"spar_{side}", small, (SPAR_X, s * (CENTRE - overlap), z), (SPAR_X, s * tip, z))
        kit.join("spar_centre", f"spar_{side}", "slides in and is pinned")
    t = cad("rib_mm")
    ribs = [("centre", y0, spar) for spar, spots in (("centre", [-CENTRE, -BOOM_Y - t / 2, -t / 2, BOOM_Y - t / 2, CENTRE - t]),) for y0 in spots]
    for side, s in (("left", 1), ("right", -1)):
        spots = np.linspace(CENTRE, tip - t, cad("ribs_per_outer_wing"))
        ribs += [(side, y if s > 0 else -y - t, side) for y in spots]
    for i, (panel, y0, spar) in enumerate(ribs):
        name = f"rib_{panel}_{i}"
        hole = big if panel == "centre" else small
        made(name, slab(inner, NOSE_EDGE, y0, y0 + t).cut(rod(hole[0] / 2, vec(SPAR_X, y0 - 1, z), vec(SPAR_X, y0 + t + 1, z))), "rib", "equipment_tray")
        kit.join(name, f"wing_skin_{panel}", "bonded")
        kit.join(name, f"spar_{panel}", "bonded")
    for side, s in (("left", 1), ("right", -1)):       # the end ribs of the panels press together
        ends = [n for n in kit.PARTS if n.startswith("rib_") and abs(abs(edge(n, side)) - CENTRE) < 0.01]
        kit.join(*ends, "pressed together")
        rib = [n for n in kit.PARTS if n.startswith(f"rib_{side}")][1]
        b = kit.corners_of(kit.PARTS[rib]["shape"])
        face = b[1][1] if s > 0 else b[0][1]
        a, w, h = cad("servo_mm")
        zc = z
        bought(f"servo_{side}", box(-20 - a / 2, -20 + a / 2, *sorted((face, face + s * w)), zc - h / 2, zc + h / 2), *cad("servo_kg"))
        kit.join(rib, f"servo_{side}", "screwed")


def edge(name, side):
    b = kit.corners_of(kit.PARTS[name]["shape"])
    if name.startswith("rib_centre"):
        return b[1][1] if side == "left" else b[0][1]
    return (b[0][1] if side == "left" else b[1][1]) if name.startswith(f"rib_{side}") else 0


def under_wing(name, x, y, tube_size, z, length, width):
    """A block between the wing's lower skin and a tube, shaped to both."""
    whole = slab(section(CHORD), NOSE_EDGE, y - width, y + width)
    block = box(x - length / 2, x + length / 2, y - width / 2, y + width / 2, z, 25).cut([whole, rod(tube_size[0] / 2, vec(x - length, y, z), vec(x + length, y, z))])
    lowest = min(block.Solids, key=lambda s: s.CenterOfGravity.z)          # what is left above the wing is scrap
    made(name, lowest, "printed", "equipment_tray")


# ---------------------------------------------------------------- booms, backbone and motors

def mount(name, tube_name, x, y, z, outer):
    """A ring clamped on a tube with a flat pad on top for the motor."""
    r, wall, long, pad = outer / 2, cad("clamp_wall_mm"), cad("clamp_length_mm"), cad("motor_pad_mm")
    top = z + r + wall + cad("motor_rise_mm")
    shape = rod(r + wall, vec(x - long / 2, y, z), vec(x + long / 2, y, z)).fuse([
        box(x - long / 2, x + long / 2, y - 4, y + 4, z, top + pad[1]), box(x - pad[0] / 2, x + pad[0] / 2, y - pad[0] / 2, y + pad[0] / 2, top, top + pad[1])])
    made(name, shape.cut(rod(r, vec(x - long, y, z), vec(x + long, y, z))).removeSplitter(), kit.ALU)
    kit.join(name, tube_name, "clamped")
    return top + pad[1]


def lift_motors():
    size, high = cad("lift_motor_mm")
    kg = MOTOR["motor_kg"] + MOTOR["controller_kg"] + MOTOR["propeller_kg"]
    for where, (x, y) in MOTORS.items():
        on = "backbone_" + ("front" if where == "nose" else "rear") if y == 0 else "boom_" + where.split("_")[1]
        z, outer = (BACK_Z, BACK[0]) if y == 0 else (BOOM_Z, BOOM[0])
        top = mount(f"mount_{where}", on, x, y, z, outer)
        blade = box(x - PROP / 2, x + PROP / 2, y - 15, y + 15, top + high, top + high + 6)
        bought(f"motor_{where}", rod(size / 2, vec(x, y, top), vec(x, y, top + high)).fuse(blade), kg, 0.03 * kg, "motor")
        kit.join(f"mount_{where}", f"motor_{where}", "bolted")
        DISCS[f"lift propeller, {where}"] = (rod(PROP / 2, vec(x, y, top + high - 7), vec(x, y, top + high + 13)), (f"motor_{where}", f"mount_{where}"))


DISCS = {}


def booms():
    reach = MOTORS["front_left"][0] + 1000 * D["assumptions"]["boom_end_m"]["value"]
    for side, s in (("left", 1), ("right", -1)):
        y = s * BOOM_Y
        tube(f"boom_{side}", BOOM, (-reach, y, BOOM_Z), (reach, y, BOOM_Z))
        for end, x in (("front", 0.62 * NOSE_EDGE), ("rear", 0.5 * TAIL_EDGE)):
            name = f"saddle_{side}_{end}"
            under_wing(name, x, y, BOOM, BOOM_Z, *cad("saddle_mm"))
            kit.join(name, f"boom_{side}", "clamped")
            kit.join(name, "wing_skin_centre", "bolted")


def backbone():
    front, rear = cruise_x(), -1000 * SIZED["tail_arm_m"] - 0.75 * tail_chord()
    cuts = [front, front - (front - rear) / 3, front - 2 * (front - rear) / 3, rear]
    names = ("backbone_front", "backbone_middle", "backbone_rear")
    for name, a, b in zip(names, cuts, cuts[1:]):
        tube(name, BACK, (b, 0, BACK_Z), (a, 0, BACK_Z))
    half = cad("sleeve_half_mm")
    for i, x in enumerate(cuts[1:3]):
        tube(f"sleeve_{i + 1}", (BACK[1], BACK[1] - 3), (x - half, 0, BACK_Z), (x + half, 0, BACK_Z))
        for n in names[i:i + 2]:
            kit.join(f"sleeve_{i + 1}", n, "slides in and is pinned")
    kit.join(names[0], names[1], "pressed together")
    kit.join(names[1], names[2], "pressed together")
    for end, x in (("front", 0.62 * NOSE_EDGE), ("rear", 0.5 * TAIL_EDGE)):
        under_wing(f"saddle_middle_{end}", x, 0, BACK, BACK_Z, *cad("saddle_mm"))
        kit.join(f"saddle_middle_{end}", "backbone_middle", "clamped")
        kit.join(f"saddle_middle_{end}", "wing_skin_centre", "bolted")


def cruise_x():
    return MOTORS["nose"][0] + PROP / 2 + cad("propeller_gap_mm")      # the whole motor stands clear of the nose propeller


def cruise_motor():
    size, high = cad("cruise_motor_mm")
    x = cruise_x()
    kg = D["assumptions"]["cruise_unit_kg"]["value"]
    blade = box(x + high, x + high + 10, -15, 15, BACK_Z - cad("cruise_propeller_mm") / 2, BACK_Z + cad("cruise_propeller_mm") / 2)
    bought("cruise_motor", rod(size / 2, vec(x, 0, BACK_Z), vec(x + high, 0, BACK_Z)).fuse(blade), kg, 0.05 * kg, "motor")
    kit.join("cruise_motor", "backbone_front", "bolted to a plug")
    DISCS["cruise propeller"] = (rod(cad("cruise_propeller_mm") / 2, vec(x + high - 5, 0, BACK_Z), vec(x + high + 15, 0, BACK_Z)), ("cruise_motor",))


# ---------------------------------------------------------------- tail and legs

def tail_chord():
    return 1e6 * SIZED["tailplane_m2"] / cad("tailplane_span_mm")


def tail():
    c, span, t = tail_chord(), cad("tailplane_span_mm"), cad("tail_thickness_mm")
    front, z = -1000 * SIZED["tail_arm_m"] + c / 4, BACK_Z + BACK[0] / 2 + t / 2 + 4
    skin = cad("tail_skin_mm")
    solid = slab(symmetric(c, t), front, -span / 2, span / 2, z)
    made("tailplane", solid.cut(slab(symmetric(c, t, skin), front, -span / 2 - 1, span / 2 + 1, z)), "skin", "cover")
    long = 0.3 * c
    x = front - 0.42 * c
    made("tail_saddle", box(x - long / 2, x + long / 2, -BACK[0] / 2 - 6, BACK[0] / 2 + 6, BACK_Z, z - t / 2).cut(rod(BACK[0] / 2, vec(x - long, 0, BACK_Z), vec(x + long, 0, BACK_Z))), "printed", "equipment_tray")
    kit.join("tail_saddle", "backbone_rear", "clamped")
    kit.join("tail_saddle", "tailplane", "bolted")
    high = math.sqrt(1e6 * SIZED["fin_m2"] * 1.5)
    fc = 1e6 * SIZED["fin_m2"] / high
    base = z + t / 2
    outline = lambda inset: [vec(front - 0.42 * c + fc / 2 - a, b, base) for a, b in symmetric(fc, t, inset)]  # noqa: E731
    face = lambda p, h, lift=0: Part.Face(Part.makePolygon(p + p[:1])).translated(vec(0, 0, lift)).extrude(vec(0, 0, h))  # noqa: E731
    made("fin", face(outline(0), high).cut(face(outline(skin), high, skin)), "skin", "cover")
    kit.join("fin", "tailplane", "bonded")
    a, w, h = cad("servo_mm")
    for i, (sx, s) in enumerate(((x + 21, 1), (x + 21, -1), (x - 21, 1))):
        bought(f"servo_tail_{i + 1}", box(sx - a / 2, sx + a / 2, *sorted((s * (BACK[0] / 2 + 6), s * (BACK[0] / 2 + 6 + w))), z - t / 2 - h, z - t / 2), *cad("servo_kg"))
        kit.join("tail_saddle", f"servo_tail_{i + 1}", "screwed")


GROUND = cad("ground_z_mm")


def legs():
    outer, inner = cad("leg_tube_mm")
    long, wall = 30, cad("clamp_wall_mm")
    for side, s in (("left", 1), ("right", -1)):
        for end, x in (("front", cad("leg_x_mm")[0]), ("rear", cad("leg_x_mm")[1])):
            y, r = s * BOOM_Y, BOOM[0] / 2
            foot = BOOM_Z - r - wall - 25
            ring = rod(r + wall, vec(x - long / 2, y, BOOM_Z), vec(x + long / 2, y, BOOM_Z)).fuse(rod(outer / 2 + 2, vec(x, y, foot), vec(x, y, BOOM_Z - r)))
            shape = ring.cut([rod(r, vec(x - long, y, BOOM_Z), vec(x + long, y, BOOM_Z)), rod(outer / 2, vec(x, y, foot - 1), vec(x, y, foot + 25))])
            made(f"leg_clamp_{side}_{end}", shape, "printed", "equipment_tray")
            tube(f"leg_{side}_{end}", (outer, inner), (x, y, GROUND + 8), (x, y, foot + 25))
            made(f"foot_{side}_{end}", rod(18, vec(x, y, GROUND), vec(x, y, GROUND + 8)), "printed", "equipment_tray")
            kit.join(f"leg_clamp_{side}_{end}", f"boom_{side}", "clamped")
            kit.join(f"leg_clamp_{side}_{end}", f"leg_{side}_{end}", "bonded")
            kit.join(f"foot_{side}_{end}", f"leg_{side}_{end}", "bonded")


# ---------------------------------------------------------------- pod and equipment

def pod(shift):
    """Closed box under the backbone. The batteries slide out at the front once the cap is off. shift moves it to balance the aircraft."""
    wide, high, wall = cad("pod_inside_mm")[0], cad("pod_inside_mm")[1], cad("pod_wall_mm")
    pack = [s + 5 for s in cad("battery_mm")]            # length, width, height with the maker's tolerance
    gap, rear = 5, cad("pod_rear_length_mm")
    length = gap + pack[0] + gap + rear
    x1 = shift + length / 2
    x0 = x1 - length
    top = BACK_Z - BACK[0] / 2 - cad("pod_drop_mm")
    ceiling, floor = top - wall, top - wall - high
    under = floor - wall
    shell = box(x0 - wall, x1, -wide / 2 - wall, wide / 2 + wall, under, top).cut(box(x0, x1 + 1, -wide / 2, wide / 2, floor, ceiling))
    made("pod", shell, "skin", "cover")
    made("pod_cap", box(x1, x1 + wall, -wide / 2 - wall, wide / 2 + wall, under, top), "skin", "cover")
    kit.join("pod", "pod_cap", "quarter-turn, no tool")
    for end, x in (("front", x1 - 60), ("rear", x0 + 60)):
        long, w = 40, 44
        made(f"pod_hanger_{end}", box(x - long / 2, x + long / 2, -w / 2, w / 2, top, BACK_Z).cut(rod(BACK[0] / 2, vec(x - long, 0, BACK_Z), vec(x + long, 0, BACK_Z))), "printed", "equipment_tray")
        kit.join(f"pod_hanger_{end}", "backbone_middle", "clamped")
        kit.join(f"pod_hanger_{end}", "pod", "bolted")
    for i, s in enumerate((1, -1)):
        y = s * (pack[1] / 2 + 1)
        name = f"battery_{i + 1}"
        bought(name, box(x1 - gap - pack[0], x1 - gap, y - pack[1] / 2, y + pack[1] / 2, floor, floor + pack[2]), PACK["mass_kg"], PACK["mass_tolerance_kg"], "battery_pack")
        kit.join(name, "pod", "strapped")
    shelf = floor + cad("shelf_height_mm")
    made("shelf", box(x0, x0 + rear - 5, -wide / 2, wide / 2, shelf, shelf + 2), "rib", "equipment_tray")
    kit.join("shelf", "pod", "bonded")
    levels = {"floor": (floor, "pod"), "shelf": (shelf + 2, "shelf"), "under": (under, "pod")}
    for name, (key, level, dx, y, turned) in cad("equipment_places").items():
        p = BOXES_IN[key]
        a, b, h = p["size_mm"]
        a, b = (b, a) if turned else (a, b)
        z, on = levels[level]
        z0 = z - h if level == "under" else z
        bought(name, box(x0 + dx, x0 + dx + a, y - b / 2, y + b / 2, z0, z0 + h), p["mass_kg"], p.get("mass_tolerance_kg", 0.05 * p["mass_kg"]))
        kit.join(name, on, "screwed")
    a, b, t = cad("payload_plate_mm")
    made("payload_plate", box(-a / 2, a / 2, -b / 2, b / 2, under - t, under), "carbon_plate")
    kit.join("payload_plate", "pod", "bolted")
    ref = BOXES_IN["_reference_payload"]["size_mm"]
    kit.add("payload", box(-ref[0] / 2, ref[0] / 2, -ref[1] / 2, ref[1] / 2, under - t - ref[2], under - t), "payload", "payload", structural=False)
    MASS["payload"] = (limit("payload_mass_kg"), 0.0)
    kit.join("payload", "payload_plate", "two pins, no tool")
    return x0, x1


def antennas():
    p = BOXES_IN["gnss_antenna"]
    whole = slab(section(CHORD), NOSE_EDGE, -CENTRE, CENTRE)
    a, b, h = p["size_mm"]
    for i, (x, y) in enumerate(cad("antenna_places_mm")):
        shape = box(x - a / 2, x + a / 2, y - b / 2, y + b / 2, 20, 45 + h).cut(whole)
        bought(f"satellite_antenna_{i + 1}", max(shape.Solids, key=lambda s: s.CenterOfGravity.z), p["mass_kg"], 0.05 * p["mass_kg"])
        kit.join(f"satellite_antenna_{i + 1}", "wing_skin_centre", "screwed")


def build(shift):
    for store in (kit.PARTS, kit.BOLTS, MASS, DISCS):
        store.clear()
    kit.INTENDED.clear()
    UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    wing()
    booms()
    backbone()
    lift_motors()
    cruise_motor()
    tail()
    legs()
    ends = pod(shift)
    antennas()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return ends


# ---------------------------------------------------------------- measuring

MATERIALS = {**{k: v["density_kg_m3"] for k, v in cad("materials").items()}, "skin": cad("skin_layup")["kg_m2"] / cad("skin_layup")["thickness_mm"] * 1000,
             kit.ALU: 2700.0, "carbon_plate": kit.MATERIALS["carbon_plate"]["density_kg_m3"]}


def group(name):
    p = kit.PARTS[name]
    for key, label in (("wing_skin", "wing skins"), ("rib", "ribs"), ("spar", "spar tubes"), ("boom", "booms"), ("backbone", "backbone and sleeves"), ("sleeve", "backbone and sleeves"),
                       ("tailplane", "tail"), ("fin", "tail"), ("tail_saddle", "saddles and hangers"), ("saddle", "saddles and hangers"), ("pod_hanger", "saddles and hangers"), ("mount", "motor mounts"),
                       ("pod", "pod and shelf"), ("shelf", "pod and shelf"), ("leg", "landing legs"), ("foot", "landing legs"), ("motor_", "lift motors"), ("cruise_motor", "cruise motor"),
                       ("battery", "batteries"), ("payload_plate", "payload plate"), ("payload", "payload")):
        if name.startswith(key):
            return label
    assert p["bought"], name
    return "equipment"


def weigh():
    rows, moment = [], np.zeros(3)
    for n, p in kit.PARTS.items():
        if n in MASS:
            kg, tolerance = MASS[n]
        else:
            kg = p["shape"].Volume * MATERIALS[p["material"]] * 1e-9
            tolerance = cad("made_tolerance") * kg
        rows.append((n, group(n), kg, tolerance, list(p["shape"].CenterOfGravity)))
    for what, kg, tolerance, x in UNDRAWN:
        rows.append((what, "not drawn: " + what, kg, tolerance, [x, 0, 0]))
    total = sum(r[2] for r in rows)
    centre = sum(r[2] * np.array(r[4]) for r in rows) / total
    without = [r for r in rows if r[0] != "payload"]
    empty = sum(r[2] * np.array(r[4]) for r in without) / sum(r[2] for r in without)
    groups = {}
    for _, g, kg, *_ in rows:
        groups[g] = groups.get(g, 0) + kg
    return {"total_kg": total, "worst_case_kg": sum(r[2] + r[3] for r in rows), "balance_mm": centre.tolist(), "balance_without_payload_mm": empty.tolist(),
            "groups_kg": groups, "items": [{"name": n, "group": g, "kg": kg, "tolerance_kg": t, "at_mm": at} for n, g, kg, t, at in rows]}


def tube_stress():
    """Bending in each main tube by hand, MPa, with the safety factor. Motors at full thrust in the coldest air, the wing at its highest flight load."""
    def mpa(moment_nm, size):
        return moment_nm * 1000 / (math.pi / 32 * (size[0] ** 4 - size[1] ** 4) / size[0])
    factor, g = limit("strength_safety_factor"), 9.80665
    cold = kit.rev5.density_kg_m3(0, limit("temperature_min_c")) / kit.rev5.density_kg_m3(0, MOTOR["bench_temperature_c"])
    push = MOTOR["rows"][-1][0] / 1000 * g * cold
    ends = 0.62 * NOSE_EDGE, 0.5 * TAIL_EDGE                    # the saddles under the wing
    reach = {"booms": max(MOTORS["front_left"][0] - ends[0], ends[1] - MOTORS["rear_left"][0]), "backbone": max(MOTORS["nose"][0] - ends[0], ends[1] - MOTORS["tail"][0])}
    load = D["assumptions"]["load_factor"]["value"] * SIZED["takeoff_kg"] * g
    half = SPAN / 2000

    def wing_moment(y):                                         # elliptical lift beyond y, on one half; the wing's own weight is left out, which is cautious
        n = 400
        pts = [(y + (half - y) * (i + 0.5) / n) for i in range(n)]
        return sum(load / 2 * 4 / (math.pi * half) * math.sqrt(1 - (p / half) ** 2) * (p - y) * (half - y) / n for p in pts)
    return {"booms, motor at full thrust": mpa(factor * push * reach["booms"] / 1000, BOOM), "backbone, motor at full thrust": mpa(factor * push * reach["backbone"] / 1000, BACK),
            "wing spar at the middle": mpa(factor * wing_moment(0), cad("spar_centre_tube_mm")), "wing spar at the joint": mpa(factor * wing_moment(CENTRE / 1000), cad("spar_outer_tube_mm"))}


def pieces():
    """Longest side of each piece the aircraft comes apart into."""
    sets = {"wing centre with booms": ["wing_skin_centre", "boom_left", "boom_right"], "left wing": ["wing_skin_left", "spar_left"], "right wing": ["wing_skin_right", "spar_right"],
            "backbone, front": ["backbone_front"], "backbone, middle, with pod": ["backbone_middle", "pod"], "backbone, rear, with tail": ["backbone_rear", "tailplane"]}
    out = {}
    for name, parts in sets.items():
        b = np.array([kit.BOXES[p] for p in parts])
        out[name] = float((b[:, 1].max(0) - b[:, 0].min(0)).max())
    return out


def check(mass, joints, overlaps, pairs):
    """What the drawing must meet, as agreed before it was drawn. [(what, value, limit, passes)]"""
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
                d = disc.distToShape(shape)[0]
                gap, near = min((gap, near), (d, other))
        gaps[name] = {"gap_mm": float(gap), "nearest": near}
    worst = min(gaps, key=lambda k: gaps[k]["gap_mm"])
    blocked = []
    for n in ("battery_1", "battery_2"):               # forwards, with the cap off
        b = kit.BOXES[n]
        way = box(b[1][0] + 0.1, b[1][0] + 400, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] + 0.5, b[1][2] - 0.5)
        blocked += [f"{m} in front of {n}" for m in kit.PARTS if m not in (n, "pod_cap") and kit.box_gap(kit.corners_of(way), kit.BOXES[m]) == 0 and way.common(kit.PARTS[m]["shape"]).Volume > 1]
    b = kit.BOXES["payload"]
    way = box(b[0][0] + 0.5, b[1][0] - 0.5, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] - 300, b[0][2] - 0.1)
    blocked += [f"{m} under the payload" for m in kit.PARTS if m != "payload" and kit.box_gap(kit.corners_of(way), kit.BOXES[m]) == 0 and way.common(kit.PARTS[m]["shape"]).Volume > 1]
    long = pieces()
    reach = max(long, key=long.get)
    side = kit.BOXES["payload"][0][2] - GROUND
    stress = tube_stress()
    most = max(stress, key=stress.get)
    strength = D["assumptions"]["spar_strength_mpa"]["value"]
    rows = [("parts joined to the frame", f"{len(linked)} of {len(kit.PARTS)}" + (f"; loose: {', '.join(loose)}" if loose else ""), "all", not loose),
            ("overlapping parts", f"{len(overlaps)}" + (": " + ", ".join(f"{o['a']} and {o['b']}" for o in overlaps[:4]) if overlaps else ""), "0", not overlaps),
            ("worst-case weight, kg", f"{mass['worst_case_kg']:.2f}", f"at most {limit('takeoff_mass_max_kg'):g}", mass["worst_case_kg"] <= limit("takeoff_mass_max_kg")),
            ("balance point with payload, mm from the lift motors' centre", f"{mass['balance_mm'][0]:.1f} forward, {mass['balance_mm'][1]:.1f} left", "within 20", max(map(abs, mass["balance_mm"][:2])) <= 20),
            ("balance point without payload, mm", f"{mass['balance_without_payload_mm'][0]:.1f} forward, {mass['balance_without_payload_mm'][1]:.1f} left", "within 20", max(map(abs, mass["balance_without_payload_mm"][:2])) <= 20),
            ("smallest propeller gap, mm", f"{gaps[worst]['gap_mm']:.0f}, {worst} to {gaps[worst]['nearest']}", f"at least {cad('propeller_gap_mm'):g}", gaps[worst]["gap_mm"] >= cad("propeller_gap_mm") - 0.01),
            ("longest carried piece, m", f"{long[reach] / 1000:.2f}, {reach}", f"at most {limit('longest_carried_piece_m'):g}", long[reach] <= 1000 * limit("longest_carried_piece_m")),
            ("way out for batteries and payload", "clear" if not blocked else "; ".join(blocked), "clear, no tools", not blocked),
            ("highest tube bending stress by hand x 1.5, MPa", f"{stress[most]:.0f}, {most}", f"at most {strength:g}", stress[most] <= strength),
            ("payload above the ground, mm", f"{side:.0f}", "at least 50", side >= 50)]
    return rows, gaps, long


# ---------------------------------------------------------------- output

def page(rows, mass):
    s = SIZED["weights_kg"]
    out = ["# First drawing of the winged drone", "", "Generated by `winged/build.py`; do not edit. Bolts, glue, hinges and wires are allowances. Nothing has been stress-tested.", "",
           "| Check | Result | Needed | |", "|---|---|---|---|"] + [f"| {a} | {b} | {c} | {'passes' if ok else '**FAILS**'} |" for a, b, c, ok in rows]
    out += ["", "## Weight", "", "| Item | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in sorted(mass["groups_kg"].items(), key=lambda x: -x[1])]
    out += [f"| **Nominal** | **{mass['total_kg']:.2f}** |", f"| **Worst case** | **{mass['worst_case_kg']:.2f}** |", "",
            f"The sizing expected {SIZED['takeoff_kg']:.2f} kg, with batteries already at their heaviest.", "", "![From above](../cad/top.png)", "", "![From the front left](../cad/iso.png)", "", "![From the side](../cad/side.png)"]
    return "\n".join(out) + "\n"


def views():
    kit.OUT = HERE / "cad"
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    names = list(kit.PARTS)
    labels = [("Wing, three pieces", mid("wing_skin_left", 0, 0.3, 1)), ("Lift motor and propeller, 6 off", mid("motor_front_right")), ("Cruise propeller", mid("cruise_motor", 1)), ("Nose motor on the backbone", mid("motor_nose")),
              ("Tail motor", mid("motor_tail")), ("Tail", mid("tailplane", 0, 0.6, 1)), ("Pod: batteries and electronics", mid("pod", 0.6, -1, 0)), ("Payload", mid("payload", 0, -1, -0.5)), ("Boom", mid("boom_right", -0.7))]
    centre = [(kit.BOXES["backbone_front"][1][0] + kit.BOXES["backbone_rear"][0][0]) / 2, 0, -150]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 1500).parts(names), "iso", "Winged drone, first drawing. Front is to the right", labels)
    discs = kit.Picture((0, 0, -1), (0, 1, 0), (centre[0], 0, 0), 1750, (1500, 1100)).parts(names)
    for shape, _ in DISCS.values():
        discs.put(shape, "motor and propeller", 0.15)
    f, r = kit.BOXES["cruise_motor"][1][0], kit.BOXES["backbone_rear"][0][0]
    kit.one(discs, "top", "From above. Front is to the right", [], [(vec(0, -SPAN / 2, 0), vec(0, SPAN / 2, 0), f"{SPAN:.0f} span", (-2050, 0, 0)), (vec(r, 0, 0), vec(f, 0, 0), f"{f - r:.0f} long", (0, -1690, 0))])
    see = lambda n: 0.25 if n.startswith(("pod", "wing_skin")) and "hanger" not in n else 1.0  # noqa: E731
    kit.one(kit.Picture((0, 1, 0), (0, 0, 1), (centre[0], 0, -150), 1300, (1600, 700)).parts(names, opacity=see), "side", "From the right. Front is to the right; pod and wing shown clear",
            [("Batteries", mid("battery_1")), ("Electronics", mid("companion_computer")), ("Payload", mid("payload", 0, -1, -0.6)), ("Tail motor", mid("motor_tail")), ("Cruise motor", mid("cruise_motor")), ("Fin", mid("fin"))])


def main():
    shift = 0.0
    for _ in range(3):                                  # move the pod until the aircraft balances over the lift motors' centre
        ends = build(shift)
        mass = weigh()
        if abs(mass["balance_mm"][0]) < 0.5:
            break
        moved = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf")) or i["name"] in cad("equipment_places"))
        shift -= mass["balance_mm"][0] * mass["total_kg"] / moved
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    rows, gaps, long = check(mass, joints, overlaps, pairs)
    kit.CAD_FILE, kit.STEP_FILE = "winged/cad/winged.FCStd", "winged/cad/winged.step"
    kit.save_cad()
    out = HERE / "results"

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, float) else x
    data = {"inputs": {f: kit.sha256(f) for f in ("winged/design.json", "winged/requirements.json", "winged/results/sizing.json", "winged/build.py", "cad/rev5/build.py", "design/parts.json")},
            "cad_sha256": kit.sha256(kit.CAD_FILE), "pod_mm": ends, "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, "tube_stress_mpa": tube_stress(), "propeller_gaps": gaps, "pieces_mm": long,
            "joints": joints, "bad_joints": [j for j in joints if j["gap_mm"] > kit.TOUCH or j["contact_area_mm2"] <= 0], "overlaps": overlaps, "pairs_checked": pairs}
    (out / "cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    (out / "cad.md").write_text(page(rows, mass))
    print(page(rows, mass).split("The sizing expected")[0])
    for j in data["bad_joints"]:
        print("BAD JOINT", j["a"], j["b"], j["type"], "gap", j["gap_mm"], "contact", j["contact_area_mm2"])
    if "--no-views" not in sys.argv:
        views()


if __name__ == "__main__":
    main()
