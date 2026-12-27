#!/usr/bin/env python3
"""Draw the tandem-wing drone with swivelling motors from tandem/drawing.json, weigh it and check it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python tandem/build.py [--no-views | --self-test [1/3]]

Writes tandem/cad/tandem.FCStd, tandem.step, *.png and tandem/results/cad.json, cad.md. --self-test spoils the drawing in several ways and
writes nothing; each time the check meant for it must fail.

mm and kg. Drawn level with the rotors leaning as in cruise: x forward, y left, z up. Wings, saddles, legs, pod and shapes come from
compact/build.py, given this design's numbers; compact/ itself is not changed.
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


size = load("tandem_sizing", HERE / "sizing.py")
base = load("compact_build", HERE.parent / "compact/build.py")
seven, kit, guards, np, Part, vec, box, rod = base.seven, base.kit, base.guards, base.np, base.Part, base.vec, base.box, base.rod
made, bought, tube, MASS, DISCS = seven.made, seven.bought, seven.tube, seven.MASS, seven.DISCS
given, limit, G = size.given, size.limit, size.G

NEW = json.loads((HERE / "drawing.json").read_text())
SHAPE = NEW["design"]
base.NEW["targets"].update(NEW["targets"])
base.NEW["drag"].update(NEW["drag"])
base.NEW["design"] = {**base.NEW["design"], "lean_deg": 0}
seven.CAD = {**seven.CAD, **NEW["cad"]}
cad, target = seven.cad, base.target
for name, extra in (("undrawn_kg", "undrawn_changes_kg"), ("equipment_places", "equipment_added")):
    seven.CAD[name] = {"value": {**cad(name), **{k: v for k, v in NEW[extra].items() if k != "_source"}}}
base.LEAN, base.UP, base.LEVEL = 0.0, vec(0, 0, 1), vec(1, 0, 0)       # this aircraft stands, hovers and cruises level
UP = base.UP
ROTOR, PACK, PROP = base.ROTOR, base.PACK, base.PROP
BOOM_Y = seven.BOOM_Y
ENDS = {"front": 1, "rear": -1}                                        # rotors above the front booms, below the rear ones
HUBS, AXLES, LEG = {}, {}, {}
_group = seven.group
seven.group = lambda n: ("swivels" if n.startswith(("mount", "cradle", "axle", "link", "servo_swivel", "bracket", "swivel_")) else "fins and post" if n.startswith(("tip_", "post")) else
                         "landing legs" if n.startswith("beam") else "fairings" if n.startswith("cover") else _group(n))


# ---------------------------------------------------------------- where the wings go

def layout():
    """Lift points of both wings from the balance point, by the sizing's rule for a steady aircraft."""
    (c1, c2), (b1, b2), s = SHAPE["chords_mm"], SHAPE["spans_mm"], SHAPE["between_mm"]
    k = size.value("tandem", "rear_wing_effect")
    r = c2 * b2 / (c1 * b1)
    mean = (c1 * b1 + c2 * b2) / (b1 + b2)
    steady = s * r * k / (1 + r * k)
    place = steady - size.value("tandem", "margin_chords") * mean
    return {"front": place, "rear": place - s, "steady": place - steady, "mean_chord": mean, "areas_m2": (c1 * b1 * 1e-6, c2 * b2 * 1e-6)}


def edges(end):
    """x of a wing's front and back edge."""
    c = SHAPE["chords_mm"][0 if end == "front" else 1]
    x = layout()[end]
    return x + 0.25 * c, x - 0.75 * c


def height(end):
    return 0 if end == "front" else cad("wing_gap_mm")


def boom_z(end):
    return height(end) - cad("boom_under_wing_mm")[0 if end == "front" else 1]


# ---------------------------------------------------------------- wings

def wing(end):
    """Draw one wing round its own origin with compact/'s functions, then rename its parts and move them into place."""
    i = 0 if end == "front" else 1
    held = dict(seven.CAD)
    seven.CHORD, seven.SPAN = SHAPE["chords_mm"][i], SHAPE["spans_mm"][i]
    seven.NOSE_EDGE, seven.TAIL_EDGE = 0.36 * seven.CHORD, -0.64 * seven.CHORD
    seven.SPAR_X, seven.CENTRE = seven.NOSE_EDGE - 0.30 * seven.CHORD, cad("centre_section_half_mm")
    seven.CAD["spar_centre_tube_mm"], seven.CAD["spar_sleeve_mm"] = seven.CAD[f"spar_{end}_mm"], seven.CAD[f"spar_{end}_sleeve_mm"]
    others, joins = dict(kit.PARTS), len(kit.INTENDED)     # out of the way, so that compact/'s functions see one wing only
    kit.PARTS.clear()
    base.wing()
    fore, aft = seven.NOSE_EDGE - cad("saddle_from_edge_mm")[0], seven.TAIL_EDGE + cad("saddle_from_edge_mm")[1]
    outside = []                                           # joints to parts that are not this wing's
    for side, s in (("left", 1), ("right", -1)):
        for where, x in (("fore", fore), ("aft", aft)):
            name = f"saddle_{side}_{where}"
            base.wrapped(name, x, s * BOOM_Y, cad("boom_tube_mm"), -cad("boom_under_wing_mm")[i], *cad("boom_saddle"))
            kit.join(name, f"patch_{name}", "bolted")
            outside.append((name, f"boom_{side}_{end}", "clamped"))
    if end == "front":
        for where, x in (("fore", fore), ("aft", aft)):
            name = f"saddle_middle_{where}"
            base.wrapped(name, x, 0, cad("backbone_tube_mm"), cad("backbone_z_mm"), *cad("backbone_saddle"))
            kit.join(name, f"patch_{name}", "bolted")
            outside.append((name, "backbone_rear", "clamped"))
    else:
        seven.CAD["patch_middle_mm"] = seven.CAD["patch_post_mm"]
        whole = base.patch("middle", 0, 0)
        post(whole)
        base.antennas()
        fins()
        outside += [(f"post_block_{n}", "backbone_rear", "clamped") for n in ("fore", "aft")]
    seven.CAD = held
    dx, dz = edges(end)[0] - seven.NOSE_EDGE, height(end)
    new, drawn = {n: f"{n}_{end}" for n in kit.PARTS}, dict(kit.PARTS)
    kit.PARTS.clear()
    kit.PARTS.update(others)
    for old, name in new.items():
        part = drawn[old]
        part["shape"].translate(vec(dx, 0, dz))
        part["item"] = name
        kit.PARTS[name] = part
        if old in MASS:
            MASS[name] = MASS.pop(old)
    kit.INTENDED[joins:] = [(new.get(a, a), new.get(b, b), *rest) for a, b, *rest in kit.INTENDED[joins:]]
    for a, b, kind in outside:
        kit.join(new[a], b, kind)


def post(whole):
    """The hollow post that holds the rear wing above the backbone. Drawn in the rear wing's own axes."""
    form, wall = cad("post_form_mm"), float(cad("post_skin").split("_")[2])
    r, z = cad("backbone_tube_mm")[0] / 2, cad("backbone_z_mm") - cad("wing_gap_mm")
    x = seven.NOSE_EDGE - 14 - 0.3 * form[0]
    foot = vec(x, 0, z + r + 1)
    top = vec(x, 0, 20)
    shell = base.sleeve(form, foot, top).cut([base.sleeve(form, foot - UP, top + UP, wall), whole])
    made("post", min(shell.Solids, key=lambda q: q.CenterOfGravity.z), cad("post_skin"), "equipment_tray")
    kit.join("post", "patch_middle", "bonded")
    places, long, high = cad("post_blocks_mm")
    inside = base.sleeve(form, foot, foot + UP * high, wall)
    for name, dx in zip(("fore", "aft"), places):
        at = x + dx
        neck = inside.cut(shell).common(box(at - long / 2, at + long / 2, -40, 40, z, z + 100))
        under = box(at - long / 2, at + long / 2, -8, 8, z, z + r + 1)
        ring = rod(r + 2, vec(at - long / 2, 0, z), vec(at + long / 2, 0, z))
        made(f"post_block_{name}", ring.fuse([under, neck]).cut([rod(r, vec(at - 100, 0, z), vec(at + 100, 0, z)), shell]).removeSplitter(), kit.ALU, "equipment_tray")
        kit.join(f"post_block_{name}", "post", "bonded")


