#!/usr/bin/env python3
"""Draw the four-rotor winged drone from winged/shared_design.json, weigh it and check it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python winged/shared_build.py [--no-views]

Writes winged/cad/shared.FCStd, shared.step, shared_*.png and winged/results/shared_cad.json, shared_cad.md.

mm and kg. The aircraft is drawn level, as in cruise: x forward, y left, z up. Standing and hovering, it is tipped back by the rotor
lean, so that "up" is the direction UP. Wing, tail, weighing and joint measuring are reused from winged/build.py, with this design's
dimensions put in their place.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parents[2]      # winged/, for everything the loop may not change
sys.path.insert(0, str(HERE))
import shared_rotors  # noqa: E402

_spec = importlib.util.spec_from_file_location("seven", HERE / "build.py")
seven = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seven)
kit, np, Part, vec, box, rod = seven.kit, seven.np, seven.Part, seven.vec, seven.box, seven.rod

NEW = json.loads((Path(__file__).resolve().parent / "shared_design.json").read_text())
FLOWN = shared_rotors.fly(NEW["design"])
ROTOR = shared_rotors.FITTED[NEW["design"]["rotor"]]
PROP = 2000 * ROTOR.radius
LEAN = math.radians(NEW["design"]["lean_deg"])
UP = vec(math.sin(LEAN), 0, math.cos(LEAN))              # straight up when standing or hovering; also the rotor axes
LEVEL = vec(math.cos(LEAN), 0, -math.sin(LEAN))          # forwards along the ground when standing

# Put this design's numbers where winged/build.py looks for its own.
seven.CAD = {**seven.CAD, **NEW["cad"]}
cad = seven.cad
seven.SIZED = {"span_m": NEW["design"]["span_m"], "wing_area_m2": FLOWN["wing_area_m2"], "tail_arm_m": FLOWN["tail_arm_m"], "tailplane_m2": FLOWN["tailplane_m2"], "fin_m2": FLOWN["fin_m2"], "takeoff_kg": FLOWN["takeoff_kg"], "weights_kg": FLOWN["weights_kg"]}
seven.SPAN, seven.CHORD = 1000 * NEW["design"]["span_m"], 1000 * FLOWN["wing_area_m2"] / NEW["design"]["span_m"]
seven.NOSE_EDGE, seven.TAIL_EDGE = seven.BALANCE * seven.CHORD, (seven.BALANCE - 1) * seven.CHORD
seven.SPAR_X, seven.CENTRE = seven.NOSE_EDGE - 0.30 * seven.CHORD, cad("centre_section_half_mm")
seven.BOOM_Z, seven.BACK_Z, seven.BOOM, seven.BACK = cad("boom_z_mm"), cad("backbone_z_mm"), cad("boom_tube_mm"), cad("backbone_tube_mm")
seven.BOOM_Y = 1000 * shared_rotors.sizing.given("body_width_m") / 2 + cad("propeller_gap_mm") + PROP / 2
BOOM_Y, BOOM_Z, BACK_Z, BOOM, BACK = seven.BOOM_Y, seven.BOOM_Z, seven.BACK_Z, seven.BOOM, seven.BACK
made, bought, tube, MASS, DISCS = seven.made, seven.bought, seven.tube, seven.MASS, seven.DISCS
PACK = shared_rotors.sizing.D["batteries"][NEW["design"]["battery"]]
HUBS = {}
BENCH_C = shared_rotors.sizing.D["lift_motors"][NEW["design"]["rotor"].split("_")[0]]["bench_temperature_c"]


def target(name):
    return NEW["targets"][name]["value"]


def along(point, direction):
    return point.dot(direction)


# ---------------------------------------------------------------- rotors on leaning posts

def rotor_reach():
    """x of the rear hubs, set by the gap to the wing's back edge. The front hubs are placed to balance the hover."""
    return seven.TAIL_EDGE - cad("rotor_behind_wing_mm") - PROP / 2 * math.cos(LEAN)


