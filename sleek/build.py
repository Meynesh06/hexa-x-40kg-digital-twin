#!/usr/bin/env python3
"""Draw the sleeker compact drone from sleek/drawing.json, weigh it and check it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python sleek/build.py [--no-views | --self-test [1/3]]

Writes sleek/cad/sleek.FCStd, sleek.step, *.png and sleek/results/cad.json, cad.md. --self-test spoils the drawing in several ways and
writes nothing; each time the check meant for it must fail.

Wing, rotors, tail surfaces, tail leg and most checks are compact/build.py's. New here: one smooth body round battery, sensor and parachute,
front legs that fold back under the booms in cruise, and covers over the wing mounts. compact/ is not changed.
mm and kg. Drawn level as in cruise, legs folded. Standing and hovering, the aircraft is tipped back 20 degrees, so that "up" is UP.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("compact_build", HERE.parent / "compact/build.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
seven, kit, np, Part, vec, box, rod, sr = base.seven, base.kit, base.np, base.Part, base.vec, base.box, base.rod, base.sr
made, bought, tube, MASS = seven.made, seven.bought, seven.tube, seven.MASS
UP, LEVEL, BOOM_Y, limit, given, G = base.UP, base.LEVEL, base.BOOM_Y, base.limit, base.given, base.G

NEW = json.loads((HERE / "drawing.json").read_text())
base.NEW["targets"].update(NEW["targets"])
base.NEW["drag"].update(NEW["drag"])
seven.CAD = {**seven.CAD, **NEW["cad"]}
cad, target = seven.cad, base.target
FOLD = 90 - base.NEW["design"]["lean_deg"]                      # degrees from standing to folded back along the boom
SIDES = (("left", 1), ("right", -1))
_group = seven.group
seven.group = lambda n: ("pod and shelf" if n.startswith("pod") else "landing legs" if n.startswith(("hinge", "servo_leg")) else "fairings" if n.startswith("cover") else _group(n))


# ---------------------------------------------------------------- the body's shape

def rings():
    return sorted((list(map(float, r)) for r in cad("body_rings_mm")), key=lambda r: -r[0])


def profile(x):
    """(half width, bottom, top, corner radius) of the body's outside at x."""
    r = rings()
    for a, b in zip(r, r[1:]):
        if b[0] <= x <= a[0]:
            t = (a[0] - x) / (a[0] - b[0])
            return [p + t * (q - p) for p, q in zip(a[1:], b[1:])]
    raise ValueError(f"no body at x = {x}")


def outline(x, wall=0.0, count=5):
    """The body's section at x as points. wall: the hollow inside a wall this thick, set deeper where the side slopes."""
    half, low, top, radius = profile(x)
    if wall:
        known = [r for r in rings()]
        i = min(range(len(known) - 1), key=lambda j: 0 if known[j + 1][0] <= x <= known[j][0] else abs(known[j][0] - x) + 1)
        pairs = [(known[j], known[j + 1]) for j in {i, max(0, i - 1), min(len(known) - 2, i + 1)} if known[j + 1][0] - 1e-6 <= x <= known[j][0] + 1e-6]
        steep = [max(abs(p[k] - q[k]) / (p[0] - q[0]) for p, q in pairs) for k in (1, 2, 3)]
        d = [1.03 * wall * math.hypot(1, s) for s in steep]
        half, low, top = half - d[0], low + d[1], top - d[2]
        radius -= wall
    radius = min(max(radius, 1.0), half - 0.2, (top - low) / 2 - 0.2)
    points = []
    for cy, cz, start in ((half - radius, top - radius, 0), (-half + radius, top - radius, 90), (-half + radius, low + radius, 180), (half - radius, low + radius, 270)):
        points += [vec(x, cy + radius * math.cos(math.radians(start + 90 * i / count)), cz + radius * math.sin(math.radians(start + 90 * i / count))) for i in range(count + 1)]
    return points


def solid(sections):
    """A closed solid through sections with equally many points. Flat where it can be, triangles elsewhere."""
    face = lambda *p: Part.Face(Part.makePolygon([*p, p[0]]))  # noqa: E731
    faces = [face(*sections[0]), face(*sections[-1])]
    for p, q in zip(sections, sections[1:]):
        n = len(p)
        for i in range(n):
            j = (i + 1) % n
            normal = (p[j] - p[i]).cross(q[i] - p[i])
            if normal.Length > 1e-9 and abs((q[j] - p[i]).dot(normal) / normal.Length) < 1e-7:
                faces.append(face(p[i], p[j], q[j], q[i]))
            else:
                faces += [face(p[i], p[j], q[j]), face(p[i], q[j], q[i])]
    out = Part.Solid(Part.makeShell(faces))
    return out if out.Volume > 0 else out.reversed()


def body(x1, x0, wall=0.0, over=0.0):
    """The body from x1 back to x0: the outside, or the hollow. over: how far the hollow is carried straight past its open ends."""
    marks = {r[0] for r in rings()} | set(cad("body_joints_mm"))        # the joints too, so that inside and outside pieces agree
    stops = [x1] + sorted((m for m in marks if x0 < m < x1), reverse=True) + [x0]
    sections = [outline(x, wall) for x in stops]
    if over:
        sections = [[p + vec(over, 0, 0) for p in sections[0]]] + sections + [[p - vec(over, 0, 0) for p in sections[-1]]]
    return solid(sections)


def shell(x1, x0, wall):
    return body(x1, x0).cut(body(x1, x0, wall, 1.0))


# ---------------------------------------------------------------- the body and what is in it