def fins():
    """A fin on each tip of the rear wing."""
    long, high, thick, below = cad("tip_fin_mm")
    skin = cad("tail_skin_mm")
    for side, s in (("left", 1), ("right", -1)):
        y = s * (seven.SPAN / 2 + thick / 2 + 1.6)
        x = seven.TAIL_EDGE + long
        outline = [vec(x - a, y + h, -below) for a, h in base.strut(long, thick)]
        face = Part.Face(Part.makePolygon(outline + outline[:1]))
        hollow = face.makeOffset2D(-skin, 2).extrude(vec(0, 0, high + 2)).translated(vec(0, 0, -1))
        whole = face.extrude(vec(0, 0, high))
        made(f"tip_fin_{side}", whole.cut(hollow), cad("outer_skin"), "cover")
        root = seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, *sorted((s * seven.SPAN / 2, y))).common(box(x - long + 8, x - 6, -2000, 2000, -99, 99)).cut(whole)
        made(f"tip_root_{side}", max(root.Solids, key=lambda q: q.Volume), "printed", "equipment_tray")
        kit.join(f"tip_root_{side}", f"tip_fin_{side}", "bonded")
        kit.join(f"tip_root_{side}", f"wing_skin_{side}", "bolted to the end rib")


# ---------------------------------------------------------------- swivels, rotors and booms

def turned(shape, axle, degrees):
    out = shape.copy()
    out.rotate(axle, vec(0, 1, 0), degrees)
    return out


def hub(name, degrees):
    """The middle of a rotor's top face and the way it pushes, for any swivel angle."""
    end = name.split("_")[0]
    a = math.radians(degrees)
    push = vec(math.sin(a), 0, math.cos(a))
    return AXLES[name] + push * (ENDS[end] * (cad("cradle_mm")[0] + cad("pad_mm")[1] + cad("lift_motor_mm")[1])), push


def disc(name, degrees):
    at, push = hub(name, degrees)
    way = push * ENDS[name.split("_")[0]]
    return rod(PROP / 2, at - way * 7, at + way * 13)


def swivel(end, side, degrees):
    """One motor on its cradle, on an axle over (front) or under (rear) the boom's end, with its servo on the boom's other side."""
    up, y = ENDS[end], BOOM_Y * (1 if side == "left" else -1)
    name, boom, inward = f"{end}_{side}", f"boom_{side}_{end}", -up                     # inward: along x towards the wing
    x, z = up * cad("hub_reach_mm"), boom_z(end)
    r, wall = cad("boom_tube_mm")[0] / 2, cad("clamp_wall_mm")
    high, wide, t = cad("cradle_mm")
    long, lug = cad("swivel_lug_mm")
    pin = cad("axle_mm") / 2
    axle = vec(x, y, z + up * cad("axle_height_mm"))
    AXLES[name] = axle
    yy = vec(0, 1, 0)
    upright = lambda x0, x1, y0, y1, z0, z1: box(x0, x1, y0, y1, *sorted((axle.z + up * z0, axle.z + up * z1)))  # noqa: E731
    # Fixed: a clamp with a lug.
    ring = rod(r + wall, vec(x - long / 2, y, z), vec(x + long / 2, y, z))
    body = ring.fuse([box(x - 8, x + 8, y - lug / 2, y + lug / 2, *sorted((z, axle.z))), rod(8, axle - yy * (lug / 2), axle + yy * (lug / 2))])
    made(f"mount_{name}", body.cut([rod(r, vec(x - 100, y, z), vec(x + 100, y, z)), rod(pin, axle - yy * 50, axle + yy * 50)]).removeSplitter(), kit.ALU)
    kit.join(f"mount_{name}", boom, "clamped")
    outer = lug / 2 + 0.5 + t
    made(f"axle_{name}", rod(pin, axle - yy * outer, axle + yy * outer), kit.ALU, "equipment_tray")
    # Moving: a cradle of two cheeks and a pad, with a lever on one cheek.
    pad, thick = cad("pad_mm")
    parts = [rod(pad / 2, axle + UP * (up * high), axle + UP * (up * (high + thick)))]
    for s in (1, -1):
        a, b = sorted((y + s * (outer - t), y + s * outer))
        parts += [upright(x - wide / 2, x + wide / 2, a, b, 0, high), rod(wide / 2, vec(x, a, axle.z), vec(x, b, axle.z))]
    arm = cad("swivel_arm_mm")
    tip = vec(x + inward * arm, y + outer - t, axle.z)
    parts += [box(*sorted((x, tip.x)), y + outer - t, y + outer, axle.z - 5, axle.z + 5), rod(4.5, tip, tip + yy * (28 - outer + t))]
    cradle = parts[0].fuse(parts[1:]).cut(rod(pin, axle - yy * 50, axle + yy * 50)).removeSplitter()
    made(f"cradle_{name}", turned(cradle, axle, degrees), kit.ALU)
    kit.join(f"axle_{name}", f"mount_{name}", "turns in bearings")
    kit.join(f"axle_{name}", f"cradle_{name}", "pinned")
    foot = axle + UP * (up * (high + thick))
    top = foot + UP * (up * cad("lift_motor_mm")[1])
    blade = box(x - PROP / 2, x + PROP / 2, y - 12, y + 12, *sorted((top.z, top.z + up * 5)))
    kg = ROTOR.motor_kg + ROTOR.controller_kg + ROTOR.propeller_kg
    bought(f"motor_{name}", turned(rod(cad("lift_motor_mm")[0] / 2, foot, top).fuse(blade), axle, degrees), kg, 0.03 * kg, "motor")
    kit.join(f"motor_{name}", f"cradle_{name}", "bolted")
    # Servo flat against the boom's other side, on a printed strap, under a cover, with a rod to the lever.
    a, b, h = cad("swivel_servo_mm")
    face = z - up * (r + wall + 2)
    near, far = sorted((x + inward * 5, x + inward * (5 + a)))
    servo = size.D["swivel"]["servo"]
    bought(f"servo_swivel_{name}", box(near, far, y + 28 - b, y + 28, *sorted((face, face - up * h))), servo["mass_kg"], servo["mass_tolerance_kg"])
    s0, s1 = sorted((x + inward * 27, x + inward * (5 + a)))
    strap = rod(r + 2.5, vec(s0, y, z), vec(s1, y, z)).fuse(box(s0, s1, y - 10, y + 16, *sorted((z, face)))).cut(rod(r, vec(s0 - 9, y, z), vec(s1 + 9, y, z)))
    strap = strap.common(box(s0, s1, y - 50, y + 50, *sorted((face, z + up * 60)))).removeSplitter()
    made(f"bracket_{name}", strap, "printed", "equipment_tray")
    kit.join(f"bracket_{name}", boom, "clamped")
    kit.join(f"bracket_{name}", f"servo_swivel_{name}", "screwed")
    end_of = vec(tip.x, 0, tip.z) - vec(axle.x, 0, axle.z)
    q = math.radians(degrees)
    reach = vec(end_of.x * math.cos(q) + end_of.z * math.sin(q), 0, -end_of.x * math.sin(q) + end_of.z * math.cos(q))
    pull = vec(axle.x + reach.x, y + 25, axle.z + reach.z)
    link = rod(2.5, vec(pull.x, pull.y, face), pull).cut(kit.PARTS[f"cradle_{name}"]["shape"])
    made(f"link_{name}", max(link.Solids, key=lambda k: k.Volume), kit.ALU, "equipment_tray")
    kit.join(f"link_{name}", f"cradle_{name}", "ball joint")
    kit.join(f"link_{name}", f"servo_swivel_{name}", "ball joint")
    low, top_z = sorted((face, face - up * h))
    thin = float(cad("fairing_skin").split("_")[2])
    for part, at, length, way in (("nose", far, 24, 1), ("tail", near, 45, -1)):
        cap = base.nose(at, length, b, low, top_z, (low + top_z) / 2, thin, way).translated(vec(0, y + 28 - b / 2, 0))
        made(f"cover_{part}_{name}", cap, cad("fairing_skin"), "cover")
        kit.join(f"cover_{part}_{name}", f"servo_swivel_{name}", "clipped")
    at, _ = hub(name, degrees)
    HUBS[name] = at
    own = tuple(f"{p}_{name}" for p in ("motor", "cradle", "axle", "mount", "link"))
    DISCS[f"rotor, {end} {side}"] = (disc(name, degrees), own)


