#!/usr/bin/env python3
"""Draw the long-range drone from swift/drawing.json, weigh it and check it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python swift/build.py [--no-views | --self-test [1/3]]

Writes swift/cad/swift.FCStd, swift.step, *.png and swift/results/cad.json, cad.md. --self-test spoils the drawing in several ways and
writes nothing; each time the check meant for it must fail.

sleek/'s smooth body, made to fit a 26 Ah battery, on two broad sliding skid legs. The front motors swivel; the rear ones are fixed at a small
lean. So it stands, hovers and cruises level, give or take 4 degrees. Shapes and most functions are compact/'s and sleek/'s, unchanged there.
mm and kg. Drawn as in cruise: x forward, y left, z up.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sleek = load("sleek_build", HERE.parent / "sleek/build.py")
base = sleek.base
best = load("swift_optimise", HERE / "optimise.py")
seven, kit, guards, np, Part, vec, box, rod, sr = base.seven, base.kit, base.guards, base.np, base.Part, base.vec, base.box, base.rod, base.sr
made, bought, tube, MASS, DISCS, HUBS = seven.made, seven.bought, seven.tube, seven.MASS, seven.DISCS, base.HUBS
given, limit, G = base.given, base.limit, base.G

NEW = json.loads((HERE / "drawing.json").read_text())
SHAPE = NEW["design"]
base.NEW["targets"].update(NEW["targets"])
base.NEW["drag"].update(NEW["drag"])
base.NEW["design"] = {**base.NEW["design"], **{k: SHAPE[k] for k in ("rotor", "battery", "battery_count", "span_m")}, "lean_deg": 0}
seven.CAD = {**seven.CAD, **NEW["cad"]}
cad, target = seven.cad, base.target

# The wing and tail of this size, by the sizing's own rules.
FLOWN = base.FLOWN = sr.fly({**base.NEW["design"], "lean_deg": 20}, "expected", SHAPE["wing_m2"])
PACK = base.PACK = base.size.D["batteries"][SHAPE["battery"]]
seven.SIZED.update({"span_m": SHAPE["span_m"], "tail_arm_m": FLOWN["tail_arm_m"], "tailplane_m2": FLOWN["tailplane_m2"], "fin_m2": FLOWN["fin_m2"]})
seven.SPAN, seven.CHORD = 1000 * SHAPE["span_m"], 1000 * SHAPE["wing_m2"] / SHAPE["span_m"]
seven.NOSE_EDGE, seven.TAIL_EDGE = seven.BALANCE * seven.CHORD, (seven.BALANCE - 1) * seven.CHORD
seven.SPAR_X = seven.NOSE_EDGE - 0.30 * seven.CHORD
ROTOR, PROP, BOOM_Y = base.ROTOR, base.PROP, base.BOOM_Y
UP, SIDES = vec(0, 0, 1), sleek.SIDES
base.LEAN, base.UP, base.LEVEL = 0.0, UP, vec(1, 0, 0)               # it stands level
REAR = math.radians(SHAPE["rear_lean_deg"])
AXLES, LEG = {}, {}
_group = seven.group
seven.group = lambda n: ("swivels and motor mounts" if n.startswith(("mount", "cradle", "axle", "link", "servo_swivel", "bracket", "cover_servo", "cover_motor")) else "landing legs" if n.startswith(("skid", "runner")) else _group(n))


# ---------------------------------------------------------------- the body, slid along the wing by `shift`

def pod(shift):
    """sleek/'s body round a taller battery. Drawn in its own axes, then moved; the wing is moved the other way to cut it."""
    wall, t = cad("pod_wall_mm"), cad("body_frame_mm")
    rings, profile, body = sleek.rings(), sleek.profile, sleek.body
    front, back_end = rings[0][0], rings[-1][0]
    join1, join2 = cad("body_joints_mm")
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -200, 200).translated(vec(-shift, 0, 0))
    r, z = cad("backbone_tube_mm")[0] / 2, cad("backbone_z_mm")
    tube_front = cad("tail_tube_mm")[0]
    before = set(kit.PARTS)
    a, b = cad("sensor_bay_mm")
    x_c = cad("parachute_at_mm")[0]
    across, tall = cad("parachute_mm")
    p, place = seven.BOXES_IN["rangefinder"]["size_mm"], cad("equipment_places")["rangefinder"]
    eye = box(place[2] + 2, place[2] + p[0] - 2, place[3] - p[1] / 2 + 2, place[3] + p[1] / 2 - 2, -300, -145)
    cuts = [whole, box(-a / 2, a / 2, -b / 2, b / 2, -300, cad("deck_z_mm") - 1), rod(across / 2 + 2, vec(x_c, 0, -20), vec(x_c, 0, 200)), eye]
    made("pod", max(sleek.shell(join1, join2, wall).cut(cuts).Solids, key=lambda s: s.Volume), cad("body_skin"), "cover")
    tip = [q[0] for q in rings if q[0] > join1]
    start = next(x for x in tip if profile(x)[0] > 3 * wall + 8)
    hollow = sleek.solid([sleek.outline(x, wall) for x in [start] + [x for x in tip if x < start] + [join1]] + [[q - vec(1, 0, 0) for q in sleek.outline(join1, wall)]])
    made("pod_nose", body(front, join1).cut(hollow), cad("body_ends_skin"), "cover")
    made("pod_tail", sleek.shell(join2, back_end, wall).cut(rod(r, vec(back_end - 50, 0, z), vec(back_end + 50, 0, z))), cad("body_ends_skin"), "cover")
    inside = body(join1, back_end, wall)
    frames = cad("body_frames_mm")
    for i, x in enumerate(frames):
        plate = inside.common(box(x - t, x, -200, 200, -300, 200)).cut([whole, rod(r, vec(-2000, 0, z), vec(tube_front + 0.01, 0, z)), rod(across / 2 + 1, vec(x_c, 0, -300), vec(x_c, 0, 200))])
        half, low, _, _ = profile(x - t / 2)
        if i in (1, 2, 3):
            plate = plate.cut(box(x - t - 1, x + 1, -half + 24, half - 24, low + 28, (-48 if i == 1 else z - r - 14)))
        made(f"pod_frame_{i + 1}", max(plate.Solids, key=lambda s: s.Volume), cad("body_frame_skin"), "equipment_tray")
        kit.join(f"pod_frame_{i + 1}", "pod" if x > join2 else "pod_tail", "bonded")
    x = frames[3] - t
    made("saddle_tail_front", rod(r + 12, vec(x, 0, z), vec(x - 3, 0, z)).fuse(rod(r + 2, vec(x, 0, z), vec(x - 26, 0, z))).cut(rod(r, vec(tube_front, 0, z), vec(x - 60, 0, z))), kit.ALU, "equipment_tray")
    floor = profile(200)[1] + 1.03 * wall
    # Battery on end against the right side, electronics on edge on a panel beside it.
    a, b, h = (s + 5 for s in cad("battery_mm"))
    x0, side = frames[0] + 3, cad("battery_side_mm")
    bought("battery_1", box(x0, x0 + a, side, side + b, floor, floor + h), PACK["mass_kg"], PACK["mass_tolerance_kg"], "battery_pack")
    panel = side + b
    made("shelf", inside.common(box(frames[0], join1 - 5, panel, panel + 2, floor, floor + 112)).cut(whole), cad("shelf_skin"), "equipment_tray")
    face = panel + 2
    for name, (key, dx, dz) in cad("side_boards").items():
        q = seven.BOXES_IN[key]
        long, high, deep = q["size_mm"]
        bought(name, box(frames[0] + dx, frames[0] + dx + long, face, face + deep, floor + dz, floor + dz + high), q["mass_kg"], q["mass_tolerance_kg"])
        kit.join(name, "shelf", "screwed")
    spare, worst, _, _ = sr.CHOICES["backup_battery_kg"]
    long, high, deep = cad("backup_battery_mm")
    dx, dz = cad("backup_battery_at_mm")
    bought("battery_backup", box(frames[0] + dx, frames[0] + dx + long, face, face + deep, floor + dz, floor + dz + high), spare, worst - spare, "battery_pack")
    top = cad("deck_z_mm")
    made("pod_deck", inside.common(box(frames[1], frames[0] - t, -200, 200, top - 2, top)).cut(whole), cad("shelf_skin"), "equipment_tray")
    for name, (key, level, dx, y) in cad("equipment_places").items():
        q = seven.BOXES_IN[key]
        long, wide, high = q["size_mm"]
        on, low = {"deck": ("pod_deck", top), "belly": ("pod", floor)}[level]
        bought(name, box(dx, dx + long, y - wide / 2, y + wide / 2, low, low + high), q["mass_kg"], q["mass_tolerance_kg"])
        kit.join(name, on, "screwed")
    a, b, thin = cad("payload_plate_mm")
    made("payload_plate", box(-a / 2, a / 2, -b / 2, b / 2, top - 2 - thin, top - 2), "carbon_plate")
    a, b, h = base.size.D["sensors"]["lidar_and_camera"]["size_mm"]
    low = top - 2 - thin
    kit.add("payload", box(-a / 2, a / 2, -b / 2, b / 2, low - h, low), "payload", "payload", structural=False)
    MASS["payload"] = (limit("payload_mass_kg"), 0.0)
    foot = cad("parachute_at_mm")[1]
    made("saddle_parachute", rod(across / 2 - 6, vec(x_c, 0, floor), vec(x_c, 0, foot)).cut(rod(across / 2 - 12, vec(x_c, 0, floor - 1), vec(x_c, 0, foot + 1))), "printed", "equipment_tray")
    value, worst, _, _ = sr.CHOICES["parachute_kg"]
    bought("parachute", rod(across / 2, vec(x_c, 0, foot), vec(x_c, 0, foot + tall)), value, worst - value)
    for a_, b_, kind in (("pod", "pod_nose", "quarter-turn, no tool"), ("pod", "pod_tail", "bonded"), ("pod_tail", "backbone_rear", "bonded"), ("pod_frame_5", "backbone_rear", "bonded"), ("saddle_tail_front", "pod_frame_4", "bolted"), ("saddle_tail_front", "backbone_rear", "bonded"),
                         ("battery_1", "pod", "strapped"), ("battery_backup", "shelf", "strapped"), ("shelf", "pod", "bonded"), ("shelf", "pod_frame_1", "bonded"), ("pod_deck", "pod", "bonded"), ("pod_deck", "pod_frame_1", "bonded"), ("pod_deck", "pod_frame_2", "bonded"),
                         ("payload_plate", "pod_deck", "bolted"), ("payload", "payload_plate", "two pins, no tool"), ("saddle_parachute", "pod", "bolted"), ("saddle_parachute", "parachute", "bolted")):
        kit.join(a_, b_, kind)
    for n in set(kit.PARTS) - before:
        kit.PARTS[n]["shape"].translate(vec(shift, 0, 0))
    # Aluminium angles from two frames up to the wing, which stays where it is.
    long, wide, thick = cad("wing_bracket_mm")
    for i, (x, way) in enumerate(((frames[0] - t + shift, -1), (frames[1] + shift, 1))):
        name = f"saddle_body_{'front' if i == 0 else 'rear'}"
        covered = base.patch(name, x + way * long / 2, 0)
        x0, x1 = sorted((x, x + way * long))
        block = min(box(x0, x1, -wide / 2, wide / 2, -26, 30).cut(covered).Solids, key=lambda s: s.CenterOfGravity.z)
        gap = box(x0 if way < 0 else x0 + thick, x1 - thick if way < 0 else x1, -wide / 2 + thick, wide / 2 - thick, -40, block.BoundBox.ZMax)
        made(name, max(block.cut(gap.cut(covered.translated(vec(0, 0, -thick)))).removeSplitter().Solids, key=lambda s: s.Volume), kit.ALU, "equipment_tray")
        kit.join(name, f"pod_frame_{i + 1}", "bolted")
        kit.join(name, f"patch_{name}", "bolted")
        frame = kit.PARTS[f"pod_frame_{i + 1}"]
        frame["shape"] = max(frame["shape"].cut(kit.PARTS[f"patch_{name}"]["shape"]).Solids, key=lambda s: s.Volume)
    return vec(shift, 0, low - h), vec(x_c + shift, 0, foot + tall + 1)