def post(name, side, y, hub_x, length):
    """A ring on the boom, a post leaning with the rotor and a pad square to it. Returns the boom position under the ring."""
    r, wall, long = BOOM[0] / 2, cad("clamp_wall_mm"), cad("clamp_length_mm")
    size, high = cad("lift_motor_mm")
    pad, thick = cad("pad_mm")
    total = r + wall + length + thick                    # from the boom's middle to the motor's foot, along the lean
    hub = total + high
    x = hub_x - hub * UP.x
    base = vec(x, y, BOOM_Z)
    outer, inner = cad("post_tube_mm")
    foot = base + UP * total
    ring = rod(r + wall, vec(x - long / 2, y, BOOM_Z), vec(x + long / 2, y, BOOM_Z))
    solid = ring.fuse([rod(outer / 2, base, base + UP * (total - thick)), rod(pad / 2, foot - UP * thick, foot)])
    hollow = rod(inner / 2, base + UP * (r + wall + 9), foot + UP)
    made(f"mount_{name}", solid.cut([hollow, rod(r, vec(x - 200, y, BOOM_Z), vec(x + 200, y, BOOM_Z))]).removeSplitter(), kit.ALU)
    kit.join(f"mount_{name}", f"boom_{side}", "clamped")
    kg = ROTOR.motor_kg + ROTOR.controller_kg + ROTOR.propeller_kg
    top = foot + UP * high
    blade = Part.makeBox(PROP, 30, 6, vec(-PROP / 2, -15, 0))
    blade.Placement = FreeCAD.Placement(top, FreeCAD.Rotation(vec(0, 1, 0), NEW["design"]["lean_deg"]))
    bought(f"motor_{name}", rod(size / 2, foot, top).fuse(blade), kg, 0.03 * kg, "motor")
    kit.join(f"mount_{name}", f"motor_{name}", "bolted")
    DISCS[f"rotor, {name.replace('_', ' ')}"] = (rod(PROP / 2, top - UP * 7, top + UP * 13), (f"motor_{name}", f"mount_{name}"))
    HUBS[name] = top
    return x


def wrapped(name, x, y, size, z, length, width):
    """A block between the wing's lower skin and a tube, going right round the tube, square below it with the lower corners taken off."""
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, y - width, y + width)
    r, wrap = size[0] / 2, cad("saddle_wrap_mm")
    block = box(x - length / 2, x + length / 2, y - width / 2, y + width / 2, z, 25).cut(whole)
    low, side, cut = z - r - wrap, max(width / 2, r + wrap), 0.55 * r
    under = [vec(0, y - side, z), vec(0, y - side, low + cut), vec(0, y - side + cut, low), vec(0, y + side - cut, low), vec(0, y + side, low + cut), vec(0, y + side, z)]
    under = Part.Face(Part.makePolygon(under + under[:1])).extrude(vec(length, 0, 0)).translated(vec(x - length / 2, 0, 0))
    block = min(block.Solids, key=lambda s: s.CenterOfGravity.z).fuse(under)
    made(name, block.cut(rod(r, vec(x - length, y, z), vec(x + length, y, z))).removeSplitter(), "printed", "equipment_tray")


def rotors_and_booms(front_hub_x):
    ends = {}
    rear = rotor_reach()
    for side, s in (("left", 1), ("right", -1)):
        y = s * BOOM_Y
        spots = {}
        for end, hub_x, length in (("front", front_hub_x, cad("front_post_mm")), ("rear", rear, cad("rear_post_mm"))):
            r, wall, high, thick = BOOM[0] / 2, cad("clamp_wall_mm"), cad("lift_motor_mm")[1], cad("pad_mm")[1]
            spots[end] = hub_x - (r + wall + length + thick + high) * UP.x
        a, b = spots["rear"] - cad("motor_edge_mm"), spots["front"] + cad("motor_edge_mm")
        tube(f"boom_{side}", BOOM, (a, y, BOOM_Z), (b, y, BOOM_Z))
        for end, hub_x, length in (("front", front_hub_x, cad("front_post_mm")), ("rear", rear, cad("rear_post_mm"))):
            post(f"{end}_{side}", side, y, hub_x, length)
        for end, x in (("front", 0.62 * seven.NOSE_EDGE), ("rear", 0.5 * seven.TAIL_EDGE)):
            name = f"saddle_{side}_{end}"
            wrapped(name, x, y, BOOM, BOOM_Z, *cad("saddle_mm" if end == "front" else "rear_saddle_mm"))
            kit.join(name, f"boom_{side}", "clamped")
            kit.join(name, "wing_skin_centre", "bolted")
        ends[side] = (a, b)
    return ends


# ---------------------------------------------------------------- tail tube, legs, pod and parachute