def booms(degrees):
    out = {}
    for end, up in ENDS.items():
        fore, aft = edges(end)
        a, b = sorted((aft - 8 if end == "front" else fore + 8, up * (cad("hub_reach_mm") + cad("motor_edge_mm"))))
        out[end] = (a, b)
        for side, s in (("left", 1), ("right", -1)):
            tube(f"boom_{side}_{end}", cad("boom_tube_mm"), (a, s * BOOM_Y, boom_z(end)), (b, s * BOOM_Y, boom_z(end)))
            swivel(end, side, degrees)
    return out


# ---------------------------------------------------------------- legs

def socket(name, on, pipe_size, end, way, at):
    """A metal ring on a tube's end and, beyond that end, an upright socket for the leg. end: where the tube stops; way: unit vector out of it."""
    long, ring, wall, tall = cad("leg_socket_mm")
    r, w = pipe_size[0] / 2, cad("leg_guide_tube_mm")[0] / 2
    middle = vec(at.x, at.y, end.z)
    body = rod(r + ring, end - way * long, end + way * 2).fuse([rod(w + wall, middle - UP * (tall / 2), middle + UP * (tall / 2)), rod(r * 0.8, end, middle)])
    shape = body.cut([rod(r, end - way * 200, end), rod(w, middle - UP * 200, middle + UP * 200)])
    made(f"leg_clamp_{name}", max(shape.removeSplitter().Solids, key=lambda q: q.Volume), kit.ALU, "equipment_tray")
    kit.join(f"leg_clamp_{name}", on, "clamped")
    kit.join(f"leg_clamp_{name}", f"leg_guide_{name}", "bonded")


def leg(name, on, pipe_size, end, way):
    """One sliding leg just beyond a tube's end, with foam inside. It starts above the tube, so that its length fits."""
    slider, guide, ring = cad("leg_slider_tube_mm"), cad("leg_guide_tube_mm"), cad("leg_socket_mm")
    w, foam = guide[0] / 2, cad("leg_foam_mm")
    at_xy = end + way * (w + ring[2] + 1)
    at = lambda d: vec(at_xy.x, at_xy.y, cad("leg_top_z_mm") - d)  # noqa: E731
    top = foam + 10
    low = top + cad("leg_overlap_mm")
    length = low + 4 + cad("leg_travel_mm") + 8
    LEG[name] = base.sliding(name, at, 0, top, low, length, guide, slider)
    del kit.INTENDED[-5]                                    # compact/'s own clamp joint; socket() makes it here
    socket(name, on, pipe_size, end, way, at(0))
    made(f"leg_cap_{name}", rod(w + 2, at(12), at(-3)).cut(rod(w, at(13), at(0))), kit.ALU, "equipment_tray")
    made(f"leg_foam_{name}", rod(guide[1] / 2, at(0), at(foam)), "foam_column", "arm_tube")
    base.foot(name, at, length, slider[0])
    upper, lower, wall = cad("leg_fairing_upper_mm"), cad("leg_fairing_lower_mm"), float(cad("fairing_skin").split("_")[2])
    below = cad("leg_top_z_mm") - end.z + ring[3] / 2
    made(f"leg_fairing_upper_{name}", base.sleeve(upper, at(below + 2), at(low - 16)).cut(rod(w, at(0), at(low))), "fairing_foam", "cover")
    above = cad("leg_top_z_mm") - end.z - ring[3] / 2 - 2
    made(f"leg_fairing_top_{name}", base.sleeve(upper, at(above), at(13)).cut(rod(w, at(-9), at(low))), "fairing_foam", "cover")
    kit.join(f"leg_fairing_top_{name}", f"leg_guide_{name}", "bonded")
    shell = base.sleeve(lower, at(low - 26), at(length - 9)).cut(base.sleeve(lower, at(low - 27), at(length - 8), wall))
    made(f"leg_fairing_lower_{name}", shell, cad("fairing_skin"), "cover")
    made(f"leg_fairing_floor_{name}", base.sleeve(lower, at(length - 13), at(length - 9), wall).cut(rod(slider[0] / 2 + 2.5, at(low), at(length))), cad("outer_rib"), "equipment_tray")
    for a, b, kind in ((f"leg_cap_{name}", f"leg_guide_{name}", "bonded"), (f"leg_foam_{name}", f"leg_cap_{name}", "rests"), (f"leg_foam_{name}", f"leg_guide_{name}", "slides"), (f"leg_piston_{name}", f"leg_foam_{name}", "rests"),
                       (f"leg_fairing_upper_{name}", f"leg_guide_{name}", "bonded"), (f"leg_fairing_floor_{name}", f"foot_{name}", "bonded"), (f"leg_fairing_floor_{name}", f"leg_fairing_lower_{name}", "bonded")):
        kit.join(a, b, kind)
    return at(length)


def beam_z():
    return cad("backbone_z_mm") + (cad("backbone_tube_mm")[0] + cad("leg_beam_mm")[0]) / 2 + 2


def legs():
    """Two legs on a beam across the backbone and one at the backbone's tail end. Returns the ground's height and the feet."""
    size_, (x, y) = cad("leg_beam_mm"), cad("leg_beam_at_mm")
    r, out = size_[0] / 2, cad("leg_guide_tube_mm")[0] / 2 + cad("leg_socket_mm")[2] + 1
    z, half = beam_z(), y - out
    tube("beam", size_, (x, -half, z), (x, half, z))
    back = cad("backbone_tube_mm")[0] / 2
    lower = cad("backbone_z_mm")
    block = box(x - r - 3, x + r + 3, -back - 3, back + 3, lower, z).fuse([rod(r + 2, vec(x, -back - 3, z), vec(x, back + 3, z)), rod(back + 2, vec(x - r - 3, 0, lower), vec(x + r + 3, 0, lower))])
    made("saddle_beam", block.cut([rod(r, vec(x, -90, z), vec(x, 90, z)), rod(back, vec(x - 90, 0, lower), vec(x + 90, 0, lower))]).removeSplitter(), kit.ALU, "equipment_tray")
    kit.join("saddle_beam", "beam", "clamped")
    kit.join("saddle_beam", "backbone_rear", "clamped")
    form = cad("leg_beam_sleeve_mm")
    for side, s in (("left", 1), ("right", -1)):
        a, b = s * (back + 4), s * (half - cad("leg_socket_mm")[0] - 1)
        corners = [vec(x + 0.3 * form[0] - p, a, z + h) for p, h in base.strut(*form)]
        sleeve = Part.Face(Part.makePolygon(corners + corners[:1])).extrude(vec(0, b - a, 0))
        made(f"beam_fairing_{side}", sleeve.cut(rod(r, vec(x, -500, z), vec(x, 500, z))), "fairing_foam", "cover")
        kit.join(f"beam_fairing_{side}", "beam", "bonded")
    feet = [leg("tail", "backbone_rear", cad("backbone_tube_mm"), vec(cad("tail_leg_x_mm") + out, 0, cad("backbone_z_mm")), vec(-1, 0, 0))]
    feet += [leg(f"front_{side}", "beam", size_, vec(x, s * half, z), vec(0, s, 0)) for side, s in (("left", 1), ("right", -1))]
    return feet[0].z, feet