def pod(gap):
    """One smooth body: nose, middle and tail cone, with five frames. It hangs from the wing on two frames, and its skin carries the tail."""
    wall, t = cad("pod_wall_mm"), cad("body_frame_mm")
    front, back_end = rings()[0][0], rings()[-1][0]
    join1, join2 = cad("body_joints_mm")
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -200, 200)
    r = cad("backbone_tube_mm")[0] / 2
    z = cad("backbone_z_mm")
    a, b = cad("sensor_bay_mm")
    x_c, z_c = cad("parachute_at_mm")
    across, tall = cad("parachute_mm")
    bay = box(-a / 2, a / 2, -b / 2, b / 2, -300, cad("deck_z_mm") - 1)
    way_up = rod(across / 2 + 2, vec(x_c, 0, z_c + 60), vec(x_c, 0, 200))
    eyes = []
    p = seven.BOXES_IN["rangefinder"]
    place = cad("equipment_places")["rangefinder"]
    eyes.append(box(place[2] + 2, place[2] + p["size_mm"][0] - 2, place[3] - p["size_mm"][1] / 2 + 2, place[3] + p["size_mm"][1] / 2 - 2, -300, -145))
    middle = shell(join1, join2, wall).cut([whole, bay, way_up, *eyes])
    made("pod", max(middle.Solids, key=lambda s: s.Volume), cad("body_skin"), "cover")
    # The nose is closed at its tip: its hollow stops short of the front.
    tip = [x for x in (q[0] for q in rings()) if x > join1]
    hollow_from = next(x for x in tip if profile(x)[0] > 3 * wall + 8)
    made("pod_nose", body(front, join1).cut(solid([outline(x, wall) for x in [hollow_from] + [x for x in tip if x < hollow_from] + [join1]] + [[q - vec(1, 0, 0) for q in outline(join1, wall)]])), cad("body_ends_skin"), "cover")
    made("pod_tail", shell(join2, back_end, wall).cut(rod(r, vec(back_end - 50, 0, z), vec(back_end + 50, 0, z))), cad("body_ends_skin"), "cover")
    kit.join("pod", "pod_nose", "quarter-turn, no tool")
    kit.join("pod", "pod_tail", "bonded")
    kit.join("pod_tail", "backbone_rear", "bonded")
    inside = body(join1, back_end, wall)
    frames = cad("body_frames_mm")
    tube_way = rod(r, vec(-2000, 0, z), vec(cad("tail_tube_mm")[0] + 0.01, 0, z))
    canister = rod(across / 2 + 1, vec(x_c, 0, -300), vec(x_c, 0, 200))
    for i, x in enumerate(frames):
        name = f"pod_frame_{i + 1}"
        plate = inside.common(box(x - t, x, -200, 200, -300, 200)).cut([whole, tube_way, canister])
        half, low, top, _ = profile(x - t / 2)
        if i in (1, 2, 3):                                # a window, for wires and to save weight
            plate = plate.cut(box(x - t - 1, x + 1, -half + 24, half - 24, low + 28, (-48 if i == 1 else z - r - 14)))
        made(name, max(plate.Solids, key=lambda s: s.Volume), cad("body_frame_skin"), "equipment_tray")
        kit.join(name, "pod" if x > join2 else "pod_tail", "bonded")
    kit.join("pod_frame_5", "backbone_rear", "bonded")
    # A collar that takes the tail tube's front end into the frame behind the parachute.
    x = frames[3] - t
    made("saddle_tail_front", rod(r + 12, vec(x, 0, z), vec(x - 3, 0, z)).fuse(rod(r + 2, vec(x, 0, z), vec(x - 26, 0, z))).cut(rod(r, vec(cad("tail_tube_mm")[0], 0, z), vec(x - 60, 0, z))), kit.ALU, "equipment_tray")
    kit.join("saddle_tail_front", "pod_frame_4", "bolted")
    kit.join("saddle_tail_front", "backbone_rear", "bonded")
    # Brackets from the frames up to the wing.
    long, wide, thick = cad("wing_bracket_mm")
    for i, (x, way) in enumerate(((frames[0] - t, -1), (frames[1], 1))):
        name = f"saddle_body_{'front' if i == 0 else 'rear'}"
        covered = base.patch(name, x + way * long / 2, 0)
        x0, x1 = sorted((x, x + way * long))
        block = box(x0, x1, -wide / 2, wide / 2, -26, 30).cut(covered)
        block = min(block.Solids, key=lambda s: s.CenterOfGravity.z)
        under = block.BoundBox.ZMax
        hollow = box(x0 if way < 0 else x0 + thick, x1 - thick if way < 0 else x1, -wide / 2 + thick, wide / 2 - thick, -40, under)
        top_plate = covered.translated(vec(0, 0, -thick))
        block = block.cut(hollow.cut(top_plate))
        made(name, max(block.removeSplitter().Solids, key=lambda s: s.Volume), kit.ALU, "equipment_tray")
        kit.join(name, f"pod_frame_{i + 1}", "bolted")
        kit.join(name, f"patch_{name}", "bolted")
        frame = kit.PARTS[f"pod_frame_{i + 1}"]
        frame["shape"] = max(frame["shape"].cut(kit.PARTS[f"patch_{name}"]["shape"]).Solids, key=lambda s: s.Volume)
    # Battery ahead of the first frame, electronics on a shelf above it.
    a, b, h = (s + 5 for s in cad("battery_mm"))
    floor = profile(200)[1] + 1.03 * wall
    x0 = frames[0] + gap
    side = -b / 2 + cad("battery_aside_mm")
    bought("battery_1", box(x0, x0 + a, side, side + b, floor, floor + h), base.PACK["mass_kg"], base.PACK["mass_tolerance_kg"], "battery_pack")
    kit.join("battery_1", "pod", "strapped")
    spare, worst, _, _ = sr.CHOICES["backup_battery_kg"]
    a2, c, h2 = cad("backup_battery_mm")
    bought("battery_backup", box(x0 + a - a2, x0 + a, side + b, side + b + c, floor + 14, floor + 14 + h2), spare, worst - spare, "battery_pack")
    kit.join("battery_backup", "battery_1", "strapped")
    decks = {"shelf": (cad("shelf_z_mm"), frames[0], join1), "pod_deck": (cad("deck_z_mm"), frames[1], frames[0] - t)}
    for name, (top, x0, x1) in decks.items():
        made(name, inside.common(box(x0, x1, -200, 200, top - 2, top)).cut(whole), cad("shelf_skin"), "equipment_tray")
        kit.join(name, "pod", "bonded")
        kit.join(name, "pod_frame_1", "bonded")
    kit.join("pod_deck", "pod_frame_2", "bonded")
    for name, (key, level, dx, y) in cad("equipment_places").items():
        p = seven.BOXES_IN[key]
        a, b, h = p["size_mm"]
        on, x0, low = {"shelf": ("shelf", frames[0] + dx, cad("shelf_z_mm")), "deck": ("pod_deck", dx, cad("deck_z_mm")), "belly": ("pod", dx, floor)}[level]
        bought(name, box(x0, x0 + a, y - b / 2, y + b / 2, low, low + h), p["mass_kg"], p["mass_tolerance_kg"])
        kit.join(name, on, "screwed")
    # The sensor hangs under the deck and looks out of the belly.
    a, b, thin = cad("payload_plate_mm")
    deck = cad("deck_z_mm") - 2
    made("payload_plate", box(-a / 2, a / 2, -b / 2, b / 2, deck - thin, deck), "carbon_plate")
    kit.join("payload_plate", "pod_deck", "bolted")
    a, b, h = base.size.D["sensors"]["lidar_and_camera"]["size_mm"]
    kit.add("payload", box(-a / 2, a / 2, -b / 2, b / 2, deck - thin - h, deck - thin), "payload", "payload", structural=False)
    MASS["payload"] = (limit("payload_mass_kg"), 0.0)
    kit.join("payload", "payload_plate", "two pins, no tool")
    # The parachute stands on a printed foot on the belly.
    foot = cad("parachute_at_mm")[1]
    made("saddle_parachute", rod(across / 2 - 6, vec(x_c, 0, floor), vec(x_c, 0, foot)).cut(rod(across / 2 - 12, vec(x_c, 0, floor - 1), vec(x_c, 0, foot + 1))), "printed", "equipment_tray")
    value, worst, _, _ = sr.CHOICES["parachute_kg"]
    bought("parachute", rod(across / 2, vec(x_c, 0, foot), vec(x_c, 0, foot + tall)), value, worst - value)
    kit.join("saddle_parachute", "pod", "bolted")
    kit.join("saddle_parachute", "parachute", "bolted")
    return vec(0, 0, deck - thin - h), vec(x_c, 0, foot + tall + cad("parachute_rise_mm"))


