#!/usr/bin/env python3
"""Build the loaded Rev 5 aircraft, measure it, and draw it.

    /Applications/FreeCAD.app/Contents/Resources/bin/python cad/rev5/build.py [--no-views]

Reads   design/requirements.json, parts.json, options.json, airframe.json, outputs/rev5/structure.json, model/rev5.py
Writes  cad/hexa_x_rev5.FCStd, cad/hexa_x_rev5.step, outputs/rev5/cad.json, mass.json, cad_*.png

mm, kg, N inside. x forward, y left, z up, origin at the hub centre in the arm plane.
Every joint, gap, hole, volume and inertia in the JSON is measured from the finished solids. The script only says
which parts are meant to be joined; a joint that does not touch is still reported, with its real gap and zero area.
Bolts are stored in the CAD files as surfaces, not solids: they are fastener records, not parts.
"""
import os
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")
import FreeCAD as App  # noqa: E402
import Import  # noqa: E402
import Part  # noqa: E402

import hashlib  # noqa: E402  (FreeCAD removes some standard modules, so these come after it)
import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import zipfile  # noqa: E402
from collections import defaultdict  # noqa: E402
from itertools import combinations, product  # noqa: E402
from pathlib import Path  # noqa: E402

import matplotlib  # noqa: E402
import numpy as np  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
import rev5  # noqa: E402

INPUTS = ["design/requirements.json", "design/parts.json", "design/options.json", "design/airframe.json",
          "outputs/rev5/structure.json", "model/rev5.py", "cad/rev5/build.py"]
CAD_FILE, STEP_FILE = "cad/hexa_x_rev5.FCStd", "cad/hexa_x_rev5.step"
OUT = ROOT / "outputs" / "rev5"
REQ, BOUGHT, OPT, AIR, SIZED = (json.loads((ROOT / f).read_text()) for f in INPUTS[:5])
RUN = SIZED["runs"][0]
CLAMP, GEAR, LUG = RUN["root"], RUN["gear"], RUN["chute"]
SEARCH = OPT["structure_search"]
COMPONENTS, SERVICE = AIR["components"], AIR["service_assumptions"]
MATERIALS = {**BOUGHT["_materials"], **AIR["materials"]}

TOUCH = 0.1         # mm, largest gap called a joint (CAD contract R1)
NOISE_MM3 = 0.01    # shared volume below this is rounding in the geometry kernel
ALU, NYLON, SHEET = "al6061_t651_plate", "placeholder_printed_nylon", "placeholder_polycarbonate_sheet"
LEG_TUBES = {"rockwest_46708": "leg_guide_rockwest", "ec_woven_25_22": "leg_tube_ec_woven"}


def val(name):
    return AIR["values"][name]["value"]


# ---------------------------------------------------------------- derived sizes

TUBE = BOUGHT["arm_tube"]
TUBE_R, TUBE_IR = TUBE["outside_diameter_mm"] / 2, TUBE["inside_diameter_mm"] / 2
HALF_GAP = TUBE_R + SEARCH["clamp"]["crown_mm"]            # half the space between the plates
PLATE_T = CLAMP["plate_mm"]
TOP = HALF_GAP + PLATE_T                                   # outer face of the upper plate; the lower one is at -TOP
ARM_BOLT = val("fasteners")[CLAMP["bolt"]]
ARM_BOLT_Y = TUBE_R + SEARCH["clamp"]["bolt_gap_mm"] + SEARCH["clamp"]["hole_over_bolt"] * ARM_BOLT["diameter"] / 2
BLOCK_HALF_W = ARM_BOLT_Y + 1.5 * ARM_BOLT["diameter"]
WEB_OUT = BLOCK_HALF_W + CLAMP["web_mm"]
EDGE_D = OPT["structure_data"]["composite_joint_rules"]["edge_distance_over_diameter_min"]
STRIP_HALF_W = ARM_BOLT_Y + EDGE_D * ARM_BOLT["diameter"]  # plate strip that carries one arm
STATIONS = [1000 * CLAMP["inner_radius_m"] + CLAMP["station_width_mm"] / 2,
            1000 * CLAMP["outer_radius_m"] - CLAMP["station_width_mm"] / 2]
PROP_D = 1000 * BOUGHT["motor"]["propeller_diameter_m"]
ARM_COUNT = BOUGHT["motor"]["count"]
ARM_R = 1000 * rev5.arm_radius_m(PROP_D / 1000, ARM_COUNT, rev5.assumption(OPT, "tip_gap_min_fraction_of_diameter"))
AZIMUTHS = [360 / ARM_COUNT * (i + 0.5) for i in range(ARM_COUNT)]
NODE = App.Vector(1000 * SEARCH["gear"]["leg_node_x_m"], 1000 * SEARCH["gear"]["leg_node_y_m"], -HALF_GAP)
LEAN = math.radians(GEAR["leg_angle_deg"])
DOWN = App.Vector(0, math.sin(LEAN), -math.cos(LEAN))      # along a left leg, towards the foot
INWARD = App.Vector(0, -math.cos(LEAN), -math.sin(LEAN))   # across a left leg, towards the centre
GUIDE_END = 1000 * GEAR["node_to_guide_end_m"]             # distances along the leg are from the hub node
CORE_TOP = GUIDE_END - 1000 * GEAR["guide_length_m"]
LEG_BRACE = OPT["structure_data"]["leg_tubes"][GEAR["brace"]]
LEG_GUIDE, LEG_PLUNGER = OPT["arm_tubes"][GEAR["guide"]], OPT["structure_data"]["leg_tubes"][GEAR["plunger"]]
GROUND = -1000 * GEAR["height_m"]
MOUNT_FACE = -TOP - 1000 * SEARCH["mount_height_m"]        # top of the payload box
RISER = None                                               # set by parachute(): where the three lines meet


# ---------------------------------------------------------------- shape helpers

def vec(*p):
    return App.Vector(*p)


Z = vec(0, 0, 1)


def box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, vec(x0, y0, z0))


def rod(radius, start, end):
    axis = end - start
    return Part.makeCylinder(radius, axis.Length, start, axis)


def pipe(outer, inner, start, end):
    return rod(outer, start, end).cut(rod(inner, start, end))


def prism(outline, z0, z1):
    points = [vec(x, y, z0) for x, y in outline]
    return Part.Face(Part.makePolygon(points + points[:1])).extrude(vec(0, 0, z1 - z0))


def turn(degrees, move=vec()):
    """Placement: move first, then turn about the vertical axis."""
    return App.Placement(vec(), App.Rotation(Z, degrees)).multiply(App.Placement(move, App.Rotation()))


def placed(shape, placement):
    return shape.transformed(placement.toMatrix(), True)


def mirror_y(shape):
    return shape.mirror(vec(), vec(0, 1, 0))


# ---------------------------------------------------------------- registry of parts, bolts and intended joints

PARTS, BOLTS, INTENDED = {}, [], []


def add(name, shape, item, role="bracket", material=None, bought=None, structural=True):
    assert (material is None) != (bought is None) or role == "payload", name
    assert name not in PARTS, name
    PARTS[name] = {"shape": shape.removeSplitter() if len(shape.Solids) == 1 and bought != "motor" else shape,
                   "item": item, "role": role, "material": material, "bought": bought, "structural": structural}


def join(a, b, kind, bolts=()):
    INTENDED.append((a, b, kind, list(bolts)))


def bolt(size, grade, head, direction, stack, grip, tapped=False, tag="", counterbore=0.0, kind="bolted", supplied=False):
    """One bolt. head: centre of the clamped face under its head. stack: parts from head to nut. The last part is
    threaded if tapped, otherwise a nut sits at the end of the grip. Neighbours in the stack are meant to be joined."""
    f = val("fasteners")[size]
    direction = vec(direction).normalize()
    BOLTS.append({"size": size, "grade": grade, "head": head, "dir": direction, "stack": stack, "grip": grip, "tapped": tapped,
                  "tag": tag, "f": f, "counterbore": counterbore, "kind": kind, "supplied": supplied})
    for a, b in zip(stack, stack[1:]):
        join(a, b, kind, [len(BOLTS) - 1])
    return len(BOLTS) - 1


def bolt_shape(b):
    f = b["f"]
    shape = [rod(f["head_diameter"] / 2, b["head"] - b["dir"] * f["head_height"], b["head"]),
             rod(f["diameter"] / 2, b["head"], b["head"] + b["dir"] * (b["grip"] + (0 if b["tapped"] else f["nut_height"])))]
    if not b["tapped"] and f["nut_diameter"]:
        end = b["head"] + b["dir"] * b["grip"]
        shape.append(rod(f["nut_diameter"] / 2, end, end + b["dir"] * f["nut_height"]))
    return shape[0].fuse(shape[1:]).removeSplitter()


def drill_all():
    """Cut every bolt's holes: clearance size, or thread size in a tapped part."""
    cutters = defaultdict(list)
    for b in BOLTS:
        for name in b["stack"]:
            thread = b["tapped"] and name == b["stack"][-1]
            radius = b["f"]["diameter"] / 2 * (1 if thread else SEARCH["clamp"]["hole_over_bolt"])
            cutters[name].append(rod(radius, b["head"], b["head"] + b["dir"] * b["grip"]))
        if b["counterbore"]:
            cutters[b["stack"][0]].append(rod(b["f"]["head_diameter"] / 2 + 0.25, b["head"] - b["dir"] * b["counterbore"], b["head"]))
    for name, tools in cutters.items():
        PARTS[name]["shape"] = PARTS[name]["shape"].cut(tools)


def through_hub(name, size, x, y, below=(), above=(), z_head=-TOP, z_end=TOP, tapped=False, tag="", counterbore=0.0):
    """A bolt from below through both plates, with a spacer tube between them."""
    r = val("standoff_diameter")[size] / 2
    add(name, rod(r, vec(x, y, -HALF_GAP), vec(x, y, HALF_GAP)), f"spacer_{size}", material=ALU)
    return bolt(size, "8.8", vec(x, y, z_head), Z, [*below, "hub_plate_lower", name, "hub_plate_upper", *above],
                z_end - z_head, tapped, tag, counterbore)


# ---------------------------------------------------------------- hub, arms and motors

def leg_axis_point(along, across=0.0):
    return NODE + DOWN * along + INWARD * across


def leg_place(sx, sy):
    """Moves the front left leg to one of the four corners."""
    return turn(0 if sy > 0 else 180, vec((sx * sy - 1) * NODE.x, 0, 0))


CORNERS = {"front_left": (1, 1), "rear_left": (-1, 1), "front_right": (1, -1), "rear_right": (-1, -1)}


def plates():
    disc = 1000 * CLAMP["plate_radius_m"]
    hole = rod(TUBE_R + val("leg_hole_clearance"), leg_axis_point(-100), leg_axis_point(100))
    holes = [placed(hole, leg_place(*c)) for c in CORNERS.values()]
    x0, x1, y = val("hatch_opening")
    for name, z0, z1 in (("hub_plate_lower", -TOP, -HALF_GAP), ("hub_plate_upper", HALF_GAP, TOP)):
        cut = holes + ([box(x0, x1, -y, y, z0 - 1, z1 + 1)] if z0 < 0 else [])
        add(name, rod(disc, vec(0, 0, z0), vec(0, 0, z1)).cut(cut), name, "hub_plate", BOUGHT_PLATE)


BOUGHT_PLATE = OPT["structure_data"]["plates"][CLAMP["plate"]]["material"]


def half_block(station, upper, ear_side):
    """Half of one clamp block for an arm along +x, with two small ears for the side plate screws."""
    half = CLAMP["station_width_mm"] / 2
    ear_r, ear_t, ear_z = val("web_screw_ear")
    z0, z1 = val("clamp_split_gap") / 2, HALF_GAP
    shape = box(station - half, station + half, -BLOCK_HALF_W, BLOCK_HALF_W, z0, z1)
    face = station + ear_side * half
    zc = val("web_screw_height")
    for s in (-1, 1):
        y0, y1 = sorted((s * BLOCK_HALF_W, s * (BLOCK_HALF_W - ear_t)))
        shape = shape.fuse(box(min(face, face + ear_side * ear_r), max(face, face + ear_side * ear_r), y0, y1,
                               zc - ear_z / 2, zc + ear_z / 2))
    shape = shape.cut(rod(TUBE_R, vec(station - 50, 0, 0), vec(station + 50, 0, 0)))
    return shape if upper else placed(shape, App.Placement(vec(), App.Rotation(vec(1, 0, 0), 180)))