def backbone():
    out = cad("leg_guide_tube_mm")[0] / 2 + cad("leg_socket_mm")[2] + 1
    a, b = cad("tail_leg_x_mm") + out, edges("front")[0] - 12
    tube("backbone_rear", cad("backbone_tube_mm"), (a, 0, cad("backbone_z_mm")), (b, 0, cad("backbone_z_mm")))


def parachute():
    """The canister on a seat on the backbone, over the balance point, pointing up."""
    across, long = cad("parachute_mm")
    z, r, wall = cad("backbone_z_mm"), cad("backbone_tube_mm")[0] / 2, cad("seat_wall_mm")
    start = vec(0, 0, z + cad("parachute_seat_mm"))
    seat = rod(across / 2 - 8, vec(0, 0, z), start).cut(rod(across / 2 - 8 - wall, vec(0, 0, z - 1), start - UP * wall))
    seat = seat.fuse(rod(r + wall, vec(-across / 2 + 8, 0, z), vec(across / 2 - 8, 0, z))).cut(rod(r, vec(-200, 0, z), vec(200, 0, z)))
    made("saddle_parachute", max(seat.removeSplitter().Solids, key=lambda s: s.Volume), "printed", "equipment_tray")
    value, worst, _, _ = base.sr.CHOICES["parachute_kg"]
    bought("parachute", rod(across / 2, start, start + UP * long), value, worst - value)
    kit.join("saddle_parachute", "backbone_rear", "clamped")
    kit.join("saddle_parachute", "parachute", "bolted")
    form, thin = cad("parachute_fairing_mm"), float(cad("fairing_skin").split("_")[2])
    low, top = vec(0, 0, z), start + UP * (long - 20)
    shell = base.sleeve(form, low, top).cut([base.sleeve(form, low - UP, top + UP, thin), rod(r, vec(-400, 0, z), vec(400, 0, z))])
    made("parachute_fairing", max(shell.Solids, key=lambda s: s.Volume), cad("fairing_skin"), "cover")
    made("parachute_fairing_lid", base.sleeve(form, top - UP * thin, top, thin).cut(rod(across / 2, start, top + UP)), cad("fairing_skin"), "cover")
    kit.join("parachute_fairing", "backbone_rear", "bonded")
    kit.join("parachute_fairing_lid", "parachute_fairing", "bonded")
    return start + UP * long


# ---------------------------------------------------------------- the whole

def build(shift, degrees):
    for store in (kit.PARTS, kit.BOLTS, MASS, DISCS, HUBS, AXLES, LEG):
        store.clear()
    kit.INTENDED.clear()
    seven.UNDRAWN[:] = [(k, *v) for k, v in cad("undrawn_kg").items()]
    backbone()
    for end in ENDS:
        wing(end)
    ends = booms(degrees)
    ground, feet = legs()
    eye = base.pod(shift)
    mouth = parachute()
    kit.BOXES = {n: kit.corners_of(p["shape"]) for n, p in kit.PARTS.items()}
    return {"booms": ends, "ground": ground, "feet": feet, "eye": eye, "mouth": mouth, "shift": shift}


def balanced(degrees=None):
    """Move the pod until the aircraft balances where the wings need it."""
    shift = 0.0
    for _ in range(8):
        places = build(shift, SHAPE["cruise_deg"] if degrees is None else degrees)
        mass = seven.weigh()
        x = mass["balance_mm"][0]
        if abs(x) < 0.5:
            break
        moved = sum(i["kg"] for i in mass["items"] if i["name"].startswith(("pod", "battery", "shelf")) or i["name"] in cad("equipment_places") and i["name"] != "rangefinder")
        shift -= x * mass["total_kg"] / moved
    places["pod_front"] = cad("pod_front_mm") + shift
    return places, mass


# ---------------------------------------------------------------- hand checks

def modulus(pipe_size):
    return base.second_moment(pipe_size) / (pipe_size[0] / 2)


def tube_checks(mass, share, places):
    """Bending stress x 1.5 in each main tube, MPa, and how fast the boom ends shake, turns a second."""
    factor, load, kg = limit("strength_safety_factor"), given("load_factor"), mass["worst_case_kg"]
    out = {}
    for i, (end, part) in enumerate((("front", share), ("rear", 1 - share))):
        half = SHAPE["spans_mm"][i] / 2000
        lift = load * kg * G * part

        def moment(y):                                       # elliptical lift beyond y on one half
            n = 400
            return sum(lift / 2 * 4 / (math.pi * half) * math.sqrt(1 - (p / half) ** 2) * (p - y) * (half - y) / n for p in (y + (half - y) * (j + 0.5) / n for j in range(n)))  # noqa: B023
        size_ = cad(f"spar_{end}_mm")
        out[f"{end} wing spar at the middle"] = 1000 * factor * moment(0) / modulus(size_)
        sleeve = (size_[1], cad(f"spar_{end}_sleeve_mm")[1])
        out[f"{end} wing spar's metal sleeve at the joint"] = 1000 * factor * moment(cad("centre_section_half_mm") / 1000) / modulus(sleeve)
    pull = ROTOR.rows[-1][0] / 1000 * G * 1.292 / ROTOR.bench
    reach = {end: cad("hub_reach_mm") - abs(edges(end)[0 if end == "front" else 1]) + cad("saddle_from_edge_mm")[0 if end == "front" else 1] for end in ENDS}
    out["booms, motor at full thrust"] = factor * pull * max(reach.values()) / modulus(cad("boom_tube_mm"))
    # Hard landing: 170 mm of foam travel at 3 m/s, foam 65% even.
    hard = (1 + 9 / (2 * G * cad("leg_travel_mm") / 1000)) / 0.65
    x, y = cad("leg_beam_at_mm")
    tail = -cad("tail_leg_x_mm")
    out["leg beam, hard landing"] = factor * hard * kg * G * tail / (tail + x) / 2 * y / modulus(cad("leg_beam_mm"))
    # The backbone holds the wings' ends up between the legs, and in flight the pod hangs from it between the wings.
    rear = sum(i["kg"] for i in mass["items"] if i["at_mm"][0] < -500)
    arm = -sum(i["kg"] * i["at_mm"][0] for i in mass["items"] if i["at_mm"][0] < -500) / rear
    front = sum(i["kg"] for i in mass["items"] if i["at_mm"][0] > x + 60)
    lever = sum(i["kg"] * i["at_mm"][0] for i in mass["items"] if i["at_mm"][0] > x + 60) / front - x
    middle = sum(i["kg"] for i in mass["items"] if abs(i["at_mm"][0]) < 400)
    out["backbone, pod hanging in a gust"] = factor * load * middle * G / 2 * (SHAPE["between_mm"] / 2 - 150) / modulus(cad("backbone_tube_mm"))
    out["backbone, front wing and rotors in a hard landing"] = factor * hard * front * G * lever / modulus(cad("backbone_tube_mm"))
    ends = {n: next(i["kg"] for i in mass["items"] if i["name"] == n) for n in kit.PARTS if n.endswith("_left") and seven.group(n) in ("swivels", "lift motors", "fairings") and ("front" in n or "rear" in n) and not n.startswith("leg")}
    shakes = {}
    for end in ENDS:
        on = sum(kg_ for n, kg_ in ends.items() if n.endswith(f"{end}_left"))
        shakes[f"{end} boom end"] = size.shaking(reach[end] / 1000, on, cad("boom_tube_mm"))
    return out, shakes, {"hard_landing_g": hard, "tail_overhang_mm": arm}