def wing():
    """compact/'s wing at this size, with the outer spar tubes ending just past the third rib: the skin alone carries the last stretch."""
    base.wing()
    stop, half = cad("spar_stops_mm"), seven.SPAN / 2
    for side, s in SIDES:
        n = f"spar_{side}"
        kit.PARTS[n]["shape"] = kit.PARTS[n]["shape"].common(box(-900, 900, *sorted((0, s * stop)), -200, 200))
        tip = max((r for r in kit.PARTS if r.startswith(f"rib_{side}")), key=lambda r: abs(kit.PARTS[r]["shape"].CenterOfGravity.y))
        assert abs(kit.PARTS[tip]["shape"].CenterOfGravity.y) > half - 20
        kit.INTENDED[:] = [j for j in kit.INTENDED if {j[0], j[1]} != {tip, n}]


# ---------------------------------------------------------------- motors: the front ones swivel

def turned(shape, about, degrees):
    out = shape.copy()
    out.rotate(about, vec(0, 1, 0), degrees)
    return out


def motor_cover(name, foot, own):
    """A foam cover round a motor that stands upright on `foot`. own: the pad it is glued to."""
    long, wide, free, floor = cad("motor_cover_mm")
    across, high = cad("lift_motor_mm")
    shape = base.sleeve((long, wide), foot - UP * floor, foot + UP * high)
    shape = shape.cut([rod(across / 2 + free, foot, foot + UP * (high + 1)), rod(cad("pad_mm")[0] / 2, foot - UP * 9, foot + UP)])
    return max(shape.Solids, key=lambda s: s.Volume)


def hub(name, degrees):
    """Middle of a front rotor's top and the way it pushes."""
    a = math.radians(degrees)
    push = vec(math.sin(a), 0, math.cos(a))
    return AXLES[name] + push * (cad("cradle_mm")[0] + cad("pad_mm")[1] + cad("lift_motor_mm")[1]), push


def disc(name, degrees):
    at, push = hub(name, degrees)
    return rod(PROP / 2, at - push * 7, at + push * 13)