def motor_shape():
    """Stand-in for the bought motor unit, for an arm along +x. Two plain bars show the propeller."""
    length, width, height = val("motor_mount")
    can_d, can_h = val("motor_can")
    blade_w, blade_t = val("propeller_blade")
    prop = val("propeller_plane_height")
    axis = lambda z: vec(ARM_R, 0, z)  # noqa: E731
    body = box(ARM_R - length / 2, ARM_R + length / 2, -width / 2, width / 2, -height / 2, height / 2)
    body = body.fuse([rod(can_d / 2, axis(height / 2), axis(height / 2 + can_h)),
                      rod(can_d / 8, axis(height / 2), axis(prop + 5)),
                      box(ARM_R - blade_w / 2, ARM_R + blade_w / 2, -PROP_D / 2, PROP_D / 2, prop - blade_t / 2, prop + blade_t / 2)])
    return body.cut(rod(TUBE_R, vec(ARM_R - length, 0, 0), vec(ARM_R + val("arm_tube_past_motor"), 0, 0)))


def arm(azimuth):
    name, place = f"arm_{azimuth:.0f}", turn(azimuth)
    at = lambda *p: place.multVec(vec(*p))  # noqa: E731
    way = lambda *p: place.Rotation.multVec(vec(*p))  # noqa: E731
    x0, x1 = 1000 * CLAMP["inner_radius_m"], 1000 * CLAMP["outer_radius_m"]
    grade = CLAMP["grade"]
    tube, motor = f"{name}_tube", f"{name}_motor"
    add(tube, placed(pipe(TUBE_R, TUBE_IR, vec(x0, 0, 0), vec(ARM_R + val("arm_tube_past_motor"), 0, 0)), place),
        "arm_tube", "arm_tube", bought="arm_tube")
    add(motor, placed(motor_shape(), place), "motor", "motor", bought="motor", structural=False)
    for s in (-1, 1):
        y0, y1 = sorted((s * BLOCK_HALF_W, s * WEB_OUT))
        add(f"{name}_web_{'left' if s > 0 else 'right'}", placed(box(x0, x1, y0, y1, -HALF_GAP, HALF_GAP), place),
            "arm_side_plate", material=ALU)
    for where, station, ear in zip(("inner", "outer"), STATIONS, (1, -1)):
        half = CLAMP["station_width_mm"] / 2
        plug = f"{name}_plug_{where}"
        add(plug, placed(pipe(TUBE_IR, TUBE_IR - CLAMP["plug_mm"], vec(station - half, 0, 0), vec(station + half, 0, 0)), place),
            "arm_plug", material=ALU)
        join(plug, tube, "bonded")
        blocks = [f"{name}_block_{where}_{h}" for h in ("lower", "upper")]
        for b, upper in zip(blocks, (False, True)):
            add(b, placed(half_block(station, upper, ear), place), "arm_clamp_half", "arm_clamp", ALU)
        squeeze = []
        for s in (-1, 1):
            i = bolt(CLAMP["bolt"], grade, at(station, s * ARM_BOLT_Y, -TOP), Z,
                     ["hub_plate_lower", *blocks, "hub_plate_upper"], 2 * TOP, tag="arm")
            squeeze.append(i)
            INTENDED[:] = [j for j in INTENDED if j[:2] != tuple(blocks)]   # the split gap is meant to stay open
            web = f"{name}_web_{'left' if s > 0 else 'right'}"
            for b, zs in zip(blocks, (-1, 1)):
                bolt(CLAMP["bolt"], grade, at(station + ear * (half + val("web_screw_ear")[0] / 2), s * WEB_OUT, zs * val("web_screw_height")),
                     way(0, -s, 0), [web, b], CLAMP["web_mm"] + val("web_screw_ear")[1], tapped=True, tag="web")
        for b in blocks:
            join(b, tube, "clamped", squeeze)
    dx, dy = val("motor_clamp_bolt_offset")
    height = val("motor_mount")[2]
    grip = [bolt("m4", "8.8", at(ARM_R + i * dx, j * dy, -height / 2), Z, [motor], 0.9 * height, tapped=True, tag="motor", supplied=True)
            for i, j in product((-1, 1), (-1, 1))]
    join(motor, tube, "clamped", grip)


# ---------------------------------------------------------------- landing gear

def ring(side):
    """Flat ring on one hub plate; the guide tube passes through it at the leg angle."""
    t = val("leg_ring_thickness")[side]
    z0, z1 = (-TOP - t, -TOP) if side == "lower" else (TOP, TOP + t)
    centre = leg_axis_point((NODE.z - (z0 + z1) / 2) / math.cos(LEAN))
    disc = rod(val("leg_ring_radius"), vec(centre.x, centre.y, z0), vec(centre.x, centre.y, z1))
    return disc.cut(rod(TUBE_R, leg_axis_point(-100), leg_axis_point(100))), centre


def cap_shape():
    depth, wall, roof = val("leg_cap")
    a, h = COMPONENTS["gnss_antenna"][0], BOUGHT["gnss_antenna"]["size_mm"][2]
    top = a["centre_mm"][2] - h / 2          # level seat under the antenna
    below = lambda z: box(NODE.x - 50, NODE.x + 50, 0, 300, 0, z)  # noqa: E731
    solid = rod(TUBE_R, leg_axis_point(CORE_TOP - depth), leg_axis_point(CORE_TOP - depth - 60)).fuse(
        rod(TUBE_IR, leg_axis_point(CORE_TOP), leg_axis_point(CORE_TOP - depth))).common(below(top))
    return solid.cut(rod(TUBE_IR - wall, leg_axis_point(CORE_TOP), leg_axis_point(CORE_TOP - 90)).common(below(top - roof)))


def tongue(pin, along):
    """Brace end: a flat tongue on the pin and a plug bonded inside the tube."""
    thick, r, to_tube, plug_len, wall = val("brace_tongue")
    side = along.cross(vec(1, 0, 0))
    x = vec(1, 0, 0)
    corner = pin - x * (thick / 2) - side * r
    flat = Part.Face(Part.makePolygon([corner, corner + side * 2 * r, corner + side * 2 * r + along * (to_tube + 1),
                                       corner + along * (to_tube + 1), corner])).extrude(x * thick)
    r_in = LEG_BRACE["inside_diameter_mm"] / 2
    plug = rod(r_in, pin + along * to_tube, pin + along * (to_tube + plug_len)).cut(
        rod(r_in - wall, pin + along * (to_tube + 2), pin + along * (to_tube + plug_len)))
    return flat.fuse([rod(r, pin - x * (thick / 2), pin + x * (thick / 2)), plug])


def brace_pins():
    base = val("brace_bracket_base")[2]
    upper = vec(NODE.x, val("brace_pin_half_spacing"), -TOP - base - val("brace_tongue")[1] - 1.5)
    lower = leg_axis_point(GUIDE_END - val("leg_collar")[0] / 2, val("brace_pin_from_leg"))
    return upper, lower


def collar_shape(pin):
    length, wall = val("leg_collar")
    cheek, thick, r = val("brace_cheek"), val("brace_tongue")[0], val("brace_tongue")[1]
    shape = rod(TUBE_R + wall, leg_axis_point(GUIDE_END - length), leg_axis_point(GUIDE_END))
    for x0 in (thick / 2, -thick / 2 - cheek):
        p = [leg_axis_point(GUIDE_END - length / 2 + a, c) + vec(x0, 0, 0)
             for a, c in ((-r, 0), (r, 0), (r, val("brace_pin_from_leg")), (-r, val("brace_pin_from_leg")))]
        shape = shape.fuse([Part.Face(Part.makePolygon(p + p[:1])).extrude(vec(cheek, 0, 0)),
                            rod(r, pin + vec(x0, 0, 0), pin + vec(x0 + cheek, 0, 0))])
    return shape.cut(rod(TUBE_R, leg_axis_point(0), leg_axis_point(GUIDE_END + 50)))


def brace_bracket(sx):
    """Bracket under the lower plate that holds the upper ends of the left and right braces."""
    lx, ly, t = val("brace_bracket_base")
    x, r, cheek, thick = sx * NODE.x, val("brace_tongue")[1], val("brace_cheek"), val("brace_tongue")[0]
    pin = brace_pins()[0]
    shape = box(x - lx / 2, x + lx / 2, -ly / 2, ly / 2, -TOP - t, -TOP)
    for x0 in (x + thick / 2, x - thick / 2 - cheek):
        shape = shape.fuse([box(x0, x0 + cheek, -pin.y - r, pin.y + r, pin.z, -TOP - t),
                            box(x0, x0 + cheek, -pin.y, pin.y, pin.z - r, pin.z),
                            *[rod(r, vec(x0, s * pin.y, pin.z), vec(x0 + cheek, s * pin.y, pin.z)) for s in (-1, 1)]])
    name = f"brace_bracket_{'front' if sx > 0 else 'rear'}"
    add(name, shape, "brace_bracket", "landing_gear", ALU)
    dx, dy = val("brace_bracket_bolts")
    for i, j in product((-1, 1), (-1, 1)):
        through_hub(f"spacer_{name}_{'f' if i > 0 else 'r'}{'l' if j > 0 else 'r'}", "m4", x + i * dx, j * dy, below=[name], z_head=-TOP - t)


def foot_shape():
    """Sleeve for the runner tube with a spigot that goes up inside the plunger."""
    sleeve, wall, spigot, spigot_wall = val("foot_fitting")
    r, r_in = LEG_PLUNGER["outside_diameter_mm"] / 2, LEG_PLUNGER["inside_diameter_mm"] / 2
    centre = leg_axis_point((NODE.z - (GROUND + r)) / math.cos(LEAN))
    up = centre - DOWN * (r + wall)
    x = vec(sleeve / 2, 0, 0)
    shape = rod(r + wall, centre - x, centre + x).fuse(rod(r_in, centre, up - DOWN * spigot).cut(rod(r_in - spigot_wall, centre, up - DOWN * spigot)))
    return shape.cut(rod(r, centre - x * 2, centre + x * 2)), centre, up


def leg(corner):
    """One leg: guide tube on the hub, sliding plunger, honeycomb above it, cap, brace collar and foot."""
    place = leg_place(*CORNERS[corner])
    name = lambda part: f"leg_{corner}_{part}"  # noqa: E731
    guide_mat, thin_mat = LEG_TUBES[GEAR["guide"]], LEG_TUBES[GEAR["plunger"]]
    depth = val("leg_cap")[0]
    ring_len, disc = val("leg_piston")
    r, r_in = LEG_PLUNGER["outside_diameter_mm"] / 2, LEG_PLUNGER["inside_diameter_mm"] / 2
    plunger_top = GUIDE_END - 1000 * GEAR["overlap_m"]
    foot, _, plunger_end = foot_shape()
    upper_pin, lower_pin = brace_pins()
    along = (lower_pin - upper_pin).normalize()
    lower_ring, lower_c = ring("lower")
    upper_ring, upper_c = ring("upper")
    to_tube = val("brace_tongue")[2]
    axis = leg_axis_point
    shapes = {
        "guide": (pipe(LEG_GUIDE["outside_diameter_mm"] / 2, LEG_GUIDE["inside_diameter_mm"] / 2, axis(CORE_TOP - depth), axis(GUIDE_END)), guide_mat),
        "plunger": (pipe(r, r_in, axis(plunger_top), plunger_end), thin_mat),
        "honeycomb": (rod(GEAR["core_diameter_mm"] / 2, axis(CORE_TOP), axis(plunger_top - disc)), GEAR["core_grade"]),
        "piston": (rod(TUBE_IR, axis(plunger_top - disc), axis(plunger_top + ring_len)).cut(rod(r, axis(plunger_top), axis(plunger_top + ring_len))), ALU),
        "bush": (pipe(TUBE_IR, r, axis(GUIDE_END - val("leg_bush_length")), axis(GUIDE_END)), ALU),
        "cap": (cap_shape(), ALU), "collar": (collar_shape(lower_pin), ALU), "foot": (foot, ALU),
        "ring_lower": (lower_ring, ALU), "ring_upper": (upper_ring, ALU),
        "brace": (pipe(LEG_BRACE["outside_diameter_mm"] / 2, LEG_BRACE["inside_diameter_mm"] / 2, upper_pin + along * to_tube, lower_pin - along * to_tube), thin_mat),
        "brace_end_upper": (tongue(upper_pin, along), ALU), "brace_end_lower": (tongue(lower_pin, along * -1), ALU)}
    for part, (shape, material) in shapes.items():
        add(name(part), placed(shape, place), "brace_end" if "brace_end" in part else f"leg_{part}", "landing_gear", material)
    for a, b in (("plunger", "piston"), ("honeycomb", "piston"), ("honeycomb", "cap"), ("bush", "guide"), ("collar", "guide"),
                 ("ring_lower", "guide"), ("plunger", "foot"), ("brace", "brace_end_upper"), ("brace", "brace_end_lower")):
        join(name(a), name(b), "bonded")

    def fix(size, head, direction, stack, grip, **k):
        return bolt(size, "8.8", place.multVec(head), place.Rotation.multVec(direction), stack, grip, **k)

    x = vec(1, 0, 0)
    fix("m3", axis(CORE_TOP - depth / 2) + x * TUBE_R, x * -1, [name("guide"), name("cap")], 2 * TUBE_R, tag="leg_cap")
    outward = math.degrees(math.atan2(NODE.y, NODE.x))
    for a in val("leg_ring_bolt_angles"):
        spoke = vec(math.cos(math.radians(outward + a)), math.sin(math.radians(outward + a)), 0) * val("leg_ring_bolt_radius")
        for side, c, s in (("lower", lower_c, -1), ("upper", upper_c, 1)):
            t = val("leg_ring_thickness")[side]
            fix("m4", vec(c.x, c.y, s * (TOP + t)) + spoke, vec(0, 0, -s), [name(f"ring_{side}"), f"hub_plate_{side}"], t + PLATE_T, tag="leg_ring")
    half = val("brace_tongue")[0] / 2 + val("brace_cheek")
    bracket = f"brace_bracket_{corner.split('_')[0]}"
    for pin, end, holder in ((upper_pin, "upper", bracket), (lower_pin, "lower", name("collar"))):
        fix("m5", pin + x * half, x * -1, [holder, name(f"brace_end_{end}")], 2 * half, tag="brace_pin")