def shadow(names, step=0.5):
    """Area that parts cover together when seen from the front, mm2, on a grid."""
    cells = set()
    for n in names:
        points, triangles = kit.PARTS[n]["shape"].tessellate(0.2)
        for tri in triangles:
            p = np.array([[points[i].y, points[i].z] for i in tri]) / step
            (a, b), (u, v) = p.min(0), p.max(0)
            y, z = np.meshgrid(np.arange(math.floor(a), math.ceil(u) + 1) + 0.5, np.arange(math.floor(b), math.ceil(v) + 1) + 0.5)
            side = [(p[j][0] - p[i][0]) * (z - p[i][1]) - (p[j][1] - p[i][1]) * (y - p[i][0]) for i, j in ((0, 1), (1, 2), (2, 0))]
            inside = np.all([s >= 0 for s in side], 0) | np.all([s <= 0 for s in side], 0)
            cells.update(zip((y[inside] - 0.5).astype(int).tolist(), (z[inside] - 0.5).astype(int).tolist()))
    return len(cells) * step ** 2


def drag_areas():
    """Drag over air pressure for each group of drawn parts, m2, by hand, with compact/'s coefficients."""
    c = {k: v["value"] for k, v in base.NEW["drag"].items() if k != "_about"}
    b = kit.BOXES
    front = lambda n: (b[n][1][1] - b[n][0][1]) * (b[n][1][2] - b[n][0][2])  # noqa: E731
    tall = lambda n: b[n][1][2] - b[n][0][2]  # noqa: E731
    long = lambda n: b[n][1][0] - b[n][0][0]  # noqa: E731
    guide, chute = cad("leg_guide_tube_mm")[0], cad("parachute_fairing_mm")[1]
    fin, wide = cad("tip_fin_mm"), cad("lift_motor_mm")
    thin = size.value("drag", "thin_wing_share")
    wings = sum(layout()["areas_m2"]) * 1e6 + 2 * fin[0] * fin[1]
    one_leg = c["streamlined_rod"] * (cad("leg_fairing_upper_mm")[1] * tall("leg_fairing_upper_tail") + cad("leg_fairing_lower_mm")[1] * tall("leg_fairing_lower_tail") + cad("leg_fairing_upper_mm")[1] * tall("leg_fairing_top_tail")) + c["round_rod"] * (guide + 4) * 60
    mm2 = {"wings and tip fins": c["surfaces"] * thin * wings, "pod": c["faired_box"] * front("pod"), "sensor": c["faired_box"] * front("payload"), "legs": 3 * one_leg,
           "leg beam": c["streamlined_tube"] * cad("leg_beam_sleeve_mm")[1] * 2 * (cad("leg_beam_at_mm")[1] - 60) + c["flat_box"] * front("saddle_beam"),
           "parachute": c["streamlined_tall"] * chute * tall("parachute_fairing") + c["short_cylinder"] * cad("parachute_mm")[0] * 20, "motors": 4 * c["short_cylinder"] * wide[0] * wide[1],
           "swivels": 4 * c["flat_box"] * shadow([f"{n}_front_left" for n in ("mount", "cradle", "axle")]) + 4 * c["faired_box"] * front("servo_swivel_front_left") + 4 * c["round_rod"] * 5 * tall("link_front_left"),
           "post under the rear wing": c["streamlined_tube"] * cad("post_form_mm")[1] * cad("wing_gap_mm"),
           "mounts under the wings": c["flat_box"] * sum(front(n) for n in b if n.startswith(("saddle_left", "saddle_right", "saddle_middle"))) / 2,
           "tubes along the wind": c["tube_skin"] * math.pi * (2 * cad("boom_tube_mm")[0] * (long("boom_left_front") + long("boom_left_rear")) + cad("backbone_tube_mm")[0] * long("backbone_rear"))}
    out = {k: v * 1e-6 for k, v in mm2.items()}
    return {**out, "where parts meet": c["joining_share"] * sum(out.values())}


def flown(kg, area, share):
    """(survey line km, minutes, W in cruise, turns a second, battery amperes in hover) with the drawn weight and drag."""
    spans = [s / 1000 for s in SHAPE["spans_mm"]]
    level = size.cruise(ROTOR, kg, area, share, spans, cad("wing_gap_mm") / 1000, size.value("tandem", "span_efficiency"), SHAPE["cruise_deg"])
    out = size.survey(ROTOR, kg, base.NEW["design"]["battery"], level)
    return (out[0], out[1], out[3], level["turns"], out[4]) if out else (0.0, 0.0, 0.0, 1.0, 999.0)


def stall(kg, share):
    """Speed at which the front wing stalls, and the rear wing: the front one must go first."""
    s1, s2 = layout()["areas_m2"]
    speed = lambda part, area, most: math.sqrt(part * kg * G / (0.5 * size.HOT * area * most))  # noqa: E731
    return speed(share, s1, size.value("tandem", "front_max_lift")), speed(1 - share, s2, size.value("tandem", "rear_max_lift"))


# ---------------------------------------------------------------- checks