def wing():
    """As in winged/build.py, with stronger cloth and ribs in the centre, and spar tubes of one sold size joined by a metal sleeve inside."""
    c, skin = seven.CHORD, seven.SKIN
    outer, inner, z = seven.section(c), seven.section(c, skin), seven.spar_z()
    size, tip, half, t = cad("spar_centre_tube_mm"), seven.SPAN / 2, seven.CENTRE, cad("rib_mm")
    x, slab = seven.SPAR_X, seven.slab
    tube("spar_centre", size, (x, -half, z), (x, half, z))
    for name, (y0, y1) in {"centre": (-half, half), "left": (half, tip), "right": (-tip, -half)}.items():
        made(f"wing_skin_{name}", slab(outer, seven.NOSE_EDGE, y0, y1).cut(slab(inner, seven.NOSE_EDGE, y0 - 1, y1 + 1)), cad("centre_skin") if name == "centre" else "skin", "cover")
    long, bore = cad("spar_sleeve_mm")
    for side, s in (("left", 1), ("right", -1)):
        tube(f"spar_{side}", size, (x, s * half, z), (x, s * tip, z))
        made(f"spar_sleeve_{side}", seven.pipe(size[1] / 2, bore / 2, vec(x, s * (half - long / 2), z), vec(x, s * (half + long / 2), z)), kit.ALU)
        kit.join(f"spar_sleeve_{side}", "spar_centre", "slides in and is pinned")
        kit.join(f"spar_sleeve_{side}", f"spar_{side}", "slides in and is pinned")
    apart = cad("rib_pair_mm") / 2                           # two ribs under each saddle, one near each of its sides
    places = [("centre", y) for y in (-half, -BOOM_Y - apart - t / 2, -BOOM_Y + apart - t / 2, -apart - t / 2, apart - t / 2, BOOM_Y - apart - t / 2, BOOM_Y + apart - t / 2, half - t)]
    for side, s in (("left", 1), ("right", -1)):
        places += [(side, y if s > 0 else -y - t) for y in np.linspace(half, tip - t, cad("ribs_per_outer_wing"))]
    for i, (panel, y0) in enumerate(places):
        name = f"rib_{panel}_{i}"
        made(name, slab(inner, seven.NOSE_EDGE, y0, y0 + t).cut(rod(size[0] / 2, vec(x, y0 - 1, z), vec(x, y0 + t + 1, z))), cad("centre_rib") if panel == "centre" else "rib", "equipment_tray")
        kit.join(name, f"wing_skin_{panel}", "bonded")
        kit.join(name, f"spar_{panel}", "bonded")
    for side, s in (("left", 1), ("right", -1)):
        ends = [n for n in kit.PARTS if n.startswith("rib_") and abs(abs(seven.edge(n, side)) - half) < 0.01]
        kit.join(*ends, "pressed together")
        rib = [n for n in kit.PARTS if n.startswith(f"rib_{side}")][1]
        b = kit.corners_of(kit.PARTS[rib]["shape"])
        face = b[1][1] if s > 0 else b[0][1]
        a, w, h = cad("servo_mm")
        bought(f"servo_{side}", box(-20 - a / 2, -20 + a / 2, *sorted((face, face + s * w)), z - h / 2, z + h / 2), *cad("servo_kg"))
        kit.join(rib, f"servo_{side}", "screwed")


def even_fin():
    """The fin's skin drawn equally thick all round; winged/build.py thins it towards the front and back edges."""
    fin, skin = kit.PARTS["fin"], cad("tail_skin_mm")
    foot = min((f for f in fin["shape"].Faces if abs(f.normalAt(0, 0).z) > 0.99), key=lambda f: f.CenterOfMass.z)
    high = fin["shape"].BoundBox.ZLength
    inside = foot.makeOffset2D(-skin, 2)
    fin["shape"] = foot.extrude(vec(0, 0, high)).cut(inside.extrude(vec(0, 0, high)).translated(vec(0, 0, skin)))


def tail_tube():
    front, rear = cad("tail_tube_mm")
    tube("backbone_rear", BACK, (rear, 0, BACK_Z), (front, 0, BACK_Z))
    for end, x in (("front", cad("tail_saddle_at_mm")[0]), ("rear", cad("tail_saddle_at_mm")[1])):      # the pod's front hanger goes ahead of the front saddle
        wrapped(f"saddle_middle_{end}", x, 0, BACK, BACK_Z, cad("tail_saddle_mm")[0 if end == "front" else 1], cad("tail_saddle_mm")[2])
        kit.join(f"saddle_middle_{end}", "backbone_rear", "clamped")
        kit.join(f"saddle_middle_{end}", "wing_skin_centre", "bolted")


def placed(shape, origin, along_it, across):
    """A shape drawn with x along, y across and z out of a strip, put where the strip is."""
    out = along_it.cross(across)
    shape = shape.copy()
    shape.Placement = FreeCAD.Placement(FreeCAD.Matrix(along_it.x, across.x, out.x, origin.x, along_it.y, across.y, out.y, origin.y, along_it.z, across.z, out.z, origin.z, 0, 0, 0, 1))
    return shape