def runners():
    """Two ground tubes along x; their length gives the tip-over angle used in the sizing."""
    r, r_in = LEG_BRACE["outside_diameter_mm"] / 2, LEG_BRACE["inside_diameter_mm"] / 2
    half = -GROUND * math.tan(math.radians(SEARCH["gear"]["tip_angle_min_deg"]))
    centre = foot_shape()[1]
    for side, s in (("left", 1), ("right", -1)):
        add(f"runner_{side}", pipe(r, r_in, vec(-half, s * centre.y, centre.z), vec(half, s * centre.y, centre.z)),
            "runner", "landing_gear", LEG_TUBES[GEAR["brace"]])
        for end in ("front", "rear"):
            join(f"leg_{end}_{side}_foot", f"runner_{side}", "bonded")


# ---------------------------------------------------------------- equipment

def component_name(key, i):
    return key if BOUGHT[key]["count"] == 1 else f"{key}_{i + 1}"


def component(key, i, role=None):
    """A bought part as a block of its listed size plus tolerance, at its place in airframe.json."""
    c, size = COMPONENTS[key][i], [s + BOUGHT[key].get("size_tolerance_mm", 0) for s in BOUGHT[key]["size_mm"]]
    a = c["rotation_deg"]
    rotation = App.Rotation(Z, a[2]).multiply(App.Rotation(vec(0, 1, 0), a[1])).multiply(App.Rotation(vec(1, 0, 0), a[0]))
    shape = placed(Part.makeBox(*size, vec(*size) * -0.5), App.Placement(vec(*c["centre_mm"]), rotation))
    name = component_name(key, i)
    add(name, shape, key, role or key, bought=key, structural=False)
    return name


def screwed(key, support, thickness, under=False, through=False):
    """Equipment fixed by M3 screws at the points in airframe.json. through: the screw passes through the part to a nut
    on the plate; otherwise it comes through the support into a threaded hole in the part."""
    for i, c in enumerate(COMPONENTS[key]):
        name = component(key, i)
        b = PARTS[name]["shape"].BoundBox
        where = support[i] if isinstance(support, list) else support
        for x, y in c["screws_mm"]:
            if through:
                bolt("m3", "8.8", vec(x, y, b.ZMin), Z, [name, where], b.ZLength + thickness, tag="equipment")
            else:
                bolt("m3", "8.8", vec(x, y, b.ZMin - thickness), Z, [where, name], thickness + 5, tapped=True, tag="equipment")


def trays():
    """Printed trays on the upper plate, each one piece with its feet."""
    lift, t, r = val("pack_lift"), val("tray_thickness"), val("tray_foot_radius")
    for name, d in val("trays").items():
        shape = prism(d["outline"], TOP + lift, TOP + lift + t).fuse([rod(r, vec(x, y, TOP), vec(x, y, TOP + lift + t)) for x, y in d["feet"]])
        add(name, shape, name, "equipment_tray", NYLON)
        board = component("power_board", 0) if name == "tray_front" else None
        top = PARTS[board]["shape"].BoundBox.ZMax if board else TOP + lift + t
        for x, y in d["feet"]:
            bolt("m3", "8.8", vec(x, y, top), Z * -1, [*([board] if board else []), name, "hub_plate_upper"], top - HALF_GAP, tag="equipment")


def computer():
    """The computer stands on edge against a bent sheet bracket, so it fits beside the parachute line."""
    name = component("companion_computer", 0)
    b, (t, foot, top, edge) = PARTS[name]["shape"].BoundBox, val("computer_bracket")
    add("computer_bracket", box(b.XMin, b.XMax, b.YMax, b.YMax + t, TOP, top).fuse(box(b.XMin, b.XMax, b.YMax - foot, b.YMax + t, TOP, TOP + t)),
        "computer_bracket", material=ALU)
    for x, z in product((b.XMin + edge, b.XMax - edge), (b.ZMin + edge, top - edge)):
        bolt("m3", "8.8", vec(x, b.YMax + t, z), vec(0, -1, 0), ["computer_bracket", name], t + 5, tapped=True, tag="equipment")
    for x, y in val("computer_bracket_foot_bolts"):
        bolt("m3", "8.8", vec(x, y, TOP + t), Z * -1, ["computer_bracket", "hub_plate_upper"], t + PLATE_T, tag="equipment")


def hatch():
    """Plate under the hub that carries the flight controller; undo four screws and both come out together."""
    x0, x1, y, t = val("hatch")
    add("hatch", box(x0, x1, -y, y, -TOP - t, -TOP), "hatch", "hatch", BOUGHT_PLATE)
    for x, y in val("hatch_bolts"):
        bolt("m3", "8.8", vec(x, y, -TOP - t), Z, ["hatch", "hub_plate_lower"], t + PLATE_T, tag="hatch")
    screwed("flight_controller", "hatch", t)


# ---------------------------------------------------------------- batteries

def cradle_shape(length, width):
    """End cup for a pack lying along x, at its +x end, standing on z = 0."""
    floor, wall, wall_len, wall_h, lip, lip_len = val("cradle")
    lift, x, y = val("pack_lift"), length / 2, width / 2
    parts = [box(x - floor, x, -y, y, 0, lift)]
    for s in (-1, 1):
        parts += [box(x - wall_len, x, *sorted((s * y, s * (y + wall))), 0, lift + wall_h),
                  box(x, x + lip, *sorted((s * (y + wall), s * (y + wall - lip_len))), 0, lift + wall_h)]
    return parts[0].fuse(parts[1:])


def strap_shape(length, width, height):
    (w, t), (_, wall, wall_len, *_), lift = val("strap"), val("cradle"), val("pack_lift")
    x, y, top = length / 2 - wall_len / 2, width / 2 + wall, lift + height
    outer = box(x - w / 2, x + w / 2, -y - t, y + t, 2 * lift, top + t)
    return outer.cut(box(x - w, x + w, -y, y, 0, top)), vec(x, y + t, 4 * lift)


PACK_AT = {}  # front, left or right: the name of the pack there


def packs():
    """One pack across the front, one along each side, or any of these."""
    floor = val("cradle")[0]
    for i in range(BOUGHT["battery_pack"]["count"]):
        pack = component("battery_pack", i)
        b = PARTS[pack]["shape"].BoundBox
        length, width = max(b.XLength, b.YLength), min(b.XLength, b.YLength)
        along = 90 if b.YLength > b.XLength else 0
        label = "front" if along else "left" if b.Center.y > 0 else "right"
        assert label not in PACK_AT, f"two battery packs at the {label}"
        PACK_AT[label] = pack
        for end, extra in ((("left", 0), ("right", 180)) if along else (("front", 0), ("rear", 180))):
            place = App.Placement(vec(b.Center.x, b.Center.y, TOP), App.Rotation(Z, along + extra))
            cradle, strap = f"cradle_{label}_{end}", f"strap_{label}_{end}"
            shape = placed(cradle_shape(length, width), place)
            if along:      # the arms pass under this pack, so a tongue reaches the one free bolt spot
                s = 1 if end == "left" else -1
                points = [(x, s * y) for x, y in val("front_cradle_bolts")]
                (x, y) = val("front_cradle_bolts")[1]
                shape = shape.fuse(box(x - floor / 2, x + floor / 2, *sorted((s * (y - floor / 2), s * (length / 2 - floor))), TOP, TOP + val("pack_lift")))
            else:
                points = [(place.multVec(vec(length / 2 - floor / 2, d, 0)).x, b.Center.y + d) for d in
                          (-val("side_cradle_bolt_half_spacing"), val("side_cradle_bolt_half_spacing"))]
            add(cradle, shape, "cradle_front_pack" if along else "cradle_side_pack", "battery_cradle", ALU)
            for n, (x, y) in enumerate(points):
                through_hub(f"spacer_{cradle}_{n + 1}", "m3", x, y, above=[cradle], z_end=b.ZMin - 0.5, tapped=True)
            band, screw = strap_shape(length, width, b.ZLength)
            add(strap, placed(band, place), "harness", "strap", bought="harness")
            screws = [bolt("m3", "8.8", place.multVec(vec(screw.x, s * screw.y, screw.z)), place.Rotation.multVec(vec(0, -s, 0)),
                           [strap, cradle], val("strap")[1] + val("cradle")[1] - 0.1, tapped=True, tag="strap") for s in (-1, 1)]
            join(cradle, pack, "strapped", screws)      # the strap squeezes the pack; its two screws carry the pull
            join(strap, pack, "strapped", screws)


# ---------------------------------------------------------------- parachute, payload and cover

def lug_shape():
    """T-shaped lug, its long base along x (towards the hub centre when placed)."""
    t, w, pin = LUG["lug_mm"], LUG["lug_width_mm"], SEARCH["chute"]["pin_mm"] + 0.5
    d = val("fasteners")[LUG["bolt"]]["diameter"]
    spacing = w + 3.3 * d                       # as in model/structure.py, chute_checks
    base = spacing + 3 * d
    eye = TOP + t + w / 2 + 2
    shape = box(-base / 2, base / 2, -w / 2, w / 2, TOP, TOP + t).fuse(box(-w / 2, w / 2, -t / 2, t / 2, TOP, eye + w / 2))
    return shape.cut(rod(pin / 2, vec(0, -w, eye), vec(0, w, eye))), spacing, eye


def parachute():
    global RISER
    shape, spacing, eye = lug_shape()
    size, grade = LUG["bolt"], LUG["grade"]
    for i, (radius, azimuth) in enumerate(val("lug_positions")):
        place, name = turn(azimuth, vec(radius, 0, 0)), f"parachute_lug_{i + 1}"
        add(name, placed(shape, place), "parachute_lug", "parachute_lug", ALU)
        for s in (-1, 1):
            p = place.multVec(vec(s * spacing / 2, 0, 0))
            through_hub(f"spacer_{name}_{'out' if s > 0 else 'in'}", size, p.x, p.y, above=[name], z_end=TOP + LUG["lug_mm"], tag="lug")
    longest = max(r for r, _ in val("lug_positions"))
    RISER = vec(0, 0, eye + longest * math.tan(math.radians(val("parachute_line_angle"))))
    c = COMPONENTS["parachute"][0]["centre_mm"]
    dx, _, h = BOUGHT["parachute"]["size_mm"]
    add("parachute", rod(dx / 2, vec(c[0], c[1], c[2] - h / 2), vec(c[0], c[1], c[2] + h / 2)), "parachute", "parachute",
        bought="parachute", structural=False)
    for i, (x, y) in enumerate(val("parachute_bolts")):
        foot = f"parachute_foot_{i + 1}"
        add(foot, rod(val("parachute_foot_diameter") / 2, vec(x, y, TOP), vec(x, y, c[2] - h / 2)), "parachute_foot", "parachute_foot", ALU)
        through_hub(f"spacer_parachute_{i + 1}", "m3", x, y, above=[foot, "parachute"], z_end=c[2] - h / 2 + 8, tapped=True)