def swivel_travel():
    """Over the whole travel: the smallest gap from a rotor to anything that is not its own, and any moving part that runs into something."""
    angles = sorted({SHAPE["swivel_deg"][0], 0, SHAPE["cruise_deg"], SHAPE["swivel_deg"][1]})
    gap, hits = (1e9, "", 0), []
    for name in AXLES:
        own = DISCS[f"rotor, {name.replace('_', ' ')}"][1]
        moving = (f"motor_{name}", f"cradle_{name}")
        for a in angles:
            d, near = kit.nearest(disc(name, a), [n for n in kit.PARTS if n not in own])
            for other in AXLES:
                if other != name:
                    d, near = min((d, near), *(((disc(name, a).distToShape(disc(other, b))[0]), f"rotor {other}") for b in angles))
            gap = min(gap, (d, f"{name.replace('_', ' ')} at {a} degrees to {near}", a))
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
    out = {"backbone": span("backbone_rear"), "pod": span("pod"), "leg beam": span("beam"), "leg": span("leg_guide_tail", "leg_tail")}
    for end in ENDS:
        out |= {f"{end} wing's middle": span(f"wing_skin_centre_{end}"), f"{end} wing's outer piece": span(f"wing_skin_left_{end}", f"spar_left_{end}", f"spar_sleeve_left_{end}"), f"{end} boom, propeller off": span(f"boom_left_{end}")}
    return out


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
    wings, s = layout(), SHAPE["between_mm"]
    full, empty = vec(*mass["balance_mm"]), vec(*mass["balance_without_payload_mm"])
    share = 1 - (wings["front"] - full.x) / s
    steady = {k: (c.x - wings["steady"]) / wings["mean_chord"] for k, c in (("with", full), ("without", empty))}
    middle = sum(hub(n, 0)[0].x for n in AXLES) / 4
    hover = {"with": full.x - middle, "without": empty.x - middle}
    ground = places["ground"]
    lowest_rotor = min(disc(n, a).BoundBox.ZMin for n in AXLES for a in (0, SHAPE["swivel_deg"][0])) - ground
    tips = {k: base.tip_over(c, places["feet"], ground) for k, c in (("with", full), ("without", empty))}
    high = {n: h[0] for n, h in base.heights(ground).items()}
    lowest = min(high, key=high.get)
    stress, shakes, landing = tube_checks(mass, share, places)
    left = high[lowest] - cad("leg_travel_mm")
    gap, hits = swivel_travel()
    b = kit.BOXES["battery_1"]
    way = box(b[1][0] + 0.1, b[1][0] + 400, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] + 0.5, b[1][2] - 0.5)
    blocked = [f"{m} in front of the battery" for m in base.free(way, ("pod_nose", "battery_1"))]
    b = kit.BOXES["payload"]
    way = box(b[0][0] + 0.5, b[1][0] - 0.5, b[0][1] + 0.5, b[1][1] - 0.5, b[0][2] - 100, b[0][2] - 0.1)
    blocked += [f"{m} under the payload" for m in base.free(way, ("payload",))]
    half, far = target("sensor_view_deg"), 1500
    seen = base.free(Part.makeCone(1, far * math.tan(math.radians(half)), far, places["eye"] - UP, vec(0, 0, -1)), ("payload",))
    across, reach = cad("parachute_way_mm")
    chute = {k: base.free(rod(across / 2, places["mouth"] + UP, places["mouth"] + d * reach), ("parachute",)) for k, d in (("hovering", UP), ("cruising", vec(-math.sin(math.radians(10)), 0, math.cos(math.radians(10)))))}
    size_of = pieces()
    most, hard = max(size_of, key=size_of.get), max(stress, key=stress.get)
    drag = drag_areas()
    area = sum(drag.values())
    now, heavy = (flown(mass[k], area, share) for k in ("total_kg", "worst_case_kg"))
    slow, slow_heavy = stall(mass["total_kg"], share), stall(mass["worst_case_kg"], share)
    near = min(shakes, key=lambda k: abs(shakes[k] / now[3] - 1))
    fin = cad("tip_fin_mm")
    fins_now = (2 * fin[0] * fin[1] + cad("post_form_mm")[0] * cad("wing_gap_mm")) * 1e-6 * -wings["rear"] / 1000
    fins_need = size.value("tandem", "fin_volume") * sum(wings["areas_m2"]) * max(SHAPE["spans_mm"]) / 1000
    amps = size.one.D["batteries"][base.NEW["design"]["battery"]]["constant_current_a"]
    reserve = 4 * ROTOR.most_thrust(size.THIN) * size.value("tandem", "hover_lift_kept") / (mass["total_kg"] * G)
    strength, away, clear, under = given("spar_strength_mpa"), target("boom_away_from_rotor"), target("rotor_above_ground_mm"), target("under_payload_mm")
    say = lambda d: "clear" if not any(d.values()) else "; ".join(f"{k}: {', '.join(v)}" for k, v in d.items() if v)  # noqa: E731
    rows = [
        ("parts joined to the frame", f"{len(linked)} of {len(kit.PARTS)}" + (f"; loose: {', '.join(loose)}" if loose else ""), "all", not loose),
        ("overlapping parts", str(len(overlaps)) + (": " + ", ".join(f"{o['a']} and {o['b']}" for o in overlaps[:8]) if overlaps else ""), "0", not overlaps),
        ("worst-case weight, kg", f"{mass['worst_case_kg']:.2f}", f"at most {target('worst_case_kg'):g}", mass["worst_case_kg"] <= target("worst_case_kg")),
        ("steady in flight: balance point ahead of the neutral one, mean chords", f"{steady['with']:.2f} with payload, {steady['without']:.2f} without", f"at least {target('steady_chords'):g}", min(steady.values()) >= target("steady_chords")),
        ("balance point in hover, mm forward of the rotors' centre", f"{hover['with']:.0f} with payload, {hover['without']:.0f} without", "within 20", max(map(abs, hover.values())) <= 20),
        ("sideways balance, mm", f"{full.y:.0f}", "within 20", abs(full.y) <= 20),
        ("smallest rotor gap over the swivels' travel, mm", f"{gap[0]:.0f}, {gap[1]}", f"at least {target('propeller_gap_mm'):g}", gap[0] >= target("propeller_gap_mm") - 0.01),
        ("swivels turn freely over their travel", "; ".join(hits[:4]) or "free", "free", not hits),
        ("lowest rotor above the ground, mm", f"{lowest_rotor:.0f}", f"at least {clear:g}", lowest_rotor >= clear),
        ("tips over when standing, degrees", f"{tips['with']:.0f} with payload, {tips['without']:.0f} without", f"at least {target('tip_over_deg'):g}", min(tips.values()) >= target("tip_over_deg")),
        ("lowest part above the ground, legs aside, mm", f"{high[lowest]:.0f}, {lowest}", f"at least {under:g}", high[lowest] >= under),
        ("the same with the legs fully in, mm", f"{left:.0f}", f"at least {target('clear_when_legs_bend_mm'):g}", left >= target("clear_when_legs_bend_mm")),
        ("legs have room to slide, mm", f"{min(LEG.values()):.0f}", f"at least {cad('leg_travel_mm'):g}", min(LEG.values()) >= cad("leg_travel_mm") - 0.01),
        ("stall speed with the drawn weight, m/s", f"{max(slow):.1f}; {max(slow_heavy):.1f} at the worst-case weight", f"at most {limit('stall_speed_max_m_s'):g}", max(slow) <= limit("stall_speed_max_m_s") + 1e-6),
        ("the front wing stalls first", f"front at {slow[0]:.1f} m/s, rear at {slow[1]:.1f}", "front at the higher speed", slow[0] > slow[1]),
        ("fin area x arm, m3", f"{fins_now:.3f}", f"at least {fins_need:.3f}", fins_now >= fins_need - 5e-4),
        (f"sensor's view, {half:g} degrees either side of straight down", ", ".join(seen) or "clear", "clear", not seen),
        ("parachute's way out", say(chute), "clear", not any(chute.values())),
        ("way out for battery and payload", "clear" if not blocked else "; ".join(blocked), "clear, no tools", not blocked),
        ("longest carried piece, m", f"{size_of[most] / 1000:.2f}, {most}", f"at most {limit('longest_carried_piece_m'):g}", size_of[most] <= 1000 * limit("longest_carried_piece_m") + 0.01),
        ("highest tube bending stress by hand x 1.5, MPa", f"{stress[hard]:.0f}, {hard}", f"at most {strength:g}", stress[hard] <= strength),
        ("booms away from the rotors' cruise speed, turns a second", f"{shakes[near]:.0f}, {near}, against {now[3]:.0f}", f"at least {100 * away:g}% apart", abs(shakes[near] / now[3] - 1) >= away),
        ("lift in reserve at 2000 m, thrust over weight", f"{reserve:.2f}", f"at least {limit('lift_reserve_min'):g}", reserve >= limit("lift_reserve_min")),
        ("battery current in hover, A", f"{now[4]:.0f}; {heavy[4]:.0f} at the worst-case weight", f"at most {amps:g}", now[4] <= amps),
        ("survey line with the drawn weight and drag, km", f"{now[0]:.1f}; {heavy[0]:.1f} at the worst-case weight", f"at least {limit('survey_line_min_km'):g}", now[0] >= limit("survey_line_min_km")),
        *([guards.walls(kit.PARTS)] if walls else []), guards.stock_sizes(kit.PARTS)]
    return rows, {"front_share": share, "pieces_mm": size_of, "tube_stress_mpa": stress, "boom_turns_a_second": shakes, "rotor_turns_a_second_in_cruise": now[3], **landing, "hubs_in_cruise_mm": {k: list(v) for k, v in HUBS.items()},
                  "axles_mm": {k: list(v) for k, v in AXLES.items()}, "wings_mm": wings, "ground_mm": ground, "pod_front_mm": places["pod_front"], "drag_area_m2": drag,
                  "as_drawn": {k: {"survey_km": v[0], "flight_min": v[1], "cruise_w": v[2], "hover_a": v[4]} for k, v in (("nominal", now), ("worst case", heavy))}}