def leg(name, on, x, y, z, size, length):
    """An upright clamped to a tube, standing on the middle of one flat glass-fibre strip with a post under each end.
    The strip bends between its posts and is the spring. Returns the ground under the leg."""
    outer, inner = cad("leg_tube_mm")
    long, wall, deep = cad("leg_clamp_mm")
    r = size / 2
    base, ground = vec(x, y, z), vec(x, y, z) - UP * length
    half, thick = cad("strip_mm")
    root, tip = cad("strip_width_mm")
    over, high = cad("strip_height_mm"), cad("strip_plate_mm")
    top = ground + UP * over                                # upper face of the strip
    way, across, ends = (vec(0, 1, 0), LEVEL * -1, ("left", "right")) if name == "tail" else (LEVEL, vec(0, 1, 0), ("ahead", "behind"))      # sideways under the tail, which slopes down
    big, under = cad("post_foot_mm")[0] / 2, cad("post_foot_mm")[1]
    edge = [(23, root / 2), (half - 2 * big - 8, tip / 2), (half - 2 * big, big), (half, big)]      # tapered, with a pad as wide as the post at each end
    outline = [vec(a, -w, -thick) for a, w in edge]
    outline += [vec(a, w, -thick) for a, w in reversed(edge)] + [vec(-a, w, -thick) for a, w in edge] + [vec(-a, -w, -thick) for a, w in reversed(edge)]
    strip = f"leg_strip_{name}"
    made(strip, placed(Part.Face(Part.makePolygon(outline + outline[:1])).extrude(vec(0, 0, thick)), top, way, across), "glass_strip", "arm_tube")
    for word, s in zip(ends, (1, -1)):
        at = top + way * (s * (half - big)) - UP * thick
        post = rod(big, at, at - UP * (over - thick)).cut(rod(big - under, at - UP * 4, at - UP * over))      # a cup, open at the ground
        made(f"foot_{name}_{word}", post, "printed", "equipment_tray")
        kit.join(f"foot_{name}_{word}", strip, "bolted")
    start = (r + wall + outer / 2 * math.sin(LEAN)) / math.cos(LEAN)      # the leaning leg's top corner stays clear of the tube
    ring = rod(r + wall, vec(x - long / 2, y, z), vec(x + long / 2, y, z))
    cheek = cad("leg_cheek_mm")
    if name != "tail":                                    # a block under the tube takes a sideways push on the foot
        ring = ring.fuse(box(x - long / 2, x + long / 2, y - r - wall, y + r + wall, z - r - cheek, z))
    bore = rod(r, vec(x - 200, y, z), vec(x + 200, y, z))
    plate = placed(box(-22, 22, -root / 2 + 4, root / 2 - 4, 0, high), top, way, across)
    if name == "tail":                                     # so short that clamp and plate are one block
        block = ring.fuse([rod(8, base, top), plate]).cut(bore)
        made("leg_clamp_tail", max(block.removeSplitter().Solids, key=lambda q: q.Volume), kit.ALU, "equipment_tray")
        holder = "leg_clamp_tail"
    else:
        socket = start + deep
        shape = ring.fuse(rod(outer / 2 + wall, base, base - UP * socket)).cut([bore, rod(outer / 2, base - UP * start, base - UP * (socket + 1))])
        made(f"leg_clamp_{name}", max(shape.removeSplitter().Solids, key=lambda q: q.Volume), kit.ALU, "equipment_tray")
        seat = top + UP * high
        made(f"leg_{name}", seven.pipe(outer / 2, inner / 2, base - UP * start, seat), "carbon_tube", "arm_tube")
        holder = f"leg_shoe_{name}"
        shoe = plate.fuse(rod(outer / 2 + 2.5, top, seat + UP * deep)).cut(rod(outer / 2, seat, seat + UP * 200))
        made(holder, shoe.removeSplitter(), kit.ALU, "equipment_tray")
        kit.join(f"leg_clamp_{name}", f"leg_{name}", "bonded")
        kit.join(holder, f"leg_{name}", "bonded")
    kit.join(f"leg_clamp_{name}", on, "clamped")
    kit.join(holder, strip, "bolted")
    return ground


def legs():
    x, high = cad("tail_skid_mm")
    back = leg("tail", "backbone_rear", x, 0, BACK_Z, BACK[0], BACK[0] / 2 + high)
    level = along(back, UP)                                # the ground, measured along UP
    feet = [back]
    for side, s in (("left", 1), ("right", -1)):
        base = vec(cad("front_leg_x_mm"), s * BOOM_Y, BOOM_Z)
        feet.append(leg(f"front_{side}", f"boom_{side}", base.x, base.y, base.z, BOOM[0], along(base, UP) - level))
    return level, feet