def line_points():
    """The three straight parachute lines, from each lug eye to the riser."""
    _, _, eye = lug_shape()
    return [(f"parachute_lug_{i + 1}", turn(a, vec(r, 0, 0)).multVec(vec(0, 0, eye))) for i, (r, a) in enumerate(val("lug_positions"))]


def payload_mount():
    """Two grooved rails bolted through the hub. The sensor's adapter plate slides in from the front and is pinned."""
    length, y0, y1 = val("payload_rail")
    t, groove = val("payload_adapter")
    ledge = MOUNT_FACE + t                      # the ledge under the adapter is as thick as the adapter
    f = val("fasteners")
    x, y = val("payload_rail_bolts")
    px, py = val("payload_lock_pins")
    adapter = box(-length / 2, length / 2, -y0 - groove, y0 + groove, ledge, ledge + t)
    wx, wy = val("payload_adapter_window")
    add("payload_adapter", adapter.cut(box(-wx / 2, wx / 2, -wy / 2, wy / 2, ledge - 1, ledge + t + 1)), "payload_adapter", "payload_mount", BOUGHT_PLATE)
    for side, s in (("left", 1), ("right", -1)):
        rail = f"payload_rail_{side}"
        add(rail, box(-length / 2, length / 2, *sorted((s * y0, s * y1)), MOUNT_FACE, -TOP).cut(
            box(-length, length, *sorted((s * (y0 - 1), s * (y0 + groove))), ledge, ledge + t)), "payload_rail", "payload_mount", ALU)
        for d, i in (("front", 1), ("rear", -1)):
            through_hub(f"spacer_{rail}_{d}", "m4", i * x, s * y, below=[rail], z_head=MOUNT_FACE + f["m4"]["head_height"],
                        counterbore=f["m4"]["head_height"])
        bolt("m5 lock pin", None, vec(px, s * py, MOUNT_FACE), Z, [rail, "payload_adapter"], -TOP - MOUNT_FACE - 1, tag="lock pin", kind="pinned")
    size = BOUGHT["_reference_payload"]["size_mm"]
    add("payload_aa15", box(-size[0] / 2, size[0] / 2, -size[1] / 2, size[1] / 2, MOUNT_FACE - size[2], MOUNT_FACE), "payload", "payload", structural=False)
    for i, j in product((1, -1), (1, -1)):
        sx, sy = val("payload_sensor_bolts")
        name = f"payload_spacer_{'front' if i > 0 else 'rear'}_{'left' if j > 0 else 'right'}"
        add(name, rod(val("payload_spacer_diameter") / 2, vec(i * sx, j * sy, MOUNT_FACE), vec(i * sx, j * sy, ledge)), "payload_spacer", "payload_mount", ALU)
        bolt("m3", "8.8", vec(i * sx, j * sy, ledge + t), Z * -1, ["payload_adapter", name, "payload_aa15"], 2 * t + 6, tapped=True, tag="payload")


def cover():
    """One thin sheet cover over the top of the hub, open around the parachute, held by quarter-turn fasteners."""
    wall, boxes = val("cover_wall"), val("cover_boxes").values()
    outer, inner = [], []
    for b in boxes:
        face = Part.Face(Part.makePolygon([vec(x, y, TOP) for x, y in b["outline"] + b["outline"][:1]]))
        inner.append(face.extrude(vec(0, 0, b["top"] - TOP)))
        outer.append(face.makeOffset2D(wall, 2).extrude(vec(0, 0, b["top"] + wall - TOP)))
    width, t, out, back = val("cover_tab")
    for x, y in val("cover_tabs"):
        s = math.copysign(1, y)
        outer.append(box(x - width / 2, x + width / 2, *sorted((y + s * out, y - s * back)), TOP, TOP + t))
    c, roof = COMPONENTS["parachute"][0]["centre_mm"], max(b["top"] for b in boxes)
    cuts = [*inner, rod(val("cover_canister_hole") / 2, vec(c[0], c[1], roof - 1), vec(c[0], c[1], roof + 20))]
    half = val("cover_line_slot") / 2
    for _, eye in line_points():           # slots the parachute lines tear through, from the canister out to the tight line
        out_way = vec(eye.x, eye.y, 0).normalize()
        side = Z.cross(out_way) * half
        spread = out_way * (half / math.sin(math.radians(val("parachute_line_angle"))))
        p = [eye + spread, RISER + spread, vec(c[0], c[1], RISER.z), vec(c[0], c[1], eye.z)]
        plane = vec(0, 0, 0)
        if abs(vec(c[0], c[1], 0).dot(side)) > 1e-6:   # keep the slot in the vertical plane through the hub centre
            plane = side * (vec(c[0], c[1], 0).dot(side) / side.dot(side))
        p = [p[0], p[1], p[2] - plane, p[3] - plane]
        cuts.append(Part.Face(Part.makePolygon([q - side for q in p + p[:1]])).extrude(side * 2))
    add("cover", outer[0].fuse(outer[1:]).cut(cuts), "cover", "cover", SHEET)
    for x, y in val("cover_tabs"):
        bolt("m4 quarter-turn", None, vec(x, y, TOP + t), Z * -1, ["cover", "hub_plate_upper"], t + PLATE_T, tag="cover")


# ---------------------------------------------------------------- lightening holes

def outline_points(step=4.0):
    """Points along the cover's footprint, where rain would get in through a hole."""
    from matplotlib.path import Path as Polygon
    boxes = [np.array(b["outline"], float) for b in val("cover_boxes").values()]
    points = []
    for i, b in enumerate(boxes):
        for p, q in zip(b, np.roll(b, -1, axis=0)):
            for f in np.arange(0, 1, step / max(step, np.linalg.norm(q - p))):
                x = p + f * (q - p)
                if not any(Polygon(o).contains_point(x) for j, o in enumerate(boxes) if j != i):
                    points.append(x)
    return np.array(points)