# ---------------------------------------------------------------- tail

def tail():
    """compact/'s tail surfaces on a tube that now starts inside the body."""
    held = seven.CAD["tail_tube_mm"]
    a, b = held["value"]
    before = set(kit.PARTS)
    seven.CAD["tail_saddle_at_mm"] = {"value": [70, -60]}
    base.tail()
    for n in [n for n in kit.PARTS if n not in before and "saddle_middle" in n]:           # no mounts under the wing any more
        del kit.PARTS[n]
    kit.INTENDED[:] = [j for j in kit.INTENDED if "saddle_middle" not in j[0] and "saddle_middle" not in j[1]]


def tail_leg():
    """compact/'s sliding tail leg, foam round it. Returns the ground's height along UP and the foot."""
    slider, guide, back = cad("leg_slider_tube_mm"), cad("leg_guide_tube_mm"), base.back()
    w = guide[0] / 2
    x, high = cad("tail_skid_mm")
    at0 = vec(x, 0, cad("backbone_z_mm"))
    length, start = back[0] / 2 + high, (back[0] / 2 + 3 + w * math.sin(base.LEAN)) / math.cos(base.LEAN)
    at = lambda d: at0 - UP * d  # noqa: E731
    top = start + cad("tail_leg_travel_mm") + 10
    end = top + cad("tail_leg_overlap_mm")
    low = base.leg_clamp("tail", "backbone_rear", at0, back, start, guide[0], cad("leg_clamp_tail_mm"))
    base.LEG["tail"] = min(base.sliding("tail", at, start, top, end, length, guide, slider), top - 10 - start)
    form = cad("tail_leg_foam_mm")
    made("leg_plate_tail", base.sleeve(form, at(low + 1), at(low + 5)).cut(rod(w, at(0), at(length))), "printed", "equipment_tray")
    made("leg_foam_tail", base.sleeve(form, at(low + 5), at(length - 8)).cut(rod(w + 2.5, at(0), at(length))), "tail_foam", "cover")
    base.foot("tail", at, length, slider[0], base.sleeve(form, at(length - 8), at(length - 4)).fuse(rod(17, at(length - 8), at(length))))
    for a, b, kind in (("leg_plate_tail", "leg_guide_tail", "bonded"), ("leg_foam_tail", "leg_plate_tail", "rests"), ("leg_foam_tail", "foot_tail", "rests")):
        kit.join(a, b, kind)
    return base.along(at(length), UP), at(length)