def pod(shift):
    wide, high = cad("pod_inside_mm")
    wall, bay, rear = cad("pod_wall_mm"), cad("pod_battery_bay_mm"), cad("pod_rear_length_mm")
    x1 = cad("pod_front_mm") + shift
    x0 = x1 - bay - rear
    top = BACK_Z - BACK[0] / 2 - cad("pod_drop_mm")
    ceiling, floor = top - wall, top - wall - high
    under = floor - wall
    shell = box(x0 - wall, x1, -wide / 2 - wall, wide / 2 + wall, under, top).cut(box(x0, x1 + 1, -wide / 2, wide / 2, floor, ceiling))
    made("pod", shell, cad("pod_skin"), "cover")
    made("pod_cap", box(x1, x1 + wall, -wide / 2 - wall, wide / 2 + wall, under, top), "skin", "cover")
    kit.join("pod", "pod_cap", "quarter-turn, no tool")
    front_of_tube = cad("tail_tube_mm")[0]
    frame = cad("pod_frame_mm")
    at = {"front": x0 + cad("pod_frame_at_mm"), "rear": x0}      # one between the boxes, one against the back wall
    for end, x in at.items():
        made(f"pod_frame_{end}", box(x, x + frame, -wide / 2, wide / 2, floor, ceiling), cad("pod_frame"), "equipment_tray")
        kit.join(f"pod_frame_{end}", "pod", "bonded")
    half = cad("hanger_mm")[1] / 2
    for end, x in (("front", at["front"] + frame / 2), ("rear", x0 + cad("hanger_mm")[0] / 2 - 2)):
        long = cad("hanger_mm")[0] / 2
        made(f"pod_hanger_{end}", box(x - long, x + long, -half, half, top, BACK_Z).cut(rod(BACK[0] / 2, vec(x - 90, 0, BACK_Z), vec(x + 90, 0, BACK_Z))), "printed", "equipment_tray")
        kit.join(f"pod_hanger_{end}", "backbone_rear", "clamped")
        kit.join(f"pod_hanger_{end}", "pod", "bolted")
    a, b, h = (s + 5 for s in cad("battery_mm"))
    side = -b / 2 + cad("battery_aside_mm")                 # near the middle, so that a hard landing does not twist the tail tube
    bought("battery_1", box(x1 - 5 - a, x1 - 5, side, side + b, floor, floor + h), PACK["mass_kg"], PACK["mass_tolerance_kg"], "battery_pack")
    kit.join("battery_1", "pod", "strapped")
    kg, _, _, _ = shared_rotors.CHOICES["backup_battery_kg"]
    main = b
    a, b, h = cad("backup_battery_mm")
    bought("battery_backup", box(x1 - 5 - a, x1 - 5, side + main + 3, side + main + 3 + b, floor, floor + h), kg, 0.02, "battery_pack")
    kit.join("battery_backup", "pod", "strapped")
    shelf = floor + cad("shelf_height_mm")
    for end, a, b in (("rear", x0 + frame, at["front"]), ("front", at["front"] + frame, 2 * at["front"] - x0)):      # two alike
        made(f"shelf_{end}", box(a, b, -wide / 2, wide / 2, shelf, shelf + 2), cad("shelf_skin"), "equipment_tray")
        kit.join(f"shelf_{end}", "pod", "bonded")
        kit.join(f"shelf_{end}", "pod_frame_front", "bonded")
    kit.join("shelf_rear", "pod_frame_rear", "bonded")
    levels = {"floor": (floor, "pod"), "shelf": (shelf + 2, "shelf"), "under": (under, "pod")}
    for name, (key, level, dx, y, turned) in cad("equipment_places").items():
        p = seven.BOXES_IN[key]
        a, b, h = p["size_mm"]
        z, on = levels[level]
        z0 = z - h if level == "under" else z
        bought(name, box(x0 + dx, x0 + dx + a, y - b / 2, y + b / 2, z0, z0 + h), p["mass_kg"], p.get("mass_tolerance_kg", 0.05 * p["mass_kg"]))
        if on == "shelf":
            on = "shelf_rear" if x0 + dx < at["front"] else "shelf_front"
        kit.join(name, on, "screwed")
    a, b, t = cad("payload_plate_mm")
    made("payload_plate", box(-a / 2, a / 2, -b / 2, b / 2, under - t, under), "carbon_plate")
    kit.join("payload_plate", "pod", "bolted")
    ref = seven.BOXES_IN["_reference_payload"]["size_mm"]
    kit.add("payload", box(-ref[0] / 2, ref[0] / 2, -ref[1] / 2, ref[1] / 2, under - t - ref[2], under - t), "payload", "payload", structural=False)
    MASS["payload"] = (seven.limit("payload_mass_kg"), 0.0)
    kit.join("payload", "payload_plate", "two pins, no tool")
    return vec(0, 0, under - t)