def lighten(plate):
    """Round holes between the arm strips, largest first, clear of every bolt, ring, opening and the cover's edge."""
    smallest, largest = val("lightening_hole_radius")
    web, top = val("plate_web"), plate == "hub_plate_upper"
    grid = np.arange(-300, 300.1, 2.0)
    x, y = np.meshgrid(grid, grid, indexing="ij")
    room = 1000 * CLAMP["plate_radius_m"] - val("plate_rim") - np.hypot(x, y)
    for a in np.radians(AZIMUTHS[:ARM_COUNT // 2]):
        room = np.minimum(room, np.abs(y * math.cos(a) - x * math.sin(a)) - STRIP_HALF_W)
    for b in BOLTS:
        if plate in b["stack"]:
            room = np.minimum(room, np.hypot(x - b["head"].x, y - b["head"].y) - EDGE_D * b["f"]["diameter"])
    _, c = ring("upper" if top else "lower")
    for corner in CORNERS.values():
        p = leg_place(*corner).multVec(c)
        room = np.minimum(room, np.hypot(x - p.x, y - p.y) - val("leg_ring_radius"))
    if top:
        for px, py in outline_points():
            room = np.minimum(room, np.hypot(x - px, y - py) - web)
    else:
        x0, x1, half_y, _ = val("hatch")
        outside = np.hypot(np.maximum(0, np.maximum(x0 - x, x - x1)), np.maximum(0, np.abs(y) - half_y))
        room = np.minimum(room, outside)
    holes = []
    while True:
        i = np.unravel_index(np.argmax(np.round(room, 6)), room.shape)
        r = min(float(room[i]), largest)
        if r < smallest:
            break
        holes.append((float(x[i]), float(y[i]), math.floor(2 * r) / 2))
        room = np.minimum(room, np.hypot(x - x[i], y - y[i]) - holes[-1][2] - web)
    PARTS[plate]["shape"] = PARTS[plate]["shape"].cut([rod(r, vec(px, py, -TOP - 1), vec(px, py, TOP + 1)) for px, py, r in holes])


def build():
    plates()
    for azimuth in AZIMUTHS:
        arm(azimuth)
    for sx in (1, -1):
        brace_bracket(sx)
    for corner in CORNERS:
        leg(corner)
    runners()
    packs()
    parachute()
    payload_mount()
    trays()
    computer()
    hatch()
    lift = val("tray_thickness")
    for key, tray in (("gnss_receiver", "tray_left"), ("control_radio", "tray_left"), ("power_module", "tray_right"),
                      ("converter_24v", "tray_right"), ("converter_5v", "tray_right")):
        screwed(key, tray, lift)
    for key in ("video_link", "obstacle_camera"):
        screwed(key, "hub_plate_lower", PLATE_T)
    for key in ("rangefinder", "lights"):
        screwed(key, "hub_plate_lower", PLATE_T, through=True)
    screwed("gnss_antenna", [c["attached_to"] for c in COMPONENTS["gnss_antenna"]], val("leg_cap")[2])
    cover()
    drill_all()
    for plate in ("hub_plate_lower", "hub_plate_upper"):
        lighten(plate)
    for p in PARTS.values():        # keep the bare solid: FreeCAD's face-history tags are random and would differ every run
        bare = Part.Shape()
        bare.importBrepFromString(p["shape"].exportBrepToString())
        p["shape"] = bare
    for b in BOLTS:
        b["shape"] = bolt_shape(b)


# ---------------------------------------------------------------- measuring (everything below reads the solids)

def num(x, digits=4):
    return round(float(x), digits) + 0.0


def corners_of(shape):
    b = shape.BoundBox
    return np.array([[b.XMin, b.YMin, b.ZMin], [b.XMax, b.YMax, b.ZMax]])


def box_gap(a, b):
    """Distance between two bounding boxes: never more than the real distance."""
    return float(np.linalg.norm(np.maximum(0, np.maximum(a[0] - b[1], b[0] - a[1]))))


def nearest(shape, names, limit=1e9):
    """(distance, name) of the part closest to a shape."""
    here, best = corners_of(shape), (limit, None)
    for gap, name in sorted((box_gap(here, BOXES[n]), n) for n in names):
        if gap >= best[0]:
            break
        best = min(best, (shape.distToShape(PARTS[name]["shape"])[0], name))
    return best


def same_surface(f, g):
    """True if two faces lie on one plane or one cylinder, so they can press on each other."""
    a, b = f.Surface, g.Surface
    if a.TypeId != b.TypeId:
        return False
    if a.TypeId == "Part::GeomPlane":
        return a.Axis.cross(b.Axis).Length < 1e-6 and abs((a.Position - b.Position).dot(a.Axis)) < 1e-4
    if a.TypeId == "Part::GeomCylinder":
        return (abs(a.Radius - b.Radius) < 1e-4 and a.Axis.cross(b.Axis).Length < 1e-6
                and (a.Center - b.Center).cross(a.Axis).Length < 1e-4)
    return False


def contact_area(a, b):
    """mm2 where the faces of two parts coincide."""
    near = corners_of(b) + np.array([[-TOUCH], [TOUCH]])
    faces = [f for f in b.Faces if box_gap(corners_of(f), corners_of(a)) < TOUCH]
    return sum(f.common(g).Area for f in a.Faces if box_gap(corners_of(f), near) == 0
               for g in faces if box_gap(corners_of(f), corners_of(g)) < TOUCH and same_surface(f, g))


def has_hole(name, b):
    """True if the part has a round hole on the bolt's axis, bolt size to 15% over, within the shank's length."""
    radius = b["f"]["diameter"] / 2
    for f in CYLINDERS[name]:
        s = f.Surface
        if radius - 1e-3 <= s.Radius <= 1.15 * radius and s.Axis.cross(b["dir"]).Length < 1e-4 \
                and (s.Center - b["head"]).cross(b["dir"]).Length < 0.01:
            along = [(v.Point - b["head"]).dot(b["dir"]) for v in f.Vertexes]
            if max(along) > 0.01 and min(along) < b["grip"] - 0.01:
                return True
    return False


def measure_joints():
    wanted, order = {}, []
    for a, b, kind, bolts in INTENDED:
        key = (a, b) if (a, b) in wanted or (b, a) not in wanted else (b, a)
        if key not in wanted:
            wanted[key] = [kind, []]
            order.append(key)
        wanted[key][1] += bolts
    joints = []
    for a, b in order:
        kind, bolts = wanted[a, b]
        sa, sb = PARTS[a]["shape"], PARTS[b]["shape"]
        need = any if kind in ("clamped", "strapped") else all      # there the bolts pass beside the part they squeeze
        real = [BOLTS[i] for i in dict.fromkeys(bolts) if need(has_hole(n, BOLTS[i]) for n in (a, b))]
        joints.append({"a": a, "b": b, "type": kind, "fasteners": len(real), "bolt": real[0]["size"].split()[0] if real else None,
                       "grade": real[0]["grade"] if real else None,
                       "contact_area_mm2": num(contact_area(sa, sb), 3), "gap_mm": num(sa.distToShape(sb)[0])})
    return joints


def measure_overlaps():
    """Every pair of parts. Pairs whose bounding boxes do not meet cannot overlap; the rest are intersected."""
    names, overlaps, pairs = list(PARTS), [], 0
    for a, b in combinations(names, 2):
        pairs += 1
        if box_gap(BOXES[a], BOXES[b]) == 0:
            v = PARTS[a]["shape"].common(PARTS[b]["shape"]).Volume
            if v > NOISE_MM3:
                overlaps.append({"a": a, "b": b, "volume_mm3": num(v, 3)})
    return overlaps, pairs


def measure_bolt_overlaps():
    """Bolts against every part and against each other."""
    found, boxes = [], [corners_of(b["shape"]) for b in BOLTS]
    label = lambda i: f"{BOLTS[i]['size']} {BOLTS[i]['tag'] or 'hub'} bolt {i} in {BOLTS[i]['stack'][0]}"  # noqa: E731
    for i, b in enumerate(BOLTS):
        others = [(n, PARTS[n]["shape"]) for n in PARTS if box_gap(boxes[i], BOXES[n]) == 0]
        others += [(label(j), BOLTS[j]["shape"]) for j in range(i) if box_gap(boxes[i], boxes[j]) == 0]
        for name, shape in others:
            v = b["shape"].common(shape).Volume
            if v > NOISE_MM3:
                found.append({"a": label(i), "b": name, "volume_mm3": num(v, 3)})
    return found


def equipment():
    return [n for n, p in PARTS.items() if p["bought"] not in (None, "arm_tube", "motor")]


def disc_shape(azimuth):
    c, half = turn(azimuth).multVec(vec(ARM_R, 0, val("propeller_plane_height"))), val("propeller_disc_depth") / 2
    return rod(PROP_D / 2, c - Z * half, c + Z * half)


def measure_clearances(joints):
    joined, rows = {frozenset((j["a"], j["b"])) for j in joints}, []
    for a, b in combinations(equipment(), 2):
        if box_gap(BOXES[a], BOXES[b]) < 30 and frozenset((a, b)) not in joined:
            rows.append({"a": a, "b": b, "gap_mm": num(PARTS[a]["shape"].distToShape(PARTS[b]["shape"])[0], 3)})
    others = [n for n, p in PARTS.items() if p["role"] != "motor"]
    for azimuth in AZIMUTHS:
        gap, name = nearest(disc_shape(azimuth), others)
        rows.append({"a": f"propeller_disc_{azimuth:.0f}", "b": name, "gap_mm": num(gap, 3)})
    return rows


PAYLOAD_MODULE = ("payload_adapter", "payload_aa15", "payload_spacer")


def off_aircraft(name):
    return name.startswith(PAYLOAD_MODULE)


def hits(shape, names):
    here = corners_of(shape)
    return [n for n in names if box_gap(here, BOXES[n]) == 0 and shape.common(PARTS[n]["shape"]).Volume > NOISE_MM3]


def swept(name, direction, reach, shrink=0.5):
    """The straight way out for a part: its box, slightly slimmer, moved along one axis."""
    b = BOXES[name].copy()
    b[0] += shrink
    b[1] -= shrink
    axis = int(np.argmax(np.abs(direction)))
    if direction[axis] > 0:
        b[0][axis], b[1][axis] = BOXES[name][1][axis] + 0.01, BOXES[name][1][axis] + reach
    else:
        b[0][axis], b[1][axis] = BOXES[name][0][axis] - reach, BOXES[name][0][axis] - 0.01
    return box(b[0][0], b[1][0], b[0][1], b[1][1], b[0][2], b[1][2])


def way_out(key, i):
    c = COMPONENTS[key][i]
    if c["access_from"] in ("top", "bottom"):
        return np.array([0, 0, 1 if c["access_from"] == "top" else -1])
    x, y, _ = c["centre_mm"]
    return np.array([np.sign(x), 0, 0]) if abs(x) > abs(y) else np.array([0, np.sign(y), 0])


REMOVABLE = ("cover", "hatch")


def minutes(screws, plugs):
    return num((screws * 2 * SERVICE["seconds_per_screw"] + plugs * 2 * SERVICE["seconds_per_plug"]) / 60, 3)


def measure_service():
    packs_here = [n for n, p in PARTS.items() if p["role"] == "battery_pack"]
    covers, blocked = set(), []
    for p in packs_here:
        found = hits(swept(p, np.array([0, 0, 1]), 400.0), [n for n in PARTS if n != p and PARTS[n]["role"] != "strap"])
        covers |= {n for n in found if PARTS[n]["role"] in REMOVABLE}
        blocked += [n for n in found if PARTS[n]["role"] not in REMOVABLE]
    straps = sum(p["role"] == "strap" for p in PARTS.values()) + sum(b["tag"] == "cover" for b in BOLTS)
    plugs = len(packs_here) * SERVICE["battery_plugs_per_pack"]
    battery = {"tools": [], "covers_removed": len(covers), "path_clear": not blocked, "blocked_by": blocked, "direction": "+z",
               "straps": straps, "straps_note": "strap buckles plus the cover's quarter-turn fasteners", "plugs": plugs, "minutes": minutes(0, plugs + straps)}

    arm_bolts = [b for b in BOLTS if b["tag"] == "arm"]
    keys, with_payload = [], []
    for b in arm_bolts:
        start = b["head"] - b["dir"] * (b["f"]["head_height"] + 0.01)
        path = rod(b["f"]["head_diameter"] / 2, start - b["dir"] * SERVICE["key_path_length_mm"], start)
        found = hits(path, PARTS)
        keys += [n for n in found if not off_aircraft(n)]
        with_payload += [n for n in found if off_aircraft(n)]
    pull = []
    for a in AZIMUTHS:      # slide the freed arm straight out: nothing else may stand in the space its clamp sweeps
        mine = f"arm_{a:.0f}_"
        lane = WEB_OUT + ARM_BOLT["head_height"]
        path = placed(box(1000 * CLAMP["inner_radius_m"], 1000 * CLAMP["outer_radius_m"] + 200, -lane, lane, -HALF_GAP + 0.01, HALF_GAP - 0.01), turn(a))
        pull += hits(path, [n for n in PARTS if not n.startswith(mine)])
    screws = len(arm_bolts) // len(AZIMUTHS)
    glued = [j for j in INTENDED if j[2] == "bonded" and j[0].startswith("arm_") != j[1].startswith("arm_")]
    arm_service = {"hex_keys_mm": sorted({b["f"]["hex_key"] for b in arm_bolts}), "screws": screws, "plugs": SERVICE["arm_plugs"],
                   "glue_cut": bool(glued), "key_paths_clear": not keys, "key_paths_blocked_by": sorted(set(keys)),
                   "key_paths_blocked_if_payload_fitted": sorted(set(with_payload)), "pull_out_blocked_by": sorted(set(pull)),
                   "minutes": minutes(screws, SERVICE["arm_plugs"])}

    electronics = {}
    for key, places in COMPONENTS.items():
        if key in ("battery_pack", "parachute", "harness"):
            continue
        for i in range(len(places)):
            name = component_name(key, i)
            found = [n for n in hits(swept(name, way_out(key, i), SERVICE["lift_out_mm"]), [n for n in PARTS if n != name]) if not off_aircraft(n)]
            electronics[name] = {"covers_removed": sum(PARTS[n]["role"] in REMOVABLE for n in found),
                                 "blocked_by": [n for n in found if PARTS[n]["role"] not in REMOVABLE]}
    return {"battery": battery, "arm": arm_service, "electronics": electronics}


def measure_lines():
    gaps = [(*nearest(Part.makeLine(eye, RISER), [n for n in PARTS if n != lug]), lug) for lug, eye in line_points()]
    c, h = COMPONENTS["parachute"][0]["centre_mm"], BOUGHT["parachute"]["size_mm"][2]
    start = vec(c[0], c[1], c[2] + h / 2)
    canopy = nearest(rod(SERVICE["canopy_path_width_mm"] / 2, start, start + Z * 1000), [n for n in PARTS if n != "parachute"])
    line = min(gaps)
    return {"parachute_line_gap_mm": num(line[0], 3), "nearest_to_line": line[1], "canopy_path_gap_mm": num(canopy[0], 3),
            "nearest_to_canopy_path": canopy[1], "riser_mm": [num(x) for x in RISER]}


def measure_view():
    """Smallest angle from straight down, seen from the middle of the sensor's underside, to any part of the aircraft."""
    b = BOXES["payload_aa15"]
    eye = np.array([*(b[0] + b[1])[:2] / 2, b[0][2]])
    half, f, best = BOUGHT["_reference_payload"]["field_of_view_deg"] / 2, np.linspace(0, 1, 41)[:, None], (90.0, None)
    for name, p in PARTS.items():
        if name == "payload_aa15" or BOXES[name][0][2] >= eye[2]:
            continue
        points, triangles = p["shape"].tessellate(0.2)
        points = np.array([tuple(q) for q in points]) - eye
        edges = {tuple(sorted(e)) for t in triangles for e in ((t[0], t[1]), (t[1], t[2]), (t[0], t[2]))}
        for i, j in sorted(edges):
            q = points[i] + f * (points[j] - points[i])
            q = q[q[:, 2] < 0]
            if len(q):
                best = min(best, (float(np.degrees(np.arctan2(np.hypot(q[:, 0], q[:, 1]), -q[:, 2])).min()), name))
    size = SEARCH["payload_box_m"]
    fits = all(b[1][k] - b[0][k] <= 1000 * size[k] for k in range(3)) and abs(b[1][2] - MOUNT_FACE) < TOUCH
    depth = eye[2] - GROUND
    cone = Part.makeCone(0, depth * math.tan(math.radians(half)), depth, vec(*eye), vec(0, 0, -1))
    return {"half_angle_clear_deg": num(best[0], 2), "limited_by": best[1], "needs_deg": half, "fits_payload_box": bool(fits),
            "parts_inside_cone": hits(cone, [n for n in PARTS if n != "payload_aa15"]), "eye_mm": [num(x) for x in eye]}


def battery_bay():
    """The space the cradles leave: between their walls and lips, from their floors to the cover's roof."""
    packs_here = [n for n, p in PARTS.items() if p["role"] == "battery_pack"]
    low, high = np.min([BOXES[n][0] for n in packs_here], axis=0), np.max([BOXES[n][1] for n in packs_here], axis=0)
    limit = np.array([low - 1, high + 1])       # walls further out than 1 mm would show as a larger bay
    for name in (n for n in PARTS if PARTS[n]["role"] == "battery_cradle"):
        for f in PARTS[name]["shape"].Faces:
            if f.Surface.TypeId != "Part::GeomPlane":
                continue
            b = corners_of(f)
            axis = int(np.argmin(b[1] - b[0]))
            for k, face in ((0, low), (1, high)):
                if b[0][axis] == b[1][axis] and abs(b[0][axis] - face[axis]) < 1 and f.Area > 100:
                    limit[k][axis] = b[0][axis]
    limit[1][2] = max(b["top"] for b in val("cover_boxes").values())
    return limit


def measure():
    global BOXES, CYLINDERS
    BOXES = {n: corners_of(p["shape"]) for n, p in PARTS.items()}
    CYLINDERS = {n: [f for f in p["shape"].Faces if f.Surface.TypeId == "Part::GeomCylinder"] for n, p in PARTS.items()}
    joints = measure_joints()
    overlaps, pairs = measure_overlaps()
    declared = {frozenset((j["a"], j["b"])) for j in joints}
    contacts = [{"a": a, "b": b} for a, b in combinations(PARTS, 2) if frozenset((a, b)) not in declared
                and box_gap(BOXES[a], BOXES[b]) < TOUCH and PARTS[a]["shape"].distToShape(PARTS[b]["shape"])[0] < TOUCH]
    bay = battery_bay()
    motor_at = [turn(a).multVec(vec(ARM_R, 0, val("propeller_plane_height"))) for a in AZIMUTHS]
    return {
        "frame": "hub_plate_lower",
        "parts": [{"name": n, "role": p["role"], "structural": p["structural"], "solids": len(p["shape"].Solids),
                   "volume_mm3": num(p["shape"].Volume, 3), "area_mm2": num(p["shape"].Area, 3),
                   "centre_mm": [num(x) for x in p["shape"].CenterOfGravity], "box_mm": [[num(x) for x in row] for row in BOXES[n]],
                   "material": p["material"], "bought": p["bought"]} for n, p in PARTS.items()],
        "joints": joints, "contacts_not_joints": contacts, "overlaps": overlaps, "pairs_checked": pairs,
        "bolts": [{"size": b["size"], "grade": b["grade"], "use": b["tag"], "head_mm": [num(x) for x in b["head"]],
                   "direction": [num(x, 6) for x in b["dir"]], "grip_mm": num(b["grip"]), "through": b["stack"],
                   "holes_found": sum(has_hole(n, b) for n in b["stack"])} for b in BOLTS],
        "bolt_overlaps": measure_bolt_overlaps(),
        "battery_packs": [{"center_mm": [num(x) for x in (BOXES[n][0] + BOXES[n][1]) / 2], "size_mm": [num(x) for x in BOXES[n][1] - BOXES[n][0]]}
                          for n, p in PARTS.items() if p["role"] == "battery_pack"],
        "battery_bay": {"min_mm": [num(x) for x in bay[0]], "max_mm": [num(x) for x in bay[1]]},
        "motors": [{"position_mm": [num(x) for x in p], "spin": 1 if i % 2 == 0 else -1} for i, p in enumerate(motor_at)],
        "clearances": measure_clearances(joints), "service": measure_service(), "lines": measure_lines(), "view": measure_view()}


# ---------------------------------------------------------------- mass

def own_inertia(shape, kg):
    """[Ixx, Iyy, Izz] in kg m2 of a solid of even density about its own centre, aircraft axes."""
    solid = shape.Solids[0]
    m = solid.MatrixOfInertia
    return np.array([m.A11, m.A22, m.A33]) * kg / solid.Volume * 1e-6


def item_row(name, part, pieces, tolerance, cad_parts, material=None, volume=None, density=None, **extra):
    """pieces: [(kg, centre mm, inertia)]. Pieces of one item turned differently are averaged, which keeps the total exact."""
    kg = num(np.mean([p[0] for p in pieces]), 7)
    tolerance_kg = tolerance if part or name == "payload" else math.ceil(kg * tolerance * 1e9) / 1e9
    return {"name": name, "part": part, "qty": len(pieces), "unit_mass_kg": kg, "tolerance_kg": num(tolerance_kg, 9),
            "position_mm": [num(x) for x in np.mean([p[1] for p in pieces], axis=0)], "cad_parts": cad_parts, "material": material,
            "volume_mm3": None if volume is None else num(volume, 3), "density_kg_m3": density,
            "positions_mm": [[num(x) for x in p[1]] for p in pieces],
            "own_inertia_kg_m2": [num(x, 9) for x in np.mean([p[2] for p in pieces], axis=0)], **extra}


def bought_rows(groups):
    rows = []
    for key, p in BOUGHT.items():
        if key.startswith("_"):
            continue
        names, extra = groups.pop(key, []), {}
        kg = p.get("mass_kg")
        if kg is None:
            kg = p["mass_kg_per_m"] * (extra := {"length_m": num(PARTS[names[0]]["shape"].Volume / (math.pi * (TUBE_R ** 2 - TUBE_IR ** 2)) / 1000, 6)})["length_m"]
        tolerance = p.get("mass_tolerance_kg", p.get("mass_tolerance_fraction", 0) * kg)
        if key == "harness":       # wires are not drawn, so the whole allowance sits at its place in airframe.json
            pieces = [(kg, COMPONENTS[key][0]["centre_mm"], np.zeros(3))]
        else:
            pieces = [(kg, list(PARTS[n]["shape"].CenterOfGravity), own_inertia(PARTS[n]["shape"], kg)) for n in names]
        rows.append(item_row(key, key, pieces, tolerance, names, **extra))
    return rows


def made_rows(groups):
    rows, tolerance = [], val("made_part_tolerance")
    for item, names in groups.items():
        material = PARTS[names[0]]["material"]
        density = MATERIALS[material]["density_kg_m3"]
        solids = [PARTS[n]["shape"] for n in names]
        pieces = [(s.Volume * density * 1e-9, list(s.CenterOfGravity), own_inertia(s, s.Volume * density * 1e-9)) for s in solids]
        rows.append(item_row(item, None, pieces, tolerance, names, material, float(np.mean([s.Volume for s in solids])), density))
    kinds = defaultdict(list)
    for b in BOLTS:
        if not b["supplied"]:
            kinds[b["size"], b["grade"], num(b["grip"], 1), b["tapped"]].append(b["shape"])
    for (size, grade, grip, tapped), shapes in kinds.items():
        material = "steel_bolt_" + (grade or "8.8").replace(".", "_")
        density = MATERIALS[material]["density_kg_m3"]
        pieces = [(s.Volume * density * 1e-9, list(s.CenterOfGravity), own_inertia(s, s.Volume * density * 1e-9)) for s in shapes]
        rows.append(item_row(f"{size} {grade or 'tool-free'}, grip {grip:g} mm{'' if tapped or size == 'm5 lock pin' else ' with nut'}", None, pieces, tolerance, [],
                             material, shapes[0].Volume, density))
    return rows


def weigh():
    groups = defaultdict(list)
    for n, p in PARTS.items():
        if p["role"] != "payload":
            groups[p["item"]].append(n)
    rows = bought_rows(groups) + made_rows(groups)
    size, kg = np.array(SEARCH["payload_box_m"]), REQ["payload_mass_max_kg"]["value"]
    centre = [0, 0, MOUNT_FACE - 1000 * size[2] / 2]
    rows.append(item_row("payload", None, [(kg, centre, kg / 12 * np.array([size[1] ** 2 + size[2] ** 2, size[0] ** 2 + size[2] ** 2, size[0] ** 2 + size[1] ** 2]))],
                         0, [n for n, p in PARTS.items() if p["role"] == "payload"]))
    m = np.array([r["unit_mass_kg"] for r in rows])
    q = np.array([r["qty"] for r in rows])
    total = float((m * q).sum())
    centre = sum(r["unit_mass_kg"] * np.array(r["positions_mm"]).sum(axis=0) for r in rows) / total
    inertia = np.zeros(3)
    for r in rows:
        d2 = ((np.array(r["positions_mm"]) - centre) / 1000) ** 2
        inertia += r["qty"] * np.array(r["own_inertia_kg_m2"]) + r["unit_mass_kg"] * np.array([d2[:, 1] + d2[:, 2], d2[:, 0] + d2[:, 2], d2[:, 0] + d2[:, 1]]).sum(axis=1)
    return {"items": rows, "total_kg": num(total, 6), "worst_case_kg": num(sum(r["qty"] * (r["unit_mass_kg"] + r["tolerance_kg"]) for r in rows), 6),
            "centre_of_mass_mm": [num(x) for x in centre], "inertia_kg_m2": [num(x, 6) for x in inertia],
            "notes": ["payload is the full design payload spread over its box; the drawn AA15 is lighter",
                      "wires, glue and sealing tape are not drawn; wires are inside the harness allowance",
                      "motor own inertia is that of the stand-in shape at even density"]}


# ---------------------------------------------------------------- files

def sha256(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def save_cad():
    """Write both CAD files, then remove the clock times so that two runs give the same bytes."""
    doc = App.newDocument("hexa_x_rev5")
    objects = []
    for name, p in PARTS.items():
        o = doc.addObject("Part::Feature", name)
        o.Shape = p["shape"]
        objects.append(o)
    o = doc.addObject("Part::Feature", "bolts_as_surfaces")
    o.Shape = Part.makeCompound([s for b in BOLTS for s in b["shape"].Shells])
    objects.append(o)
    doc.recompute()
    path = ROOT / CAD_FILE
    path.unlink(missing_ok=True)
    doc.saveAs(str(path))
    Import.export(objects, str(ROOT / STEP_FILE))
    App.closeDocument(doc.Name)
    with zipfile.ZipFile(path) as z:
        files = [(n, z.read(n)) for n in z.namelist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            if name == "Document.xml":
                text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:?\d\d)?", "2000-01-01T00:00:00Z", data.decode())
                text = re.sub(r'(<Uuid value=")[^"]*', r"\g<1>00000000-0000-0000-0000-000000000005", text)
                ids = {old: str(i + 1) for i, old in enumerate(dict.fromkeys(re.findall(r'<Object type="[^"]*" name="[^"]*" id="(\d+)"', text)))}
                text = re.sub(r'(<Object type="[^"]*" name="[^"]*" id=")(\d+)"', lambda m: m[1] + ids[m[2]] + '"', text)
                data = text.encode()
            z.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    step = ROOT / STEP_FILE
    step.write_text(re.sub(r"'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d'", "'2000-01-01T00:00:00'", step.read_text(), count=1))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=1, allow_nan=False) + "\n")


# ---------------------------------------------------------------- pictures

COLOURS = {"carbon plate": "#4b5563", "carbon tube": "#1f2937", "aluminium part": "#a9b8c9", "motor and propeller": "#b91c1c", "battery": "#f59e0b",
           "strap": "#fde047", "electronics": "#16a34a", "parachute": "#c026d3", "payload sensor": "#2563eb", "printed tray": "#d6b88a",
           "honeycomb": "#fb923c", "weather cover": "#93c5fd", "bolt": "#111111"}
ROLE_KIND = {"motor": "motor and propeller", "battery_pack": "battery", "strap": "strap", "parachute": "parachute", "payload": "payload sensor",
             "cover": "weather cover", "arm_tube": "carbon tube", "equipment_tray": "printed tray"}


def kind_of(name):
    p = PARTS[name]
    if p["role"] in ROLE_KIND:
        return ROLE_KIND[p["role"]]
    if p["bought"]:
        return "electronics"
    return {ALU: "aluminium part", BOUGHT_PLATE: "carbon plate", GEAR["core_grade"]: "honeycomb"}.get(p["material"], "carbon tube")


class Picture:
    """A shaded view from one direction without perspective, so lengths can be read off it."""

    def __init__(self, look, up, centre, half_height, size=(1500, 1000)):
        look = np.array(look, float) / np.linalg.norm(look)
        self.right = np.cross(look, up) / np.linalg.norm(np.cross(look, up))
        self.up, self.look, self.centre, self.half, self.size = np.cross(self.right, look), look, np.array(centre, float), half_height, size
        self.things = []

    def at(self, p):
        """Image position of a point in space."""
        d, scale = np.array(tuple(p), float) - self.centre, self.size[1] / 2 / self.half
        return np.array([self.size[0] / 2 + d @ self.right * scale, self.size[1] / 2 - d @ self.up * scale])

    def put(self, shape, kind, opacity=1.0):
        self.things.append((shape, COLOURS[kind], opacity))
        return self

    def parts(self, names, move=lambda n: None, cut=None, opacity=lambda n: 1.0):
        for n in names:
            shape = PARTS[n]["shape"] if cut is None else PARTS[n]["shape"].common(cut)
            if shape.Faces:
                self.put(shape if move(n) is None else shape.translated(move(n)), kind_of(n), opacity(n))
        return self

    def image(self):
        from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
        from vtkmodules.vtkCommonCore import vtkPoints
        from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
        from vtkmodules.vtkFiltersCore import vtkFeatureEdges, vtkPolyDataNormals
        from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkWindowToImageFilter
        import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers the renderer)
        renderer, window = vtkRenderer(), vtkRenderWindow()
        window.SetOffScreenRendering(1)
        window.SetMultiSamples(8)
        window.SetSize(*self.size)
        window.AddRenderer(renderer)
        renderer.SetBackground(1, 1, 1)
        renderer.SetUseDepthPeeling(1)
        window.SetAlphaBitPlanes(1)

        def actor(source, colour, opacity, width=None):
            mapper = vtkPolyDataMapper()
            mapper.SetInputConnection(source.GetOutputPort())
            mapper.ScalarVisibilityOff()
            a = vtkActor()
            a.SetMapper(mapper)
            q = a.GetProperty()
            q.SetColor(*matplotlib.colors.to_rgb(colour))
            q.SetOpacity(opacity)
            q.SetAmbient(0.35)
            q.SetDiffuse(0.7)
            if width:
                q.SetLineWidth(width)
                q.SetLighting(False)
            renderer.AddActor(a)

        for shape, colour, opacity in self.things:
            points, triangles = shape.tessellate(0.4)
            data, cloud, cells = vtkPolyData(), vtkPoints(), vtkCellArray()
            cloud.SetData(numpy_to_vtk(np.array([tuple(p) for p in points]), deep=1))
            t = np.array(triangles, np.int64)
            cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.hstack([np.full((len(t), 1), 3), t]).ravel(), deep=1))
            data.SetPoints(cloud)
            data.SetPolys(cells)
            smooth, edges = vtkPolyDataNormals(), vtkFeatureEdges()
            smooth.SetInputData(data)
            smooth.SetFeatureAngle(30)
            edges.SetInputData(data)
            edges.SetFeatureAngle(30)
            edges.ColoringOff()
            actor(smooth, colour, opacity)
            actor(edges, "#0b1220", 0.55 * opacity, 1.0)
        camera = renderer.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetFocalPoint(*self.centre)
        camera.SetPosition(*(self.centre - self.look * 5000))
        camera.SetViewUp(*self.up)
        camera.SetParallelScale(self.half)
        renderer.ResetCameraClippingRange()
        window.Render()
        grab = vtkWindowToImageFilter()
        grab.SetInput(window)
        grab.ReadFrontBufferOff()
        grab.Update()
        out = grab.GetOutput()
        w, h, _ = out.GetDimensions()
        pixels = vtk_to_numpy(out.GetPointData().GetScalars()).reshape(h, w, -1)[::-1, :, :3].copy()
        window.Finalize()
        return pixels

    def draw(self, ax, title, labels=(), dims=()):
        """labels: (text, point in space); each goes to the nearer side margin. dims: (point, point, text, shift in space)."""
        w, h = self.size
        ax.imshow(self.image())
        ax.set_title(title, fontsize=13, fontweight="bold", loc="left")
        ax.axis("off")
        sides = {-1: [], 1: []}
        for text, p in labels:
            q = self.at(p)
            sides[1 if q[0] > w / 2 else -1].append((q[1], q[0], text))
        for side, rows in sides.items():
            for i, (y, x, text) in enumerate(sorted(rows)):
                ty = h * (i + 0.5) / len(rows) if len(rows) > 1 else y
                tx = w * 1.01 if side > 0 else -w * 0.01
                ax.annotate(text, (x, y), (tx, ty), fontsize=9.5, ha="left" if side > 0 else "right", va="center", annotation_clip=False,
                            arrowprops={"arrowstyle": "-|>", "lw": 0.8, "color": "#0f172a", "mutation_scale": 8, "shrinkB": 0})
        for a, b, text, shift in dims:
            p, q = (self.at(np.array(tuple(e), float) + shift) for e in (a, b))
            for e, f in ((a, p), (b, q)):
                g = self.at(e)
                ax.plot([g[0], f[0]], [g[1], f[1]], color="#dc2626", lw=0.6)
            ax.annotate("", p, q, arrowprops={"arrowstyle": "<|-|>", "color": "#dc2626", "lw": 1.2, "shrinkA": 0, "shrinkB": 0})
            upright = abs(p[0] - q[0]) < abs(p[1] - q[1])
            ax.text(*((p + q) / 2), text, color="#b91c1c", fontsize=10, ha="center", va="center", rotation=90 if upright else 0,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5})
        ax.set_xlim(0, w)
        ax.set_ylim(h, 0)