# ---------------------------------------------------------------- folding front legs

def folding_leg(side, s, ground, folded):
    """A sliding leg on a hinge under the boom. Drawn standing, then turned back along the boom if folded."""
    n, y = f"front_{side}", s * BOOM_Y
    boom, z = base.boom(), cad("boom_z_mm")
    slider, guide = cad("leg_slider_tube_mm"), cad("leg_guide_tube_mm")
    long, cheek, pin = cad("hinge_mm")
    x = cad("front_leg_x_mm")
    r, w = boom[0] / 2, guide[0] / 2
    socket = w + cad("leg_clamp_front_mm")[2]
    H, yy = vec(x, y, cad("hinge_z_mm")), vec(0, 1, 0)
    before = set(kit.PARTS)
    at = lambda d: H - UP * d  # noqa: E731
    length = base.along(H, UP) - ground
    start, foam = pin / 2 + 4, cad("leg_foam_mm")
    top = start + foam + 10
    end = top + cad("leg_overlap_mm")
    deep = start + 34
    base.LEG["front"] = base.sliding(n, at, start, top, end, length, guide, slider)
    knuckle = rod(socket, at(-pin / 2 - 3), at(deep)).cut([rod(w, at(start), at(deep + 1)), rod(pin / 2, H - yy * 90, H + yy * 90)])
    arm = cad("leg_arm_mm")
    tip = H + UP.cross(yy) * -arm                          # square to the leg: above the hinge when the leg is folded back
    lever_y = y + socket + cheek + 4
    knuckle = knuckle.fuse([rod(4.5, vec(H.x, y + socket - 3, H.z), vec(H.x, lever_y + 4, H.z)).cut(rod(pin / 2, H - yy * 90, H + yy * 90)),
                            rod(4.5, vec(tip.x, lever_y, tip.z), vec(tip.x, lever_y + 4, tip.z)),
                            plate_between(H, tip, lever_y, lever_y + 4, 9)]).cut(rod(pin / 2, H - yy * 90, H + yy * 90))
    made(f"leg_clamp_{n}", knuckle.removeSplitter(), kit.ALU, "equipment_tray")
    made(f"leg_foam_{n}", rod(guide[1] / 2, at(start), at(start + foam)), "foam_column", "arm_tube")
    base.foot(n, at, length, slider[0])
    for a, b, kind in ((f"leg_foam_{n}", f"leg_guide_{n}", "slides"), (f"leg_piston_{n}", f"leg_foam_{n}", "rests")):
        kit.join(a, b, kind)
    foot = at(length)
    if folded:
        for name in set(kit.PARTS) - before:
            kit.PARTS[name]["shape"].rotate(H, yy, FOLD)
    # Fixed: a clamp round the boom with two cheeks.
    ring = rod(r + cheek - 0.6, vec(x - long / 2, y, z), vec(x + long / 2, y, z))
    parts = []
    for k in (1, -1):
        a, b = sorted((y + k * (socket + 0.4), y + k * (socket + 0.4 + cheek)))
        parts += [box(x - 9, x + 9, a, b, H.z, z - 6), rod(9, vec(x, a, H.z), vec(x, b, H.z))]
    lever_way = rod(6, vec(x, y + socket + cheek + 0.5, H.z), vec(x, y + 60, H.z))
    made(f"hinge_{n}", ring.fuse(parts).cut([rod(r, vec(x - 90, y, z), vec(x + 90, y, z)), rod(pin / 2, H - yy * 90, H + yy * 90), rod(4.6, vec(x, y, H.z), vec(x, y + 60, H.z)), lever_way]).removeSplitter(), kit.ALU)
    made(f"hinge_pin_{n}", rod(pin / 2, H - yy * (socket + 0.4 + cheek), H + yy * (socket + 0.4 + cheek)), kit.ALU, "equipment_tray")
    kit.join(f"hinge_{n}", f"boom_{side}", "clamped")
    kit.join(f"hinge_pin_{n}", f"hinge_{n}", "pressed in")
    kit.join(f"hinge_pin_{n}", f"leg_clamp_{n}", "turns")
    # The servo that folds it, on top of the boom, and its rod to the lever.
    back, up = cad("leg_servo_at_mm")
    a, w_s, h = cad("wing_servo_mm")
    low = z + r + up
    bought(f"servo_leg_{side}", box(x + back - a / 2, x + back + a / 2, y - w_s / 2 + 6, y + w_s / 2 + 6, low, low + h), *cad("wing_servo_kg"))
    strap = rod(r + 2.5, vec(x + back - 8, y, z), vec(x + back + 8, y, z)).fuse(box(x + back - 8, x + back + 8, y - 8, y + 20, z, low)).cut(rod(r, vec(x + back - 20, y, z), vec(x + back + 20, y, z)))
    strap = strap.common(box(x + back - 20, x + back + 20, y - 60, y + 60, z - 60, low)).removeSplitter()
    made(f"hinge_strap_{n}", strap, "printed", "equipment_tray")
    kit.join(f"hinge_strap_{n}", f"boom_{side}", "clamped")
    kit.join(f"hinge_strap_{n}", f"servo_leg_{side}", "screwed")
    q = math.radians(FOLD if folded else 0)
    d = tip - H
    now = vec(H.x + d.x * math.cos(q) + d.z * math.sin(q), lever_y + 2, H.z - d.x * math.sin(q) + d.z * math.cos(q))
    near = vec(x + back + a / 2, lever_y + 2, low + 5)
    link = rod(1.6, near, now).cut([kit.PARTS[f"leg_clamp_{n}"]["shape"], kit.PARTS[f"servo_leg_{side}"]["shape"]])
    made(f"hinge_link_{n}", max(link.Solids, key=lambda k: k.Volume), kit.ALU, "equipment_tray")
    kit.join(f"hinge_link_{n}", f"leg_clamp_{n}", "ball joint")
    return foot