def parachute():
    """A canister on the wing over the balance point, pointing straight up when hovering."""
    across, long = cad("parachute_mm")
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -200, 200)
    start = vec(0, 0, 0) + UP * 75
    wall = cad("seat_wall_mm")                               # a cup, open towards the wing
    seat = rod(across / 2 - 8, vec(0, 0, 0), start).cut([whole, rod(across / 2 - 8 - wall, vec(0, 0, 0) - UP * 60, start - UP * wall)])
    made("saddle_parachute", max(seat.Solids, key=lambda s: s.CenterOfGravity.dot(UP)), "printed", "equipment_tray")
    value, worst, _, _ = shared_rotors.CHOICES["parachute_kg"]
    bought("parachute", rod(across / 2, start, start + UP * long), value, worst - value)
    kit.join("saddle_parachute", "wing_skin_centre", "bolted")
    kit.join("saddle_parachute", "parachute", "bolted")
    return start + UP * long


def build(shift, front_hub_x):
    for store in (kit.PARTS, kit.BOLTS, MASS, DISCS, HUBS):
        store.clear()
    kit.INTENDED.clear()
    seven.UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    wing()
    booms = rotors_and_booms(front_hub_x)
    tail_tube()
    seven.tail()
    even_fin()
    ground, feet = legs()
    hook = pod(shift)
    mouth = parachute()
    seven.antennas()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return {"booms": booms, "ground": ground, "feet": feet, "hook": hook, "mouth": mouth}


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


def tube_stress(places):
    """winged/build.py's hand check, with this design's booms. The tail tube carries no motor, so its row is left out."""
    a, b = places["booms"]["left"]
    seven.MOTORS = {"front_left": (b, 0), "rear_left": (a, 0), "nose": (0.62 * seven.NOSE_EDGE, 0), "tail": (0.5 * seven.TAIL_EDGE, 0)}
    seven.MOTOR = {**seven.MOTOR, "rows": ROTOR.rows, "bench_temperature_c": BENCH_C}
    return {k: v for k, v in seven.tube_stress().items() if not k.startswith("backbone")}