def save_figure(fig, name):
    fig.savefig(OUT / f"cad_{name}.png", dpi=110, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def one(picture, name, title, labels=(), dims=(), legend=False):
    fig, ax = plt.subplots(figsize=(17, 9))
    fig.subplots_adjust(0.16, 0.08 if legend else 0.03, 0.84, 0.94)
    picture.draw(ax, title, labels, dims)
    if legend:
        used = [k for k in COLOURS if k in {kind_of(n) for n in PARTS} | {"bolt"} and k != "weather cover"]
        fig.legend(handles=[matplotlib.patches.Patch(color=COLOURS[k], label=k) for k in used], loc="lower center", ncol=6, fontsize=10, frameon=False)
    save_figure(fig, name)


def middle(name, dx=0.0, dy=0.0, dz=0.0):
    """Point on a part's box: 0 is its centre, 1 its face in that direction."""
    b = BOXES[name]
    return (b[0] + b[1]) / 2 + np.array([dx, dy, dz]) * (b[1] - b[0]) / 2


def pack_label(text, place, *where):
    """A picture label for the pack at a place, or none. # in the text becomes the pack's number."""
    return [(text.replace("#", PACK_AT[place].split("_")[-1]), middle(PACK_AT[place], *where))] if place in PACK_AT else []


def all_bolts(cut=None, only=lambda b: True):
    shapes = [b["shape"] if cut is None else b["shape"].common(cut) for b in BOLTS if only(b)]
    return Part.makeCompound([s for s in shapes if s.Faces])


ISO = ((-1, 0.75, -0.62), (0, 0, 1))        # seen from the front right, above


def view_iso():
    names = list(PARTS)
    one(Picture(*ISO, (0, 0, -90), 760).parts(names).put(all_bolts(), "bolt"), "iso_cover", "Complete aircraft with the weather cover on (front is to the right)", [
        ("Weather cover, one piece", middle("cover", 0.75, -0.3, -0.25)), ("Parachute canister", middle("parachute", 0, 0, 1)),
        ("Satellite antenna on a leg top", middle("gnss_antenna_1", 0, 0, 1)), ("Motor and propeller, 6 off", middle("arm_330_motor")),
        ("Carbon arm tube, 40 mm", middle("arm_270_tube", 0, -0.3)), ("Leg: sliding tube inside a guide tube", middle("leg_front_right_plunger", 0, 0, 0)),
        ("Payload: AA15 laser scanner", middle("payload_aa15", 0.9, -0.9, -0.5)), ("Ground runner", middle("runner_right", 0.7))])
    open_names = [n for n in names if n != "cover"]
    one(Picture(*ISO, (0, 0, -20), 430).parts(open_names).put(all_bolts(), "bolt"), "iso_open", "Cover removed, coloured by type", [
        ("Parachute, 2.5 kg", middle("parachute", 0, 0, 1)), *pack_label("Battery # (front)", "front", 0.4, 0, 1), *pack_label("Battery # (left)", "left", 0, 0, 1),
        *pack_label("Battery # (right)", "right", 0, 0, 1), ("Battery strap with hand buckle", middle("strap_right_front", 0, 0, 1)),
        ("Power board and fuses", middle("power_board", 0.4, 0, 1)), ("Front obstacle camera", middle("obstacle_camera_1", 1, 0, 0)),
        ("Satellite antenna", middle("gnss_antenna_1", 0, 0, 0.5)), ("Second satellite antenna", middle("gnss_antenna_2", 0, 0, 0.5)),
        ("Upper hub plate, 3 mm carbon", vec(-100, -240, TOP)), ("Side brace", middle("leg_front_right_brace")),
        ("Payload: AA15 laser scanner", middle("payload_aa15", 0.9, -0.9, -0.5)), ("Flight controller hatch (under)", middle("hatch", 0.9, -0.9, 0))], legend=True)


def side_by_side(name, left, right):
    fig, axes = plt.subplots(1, 2, figsize=(24, 9))
    fig.subplots_adjust(0.11, 0.02, 0.89, 0.95, wspace=0.56)
    for ax, (picture, *rest) in zip(axes, (left, right)):
        picture.draw(ax, *rest)
    save_figure(fig, name)


def view_top():
    names = [n for n in PARTS if n != "cover"]
    down, up = (0, 0, -1), (0, 1, 0)
    r = PROP_D / 2
    motor = [turn(a).multVec(vec(ARM_R, 0, 100)) for a in AZIMUTHS]
    discs = Picture(down, up, (0, 0, 0), 1640, (1100, 1100)).parts(names)
    for a in AZIMUTHS:
        discs.put(disc_shape(a), "motor and propeller", 0.13)
    whole = (discs, "From above, cover off. Front is to the right", [], [
        (motor[1], motor[4], f"{2 * ARM_R:.0f} motor to motor", (-1350, 0, 0)), (motor[1] + vec(0, r, 0), motor[4] - vec(0, r, 0), f"{2 * (ARM_R + r):.0f} overall", (-1540, 0, 0)),
        (motor[0] - vec(r, 0, 0), motor[0] + vec(r, 0, 0), f"propeller {PROP_D:.0f}", (0, 640, 0)),
        (motor[4], motor[5], f"{(motor[5] - motor[4]).Length:.0f}", (270, -440, 0))])
    centre = (Picture(down, up, (0, 0, 0), 335, (1100, 1100)).parts(names).put(all_bolts(), "bolt"), "Hub from above, cover off", [
        *pack_label("Battery #", "front", 0.5, 0.45, 1), *pack_label("Battery #", "left", 0.3, 0.3, 1), *pack_label("Battery #", "right", 0.3, -0.3, 1),
        ("Parachute", middle("parachute", -0.4, 0.3, 1)), ("Power board", middle("power_board", 0, 0.5, 1)), ("Front camera", middle("obstacle_camera_1", 1, 0, 1)),
        ("Rear camera", middle("obstacle_camera_2", -1, 0, 1)), ("Computer, on edge", middle("companion_computer", 0, 0.3, 1)), ("24 V converter", middle("converter_24v", -0.4, 0, 1)),
        ("5 V converter", middle("converter_5v", -0.5, 0, 1)), ("Power sensor", middle("power_module", 0, -0.4, 1)), ("Satellite receiver", middle("gnss_receiver", -0.6, 0.6, 1)),
        ("Control radio", middle("control_radio", -0.4, 0.6, 1)), ("Parachute lug", middle("parachute_lug_1", 0, 0, 1)), ("Parachute lug", middle("parachute_lug_2", 0, 0, 1)),
        ("Rear parachute lug", middle("parachute_lug_3", 0, 0, 1)), ("Satellite antenna", middle("gnss_antenna_1", 0, 0, 1)), ("Satellite antenna", middle("gnss_antenna_2", 0, 0, 1))], [
        (vec(-1000 * CLAMP["plate_radius_m"], 0, 0), vec(1000 * CLAMP["plate_radius_m"], 0, 0), f"hub plate {2000 * CLAMP['plate_radius_m']:.0f}", (0, -322, 0))])
    side_by_side("top", whole, centre)


def view_side():
    look, up = (0, 1, 0), (0, 0, 1)
    names = [n for n in PARTS if n != "cover"]
    canister = middle("parachute", 0, 0, 1)
    runner = middle("runner_right")
    half_runner = (BOXES["runner_right"][1] - BOXES["runner_right"][0])[0] / 2
    foot = -BOXES["runner_right"][0][1]
    whole = (Picture(look, up, (0, 0, -130), 560, (1500, 1000)).parts(list(PARTS)), "From the right side, cover on. Front is to the right", [], [
        (vec(0, 0, 0), vec(0, 0, GROUND), f"{-GROUND:.0f} arm to ground", (690, 0, 0)), (canister, vec(canister[0], 0, GROUND), f"{canister[2] - GROUND:.0f} overall height", (-660, 0, 0)),
        (runner - [half_runner, 0, 0], runner + [half_runner, 0, 0], f"runner {2 * half_runner:.0f}", (0, 0, -80)),
        (vec(0, 0, MOUNT_FACE - 1000 * SEARCH["payload_box_m"][2]), vec(0, 0, GROUND), "300", (-420, 0, 0))])
    front = (Picture((-1, 0, 0), up, (0, 0, -130), 440, (1100, 1000)).parts([n for n in names if not n.startswith("arm_") and "propeller" not in n]),
             "From the front, cover and arms left out", [
        ("Parachute", middle("parachute", 0, 0.5, 0.95)), *pack_label("Battery on edge", "right", 0, -0.5, 0.5), *pack_label("Battery on edge", "left", 0, 0.5, 0.5),
        ("Guide tube, honeycomb inside", middle("leg_front_left_guide", 0, -0.5, 0.5)), ("Sliding tube", middle("leg_front_left_plunger", 0, 0.7, -0.7)), ("Side brace", middle("leg_front_right_brace")),
        ("Brace collar", middle("leg_front_right_collar")), ("AA15 laser scanner", middle("payload_aa15", 1, -0.5, -0.5)), ("Payload rail", middle("payload_rail_left", 1, 0, 0)), ("Foot and runner", middle("leg_front_right_foot"))], [
        (vec(0, -foot, GROUND), vec(0, foot, GROUND), f"{2 * foot:.0f} across the runners", (0, 0, -45))])
    fixed = whole[3][3]
    whole[3][3] = (*fixed[:2], f"{fixed[0].z - GROUND:.0f} under payload box", fixed[3])
    side_by_side("side", whole, front)


def view_under():
    one(Picture((0, 0, 1), (0, 1, 0), (0, 0, 0), 350, (1500, 1100)).parts(PARTS).put(all_bolts(), "bolt"), "underside", "From below. Front is to the left", [
        ("AA15 laser scanner", middle("payload_aa15", 0.4, 0, -1)), ("Payload rail, left", middle("payload_rail_left", 0.8, 0.5, -1)), ("Payload rail, right", middle("payload_rail_right", -0.8, -0.5, -1)),
        ("Quick-release pin (no tool)", vec(val("payload_lock_pins")[0], -val("payload_lock_pins")[1], MOUNT_FACE)), ("Flight controller hatch, 4 screws", middle("hatch", 0.5, 0.6, -1)),
        ("Down-facing rangefinder", middle("rangefinder", 0, 0, -1)), ("Lights", middle("lights", 0, 0, -1)), ("Front brace bracket", middle("brace_bracket_front", 0, -0.3, -1)),
        ("Side brace", middle("leg_rear_left_brace")), ("Rear side brace", middle("leg_rear_right_brace")), ("Arm bolts, outer pair", turn(330).multVec(vec(STATIONS[1], ARM_BOLT_Y, -TOP))),
        ("Arm bolts, inner pair", turn(210).multVec(vec(STATIONS[0], ARM_BOLT_Y, -TOP))), ("Lower leg ring, 4 bolts", middle("leg_rear_left_ring_lower", 0, 0.8, -1)),
        ("Lower hub plate, 3 mm carbon", vec(-60, -285, -TOP))])


def view_section_arm():
    mine = [n for n in PARTS if n.startswith("arm_90_") and "motor" not in n] + ["hub_plate_lower", "hub_plate_upper"]
    own = lambda b: b["tag"] in ("arm", "web") and any(n.startswith("arm_90_") for n in b["stack"])  # noqa: E731
    y0, y1 = 1000 * CLAMP["inner_radius_m"], 1000 * CLAMP["outer_radius_m"]
    keep = box(-60, 0, y0 - 25, y1 + 75, -60, 60)
    long = (Picture((-1, 0, 0), (0, 0, 1), (0, (y0 + y1) / 2 + 25, 0), 85, (1500, 1000)).parts(mine, cut=keep).put(all_bolts(keep, own), "bolt"),
            "Arm root cut along the tube (hub centre is to the left, motor to the right)", [
        ("Arm tube", vec(0, y1 + 40, TUBE_R - 0.7)), ("Upper hub plate", vec(0, 190, TOP - 1)), ("Lower hub plate", vec(0, 190, -TOP + 1)), ("Side plate (behind the tube)", vec(-28, 160, 22)),
        ("Outer clamp block, upper half", vec(0, STATIONS[1], 22)), ("Outer clamp block, lower half", vec(0, STATIONS[1], -22)), ("Aluminium plug inside the tube", vec(0, STATIONS[0], 15)),
        ("Inner clamp block", vec(0, STATIONS[0], 22))], [
        (vec(0, STATIONS[0], TOP), vec(0, STATIONS[1], TOP), f"{STATIONS[1] - STATIONS[0]:.0f}", (0, 0, 14)), (vec(0, y1, -HALF_GAP), vec(0, y1, HALF_GAP), f"{2 * HALF_GAP:.0f}", (0, 45, 0))])
    half = box(-60, 60, STATIONS[1], STATIONS[1] + 40, -60, 60)
    across = (Picture((0, 1, 0), (0, 0, 1), (0, STATIONS[1], 0), 48, (1300, 1000)).parts(mine, cut=half).put(all_bolts(half, own), "bolt"),
              "Cut across the outer clamp: how load leaves the arm", [
        ("1  Tube presses on the clamp blocks", vec(14, 0, 14.5)), ("2  Blocks press on the hub plates", vec(12, 0, HALF_GAP)), ("3  Side plates carry push and\n    pull between the inner\n    and outer blocks", vec(WEB_OUT - 0.5, 0, -8)),
        ("4  Bolts through both plates squeeze\n    the blocks onto the tube", vec(-ARM_BOLT_Y, 0, -12)), ("Plug stops the tube being crushed", vec(-12, 0, 10)), ("Small gap, so the bolts really squeeze", vec(-22, 0, 0)),
        ("Bolt head below, nut on top", vec(-ARM_BOLT_Y, 0, -TOP - 2))])
    side_by_side("section_arm", long, across)


def view_section_hub():
    keep = box(-420, 420, 0, 420, -330, 420)
    names = [n for n in PARTS if not n.endswith("_motor")]
    one(Picture((0, 1, 0), (0, 0, 1), (0, 0, 35), 255, (1500, 1000)).parts(names, cut=keep, opacity=lambda n: 0.25 if n == "cover" else 1.0).put(all_bolts(keep), "bolt"), "section_hub",
        "Hub cut along the centre line, looking left, cover shown see-through. Front is to the right", [
        ("Weather cover", vec(150, 0, val("cover_boxes")["main"]["top"] + 0.5)), ("Parachute canister (cut)", vec(-60, 0, 220)), ("Battery 1 (cut)", vec(130, 0, 130)), ("Power board (cut)", vec(235, 0, 52)),
        ("Flight controller (cut)", vec(236, 0, -10)), ("Front camera (cut)", vec(284, 0, -10)), ("Rear camera (cut)", vec(-284, 0, -10)), ("Computer on its bracket", vec(-230, 20, 120)),
        ("Rear parachute lug", vec(-240, 0, 45)), ("AA15 laser scanner (cut)", vec(-60, 0, -130)), ("Hub plates", vec(-215, 0, -25)), ("Rear brace bracket", vec(-180, 0, -35)),
        ("Hatch under the flight controller", vec(262, 0, -28)), ("Satellite antenna", middle("gnss_antenna_1"))], [
        (vec(0, 0, -HALF_GAP), vec(0, 0, HALF_GAP), f"{2 * HALF_GAP:.0f}", (325, 0, 0))])


def view_exploded():
    a = {"tube": (150, 0, 0), "block_inner_upper": (0, 0, 55), "block_outer_upper": (0, 0, 55), "block_inner_lower": (0, 0, -55), "block_outer_lower": (0, 0, -55),
         "web_left": (0, 70, 0), "web_right": (0, -70, 0), "plug_inner": (-60, 0, 0), "plug_outer": (-60, 0, 0)}
    names = [f"arm_30_{k}" for k in a]
    shift = {n: turn(30).multVec(vec(*a[n[7:]])) for n in names}
    lane = placed(box(80, 330, -45, 45, -40, 40), turn(30))
    root = Picture((-0.35, 1, -0.55), (0, 0, 1), (225, 130, -12), 212, (1200, 1000))
    root.parts(names, move=shift.get, cut=placed(box(50, 420, -60, 60, -60, 60), turn(30)))
    for n, z in (("hub_plate_upper", 105), ("hub_plate_lower", -105)):
        root.put(PARTS[n]["shape"].common(lane).translated(vec(0, 0, z)), "carbon plate")
    arm_bolts = [b for b in BOLTS if b["tag"] == "arm" and any(n.startswith("arm_30_") for n in b["stack"])]
    root.put(Part.makeCompound([b["shape"].translated(vec(0, 0, -160)) for b in arm_bolts]), "bolt")
    tip = lambda n, *p: middle(n, *p) + np.array(tuple(shift[n]))  # noqa: E731
    left = (root, "One arm root pulled apart", [
        ("Upper hub plate (piece)", np.array(tuple(turn(30).multVec(vec(300, 0, TOP + 105))))), ("Lower hub plate (piece)", np.array(tuple(turn(30).multVec(vec(300, 0, -HALF_GAP - 105))))),
        ("Clamp block, upper halves", tip("arm_30_block_outer_upper", 0, 0, 0.8)), ("Clamp block, lower halves", tip("arm_30_block_outer_lower", 0, 0, -0.8)),
        ("Arm tube", np.array(tuple(turn(30).multVec(vec(440, 0, 15))))), ("Side plate, left", tip("arm_30_web_left")), ("Side plate, right", tip("arm_30_web_right")),
        ("Two plugs, glued inside the tube", tip("arm_30_plug_inner")), ("4 bolts per arm: undo\nthese to remove it", np.array(tuple(arm_bolts[0]["head"])) + [0, 0, -165])])
    leg_moves = {"cap": -150, "ring_upper": -70, "ring_lower": 25, "guide": 0, "collar": 75, "bush": 110, "piston": 150, "plunger": 170, "foot": 215}
    mine = {f"leg_front_right_{k}": placed_vector(DOWN * d) for k, d in leg_moves.items()}
    for k, d in (("brace", 60), ("brace_end_upper", 60), ("brace_end_lower", 60)):
        mine[f"leg_front_right_{k}"] = vec(0, d, -d)
    mine["leg_front_right_honeycomb"] = vec(-110, 0, 0)
    mine["runner_right"] = placed_vector(DOWN * 260)
    whole = Picture((-0.55, 1, -0.25), (0, 0, 1), (180, -240, -230), 620, (1200, 1000)).parts(mine, move=lambda n: mine[n])
    for n in ("hub_plate_upper", "hub_plate_lower"):
        whole.put(PARTS[n]["shape"].common(box(110, 260, -270, -120, -40, 40)).translated(mine["leg_front_right_ring_upper"] * 0.35 if "upper" in n else vec()), "carbon plate")
    at = lambda k, *p: middle(f"leg_front_right_{k}", *p) + np.array(tuple(mine[f"leg_front_right_{k}"]))  # noqa: E731
    right = (whole, "One leg pulled apart", [
        ("Honeycomb that crushes on a hard landing", at("honeycomb")), ("Cap, bolted; the honeycomb\nis changed here", at("cap")), ("Upper ring, bolted to\nthe upper plate", at("ring_upper", 0.8)),
        ("Lower ring, glued to the tube and\nbolted to the lower plate", at("ring_lower", 0.8)), ("Guide tube", at("guide")), ("Collar for the brace", at("collar")), ("Bush the plunger slides in", at("bush")),
        ("Piston", at("piston")), ("Sliding tube (plunger)", at("plunger")), ("Side brace with bolted ends", at("brace")), ("Foot", at("foot")), ("Ground runner", middle("runner_right", -0.5) + np.array(tuple(mine["runner_right"])))])
    side_by_side("exploded", left, right)


def placed_vector(v):
    """A left-leg direction turned to the right side."""
    return turn(180).multVec(v)


def views():
    for draw in (view_iso, view_top, view_side, view_under, view_section_arm, view_section_hub, view_exploded):
        draw()


def main():
    build()
    save_cad()
    cad = measure()
    mass = weigh()
    inputs = {f: sha256(f) for f in INPUTS + [CAD_FILE]}
    write_json(OUT / "cad.json", {"inputs": inputs, "cad_file": CAD_FILE, "cad_sha256": inputs[CAD_FILE], **cad})
    write_json(OUT / "mass.json", {"inputs": {**inputs, "outputs/rev5/cad.json": sha256("outputs/rev5/cad.json")}, **mass})
    bad = [j for j in cad["joints"] if j["gap_mm"] > TOUCH or j["contact_area_mm2"] <= 0 or (j["fasteners"] < 1 and j["type"] != "bonded")]
    print(f"{len(PARTS)} parts, {len(BOLTS)} bolts, {len(cad['joints'])} joints ({len(bad)} bad), {cad['pairs_checked']} pairs, "
          f"{len(cad['overlaps'])} part overlaps, {len(cad['bolt_overlaps'])} bolt overlaps")
    print(f"mass {mass['total_kg']:.3f} kg, worst {mass['worst_case_kg']:.3f} kg, centre {mass['centre_of_mass_mm']}, inertia {mass['inertia_kg_m2']}")
    if "--no-views" not in sys.argv:
        views()


if __name__ == "__main__":
    main()