def swivel(side, s, x, degrees):
    """A front motor on a cradle over the boom's end, its servo under the boom. As in tandem/, with a cover round the motor."""
    name, y, boom, z = f"front_{side}", s * BOOM_Y, f"boom_{side}", cad("boom_z_mm")
    r, wall, yy = base.boom()[0] / 2, cad("clamp_wall_mm"), vec(0, 1, 0)
    high, wide, t = cad("cradle_mm")
    long, lug = cad("swivel_lug_mm")
    pin = cad("axle_mm") / 2
    axle = AXLES[name] = vec(x, y, z + cad("axle_height_mm"))
    body = rod(r + wall, vec(x - long / 2, y, z), vec(x + long / 2, y, z)).fuse([box(x - 8, x + 8, y - lug / 2, y + lug / 2, z, axle.z), rod(8, axle - yy * (lug / 2), axle + yy * (lug / 2))])
    made(f"mount_{name}", body.cut([rod(r, vec(x - 100, y, z), vec(x + 100, y, z)), rod(pin, axle - yy * 50, axle + yy * 50)]).removeSplitter(), kit.ALU)
    outer = lug / 2 + 0.5 + t
    made(f"axle_{name}", rod(pin, axle - yy * outer, axle + yy * outer), kit.ALU, "equipment_tray")
    pad, thick = cad("pad_mm")
    parts = [rod(pad / 2, axle + UP * high, axle + UP * (high + thick))]
    for k in (1, -1):
        a, b = sorted((y + k * (outer - t), y + k * outer))
        parts += [box(x - wide / 2, x + wide / 2, a, b, axle.z, axle.z + high), rod(wide / 2, vec(x, a, axle.z), vec(x, b, axle.z))]
    arm = cad("swivel_arm_mm")
    tip = vec(x - arm, y + outer - t, axle.z)
    parts += [box(tip.x, x, y + outer - t, y + outer, axle.z - 5, axle.z + 5), rod(4.5, tip, tip + yy * (28 - outer + t))]
    made(f"cradle_{name}", turned(parts[0].fuse(parts[1:]).cut(rod(pin, axle - yy * 50, axle + yy * 50)).removeSplitter(), axle, degrees), kit.ALU)
    foot = axle + UP * (high + thick)
    top = foot + UP * cad("lift_motor_mm")[1]
    kg = ROTOR.motor_kg + ROTOR.controller_kg + ROTOR.propeller_kg
    bought(f"motor_{name}", turned(rod(cad("lift_motor_mm")[0] / 2, foot, top).fuse(box(x - PROP / 2, x + PROP / 2, y - 12, y + 12, top.z, top.z + 5)), axle, degrees), kg, 0.03 * kg, "motor")
    made(f"cover_motor_{name}", turned(motor_cover(name, foot, None), axle, degrees), "fairing_foam", "cover")
    a, b, h = cad("swivel_servo_mm")
    face = z - (r + wall + 2)
    bought(f"servo_swivel_{name}", box(x - 5 - a, x - 5, y + 28 - b, y + 28, face - h, face), *cad("swivel_servo_kg"))
    strap = rod(r + 2.5, vec(x - 5 - a, y, z), vec(x - 27, y, z)).fuse(box(x - 5 - a, x - 27, y - 10, y + 16, face, z)).cut(rod(r, vec(x - 90, y, z), vec(x, y, z)))
    made(f"bracket_{name}", strap.common(box(x - 90, x, y - 50, y + 50, face, z + 60)).removeSplitter(), "printed", "equipment_tray")
    q = math.radians(degrees)
    pull = vec(axle.x - arm * math.cos(q), y + 25, axle.z + arm * math.sin(q))
    link = rod(2.5, vec(pull.x, pull.y, face), pull).cut(kit.PARTS[f"cradle_{name}"]["shape"])
    made(f"link_{name}", max(link.Solids, key=lambda k: k.Volume), kit.ALU, "equipment_tray")
    thin = float(cad("fairing_skin").split("_")[2])
    for part, at, reach, way in (("nose", x - 5, 24, 1), ("tail", x - 5 - a, 45, -1)):
        made(f"cover_servo_{part}_{name}", base.nose(at, reach, b, face - h, face, face - h / 2, thin, way).translated(vec(0, y + 28 - b / 2, 0)), cad("fairing_skin"), "cover")
        kit.join(f"cover_servo_{part}_{name}", f"servo_swivel_{name}", "clipped")
    for a_, b_, kind in ((f"mount_{name}", boom, "clamped"), (f"axle_{name}", f"mount_{name}", "turns in bearings"), (f"axle_{name}", f"cradle_{name}", "pinned"), (f"motor_{name}", f"cradle_{name}", "bolted"), (f"cover_motor_{name}", f"cradle_{name}", "bonded"),
                         (f"bracket_{name}", boom, "clamped"), (f"bracket_{name}", f"servo_swivel_{name}", "screwed"), (f"link_{name}", f"cradle_{name}", "ball joint"), (f"link_{name}", f"servo_swivel_{name}", "ball joint")):
        kit.join(a_, b_, kind)
    HUBS[name] = hub(name, degrees)[0]
    DISCS[f"rotor, front {side}"] = (disc(name, degrees), tuple(f"{p}_{name}" for p in ("motor", "cradle", "axle", "mount", "link", "cover_motor")))


def rear_motor(side, s, hub_x):
    """compact/'s fixed post, at this drone's smaller lean, with a cover round the motor."""
    name, held = f"rear_{side}", (base.LEAN, base.UP, base.LEVEL, base.NEW["design"]["lean_deg"])
    base.LEAN, base.UP, base.LEVEL = REAR, vec(math.sin(REAR), 0, math.cos(REAR)), vec(math.cos(REAR), 0, -math.sin(REAR))
    base.NEW["design"]["lean_deg"] = SHAPE["rear_lean_deg"]
    try:
        base.post(name, side, s * BOOM_Y, hub_x, cad("rear_post_mm"))
        foot = HUBS[name] - base.UP * cad("lift_motor_mm")[1]
    finally:
        base.LEAN, base.UP, base.LEVEL, base.NEW["design"]["lean_deg"] = held
    made(f"cover_motor_{name}", turned(motor_cover(name, foot, None), foot, SHAPE["rear_lean_deg"]), "fairing_foam", "cover")
    kit.join(f"cover_motor_{name}", f"mount_{name}", "bonded")
    shape, own = DISCS[f"rotor, rear {side}"]
    DISCS[f"rotor, rear {side}"] = (shape, (*own, f"cover_motor_{name}"))


def booms(front_x, degrees):
    z, edge = cad("boom_z_mm"), cad("motor_edge_mm")
    rear_hub = seven.TAIL_EDGE - cad("rotor_behind_wing_mm") - PROP / 2 * math.cos(REAR)
    a, b = rear_hub - base.post_height(cad("rear_post_mm")) * math.sin(REAR) - edge, front_x + edge
    for side, s in SIDES:
        tube(f"boom_{side}", base.boom(), (a, s * BOOM_Y, z), (b, s * BOOM_Y, z))
        swivel(side, s, front_x, degrees)
        rear_motor(side, s, rear_hub)
        for end, x in (("front", 0.62 * seven.NOSE_EDGE), ("rear", 0.5 * seven.TAIL_EDGE)):
            name = f"saddle_{side}_{end}"
            base.wrapped(name, x, s * BOOM_Y, base.boom(), z, *cad(f"boom_saddle_{end}"))
            kit.join(name, f"boom_{side}", "clamped")
            kit.join(name, f"patch_{name}", "bolted")
    return {"left": (a, b), "right": (a, b)}


# ---------------------------------------------------------------- skids