def plate_between(a, b, y0, y1, wide):
    """A flat lever from a to b."""
    along = (b - a).normalize()
    side = along.cross(vec(0, 1, 0)) * (wide / 2)
    corners = [vec(p.x, y0, p.z) for p in (a - side, b - side, b + side, a + side)]
    return Part.Face(Part.makePolygon(corners + corners[:1])).extrude(vec(0, y1 - y0, 0))


def covers():
    """Aerofoil-shaped covers round the wing mounts, and a nose ahead of each hinge."""
    whole = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -900, 900)
    long, wide = cad("mount_cover_mm")
    x1, z, r, wall = cad("mount_cover_x_mm"), cad("boom_z_mm"), base.boom()[0] / 2, float(cad("fairing_skin").split("_")[2])
    ahead, broad = cad("hinge_nose_mm")
    for side, s in SIDES:
        y = s * BOOM_Y
        shape = [vec(x1 - a, y + h, z - 12) for a, h in base.strut(long, wide)]
        block = Part.Face(Part.makePolygon(shape + shape[:1])).extrude(vec(0, 0, 60)).cut([whole, rod(r, vec(-900, y, z), vec(900, y, z))])
        block = block.cut([kit.PARTS[n]["shape"] for n in kit.PARTS if n.startswith(f"patch_saddle_{side}")])
        for b in (kit.corners_of(kit.PARTS[n]["shape"]) for n in list(kit.PARTS) if n.startswith(f"saddle_{side}")):
            block = block.cut(box(b[0][0], b[1][0], -900, 900, -200, 90))      # nothing thin beside a mount
        # Two fillets, one each side of the boom: foam squeezed between boom and wing, or run out to nothing at its ends, could not be made.
        full = [x1 - a for a, h in base.strut(long, wide) if h > 16.5]
        block = block.common(box(min(full), max(full), y - 90, y + 90, -200, 90)).cut(box(-900, 900, y - 12.5, y + 12.5, -200, 90))
        block = [q for q in block.Solids if q.CenterOfGravity.z < 0 and q.Volume > 800]
        for i, part in enumerate(sorted(block, key=lambda q: -q.Volume)):
            name = f"cover_mount_{side}_{i + 1}"
            made(name, part, "fairing_foam", "cover")
            kit.join(name, f"boom_{side}", "bonded")
        x = cad("front_leg_x_mm") + cad("hinge_mm")[0] / 2
        low, top = cad("hinge_z_mm") - 16, z - r + 6
        cap = base.nose(x, ahead, broad, low, top, top, wall, 1).translated(vec(0, y, 0)).cut(rod(r, vec(-900, y, z), vec(900, y, z)))
        made(f"cover_hinge_{side}", max(cap.Solids, key=lambda q: q.Volume), cad("fairing_skin"), "cover")
        kit.join(f"cover_hinge_{side}", f"boom_{side}", "bonded")


# ---------------------------------------------------------------- the whole

def build(gap, front_hub_x, folded=True):
    for store in (kit.PARTS, kit.BOLTS, MASS, seven.DISCS, base.HUBS):
        store.clear()
    kit.INTENDED.clear()
    seven.UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    base.wing()
    booms = base.rotors_and_booms(front_hub_x)
    tail()
    ground, foot = tail_leg()
    feet = [foot] + [folding_leg(side, s, ground, folded) for side, s in SIDES]
    covers()
    eye, mouth = pod(gap)
    base.antennas()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return {"booms": booms, "ground": ground, "feet": feet, "eye": eye, "mouth": mouth, "pod_front": rings()[0][0]}


def balanced():
    """Slide the battery for balance in cruise, legs folded, and the front rotors for balance in hover, legs down."""
    gap, front = float(cad("battery_front_gap_mm")), -base.rotor_reach()
    for _ in range(8):
        standing_places = build(gap, front, folded=False)
        standing = seven.weigh()
        off = base.along(vec(*standing["balance_mm"]), LEVEL) - sum(base.along(h, LEVEL) for h in base.HUBS.values()) / 4
        places = build(gap, front)
        mass = seven.weigh()
        x = mass["balance_mm"][0]
        if abs(x) < 0.7 and abs(off) < 0.7:
            break
        gap -= x * mass["total_kg"] / (base.PACK["mass_kg"] + sr.CHOICES["backup_battery_kg"][0])
        front += 2 * off / LEVEL.x
    del standing_places
    seven.SIZED["takeoff_kg"] = mass["worst_case_kg"]
    return {**places, "gap": gap, "front": front}, mass, standing


# ---------------------------------------------------------------- hand checks that differ from compact/

def pieces(places):
    out = _pieces(places)
    b = kit.BOXES
    long = lambda *names: float((np.max([b[n][1] for n in names], 0) - np.min([b[n][0] for n in names], 0)).max())  # noqa: E731
    del out["pod"]
    out["body with the tail"] = long("pod", "backbone_rear", "tailplane")
    out["tail with its tube"] = long("backbone_rear", "tailplane")
    return out


def drag_areas():
    out = _drag_areas_common()
    return {**out, "where parts meet": base.NEW["drag"]["joining_share"]["value"] * sum(out.values())}