# ---------------------------------------------------------------- self-test

LEAD = {"undrawn_kg": {**cad("undrawn_kg"), "lead": [2.0, 0, 0]}}
LIGHT = {"undrawn_kg": {**cad("undrawn_kg"), "helium": [-2.0, 0, 0]}}
SPOILT = [      # (what is done, checks that must fail, dimensions changed; "design x" changes the layout, "moved" shifts something after balancing)
    ("2 kg of lead", ("stall speed",), LEAD),
    ("2 kg taken away", ("PASS worst-case weight", "PASS lift in reserve", "PASS battery current"), LIGHT),      # these fail as drawn, so here they must pass
    ("short cradles", ("smallest rotor gap",), {"cradle_mm": [18, 18, 2.0]}),
    ("low axles", ("swivels turn freely",), {"axle_height_mm": 22, "cradle_mm": [22, 18, 2.0]}),
    ("rear rotors nearer than the front ones", ("balance point in hover",), {"moved rear axles": 120}),
    ("payload hung 80 mm too far back", ("steady in flight",), {"moved balance": -80}),
    ("balance point far back", ("the front wing stalls first",), {"moved balance": -300}),
    ("small tip fins", ("fin area",), {"tip_fin_mm": [185, 180, 12, 60]}),
    ("narrow stance", ("tips over",), {"leg_beam_at_mm": [255, 200]}),
    ("legs set high", ("the same with the legs fully in", "lowest part above the ground", "lowest rotor above the ground"), {"leg_top_z_mm": 330}),
    ("soft booms", ("booms away from the rotors",), {"boom_tube_mm": [30, 27]}),
    ("thin front spar", ("highest tube bending stress",), {"spar_front_mm": [14, 12]}),
    ("a tube nobody sells", ("tubes are sold",), {"backbone_tube_mm": [31, 28]}),
    ("long tail end", ("longest carried piece",), {"tail_leg_x_mm": -960}),
    ("battery drawn too wide", ("overlapping parts",), {"battery_aside_mm": 0}),
    ("lights left hanging in the air", ("parts joined",), {"equipment_places": {**cad("equipment_places"), "lights": ["lights", "under", -300, 0, False]}}),
    ("thin motor clamps", ("thinnest wall",), {"clamp_wall_mm": 1.0}),
    ("sensor that needs 75 degrees", ("sensor's view",), {"target sensor_view_deg": 75}),
    ("parachute that needs a wide way out", ("parachute's way out",), {"parachute_way_mm": [900, 1000]}),
    ("battery all on one side", ("sideways balance",), {"battery_aside_mm": -120}),
]


def self_test(part):
    share, shares = (int(v) for v in part.split("/"))
    kept, targets, shape, missed = dict(seven.CAD), json.loads(json.dumps(base.NEW["targets"])), json.loads(json.dumps(SHAPE)), []
    # Drawn weight and drag given back to the sizing must return the sizing's own range.
    r = size.tandem({"front_span": 2.2, "rear_span": 2.4, "ratio": 1.4, "between": 1.2, "lean": 25, "rotor": base.NEW["design"]["rotor"]})
    assert math.isclose(flown(r["kg"], r["drag_cm2"] * 1e-4, r["front_share"])[0], r["km"], rel_tol=0.001)
    # A 40 x 20 mm servo covers 800 mm2 from the front.
    build(0, 0)
    assert math.isclose(shadow(["servo_swivel_front_left"]), 800, rel_tol=0.03), shadow(["servo_swivel_front_left"])
    # The range check fails as drawn; with today's drone's weight and less drag it must pass, and more drag must cost range.
    assert flown(11.3, 0.045, 0.52)[0] > limit("survey_line_min_km") > flown(11.3, 0.09, 0.52)[0]
    # By hand: a 35/32 tube has 1268 mm3.
    assert math.isclose(modulus((35, 32)), 1268, rel_tol=0.001)
    for what, names, change in SPOILT[share - 1::shares]:
        seven.CAD = {**kept, **{k: {"value": v} for k, v in change.items() if " " not in k}}
        base.NEW["targets"] = {**targets, **{k[7:]: {"value": v} for k, v in change.items() if k.startswith("target ")}}
        SHAPE.update({**json.loads(json.dumps(shape)), **{k[7:]: v for k, v in change.items() if k.startswith("design ")}})
        try:
            places, mass = balanced()
            for n in AXLES:
                if n.startswith("rear"):
                    AXLES[n] = AXLES[n] + vec(change.get("moved rear axles", 0), 0, 0)
            for k in ("balance_mm", "balance_without_payload_mm"):
                mass[k][0] += change.get("moved balance", 0)
            # Only the slow measurements that this case's own checks need.
            rows, _ = check(mass, kit.measure_joints() if "parts joined" in names else [], kit.measure_overlaps()[0] if "overlapping parts" in names else [], places, "thinnest wall" in names)
            found = {n: next(r for r in rows if r[0].startswith(n.removeprefix("PASS "))) for n in names}
            said = {n: (bool(r[3]) == n.startswith("PASS "), r[1]) for n, r in found.items()}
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
    c = json.loads((HERE.parent / "compact/results/cad.json").read_text())
    n, w = more["as_drawn"]["nominal"], more["as_drawn"]["worst case"]
    out = ["# First drawing of the tandem-wing drone with swivelling motors", "", "Generated by `tandem/build.py`; do not edit. An experiment beside `compact/`. Nothing here has been stress-tested or flown.", "",
           f"{sum(bool(r[3]) for r in rows)} of {len(rows)} checks pass.", "", "| Check | Result | Needed | |", "|---|---|---|---|"] + [f"| {a} | {b} | {d} | {'passes' if ok else '**FAILS**'} |" for a, b, d, ok in rows]
    out += ["", "## Beside today's drone, both as drawn", "", "| | Today's compact drone | Tandem |", "|---|---:|---:|", f"| Weight, kg | {c['mass']['total_kg']:.2f} | {mass['total_kg']:.2f} |", f"| Weight at worst, kg | {c['mass']['worst_case_kg']:.2f} | {mass['worst_case_kg']:.2f} |",
            f"| Survey line, km | {c['as_drawn']['nominal']['survey_km']:.1f} | {n['survey_km']:.1f} |", f"| Survey line at the worst weight, km | {c['as_drawn']['worst case']['survey_km']:.1f} | {w['survey_km']:.1f} |",
            f"| Drag area, cm2 | {1e4 * sum(c['drag_area_m2'].values()):.0f} | {1e4 * sum(more['drag_area_m2'].values()):.0f} |", "", "## Weight", "", "| Item | Today, kg | Tandem, kg |", "|---|---:|---:|"]
    a, b = c["mass"]["groups_kg"], mass["groups_kg"]
    out += [f"| {k} | {a.get(k, 0):.2f} | {b.get(k, 0):.2f} |" for k in sorted(set(a) | set(b), key=lambda k: -b.get(k, 0))]
    out += ["", "## By hand", "", "| Tube | Bending stress x 1.5, MPa |", "|---|---:|"] + [f"| {k} | {v:.0f} |" for k, v in more["tube_stress_mpa"].items()]
    out += ["", f"Boom ends shake {', '.join(f'{v:.0f} ({k})' for k, v in more['boom_turns_a_second'].items())} times a second against {more['rotor_turns_a_second_in_cruise']:.0f} turns of the rotors in cruise. Each boom is taken as fixed at its wing, which was too kind to `compact/`.", "",
            f"A hard landing at 3 m/s is about {more['hard_landing_g']:.1f} g by hand. The legs stand on a beam across the backbone, because the front wing is too thin to carry them.", "",
            "## Drag of the drawn shapes, by hand", "", "| Parts | Drag area, cm2 |", "|---|---:|"] + [f"| {k} | {1e4 * v:.0f} |" for k, v in sorted(more["drag_area_m2"].items(), key=lambda x: -x[1])]
    out += [f"| **Total** | **{1e4 * sum(more['drag_area_m2'].values()):.0f}** |", "", f"The front wing carries {more['front_share']:.0%} of the weight in cruise.", "", "![In cruise](../cad/cruise.png)", "", "![In hover](../cad/hover.png)", "", "![From the side](../cad/side.png)", "", "![From above](../cad/top.png)", "", "![One swivel](../cad/swivel.png)"]
    return "\n".join(out) + "\n"