def pieces(places):
    b = kit.BOXES
    size = lambda *names: float((np.max([b[n][1] for n in names], 0) - np.min([b[n][0] for n in names], 0)).max())  # noqa: E731
    a, c = places["booms"]["left"]
    c = max(c, HUBS["front_left"].x + cad("lift_motor_mm")[0] / 2 * math.cos(LEAN))      # the front motor overhangs the tube
    return {"wing centre": size("wing_skin_centre"), "left wing with its spar": size("wing_skin_left", "spar_left"), "right wing with its spar": size("wing_skin_right", "spar_right"),
            "boom with its motors, propellers off": c - a, "tail with its tube": size("backbone_rear", "tailplane"), "pod": size("pod"), "front leg": (kit.PARTS["leg_front_left"]["shape"].Volume / (math.pi / 4 * (cad("leg_tube_mm")[0] ** 2 - cad("leg_tube_mm")[1] ** 2)))}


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
    middle = sum((along(h, LEVEL) for h in HUBS.values())) / len(HUBS)
    hover = {k: along(c, LEVEL) - middle for k, c in (("with", full), ("without", empty))}
    low = min(along(h, UP) for h in HUBS.values()) - ground      # the discs are level when standing
    tips = {k: tip_over(c, places["feet"], ground) for k, c in (("with", full), ("without", empty))}
    heights = {}
    for n, p in kit.PARTS.items():
        if not n.startswith(("leg", "foot")):
            turned = p["shape"].copy()
            turned.rotate(vec(0, 0, 0), vec(0, 1, 0), -NEW["design"]["lean_deg"])
            heights[n] = turned.BoundBox.ZMin - ground
    lowest = min(heights, key=heights.get)
    b = kit.BOXES["battery_1"]
    way = box(b[1][0] + 0.1, b[1][0] + 400, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] + 0.5, b[1][2] - 0.5)
    blocked = [f"{m} in front of the battery" for m in free(way, ("pod_cap", "battery_1"))]
    b = kit.BOXES["payload"]
    way = box(b[0][0] + 0.5, b[1][0] - 0.5, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] - 250, b[0][2] - 0.1)
    blocked += [f"{m} under the payload" for m in free(way, ("payload",))]
    swing, hook = target("cable_swing_deg"), places["hook"]
    cable = {}
    for state, down in (("hovering", UP * -1), ("cruising", vec(0, 0, -1))):       # a cone below the hook, as long as the aircraft is
        long = 1500
        cone = Part.makeCone(1, long * math.tan(math.radians(swing)), long, hook + down * 2, down)
        cable[state] = free(cone, ("payload", "payload_plate"))
    across, reach = cad("parachute_way_mm")
    chute = {state: free(rod(across / 2, places["mouth"] + UP * 1, places["mouth"] + d * reach), ("parachute",)) for state, d in (("hovering", UP), ("cruising", (UP + vec(0, 0, 1)).normalize()))}
    long = pieces(places)
    most = max(long, key=long.get)
    stress = tube_stress(places)
    high = max(stress, key=stress.get)
    strength = seven.D["assumptions"]["spar_strength_mpa"]["value"]
    say = lambda d: "clear" if not any(d.values()) else "; ".join(f"{k}: {', '.join(v)}" for k, v in d.items() if v)  # noqa: E731
    gap, clear = target("propeller_gap_mm"), target("rotor_above_ground_mm")
    rows = [
        ("parts joined to the frame", f"{len(linked)} of {len(kit.PARTS)}" + (f"; loose: {', '.join(loose)}" if loose else ""), "all", not loose),
        ("overlapping parts", str(len(overlaps)) + (": " + ", ".join(f"{o['a']} and {o['b']}" for o in overlaps[:5]) if overlaps else ""), "0", not overlaps),
        ("worst-case weight, kg", f"{mass['worst_case_kg']:.2f}", f"at most {target('worst_case_kg'):g}; the limit is {seven.limit('takeoff_mass_max_kg'):g}", mass["worst_case_kg"] <= target("worst_case_kg")),
        ("balance point in cruise, mm forward of where the wing needs it", f"{full.x:.0f} with payload, {empty.x:.0f} without", "within 20", max(abs(full.x), abs(empty.x)) <= 20),
        ("balance point in hover, mm forward of the rotors' centre", f"{hover['with']:.0f} with payload, {hover['without']:.0f} without", "within 20", max(map(abs, hover.values())) <= 20),
        ("sideways balance, mm", f"{full.y:.0f}", "within 20", abs(full.y) <= 20),
        ("smallest rotor gap, mm", f"{gaps[worst]['gap_mm']:.0f}, {worst} to {gaps[worst]['nearest']}", f"at least {gap:g}", gaps[worst]["gap_mm"] >= gap - 0.01),
        ("lowest rotor above the ground, mm", f"{low:.0f}", f"at least {clear:g}", low >= clear),
        ("tips over when standing, degrees", f"{tips['with']:.0f} with payload, {tips['without']:.0f} without", f"at least {target('tip_over_deg'):g}", min(tips.values()) >= target("tip_over_deg")),
        ("lowest part above the ground, legs aside, mm", f"{heights[lowest]:.0f}, {lowest}; payload {heights['payload']:.0f}", f"at least {target('under_payload_mm'):g}", heights[lowest] >= target("under_payload_mm")),
        (f"cable swinging {swing:g} degrees any way", say(cable), "clear", not any(cable.values())),
        ("parachute's way out", say(chute), "clear", not any(chute.values())),
        ("way out for battery and payload", "clear" if not blocked else "; ".join(blocked), "clear, no tools", not blocked),
        ("longest carried piece, m", f"{long[most] / 1000:.2f}, {most}", f"at most {seven.limit('longest_carried_piece_m'):g}", long[most] <= 1000 * seven.limit("longest_carried_piece_m") + 0.01),
        ("highest tube bending stress by hand x 1.5, MPa", f"{stress[high]:.0f}, {high}", f"at most {strength:g}", stress[high] <= strength)]
    return rows, {"rotor_gaps": gaps, "pieces_mm": long, "tube_stress_mpa": stress, "hubs_mm": {k: list(v) for k, v in HUBS.items()}, "ground_along_up_mm": ground}


# ---------------------------------------------------------------- output