def _drag_areas_common():
    c = {k: v["value"] for k, v in base.NEW["drag"].items() if k != "_about"}
    b = kit.BOXES
    wide, (post, _) = cad("lift_motor_mm"), cad("post_tube_mm")
    long = lambda n: b[n][1][0] - b[n][0][0]  # noqa: E731
    half, low, top = max(r[1] for r in rings()), min(r[2] for r in rings()), max(r[3] for r in rings())
    F = base.FLOWN
    mm2 = {"wing and tail": 1e6 * c["surfaces"] * (F["wing_area_m2"] + F["tailplane_m2"] + F["fin_m2"]),
           "body": c["smooth_body"] * 2 * half * (top - low) + c["short_cylinder"] * 0.5 * cad("sensor_bay_mm")[1] * 3,
           "folded front legs": 2 * (c["folded_leg"] * math.pi / 4 * 34 ** 2 + c["faired_box"] * cad("hinge_nose_mm")[1] * 36 + c["flat_box"] * cad("wing_servo_mm")[1] * cad("wing_servo_mm")[2]),
           "tail leg": c["streamlined_rod"] * cad("tail_leg_foam_mm")[1] * kit.PARTS["leg_foam_tail"]["shape"].BoundBox.ZLength + c["round_rod"] * 30 * 40,
           "motors": 4 * c["short_cylinder"] * wide[0] * wide[1],
           "rotor posts": 2 * (c["round_rod"] * post * cad("front_post_mm") + c["streamlined_rod"] * cad("post_fairing_mm")[1] * cad("rear_post_mm")),
           "mounts under the wing": 2 * c["streamlined_tall"] * cad("mount_cover_mm")[1] * 45,
           "tubes along the wind": c["tube_skin"] * math.pi * (2 * base.boom()[0] * long("boom_left") + base.back()[0] * 340)}
    return {k: v * 1e-6 for k, v in mm2.items()}


def bent(places, high):
    """Clearance left when all legs are fully in and the tail tube is bent as far as its strength allows, from the body's end."""
    front, skid = base.along(places["feet"][1], LEVEL), base.along(places["feet"][0], LEVEL)
    arm = abs(cad("tail_skid_mm")[0] - rings()[-1][0]) + 60
    stiff = base.STRESS["materials"]["carbon_tube"]["modulus_mpa"]["value"]
    flex = given("spar_strength_mpa") / limit("strength_safety_factor") * arm ** 2 / (3 * stiff * base.back()[0] / 2)
    slide = cad("tail_leg_travel_mm")
    sink = lambda x: slide + flex + (cad("leg_travel_mm") - slide - flex) * (x - skid) / (front - skid)  # noqa: E731
    tail_parts = ("backbone", "tail", "fin", "servo_tail")
    left = {n: h - (slide if n.startswith(tail_parts) else max(sink(a), sink(b))) for n, (h, a, b) in high.items()}
    worst = min(left, key=left.get)
    return left[worst], worst, flex


def heights(ground):
    return {n: v for n, v in _heights(ground).items() if not n.startswith(("hinge_pin", "hinge_link"))}


def tube_checks(places, mass):
    seven.CAD["tail_saddle_at_mm"] = {"value": [0, rings()[-1][0]]}          # the tail tube now bends from the body's end
    stress, shakes = _tube_checks(places, mass)
    return stress, shakes


_pieces, _heights, _tube_checks = base.pieces, base.heights, base.tube_checks
base.pieces, base.drag_areas, base.bent, base.heights, base.tube_checks = pieces, drag_areas, bent, heights, tube_checks


def folded_gap():
    """Smallest distance from a folded leg's moving parts to anything they are not joined to."""
    best = (1e9, "")
    for side, _ in SIDES:
        n = f"front_{side}"
        moving = [f"{p}_{n}" for p in ("leg_guide", "leg_piston", "leg", "leg_collar", "leg_foam", "foot")]
        others = [m for m in kit.PARTS if m not in moving and m not in (f"leg_clamp_{n}", f"hinge_{n}", f"hinge_pin_{n}", f"hinge_link_{n}")]
        for m in ("leg_guide", "leg_collar", "leg", "foot"):
            d, near = kit.nearest(kit.PARTS[f"{m}_{n}"]["shape"], others)
            best = min(best, (d, f"{m}_{n} to {near}"))
    return best


def check(mass, standing, joints, overlaps, places):
    rows, more = base.check(mass, joints, overlaps, places)
    clear = folded_gap()
    full, empty = (vec(*standing[k]) for k in ("balance_mm", "balance_without_payload_mm"))
    middle = sum(base.along(h, LEVEL) for h in base.HUBS.values()) / 4
    hover = [base.along(c, LEVEL) - middle for c in (full, empty)]
    tips = [base.tip_over(c, places["feet"], places["ground"]) for c in (full, empty)]
    swap = {"balance point in hover": ("balance point in hover, legs down, mm forward of the rotors' centre", f"{hover[0]:.0f} with payload, {hover[1]:.0f} without", "within 20", max(map(abs, hover)) <= 20),
            "tips over": ("tips over when standing, degrees", f"{tips[0]:.0f} with payload, {tips[1]:.0f} without", f"at least {target('tip_over_deg'):g}", min(tips) >= target("tip_over_deg"))}
    rows = [next((v for k, v in swap.items() if r[0].startswith(k)), r) for r in rows]
    need = target("folded_leg_clear_mm")
    rows.append(("folded legs clear of everything, mm", f"{clear[0]:.1f}, {clear[1]}", f"at least {need:g}", clear[0] >= need))
    gap = places["gap"]
    room = cad("body_joints_mm")[0] - cad("body_frames_mm")[0] - gap - cad("battery_mm")[0] - 5
    rows.append(("battery fits between its frame and the nose joint, mm free", f"{gap:.0f} behind, {room:.0f} ahead", "at least 0", min(gap, room) >= -0.5))
    return rows, {**more, "battery_gap_mm": gap}