def skid(side, s, shift):
    """One broad leg from the body's side: a guide held by two arms, a slider on foam, a runner with a thick foam shoe."""
    name = f"skid_{side}"
    x, y, z = cad("skid_leg_top_mm")
    x += shift - NEW["cad"]["body_shift_mm"]["value"]
    a = math.radians(cad("skid_splay_deg"))
    down = vec(0, s * math.sin(a), -math.cos(a))
    head = vec(x, s * y, z)
    at = lambda d: head + down * d  # noqa: E731
    guide, slider = cad("leg_guide_tube_mm"), cad("leg_slider_tube_mm")
    w, foam = guide[0] / 2, cad("leg_foam_mm")
    top = foam + 10
    low = top + cad("leg_overlap_mm")
    cup = 30
    length = low + 4 + cad("leg_travel_mm") + cup
    LEG[side] = base.sliding(name, at, 0, top, low, length - 6, guide, slider) + 14 - cup      # the slider ends 14 mm above the runner's middle
    kit.INTENDED[:] = [j for j in kit.INTENDED if f"leg_clamp_{name}" not in j[:2]]
    made(f"leg_cap_{name}", rod(w + 2, at(12), at(-3)).cut(rod(w, at(13), at(0))), kit.ALU, "equipment_tray")
    made(f"leg_foam_{name}", rod(guide[1] / 2, at(0), at(foam)), "foam_column", "arm_tube")
    # Two arms, each a ring round the guide, a web and a flange on the body's side.
    thick, broad, ring, flange = cad("skid_bracket_mm")
    body = sleek.body(cad("body_joints_mm")[0], cad("body_joints_mm")[1]).translated(vec(shift, 0, 0))
    side_y = sleek.profile(0)[0]
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -300, 300)
    for i, d in enumerate(cad("skid_bracket_at_mm")):
        p = at(d)
        web = box(x - broad / 2, x + broad / 2, *sorted((s * (side_y - 1), p.y)), p.z - thick / 2, p.z + thick / 2)
        plate = box(x - flange / 2, x + flange / 2, *sorted((s * (side_y - 1), s * (side_y + 2.2))), p.z - thick / 2 - 4, p.z + thick / 2 + 4)
        arm = rod(w + ring, at(d - thick / 2 - 1), at(d + thick / 2 + 1)).fuse([web, plate]).cut([rod(w, at(-50), at(400)), body, whole, kit.PARTS[f"leg_cap_{name}"]["shape"]])
        made(f"skid_arm_{side}_{i + 1}", max(arm.removeSplitter().Solids, key=lambda q: q.Volume), kit.ALU, "equipment_tray")
        kit.join(f"skid_arm_{side}_{i + 1}", "pod", "bolted through the skin to its frame")
        kit.join(f"skid_arm_{side}_{i + 1}", f"leg_guide_{name}", "bonded")
    # Runner: a carbon tube in a foam shoe, in a printed foot on the slider.
    front, back, wide, high = cad("runner_mm")
    front, back = front + x - cad("skid_leg_top_mm")[0], back + x - cad("skid_leg_top_mm")[0]
    axis, tube_ = at(length), cad("runner_tube_mm")
    tube(f"runner_{side}", tube_, (back + 12, axis.y, axis.z), (front - 25, axis.y, axis.z))
    foot = rod(slider[0] / 2 + 2.5, at(length - cup), axis).fuse(rod(tube_[0] / 2 + 3, axis - vec(24, 0, 0), axis + vec(24, 0, 0)))
    made(f"foot_{name}", foot.cut([rod(slider[0] / 2, at(0), at(length - 14)), rod(tube_[0] / 2, axis - vec(90, 0, 0), axis + vec(90, 0, 0))]).removeSplitter(), "printed", "equipment_tray")
    ground = axis.z - high / 2
    outline = [(front, 0.34), (front - 6, 0.62), (front - 22, 0.9), (front - 48, 1), (back + 60, 1), (back + 14, 0.62), (back, 0.4), (back, 0), (front - 30, 0), (front - 8, 0.14)]
    shoe = Part.Face(Part.makePolygon([vec(u, axis.y - wide / 2, ground + v * high) for u, v in outline + outline[:1]])).extrude(vec(0, wide, 0))
    shoe = shoe.cut([rod(tube_[0] / 2, vec(back + 12, axis.y, axis.z), vec(front - 25, axis.y, axis.z)), kit.PARTS[f"foot_{name}"]["shape"], rod(slider[0] / 2 + 2.6, at(length - cup), axis)])
    made(f"runner_shoe_{side}", max(shoe.Solids, key=lambda q: q.Volume), "fairing_foam", "cover")
    # Broad covers: foam on the guide, and a hollow one on the slider that passes over it.
    upper, lower, wall = cad("skid_fairing_upper_mm"), cad("skid_fairing_lower_mm"), 1.1 * float(cad("fairing_skin").split("_")[2])      # it leans, which thins it
    hard = [kit.PARTS[n]["shape"] for n in (f"skid_arm_{side}_1", f"skid_arm_{side}_2", f"leg_collar_{name}", f"foot_{name}")]
    d1, d2 = cad("skid_bracket_at_mm")
    for part, a_, b_ in (("upper", d2 + thick / 2 + 2, low - 14), ("top", d1 + thick / 2 + 2, d2 - thick / 2 - 2)):
        foam_ = base.sleeve(upper, at(a_), at(b_)).cut([rod(w, at(-50), at(low + 50)), body, *hard])
        made(f"leg_fairing_{part}_{name}", max(foam_.Solids, key=lambda q: q.Volume), "fairing_foam", "cover")
    kit.join(f"leg_fairing_top_{name}", f"leg_guide_{name}", "bonded")
    end = length - cup - 2
    shell = base.sleeve(lower, at(low - 22), at(end)).cut(base.sleeve(lower, at(low - 23), at(end + 1), wall))
    made(f"leg_fairing_lower_{name}", shell, cad("fairing_skin"), "cover")
    made(f"leg_fairing_floor_{name}", base.sleeve(lower, at(end - 4), at(end), wall).cut([rod(slider[0] / 2, at(low), at(length)), hard[3]]), cad("outer_rib"), "equipment_tray")
    for a_, b_, kind in ((f"leg_cap_{name}", f"leg_guide_{name}", "bonded"), (f"leg_foam_{name}", f"leg_guide_{name}", "slides"), (f"leg_foam_{name}", f"leg_cap_{name}", "rests"), (f"leg_piston_{name}", f"leg_foam_{name}", "rests"), (f"foot_{name}", f"leg_{name}", "bonded"),
                         (f"foot_{name}", f"runner_{side}", "bonded"), (f"runner_shoe_{side}", f"runner_{side}", "bonded"), (f"leg_fairing_upper_{name}", f"leg_guide_{name}", "bonded"), (f"leg_fairing_floor_{name}", f"leg_{name}", "bonded"), (f"leg_fairing_floor_{name}", f"leg_fairing_lower_{name}", "bonded")):
        kit.join(a_, b_, kind)
    return ground, [vec(front - 30, axis.y, ground), vec(back, axis.y, ground)]


def mount_covers():
    """sleek/'s fillets beside the wing mounts; its hinge noses are not needed."""
    before = set(kit.PARTS)
    held = seven.CAD["front_leg_x_mm"]
    sleek.covers()
    seven.CAD["front_leg_x_mm"] = held
    for n in [n for n in kit.PARTS if n not in before and n.startswith("cover_hinge")]:
        del kit.PARTS[n]
    kit.INTENDED[:] = [j for j in kit.INTENDED if not j[0].startswith("cover_hinge")]


# ---------------------------------------------------------------- the whole

def build(shift, front_x, degrees=None):
    for store in (kit.PARTS, kit.BOLTS, MASS, DISCS, HUBS, AXLES, LEG):
        store.clear()
    kit.INTENDED.clear()
    seven.UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    wing()
    ends = booms(front_x, SHAPE["cruise_deg"] if degrees is None else degrees)
    held = seven.CAD["tail_tube_mm"]
    seven.CAD["tail_tube_mm"] = {"value": [held["value"][0] + shift, held["value"][1]]}
    sleek.tail()
    seven.CAD["tail_tube_mm"] = held
    mount_covers()
    eye, mouth = pod(shift)
    ground, feet = 0, []
    for side, s in SIDES:
        ground, two = skid(side, s, shift)
        feet += two if s > 0 else two[::-1]
    base.antennas()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return {"booms": ends, "ground": ground, "feet": feet, "eye": eye, "mouth": mouth, "shift": shift, "front": front_x}


def rotors_middle():
    """x of the four rotors' centre when hovering: front motors square to the booms."""
    return (sum(hub(n, 0)[0].x for n in AXLES) + sum(h.x for n, h in HUBS.items() if n.startswith("rear"))) / 4


def balanced(degrees=None):
    """Slide the body for balance in cruise and place the front motors for balance in hover."""
    shift, front = float(cad("body_shift_mm")), 560.0
    for _ in range(9):
        places = build(shift, front, degrees)
        mass = seven.weigh()
        x, off = mass["balance_mm"][0], mass["balance_mm"][0] - rotors_middle()
        if abs(x) < 0.6 and abs(off) < 0.6:
            break
        slides = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf", "payload", "parachute", "saddle_body", "saddle_tail", "saddle_para", "skid", "runner", "leg_", "foot_")) or i["name"] in cad("equipment_places") or i["name"] in cad("side_boards"))
        shift -= x * mass["total_kg"] / slides
        front += 2 * off
    seven.SIZED["takeoff_kg"] = mass["worst_case_kg"]
    return places, mass


# ---------------------------------------------------------------- hand checks

def modulus(pipe_size):
    return base.second_moment(pipe_size) / (pipe_size[0] / 2)