def page(rows, mass):
    out = ["# First drawing of the four-rotor winged drone", "", "Generated by `winged/shared_build.py`; do not edit. Bolts, glue, hinges and wires are allowances. Nothing has been stress-tested or flown.", "",
           f"{sum(r[3] for r in rows)} of {len(rows)} checks pass.", "", "| Check | Result | Needed | |", "|---|---|---|---|"] + [f"| {a} | {b} | {c} | {'passes' if ok else '**FAILS**'} |" for a, b, c, ok in rows]
    out += ["", "## Weight", "", "| Item | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in sorted(mass["groups_kg"].items(), key=lambda x: -x[1])]
    out += [f"| **Nominal** | **{mass['total_kg']:.2f}** |", f"| **Worst case** | **{mass['worst_case_kg']:.2f}** |", "", f"The sizing expected {FLOWN['takeoff_kg']:.2f} kg, with the battery already at its heaviest.", "",
            "![Whole aircraft](../cad/shared_iso.png)", "", "![Standing](../cad/shared_standing.png)", "", "![Cruising](../cad/shared_side.png)", "", "![From above](../cad/shared_top.png)"]
    return "\n".join(out) + "\n"


def views(places):
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"shared_{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    names = list(kit.PARTS)
    centre = [-250, 0, -60]
    labels = [("Wing, three pieces", mid("wing_skin_left", 0, 0.3, 1)), ("Rotor, 4 off: lifts and pulls", mid("motor_front_right")), ("Rear rotor on a post", mid("mount_rear_left")), ("Parachute", mid("parachute", 0, 0, 0.8)), ("Tail", mid("tailplane", 0, 0.6, 1)),
              ("Pod: battery and electronics", mid("pod_cap", 1, -0.5, 0)), ("Payload", mid("payload", 0.5, -1, -0.5)), ("Front leg", mid("leg_front_right")), ("Boom", mid("boom_right", -0.4))]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 1350).parts(names), "iso", "Four-rotor winged drone, level as in cruise. Front is to the right", labels)
    top = kit.Picture((0, 0, -1), (0, 1, 0), (centre[0], 0, 0), 2000, (1500, 1150)).parts(names)
    side = kit.Picture((0, 1, 0), (0, 0, 1), centre, 750, (1700, 850)).parts(names)
    stand = kit.Picture((0, 1, 0), tuple(UP), centre, 750, (1700, 850)).parts(names)
    for shape, _ in DISCS.values():
        for picture in (top, side, stand):
            picture.put(shape, "motor and propeller", 0.15)
    b = kit.BOXES
    front, rear = max(b[n][1][0] for n in names), min(b[n][0][0] for n in names)
    kit.one(top, "top", "From above. Front is to the right", [], [(vec(0, -seven.SPAN / 2, 0), vec(0, seven.SPAN / 2, 0), f"{seven.SPAN:.0f} span", (-1900, 0, 0)), (vec(rear, 0, 0), vec(front, 0, 0), f"{front - rear:.0f} long", (0, -1930, 0))])
    kit.one(side, "side", "Cruising, from the right. Front is to the right", [("Front rotors", mid("motor_front_right")), ("Rear rotors", mid("motor_rear_right")), ("Parachute", mid("parachute")), ("Payload", mid("payload")), ("Tail", mid("fin"))])
    line = [places["feet"][0] + LEVEL * a for a in (-250, 2300)]
    ground = Part.makeBox((line[1] - line[0]).Length, 3000, 4, vec(0, -1500, -4))
    ground.Placement = FreeCAD.Placement(line[0], FreeCAD.Rotation(vec(0, 1, 0), NEW["design"]["lean_deg"]))
    stand.put(ground, "printed tray")
    kit.one(stand, "standing", f"Standing, tipped back {NEW['design']['lean_deg']} degrees, rotors level", [("Tail skid", mid("leg_tail")), ("Front legs", mid("leg_front_right")), ("Payload", mid("payload")), ("Parachute", mid("parachute"))])


def main():
    shift, front = 0.0, -rotor_reach()
    for _ in range(6):                                    # move the pod for balance in cruise and the front rotors for balance in hover
        places = build(shift, front)
        mass = seven.weigh()
        x = mass["balance_mm"][0]
        off = along(vec(*mass["balance_mm"]), LEVEL) - sum(along(h, LEVEL) for h in HUBS.values()) / 4
        if abs(x) < 0.5 and abs(off) < 0.5:
            break
        moved = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf")) or i["name"] in cad("equipment_places"))
        shift -= x * mass["total_kg"] / moved
        front += 2 * off / LEVEL.x
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    rows, more = check(mass, joints, overlaps, places)
    kit.CAD_FILE, kit.STEP_FILE = "winged/cad/shared.FCStd", "winged/cad/shared.step"
    kit.save_cad()
    out = HERE / "results"

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, (float, np.floating)) else x
    bad = [j for j in joints if j["gap_mm"] > kit.TOUCH or j["contact_area_mm2"] <= 0]
    data = {"inputs": {f: kit.sha256(f) for f in ("winged/shared_design.json", "winged/design.json", "winged/requirements.json", "winged/shared_build.py", "winged/shared_rotors.py", "winged/build.py", "winged/sizing.py", "cad/rev5/build.py", "design/parts.json")},
            "cad_sha256": kit.sha256(kit.CAD_FILE), "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, **more, "joints": joints, "bad_joints": bad, "overlaps": overlaps, "pairs_checked": pairs}
    (out / "shared_cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    text = page(rows, mass)
    (out / "shared_cad.md").write_text(text)
    print(text.split("The sizing expected")[0])
    for j in bad:
        print("BAD JOINT", j["a"], j["b"], j["type"], "gap", j["gap_mm"], "contact", j["contact_area_mm2"])
    if "--no-views" not in sys.argv:
        views(places)


if __name__ == "__main__":
    main()