# ---------------------------------------------------------------- self-test

SPOILT = [      # (what is done, which check must fail, dimensions changed)
    ("2 kg of lead", "worst-case weight", {"undrawn_kg": {**cad("undrawn_kg"), "lead": [2.0, 0, 0]}}),
    ("short rear posts", "smallest rotor gap", {"rear_post_mm": 60}),
    ("hinge too high", "folded legs clear", {"hinge_z_mm": -62}),
    ("battery too long", "battery fits", {"battery_mm": [230, 71.5, 101.9]}),
    ("heavy tail", "balance point in cruise", {"undrawn_kg": {**cad("undrawn_kg"), "lead": [0.3, 0, -900]}, "no balancing": 1}),
    ("narrow stance", "tips over", {"front_leg_x_mm": 170}),
    ("a body as blunt as a plate, twice over", "survey line with the drawn", {"drag smooth_body": 2.0}),
    ("legs that slide too far", "the same with the legs fully in", {"leg_travel_mm": 330}),
    ("sensor that needs 89 degrees", "sensor's view", {"target sensor_view_deg": 89}),
    ("parachute that needs a wide way out", "parachute's way out", {"parachute_way_mm": [900, 1000]}),
    ("thin skin", "thinnest wall", {"pod_wall_mm": 1.5}),
    ("electronics under the parachute", "overlapping parts", {"parachute_at_mm": [-150, -146]}),
    ("lights left hanging in the air", "parts joined", {"equipment_places": {**cad("equipment_places"), "lights": ["lights", "deck", 600, 0]}}),
    ("a tube nobody sells", "tubes are sold", {"backbone_tube_mm": [26, 24]}),
    ("long tail tube", "longest carried piece", {"tail_tube_mm": [-342, -1900]}),
]


def self_test(part):
    share, shares = (int(v) for v in part.split("/"))
    kept, held, drags, missed = dict(seven.CAD), json.loads(json.dumps(base.NEW["targets"])), json.loads(json.dumps(base.NEW["drag"])), []
    # By hand: the middle of the body is 126 x 182 mm with 12 mm corners, 22,932 less 0.8584 x 144 = 22,808 mm2.
    middle = Part.Face(Part.makePolygon(outline(-250) + outline(-250)[:1]))
    assert math.isclose(middle.Area, 22808, rel_tol=0.002), middle.Area
    for what, name, change in SPOILT[share - 1::shares]:
        seven.CAD = {**kept, **{k: {"value": v} for k, v in change.items() if " " not in k}}
        base.NEW["targets"] = {**held, **{k[7:]: {"value": v} for k, v in change.items() if k.startswith("target ")}}
        base.NEW["drag"] = {**drags, **{k[5:]: {"value": v} for k, v in change.items() if k.startswith("drag ")}}
        try:
            places, mass, standing = balanced()
            if "no balancing" in change:
                mass["balance_mm"][0] -= 0.3 * 900 / mass["total_kg"]
            rows, _ = check(mass, standing, kit.measure_joints() if name == "parts joined" else [], kit.measure_overlaps()[0] if name == "overlapping parts" else [], places)
            ok, said = next((not r[3], r[1]) for r in rows if r[0].startswith(name))
        except Exception as e:  # noqa: BLE001  (a drawing that crashes proves nothing about the check)
            ok, said = False, f"could not be drawn or checked: {type(e).__name__}: {e}"
        missed += [] if ok else [what]
        print(f"{'caught' if ok else 'MISSED'}  {what}: {name}: {said}", flush=True)
    if missed:
        sys.exit(f"self-test failed: {', '.join(missed)}")
    print(f"self-test passed, share {part}")


# ---------------------------------------------------------------- output

def page(rows, mass, more):
    c = json.loads((HERE.parent / "compact/results/cad.json").read_text())
    out = ["# First drawing of the sleeker compact drone", "", "Generated by `sleek/build.py`; do not edit. Nothing here has been stress-tested or flown.", "",
           f"{sum(bool(r[3]) for r in rows)} of {len(rows)} checks pass.", "", "| Check | Result | Needed | |", "|---|---|---|---|"] + [f"| {a} | {b} | {d} | {'passes' if ok else '**FAILS**'} |" for a, b, d, ok in rows]
    n, w, o, v = more["as_drawn"]["nominal"], more["as_drawn"]["worst case"], c["as_drawn"]["nominal"], c["as_drawn"]["worst case"]
    out += ["", "## Beside today's drone, both by hand", "", "| | Today | Sleeker |", "|---|---:|---:|", f"| Weight, kg | {c['mass']['total_kg']:.2f} | {mass['total_kg']:.2f} |", f"| Weight at worst, kg | {c['mass']['worst_case_kg']:.2f} | {mass['worst_case_kg']:.2f} |",
            f"| Drag area, cm2 | {1e4 * sum(c['drag_area_m2'].values()):.0f} | {1e4 * sum(more['drag_area_m2'].values()):.0f} |", f"| Survey line, km | {o['survey_km']:.0f} | {n['survey_km']:.0f} |", f"| Survey line at the worst weight, km | {v['survey_km']:.0f} | {w['survey_km']:.0f} |",
            "", "The drag is a hand estimate with handbook coefficients. The airflow test in `airflow.md` replaces it.", "", "## Weight", "", "| Item | Today, kg | Sleeker, kg |", "|---|---:|---:|"]
    a, b = c["mass"]["groups_kg"], mass["groups_kg"]
    out += [f"| {k} | {a.get(k, 0):.2f} | {b.get(k, 0):.2f} |" for k in sorted(set(a) | set(b), key=lambda k: -b.get(k, 0))]
    a, b = c["drag_area_m2"], more["drag_area_m2"]
    out += ["", "## Drag by hand", "", "| Parts | Today, cm2 | Sleeker, cm2 |", "|---|---:|---:|"] + [f"| {k} | {1e4 * a.get(k, 0):.0f} | {1e4 * b.get(k, 0):.0f} |" for k in sorted(set(a) | set(b), key=lambda k: -a.get(k, 0) - b.get(k, 0))]
    out += ["", "![In cruise](../cad/iso.png)", "", "![From below](../cad/below.png)", "", "![Standing](../cad/standing.png)", "", "![From the side](../cad/side.png)", "", "![Inside the body](../cad/inside.png)"]
    return "\n".join(out) + "\n"