def views():
    mid = kit.middle

    def save(fig, name):
        fig.savefig(HERE / "cad" / f"{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
        kit.plt.close(fig)
    kit.save_figure = save
    centre, turn = [0, 0, -100], SHAPE["cruise_deg"]
    names = list(kit.PARTS)
    labels = [("Front wing", mid("wing_skin_left_front", 0, 0.3, 1)), ("Rear wing", mid("wing_skin_right_rear", 0, -0.3, 1)), ("Swivelling rotor, above its boom", mid("motor_front_right")), ("Swivelling rotor, below its boom", mid("motor_rear_left")), ("Parachute", mid("parachute", 0, 0, 0.8)),
              ("Tip fin", mid("tip_fin_left_rear")), ("Pod: battery and electronics", mid("pod", 0.5, -1, 0)), ("LiDAR and camera", mid("payload", 0.5, -1, -0.5)), ("Leg on its own beam", mid("leg_guide_front_right")), ("Post under the rear wing", mid("post_rear"))]
    kit.one(kit.Picture((-1, 0.8, -0.6), (0, 0, 1), centre, 1150).parts(names), "cruise", f"Tandem drone in cruise, rotors swivelled {turn} degrees forward. Front is to the right", labels)
    top = kit.Picture((0, 0, -1), (0, 1, 0), (0, 0, 0), 1500, (1500, 1300)).parts(names)
    side = kit.Picture((0, 1, 0), (0, 0, 1), centre, 720, (1800, 850)).parts(names)
    for shape, _ in DISCS.values():
        top.put(shape, "motor and propeller", 0.15)
        side.put(shape, "motor and propeller", 0.15)
    b = kit.BOXES
    front, rear = max(b[n][1][0] for n in names), min(b[n][0][0] for n in names)
    wide = max(SHAPE["spans_mm"])
    kit.one(top, "top", "From above. Front is to the right", [], [(vec(0, -wide / 2, 0), vec(0, wide / 2, 0), f"{wide:.0f} span", (-1420, 0, 0)), (vec(rear, 0, 0), vec(front, 0, 0), f"{front - rear:.0f} long", (0, -1330, 0))])
    side.put(Part.makeCone(1, 300 * math.tan(math.radians(target("sensor_view_deg"))), 300, vec(0, 0, b["payload"][0][2]), vec(0, 0, -1)), "payload sensor", 0.15)
    kit.one(side, "side", "Cruising, from the right. Front is to the right. Blue: what the sensor sees", [("Front rotors", mid("motor_front_right")), ("Rear rotors", mid("motor_rear_right")), ("Parachute", mid("parachute")), ("Tip fin", mid("tip_fin_right_rear"))])
    close = [n for n in names if n.endswith("front_right") and not n.startswith(("leg", "foot")) or n == "boom_right_front"]
    at = AXLES["front_right"]
    kit.one(kit.Picture((-0.55, 1, -0.45), (0, 0, 1), [at.x - 20, at.y, at.z + 10], 105).parts(close), "swivel", "One swivel, seen from the right. The cover's nose and tail hide the servo's ends",
            [("Motor", mid("motor_front_right")), ("Cradle, turns", mid("cradle_front_right", 0, -1, 0.3)), ("Axle", mid("axle_front_right", 0, -1, 0)), ("Clamp on the boom, fixed", mid("mount_front_right", 0, -1, -0.5)), ("Servo", mid("servo_swivel_front_right", 0, -1, 0)), ("Boom", mid("boom_right_front", 0.6))])


def hover_view(shift):
    places = build(shift, 0)
    names, mid = list(kit.PARTS), kit.middle
    picture = kit.Picture((-1, 0.8, -0.6), (0, 0, 1), [0, 0, -100], 1150).parts(names)
    for shape, _ in DISCS.values():
        picture.put(shape, "motor and propeller", 0.12)
    kit.one(picture, "hover", "Hovering or standing: the aircraft stays level and the rotors point straight up", [("Front rotors, above their booms", mid("motor_front_right")), ("Rear rotors, below their booms", mid("motor_rear_left")), ("Three sliding legs", mid("leg_guide_front_right"))])
    return places


def main():
    places, mass = balanced()
    joints = kit.measure_joints()
    overlaps, pairs = kit.measure_overlaps()
    rows, more = check(mass, joints, overlaps, places)

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) + 0.0 if isinstance(x, (float, np.floating)) else x
    bad = [j for j in joints if j["gap_mm"] > kit.TOUCH or j["contact_area_mm2"] <= 0]
    text = page(rows, mass, more)
    print(text.split("![In cruise")[0])
    if "--items" in sys.argv:
        print(" | ".join(f"{i['name']} {1000 * i['kg']:.0f}" for i in sorted(mass["items"], key=lambda i: -i["kg"]) if i["name"] not in MASS))
    for j in bad:
        print("BAD JOINT", j["a"], j["b"], j["type"], "gap", j["gap_mm"], "contact", j["contact_area_mm2"])
    if "--no-views" in sys.argv:
        return
    (HERE / "cad").mkdir(exist_ok=True)
    kit.CAD_FILE, kit.STEP_FILE = "tandem/cad/tandem.FCStd", "tandem/cad/tandem.step"
    kit.save_cad()
    used = ("tandem/drawing.json", "tandem/design.json", "tandem/build.py", "tandem/sizing.py", "compact/drawing.json", "compact/design.json", "compact/requirements.json", "compact/build.py", "compact/sizing.py", "winged/build.py", "winged/design.json", "winged/guards.py", "winged/stress.json", "winged/shared_rotors.py", "winged/sizing.py", "cad/rev5/build.py", "design/parts.json")
    data = {"inputs": {f: kit.sha256(f) for f in used}, "cad_sha256": kit.sha256(kit.CAD_FILE), "checks": [{"what": a, "result": b, "needed": c, "passes": bool(ok)} for a, b, c, ok in rows], "mass": mass, **more,
            "joints": joints, "bad_joints": bad, "overlaps": overlaps, "pairs_checked": pairs}
    (HERE / "results" / "cad.json").write_text(json.dumps(rounded(data), indent=1) + "\n")
    (HERE / "results" / "cad.md").write_text(text)
    views()
    hover_view(places["shift"])


if __name__ == "__main__":
    self_test(next((a for a in sys.argv if a[:1].isdigit()), "1/1")) if "--self-test" in sys.argv else main()