def hand(mass, places):
    """Bending stress x 1.5 in the main tubes, MPa; boom shaking, turns a second; hard landing, g."""
    factor, load, kg = limit("strength_safety_factor"), given("load_factor"), mass["worst_case_kg"]
    half, lift = seven.SPAN / 2000, load * kg * G

    def moment(y, n=400):
        return sum(lift / 2 * 4 / (math.pi * half) * math.sqrt(1 - (p / half) ** 2) * (p - y) * (half - y) / n for p in (y + (half - y) * (j + 0.5) / n for j in range(n)))
    spar, sleeve = cad("spar_centre_tube_mm"), cad("spar_sleeve_mm")
    out = {"wing spar at the middle": 1000 * factor * moment(0) / modulus(spar), "wing spar's metal sleeve at the joint": 1000 * factor * moment(seven.CENTRE / 1000) / modulus((spar[1], sleeve[1]))}
    # Past the spar's end the wing's skin works alone, as a box about 0.8 of the wing's thickness deep: cloth 0.2 mm, half of it in each face's layers.
    skin = 1000 * factor * moment(cad("spar_stops_mm") / 1000) / (0.8 * 0.12 * seven.CHORD * 0.5 * seven.CHORD * 0.2)
    more_skin = {"wing skin past the spar's end (cloth, allowed 200)": skin}
    a, b = places["booms"]["left"]
    roots = 0.62 * seven.NOSE_EDGE, 0.5 * seven.TAIL_EDGE
    edge = cad("motor_edge_mm")
    reach = {"front": b - edge - roots[0], "rear": roots[1] - a - edge}
    push = ROTOR.rows[-1][0] / 1000 * G * 1.292 / ROTOR.bench
    out["booms, motor at full thrust"] = factor * push * max(reach.values()) / modulus(base.boom())
    tail = 0.5 * 1.225 * 25 ** 2 * 0.8 * FLOWN["tailplane_m2"]
    out["tail tube, tail at full deflection"] = factor * tail * (1000 * FLOWN["tail_arm_m"] + sleek.rings()[-1][0] + places["shift"]) / modulus(base.back())
    hard = (1 + 9 / (2 * G * cad("leg_travel_mm") / 1000)) / 0.65
    foot = hard * kg * G / 2                              # one leg's share, straight up
    a = math.radians(cad("skid_splay_deg"))
    free = cad("leg_overlap_mm") + 4 + cad("leg_travel_mm") + 30
    out["skid leg's slider, hard landing"] = factor * foot * math.sin(a) * (free - cad("leg_overlap_mm")) / modulus(cad("leg_slider_tube_mm"))
    down = cad("leg_foam_mm") + 10 + free - cad("skid_bracket_at_mm")[1]
    out["skid leg's guide at its lower arm, hard landing"] = factor * foot * math.sin(a) * down / modulus(cad("leg_guide_tube_mm"))
    # Nose or tail of one runner touching first, with half the weight at 3 g.
    out["skid leg twisted by the runner's end, 3 g on one end"] = factor * 3 * kg * G / 2 * max(abs(cad("runner_mm")[0]), abs(cad("runner_mm")[1])) / modulus(cad("leg_slider_tube_mm"))
    shakes = {}
    for end in ("front", "rear"):
        on = sum(i["kg"] for i in mass["items"] if i["name"].endswith(f"{end}_left") and i["name"].startswith(("motor", "mount", "cradle", "axle", "link", "servo_swivel", "bracket", "cover_motor", "cover_servo", "fairing_post")))
        stiff = base.STRESS["materials"]["carbon_tube"]["modulus_mpa"]["value"]
        own = 0.236 * 1530e-9 * math.pi / 4 * (base.boom()[0] ** 2 - base.boom()[1] ** 2) * reach[end]
        shakes[f"{end} boom end"] = math.sqrt(1000 * 3 * stiff * base.second_moment(base.boom()) / reach[end] ** 3 / (on + own)) / (2 * math.pi)
    return out, shakes, hard, more_skin


def drag_areas():
    """Drag over air pressure by hand, m2. Coefficients as in compact/, sleek/ and drawing.json."""
    c = {k: v["value"] for k, v in base.NEW["drag"].items() if k != "_about"}
    b = kit.BOXES
    long = lambda n: b[n][1][0] - b[n][0][0]  # noqa: E731
    rings = sleek.rings()
    half, low, top = max(r[1] for r in rings), min(r[2] for r in rings), max(r[3] for r in rings)
    post = cad("post_tube_mm")[0]
    leg = cad("leg_foam_mm") + 10 + cad("leg_overlap_mm") + 4 + cad("leg_travel_mm") + 30
    cover, high = cad("motor_cover_mm"), cad("lift_motor_mm")[1]
    front, back, wide, deep = cad("runner_mm")
    mm2 = {"wing and tail": 1e6 * c["surfaces"] * (FLOWN["wing_area_m2"] + FLOWN["tailplane_m2"] + FLOWN["fin_m2"]), "body": c["smooth_body"] * 2 * half * (top - low) + c["short_cylinder"] * 0.5 * cad("sensor_bay_mm")[1] * 3,
           "skids": 2 * (c["stocky_leg"] * cad("skid_fairing_lower_mm")[1] * leg + c["runner"] * wide * deep + c["flat_box"] * cad("skid_bracket_mm")[0] * 40),
           "motors in their covers": 4 * c["covered_motor"] * cover[1] * (high + 2), "swivels": 2 * (c["flat_box"] * (cad("cradle_mm")[0] * 24 + 28 * 15) + c["faired_box"] * cad("swivel_servo_mm")[1] * cad("swivel_servo_mm")[2]),
           "rear posts": 2 * (c["streamlined_rod"] * cad("post_fairing_mm")[1] * cad("rear_post_mm") + c["round_rod"] * post * 8), "mounts under the wing": 2 * c["streamlined_tall"] * cad("mount_cover_mm")[1] * 45,
           "tubes along the wind": c["tube_skin"] * math.pi * (2 * base.boom()[0] * long("boom_left") + base.back()[0] * 340)}
    out = {k: v * 1e-6 for k, v in mm2.items()}
    return {**out, "where parts meet": c["joining_share"] * sum(out.values())}


def flown(kg, area):
    """(survey km, minutes, cruise W, front turns a second, hover A, km with a 40 W sensor) with a given weight and drag area."""
    level = best.pairs(ROTOR, kg, area, SHAPE["span_m"], SHAPE["cruise_deg"], SHAPE["rear_lean_deg"])
    out = level and best.survey(ROTOR, kg, SHAPE["battery"], level[0])
    return (out[0], out[1], out[3], level[2], out[4], best.survey(ROTOR, kg, SHAPE["battery"], level[0], 40)[0]) if out else (0.0, 0.0, 0.0, 1.0, 999.0, 0.0)


# ---------------------------------------------------------------- checks

def swivel_travel():
    """Smallest gap from any rotor to what is not its own over the front motors' travel, and moving parts that run into something."""
    lo, hi = SHAPE["swivel_deg"]
    angles, gap, hits = sorted({lo, 0, SHAPE["cruise_deg"], hi}), (1e9, ""), []
    for label, (shape, own) in DISCS.items():
        if "front" in label:
            continue
        gap = min(gap, (kit.nearest(shape, [n for n in kit.PARTS if n not in own])[0], f"{label} to {kit.nearest(shape, [n for n in kit.PARTS if n not in own])[1]}"))
    for name in AXLES:
        own = DISCS[f"rotor, {name.replace('_', ' ')}"][1]
        moving = tuple(f"{p}_{name}" for p in ("motor", "cradle", "cover_motor"))
        for a in angles:
            d, near = kit.nearest(disc(name, a), [n for n in kit.PARTS if n not in own])
            for other, (shape, _) in DISCS.items():
                if other != f"rotor, {name.replace('_', ' ')}":
                    d, near = min((d, near), (disc(name, a).distToShape(shape)[0], other))
            gap = min(gap, (d, f"{name.replace('_', ' ')} at {a} degrees to {near}"))
            for m in moving:
                shape = turned(kit.PARTS[m]["shape"], AXLES[name], a - SHAPE["cruise_deg"])
                clear, what = kit.nearest(shape, [n for n in kit.PARTS if n not in (*moving, f"axle_{name}", f"link_{name}") and not (m.startswith("cradle") and n == f"mount_{name}")])
                if clear < target("swivel_clear_mm"):
                    hits.append(f"{m} at {a} degrees and {what}")
                if m.startswith("cradle") and shape.common(kit.PARTS[f"mount_{name}"]["shape"]).Volume > 1:
                    hits.append(f"{m} at {a} degrees and its own mount")
    return gap, hits