def views(places):
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    names, centre = list(kit.PARTS), [-250, 0, -60]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 900).parts(names), "iso", "Sleeker drone in cruise, front legs folded. Front is to the right",
            [("One smooth body", mid("pod", 0.4, -1, 0)), ("Parachute, inside", mid("parachute", 0, 0, 1)), ("Leg folded under the boom", mid("leg_guide_front_right")), ("Tail leg in its foam", mid("leg_foam_tail")), ("Tail", mid("tailplane", 0, 0.6, 1))])
    kit.one(kit.Picture((-0.7, 0.8, 0.75), (0, 0, 1), centre, 800).parts(names), "below", "From below, in cruise. Front is to the right",
            [("LiDAR and camera, flush in the belly", mid("payload", 0, 0, -1)), ("Leg folded under the boom", mid("leg_guide_front_right")), ("Cover over the wing mounts", mid("cover_mount_right_1")), ("Folding servo", mid("servo_leg_right"))])
    side = kit.Picture((0, 1, 0), (0, 0, 1), centre, 560, (1700, 850)).parts(names)
    for shape, _ in seven.DISCS.values():
        side.put(shape, "motor and propeller", 0.15)
    side.put(Part.makeCone(1, 400 * math.tan(math.radians(target("sensor_view_deg"))), 400, places["eye"], vec(0, 0, -1)), "payload sensor", 0.15)
    kit.one(side, "side", "Cruising, from the right. Blue: what the sensor sees", [("Front rotors", mid("motor_front_right")), ("Rear rotors", mid("motor_rear_right")), ("Tail", mid("fin"))])
    inside = [n for n in names if n.startswith(("battery", "shelf", "pod", "payload", "parachute", "saddle_body", "saddle_tail", "saddle_para", "backbone", "patch_saddle_body")) or n in cad("equipment_places")]
    kit.one(kit.Picture((0, 1, 0), (0, 0, 1), (-110, 0, -60), 215, (2300, 850)).parts(inside, cut=box(-700, 500, 0, 300, -400, 200)), "inside", "Inside the body, cut down the middle and seen from the right. Front is to the right",
            [("Battery", mid("battery_backup")), ("LiDAR and camera", mid("payload")), ("Parachute", mid("parachute")), ("Electronics", mid("flight_controller")), ("Tail tube", mid("backbone_rear", 0.8))])
    b = kit.BOXES["pod"]
    del b
    stand_places = build(places["gap"], places["front"], folded=False)
    stand = kit.Picture((0, 1, 0), tuple(UP), centre, 600, (1700, 850)).parts(list(kit.PARTS))
    line = [stand_places["feet"][0] + LEVEL * a for a in (-250, 1700)]
    ground = Part.makeBox((line[1] - line[0]).Length, 2000, 4, vec(0, -1000, -4))
    ground.Placement = FreeCAD.Placement(line[0], FreeCAD.Rotation(vec(0, 1, 0), base.NEW["design"]["lean_deg"]))
    stand.put(ground, "printed tray")
    kit.one(stand, "standing", "Standing with the front legs down, tipped back 20 degrees", [("Front legs, unfolded", mid("leg_front_right")), ("LiDAR and camera", mid("payload"))])


def main():
    places, mass, standing = balanced()
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    build(places["gap"], places["front"], folded=False)                 # the same with the legs down
    down = [{**o, "a": o["a"] + " (legs down)"} for o in kit.measure_overlaps()[0]]
    build(places["gap"], places["front"])
    rows, more = check(mass, standing, joints, overlaps + down, places)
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
    kit.CAD_FILE, kit.STEP_FILE = "sleek/cad/sleek.FCStd", "sleek/cad/sleek.step"
    kit.save_cad()

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, (float, np.floating)) else x
    used = ("sleek/drawing.json", "sleek/build.py", "compact/drawing.json", "compact/design.json", "compact/requirements.json", "compact/build.py", "compact/sizing.py", "winged/build.py", "winged/design.json", "winged/guards.py", "winged/stress.json", "winged/shared_rotors.py", "winged/sizing.py", "cad/rev5/build.py", "design/parts.json")
    data = {"inputs": {f: kit.sha256(f) for f in used}, "cad_sha256": kit.sha256(kit.CAD_FILE), "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, "mass_standing": {k: standing[k] for k in ("balance_mm", "balance_without_payload_mm")}, **more,
            "joints": joints, "overlaps": overlaps, "pairs_checked": pairs}
    (HERE / "results" / "cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    (HERE / "results" / "cad.md").write_text(text)
    views(places)


if __name__ == "__main__":
    self_test(next((a for a in sys.argv if a[:1].isdigit()), "1/1")) if "--self-test" in sys.argv else main()