def pieces():
    b = kit.BOXES
    span = lambda *names: float((np.max([b[n][1] for n in names], 0) - np.min([b[n][0] for n in names], 0)).max())  # noqa: E731
    return {"wing centre": span("wing_skin_centre"), "outer wing with its spar and sleeve": span("wing_skin_left", "spar_left", "spar_sleeve_left"), "boom, propellers off": span("boom_left"), "body with the tail": span("pod", "backbone_rear", "tailplane"), "skid": span("runner_shoe_left", "leg_guide_skid_left")}


def check(mass, joints, overlaps, places, walls=True):
    linked, grown = {next(iter(kit.PARTS))}, True
    good = [j for j in joints if j["gap_mm"] <= kit.TOUCH and j["contact_area_mm2"] > 0]
    while grown:
        grown = False
        for j in good:
            if (j["a"] in linked) != (j["b"] in linked):
                linked |= {j["a"], j["b"]}
                grown = True
    loose = sorted(set(kit.PARTS) - linked)
    full, empty = vec(*mass["balance_mm"]), vec(*mass["balance_without_payload_mm"])
    middle, ground = rotors_middle(), places["ground"]
    low = min(shape.BoundBox.ZMin for shape, _ in DISCS.values()) - ground
    tips = [base.tip_over(c, places["feet"], ground) for c in (full, empty)]
    high = {n: kit.BOXES[n][0][2] - ground for n in kit.PARTS if not n.startswith(("leg", "foot", "runner", "skid"))}
    lowest = min(high, key=high.get)
    sink = cad("leg_travel_mm") * math.cos(math.radians(cad("skid_splay_deg")))
    # Tail down 4 degrees while hovering: the tail's lowest point against the runners' back ends.
    tail = min(kit.BOXES[n][0][2] for n in kit.PARTS if n.startswith(("tail", "servo_tail", "backbone"))) - ground - math.tan(math.radians(SHAPE["rear_lean_deg"] / 2 + 10)) * (places["feet"][1].x - kit.BOXES["tailplane"][0][0])
    gap, hits = swivel_travel()
    b = kit.BOXES["battery_1"]
    blocked = [f"{m} in front of the battery" for m in base.free(box(b[1][0] + 0.1, b[1][0] + 400, b[0][1] + 0.7, b[1][1] - 0.7, b[0][2] + 0.7, b[1][2] - 0.7), ("pod_nose", "battery_1"))]
    b = kit.BOXES["payload"]
    blocked += [f"{m} under the payload" for m in base.free(box(b[0][0] + 0.5, b[1][0] - 0.5, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] - 100, b[0][2] - 0.1), ("payload",))]
    half, far = target("sensor_view_deg"), 1500
    seen = base.free(Part.makeCone(1, far * math.tan(math.radians(half)), far, places["eye"] - UP, vec(0, 0, -1)), ("payload",))
    across, reach = cad("parachute_way_mm")
    rise = cad("parachute_rise_mm")
    tilt = lambda a: vec(math.sin(math.radians(a)), 0, math.cos(math.radians(a)))  # noqa: E731
    chute = {k: base.free(rod(across / 2, places["mouth"] + UP * rise, places["mouth"] + UP * rise + d * reach), ("parachute",)) + base.free(rod(cad("parachute_mm")[0] / 2, places["mouth"] + UP * 0.5, places["mouth"] + UP * rise), ("parachute",)) for k, d in (("hovering", tilt(4)), ("cruising", tilt(-10)))}
    size_of = pieces()
    most = max(size_of, key=size_of.get)
    stress, shakes, hard_g, skin = hand(mass, places)
    hard = max(stress, key=stress.get)
    drag = drag_areas()
    area = sum(drag.values())
    now, heavy = flown(mass["total_kg"], area), flown(mass["worst_case_kg"], area)
    near = min(shakes, key=lambda k: abs(shakes[k] / now[3] - 1))
    slow = [math.sqrt(2 * mass[k] * G / (base.size.HOT * SHAPE["wing_m2"] * given("max_lift_coefficient"))) for k in ("total_kg", "worst_case_kg")]
    reserve = 4 * ROTOR.most_thrust(best.THIN) * best.KEPT / (mass["total_kg"] * G)
    say = lambda d: "clear" if not any(d.values()) else "; ".join(f"{k}: {', '.join(v)}" for k, v in d.items() if v)  # noqa: E731
    strength, away = given("spar_strength_mpa"), target("boom_away_from_rotor")
    rows = [
        ("parts joined to the frame", f"{len(linked)} of {len(kit.PARTS)}" + (f"; loose: {', '.join(loose)}" if loose else ""), "all", not loose),
        ("overlapping parts", str(len(overlaps)) + (": " + ", ".join(f"{o['a']} and {o['b']}" for o in overlaps[:8]) if overlaps else ""), "0", not overlaps),
        ("worst-case weight, kg", f"{mass['worst_case_kg']:.2f}", f"at most {target('worst_case_kg'):g}", mass["worst_case_kg"] <= target("worst_case_kg")),
        ("balance point in cruise, mm forward of where the wing needs it", f"{full.x:.0f} with payload, {empty.x:.0f} without", "within 20", max(abs(full.x), abs(empty.x)) <= 20),
        ("balance point in hover, mm forward of the rotors' centre", f"{full.x - middle:.0f} with payload, {empty.x - middle:.0f} without", "within 20", max(abs(full.x - middle), abs(empty.x - middle)) <= 20),
        ("sideways balance, mm", f"{full.y:.0f}", "within 20", abs(full.y) <= 20),
        ("smallest rotor gap over the swivels' travel, mm", f"{gap[0]:.0f}, {gap[1]}", f"at least {target('propeller_gap_mm'):g}", gap[0] >= target("propeller_gap_mm") - 0.01),
        ("swivels turn freely over their travel", "; ".join(hits[:4]) or "free", "free", not hits),
        ("lowest rotor above the ground, mm", f"{low:.0f}", f"at least {target('rotor_above_ground_mm'):g}", low >= target("rotor_above_ground_mm")),
        ("tips over when standing, degrees", f"{tips[0]:.0f} with payload, {tips[1]:.0f} without", f"at least {target('tip_over_deg'):g}", min(tips) >= target("tip_over_deg")),
        ("lowest part above the ground, skids aside, mm", f"{high[lowest]:.0f}, {lowest}", f"at least {target('under_payload_mm'):g}", high[lowest] >= target("under_payload_mm")),
        ("the same with the legs fully in, mm", f"{high[lowest] - sink:.0f}", f"at least {target('clear_when_legs_bend_mm'):g}", high[lowest] - sink >= target("clear_when_legs_bend_mm")),
        ("tail above the ground landing 14 degrees nose up, mm", f"{tail:.0f}", "at least 0", tail >= 0),
        ("legs have room to slide, mm", f"{min(LEG.values()):.0f}", f"at least {cad('leg_travel_mm'):g}", min(LEG.values()) >= cad("leg_travel_mm") - 0.01),
        ("stall speed with the drawn weight, m/s", f"{slow[0]:.1f}; {slow[1]:.1f} at the worst-case weight", f"at most {limit('stall_speed_max_m_s'):g}", slow[0] <= limit("stall_speed_max_m_s") + 1e-6),
        (f"sensor's view, {half:g} degrees either side of straight down", ", ".join(seen) or "clear", "clear", not seen),
        ("parachute's way out", say(chute), "clear", not any(chute.values())),
        ("way out for battery and payload", "; ".join(blocked) or "clear", "clear, no tools", not blocked),
        ("longest carried piece, m", f"{size_of[most] / 1000:.2f}, {most}", f"at most {limit('longest_carried_piece_m'):g}", size_of[most] <= 1000 * limit("longest_carried_piece_m") + 0.01),
        ("highest tube bending stress by hand x 1.5, MPa", f"{stress[hard]:.0f}, {hard}", f"at most {strength:g}", stress[hard] <= strength),
        ("booms away from the rotors' cruise speed, turns a second", f"{shakes[near]:.0f}, {near}, against {now[3]:.0f}", f"at least {100 * away:g}% apart", abs(shakes[near] / now[3] - 1) >= away),
        ("lift in reserve at 2000 m, thrust over weight", f"{reserve:.3f}", f"at least {limit('lift_reserve_min'):g}", reserve >= limit("lift_reserve_min")),
        ("battery current in hover, A", f"{now[4]:.0f}; {heavy[4]:.0f} at the worst-case weight", f"at most {PACK['constant_current_a']:g}", now[4] <= PACK["constant_current_a"]),
        ("survey line with the drawn weight and drag by hand, km", f"{now[0]:.0f}; {heavy[0]:.0f} at the worst-case weight; {now[5]:.0f} with a 40 W sensor", f"goal {target('survey_goal_km'):g}", now[0] >= target("survey_goal_km")),
        *([guards.walls(kit.PARTS)] if walls else []), guards.stock_sizes(kit.PARTS)]
    return rows, {"pieces_mm": size_of, "tube_stress_mpa": stress, "skin_stress_mpa": skin, "boom_turns_a_second": shakes, "hard_landing_g": hard_g, "hubs_mm": {k: list(v) for k, v in HUBS.items()}, "axles_mm": {k: list(v) for k, v in AXLES.items()}, "ground_mm": ground, "body_shift_mm": places["shift"],
                  "drag_area_m2": drag, "as_drawn": {k: {"survey_km": v[0], "flight_min": v[1], "cruise_w": v[2], "hover_a": v[4], "survey_km_40_w_sensor": v[5]} for k, v in (("nominal", now), ("worst case", heavy))}}


# ---------------------------------------------------------------- self-test

LEAD = {"undrawn_kg": {**cad("undrawn_kg"), "lead": [2.0, 0, 0]}}
SPOILT = [      # (what is done, checks that must fail, dimensions changed; "design x" changes the layout, "moved" shifts something after balancing)
    ("2 kg of lead", ("worst-case weight", "stall speed", "lift in reserve"), LEAD),
    ("front motors 60 mm too far forward", ("balance point in hover",), {"moved axles": 120}),
    ("payload hung 30 mm too far back", ("balance point in cruise",), {"moved balance": -30}),
    ("short cradles", ("smallest rotor gap",), {"cradle_mm": [18, 18, 2.0]}),
    ("low axles", ("swivels turn freely",), {"axle_height_mm": 22, "cradle_mm": [22, 18, 2.0]}),
    ("legs straight down", ("tips over",), {"skid_splay_deg": 5}),
    ("legs that slide 300 mm", ("the same with the legs fully in", "sensor's view"), {"moved travel": 300, "target sensor_view_deg": 60}),
    ("runners far forward", ("tail above the ground",), {"runner_mm": [900, 500, 36, 38]}),
    ("parachute that needs a wide way out", ("parachute's way out",), {"parachute_way_mm": [900, 1000]}),
    ("a panel across the battery", ("way out for battery",), {"battery_side_mm": -70}),
    ("long tail tube", ("longest carried piece",), {"tail_tube_mm": [-342, -1900]}),
    ("thin spar", ("highest tube bending stress",), {"spar_centre_tube_mm": [22, 20], "spar_outer_tube_mm": [22, 20], "spar_sleeve_mm": [70, 16]}),
    ("soft booms", ("booms away from the rotors",), {"boom_tube_mm": [25, 23]}),
    ("a small battery", ("battery current", "survey line with"), {"design battery": "tattu_300_17", "moved current": 1}),
    ("thin skin", ("thinnest wall",), {"pod_wall_mm": 1.5}),
    ("a tube nobody sells", ("tubes are sold",), {"backbone_tube_mm": [26, 24]}),
    ("battery too wide", ("overlapping parts",), {"battery_mm": [197, 92, 129.7]}),
    ("lights left hanging in the air", ("parts joined",), {"equipment_places": {**cad("equipment_places"), "lights": ["lights", "deck", 600, 0]}}),
    ("battery all on one side", ("sideways balance",), {"undrawn_kg": cad("undrawn_kg"), "moved sideways": 25}),
]


def self_test(part):
    share, shares = (int(v) for v in part.split("/"))
    kept, targets, shape, missed = dict(seven.CAD), json.loads(json.dumps(base.NEW["targets"])), json.loads(json.dumps(SHAPE)), []
    # The search's own weight and drag must give back the search's range.
    r = json.loads((HERE / "results/optimise.json").read_text())["best"]
    assert (r["span"], r["battery"], r["front"], r["rear"]) == (SHAPE["span_m"], SHAPE["battery"], SHAPE["cruise_deg"], SHAPE["rear_lean_deg"]), "drawn differently from the search's best"
    assert math.isclose(flown(r["kg"], r["drag_cm2"] * 1e-4)[0], r["km"], rel_tol=1e-6)
    # By hand: a 25/22 tube has 614 mm3.
    assert math.isclose(modulus((25, 22)), 614, rel_tol=0.002)
    global PACK
    for what, names, change in SPOILT[share - 1::shares]:
        seven.CAD = {**kept, **{k: {"value": v} for k, v in change.items() if " " not in k}}
        base.NEW["targets"] = {**targets, **{k[7:]: {"value": v} for k, v in change.items() if k.startswith("target ")}}
        SHAPE.update({**json.loads(json.dumps(shape)), **{k[7:]: v for k, v in change.items() if k.startswith("design ")}})
        PACK = base.PACK = {**base.size.D["batteries"][SHAPE["battery"]], **({"constant_current_a": 40} if "moved current" in change else {})}
        try:
            places, mass = balanced()
            for n in AXLES:
                AXLES[n] = AXLES[n] + vec(change.get("moved axles", 0), 0, 0)
            for k in ("balance_mm", "balance_without_payload_mm"):
                mass[k][0] += change.get("moved balance", 0)
                mass[k][1] += change.get("moved sideways", 0)
            if "moved travel" in change:
                seven.CAD["leg_travel_mm"] = {"value": change["moved travel"]}
            rows, _ = check(mass, kit.measure_joints() if "parts joined" in names else [], kit.measure_overlaps()[0] if "overlapping parts" in names else [], places, "thinnest wall" in names)
            said = {n: next((not r[3], r[1]) for r in rows if r[0].startswith(n)) for n in names}
        except Exception as e:  # noqa: BLE001  (a drawing that crashes proves nothing about the check)
            said = {n: (False, f"could not be drawn or checked: {type(e).__name__}: {e}") for n in names}
        for n, (ok, result) in said.items():
            missed += [] if ok else [f"{what}: {n}"]
            print(f"{'caught' if ok else 'MISSED'}  {what}: {n}: {result}", flush=True)
    if missed:
        sys.exit(f"self-test failed: {', '.join(missed)}")
    print(f"self-test passed, share {part}")


# ---------------------------------------------------------------- output

def page(rows, mass, more):
    c, s = (json.loads((HERE.parent / f / "results/cad.json").read_text()) for f in ("compact", "sleek"))
    out = ["# First drawing of the long-range drone", "", "Generated by `swift/build.py`; do not edit. Nothing here has been stress-tested or flown.", "", f"{sum(bool(r[3]) for r in rows)} of {len(rows)} checks pass.", "", "| Check | Result | Needed | |", "|---|---|---|---|"]
    out += [f"| {a} | {b} | {d} | {'passes' if ok else '**FAILS**'} |" for a, b, d, ok in rows]
    n, w = more["as_drawn"]["nominal"], more["as_drawn"]["worst case"]
    out += ["", "## Beside the others, all by hand", "", "| | Today | Sleeker | This one |", "|---|---:|---:|---:|", f"| Weight, kg | {c['mass']['total_kg']:.2f} | {s['mass']['total_kg']:.2f} | {mass['total_kg']:.2f} |", f"| Weight at worst, kg | {c['mass']['worst_case_kg']:.2f} | {s['mass']['worst_case_kg']:.2f} | {mass['worst_case_kg']:.2f} |",
            f"| Drag area, cm2 | {1e4 * sum(c['drag_area_m2'].values()):.0f} | {1e4 * sum(s['drag_area_m2'].values()):.0f} | {1e4 * sum(more['drag_area_m2'].values()):.0f} |", f"| Survey line, km | {c['as_drawn']['nominal']['survey_km']:.0f} | {s['as_drawn']['nominal']['survey_km']:.0f} | {n['survey_km']:.0f} |",
            f"| Survey line at the worst weight, km | {c['as_drawn']['worst case']['survey_km']:.0f} | {s['as_drawn']['worst case']['survey_km']:.0f} | {w['survey_km']:.0f} |", "", "The airflow test in `sleek/results/airflow.md` replaces these hand figures for drag.", "", "## Weight", "", "| Item | Today, kg | Sleeker, kg | This one, kg |", "|---|---:|---:|---:|"]
    a, b, d = c["mass"]["groups_kg"], s["mass"]["groups_kg"], mass["groups_kg"]
    out += [f"| {k} | {a.get(k, 0):.2f} | {b.get(k, 0):.2f} | {d.get(k, 0):.2f} |" for k in sorted(set(a) | set(b) | set(d), key=lambda k: -d.get(k, 0))]
    out += ["", "## By hand", "", "| Tube | Bending stress x 1.5, MPa |", "|---|---:|"] + [f"| {k} | {v:.0f} |" for k, v in {**more["tube_stress_mpa"], **more["skin_stress_mpa"]}.items()]
    out += ["", f"A hard landing at 3 m/s is about {more['hard_landing_g']:.1f} g by hand. Boom ends shake {', '.join(f'{v:.0f} ({k})' for k, v in more['boom_turns_a_second'].items())} times a second, each taken as fixed at the wing.", "", "## Drag by hand", "", "| Parts | cm2 |", "|---|---:|"]
    out += [f"| {k} | {1e4 * v:.0f} |" for k, v in sorted(more["drag_area_m2"].items(), key=lambda x: -x[1])]
    out += ["", "![In cruise](../cad/iso.png)", "", "![Standing](../cad/standing.png)", "", "![From the front](../cad/front.png)", "", "![From below](../cad/below.png)", "", "![Inside the body](../cad/inside.png)", "", "![A front motor](../cad/swivel.png)"]
    return "\n".join(out) + "\n"


def views(places):
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    names, centre = list(kit.PARTS), [-230, 0, -110]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 950).parts(names), "iso", f"Long-range drone in cruise, front motors swivelled {SHAPE['cruise_deg']} degrees. Front is to the right",
            [("Smooth body", mid("pod", 0.4, -1, 0)), ("Broad skid leg", mid("leg_fairing_upper_skid_right")), ("Runner with a foam shoe", mid("runner_shoe_right", 0.6)), ("Front motor, swivels, in its cover", mid("cover_motor_front_right")), ("Rear motor, fixed", mid("cover_motor_rear_right")), ("Parachute, inside", mid("parachute", 0, 0, 1))])
    kit.one(kit.Picture((-0.7, 0.8, 0.75), (0, 0, 1), centre, 850).parts(names), "below", "From below. Front is to the right", [("LiDAR and camera, flush in the belly", mid("payload", 0, 0, -1)), ("Skid runner", mid("runner_shoe_right")), ("Swivel servo in its cover", mid("servo_swivel_front_right"))])
    kit.one(kit.Picture((-1, 0, 0), (0, 0, 1), (0, 0, -110), 480, (2000, 700)).parts(names), "front", "From the front", [("Skid leg, 24 degrees out", mid("leg_fairing_lower_skid_left")), ("Sensor's belly", mid("pod", 0, 0, -1))])
    inside = [n for n in names if n.startswith(("battery_1", "pod", "payload", "parachute", "saddle_body", "saddle_tail", "saddle_para", "backbone", "patch_saddle_body")) or n in cad("equipment_places")]
    kit.one(kit.Picture((0, 1, 0), (0, 0, 1), (-150, 0, -60), 215, (2300, 850)).parts(inside, cut=box(-800, 500, -20, 300, -400, 200)), "inside", "Inside the body, cut near the middle and seen from the right. Front is to the right",
            [("26 Ah battery", mid("battery_1")), ("LiDAR and camera", mid("payload")), ("Parachute", mid("parachute")), ("Tail tube", mid("backbone_rear", 0.8))])
    close = [n for n in names if n.endswith("front_right") and not n.startswith(("saddle", "patch")) or n == "boom_right"]
    at = AXLES["front_right"]
    kit.one(kit.Picture((-0.55, 1, -0.45), (0, 0, 1), [at.x - 20, at.y, at.z + 10], 115).parts(close), "swivel", "A front motor on its swivel, seen from the right", [("Smooth cover round the motor", mid("cover_motor_front_right")), ("Cradle, turns", mid("cradle_front_right", 0, -1, 0)), ("Servo", mid("servo_swivel_front_right", 0, -1, 0)), ("Boom", mid("boom_right", 0.6))])
    places = build(places["shift"], places["front"], 0)
    stand = kit.Picture((-1, 0.8, -0.35), (0, 0, 1), centre, 900).parts(list(kit.PARTS))
    for shape, _ in DISCS.values():
        stand.put(shape, "motor and propeller", 0.12)
    stand.put(box(-900, 700, -700, 700, places["ground"] - 4, places["ground"]), "printed tray", 0.35)
    kit.one(stand, "standing", "Standing level on its skids, front motors upright", [("Skid", mid("runner_shoe_right")), ("Front motors, upright", mid("motor_front_right"))])


def main():
    places, mass = balanced()
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    rows, more = check(mass, joints, overlaps, places)
    text = page(rows, mass, more)
    print(text.split("![In cruise")[0])
    for j in joints:
        if j["gap_mm"] > kit.TOUCH or j["contact_area_mm2"] <= 0:
            print("BAD JOINT", j["a"], j["b"], j["type"], "gap", j["gap_mm"], "contact", j["contact_area_mm2"])
    if "--items" in sys.argv:
        print(" | ".join(f"{i['name']} {1000 * i['kg']:.0f}" for i in sorted(mass["items"], key=lambda i: -i["kg"]) if i["name"] not in MASS))
    if "--no-views" in sys.argv:
        return
    (HERE / "cad").mkdir(exist_ok=True)
    kit.CAD_FILE, kit.STEP_FILE = "swift/cad/swift.FCStd", "swift/cad/swift.step"
    kit.save_cad()

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, (float, np.floating)) else x
    used = ("swift/drawing.json", "swift/design.json", "swift/build.py", "swift/optimise.py", "sleek/drawing.json", "sleek/build.py", "compact/drawing.json", "compact/design.json", "compact/requirements.json", "compact/build.py", "compact/sizing.py", "winged/build.py", "winged/design.json", "winged/guards.py", "winged/stress.json", "winged/shared_rotors.py", "winged/sizing.py", "cad/rev5/build.py", "design/parts.json")
    data = {"inputs": {f: kit.sha256(f) for f in used}, "cad_sha256": kit.sha256(kit.CAD_FILE), "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, **more, "joints": joints, "overlaps": overlaps, "pairs_checked": pairs}
    (HERE / "results" / "cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    (HERE / "results" / "cad.md").write_text(text)
    views(places)


if __name__ == "__main__":
    self_test(next((a for a in sys.argv if a[:1].isdigit()), "1/1")) if "--self-test" in sys.argv else main()
