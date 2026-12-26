#!/usr/bin/env python3
"""Decide which Rev 5 design problems are solved. Standard library only.

    python3 checks/run.py              run every check
    python3 checks/run.py --measure-cad   the same, and measure the CAD file itself with FreeCAD's python
    python3 checks/run.py --self-test  prove the checks can both fail and pass; add --measure-cad to test the measuring too

SOLVED       check passes on confirmed data, and everything it needs is solved
PROVISIONAL  check passes, but on unconfirmed data or unsolved prerequisites
FAILING      check fails
READY        no check or no evidence yet; prerequisites are solved or provisional, so work can start
BLOCKED      no check or no evidence yet; waiting on other problems

Exit code: 0 all solved, 1 work remains, 2 a check or input file is broken,
3 design/requirements.json differs from the last commit.

EVIDENCE: JSON written by Rev 5 scripts to outputs/rev5/<name>.json. NaN and infinity are rejected.
Axes: x forward, y left, z up; one origin for every file. Every file has
  inputs: {repo path: SHA-256}   design/requirements.json, design/parts.json, the generating .py script,
                                 and the files in brackets below. No Rev 4 files. search and loads list their own.

propulsion  voltage_v, curve: [[thrust_g, current_a, rpm], ...]   the performance model run at bench conditions
arm         arm_tube: {axial_modulus_mpa, outside_diameter_mm, inside_diameter_mm}   values used in the arm sizing
cad         [the CAD file]
            cad_file: path, frame: name of the part everything is joined to
            inputs also list design/airframe.json and outputs/rev5/structure.json; cad_sha256: hash of cad_file
            parts: [{name, role, structural: true|false, solids, volume_mm3, centre_mm, box_mm: [[min], [max]],
              material: key in parts.json _materials or null, bought: key in parts.json or null}]   exactly one of the two
              role: motor, battery_pack, arm_tube, payload_mount, landing_gear, parachute, or any other word
            joints: [{a, b, type, fasteners, bolt: "m3", grade: "12.9", contact_area_mm2, gap_mm}]
              type "bonded" may have 0 fasteners. Each bolt needs a hole in both parts, or in one of them for "clamped" and "strapped".
              A tool-free fastener (TOOL_FREE) has grade null. It must be named, as bolt "m5 lock pin" or as size in bolts, and is unconfirmed.
            bolts: [{size, grade, through: [names]}]   needed only to name tool-free fasteners
            overlaps: [{a, b, volume_mm3}], pairs_checked: number of part pairs tested for overlap (all of them)
            battery_packs: [{center_mm: [x,y,z], size_mm: [x,y,z]}], battery_bay: {min_mm, max_mm}
            motors: [{position_mm: [x,y,z], spin: 1|-1}]   position_mm: middle of the propeller disc
            clearances: [{a, b, gap_mm}]   equipment pairs, and a propeller disc (any name that is not a part) to its nearest part
            service: {battery: {tools: [], covers_removed, path_clear, direction, straps, plugs, minutes}   all packs together
              arm: {hex_keys_mm: [], screws, plugs, glue_cut, key_paths_clear, minutes}, electronics: {name: {covers_removed}}}
              minutes: (screws x 2 x seconds_per_screw + (plugs + straps) x 2 x seconds_per_plug) / 60, seconds from design/airframe.json
            lines: {parachute_line_gap_mm, canopy_path_gap_mm}, view: {half_angle_clear_deg}
mass        [cad]  items: [{name, part, qty, unit_mass_kg, tolerance_kg, position_mm, cad_parts: [names]}]
              part: key in design/parts.json or null. Arm tubes also give length_m. position_mm: centre of all qty.
              One item is named "payload". Every CAD part belongs to exactly one item.
              Also positions_mm: one per piece, own_inertia_kg_m2: [Ixx, Iyy, Izz] of one piece about its own centre,
              and for made parts material, volume_mm3 (of one piece), density_kg_m3.
            total_kg, worst_case_kg, centre_of_mass_mm, inertia_kg_m2: [Ixx, Iyy, Izz] about the centre of mass
flight      [propulsion, mass, cad]  hover_time_min, avionics_power_w, end_of_flight_voltage_v (pack, under load)
arm_modes   [arm, mass, cad]  arm_tube (as above), free_length_mm, and the free-flying modes, not clamped ones:
            states: {full: STATE, empty: STATE}   with and without the payload
              STATE: {hub_mass_kg, hub_roll_inertia_kg_m2, hub_pitch_inertia_kg_m2, modes: [{name, frequency_hz}]}
              hub: everything except the motor units and the 33/140 of the free tube that moves with them
              name: heave, roll, pitch, arms (arms bending while the hub stays still). Others are allowed, not checked.
            vibration: {unbalance_kg_m, damping_ratio, flight_controller_m_s2, payload_m_s2}   the assumptions, and
              the worst level over both states and every approved rotor speed
stress      [cad, loads]  Only judged against loads.json with basis "cad". arm_tube (as above),
            thickness_mm: {part: mm}   every plate, and every part on which a bolt bears
            left_out: [{part, why}]   only parts that touch a single other part and carry no outside load, such as the cover. Each is named as unconfirmed.
            allowables_mpa: {material: {kind: MPa}}   optional. Any value that differs from the one worked out here is a fault
            analyses: [{name, load_case, load_factor: 1, parts: [names], cad_sha256, elements, elements_fine,
              mesh_volume_mm3: {part: volume}   shells: area x thickness, beams: section x length
              loads: [LOAD]   outside loads only, equal to "applied" of the case.   inertia: [LOAD]   where the masses are
              reactions: [LOAD]   the six restraints: near zero, see REACTION_SHARE
              by_fea: {arm_root_moment_nm, arm_root_stress_mpa, clamp_couple_n, plate_chord_n: {arm tube: value},
                brace_force_n: {brace: N} in every landing case, leg_bending_nm: {guide tube: {hub, foot}} in hard_landing_forward}
                Sizes without a sign. Root: the outer clamp face, moment and stress of bending there (stress plus axial).
                Couple: force on the inner clamp station. Chord: force in one hub plate between the stations.
                Leg: moment about the y axis at the lower hub plate and at the foot.
              strength: [{part, material, kind, stress_mpa, coarse_mpa, at_mm, peak_mpa, peak_at_mm, singular, state_mpa}]
              bolts: [{bolt, tension_n, shear_n, bearing_n: {part: N}}]}]
              LOAD: {force_n: [x,y,z], moment_nm: [x,y,z], at_mm: [x,y,z]}
              strength: the highest stress of each kind in each part, as a size without a sign, from the finer mesh; coarse_mpa from the
                other. material as in cad.json, "arm_tube" for arm tubes. Never put strengths here.
                peak_mpa, peak_at_mm: the highest value anywhere in the part. If the stress is read elsewhere (at_mm), singular says
                why, and the distance may be at most one thickness_mm of the part.
                kinds. Metals: yield (von Mises). Carbon: axial_tensile, axial_compressive, shear, for tubes also hoop_tensile and
                hoop_compressive (0 if beams cannot give them, then named as unconfirmed), and combined, the point with the highest
                combined index. Carbon entries give state_mpa: [axial, hoop, shear] at at_mm, with signs. Plates: [x, y, shear] in the
                laminate axes; axial kinds take the larger of x and y. combined needs only part, material, kind, state_mpa, at_mm.
                Combined index: (axial/X)^2 + (hoop/Y)^2 + (shear/S)^2, X and Y for tension or compression by sign, at most 1 with
                the safety factor on the stresses. Not Tsai-Wu: its cross term needs a biaxial test nobody published, and the leg
                tube has no compressive, hoop or shear strength. The first and last then come from tube_strength_if_missing_mpa.
                Materials without any strength in parts.json need one entry of any kind and are named as unconfirmed.
              bolts: every bolt of cad.json that joins two structural parts. bolt: its index there. shear_n: highest shear in the shank.
                bearing_n: sideways force of the bolt on each structural part it passes through.
landing     [mass]  available_stroke_mm, deceleration_g, absorber_efficiency
search      inputs: exactly design/options.json, design/requirements.json, model/rev5.py, model/search.py
            real_drone_test: [{name, published_min, predicted_min, use_in_test}]   every real drone in options.json
            runs: [{takeoff_mass_kg, designs: [{motor, motor_count, battery, pack_count, arm_tube, arm_radius_m,
              hover_min, other_mass_budget_kg, failure_ratio, pack_current_a, hover_current_a, arm_hz,
              rotor_hz: [low, high], rejected: [reasons], needs_confirmation: [reasons]}]}]
              Two runs: takeoff_mass_max_kg, then what_if_takeoff_mass_kg. Every combination once in each, in the
              order: not rejected, longest hover_min, then motor ... arm_tube alphabetically. The reasons are the
              strings in expected_designs. A value that cannot be calculated is null.
loads       inputs: exactly design/options.json, design/requirements.json, design/parts.json, model/rev5.py, model/loads.py
            basis: "sizing" (or absent), or "cad". With "cad" the inputs also list cad.json, mass.json and structure.json, takeoff_mass_kg
              is worst_case_kg, hard_landing_forward is added, "applied" holds outside loads only (weight goes in "inertia"), and tip_force_n and
              tip_moment_nm are at the motor unit's mass point in the CAD, with its own turning inertia. root_ values are about the arm axis at
              the clamp end, so they include the height of that point. The names are in CAD_LOADS.
            takeoff_mass_kg, geometry: {arm_radius_m, clamp_end_radius_m, lever_m}
            cases: [{name, load_case, formula, assumptions: [names in load_assumptions], applied: [LOAD], inertia: [LOAD],
              arms: [{azimuth_deg, tip_force_n, tip_moment_nm, root_shear_n, root_moment_nm, root_torsion_nm}],
              extra: {name: number}}]   the names in LOADS. Twist is about the arm axis pointing outwards.
              parachute_landing extra: for each approved air, a name with "speed" (m/s) and one with "stroke" (_m or _mm)

structure   inputs: exactly design/options.json, design/requirements.json, design/parts.json, model/rev5.py, model/structure.py
            samples: {seed, count, order, first, last}   first and last: the 13 values of samples 1 and count
            crosscheck: [{case, root_moment_nm, loads_json_nm}]   the names in SIZING_CASES
            runs: [{name, limit_g, limit_needs_owner, by_limit: [{limit_g, mass_kg}], gear, root, chute, mass_kg: {part: kg, total},
              budget_kg, within_budget, union_failures, utilisation: {name: {base, worst_allowed}}}]   the runs in SIZING_RUNS, in order
              gear, root, chute: the option taken from each list, with the sizes and failures given by Sizing.describe.
              utilisation: the names in SIZING_USES. stroke_needed_m is the worst one allowed, number allowed_failures + 1 from the top.
flight_sim  inputs: exactly design/options.json, design/requirements.json, design/parts.json, model/rev5.py, model/flight_sim.py
            run: {flights, seed, dtype, cpu_gpu_max_difference}
            validation: [{name, value, expected, tolerance, pass}]   names start as in expected_validation
            scenarios: [{name, index, flights, not_landed, metrics: {name: {p50, p99, p999, max}}}]   names in SCENARIOS;
              the two in LOWEST_COUNTS give {p50, "p0.1", min}
            replay: {scenario: {metric: [one value for each of the first replay_flights flights]}}
            proposed: {load assumption: {p50, p999, max, from: scenario}}   the names in PROPOSED; those in COVERED may be added

measured    not a file: made by --measure-cad from cad_file, so it cannot be stale. A normal run reports it as missing.

Read directly: design/options.json, design/airframe.json (service_assumptions), sim/hexa_x_rev5/hexa_x_rev5.params and sim/hexa_x_rev5/model.sdf.
Still to be added to design/parts.json:
parachute: {mass_kg, mass_tolerance_kg, descent_speed_m_s, at_mass_kg, at_density_kg_m3}, and
_materials: {name: {strengths_mpa: {kind: value}, confirmed, source}} for everything except the arm tubes.
Keys starting with an underscore are not bought parts.

CONSTANTS agreed in the search and load contracts only, not yet in a design file:
REAL_DRONE_RATIO       0.80 to 1.05  predicted / published flight time of real drones
REAL_DRONE_AVIONICS_W  50 W          avionics power of those drones
SUN_HEATING_C          20 C          added to the air temperature for a tube in direct sun
MADE_TOLERANCE         3%            of the mass of a made part, an assumption
JOINT_GAP_MM           0.1 mm        largest gap between joined faces
DISC_DEPTH_MM          40 mm         depth of the space kept for a propeller
FORWARD_DRAG           0.5           rearward drag / vertical load at each foot, 14 CFR 27.501
REACTION_SHARE         1%            restraint reactions / sum of the sizes of all loads on the stress model
HAND_EXACT, HAND       5%, 15%       stress model against hand calculation: for the arm moment, which statics alone decides, and for values
                                     where the hand calculation assumes stiff clamps, plates or a pinned leg
MESH_CHANGE            5%            coarse against finer mesh, for the most used stress and all above 30% of their allowable
"""
import ast
import collections
import copy
import functools
import graphlib
import hashlib
import heapq
import itertools
import json
import math
import random
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
OUT = "outputs/rev5/"
PARAMS = "sim/hexa_x_rev5/hexa_x_rev5.params"
SDF = "sim/hexa_x_rev5/model.sdf"
OPTIONS = "design/options.json"
AIRFRAME = "design/airframe.json"
FREECAD = Path("/Applications/FreeCAD.app/Contents/Resources")
UPSTREAM = {"propulsion": [], "arm": [], "cad": ["structure"], "mass": ["cad"], "flight": ["propulsion", "mass", "cad"],
            "arm_modes": ["arm", "mass", "cad"], "stress": ["cad", "loads"], "landing": ["mass"], "search": [], "loads": [],
            "structure": [], "flight_sim": []}
DESIGN_INPUTS = ["design/requirements.json", "design/parts.json"]  # for every file except these:
OWN_INPUTS = {"search": [OPTIONS, "design/requirements.json", "model/rev5.py", "model/search.py"],
              "loads": [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/loads.py"],
              "structure": [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/structure.py"],
              "flight_sim": [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/flight_sim.py"]}
MADE_TOLERANCE, JOINT_GAP_MM, DISC_DEPTH_MM = 0.03, 0.1, 40.0  # agreed in the CAD contract only
FORWARD_DRAG, REACTION_SHARE, HAND_EXACT, HAND, MESH_CHANGE = 0.5, 0.01, 0.05, 0.15, 0.05  # agreed in the stress contract only
NEAR_MM = 30.0  # parts farther apart than this are not measured against each other
LOAD_CASES = ("hover", "gust", "motor_failure", "hard_landing", "parachute_opening", "handling")
TUBE_STRENGTHS = ("axial_tensile", "axial_compressive", "hoop_tensile", "hoop_compressive", "shear")
ENERGY_USE = 0.8  # requirements.json states this only in the source text of hover_time_min
G = 9.80665
REPLAY_TOLERANCE = 2e-5  # parachute flights, simulator against this file; the simulator reads the peak at 1 ms steps
STEP_TOLERANCE = 0.005  # the change that specification allows when the time step is halved
ROLES = ("motor", "battery_pack", "arm_tube", "payload_mount", "landing_gear", "parachute")
NOT_ELECTRONICS = ("motor", "battery_pack", "arm_tube", "parachute", "harness")
TOOL_FREE = ("lock pin", "quarter-turn")  # held without a tool, sold without a strength grade
SETTLED = ("sourced", "decided")  # any other status of a load input keeps results PROVISIONAL
# Agreed in the search contract, but not yet in requirements.json or options.json. Listed in the docstring:
REAL_DRONE_RATIO = (0.80, 1.05)  # predicted / published flight time
REAL_DRONE_AVIONICS_W = 50.0
REAL_DRONES_MIN, REAL_AIRCRAFT_MIN = 6, 2
SUN_HEATING_C = 20.0  # allowance for direct sun on a tube
SEARCH_KEY = ("motor", "motor_count", "battery", "pack_count", "arm_tube")
SEARCH_VALUES = ("arm_radius_m", "hover_min", "other_mass_budget_kg", "failure_ratio", "pack_current_a", "hover_current_a",
                 "arm_hz", "rotor_hz")

LANDING = ("landing_speed_m_s", "landing_stroke_m", "absorber_efficiency")
LOADS = {  # name: (load_case, the load_assumptions its formula cannot do without)
    "hover": ("hover", ()), "gust": ("gust", ("gust_thrust_ratio",)), "full_thrust": ("gust", ()),
    "yaw_and_pitch": ("gust", ("gust_thrust_ratio", "pitch_rate_rad_s", "rotor_inertia_kg_m2", "centre_inertia_kg_m2")),
    "motor_failure": ("motor_failure", ()), "hard_landing_level": ("hard_landing", LANDING),
    "hard_landing_one_side": ("hard_landing", (*LANDING, "landing_side_load_fraction", "centre_inertia_kg_m2", "landing_one_side_share",
                                               "foot_half_length_m", "foot_half_width_m", "leg_height_m")),
    "parachute_opening": ("parachute_opening", ("parachute_opening_force_n",)),
    "parachute_landing": ("hard_landing", ("parachute_rated_speed_m_s", "parachute_rated_mass_kg",
                                           "parachute_deceleration_limit_g", "absorber_efficiency")),
    "handling_two_tips": ("handling", ("handling_lift_factor",)),
    "motor_failure_peak": ("motor_failure", ("motor_failure_thrust_ratio",))}
CAD_LOADS = {**LOADS, "yaw_and_pitch": ("gust", ("gust_thrust_ratio", "pitch_rate_rad_s", "rotor_inertia_kg_m2")),  # with basis "cad"
             "hard_landing_level": ("hard_landing", ("crush_strength_factor",)),
             "hard_landing_one_side": ("hard_landing", ("crush_strength_factor", "landing_side_load_fraction")),
             "hard_landing_forward": ("hard_landing", ("crush_strength_factor",)),
             "parachute_landing": ("hard_landing", ("crush_strength_factor",))}
LANDINGS = ("hard_landing_level", "hard_landing_one_side", "hard_landing_forward", "parachute_landing")


class Fault(Exception):
    """The design cannot be judged as good. Reported as FAILING."""


class NoEvidence(Exception):
    """The evidence file does not exist yet."""


# --- Reading ---

def finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is not a finite number")
    return value


def read_text(path):
    if not (ROOT / path).is_file():
        raise NoEvidence(path)
    return (ROOT / path).read_text()


def load(path):
    return json.loads(read_text(path), parse_float=finite, parse_constant=finite)


def input_faults(listed, needed, actual):
    """listed: hashes in the evidence. actual: hashes on disk, None if the file is gone."""
    faults = [f"does not list input {p}" for p in needed if p not in listed]
    if not any(p.endswith(".py") for p in listed):
        faults.append("does not list its generating script")
    for path, sha in listed.items():
        if "rev4" in path.lower():
            faults.append(f"uses Rev 4 file {path}")
        if actual[path] is None:
            faults.append(f"input {path} is missing")
        elif actual[path] != sha:
            faults.append(f"is stale: {path} has changed")
    return faults


def evidence(name, measure=False):
    """Return (data, faults about its inputs)."""
    if name == "measured":
        cad = load(f"{OUT}cad.json")
        sha = hashlib.sha256((ROOT / cad["cad_file"]).read_bytes()).hexdigest()
        if not measure:
            raise NoEvidence(f"direct measurement of {cad['cad_file']} {sha[:12]}, run with --measure-cad")
        return measure_cad(ROOT / cad["cad_file"], *disc_job(cad, load("design/parts.json")["motor"])), []
    data = load(f"{OUT}{name}.json")
    listed = data.get("inputs") or {}
    needed = OWN_INPUTS.get(name, DESIGN_INPUTS) + [f"{OUT}{n}.json" for n in UPSTREAM[name]]
    if name == "loads" and data.get("basis") == "cad":
        needed += [f"{OUT}{n}.json" for n in ("cad", "mass", "structure")]
    if name == "cad":
        needed += [data["cad_file"], AIRFRAME]
    actual = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() if (ROOT / p).is_file() else None for p in listed}
    return data, [f"{name}.json {f}" for f in input_faults(listed, needed, actual)]


# --- Physics ---

def air_density(altitude_m, temp_c):
    """Standard-atmosphere pressure at the altitude, real temperature. 1.184 kg/m3 at sea level and 25 C."""
    return 101325 * (1 - 0.0065 * altitude_m / 288.15) ** 5.25588 / (287.05287 * (temp_c + 273.15))


def hover_density(req):
    altitude, temp = re.search(r"_(\d+)m_(\d+)C$", req("hover_time_condition")).groups()
    return air_density(float(altitude), float(temp))


def approved_densities(req):
    """Coldest and hottest air at sea level and at the altitude limit, plus the hover-time condition."""
    top, cold = req("altitude_max_m"), req("temperature_min_c")
    return [air_density(0, cold), air_density(0, req("temperature_max_c")), air_density(top, cold),
            air_density(top, req("temperature_at_altitude_max_c")), hover_density(req)]


def interpolate(x, points):
    points = sorted(points)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    raise Fault(f"{x:.0f} g per motor is outside the table ({points[0][0]:.0f} to {points[-1][0]:.0f} g)")


def bench(motor):
    table = motor["bench_table"]
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def bench_density(motor):
    return air_density(0, motor["bench_temperature_c"])


def rotor(motor, thrust_n, density):
    """Electrical power (W) and rpm for a thrust. At one rpm, thrust and power both scale with air density.
    The added (0, 0) point overstates power and understates rpm below the table, which is the safe side."""
    ratio = density / bench_density(motor)
    grams = thrust_n / G * 1000 / ratio
    rows = bench(motor)
    power = interpolate(grams, [(0, 0)] + [(r["thrust_g"], r["current_a"] * motor["bench_voltage_v"]) for r in rows])
    return power * ratio, interpolate(grams, [(0, 0)] + [(r["thrust_g"], r["rpm"]) for r in rows])


def max_thrust_n(motor, density, voltage):
    """Power law through the two voltages tested. With one test, rpm is taken as proportional to voltage."""
    tops = [(motor["bench_voltage_v"], max(r["thrust_g"] for r in bench(motor)))]
    if motor.get("low_voltage_v"):
        tops.append((motor["low_voltage_v"], motor["low_voltage_max_thrust_g"]))
    return full_thrust_g(tops, voltage, 2) * G / 1000 * density / bench_density(motor)


def cross(a, b):
    return [a[k - 2] * b[k - 1] - a[k - 1] * b[k - 2] for k in range(3)]


def det3(a, b, c):
    return sum(a[i] * (b[i - 2] * c[i - 1] - b[i - 1] * c[i - 2]) for i in range(3))


def best_balanced_thrusts(motors, cg_mm, failed, limit, may_yaw=False):
    """Thrusts from 0 to limit that give the most lift with zero roll, pitch and yaw moment about the centre
    of gravity. The best point of a linear problem has all but three motors at 0 or limit, so try them all.
    may_yaw: the drone may spin slowly, so an unlimited yaw moment takes the place of one of the three.
    ponytail: thrust is taken as vertical; tilted motors need their direction added to the CAD evidence."""
    columns = {i: ((m["position_mm"][0] - cg_mm[0]) / 1000, (m["position_mm"][1] - cg_mm[1]) / 1000, m["spin"])
               for i, m in enumerate(motors) if i != failed}
    best = [0.0] * len(motors)
    for free in itertools.combinations(columns, 2 if may_yaw else 3):
        fixed = [i for i in columns if i not in free]
        a, b, c = [columns[i] for i in free] + [(0, 0, 1)] * may_yaw
        d = det3(a, b, c)
        if abs(d) < 1e-9:
            continue
        for values in itertools.product((0.0, limit), repeat=len(fixed)):
            r = [-sum(columns[i][k] * v for i, v in zip(fixed, values)) for k in range(3)]
            solved = (det3(r, b, c) / d, det3(a, r, c) / d, det3(a, b, r) / d)[:len(free)]
            if all(-1e-9 * limit <= t <= limit * (1 + 1e-9) for t in solved):
                thrusts = [0.0] * len(motors)
                for i, t in zip([*free, *fixed], [*solved, *values]):
                    thrusts[i] = min(max(t, 0.0), limit)
                best = max(best, thrusts, key=sum)
    return best


def worst_mass(items):
    if not items:
        raise Fault("mass list is empty")
    return sum(i["qty"] * (i["unit_mass_kg"] + i["tolerance_kg"]) for i in items)


def centre_of_mass(items):
    total = sum(i["qty"] * i["unit_mass_kg"] for i in items)
    return [sum(i["qty"] * i["unit_mass_kg"] * i["position_mm"][k] for i in items) / total for k in range(3)]


def mass_properties(items):
    """(total kg, centre of mass mm, [Ixx, Iyy, Izz] kg m2 about it) from every piece: own inertia plus mass x distance squared."""
    pieces = [(i["unit_mass_kg"], at, i["own_inertia_kg_m2"]) for i in items for at in i["positions_mm"]]
    total = sum(kg for kg, _, _ in pieces)
    centre = [sum(kg * at[k] for kg, at, _ in pieces) / total for k in range(3)]
    far = [(kg, [(a - c) / 1000 for a, c in zip(at, centre)], own) for kg, at, own in pieces]
    return total, centre, [sum(own[k] + kg * (norm(v) ** 2 - v[k] ** 2) for kg, v, own in far) for k in range(3)]


def material_densities(materials, options):
    """{material: [kg/m3 given for it in parts.json or options.json]}"""
    out = {k: [v["density_kg_m3"]] if "density_kg_m3" in v else [] for k, v in materials.items() if isinstance(v, dict)}
    for p in options["structure_data"]["plates"].values():
        out.setdefault(p["material"], []).extend(
            [p["density_kg_m3"]] if "density_kg_m3" in p else [1000 * kg / t for kg, t in zip(p["mass_kg_m2"], p["thickness_mm"])])
    for k, found in out.items():
        if k.startswith("steel"):
            found.append(options["structure_search"]["steel_density_kg_m3"])
    return out


def box_gap(a, b):
    """The least distance two shapes can have, from their boxes [[min], [max]]."""
    return norm([max(0.0, a[0][k] - b[1][k], b[0][k] - a[1][k]) for k in range(3)])


def disc_gap(centre, radius, depth, box):
    """The least distance from a level propeller disc to anything inside a box."""
    flat = norm([max(0.0, box[0][k] - centre[k], centre[k] - box[1][k]) for k in (0, 1)])
    return math.hypot(max(0.0, flat - radius), max(0.0, box[0][2] - centre[2] - depth / 2, centre[2] - depth / 2 - box[1][2]))


def disc_job(cad, motor):
    """(propeller discs, parts that belong to a motor) for measure_cad."""
    return [{"centre_mm": m["position_mm"], "radius_mm": 500 * motor["propeller_diameter_m"], "depth_mm": DISC_DEPTH_MM} for m in cad["motors"]], \
        [p["name"] for p in cad["parts"] if p["role"] == "motor"]


def service_minutes(screws, plugs, straps, seconds):
    """Everything is undone once and done up once. A strap is taken to need as long as a plug."""
    return (screws * 2 * seconds["seconds_per_screw"] + (plugs + straps) * 2 * seconds["seconds_per_plug"]) / 60


def supplier_mass_tolerance(p, unit_kg):
    """kg on one part of unit_kg, or None if parts.json gives no tolerance."""
    if p.get("mass_tolerance_kg") is not None:
        return p["mass_tolerance_kg"]
    return None if p.get("mass_tolerance_fraction") is None else p["mass_tolerance_fraction"] * unit_kg


def hover_table(motor, voltage):
    """(volts, rows) of the test table nearest the battery's nominal voltage."""
    table = min(motor["tables"], key=lambda t: (abs(t["voltage_v"] - voltage), t["voltage_v"]))
    return table["voltage_v"], [dict(zip(motor["table_columns"], r, strict=True)) for r in table["rows"]]


def table_point(volts, rows, grams):
    """Power (W) and rpm at a bench thrust, or None above the table. Below it, rpm follows the square root
    of thrust and power follows thrust^1.5."""
    first, share = rows[0], min(1, grams / rows[0]["thrust_g"])
    if grams > rows[-1]["thrust_g"]:
        return None
    grams = max(grams, first["thrust_g"])
    amps, rpm = (interpolate(grams, [(r["thrust_g"], r[k]) for r in rows]) for k in ("current_a", "rpm"))
    return volts * amps * share ** 1.5, rpm * share ** 0.5


def table_tops(motor):
    """[(voltage, greatest thrust in g)] of the test tables of a motor in options.json."""
    return [(t["voltage_v"], max(r[motor["table_columns"].index("thrust_g")] for r in t["rows"])) for t in motor["tables"]]


def full_thrust_g(tops, voltage, exponent_if_one_table):
    """Greatest bench thrust at a voltage. Two tests give the power law; never above a test when going past it."""
    (low_v, low_g), (high_v, high_g) = min(tops), max(tops)
    exponent = math.log(high_g / low_g) / math.log(high_v / low_v) if high_v > low_v else exponent_if_one_table
    return min(low_g * (voltage / low_v) ** exponent, low_g if voltage < low_v else high_g)


def tip_gap_radius(diameter_m, count, gap_fraction):
    return diameter_m * (1 + gap_fraction) / (2 * math.sin(math.pi / count))


def clamped_arm(tube, motor_kg, free_m):
    """(Hz, kg moving at the tip) of an arm in a rigid clamp: the motor unit plus 33/140 of the free tube."""
    inertia = math.pi / 64 * (tube["outside_diameter_mm"] ** 4 - tube["inside_diameter_mm"] ** 4) * 1e-12
    tip_kg = motor_kg + 33 / 140 * tube["mass_kg_per_m"] * free_m
    return math.sqrt(3 * tube["axial_modulus_mpa"] * 1e6 * inertia / free_m ** 3 / tip_kg) / (2 * math.pi), tip_kg


def free_modes(clamped_hz, tip_kg, hub_kg, roll_inertia, pitch_inertia, motors_m):
    """Vertical modes in free flight, {name: Hz}: a rigid hub that can heave, roll and pitch, with equal masses on
    equal springs. Eliminating the tips gives frequency^2 = clamped^2 x (1 + tip mass x sum(lever^2) / hub inertia).
    ponytail: motors must be symmetric about the centre and the hub rigid; otherwise solve the full matrix."""
    spread = {"arms": 0, "heave": len(motors_m) / hub_kg, "roll": sum(y * y for _, y in motors_m) / roll_inertia,
              "pitch": sum(x * x for x, _ in motors_m) / pitch_inertia}
    return {name: clamped_hz * math.sqrt(1 + tip_kg * s) for name, s in spread.items()}


def induced_power_w(thrust_n, density, diameter_m):
    """The least power that can hold a thrust, from momentum theory."""
    return thrust_n ** 1.5 / math.sqrt(2 * density * math.pi / 4 * diameter_m ** 2)


def real_drone_minutes(options, loss):
    """{name: predicted flight time}, using the median efficiency of our motors at the drone's disc loading."""
    volts, out = statistics.median(b["nominal_voltage_v"] for b in options["batteries"].values()), {}
    for drone in options["real_drones"]:
        each_g, found = drone["flown_mass_kg"] * 1000 / drone["rotors"], []
        for m in options["motors"].values():
            grams = each_g * (m["propeller_diameter_m"] / drone["propeller_diameter_m"]) ** 2
            table_v, rows = hover_table(m, volts)
            if rows[0]["thrust_g"] <= grams <= rows[-1]["thrust_g"]:
                ideal = induced_power_w(grams / 1000 * G, bench_density(m), m["propeller_diameter_m"])
                found.append(ideal / table_point(table_v, rows, grams)[0])
        if not found:
            raise Fault(f"no motor table covers the disc loading of {drone['name']}")
        ideal = drone["rotors"] * induced_power_w(each_g / 1000 * G, drone["air_density_kg_m3"], drone["propeller_diameter_m"])
        watts = ideal / statistics.median(found) * loss + REAL_DRONE_AVIONICS_W
        out[drone["name"]] = 60 * drone["battery_wh"] * drone["energy_used_fraction"] / watts
    return out


def expected_designs(options, req, mass_kg):
    """{(motor, motor_count, battery, pack_count, arm_tube): every value and reason the search must report}."""
    a = {k: v["value"] for k, v in options["assumptions"].items()}
    airs, rho_hover = approved_densities(req), hover_density(req)
    rho_top = air_density(req("altitude_max_m"), req("temperature_at_altitude_max_c"))
    loss, hot = 1 + req("hover_loss_allowance_pct") / 100, req("temperature_max_c")
    fixed_w = a["avionics_power_w"] + req("payload_power_in_hover_time_w")
    payload_kg, end_v, out = req("payload_mass_max_kg"), a["end_of_flight_voltage_v"], {}

    def worst(part, kind, unit_kg, tolerance):
        return unit_kg + (a["unknown_mass_tolerance_fraction"][kind] * unit_kg if tolerance is None else tolerance)

    def highest(values):
        return None if None in values else max(values)

    # A central centre of gravity makes the balanced shares the same for every ring size, so use a 1 m ring.
    balance, may_yaw = {}, req("motor_failure_may_yaw", False)
    for n in a["motor_counts"]:
        ring = [{"position_mm": [1000 * math.cos(2 * math.pi * k / n), 1000 * math.sin(2 * math.pi * k / n)],
                 "spin": 1 if k % 2 else -1} for k in range(n)]
        balance[n] = min((best_balanced_thrusts(ring, [0, 0], k, 1.0, may_yaw) for k in range(n)), key=sum)
    for (mk, m), n in itertools.product(options["motors"].items(), a["motor_counts"]):
        radius = tip_gap_radius(m["propeller_diameter_m"], n, a["tip_gap_min_fraction_of_diameter"])
        balanced = balance[n]
        bench_rho, each_g = bench_density(m), mass_kg * 1000 / n
        full_g = full_thrust_g(table_tops(m), end_v, a["thrust_voltage_exponent_if_one_table"])
        failure = sum(balanced) * full_g * rho_top / bench_rho / (mass_kg * 1000)
        flight = {}
        for volts in {b["nominal_voltage_v"] for b in options["batteries"].values()}:
            table = hover_table(m, volts)

            def watts(thrusts_g, rho):
                points = [table_point(*table, g * bench_rho / rho) for g in thrusts_g]
                return None if None in points else sum(p[0] for p in points) * rho / bench_rho * loss + fixed_w

            hover = {rho: watts([each_g] * n, rho) for rho in [*airs, rho_hover]}
            failed = [watts([t * mass_kg * 1000 / sum(balanced) for t in balanced], rho) for rho in airs]
            turns = [table_point(*table, kg * 1000 / n * bench_rho / rho) for rho in airs
                     for kg in ((mass_kg - payload_kg) * a["gust_thrust_ratio"][0], mass_kg * a["gust_thrust_ratio"][1])]
            hz = None if None in turns else [min(p[1] for p in turns) / 60, max(p[1] for p in turns) / 60]
            flight[volts] = hover[rho_hover], highest(list(hover.values())), highest(failed), hz

        for (bk, b), packs, (tk, t) in itertools.product(options["batteries"].items(), a["pack_counts"], options["arm_tubes"].items()):
            hover_w, most_hover_w, most_failed_w, hz = flight[b["nominal_voltage_v"]]
            most_w = highest([most_hover_w, most_failed_w])
            minutes = hover_w and 60 * a["usable_energy_fraction"] * b["capacity_ah"] * b["nominal_voltage_v"] * packs / hover_w
            amps = most_w and most_w / end_v / packs
            length, free = radius - a["arm_root_radius_m"], radius - a["arm_clamp_end_radius_m"]
            tube_kg = t["mass_kg_per_m"] * length
            budget = mass_kg - payload_kg - n * worst(m, "motor", m["mass_kg"], m["mass_tolerance_kg"]) \
                - packs * worst(b, "battery", b["mass_kg"], b["mass_tolerance_kg"]) \
                - n * worst(t, "arm_tube", tube_kg, t.get("mass_tolerance_kg"))
            hover_a, motor_a = most_hover_w and (most_hover_w - fixed_w) / n / end_v, m["continuous_current_a"]
            claim, rating = b["continuous_current_highest_claim_a"], b["continuous_current_a"]
            rejected = {
                "tube does not fit motor clamp": t["outside_diameter_mm"] != m["tube_mount_mm"],
                "motor too hot": m["ambient_c"][1] < hot,
                "tube too hot": t["temperature_max_c"] is None or t["temperature_max_c"] < hot + SUN_HEATING_C,
                "motor above rating": each_g > max(m["rated_thrust_g"]) or most_hover_w is None or hz is None,
                "battery current": amps is not None and amps > claim,
                "motor failure": failure < req("motor_failure_lift_ratio_min") or most_failed_w is None,
                "hover time": minutes is not None and minutes < req("hover_time_min"),
                "motor current": None not in (hover_a, motor_a) and hover_a > motor_a,
                "no mass left": budget < a["other_mass_min_kg"]}
            confirm = {"motor current rating": motor_a is None, "battery current rating": amps is not None and amps <= claim and (rating is None or amps > rating),
                       "battery data": b["confirmed"] is not True, "tube data": t["confirmed"] is not True}
            out[mk, n, bk, packs, tk] = {
                "arm_radius_m": radius, "hover_min": minutes, "other_mass_budget_kg": budget, "failure_ratio": failure,
                "pack_current_a": amps, "hover_current_a": hover_a, "arm_hz": clamped_arm(t, m["mass_kg"], free)[0], "rotor_hz": hz,
                "rejected": [k for k, bad in rejected.items() if bad], "needs_confirmation": [k for k, bad in confirm.items() if bad]}
    return out


def torque_and_speed(motor, thrust_n, density):
    """Propeller torque (Nm) and speed (rad/s). Below the table, torque follows thrust and speed its square root."""
    ratio, rows = density / bench_density(motor), bench(motor)
    grams = thrust_n / G * 1000 / ratio
    share, grams = min(1, grams / rows[0]["thrust_g"]), max(grams, rows[0]["thrust_g"])
    torque, rpm = (interpolate(grams, [(r["thrust_g"], r[k]) for r in rows]) for k in ("torque_nm", "rpm"))
    return torque * share * ratio, rpm * share ** 0.5 * math.pi / 30


def arm_tips(count, radius_m):
    return [(radius_m * math.cos(math.pi * (2 * k + 1) / count), radius_m * math.sin(math.pi * (2 * k + 1) / count), 0) for k in range(count)]


def expected_loads(mass_kg, motor, radius_m, req, use):
    """{case: [every allowed set of outside loads]}, a load being (force N, moment Nm, position m). The sets differ only in
    which motor fails, which tips are held, or which way the drone turns. use(name) gives a load assumption."""
    weight, n, none, middle = mass_kg * G, motor["count"], (0, 0, 0), [(0, 0, 0)]
    tips, half, peak = arm_tips(n, radius_m), n // 2, use("motor_failure_thrust_ratio") * weight / n
    foot_x, foot_y, foot_z, share = use("foot_half_length_m"), use("foot_half_width_m"), -use("leg_height_m"), use("landing_one_side_share")

    def up(forces, places=tips, moments=itertools.repeat(none)):
        return [((0, 0, f), m, at) for f, m, at in zip(forces, moments, places)]

    gust, handling, net = use("gust_thrust_ratio"), use("handling_lift_factor"), use("parachute_deceleration_limit_g")
    full = max_thrust_n(motor, air_density(0, req("temperature_min_c")), motor["bench_voltage_v"])
    landing = weight * (1 + use("landing_speed_m_s") ** 2 / (2 * use("landing_stroke_m") * use("absorber_efficiency") * G))
    side = landing * use("landing_side_load_fraction")

    def turning(spin, pitch):  # every other rotor speeds up; torque and gyroscopic moment follow each rotor's spin
        shares, spins = [gust, 2 - gust] * half, [spin, -spin] * half
        worst = [[max(v) for v in zip(*(torque_and_speed(motor, s * weight / n, rho) for rho in approved_densities(req)))] for s in shares]
        gyro = pitch * use("rotor_inertia_kg_m2") * use("pitch_rate_rad_s")
        return up([s * weight / n for s in shares], moments=[(way * gyro * speed, 0, way * q) for way, (q, speed) in zip(spins, worst)])

    def one_side(way):  # the two feet of one side carry their share, and sideways load in proportion
        return [((0, way * side * part / 2, landing * part / 2), none, (x, way * row * foot_y, foot_z))
                for row, part in ((1, share), (-1, 1 - share)) for x in (-foot_x, foot_x)]

    return {
        "hover": [up([weight / n] * n)], "gust": [up([gust * weight / n] * n)], "full_thrust": [up([full] * n)],
        "yaw_and_pitch": [turning(*way) for way in itertools.product((1, -1), repeat=2)],
        "motor_failure": [up([0 if k % half == p else weight / (n - 2) for k in range(n)]) for p in range(half)],
        "hard_landing_level": [up([landing], middle)],
        "hard_landing_one_side": [one_side(1), one_side(-1)],
        "parachute_opening": [up([use("parachute_opening_force_n")], middle)], "parachute_landing": [up([(net + 1) * weight], middle)],
        "handling_two_tips": [up([handling * weight / 2 if k % half == p else 0 for k in range(n)]) for p in range(half)],
        "motor_failure_peak": [up([0 if k % half == p else peak for k in range(n)]) for p in range(half)]}


def tip_loads(loads, mass_kg, motor_kg, tube_kg, root_m, radius_m, count, centre_inertia, height_m):
    """[(force, moment)] at each arm tip, with the motor unit's weight and inertia, for a free rigid drone.
    ponytail: products of inertia are zero for a symmetric ring, and spin-up from rest is slow enough to ignore w x Iw."""
    tips = arm_tips(count, radius_m)
    # Two points at +/- half length / sqrt(3) from its middle turn exactly like a uniform tube.
    offset = (radius_m - root_m) / 2 / math.sqrt(3)
    points = [(motor_kg, t) for t in tips]
    points += [(tube_kg / 2, [v / radius_m * ((radius_m + root_m) / 2 + way * offset) for v in t]) for t in tips for way in (1, -1)]
    points.append((mass_kg - sum(kg for kg, _ in points), (0, 0, height_m)))
    cg = [0, 0, points[-1][0] * height_m / mass_kg]

    def lever(at):
        return [v - c for v, c in zip(at, cg)]

    inertia = [centre_inertia + sum(kg * (norm(lever(at)) ** 2 - lever(at)[k] ** 2) for kg, at in points) for k in range(3)]
    rise = [sum(f[k] for f, _, _ in loads) / mass_kg for k in range(3)]
    turn = [sum(cross(lever(at), f)[k] + m[k] for f, m, at in loads) / inertia[k] for k in range(3)]
    return [([sum(f[k] for f, _, at in loads if at == t) - motor_kg * (rise[k] + cross(turn, lever(t))[k]) for k in range(3)],
             [sum(m[k] for _, m, at in loads if at == t) for k in range(3)]) for t in tips]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cad_body(items):
    """The drone as weighed in the CAD, every mass scaled to the worst-case total. Metres and kg."""
    total, centre, inertia = mass_properties(items)
    k, by_part = worst_mass(items) / total, {i["part"]: i for i in items if i["part"]}
    motor, tube = by_part["motor"], by_part["arm_tube"]
    return SimpleNamespace(kg=k * total, cg=[v / 1000 for v in centre], inertia=[k * v for v in inertia], motor_kg=k * motor["unit_mass_kg"], motor_own=[k * v for v in motor["own_inertia_kg_m2"]],
                           motors=[[v / 1000 for v in at] for at in motor["positions_mm"]], tube_kg_per_m=k * tube["unit_mass_kg"] / tube["length_m"],
                           tube_end=norm(tube["positions_mm"][0]) / 1000 + tube["length_m"] / 2)


def arm_section(loads, body, azimuth_deg, radius, with_tube):
    """(force, moment) that the part of an arm outside a radius puts on the part inside it, for a free rigid drone. Moments are about
    the arm axis at that radius. with_tube: count the mass of the tube too; loads.json leaves it out, a stress model does not.
    ponytail: products of inertia are ignored, as mass.json gives none."""
    way = [math.cos(math.radians(azimuth_deg)), math.sin(math.radians(azimuth_deg)), 0]
    rise = [sum(f[k] for f, _, _ in loads) / body.kg for k in range(3)]
    levers = [[v - c for v, c in zip(at, body.cg)] for _, _, at in loads]
    turn = [sum(cross(r, f)[k] + m[k] for r, (f, m, _) in zip(levers, loads)) / body.inertia[k] for k in range(3)]

    def held_back(kg, at, own=(0, 0, 0)):
        return [-kg * (a + b) for a, b in zip(rise, cross(turn, [v - c for v, c in zip(at, body.cg)]))], [-i * w for i, w in zip(own, turn)], at

    out = [(f, m, at) for f, m, at in loads if dot(at, way) > radius and abs(at[1] * way[0] - at[0] * way[1]) < 0.05]
    out.append(held_back(body.motor_kg, max(body.motors, key=lambda at: dot(at, way)), body.motor_own))
    if with_tube:  # two points move exactly like a uniform rod
        middle, offset = (body.tube_end + radius) / 2, (body.tube_end - radius) / 2 / math.sqrt(3)
        out += [held_back(body.tube_kg_per_m * (body.tube_end - radius) / 2, [r * v for v in way]) for r in (middle - offset, middle + offset)]
    moments = [[a + b for a, b in zip(cross([v - radius * w for v, w in zip(at, way)], f), m)] for f, m, at in out]
    return [sum(f[k] for f, _, _ in out) for k in range(3)], [sum(m[k] for m in moments) for k in range(3)]


def leg_statics(gear, options, tube_mm):
    """A crushable leg: the least and largest axial force at which it crushes, the ends of its axis at the hub and foot (m), and its slope."""
    q, strength = options["structure_search"], options["structure_data"]["crushable_absorbers"][gear["core_grade"]][0]
    x, y, top = q["gear"]["leg_node_x_m"], q["gear"]["leg_node_y_m"], (tube_mm / 2 + q["clamp"]["crown_mm"]) / 1000
    across, down = gear["foot_half_width_m"] - y, gear["height_m"] - top
    length = math.hypot(across, down)
    weak, strong = (strength * math.pi / 4 * gear["core_diameter_mm"] ** 2 * v for v in q["sampled"]["crush_strength_factor"]["range"])
    return SimpleNamespace(weak_n=weak, limit_n=strong, node=(x, y, top), foot=(x, gear["foot_half_width_m"], -gear["height_m"]),
                           cos=down / length, sin=across / length, room_m=gear["stroke_m"] * down / length)


def line_loads(lugs, riser, force_n):
    """The upward opening force shared by three straight lines that meet at the riser."""
    ways = [[(r - v) / math.dist(riser, lug) for r, v in zip(riser, lug)] for lug in lugs]
    a, b, c = ways
    whole, up = det3(a, b, c), (0, 0, force_n)
    pulls = det3(up, b, c) / whole, det3(a, up, c) / whole, det3(a, b, up) / whole
    return [([pull * v for v in way], (0, 0, 0), tuple(lug)) for pull, way, lug in zip(pulls, ways, lugs)]


def cad_loads(body, motor, radius_m, req, use, leg, lugs, riser):
    """expected_loads for the drone as drawn: landing forces are what the legs pass while they crush."""
    x, y, z = leg.foot
    none, side = (0, 0, 0), use("landing_side_load_fraction")
    feet, each = [(a * x, b * y, z) for a in (1, -1) for b in (1, -1)], leg.limit_n / leg.cos
    tilted = leg.limit_n / (leg.cos - side * leg.sin)
    level = [((0, 0, each), none, at) for at in feet]
    return {**expected_loads(body.kg, motor, radius_m, req, use), "hard_landing_level": [level], "parachute_landing": [level],
            "hard_landing_one_side": [[((0, way * side * tilted, tilted), none, at) for at in feet if at[1] * way > 0] for way in (1, -1)],
            "hard_landing_forward": [[((-FORWARD_DRAG * each, 0, each), none, at) for at in feet]],
            "parachute_opening": [line_loads(lugs, riser, use("parachute_opening_force_n"))]}


def brace_range(leg, foot_n, pins, upper_z, lower_z):
    """(least, most) force in a brace, all in the plane of the leg, m and N. Least: the leg is hinged at the lower hub plate. Most: it is one
    beam over both plates and the brace, all rigid. The real plates and brace give a little, so the truth lies between."""
    def on_leg(z):
        return leg.node[1] + (leg.node[2] - z) * leg.sin / leg.cos, z
    (ay, az), (by, bz), (fy, fz), ((py, pz), (qy, qz)) = on_leg(upper_z), on_leg(lower_z), leg.foot[1:], pins
    turning = abs((fy - by) * foot_n[1] - (fz - bz) * foot_n[0])
    distance = abs((qy - py) * (bz - pz) - (qz - pz) * (by - py)) / math.hypot(qy - py, qz - pz)
    inner, over = math.hypot(ay - by, az - bz), (qy - by) * leg.sin - (qz - bz) * leg.cos  # along the leg, from the lower plate to the pin
    past = math.hypot(fy - by, fz - bz) - over
    least = turning / distance
    return least, least * (1 + past / over * (1 + over / (2 * (inner + over)))) / (1 + past / over)


def combined_index(state, limits, factor):
    """(axial/X)^2 + (hoop/Y)^2 + (shear/S)^2 with the safety factor, and the strengths it lacks for a stress that is there."""
    kinds = [f"{way}_{'tensile' if s >= 0 else 'compressive'}" for way, s in zip(("axial", "hoop"), state)] + ["shear"]
    return sum((factor * s / limits[k]) ** 2 for k, s in zip(kinds, state) if limits.get(k)), \
        [k for k, s in zip(kinds, state) if abs(s) > 1e-6 and not limits.get(k)]


def allowables(name, parts, options):
    """({kind: MPa}, [what is missing or assumed]) of a material, from the design files. Carbon has no yield."""
    q, plates = options["structure_search"], [p for p in options["structure_data"]["plates"].values() if p["material"] == name]
    if name == "arm_tube":
        return {k: parts["arm_tube"].get(f"{k}_strength_mpa") for k in TUBE_STRENGTHS}, []
    limits = dict(parts.get("_materials", {}).get(name, {}).get("strengths_mpa", {}))
    if not limits:
        return {}, [f"{name} (no strength data)"]
    if "yield" in limits:
        return {k: v * (q["aluminium_hot_factor"] if name.startswith("al") else 1) for k, v in limits.items()}, []
    if plates:
        for way in ("tensile", "compressive"):
            limits[f"axial_{way}"] *= q["unnotched_open_hole_factor"][name]
            limits[f"hoop_{way}"] = limits[f"axial_{way}"]  # the other direction in the plate, taken as equally strong
        limits["bearing"] = q["carbon_bearing_mpa"]
        return limits, [f"{name} bearing strength (assumed)", f"{name} strength across (taken as along)"] + \
            [f"{name} modulus (assumed)"] * all(p.get("modulus_mpa") is None for p in plates)
    spare = {"axial_tensile": "axial", "axial_compressive": "axial", "shear": "shear"}
    gone = [k for k in TUBE_STRENGTHS if k not in limits]
    limits.update({k: q["tube_strength_if_missing_mpa"][spare[k]] for k in gone if k in spare})
    return limits, [f"{name} {k} strength ({'assumed' if k in spare else 'missing'})" for k in gone]


def parachute_descent(mass_kg, densities, use):
    """[(density, descent speed m/s, landing stroke m)]"""
    out = []
    for rho in densities:
        speed = use("parachute_rated_speed_m_s") * math.sqrt(mass_kg / use("parachute_rated_mass_kg") * air_density(0, 15) / rho)
        out.append((rho, speed, speed ** 2 / (2 * use("parachute_deceleration_limit_g") * G * use("absorber_efficiency"))))
    return out


def norm(v):
    return math.sqrt(sum(x * x for x in v))


# --- Measuring the CAD file itself, in FreeCAD's python ---

def measure(job):
    """Runs inside FreeCAD's python. Measures the solids in a CAD file and nothing else: no names, labels or reports are trusted."""
    import FreeCAD
    import Part
    doc, near, touch, pieces, parts = FreeCAD.openDocument(job["path"], True), job["near_mm"], job["touch_mm"], [], []

    def box(s):
        b = s.BoundBox
        return [b.XMin, b.YMin, b.ZMin], [b.XMax, b.YMax, b.ZMax]

    def far(a, b, reach):
        return any(a[0][k] > b[1][k] + reach or b[0][k] > a[1][k] + reach for k in range(3))

    def cylinder(face):
        """(axis point, direction, radius, from, to along the axis, True for a hole)"""
        s = face.Surface
        c, d = s.Center, s.Axis
        u0, u1, v0, v1 = face.ParameterRange
        u, v = (u0 + u1) / 2, (v0 + v1) / 2
        p = s.value(u, v) - c
        ends = sorted((s.value(u, w) - c).dot(d) for w in (v0, v1))
        return c, d, s.Radius, *ends, face.normalAt(u, v).dot(p - d * p.dot(d)) < 0

    def coaxial(p, q):
        across = q[0] - p[0]
        return p[1].cross(q[1]).Length < 1e-3 and (across - p[1] * across.dot(p[1])).Length < 0.1

    def along(p, q):
        """(from, to) of cylinder q along the axis of cylinder p."""
        way, base = p[1].dot(q[1]), (q[0] - p[0]).dot(p[1])
        return sorted((base + way * q[3], base + way * q[4]))

    def sampled(fa, p, fb, q, n=60):
        """Shared area of two coaxial cylinder faces of slightly different radius. The grid covers only the length they share: a grid over
        the whole of a long tube steps past a narrow clamp."""
        if fa.ParameterRange[1] - fa.ParameterRange[0] > fb.ParameterRange[1] - fb.ParameterRange[0]:
            fa, p, fb, q = fb, q, fa, p
        lo, hi = along(p, q)
        lo, hi, (u0, u1) = max(lo, p[3]), min(hi, p[4]), fa.ParameterRange[:2]
        hit = 0
        for i in range(n if hi > lo else 0):
            for j in range(n):
                u, v = u0 + (u1 - u0) * (i + 0.5) / n, lo + (hi - lo) * (j + 0.5) / n
                if fa.isPartOfDomain(u, v):
                    x = fa.valueAt(u, v)
                    k, t = fb.Surface.parameter(x)
                    hit += (fb.Surface.value(k, t) - x).Length <= touch + 1e-6 and any(fb.isPartOfDomain(k + turn, t) for turn in (0, 2 * math.pi, -2 * math.pi))
        return p[2] * (u1 - u0) * (hi - lo) * hit / n ** 2

    def contact(a, b):
        area = 0.0
        for fa, ba in a["faces"]:
            if far(ba, b["box"], touch):
                continue
            for fb, bb in b["faces"]:
                kinds = fa.Surface.TypeId, fb.Surface.TypeId
                if far(ba, bb, touch) or kinds[0] != kinds[1]:
                    continue
                if kinds[0] == "Part::GeomPlane":
                    n = fa.normalAt(0, 0)
                    shift = (fa.Surface.Position - fb.Surface.Position).dot(n)
                    if n.dot(fb.normalAt(0, 0)) < -0.999999 and abs(shift) <= touch + 1e-6:
                        area += fa.common(fb.translated(n * shift)).Area
                elif kinds[0] == "Part::GeomCylinder":
                    p, q = cylinder(fa), cylinder(fb)
                    if p[5] != q[5] and coaxial(p, q) and abs(p[2] - q[2]) <= touch + 1e-6:
                        area += fa.common(fb).Area or sampled(fa, p, fb, q)  # exact when both lie on one cylinder
        return area

    def same_hole(p, q):
        """Two faces of one hole, such as two half cylinders. Holes at opposite ends of a part can share an axis and are two."""
        lo, hi = along(p, q)
        return coaxial(p, q) and abs(p[2] - q[2]) < 1e-6 and max(p[3], lo) <= min(p[4], hi) + touch

    def shared_holes(a, b):
        """[radius in a, radius in b] for each pair of holes on one axis that meet at the joint."""
        found = []
        for p in a["holes"]:
            for q in b["holes"]:
                if coaxial(p, q):
                    lo, hi = along(p, q)
                    if max(p[3] - hi, lo - p[4]) <= touch + 1e-6 and not any(same_hole(p, f) and same_hole(q, g) for f, g in found):
                        found.append((p, q))
        return [[p[2], q[2]] for p, q in found]

    for o in doc.Objects:
        s = getattr(o, "Shape", None)
        if s is None or s.isNull() or not s.Solids or o.isDerivedFrom("App::GeoFeatureGroupExtension") or getattr(o, "Group", None) or o.TypeId == "App::Part":
            continue
        s = s.copy()
        s.Placement = o.getGlobalPlacement()
        solids = s.Solids
        first = len(pieces)
        for n, solid in enumerate(solids):
            faces = [(f, box(f)) for f in solid.Faces]
            holes = [h for f, _ in faces if f.Surface.TypeId == "Part::GeomCylinder" and (h := cylinder(f))[5]]
            pieces.append({"part": len(parts), "solid": solid, "box": box(solid), "faces": faces, "holes": holes})
        volume = sum(x.Volume for x in solids)
        axes = []
        for p in pieces[first:]:
            for h in p["holes"]:
                if not any(same_hole(h, k) for k in axes):
                    axes.append(h)
        parts.append({"name": o.Name, "label": o.Label, "solids": len(solids), "valid": s.isValid(), "volume_mm3": volume, "area_mm2": sum(x.Area for x in solids),
                      "centre_mm": [sum(x.Volume * x.CenterOfMass[k] for x in solids) / volume for k in range(3)], "box_mm": list(box(s)),
                      "hole_radii_mm": [h[2] for h in axes]})
    pairs, (share, shares) = [], job.get("share", (0, 1))
    close_by = [(i, j) for i in range(len(pieces)) for j in range(i + 1, len(pieces)) if not far(pieces[i]["box"], pieces[j]["box"], near)]
    for i, j in close_by[share::shares]:
        a, b = pieces[i], pieces[j]
        gap = a["solid"].distToShape(b["solid"])[0]
        if gap > near:
            continue
        close = gap <= touch + 1e-6
        pairs.append({"a": i, "b": j, "gap_mm": gap, "overlap_mm3": a["solid"].common(b["solid"]).Volume if gap < 1e-6 else 0.0,
                      "contact_mm2": contact(a, b) if close else 0.0, "holes": shared_holes(a, b) if close else []})
    discs = []
    for d in job["discs"][share::shares]:
        x, y, z = d["centre_mm"]
        disc = Part.makeCylinder(d["radius_mm"], d["depth_mm"], FreeCAD.Vector(x, y, z - d["depth_mm"] / 2))
        best = None
        for least, k in sorted((box_gap(box(disc), p["box"]), k) for k, p in enumerate(pieces)):
            part = parts[pieces[k]["part"]]
            if best and least > best[0]:
                break  # the boxes of all the others are farther away than this
            if not {part["label"], part["name"]} & set(job["skip"]):
                found = disc.distToShape(pieces[k]["solid"])[0], part["label"]
                best = min(best or found, found)
        discs.append(best)
    return {"parts": parts, "pieces": [p["part"] for p in pieces], "pairs": pairs, "discs": discs}


def sample_cad(job):
    """Runs inside FreeCAD's python. A plate, a block on it with two bolt holes, a rod in a glued sleeve and a pack on the plate."""
    import FreeCAD
    import Part
    doc, v = FreeCAD.newDocument("s"), FreeCAD.Vector

    def hole(x):
        return Part.makeCylinder(1.6, 200, v(x, 0, -100))
    plate = Part.makeBox(100, 40, 3, v(-50, -20, 0)).cut(hole(-8)).cut(hole(8))
    if job["cut_mm"]:
        plate = plate.cut(Part.makeBox(job["cut_mm"], 40, 3, v(20, -20, 0)))
    block = Part.makeBox(30, 20, 10, v(-15, -10, 3)).cut(hole(-8)).cut(hole(8))
    rod = Part.makeCylinder(10, 50, v(-40, 0, -50))
    sleeve = Part.makeCylinder(12, 20, v(-40, 0, -50)).cut(Part.makeCylinder(10.05, 20, v(-40, 0, -50)))
    pack = Part.makeBox(10, 40, 20, v(35, -20, 3 + job["pack_up_mm"]))
    for name, shape in (("plate", plate), ("block", block.translated(v(0, 0, job["block_up_mm"]))), ("rod", rod), ("sleeve", sleeve), ("pack", pack)):
        doc.addObject("Part::Feature", name).Shape = shape
    doc.saveAs(job["path"])
    return {}


def sample_clamp(job):
    """Runs inside FreeCAD's python. A long 40 mm tube in the two halves of a 9 mm block, held 0.5 mm apart, tilted 30 degrees. Two bolt
    holes on one line cross the lower half, one at each end."""
    import FreeCAD
    import Part
    doc, v = FreeCAD.newDocument("s"), FreeCAD.Vector
    along, start = v(0, 1, 0), v(0, 0, 0)
    tube = Part.makeCylinder(20, 920, start, along).cut(Part.makeCylinder(18.5, 920, start, along))
    bore = Part.makeCylinder(20 + job["loose_mm"], 9, v(0, 45.5, 0), along)
    upper = Part.makeBox(60, 9, 24, v(-30, 45.5, 0.25)).cut(bore)
    lower = Part.makeBox(60, 9, 24, v(-30, 45.5, -24.25)).cut(bore)
    sides = [Part.makeBox(3, 9, 48.5, v(x, 45.5, -24.25)) for x in (-33, 30)]
    bolt = Part.makeCylinder(1.6, 6, v(-33, 50, -12), v(1, 0, 0)).fuse(Part.makeCylinder(1.6, 6, v(27, 50, -12), v(1, 0, 0)))
    web = sides[0].fuse(sides[1]).fuse(Part.makeBox(66, 9, 3, v(-33, 45.5, 24.25)))
    for name, shape in (("tube", tube), ("upper", upper), ("lower", lower.cut(bolt).translated(v(0, 0, -job["down_mm"]))), ("web", web.cut(bolt))):
        shape.rotate(start, v(0, 0, 1), 30)
        doc.addObject("Part::Feature", name).Shape = shape
    doc.saveAs(job["path"])
    return {}


def in_freecad(function, job):
    """Run one of the functions above in FreeCAD's python. Importing FreeCAD changes __main__, so this file is imported there."""
    if not (FREECAD / "bin/python").is_file():
        raise NoEvidence(f"FreeCAD ({FREECAD})")
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out.json"
        code = (f"import sys; sys.path[:0] = {[str(FREECAD / 'lib'), str(Path(__file__).parent)]!r}\nimport FreeCAD, json, run\n"
                f"data = run.{function}(json.loads({json.dumps(job)!r}))\nopen({str(out)!r}, 'w').write(json.dumps(data))")
        done = subprocess.run([FREECAD / "bin/python", "-B", "-c", code], capture_output=True, text=True, cwd=folder)
        if done.returncode or not out.is_file():
            raise RuntimeError(f"FreeCAD failed: {done.stderr.strip()[-400:]}")
        return json.loads(out.read_text(), parse_float=finite, parse_constant=finite)


def measure_cad(path, discs=(), skip=(), near_mm=NEAR_MM, shares=6):
    """Measures a copy with a plain name, so neither the file nor its name can influence the result. Each process takes every sixth
    pair whose boxes are close; joining their results in order gives the same answer as one process."""
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(shares) as pool:
        copied = shutil.copy(path, Path(folder) / f"model{Path(path).suffix}")
        job = {"path": str(copied), "discs": list(discs), "skip": list(skip), "near_mm": near_mm, "touch_mm": JOINT_GAP_MM}
        done = list(pool.map(lambda k: in_freecad("measure", {**job, "share": (k, shares)}), range(shares)))
    out = done[0]
    if any((d["parts"], d["pieces"]) != (out["parts"], out["pieces"]) for d in done):
        raise RuntimeError("FreeCAD processes read the CAD file differently")
    out["pairs"] = sorted((p for d in done for p in d["pairs"]), key=lambda p: (p["a"], p["b"]))
    out["discs"] = [done[n % shares]["discs"][n // shares] for n in range(len(discs))]
    return out


# --- Flight simulation: the parts that plain Python can repeat ---

FLIGHT_METRICS = ("thrust_ratio", "total_thrust_ratio", "roll_pitch_rate_rad_s", "yaw_rate_rad_s", "motor_current_a", "pack_current_a",
                  "position_error_m", "tilt_deg", "pack_voltage_min_v")
LANDING_METRICS = ("touchdown_vertical_m_s", "touchdown_sideways_m_s", "touchdown_tilt_deg", "time_to_land_s")
CHUTE_METRICS = ("speed_at_release_m_s", "peak_force_n", "opening_factor")
SCENARIOS = {"hover_turbulence": FLIGHT_METRICS, "gust_from_mean": FLIGHT_METRICS, "gust_from_calm": FLIGHT_METRICS,
             "landing": FLIGHT_METRICS + LANDING_METRICS, "parachute": CHUTE_METRICS,
             "motor_failure_landing": (*FLIGHT_METRICS, *LANDING_METRICS, "motor_current_mean_a", "seconds_above_30a", "lift_margin")}
SCENARIO_ORDER = ("hover_turbulence", "gust_from_mean", "gust_from_calm", "landing", "motor_failure_landing", "parachute")
LOWEST_COUNTS = ("pack_voltage_min_v", "lift_margin")  # the worst value is the smallest
PROPOSED = {"gust_thrust_ratio": ("thrust_ratio", ("hover_turbulence", "gust_from_mean", "gust_from_calm", "landing")),
            "pitch_rate_rad_s": ("roll_pitch_rate_rad_s", ("hover_turbulence", "gust_from_mean", "gust_from_calm", "landing", "motor_failure_landing")),
            "landing_speed_m_s": ("touchdown_vertical_m_s", ("landing", "motor_failure_landing")),
            "parachute_opening_speed_m_s": ("speed_at_release_m_s", ("parachute",)), "parachute_opening_factor": ("opening_factor", ("parachute",))}
# The load inputs that must reach as high as the simulation. The loads use the value of these first two, so that must cover it too.
AT_VALUE = {"motor_failure_thrust_ratio": ("thrust_ratio", ("motor_failure_landing",)), "parachute_opening_force_n": ("peak_force_n", ("parachute",))}
COVERED = {**AT_VALUE, **{k: PROPOSED[k] for k in ("gust_thrust_ratio", "pitch_rate_rad_s", "landing_speed_m_s")}}
MASK = (1 << 64) - 1


def splitmix(seed, count):
    """Number `count` (from 0) of the splitmix64 stream, as an integer."""
    z = (seed + (count + 1) * 0x9E3779B97F4A7C15) & MASK
    z = ((z ^ z >> 30) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ z >> 27) * 0x94D049BB133111EB) & MASK
    return z ^ z >> 31


def flight_draw(sim, scenario, flight, channel):
    """The number from 0 to 1 that decides one input of one flight."""
    return (splitmix(sim["seed"] + SCENARIO_ORDER.index(scenario), (flight << 32) + channel) >> 11) * 2.0 ** -53


def between(limits, u):
    return limits[0] + u * (limits[1] - limits[0])


def opening(mass_kg, density, body_m2, canopy_m2, delay_s, fill_s_per_speed, exponent, speed, steps=(12, 60)):
    """(speed at release, peak force, opening factor) of a mass falling with its motors off, then under a filling canopy.
    Steps end exactly at the release and at full inflation, where the drag changes its form."""
    def fly(vx, vz, seconds, n, area):
        h, forces = seconds / n, []

        def pull(t, x, z):
            k = -0.5 * density * area(t / seconds) / mass_kg * math.sqrt(x * x + z * z)
            return k * x, k * z - G

        for j in range(n):
            t = j * h
            a, b = pull(t, vx, vz)
            c, d = pull(t + h / 2, vx + h / 2 * a, vz + h / 2 * b)
            e, f = pull(t + h / 2, vx + h / 2 * c, vz + h / 2 * d)
            p, q = pull(t + h, vx + h * e, vz + h * f)
            vx, vz = vx + h / 6 * (a + 2 * c + 2 * e + p), vz + h / 6 * (b + 2 * d + 2 * f + q)
            forces.append(0.5 * density * area((j + 1) / n) * (vx * vx + vz * vz))
        return vx, vz, forces

    vx, vz, _ = fly(speed, 0.0, delay_s, steps[0], lambda _: body_m2)
    release = math.hypot(vx, vz)
    _, _, forces = fly(vx, vz, fill_s_per_speed / release, steps[1], lambda share: canopy_m2 * share ** exponent)
    k = max(range(len(forces)), key=forces.__getitem__)
    peak = max(forces[k], mass_kg * G if forces[-1] < mass_kg * G else 0)  # a slow fall speeds up until drag equals weight
    if 0 < k < len(forces) - 1 and peak == forces[k]:  # top of the parabola through three points
        a, b, c = forces[k - 1:k + 2]
        peak += (c - a) ** 2 / (8 * (2 * b - a - c))
    return release, peak, peak / (0.5 * density * release ** 2 * canopy_m2)


def opening_flight(sim, flight, airs, given, steps=(12, 60)):
    """The parachute scenario of one flight, from the seed."""
    def draw(channel):
        return flight_draw(sim, "parachute", flight, channel)
    c, across = sim["parachute"], given["parachute_diameter_m"]["value"]
    return opening(between(sim["mass_kg"], draw(0)), airs[int(5 * draw(22))], between(sim["body_drag_area_m2"], draw(13)),
                   given["parachute_drag_coefficient"]["value"] * math.pi / 4 * across ** 2, between(c["deploy_delay_s"], draw(23)),
                   between(c["fill_constant"], draw(24)) * across, c["area_exponent"], between(c["start_speed_m_s"], draw(25)), steps)


def quantile(values, q):
    return sorted(values)[math.ceil(q * len(values) - 1e-9) - 1]


def expected_validation(sim, given, motor, radius, req):
    """{start of the name: (value by formula, largest tolerance allowed)}. Heaviest drone, mid-range settings, hover-time air."""
    mass, rho, n = sim["mass_kg"][1], hover_density(req), motor["count"]
    weight, half, bench_g = mass * G, {k: sum(v) / 2 for k, v in sim.items() if isinstance(v, list)}, 1000 * bench_density(motor) / rho
    climbing = weight + 0.5 * rho * half["body_drag_area_m2"] * 3 ** 2
    # One motor stopped, its opposite still turning: the next two turn the other way from the two after them.
    near, far, last = (torque_and_speed(motor, share / 9 * weight, rho)[0] for share in (2.5, 1.5, 1))
    c1, c2 = half["rotor_drag_per_thrust_s_m"] * weight * radius ** 2, half["yaw_drag_nms2"]
    spin = (math.sqrt(c1 ** 2 + 4 * c2 * (2 * near - 2 * far + last)) - c1) / (2 * c2)
    canopy = given["parachute_drag_coefficient"]["value"] * math.pi / 4 * given["parachute_diameter_m"]["value"] ** 2
    feet, up = sim["turbulence_height_m"] / 0.3048, 0.1 * req("steady_wind_max_m_s")  # MIL-F-8785C, low altitude
    side = up / (0.177 + 0.000823 * feet) ** 0.4
    turbulence = {f"6 turbulence {name} {what}": wants for name, sigma, r in (("along", side, 1.0), ("across", side, 0.5), ("vertical", up, 0.5))
                  for what, wants in (("variance", (sigma ** 2, 5 * sigma ** 2 * math.sqrt(2 / 256))), ("correlation", (r * math.exp(-1), 5 / 16)))}
    return {"1 hover trim, rotor thrust": (weight / n, 1e-6),
            "1 hover trim, table current": (interpolate(weight / n / G * bench_g, [(r["thrust_g"], r["current_a"]) for r in bench(motor)]), 1e-6),
            "2 free fall": (G / 2 * 2 ** 2, 1e-9), "3 steady climb, total thrust": (climbing, 1e-4),
            "3 steady climb, rotor thrust": (climbing / n, 1e-4), "4 torque-free spin, largest energy": (0, 1e-6),
            "4 torque-free spin, largest angular momentum": (0, 1e-6), "5 four equal rotors": (0, 1e-9), "5 five rotors": (spin, 1e-4),
            **turbulence, "7 parachute, opening factor": (1, 1e-3),
            "7 parachute, final descent": (math.sqrt(2 * weight / rho / canopy), 1e-4), "8 step size": (0, 0.005)}


# --- Structure sizing: recalculated from the design files, never from model/ ---

SAMPLED_LOADS = ("gust_thrust_ratio", "handling_lift_factor", "pitch_rate_rad_s", "landing_speed_m_s", "landing_side_load_fraction",
                 "landing_one_side_share", "parachute_opening_force_n", "centre_inertia_kg_m2", "other_mass_centre_height_m")
SAMPLED_JOINTS = ("crush_strength_factor", "clamp_friction", "preload_loss_fraction", "preload_scatter_factor")
SIZING_USES = {"gear": ("gear_stroke", "plunger_bending", "plunger_shear", "guide_bending", "guide_shear", "brace"),
               "frame": ("tube_bending", "tube_shear", "clamp_slip", "bolt_separation", "bolt_strength"),
               "plug": ("tube_wall_hoop", "plug_bending"), "web": ("web_shear", "web_bearing"),
               "plate": ("plate_bearing", "plate_net_section", "plate_buckling"),
               "chute": ("lug_pin_bearing", "lug_net_section", "lug_tear_out", "lug_bolts")}
SIZING_RUNS = {"all_ranges": None, "base_only": None, "side_load_base": "landing_side_load_fraction",
               "parachute_force_base": "parachute_opening_force_n", "friction_base": "clamp_friction"}  # the input held at its base value
SIZING_CASES = {"gust": "gust", "full_thrust": "full_thrust", "yaw_and_pitch": "yaw_and_pitch", "motor_failure": "motor_failure_peak",
                "landing_one_side": "hard_landing_one_side", "parachute_opening": "parachute_opening", "handling": "handling_two_tips"}
Gear = collections.namedtuple("Gear", "packing half_width guide plunger core core_mm stroke overlap height cos sin crush kg decel_g factors")
Frame = collections.namedtuple("Frame", "kind outer inner width bolt grade preload length pitch stations kg plugs webs plates")
Lug = collections.namedtuple("Lug", "angle lug_mm width bolt grade kg factors")


def structure_samples(options):
    """Sample 0 is the base case; the others are drawn from the seed, one number per input in a fixed order."""
    q = options["structure_search"]
    entries = [options["load_assumptions"][n] for n in SAMPLED_LOADS] + [q["sampled"][n] for n in SAMPLED_JOINTS]
    rng = random.Random(q["seed"])
    return [tuple(e["value"] for e in entries)] + [
        tuple(e["range"][0] + rng.random() * (e["range"][1] - e["range"][0]) for e in entries) for _ in range(q["samples"])]


def root_section(force, moment, arm, lever):
    """(bending, shear, twist, axial) sizes at the clamp face, for the load at the tip of an arm pointing along (x, y)."""
    (fx, fy, fz), (nx, ny, nz), (ex, ey) = force, moment, arm
    qx, qy, qz = nx + lever * ey * fz, ny - lever * ex * fz, nz + lever * (ex * fy - ey * fx)
    return math.hypot(qx * ey - qy * ex, qz), math.hypot(fx * ey - fy * ex, fz), abs(qx * ex + qy * ey), abs(fx * ex + fy * ey)


def tube_section(outside_mm, inside_mm):
    """(area, section modulus, second moment of area, peak / average shear stress) of a round tube, mm."""
    a, b = outside_mm / 2, inside_mm / 2
    second = math.pi / 4 * (a ** 4 - b ** 4)
    return math.pi * (a * a - b * b), second / a, second, 4 / 3 * (a * a + a * b + b * b) / (a * a + b * b)


def stop_distance(speed, net_deceleration):
    return speed ** 2 / (2 * net_deceleration) if net_deceleration > 0 else math.inf


class Sizing:
    """Loads, stresses and masses of every option. N, mm and MPa in the parts; SI in the loads."""

    def __init__(s, options, req, motor, battery, tube, materials):
        s.q, s.o, s.tube, s.samples = options["structure_search"], options, tube, structure_samples(options)
        s.data, given, s.materials, s.battery = options["structure_data"], options["load_assumptions"], materials, battery
        s.fs, s.alu, s.hot = req("strength_safety_factor"), materials["al6061_t651_plate"], s.q["aluminium_hot_factor"]
        s.count, s.motor_kg, s.mass = motor["count"], motor["mass_kg"], req("takeoff_mass_max_kg")
        a = {k: v["value"] for k, v in options["assumptions"].items()}
        s.root = a["arm_root_radius_m"]
        s.radius = tip_gap_radius(motor["propeller_diameter_m"], s.count, a["tip_gap_min_fraction_of_diameter"])
        s.arms = [(x / s.radius, y / s.radius) for x, y, _ in arm_tips(s.count, s.radius)]
        airs, cold = approved_densities(req), air_density(0, req("temperature_min_c"))
        s.full_n = max(r["thrust_g"] for r in bench(motor)) * G / 1000 * cold / bench_density(motor)
        s.failure_n = given["motor_failure_thrust_ratio"]["value"] * s.mass * G / s.count
        s.descent = given["parachute_rated_speed_m_s"]["value"] * math.sqrt(
            s.mass / given["parachute_rated_mass_kg"]["value"] * air_density(0, 15) / min(airs))
        s.rotor_inertia = given["rotor_inertia_kg_m2"]["value"]
        s.table = [(r["thrust_g"], r["torque_nm"], r["rpm"] * math.pi / 30) for r in bench(motor)]
        s.air_ratios = [rho / bench_density(motor) for rho in airs]
        s.block = tube["outside_diameter_mm"] + 2 * s.q["clamp"]["crown_mm"]
        s.arm_section = tube_section(tube["outside_diameter_mm"], tube["inside_diameter_mm"])
        s.plate_limit_c = req("temperature_max_c") + SUN_HEATING_C + s.q["dark_surface_extra_c"]
        s.edge = s.data["composite_joint_rules"]["edge_distance_over_diameter_min"]
        s.prop_free = s.radius - motor["propeller_diameter_m"] / 2 - s.q["propeller_clearance_m"]
        s.tip_min = math.radians(s.q["gear"]["tip_angle_min_deg"])
        s.allowed, s.hard = s.q["allowed_failures"], {k: [] for k in s.q["allowed_failures"]}
        s.air_loads, s.bodies = {}, [None] * len(s.samples)

    # Loads

    def spin_loads(s, share):
        """Largest rotor torque and speed over the approved air at a share of the hover thrust."""
        torque = speed = 0.0
        for ratio in s.air_ratios:
            grams = share * s.mass * 1000 / s.count / ratio
            part, held, k = min(1, grams / s.table[0][0]), max(grams, s.table[0][0]), 1
            if held > s.table[-1][0]:
                raise Fault(f"{held:.0f} g per motor is above the test table")
            while s.table[k][0] < held:
                k += 1
            (x0, q0, w0), (x1, q1, w1) = s.table[k - 1:k + 1]
            along = (held - x0) / (x1 - x0)
            torque, speed = max(torque, (q0 + (q1 - q0) * along) * part * ratio), max(speed, (w0 + (w1 - w0) * along) * part ** 0.5)
        return torque, speed

    def body(s, i):
        """(roll inertia, yaw inertia, height of the centre of gravity)"""
        if s.bodies[i] is None:
            centre, high = s.samples[i][7:9]
            tube_kg = s.tube["mass_kg_per_m"] * (s.radius - s.root)
            ring = s.count * s.motor_kg * s.radius ** 2 + s.count * tube_kg * (
                ((s.radius + s.root) / 2) ** 2 + ((s.radius - s.root) / 2) ** 2 / 3)
            arms_kg = s.count * (s.motor_kg + tube_kg)
            cg = (s.mass - arms_kg) * high / s.mass
            s.bodies[i] = centre + ring / 2 + (s.mass - arms_kg) * (high - cg) ** 2 + arms_kg * cg ** 2, centre + ring, cg
        return s.bodies[i]

    def opening_n(s, i):
        return s.samples[i][6]

    def flying(s, i, outer):
        """Worst (bending, shear, twist, axial) of the six arms, for each case that the landing gear does not change."""
        key = i, outer
        if key not in s.air_loads:
            gust, handling, pitch = s.samples[i][:3]
            weight, lever, n, part = s.mass * G, s.radius - outer, s.count, s.motor_kg / s.mass
            # These loads are symmetrical, so the drone only accelerates upwards and every arm bends in one plane.
            lifts = (gust * weight / n * (1 - n * part), s.full_n * (1 - n * part), s.failure_n * max(1 - (n - 2) * part, (n - 2) * part),
                     handling * weight / 2 * max(1 - 2 * part, 2 * part), part * s.opening_n(i))
            cases = [(lever * abs(f), abs(f), 0.0, 0.0) for f in lifts]
            roll, yaw, cg = s.body(i)
            shares = gust, 2 - gust
            moments = [(-way * s.rotor_inertia * w * pitch, 0.0, -way * q) for way, (q, w) in zip((1, -1), map(s.spin_loads, shares))]
            ax, az = (n / 2 * (moments[0][k] + moments[1][k]) / about for k, about in ((0, roll), (2, yaw)))
            worst = [root_section((s.motor_kg * az * y * s.radius, -s.motor_kg * (az * x * s.radius + ax * cg),
                                   shares[k % 2] * weight / n - s.motor_kg * (G + ax * y * s.radius)), moments[k % 2], (x, y), lever)
                     for k, (x, y) in enumerate(s.arms)]
            s.air_loads[key] = [*cases, tuple(map(max, *worst))]
        return s.air_loads[key]

    def landing(s, i, gear, outer):
        """The same for a level landing and for one on the feet of one side."""
        side, crush, lever, part = s.samples[i][4], gear.crush * s.samples[i][9], s.radius - outer, s.motor_kg / s.mass
        if gear.cos <= side * gear.sin:
            return [(math.inf,) * 4]
        level, up = part * 4 * crush / gear.cos, 2 * crush / (gear.cos - side * gear.sin)
        roll, _, cg = s.body(i)
        ax = up * (gear.half_width + (gear.height + cg) * side) / roll
        across = -part * side * up - s.motor_kg * ax * cg
        worst = [root_section((0.0, across, -part * up - s.motor_kg * ax * y * s.radius), (0.0, 0.0, 0.0), (x, y), lever) for x, y in s.arms]
        return [(lever * level, level, 0.0, 0.0), tuple(map(max, *worst))]

    # Landing gear

    def leg_tube(s, name):
        """(outside mm, inside mm, kg/m, modulus, axial strength, shear strength)"""
        missing = s.q["tube_strength_if_missing_mpa"]
        t = s.data["leg_tubes"].get(name) or s.o["arm_tubes"][name]
        axial, shear = t.get("axial_tensile_strength_mpa", missing["axial"]), missing["shear"]
        if name == s.tube["option"]:
            axial, shear = min(s.tube["axial_tensile_strength_mpa"], s.tube["axial_compressive_strength_mpa"]), s.tube["shear_strength_mpa"]
        return t["outside_diameter_mm"], t["inside_diameter_mm"], t["mass_kg_per_m"], t["axial_modulus_mpa"], axial, shear

    def make_gear(s, packing, half_width, guide, plunger, core, core_mm, stroke, overlap):
        """The gear, or the reason it cannot be built."""
        g, hub, gap = s.q["gear"], s.block / 2000, s.q["gear"]["end_gap_m"]
        x, y = g["leg_node_x_m"], g["leg_node_y_m"]
        pack = 0 if packing == "top" else (s.battery["size_mm"][2] + s.battery["size_tolerance_mm"] + s.q["pack_gap_mm"]) / 1000
        height = hub + 0.003 + pack + s.q["mount_height_m"] + s.q["payload_box_m"][2] + s.q["payload_ground_clearance_m"] + stroke
        out, in_, guide_kg, _, guide_axial, guide_shear = s.leg_tube(guide)
        plunger_out, plunger_in, plunger_kg, _, axial, shear = s.leg_tube(plunger)
        brace_out, brace_in, brace_kg, brace_e, brace_axial, _ = s.leg_tube(g["brace"])
        length = math.hypot(half_width - y, height - hub)
        cos, sin = (height - hub) / length, (half_width - y) / length
        held, usable = length - stroke - gap, s.data["crushable_absorbers"]["stroke_fraction"]  # held: guide below the hub
        guide_m = max(overlap + stroke / usable, held)
        for bad, why in ((math.atan(half_width / height) < s.tip_min, "tips over too easily"), (held < 0.10, "guide too short"),
                         (guide_m - held > g["guide_above_hub_max_m"], "guide too tall"), (core_mm > in_ - 1, "core does not fit"),
                         (plunger_out > in_ - 1, "plunger does not fit"), (math.hypot(x, y) + out / 2000 > s.prop_free, "too near a propeller")):
            if bad:
                return why
        strength, density = s.data["crushable_absorbers"][core]
        core_mm2, brace_m, reach = math.pi / 4 * core_mm ** 2, math.hypot(y + held * sin, held * cos), stroke + gap
        crush = strength * core_mm2
        kg = 4 * (guide_m * guide_kg + (reach + overlap) * plunger_kg + brace_m * brace_kg + g["fitting_mass_kg"]
                  + density * core_mm2 * 1e-6 * stroke / usable) + 4 * height * math.tan(s.tip_min) * brace_kg
        area, z, _, peak = tube_section(plunger_out, plunger_in)
        guide_area, guide_z, _, guide_peak = tube_section(out, in_)
        brace_area, _, brace_i, _ = tube_section(brace_out, brace_in)
        brace_max = min(brace_axial * brace_area, math.pi ** 2 * brace_e * brace_i / (1000 * brace_m) ** 2)
        factors = [s.fs * v for v in (  # use per N across the leg (a, c, d, f, h) or along it (b, e)
            reach * 1000 / z / axial, 1 / area / axial, peak * reach / overlap / area / shear, reach * 1000 / guide_z / guide_axial,
            1 / guide_area / guide_axial, guide_peak * reach / held / guide_area / guide_shear, length * brace_m / (y * held * cos) / brace_max)]
        return Gear(packing, half_width, guide, plunger, core, core_mm, stroke, overlap, height, cos, sin, crush, kg,
                    4 * crush / cos / s.mass / G - 1, factors)

    def gear_use(s, i, gear):
        speed, side, crush, roll = s.samples[i][3], s.samples[i][4], gear.crush * s.samples[i][9], s.body(i)[0]
        room, up = gear.stroke * gear.cos, gear.cos - side * gear.sin
        if up <= 0:
            return (math.inf,) * 6
        turn = gear.half_width ** 2 / roll
        ease = 1 / s.mass + turn
        across, (a, b, c, d, e, f, h) = crush / up * (side * gear.cos + gear.sin), gear.factors
        return (max(stop_distance(max(speed, s.descent), 4 * crush / gear.cos / s.mass - G),
                    stop_distance(speed * max(1, 2 * turn / ease), 2 * crush / gear.cos * ease - G)) / room,
                across * a + crush * b, across * c, across * d + crush * e, across * f, across * h)

    def all_gears(s):
        g = s.q["gear"]
        cores = [k for k in s.data["crushable_absorbers"] if k.startswith("hexcel_")]
        made = [s.make_gear(p, w, *pair, *rest) for p, w, pair, *rest in itertools.product(
            g["packing"], g["foot_half_width_m"], g["guide_plunger"], cores, g["core_diameter_mm"], g["stroke_m"], g["overlap_m"])]
        return sorted((x for x in made if isinstance(x, Gear)), key=lambda x: round(x.kg, 9))

    # Arm root

    def bolt(s, size, grade):
        """(diameter mm, stress area mm2, assembly preload N, tensile strength, shear / tensile strength)"""
        b = s.data["bolts"]
        return (float(size[1:]), b[size]["tensile_area_mm2"], b[size][grade][0] * 1000,
                s.materials[f"steel_bolt_{grade.replace('.', '_')}"]["strengths_mpa"]["bolt_tensile"], b["shear_to_tensile_ratio"][grade])

    def offset(s, d):
        """Distance from the tube's centre line to the bolts."""
        return s.tube["outside_diameter_mm"] / 2 + s.q["clamp"]["bolt_gap_mm"] + s.q["clamp"]["hole_over_bolt"] * d / 2

    def fastener_kg(s, d, grip):
        return s.q["steel_density_kg_m3"] * 1e-9 * math.pi / 4 * d * d * (grip + 4.5 * d)

    def plate_data(s, name):
        """(edge distance / bolt diameter, strength at the bolt holes, bearing strength, modulus)"""
        p = s.data["plates"][name]
        strong = s.materials[p["material"]]["strengths_mpa"]
        if "yield" in strong:
            return 1.5, strong["yield"] * s.hot, strong["bearing"] * s.hot, p["modulus_mpa"]
        return (s.edge, min(strong["axial_tensile"], strong["axial_compressive"]) * s.q["unnotched_open_hole_factor"][p["material"]],
                s.q["carbon_bearing_mpa"], p["modulus_mpa"] or s.q["plate_modulus_if_missing_mpa"])

    def pack_corner(s):
        """Farthest corner of the packs lying flat in one row, long sides together."""
        a, b = (v + s.battery["size_tolerance_mm"] for v in s.battery["size_mm"][:2])
        n = s.battery["count"]
        return math.hypot(a, n * b + (n - 1) * s.q["pack_gap_mm"]) / 2000

    def make_frame(s, guide, kind, outer, inner, width, size, grade, preload):
        """The frame with the mass of every plug, web and plate that could go in it, or the reason it cannot be built."""
        c, d, two = s.q["clamp"], float(size[1:]), kind == "two_station"
        block_w, length = 2 * (s.offset(d) + 1.5 * d), 1000 * (outer - inner)
        if 1000 * inner < math.sqrt(3) / 2 * block_w:
            return "neighbouring blocks touch"
        if two and (length - width < 2 * width - 1e-9 or width < 3 * d):
            return "stations too close or too narrow"
        stations = 2 if two else max(2, int(length / 40 + 1e-9) + 1)
        width = width if two else length / stations
        alu, solid = s.alu["density_kg_m3"] * 1e-9, 2 * width if two else length
        bore, tube_out = s.tube["inside_diameter_mm"], s.tube["outside_diameter_mm"]
        kg = {"blocks": 6 * alu * solid * (block_w * s.block - math.pi / 4 * tube_out ** 2),
              "extra_tube": 6 * s.tube["mass_kg_per_m"] * (s.root - inner), "fasteners": 48 * s.fastener_kg(d, 12) if two else 0.0}
        plugs = [(6 * alu * solid * math.pi / 4 * (bore ** 2 - (bore - 2 * t) ** 2), t) for t in c["plug_mm"]]
        webs = [(12 * alu * t * s.block * length, t) for t in c["web_mm"]] if two else [(0.0, 0.0)]
        node, plates = math.hypot(s.q["gear"]["leg_node_x_m"], s.q["gear"]["leg_node_y_m"]) + s.leg_tube(guide)[0] / 2000, []
        for name, p in s.data["plates"].items():
            if p["temperature_max_c"] < s.plate_limit_c:
                continue
            edge = d * s.plate_data(name)[0]
            strip, end = 2 * (s.offset(d) + edge) / 1000, outer + max(0, edge - width / 2) / 1000
            star, rim = 6 * strip * end - 1.5 * math.sqrt(3) * strip ** 2, max(end, node + 0.010, s.pack_corner())
            area = star + c["plate_infill_fraction"] * (math.pi * rim ** 2 - star)
            for k, t in enumerate(p["thickness_mm"]):
                sheet = p["mass_kg_m2"][k] if "mass_kg_m2" in p else p["density_kg_m3"] * t / 1000
                bolts_kg = 12 * stations * s.fastener_kg(d, s.block + 2 * t)
                plates.append((2 * area * sheet + bolts_kg, name, t, bolts_kg, rim))
        plates.sort(key=lambda x: round(x[0], 9))
        if not plates:
            return "no plate is allowed at this temperature"
        return Frame(kind, outer, inner, width, size, grade, preload, length, length - width if two else length, stations, kg, plugs, webs, plates)

    def all_frames(s, guide):
        """The plates must hold the guide tubes of the landing gear, so their size depends on them."""
        c = s.q["clamp"]
        made = [s.make_frame(guide, *x) for x in itertools.product(c["kinds"], c["outer_radius_m"], c["inner_radius_m"], c["station_width_mm"],
                                                          c["bolts"], c["grades"], c["preload_fraction"])
                if x[0] == "two_station" or x[3] == c["station_width_mm"][0]]  # a long clamp has no station width
        return [x for x in made if isinstance(x, Frame)]

    def demand(s, i, frame, gear):
        """Largest (clamp moment, tube shear, line load, outer reaction, twist, axial force) over the load cases, N and mm."""
        out = [0.0] * 6
        for m, v, t, n in s.flying(i, frame.outer) + (s.landing(i, gear, frame.outer) if gear else []):
            if frame.kind == "two_station":
                moment = 1000 * m + v * frame.width / 2
                pull = moment / frame.pitch
                now = moment, max(pull, v), (pull + v) / frame.width, pull + v, t, n
            else:
                long, moment = frame.length, 1000 * m + v * frame.length / 2
                now = (moment, max(1.5 * moment / long - v / 2 + v * v * long / 24 / moment, v), v / long + 6 * moment / long ** 2,
                       1.5 * moment / long, t, n)
            out = list(map(max, out, now))
        return out

    def frame_use(s, i, frame, need):
        moment, shear, _, pull, twist, axial = need
        _, area, preload, strong, ratio = s.bolt(frame.bolt, frame.grade)
        friction, loss, scatter = s.samples[i][10:]
        bolts, t, (tube_area, z, _, peak) = 2 * frame.stations, s.tube, s.arm_section
        least = preload * min(1, frame.preload * scatter) * (1 - loss)
        ro, ri = t["outside_diameter_mm"] / 2, t["inside_diameter_mm"] / 2
        return (s.fs * moment / z / min(t["axial_tensile_strength_mpa"], t["axial_compressive_strength_mpa"]),
                s.fs * (peak * shear / tube_area + 1000 * twist / (2 * math.pi * ((ro + ri) / 2) ** 2 * (ro - ri))) / t["shear_strength_mpa"],
                s.fs * math.hypot(1000 * twist / ro, axial) / (2 * friction * bolts * least), pull / 2 / least,
                (s.fs * pull / 2 / (strong * area)) ** 2 + (s.fs * moment / (s.block * bolts) / (ratio * strong * area)) ** 2)

    def plug_use(s, i, frame, need, plug):
        t, preload = s.tube, s.bolt(frame.bolt, frame.grade)[2]
        wall, r = (t["outside_diameter_mm"] - t["inside_diameter_mm"]) / 2, (t["outside_diameter_mm"] + t["inside_diameter_mm"]) / 4
        hoop, alu = t["hoop_modulus_mpa"], s.alu["modulus_mpa"]
        share = hoop * wall ** 3 / (hoop * wall ** 3 + alu * plug ** 3)
        ring = s.fs * 6 * s.q["ring_moment_factor"] * need[2] * r
        squeeze = 2 * preload * min(1, frame.preload * s.samples[i][12]) / (frame.width * t["outside_diameter_mm"])
        return ((ring * share / wall ** 2 + squeeze * r * hoop / (hoop * wall + alu * plug)) / t["hoop_tensile_strength_mpa"],
                ring * (1 - share) / plug ** 2 / (s.hot * s.alu["strengths_mpa"]["yield"]))

    def web_use(s, i, frame, need, web):
        if not web:
            return 0.0, 0.0
        strong, tall, wide, pull = s.alu["strengths_mpa"], s.block, frame.pitch, need[0] / frame.pitch
        k = 5.34 + 4 * (tall / wide) ** 2 if wide >= tall else 4 + 5.34 * (tall / wide) ** 2
        buckling = k * math.pi ** 2 * s.alu["modulus_mpa"] / (12 * (1 - 0.33 ** 2)) * (web / tall) ** 2
        return (s.fs * pull / (2 * tall * web) / min(s.hot * strong["shear"], buckling),
                s.fs * pull / 4 / (float(frame.bolt[1:]) * web) / (s.hot * strong["bearing"]))

    def plate_use(s, i, frame, need, name, thick):
        edge, strong, bearing, modulus = s.plate_data(name)
        d = float(frame.bolt[1:])
        strip = 2 * (s.offset(d) + d * edge)
        force = s.fs * need[0] / (s.block + thick)
        stress = force / ((strip - 2 * s.q["clamp"]["hole_over_bolt"] * d) * thick)
        return (force / (2 * frame.stations * d * thick) / bearing, stress / strong,
                stress / (4 * math.pi ** 2 * modulus / (12 * (1 - 0.3 ** 2)) * (thick / (2 * s.offset(d))) ** 2))

    # Parachute lugs

    def make_lug(s, angle, lug, width, size, grade, plate_mm):
        c, strong, phi = s.q["chute"], s.alu["strengths_mpa"], math.radians(angle)
        d, area, _, bolt_strong, ratio = s.bolt(size, grade)
        n, pin, apart, high = c["lugs"], c["pin_mm"], width + 3.3 * d, width / 2 + 2
        pull, across = s.fs / n / math.sin(phi), s.fs / n / math.tan(phi)  # per N of opening force
        factors = (pull / (pin * lug) / (s.hot * strong["bearing"]), pull / ((width - pin - 0.5) * lug) / (s.hot * strong["yield"]),
                   pull / (lug * (width - pin)) / (s.hot * strong["shear"]),
                   ((s.fs / n / 2 + across * high / apart) / (bolt_strong * area)) ** 2 + (across / 2 / (ratio * bolt_strong * area)) ** 2)
        kg = n * (s.alu["density_kg_m3"] * 1e-9 * lug * width * (high + width / 2 + apart + 3 * d)
                  + 2 * s.fastener_kg(d, s.block + 2 * plate_mm + lug))
        return Lug(angle, lug, width, size, grade, kg, factors)

    def chute_use(s, i, lug):
        f, (a, b, c, d) = s.opening_n(i), lug.factors
        return f * a, f * b, f * c, f * f * d

    def all_lugs(s, plate_mm):
        c = s.q["chute"]
        made = [s.make_lug(*x, plate_mm) for x in itertools.product(c["leg_angle_deg"], c["lug_mm"], c["lug_width_mm"], c["bolts"], c["grades"])]
        return sorted(made, key=lambda x: round(x.kg, 9))

    # Search

    def holds(s, group, use, every=True):
        """True if the base case passes and no more samples fail than allowed. The samples that failed earlier options go first,
        so nearly every bad option is rejected after a few. every=False tries only those: then False is final and True is not."""
        hard, bad = s.hard[group], 0
        if max(use(0)) > 1:
            return False
        for n, i in enumerate(hard):
            if max(use(i)) > 1:
                bad += 1
                if bad > s.allowed[group]:
                    hard.insert(0, hard.pop(n))
                    return False
        if not every:
            return True
        seen, new = set(hard), []
        for i in range(1, len(s.samples)):
            if i not in seen and max(use(i)) > 1:
                new.append(i)
                if bad + len(new) > s.allowed[group]:
                    break
        hard[:0] = new
        return bad + len(new) <= s.allowed[group]

    def lightest_root(s, gear, frames, below=math.inf):
        """(kg, frame, *entries of its plugs, webs and plates) of the lightest arm root under a mass, or None. Always tries the option with the least
        possible mass next, so the first one that holds is the lightest."""
        def entry(n, at):
            f = frames[n]
            return round(sum(f.kg.values()) + f.plugs[at[0]][0] + f.webs[at[1]][0] + f.plates[at[2]][0], 9), n, at

        queue, needs = [entry(n, (0, 0, 0)) for n in range(len(frames))], collections.defaultdict(dict)
        heapq.heapify(queue)
        while queue and queue[0][0] < below:
            kg, n, (a, b, c) = heapq.heappop(queue)
            f = frames[n]
            known = needs[f[:4]]

            def need(i):
                if i not in known:
                    known[i] = s.demand(i, f, gear)
                return known[i]

            uses = {"frame": lambda i: s.frame_use(i, f, need(i)), "plug": lambda i: s.plug_use(i, f, need(i), f.plugs[a][1]),
                    "web": lambda i: s.web_use(i, f, need(i), f.webs[b][1]), "plate": lambda i: s.plate_use(i, f, need(i), *f.plates[c][1:3])}
            failed = next((g for every in (False, True) for g, use in uses.items() if not s.holds(g, use, every)), None)
            if failed is None:
                return kg, f, f.plugs[a], f.webs[b], f.plates[c]
            a, b, c = a + (failed == "plug"), b + (failed == "web"), c + (failed == "plate")
            if failed != "frame" and a < len(f.plugs) and b < len(f.webs) and c < len(f.plates):
                heapq.heappush(queue, entry(n, (a, b, c)))
        return None

    def lightest_gears(s, limits):
        """{deceleration limit in g: the lightest gear that holds, or None}"""
        gears = s.all_gears()
        return {g: next((x for x in gears if x.decel_g <= g and s.holds("gear", lambda i: s.gear_use(i, x))), None) for g in limits}

    def lightest_design(s, limit_g):
        """(gear, frame, plug, web, plate, lug) with the least mass, over every gear and not only the lightest few. An arm root
        without landing loads is the least any gear can need, so gears too heavy to win even with that one are skipped."""
        guides, best, least = {g for g, _ in s.q["gear"]["guide_plunger"]}, None, math.inf
        frames = {g: s.all_frames(g) for g in guides}
        floor = s.lightest_root(None, frames[min(guides, key=lambda g: s.leg_tube(g)[0])])
        for gear in s.all_gears():
            if floor is None or gear.kg + floor[0] >= least:
                break
            if gear.decel_g > limit_g or not s.holds("gear", lambda i: s.gear_use(i, gear)):
                continue
            root = s.lightest_root(gear, frames[gear.guide], least - gear.kg)
            lug = root and next((x for x in s.all_lugs(root[4][2]) if s.holds("chute", lambda i: s.chute_use(i, x))), None)
            if lug and gear.kg + root[0] + lug.kg < least:
                best, least = (gear, *root[1:], lug), gear.kg + root[0] + lug.kg
        return best

    def reported_design(s, run):
        """The design a run of the evidence describes. Raises Fault if it is not one of the options or cannot be built."""
        g, r, c = run["gear"], run["root"], run["chute"]
        q, clamp, chute = s.q["gear"], s.q["clamp"], s.q["chute"]
        two = r["kind"] == "two_station"
        asked = [(g["packing"], q["packing"]), (g["foot_half_width_m"], q["foot_half_width_m"]), ([g["guide"], g["plunger"]], q["guide_plunger"]),
                 (g["core_diameter_mm"], q["core_diameter_mm"]), (g["stroke_m"], q["stroke_m"]), (g["overlap_m"], q["overlap_m"]),
                 (r["kind"], clamp["kinds"]), (r["outer_radius_m"], clamp["outer_radius_m"]), (r["inner_radius_m"], clamp["inner_radius_m"]),
                 (r["bolt"], clamp["bolts"]), (r["grade"], clamp["grades"]), (r["preload_fraction"], clamp["preload_fraction"]),
                 (r["plug_mm"], clamp["plug_mm"]), (r["web_mm"], clamp["web_mm"] if two else [0]), (c["leg_angle_deg"], chute["leg_angle_deg"]),
                 (c["lug_mm"], chute["lug_mm"]), (c["lug_width_mm"], chute["lug_width_mm"]), (c["bolt"], chute["bolts"]), (c["grade"], chute["grades"])]
        asked += [(r["station_width_mm"], clamp["station_width_mm"])] if two else []
        if wrong := [str(v) for v, allowed in asked if v not in allowed]:
            raise Fault(f"not in the search lists: {', '.join(wrong)}")
        gear = s.make_gear(g["packing"], g["foot_half_width_m"], g["guide"], g["plunger"], g["core_grade"], g["core_diameter_mm"], g["stroke_m"], g["overlap_m"])
        frame = s.make_frame(g["guide"], r["kind"], r["outer_radius_m"], r["inner_radius_m"], r["station_width_mm"] if two else 0, r["bolt"], r["grade"], r["preload_fraction"])
        for part in (gear, frame):
            if isinstance(part, str):
                raise Fault(part)
        plate = next((p for p in frame.plates if p[1:3] == (r["plate"], r["plate_mm"])), None)
        if plate is None:
            raise Fault(f"plate {r['plate']} {r['plate_mm']} mm is not an option rated for {s.plate_limit_c:g} C")
        lug = s.make_lug(c["leg_angle_deg"], c["lug_mm"], c["lug_width_mm"], c["bolt"], c["grade"], plate[2])
        return (gear, frame, next(p for p in frame.plugs if p[1] == r["plug_mm"]), next(w for w in frame.webs if w[1] == r["web_mm"]), plate, lug)

    def describe(s, design):
        """What the evidence must say about a design: sizes, masses, use of every strength and failures over all samples."""
        gear, frame, plug, web, plate, lug = design
        uses = {g: [] for g in SIZING_USES}
        for i in range(len(s.samples)):
            need = s.demand(i, frame, gear)
            for g, use in (("gear", s.gear_use(i, gear)), ("frame", s.frame_use(i, frame, need)), ("plug", s.plug_use(i, frame, need, plug[1])),
                           ("web", s.web_use(i, frame, need, web[1])), ("plate", s.plate_use(i, frame, need, *plate[1:3])),
                           ("chute", s.chute_use(i, lug))):
                uses[g].append(use)
        failed = {g: {i for i, use in enumerate(u) if i and max(use) > 1} for g, u in uses.items()}
        table = {}
        for g, names in SIZING_USES.items():
            for name, column in zip(names, zip(*uses[g])):
                table[name] = {"base": column[0], "worst_allowed": sorted(column[1:] or column, reverse=True)[s.allowed[g] if column[1:] else 0]}
        kg = {"gear": gear.kg, **frame.kg, "plugs": plug[0], "webs": web[0], "plates": plate[0] - plate[3], "lugs": lug.kg}
        kg["fasteners"] += plate[3]
        room = gear.stroke * gear.cos
        return {"gear": {"height_m": gear.height, "crush_force_n": gear.crush, "deceleration_g": gear.decel_g, "stroke_available_m": room,
                         "stroke_needed_m": table["gear_stroke"]["worst_allowed"] * room, "failures": len(failed["gear"]), "mass_kg": gear.kg},
                "root": {"temperature_margin_c": s.data["plates"][plate[1]]["temperature_max_c"] - s.plate_limit_c, "plate_radius_m": plate[4],
                         "failures": {g: len(failed[g]) for g in ("frame", "plug", "web", "plate")}},
                "chute": {"failures": len(failed["chute"])}, "mass_kg": {**kg, "total": sum(kg.values())},
                "union_failures": len(set().union(*failed.values())), "utilisation": table}


# --- Rules: plain values in, list of faults out. Empty list means pass. ---

def off(name, got, want, tolerance, floor=0.0):
    """floor: the smallest difference that counts, for values that may be zero."""
    if abs(got - want) <= max(tolerance * abs(want), floor) * (1 + 1e-9):
        return []
    return [f"{name} {got:g}, should be {want:g} within {f'{100 * tolerance:g}%' if tolerance else f'{floor:g}'}"]


def voltage_faults(bench_v, battery_v):
    return off("test voltage", bench_v, battery_v, 0.05)


def table_faults(rows, voltage):
    faults = [] if len(rows) >= 5 else [f"test table has only {len(rows)} rows"]
    for a, b in zip(rows, rows[1:]):
        if any(b[k] <= a[k] for k in ("current_a", "thrust_g", "torque_nm", "rpm")):
            faults.append(f"test table does not rise after {a['thrust_g']} g")
    for r in rows:
        if not 0 < r["torque_nm"] * r["rpm"] * math.pi / 30 < voltage * r["current_a"]:
            faults.append(f"shaft power exceeds electrical power at {r['thrust_g']} g")
    return faults


def curve_faults(curve, rows):
    """The model's current and rpm at each tested thrust must be within 2% of the test."""
    if not curve or not rows:
        return ["performance curve or test table is empty"]
    faults = []
    for r in rows:
        for k, name in ((1, "current_a"), (2, "rpm")):
            try:
                got = interpolate(r["thrust_g"], [(c[0], c[k]) for c in curve])
            except Fault as e:
                faults.append(str(e))
                break
            faults += off(f"{name} at {r['thrust_g']} g", got, r[name], 0.02)
    return faults


def arm_tube_faults(used, real):
    return [f for k in ("axial_modulus_mpa", "outside_diameter_mm", "inside_diameter_mm")
            for f in off(k, used[k], real[k], 0.01)]


def battery_size_faults(packs, bay, real_mm, tolerance_mm, count):
    """ponytail: packs must be square to the axes; tilted packs need a real overlap test."""
    faults = [] if len(packs) == count else [f"{len(packs)} packs in the CAD, should be {count}"]
    boxes = []
    for n, p in enumerate(packs, 1):
        order = sorted(range(3), key=lambda k: p["size_mm"][k])
        half = [0, 0, 0]
        for axis, side in zip(order, sorted(real_mm)):
            half[axis] = (side + tolerance_mm) / 2
            if abs(p["size_mm"][axis] - side) > tolerance_mm:
                faults.append(f"pack {n} is drawn {p['size_mm'][axis]:g} mm, real side is {side:g} mm")
        low, high = ([c + s * h for c, h in zip(p["center_mm"], half)] for s in (-1, 1))
        if any(l < b - 1e-6 for l, b in zip(low, bay["min_mm"])) or any(h > b + 1e-6 for h, b in zip(high, bay["max_mm"])):
            faults.append(f"pack {n} at maximum size does not fit in the bay")
        boxes.append((low, high))
    for (i, a), (j, b) in itertools.combinations(enumerate(boxes, 1), 2):
        if all(a[0][k] < b[1][k] - 1e-6 and b[0][k] < a[1][k] - 1e-6 for k in range(3)):
            faults.append(f"packs {i} and {j} overlap at maximum size")
    return faults


def battery_capacity_faults(autopilot_mah, pack_ah, count):
    want = pack_ah * count * 1000
    return [f"autopilot {v:.0f} mAh, should be {want:.0f}" for v in autopilot_mah if not math.isclose(v, want)]


def mass_item_faults(items, bought, payload_kg, cad_parts):
    faults = []
    for i in items:
        if i["qty"] <= 0 or i["unit_mass_kg"] <= 0 or i["tolerance_kg"] < 0:
            faults.append(f"{i['name']}: quantity and mass must be above zero")
        if i["tolerance_kg"] == 0 and i["name"] != "payload":
            faults.append(f"{i['name']}: no tolerance given")
        if i["part"] is not None and i["part"] not in bought:
            faults.append(f"{i['name']}: {i['part']} is not in parts.json")
    if [i["qty"] * i["unit_mass_kg"] for i in items if i["name"] == "payload"] != [payload_kg]:
        faults.append(f"needs one payload item of {payload_kg:g} kg")
    for key, p in bought.items():
        mine = [i for i in items if i["part"] == key]
        if len(mine) != 1:
            faults.append(f"{key} from parts.json is listed {len(mine)} times")
            continue
        i = mine[0]
        real = p["mass_kg"] if "mass_kg" in p else p["mass_kg_per_m"] * i["length_m"]
        faults += off(f"{key} mass kg", i["unit_mass_kg"], real, 0.001)
        if i["qty"] != p.get("count", 1):
            faults.append(f"{key} quantity {i['qty']}, should be {p.get('count', 1)}")
        tolerance = supplier_mass_tolerance(p, real)
        if tolerance is None:
            faults.append(f"parts.json gives no mass tolerance for {key}")
        elif i["tolerance_kg"] < tolerance - 1e-9:
            faults.append(f"{key} tolerance {i['tolerance_kg']:g} kg, supplier states {tolerance:g} kg")
    listed = [n for i in items for n in i["cad_parts"]]
    faults += [f"CAD part {n} is in {listed.count(n)} mass items" for n in cad_parts if listed.count(n) != 1]
    return faults + [f"mass list names {n}, not in the CAD" for n in sorted(set(listed) - set(cad_parts))]


def made_mass_faults(items, cad_parts, densities, tube_mm2):
    """The mass of a made part is its CAD volume x a sourced density. densities: {material: [kg/m3]}."""
    parts, faults = {p["name"]: p for p in cad_parts}, []
    for i in items:
        name, mine = i["name"], [parts[n] for n in i["cad_parts"] if n in parts]
        if i["part"] is not None:
            faults += [f"{name}: CAD part {p['name']} is {p['bought'] or p['material']}, not {i['part']}" for p in mine if p["bought"] != i["part"]]
            if i["part"] == "arm_tube":
                faults += off("arm_tube volume in the CAD mm3", sum(p["volume_mm3"] for p in mine), i["qty"] * i["length_m"] * 1000 * tube_mm2, 0.02)
            continue
        if name == "payload":
            continue
        material, volume, density = (i.get(k) for k in ("material", "volume_mm3", "density_kg_m3"))
        if not material or not volume or not density:
            faults.append(f"{name}: neither a bought part nor a material, volume and density, so its mass has no basis")
            continue
        known = densities.get(material, [])
        if not any(abs(density / k - 1) <= 0.001 for k in known):
            faults.append(f"{name}: density {density:g} kg/m3, sources for {material} give {', '.join(f'{k:g}' for k in known) or 'none'}")
        faults += off(f"{name}: mass kg against volume x density", i["unit_mass_kg"], volume * density * 1e-9, 0.001)
        faults += [f"{name}: CAD part {p['name']} is {p['material'] or p['bought']}, not {material}" for p in mine if p["material"] != material]
        if mine:
            faults += off(f"{name}: volume mm3 against the CAD", i["qty"] * volume, sum(p["volume_mm3"] for p in mine), 0.001)
        if i["tolerance_kg"] < MADE_TOLERANCE * i["unit_mass_kg"] - 1e-9:
            faults.append(f"{name}: tolerance {i['tolerance_kg']:g} kg is below {MADE_TOLERANCE:.0%} of its mass")
    return faults


def balance_faults(mass, cad_parts):
    """Positions against the CAD, then totals, centre of mass and inertia recalculated from every piece."""
    parts, faults = {p["name"]: p for p in cad_parts}, []
    for i in mass["items"]:
        name, at, own = i["name"], i["positions_mm"], i["own_inertia_kg_m2"]
        mine = [parts[n] for n in i["cad_parts"] if n in parts]
        if len(at) != i["qty"]:
            faults.append(f"{name}: {len(at)} positions for {i['qty']} pieces")
            continue
        if norm([sum(p[k] for p in at) / len(at) - i["position_mm"][k] for k in range(3)]) > 0.1:
            faults.append(f"{name}: position_mm is not the middle of positions_mm")
        if mine:
            volume = sum(p["volume_mm3"] for p in mine)
            centre = [sum(p["volume_mm3"] * p["centre_mm"][k] for p in mine) / volume for k in range(3)]
            if (away := norm([a - b for a, b in zip(centre, i["position_mm"])])) > 1:
                faults.append(f"{name}: placed {away:.1f} mm from its CAD parts")
        if len(mine) == len(at):
            faults += [f"{name}: no piece at CAD part {p['name']}" for p in mine if min(norm([a - b for a, b in zip(p["centre_mm"], q)]) for q in at) > 1]
            # No shape inside a box can have more inertia than the same mass in the corners of that box.
            half = [max((p["box_mm"][1][k] - p["box_mm"][0][k]) / 2000 for p in mine) for k in range(3)]
            most = [i["unit_mass_kg"] * (norm(half) ** 2 - h * h) for h in half]
            faults += [f"{name}: own inertia {own[k]:.4g} kg m2 about {'xyz'[k]}, its box allows at most {most[k]:.4g}" for k in range(3) if own[k] > most[k] * 1.001]
        if min(own) < 0 or 2 * max(own) > sum(own) * 1.001 or max(own) == 0:
            faults.append(f"{name}: own inertia {own} is impossible for a real body")
    if faults:
        return faults
    total, centre, inertia = mass_properties(mass["items"])
    faults += off("total_kg", mass["total_kg"], total, 0.001) + off("worst_case_kg", mass["worst_case_kg"], worst_mass(mass["items"]), 0.001)
    faults += [f for k in range(3) for f in off(f"centre_of_mass_mm {'xyz'[k]}", mass["centre_of_mass_mm"][k], centre[k], 0, 0.5)]
    return faults + [f for k in range(3) for f in off(f"inertia_kg_m2 {'xyz'[k]}", mass["inertia_kg_m2"][k], inertia[k], 0.005)]


def component_faults(cad, bought):
    """Every bought part present, as often as parts.json says, at its largest size and with the right role."""
    faults, parts = [], cad["parts"]
    for p in parts:
        if (p["material"] is None) == (p["bought"] is None) and p["role"] != "payload":
            faults.append(f"{p['name']} needs either a material or a bought part")
        if p["bought"] is not None and p["bought"] not in bought:
            faults.append(f"{p['name']}: {p['bought']} is not in parts.json")
        right = p["bought"] if p["bought"] in ROLES else None
        if right and p["role"] != right or not right and p["role"] in ("motor", "battery_pack", "arm_tube", "parachute"):
            faults.append(f"{p['name']} has role {p['role']} but is {p['bought'] or 'made'}")
    for key, want in bought.items():
        size = want.get("size_mm")
        if size and not any(size):
            continue  # wiring, drawn only once it is routed
        mine = [p for p in parts if p["bought"] == key]
        if len(mine) != want.get("count", 1):
            faults.append(f"{len(mine)} {key} in the CAD, should be {want.get('count', 1)}")
        for p in mine if size else ():
            need = sorted(v + want.get("size_tolerance_mm", 0) for v in size)
            drawn = sorted(b - a for a, b in zip(*p["box_mm"]))
            small = any(d < n - 0.5 for d, n in zip(drawn, need))
            # A tilted part has a larger box, so a large box is only wrong if the part itself is larger too.
            if small or any(d > n + 0.5 for d, n in zip(drawn, need)) and p["volume_mm3"] > 1.01 * math.prod(need):
                faults.append(f"{p['name']} is drawn {' x '.join(f'{d:g}' for d in drawn)} mm, {key} at its largest is {' x '.join(f'{n:g}' for n in need)} mm")
    packs = [p["centre_mm"] for p in parts if p["role"] == "battery_pack"]
    faults += [f"battery_packs entry {n} is not where a pack is drawn" for n, b in enumerate(cad["battery_packs"], 1)
               if not any(norm([x - y for x, y in zip(b["center_mm"], c)]) <= 1 for c in packs)]
    motors = [p["box_mm"] for p in parts if p["role"] == "motor"]
    return faults + [f"motors entry {n} is not above a drawn motor" for n, m in enumerate(cad["motors"], 1)
                     if not any(all(b[0][k] - 1 <= m["position_mm"][k] <= b[1][k] + 1 for k in (0, 1)) for b in motors)]


def clearance_faults(cad, radius_mm, equipment_mm, propeller_mm):
    """The boxes give the least possible gap. Where that is not enough, a measured gap must be reported."""
    parts, faults = {p["name"]: p for p in cad["parts"]}, []
    joined = {frozenset((j["a"], j["b"])) for j in cad["joints"]}
    gaps, to_discs = {}, []
    for c in cad["clearances"]:
        known = [n for n in (c["a"], c["b"]) if n in parts]
        if len(known) == 2:
            gaps[frozenset(known)] = min(c["gap_mm"], gaps.get(frozenset(known), math.inf))
        elif len(known) == 1:
            to_discs.append((c["a"] if known[0] == c["b"] else c["b"], known[0], c["gap_mm"]))
        else:
            faults.append(f"clearance {c['a']} to {c['b']} names no part")
    for a, b in itertools.combinations([p for p in cad["parts"] if p["bought"] not in (None, "arm_tube")], 2):
        pair, least = frozenset((a["name"], b["name"])), box_gap(a["box_mm"], b["box_mm"])
        got, label = gaps.get(pair), f"{a['name']} to {b['name']}"
        if got is not None and got < least - 0.1:
            faults.append(f"{label}: reported gap {got:g} mm, but their boxes are {least:.1f} mm apart")
        if pair in joined:
            continue
        if got is None and least < equipment_mm - 1e-9:
            faults.append(f"{label}: boxes are {least:.1f} mm apart and no measured gap is reported")
        elif got is not None:
            faults += at_least(f"{label}: gap", got, equipment_mm, "mm")
    least = {n: min(((disc_gap(m["position_mm"], radius_mm, DISC_DEPTH_MM, p["box_mm"]), p["name"]) for p in cad["parts"] if p["role"] != "motor"),
                    default=(0, "nothing")) for n, m in enumerate(cad["motors"], 1)}
    close = [f"propeller {n}: the box of {name} is {gap:.1f} mm away" for n, (gap, name) in least.items() if gap < propeller_mm - 1e-9]
    if close and len({d for d, _, _ in to_discs}) < len(cad["motors"]):
        faults += [f"{c} and not every disc has a measured gap" for c in close]
    if not least:
        faults.append("no propeller discs")
    if to_discs and least and (low := min(g for _, _, g in to_discs)) < (floor := min(g for g, _ in least.values())) - 0.1:
        faults.append(f"propeller gap reported as {low:g} mm, but the boxes are {floor:.1f} mm away")
    return faults + [f for d, n, g in to_discs for f in at_least(f"{d} to {n}: gap", g, propeller_mm, "mm")]


def view_faults(lines, half_clear_deg, sensor, room_mm):
    faults = [f"{k} is {lines.get(k)} mm, must be above zero" for k in ("parachute_line_gap_mm", "canopy_path_gap_mm") if not (lines.get(k) or 0) > 0]
    faults += at_least("clear view to each side of straight down", half_clear_deg, sensor["field_of_view_deg"] / 2, "degrees")
    if any(s > r for s, r in zip(sorted(sensor["size_mm"]), sorted(room_mm))):
        faults.append(f"{sensor['name']} {sensor['size_mm']} mm does not fit the payload space {room_mm} mm")
    return faults


def battery_change_faults(s, seconds, tools_max, minutes_max):
    faults = at_most("battery change tools", len(s["tools"]), tools_max, "")
    faults += [] if s["path_clear"] is True else ["the way out for a battery is not clear"]
    faults += [f"batteries come out {s['direction']}, must be upward or sideways"] if any(w in s["direction"].lower() for w in ("-z", "down", "bottom")) else []
    if missing := [k for k in ("straps", "plugs", "minutes") if s.get(k) is None]:
        return faults + [f"battery change gives no {', '.join(missing)}, so its time is not shown"]
    mine = service_minutes(0, s["plugs"], s["straps"], seconds)
    faults += ["a battery change needs at least one plug and one strap or latch"] if min(s["plugs"], s["straps"]) < 1 else []
    return faults + off("battery change minutes", s["minutes"], mine, 0.01) + at_most("battery change", max(mine, s["minutes"]), minutes_max, "min")


def arm_change_faults(s, cad, seconds, keys_max, minutes_max, no_cutting):
    """Everything glued to an arm tube leaves with it. If that reaches the frame or another arm, glue must be cut."""
    roles, bonded, glue, most = {p["name"]: p["role"] for p in cad["parts"]}, collections.defaultdict(set), [], 0
    for j in cad["joints"]:
        if j["type"] == "bonded":
            bonded[j["a"]].add(j["b"])
            bonded[j["b"]].add(j["a"])
    for tube in [n for n, r in roles.items() if r == "arm_tube"]:
        out, queue = {tube}, [tube]
        while queue:
            new = bonded[queue.pop()] - out
            out |= new
            queue += new
        if cad["frame"] in out or sum(roles.get(n) == "arm_tube" for n in out) > 1:
            glue.append(f"{tube} is glued to {cad['frame'] if cad['frame'] in out else 'another arm'}")
        most = max([most, *(j["fasteners"] for j in cad["joints"] if (j["a"] in out) != (j["b"] in out) and "motor" not in (roles.get(j["a"]), roles.get(j["b"])))])
    faults = glue + (["glue must be cut"] if s["glue_cut"] is not False else []) if no_cutting else []
    faults += at_most("hex keys", len(set(s["hex_keys_mm"])), keys_max, "") + ([] if s["hex_keys_mm"] else ["no hex key listed"])
    faults += [] if s["key_paths_clear"] is True else ["a hex key cannot reach every arm bolt"]
    faults += [f"arm change counts {s['screws']} screws, one joint of an arm has {most}"] if s["screws"] < max(most, 1) else []
    faults += ["arm change counts no plug for the motor"] if s["plugs"] < 1 else []
    mine = service_minutes(s["screws"], s["plugs"], 0, seconds)
    return faults + off("arm change minutes", s["minutes"], mine, 0.01) + at_most("arm change", max(mine, s["minutes"]), minutes_max, "min")


def electronics_faults(listed, cad_parts, electronics, covers_max):
    """Every electronics item in the CAD, by its own name or its parts.json key."""
    faults = [] if any(p["bought"] in electronics for p in cad_parts) else ["no electronics in the CAD"]
    for p in cad_parts:
        if p["bought"] in electronics:
            entry = listed.get(p["name"]) or listed.get(p["bought"])
            faults += at_most(f"{p['name']}: covers to open", entry["covers_removed"], covers_max, "") if entry else [f"{p['name']} is not in the electronics list"]
    return faults


def measured_faults(m):
    """Faults found in the solids alone, whatever the file is called or says: parts in pieces, overlaps, and parts that touch nothing.
    Parts count as joined when faces meet within JOINT_GAP_MM; the largest group is taken as the frame."""
    if not m["parts"]:
        return ["the CAD file has no solids"]
    owner, faults = m["pieces"], []
    names = [m["parts"][p]["label"] for p in owner]
    links, nearest, inside = collections.defaultdict(set), {}, {}
    for p in m["pairs"]:
        a, b, gap = p["a"], p["b"], p["gap_mm"]
        for x, y in ((a, b), (b, a)):
            near = inside if owner[a] == owner[b] else nearest
            near[x] = min(near.get(x, (math.inf, "")), (gap, names[y]))
        if p["overlap_mm3"] > 0.01:
            faults.append(f"{names[a]} and {names[b]} overlap by {p['overlap_mm3']:.4g} mm3")
        if p["contact_mm2"] > 0:
            links[a].add(b)
            links[b].add(a)
    for n, part in enumerate(m["parts"]):
        if part["valid"] is not True:
            faults.append(f"{part['label']} is not a valid solid")
        if part["solids"] != 1:
            apart = [inside[k][0] for k, o in enumerate(owner) if o == n and k in inside]
            faults.append(f"{part['label']} is {part['solids']} solids" + (f", up to {max(apart):.2f} mm apart" if apart else ""))
    groups, left = [], set(range(len(owner)))
    while left:
        group = queue = {min(left)}
        while queue:
            queue = set().union(*(links[k] for k in queue)) - group
            group = group | queue
        groups.append(group)
        left -= group
    for group in sorted(groups, key=lambda g: (-len(g), min(g)))[1:]:
        gap, other = min((nearest[k] for k in group if k in nearest and nearest[k][1] not in {names[g] for g in group}), default=(None, ""))
        where = "nothing is near" if not other else f"nearest is {other} at {gap:.2f} mm" + ", without a shared face" * (gap <= JOINT_GAP_MM)
        faults.append(f"{' + '.join(sorted({names[k] for k in group}))} touches no part of the frame, {where}")
    return faults


def report_faults(cad, m, equipment_mm, propeller_mm):
    """What cad.json says against what was measured."""
    named, faults = {}, []
    for n, p in enumerate(m["parts"]):
        for key in {p["name"], p["label"]}:
            named.setdefault(key, set()).add(n)
    index = {p["name"]: min(named[p["name"]]) for p in cad["parts"] if len(named.get(p["name"], ())) == 1}
    faults += [f"{p['name']} is not one shape in the CAD file" for p in cad["parts"] if p["name"] not in index]
    faults += [f"{p['label']} is in the CAD file but not in cad.json" for n, p in enumerate(m["parts"]) if n not in index.values()]
    for p in cad["parts"]:
        if p["name"] in index:
            real = m["parts"][index[p["name"]]]
            faults += [f"{p['name']}: reported {p['solids']} solids, measured {real['solids']}"] if p["solids"] != real["solids"] else []
            faults += off(f"{p['name']}: reported volume mm3", p["volume_mm3"], real["volume_mm3"], 0.001)
            for what, got, want in (("centre", p["centre_mm"], real["centre_mm"]), ("box", sum(p["box_mm"], []), sum(real["box_mm"], []))):
                if (error := max(abs(x - y) for x, y in zip(got, want))) > 0.1:
                    faults.append(f"{p['name']}: reported {what} is {error:.2f} mm off the measured one")
    pairs = {}
    for p in m["pairs"]:
        a, b = sorted((m["pieces"][p["a"]], m["pieces"][p["b"]]))
        if a != b:
            t = pairs.setdefault((a, b), {"gap": math.inf, "area": 0.0, "holes": [], "overlap": 0.0})
            t.update(gap=min(t["gap"], p["gap_mm"]), area=t["area"] + p["contact_mm2"], holes=t["holes"] + p["holes"], overlap=t["overlap"] + p["overlap_mm3"])

    def measured(a, b):
        return pairs.get(tuple(sorted((index[a], index[b]))))

    joined = set()
    for j in cad["joints"]:
        if j["a"] not in index or j["b"] not in index:
            continue
        joined.add(frozenset((j["a"], j["b"])))
        label, real = f"joint {j['a']} to {j['b']}", measured(j["a"], j["b"])
        if not real:
            faults.append(f"{label}: the parts are more than {NEAR_MM:g} mm apart")
            continue
        faults += at_most(f"{label}: measured gap", real["gap"], JOINT_GAP_MM, "mm") + off(f"{label}: reported gap mm", j["gap_mm"], real["gap"], 0, 0.02)
        faults += off(f"{label}: reported contact mm2", j["contact_area_mm2"], real["area"], 0.05)
        if j["fasteners"]:
            size = float(re.match(r"m([\d.]+)|", j.get("bolt") or "")[1] or 0)
            low, high = 0.4 * size, 0.6 * size  # from a tapped hole to a wide clearance hole
            if j["type"] in ("clamped", "strapped"):  # the bolts pass beside the part that is held
                found = max(sum(low <= h <= high for h in m["parts"][index[n]]["hole_radii_mm"]) for n in (j["a"], j["b"]))
            else:
                found = sum(low <= h <= high and low <= k <= high for h, k in real["holes"])
            faults += [f"{label}: {j['fasteners']} {j.get('bolt')} bolts reported, {found} matching holes measured"] if found < j["fasteners"] else []
    said = {frozenset((c["a"], c["b"])): c["gap_mm"] for c in cad["clearances"]}
    for a, b in itertools.combinations([p for p in cad["parts"] if p["name"] in index], 2):
        pair, real, label = frozenset((a["name"], b["name"])), measured(a["name"], b["name"]), f"{a['name']} to {b['name']}"
        if pair in said and (real or said[pair] <= NEAR_MM):
            faults += off(f"{label}: reported gap mm", said[pair], real["gap"] if real else NEAR_MM, 0, 0.1)
        if real and None not in (a["bought"], b["bought"]) and "arm_tube" not in (a["bought"], b["bought"]) and pair not in joined:
            faults += at_least(f"{label}: measured gap", real["gap"], equipment_mm, "mm")
    if len(m["discs"]) != len(cad["motors"]) or None in m["discs"]:
        faults.append("propeller discs were not all measured")
    return faults + [f for n, (gap, name) in enumerate(filter(None, m["discs"]), 1) for f in at_least(f"propeller {n} to {name}: measured gap", gap, propeller_mm, "mm")]


def at_most(name, value, limit, unit):
    return [] if value <= limit + 1e-9 else [f"{name} {value:.2f} {unit}, limit {limit:g} {unit}"]


def at_least(name, value, limit, unit):
    return [] if value >= limit - 1e-9 else [f"{name} {value:.2f} {unit}, needs {limit:g} {unit}".replace(" ,", ",").strip()]


def motor_rating_faults(mass_kg, count, rated_g):
    """rated_g: the maker's recommended [low, high] thrust per motor."""
    if len(rated_g or []) != 2 or min(rated_g) <= 0:
        return ["parts.json gives no rated_thrust_g range for motor"]
    top = max(rated_g) / 1000
    return [f"{f} (the rating allows at most {top * count:g} kg takeoff mass)"
            for f in at_most("hover thrust per motor", mass_kg / count, top, "kg")]


def choice_faults(part, option):
    """Every number the maker states in options.json must be the same in parts.json. Text may differ."""
    return [f"{k} is {part.get(k)}, options.json gives {v}" for k, v in option.items()
            if v is not None and not isinstance(v, str) and k not in ("tables", "table_columns") and part.get(k) != v]


def test_table_faults(motor, option):
    """The motor tests in parts.json must be the ones in options.json."""
    rows = {t["voltage_v"]: t["rows"] for t in option["tables"]}
    faults = []
    if (motor["bench_table"]["columns"], motor["bench_table"]["rows"]) != (option["table_columns"], rows.get(motor["bench_voltage_v"])):
        faults.append(f"bench_table is not the {motor['bench_voltage_v']:g} V table in options.json")
    if motor.get("low_voltage_v") and (motor["low_voltage_v"], motor.get("low_voltage_max_thrust_g")) not in table_tops(option):
        faults.append("low_voltage_max_thrust_g is not the greatest thrust of that table in options.json")
    return faults


def accepted_faults(designs, key):
    found = [x for x in designs if tuple(x[k] for k in SEARCH_KEY) == key]
    if len(found) != 1:
        return [f"{key} is in the first search run {len(found)} times, should be 1"]
    return [f"{key} is rejected by the search: {', '.join(found[0]['rejected'])}"] if found[0]["rejected"] else []


def mode_faults(modes, mine):
    """mine: {name: recalculated Hz}. Every mode with that name must agree within 10%."""
    faults = [f"no {name} mode" for name in mine if name not in {m["name"] for m in modes}]
    return faults + [f for m in modes if m["name"] in mine for f in off(f"{m['name']} mode Hz", m["frequency_hz"], mine[m["name"]], 0.10)]


def level_faults(name, level, limit):
    return at_most(f"{name} vibration", level, limit, "m/s2") if level > 0 else [f"{name} vibration must be above zero"]


def arm_root_loads(arm, lever_m, height_m=0.0):
    """(shear, bending moment, twist) at the clamp end from the load at the tip. Twist is about the outward arm axis.
    height_m: of the point where the tip load is given, above that axis."""
    azimuth = math.radians(arm["azimuth_deg"])
    along, force = (math.cos(azimuth), math.sin(azimuth), 0), arm["tip_force_n"]
    pull = sum(a * f for a, f in zip(along, force))
    moment = [m + c for m, c in zip(arm["tip_moment_nm"], cross((lever_m * along[0], lever_m * along[1], height_m), force))]
    twist = sum(a * m for a, m in zip(along, moment))
    return norm([f - pull * a for f, a in zip(force, along)]), norm([m - twist * a for m, a in zip(moment, along)]), twist


def arm_load_faults(arms, count, lever_m, height_m=0.0):
    want = [360 / count * (k + 0.5) for k in range(count)]
    if sorted(round(a["azimuth_deg"], 6) for a in arms) != want:
        return [f"arms must be at {', '.join(f'{w:g}' for w in want)} degrees, once each"]
    return [f for a in arms for name, mine in zip(("root_shear_n", "root_moment_nm", "root_torsion_nm"), arm_root_loads(a, lever_m, height_m))
            for f in off(f"arm at {a['azimuth_deg']:g} degrees: {name}", a[name], mine, 0.01, 0.01)]


def tip_faults(arms, wants):
    """wants: [(force, moment)] recalculated for the arms in order of azimuth."""
    faults = []
    for a, want in zip(sorted(arms, key=lambda a: a["azimuth_deg"]), wants):
        for name, w in zip(("tip_force_n", "tip_moment_nm"), want):
            if norm([x - y for x, y in zip(a[name], w)]) > max(0.01 * norm(w), 0.01) * (1 + 1e-9):
                got, should = (", ".join(f"{v:.2f}" for v in vector) for vector in (a[name], w))
                faults.append(f"arm at {a['azimuth_deg']:g} degrees: {name} is [{got}], should be [{should}]")
    return faults


def plain(loads):
    """LOADs of an evidence file as (force N, moment Nm, position m)."""
    return [(f["force_n"], f["moment_nm"], [v / 1000 for v in f["at_mm"]]) for f in loads]


def scaled(loads, factor):
    return [{**f, **{k: [v * factor for v in f[k]] for k in ("force_n", "moment_nm")}} for f in loads]


def row(values):
    return "[" + ", ".join(f"{v:.2f}" for v in values) + "]"


def root_faults(arms, loads, body, clamp_m, lever_m, height_m):
    """The tip loads of every arm, carried to the clamp, against the free body recalculated from the CAD."""
    faults = []
    for a in arms:
        force, moment = arm_section(loads, body, a["azimuth_deg"], clamp_m, False)
        way = math.cos(math.radians(a["azimuth_deg"])) * lever_m, math.sin(math.radians(a["azimuth_deg"])) * lever_m, height_m
        got = [m + c for m, c in zip(a["tip_moment_nm"], cross(way, a["tip_force_n"]))]
        faults += [f"arm at {a['azimuth_deg']:g} degrees: {name} is {row(g)}, should be {row(w)}" for name, g, w in
                   (("tip_force_n", a["tip_force_n"], force), ("moment at the clamp", got, moment)) if math.dist(g, w) > max(0.01 * norm(w), 0.01) * (1 + 1e-9)]
    return faults


def applied_faults(applied, want):
    """Every outside load at its place (seen from above), and the same moment in total. want: (force N, moment Nm, position m)."""
    want, got = [w for w in want if any(w[0]) or any(w[1])], plain(applied)
    sums, faults = [[0.0] * 3 for _ in want], []
    for f, _, at in got:
        near = min(range(len(want)), key=lambda k: math.dist(at[:2], want[k][2][:2]))
        if math.dist(at[:2], want[near][2][:2]) > 0.005:
            faults.append(f"outside load at {row(at)} m does not belong to this case")
        sums[near] = [a + b for a, b in zip(sums[near], f)]
    faults += [f"outside force at {row(at)} m is {row(s)} N, should be {row(f)}" for s, (f, _, at) in zip(sums, want)
               if math.dist(s, f) > max(0.01 * norm(f), 0.01) * (1 + 1e-9)]
    turn, right = ([sum(cross(at, f)[k] + m[k] for f, m, at in group) for k in range(3)] for group in (got, want))
    gross = sum(norm(f) * norm(at) + norm(m) for f, m, at in want)
    return faults + ([f"outside loads turn the drone by {row(turn)} Nm, should be {row(right)}"] if math.dist(turn, right) > 0.01 * gross * (1 + 1e-9) else [])


def crush_faults(leg, masses, speeds, limit_g):
    """The vertical stroke four legs need with the weakest core, and the net deceleration with the strongest. masses, speeds: {state: kg}, {state: m/s}"""
    faults = []
    for state, kg in masses.items():
        faults += at_most(f"{state} ({kg:.1f} kg): stroke with the weakest core", 1000 * stop_distance(speeds[state], 4 * leg.weak_n / leg.cos / kg - G), 1000 * leg.room_m, "mm")
        faults += at_most(f"{state} ({kg:.1f} kg): deceleration with the strongest core", 4 * leg.limit_n / leg.cos / kg / G - 1, limit_g, "g")
    return faults


def lift_faults(loads, want_n):
    """Only the outside forces of these cases point up, so their sum is the load factor times the weight."""
    return off("sum of upward forces N", sum(max(0, f["force_n"][2]) for f in loads), want_n, 0.01)


def descent_faults(extra, airs):
    """airs: [(density, speed m/s, stroke m)]. The names in extra are free, so match by value."""
    speeds = [v for k, v in extra.items() if "speed" in k]
    strokes = [v / 1000 if k.endswith("_mm") else v for k, v in extra.items() if "stroke" in k]
    return [f"extra has no {name} of {want:.4g} at {density:.3f} kg/m3" for density, *wants in airs
            for name, want, given in zip(("descent speed (m/s)", "landing stroke (m)"), wants, (speeds, strokes))
            if not any(abs(v - want) <= 0.01 * want * (1 + 1e-9) for v in given)]


def landing_stroke_mm(chute, mass_kg, density, deceleration_g, efficiency):
    speed_squared = chute["descent_speed_m_s"] ** 2 * mass_kg / chute["at_mass_kg"] * chute["at_density_kg_m3"] / density
    return 1000 * speed_squared / (2 * deceleration_g * G * efficiency)


def tool_free(cad, j):
    """The name of a joint's tool-free fastener, or None. It must have no grade, be of a known kind, and be there as often as the joint says."""
    named = [j.get("bolt") or ""] * j["fasteners"] + [b["size"] for b in cad.get("bolts", []) if b.get("grade") is None and {j["a"], j["b"]} <= set(b["through"])]
    found = [n for n in named if re.fullmatch(rf"m[\d.]+ ({'|'.join(TOOL_FREE)})", n)]
    return found[0] if not j.get("grade") and j["fasteners"] and len(found) >= j["fasteners"] else None


def load_path_faults(cad, counts):
    """counts: {role: how many parts of it the design must contain}, from parts.json."""
    parts = {p["name"]: p for p in cad["parts"]}
    if not parts or cad["frame"] not in parts:
        return ["part list is empty or has no frame"]
    faults = [] if len(parts) == len(cad["parts"]) else ["two parts share a name"]
    roles = [p["role"] for p in parts.values()]
    faults += [f"{roles.count(r)} {r} parts, should be {n}" for r, n in counts.items() if roles.count(r) != n]
    faults += [f"no {r} part" for r in ("payload_mount", "landing_gear", "parachute") if r not in roles]
    faults += [f"{n} is {p['solids']} solids, should be 1" for n, p in parts.items() if p["solids"] != 1]
    links = {n: set() for n in parts}
    for j in cad["joints"]:
        a, b, label = j["a"], j["b"], f"joint {j['a']} to {j['b']}"
        if a not in parts or b not in parts or a == b:
            faults.append(f"{label} does not name two parts in the list")
        elif not 0 <= j["gap_mm"] <= JOINT_GAP_MM:
            faults.append(f"{label} has a {j['gap_mm']:g} mm gap, limit {JOINT_GAP_MM:g} mm")
        elif not j["type"] or j["contact_area_mm2"] <= 0 or (j["fasteners"] < 1 and j["type"] != "bonded"):
            faults.append(f"{label} has no type, contact area or fasteners")
        elif j["fasteners"] and not tool_free(cad, j) and not (re.fullmatch(r"m[\d.]+", j.get("bolt") or "") and j.get("grade")):
            faults.append(f"{label} does not give its bolt size and grade")
        else:
            links[a].add(b)
            links[b].add(a)
    # Load may only travel through parts marked structural, so an unmarked bracket cannot escape analysis.
    reached, queue = {cad["frame"]}, [cad["frame"]]
    while queue:
        n = queue.pop()
        if parts[n]["structural"] is True:
            new = links[n] - reached
            reached |= new
            queue += new
    faults += [f"{n} is not joined to the frame through structural parts" for n in parts if n not in reached]
    pairs = len(parts) * (len(parts) - 1) // 2
    if cad["pairs_checked"] != pairs:
        faults.append(f"{cad['pairs_checked']} part pairs tested for overlap, should be {pairs}")
    return faults + [f"{o['a']} and {o['b']} overlap by {o['volume_mm3']:g} mm3" for o in cad["overlaps"] if o["volume_mm3"] != 0]


def mesh_volume_faults(analyses, cad):
    volumes = {p["name"]: p["volume_mm3"] for p in cad["parts"]}
    faults = [] if analyses else ["no analyses"]
    for a in analyses:
        if a["cad_sha256"] != cad["inputs"][cad["cad_file"]]:
            faults.append(f"{a['name']} was not run on the current CAD file")
        if not a["parts"] or set(a["parts"]) != set(a["mesh_volume_mm3"]) or not set(a["parts"]) <= set(volumes):
            faults.append(f"{a['name']} parts, mesh volumes and CAD parts do not match")
            continue
        for n in a["parts"]:
            faults += off(f"{a['name']} mesh volume of {n}", a["mesh_volume_mm3"][n], volumes[n], 0.02)
    return faults


def equilibrium_faults(loads, reactions):
    """Force and moment sums, recalculated from each load about the middle of all load points."""
    if not loads or not reactions:
        return ["loads or reactions are empty"]
    every = loads + reactions
    middle = [sum(f["at_mm"][k] for f in every) / len(every) for k in range(3)]

    def arm(f):
        return [(x - m) / 1000 for x, m in zip(f["at_mm"], middle)]

    def total(group):
        force = [sum(f["force_n"][k] for f in group) for k in range(3)]
        moment = [sum(cross(arm(f), f["force_n"])[k] + f["moment_nm"][k] for f in group) for k in range(3)]
        return force, moment

    gross_force = sum(norm(f["force_n"]) for f in loads)
    gross_moment = gross_force * max(norm(arm(f)) for f in every) + sum(norm(f["moment_nm"]) for f in loads)
    if gross_force + gross_moment == 0:
        return ["no load applied"]
    faults = []
    for name, applied, reaction, gross in zip(("force", "moment"), total(loads), total(reactions), (gross_force, gross_moment)):
        error = norm([a + r for a, r in zip(applied, reaction)])
        # Loads that cancel each other have almost no net value, so never compare with less than 1% of the gross.
        scale = max(norm(applied), 0.01 * gross)
        if error > 0.01 * scale * (1 + 1e-9):
            faults.append(f"{name} out of balance by {error:.3g} on {scale:.3g}")
    return faults


def small_faults(name, loads, against, share, each=False):
    """The sum of some loads, or each=True the sum of their sizes, must be small next to the sizes of other loads."""
    if not loads or not against:
        return [f"{name} are missing"]
    middle = [statistics.fmean(f["at_mm"][k] for f in against) / 1000 for k in range(3)]

    def turned(group):
        return [(f, [a + b for a, b in zip(cross([v - c for v, c in zip(at, middle)], f), m)]) for f, m, at in plain(group)]
    big, few, faults = turned(against), turned(loads), []
    for k, what, unit in ((0, "force", "N"), (1, "moment", "Nm")):
        whole = sum(norm(x[k]) for x in big)
        left = sum(norm(x[k]) for x in few) if each else norm([sum(x[k][n] for x in few) for n in range(3)])
        faults += [f"{name}: {what} {'reaches' if each else 'is off by'} {left:.3g} {unit}, limit {share:.0%} of {whole:.4g} {unit}"] if left > share * whole * (1 + 1e-9) else []
    return faults


def case_faults(a, cases):
    """The loads of a stress analysis must be those of a case in loads.json, at full size and not gathered in the middle."""
    case = cases.get(a["load_case"])
    if case is None:
        return [f"{a['load_case']} is not a case in loads.json"]
    faults = [] if a.get("load_factor") == 1 else [f"load_factor is {a.get('load_factor')}, must be 1"]
    faults += equilibrium_faults(case["applied"], scaled(a["loads"], -1))
    middle = [statistics.fmean(f["at_mm"][k] for f in case["applied"]) for k in range(3)] if case["applied"] else [0, 0, 0]

    def spread(loads):  # equal sums can still hide loads that cancel or that miss the arms
        return [sum(norm(f["force_n"]) for f in loads), sum(norm(f["force_n"]) * math.dist(f["at_mm"], middle) / 1000 + norm(f["moment_nm"]) for f in loads)]
    for name, got, want in zip(("sum of all force sizes N", "sum of force x distance Nm"), spread(a["loads"]), spread(case["applied"])):
        faults += [f"{name} {got:.4g}, the case has {want:.4g}"] if got < 0.99 * want * (1 - 1e-9) else []
    faults += small_faults("inertia loads", a["inertia"] and [*a["inertia"], *scaled(case["inertia"], -1)], case["inertia"], 0.01)
    return [f"loads are not those of {a['load_case']}: {f}" for f in faults]


def near_zero_faults(a):
    """Six restraints only stop rigid motion. If they carry load, the case did not balance."""
    faults = [] if len(a["reactions"]) <= 6 else [f"{len(a['reactions'])} restraint reactions, at most 6"]
    return faults + small_faults("restraint reactions", a["reactions"], a["loads"] + a["inertia"], REACTION_SHARE, each=True)


def mesh_faults(a, limits, thickness, factor):
    """limits: {part: {kind: MPa}}."""
    if min(a["elements"], a["elements_fine"]) <= 0 or not a.get("strength"):
        return ["element counts or stresses are missing"]
    faults = [] if a["elements_fine"] >= 2 * a["elements"] else ["finer mesh needs at least twice the elements"]
    entries = [s for s in a["strength"] if s["kind"] != "combined"]
    uses = [factor * max(s["stress_mpa"], s["coarse_mpa"]) / (limits.get(s["part"], {}).get(s["kind"]) or math.inf) for s in entries]
    for s, use in zip(entries, uses):
        label = f"{s['part']} {s['kind']}"
        if use > 0.3 or use == max(uses) > 0:
            faults += off(f"{label} MPa on the coarse mesh against the finer", s["coarse_mpa"], s["stress_mpa"], MESH_CHANGE)
        if s.get("peak_mpa") is None or len(s.get("peak_at_mm") or ()) != 3 or len(s.get("at_mm") or ()) != 3:
            faults.append(f"{label}: does not say where its highest stress is")
            continue
        away, most = math.dist(s["at_mm"], s["peak_at_mm"]), thickness.get(s["part"])
        if s["stress_mpa"] > s["peak_mpa"] * 1.001:
            faults.append(f"{label}: stress {s['stress_mpa']:g} MPa is above its own highest value {s['peak_mpa']:g}")
        if (away > 0.5 or s["stress_mpa"] < 0.999 * s["peak_mpa"]) and not s.get("singular"):
            faults.append(f"{label}: read {away:.1f} mm from its peak of {s['peak_mpa']:g} MPa without saying so")
        if away > 0.5 and (not most or away > most * (1 + 1e-6)):
            faults.append(f"{label}: read {away:.1f} mm from its peak, at most one thickness ({most} mm) is allowed")
    return faults


def hand_faults(by_fea, wants):
    """wants: {quantity: {part: (least, most, tolerance)}}, worked out here. The tolerance is never taken from less than a third of the
    largest value of that quantity in the case, so an unloaded arm needs no exact match."""
    faults = []
    for what, parts in wants.items():
        floor = max(most for _, most, _ in parts.values()) / 3
        for part, (least, most, tolerance) in parts.items():
            got = by_fea.get(what, {}).get(part)
            if got is None:
                faults.append(f"by_fea gives no {what} for {part}")
            elif not least - tolerance * max(least, floor) - 1e-9 <= got <= most + tolerance * max(most, floor) + 1e-9:
                between = f"{most:.4g}" if least == most else f"{least:.4g} to {most:.4g}"
                faults.append(f"{part}: {what} is {got:.4g} in the stress model, {between} by hand, {tolerance:.0%} allowed")
    return faults


def told_faults(a, floors):
    """The reported stress of a tube cannot be below what its bending moment alone gives. floors: {part: MPa}."""
    most = collections.defaultdict(float)
    for s in a.get("strength", []):
        if s["kind"] in ("axial_tensile", "axial_compressive"):
            most[s["part"]] = max(most[s["part"]], s["stress_mpa"])
    return [f"{n}: highest axial stress is {most[n]:.4g} MPa, its bending moment alone gives {v:.4g} MPa" for n, v in floors.items() if most[n] < (1 - HAND) * v * (1 - 1e-9)]


def thickness_faults(thickness, known, cad_parts):
    """known: {part: mm} from the design. No part is thicker than the smallest side of its box."""
    faults = [f for n, mm in known.items() for f in (off(f"{n} thickness mm", thickness[n], mm, 0.01) if n in thickness else [f"no thickness for {n}"])]
    least = {p["name"]: min(b - a for a, b in zip(*p["box_mm"])) for p in cad_parts}
    return faults + [f"{n} is not in the CAD" if n not in least else f"{n} thickness {mm:g} mm does not fit its box" for n, mm in thickness.items()
                     if not 0 < mm <= least.get(n, 0) + 0.5]


def allowable_faults(said, limits):
    """Strengths the stress report used, against the design files. limits: {material: {kind: MPa}}"""
    return [f"{m} {k}: {v:g} MPa was used, the design files give {limits.get(m, {}).get(k) or 0:g}" for m, kinds in said.items() for k, v in kinds.items()
            if abs(v - (limits.get(m, {}).get(k) or 0)) > 0.01 * abs(v)]


def bolt_faults(a, bolts, thickness, limits, factor, data):
    """Tension and shear together in every bolt between structural parts, and its pressure on each. bolts: from cad.json. limits: {part: {kind: MPa}}.
    data: {index of the bolt: (diameter mm, stress area mm2, tensile strength MPa or None, shear / tensile strength)}."""
    given, faults = {b["bolt"]: b for b in a.get("bolts", [])}, []
    if len(given) != len(a.get("bolts", [])):
        faults.append("a bolt is listed twice")
    if gone := [n for n in data if n not in given]:
        faults.append(f"no force for {len(gone)} of {len(data)} bolts, first {gone[0]} ({bolts[gone[0]]['size']} through {', '.join(bolts[gone[0]]['through'])})")
    if not any(b["tension_n"] or b["shear_n"] for b in given.values()):
        faults.append("the bolts carry nothing")
    for n, (d, area, strong, ratio) in data.items():
        if n not in given:
            continue
        b, label = given[n], f"bolt {n} ({bolts[n]['size']})"
        if min(b["tension_n"], b["shear_n"], *b["bearing_n"].values()) < 0:
            faults.append(f"{label}: forces must be sizes, without a sign")
        if strong:
            use = (factor * b["tension_n"] / area / strong) ** 2 + (factor * b["shear_n"] / area / strong / ratio) ** 2
            faults += [f"{label}: tension {b['tension_n']:.0f} N with shear {b['shear_n']:.0f} N uses {use:.2f} of its strength"] if use > 1 + 1e-9 else []
        for part in (t for t in bolts[n]["through"] if t in limits):
            push = b["bearing_n"].get(part)
            if push is None:
                faults.append(f"{label}: no force on {part}")
                continue
            if push > 2 * b["shear_n"] * (1 + 1e-6) + 0.01:
                faults.append(f"{label}: pushes {part} with {push:.0f} N but carries only {b['shear_n']:.0f} N in shear")
            if push and part not in thickness:
                faults.append(f"{label}: no thickness for {part}")
            elif push and limits[part].get("bearing"):
                faults += at_most(f"{label} on {part}: bearing stress x {factor:g}", factor * push / d / thickness[part], limits[part]["bearing"], "MPa")
    return faults


def strength_faults(analyses, materials, strengths, factor):
    """materials: {structural part: material in the CAD}. strengths: {material: {kind: MPa}} from the design files; {} if none is known."""
    if not analyses:
        return ["no analyses"]
    if factor < 1:
        return [f"strength_safety_factor {factor:g} is below 1"]
    faults = []
    for a in analyses:
        listed = {n: {} for n in a["parts"]}
        for s in a.get("strength", []):
            n, kind, label = s["part"], s["kind"], f"{a['name']}: {s['part']} {s['kind']}"
            if n not in listed or n not in materials:
                faults.append(f"{label}: part is not in both this analysis and the CAD")
                continue
            faults += [f"{label}: is listed twice"] if kind in listed[n] else []
            faults += [f"{label}: material is {s['material']}, in the CAD {materials[n]}"] if s["material"] != materials[n] else []
            listed[n][kind] = s
        for n, mine in listed.items():
            if n not in materials:
                continue
            material, limits, label = materials[n], strengths.get(materials[n], {}), f"{a['name']}: {n}"
            carbon, tube = bool(limits) and "yield" not in limits, "bearing" not in limits
            needed = ([*TUBE_STRENGTHS[:2], "shear", "combined"] + [k for k in TUBE_STRENGTHS[2:4] if tube and (limits.get(k) or material == "arm_tube")]) if carbon \
                else ["yield"] if limits else []
            faults += [f"{label} has no {k} stress" for k in needed if k not in mine] + ([] if mine else [f"{label} has no stress"])
            worst = {}
            for kind, s in mine.items():
                if carbon:
                    state = s.get("state_mpa") or []
                    if len(state) != 3:
                        faults.append(f"{label} {kind}: no state_mpa, so its stresses cannot be combined")
                        continue
                    worst[kind], gone = combined_index(state, limits, factor)
                    faults += [f"{label} {kind}: the design files give no {k} strength for {material}" for k in gone]
                    if kind == "combined":
                        continue
                    way = {"axial": state[:1] if tube else state[:2], "hoop": state[1:2], "shear": state[2:]}.get(kind.split("_")[0], [])
                    there = max([0.0, *(v if "tensile" in kind else -v if "compressive" in kind else abs(v) for v in way)])
                    faults += off(f"{label} {kind}: MPa", s["stress_mpa"], there, 0.01, 0.01) and [f"{label} {kind}: {s['stress_mpa']:g} MPa, but its state_mpa gives {there:g}"]
                stress = max(s["stress_mpa"], s["coarse_mpa"])
                if limits and not limits.get(kind):
                    faults.append(f"{label} {kind}: the design files give no such strength for {material}")
                elif min(s["stress_mpa"], s["coarse_mpa"]) < 0 or stress == 0 and (not carbon or material == "arm_tube" and "hoop" not in kind):
                    faults.append(f"{label} {kind}: stress must be above zero")
                elif limits:
                    faults += at_most(f"{label} {kind}: stress x {factor:g}", stress * factor, limits[kind], "MPa")
            top = max(worst.values(), default=0)
            faults += [f"{label} carries no stress"] if carbon and worst and top == 0 else []
            if "combined" in worst and worst["combined"] < 0.99 * top:
                faults.append(f"{label}: the combined point has index {worst['combined']:.3f}, another point has {top:.3f}")
            faults += [f"{label}: combined index {top:.2f}, limit 1 (each stress alone may still pass)"] if top > 1 + 1e-9 else []
    return faults


def load_case_faults(analyses, cad, wanted, left_out, load_points=()):
    """Every structural part in every case. Only a part that touches a single other part and has no outside load on it may be left out."""
    structural = [p["name"] for p in cad["parts"] if p["structural"]]
    if not structural or not wanted:
        return ["no structural parts or no load cases"]
    links = collections.defaultdict(set)
    for j in cad["joints"] + cad.get("contacts_not_joints", []):
        links[j["a"]].add(j["b"])
        links[j["b"]].add(j["a"])
    by_size = sorted((math.prod(b - a for a, b in zip(*p["box_mm"])), p["name"], p["box_mm"]) for p in cad["parts"])
    loaded = {next((n for _, n, box in by_size if box_gap(box, [at, at]) == 0), None) for at in load_points}  # the smallest part around each load
    faults = [f"{x['part']} is left out but carries an outside load" for x in left_out if x["part"] in loaded]
    faults += [f"{x['part']} is left out but joins {len(links[x['part']])} parts" for x in left_out if len(links[x["part"]]) > 1]
    faults += [f"{x['part']} is left out without a reason" for x in left_out if not x.get("why")]
    seen, needed = [a["load_case"] for a in analyses], set(structural) - {x["part"] for x in left_out}
    faults += [f"no analysis for {c}" if c not in seen else f"{seen.count(c)} analyses for {c}" for c in wanted if seen.count(c) != 1]
    for a in analyses:
        if gone := sorted(needed - set(a["parts"])):
            faults.append(f"{a['name']}: {summary([f'{n} is not covered' for n in gone], 3)}")
    return faults


def gazebo_faults(sdf_text, count):
    root = ET.fromstring(sdf_text)
    joints = {j.get("name") for j in root.iter("joint")}
    motors = [p for p in root.iter("plugin") if "MulticopterMotorModel" in p.get("name", "")]
    faults = [] if len(motors) == count else [f"{len(motors)} motor plugins, should be {count}"]
    if sorted(p.findtext("motorNumber", "") for p in motors) != [str(n) for n in range(len(motors))]:
        faults.append("motor numbers are not 0, 1, 2, ...")
    for p in motors:
        name = p.findtext("jointName", "")
        if name not in joints:
            faults.append(f"motor joint {name!r} is not in the model")
        if any(finite(p.findtext(k, "0")) <= 0 for k in ("motorConstant", "momentConstant", "maxRotVelocity")):
            faults.append(f"{name} has no thrust, torque or speed constant")
    if len({p.findtext("jointName") for p in motors}) != len(motors):
        faults.append("two motor plugins drive one joint")
    if [p.findtext("turningDirection") for p in motors].count("cw") * 2 != len(motors):
        faults.append("half the motors must turn cw and half ccw")
    return faults


def real_drone_faults(reported, drones, minutes):
    """drones: real_drones from options.json. minutes: {name: recalculated prediction}."""
    names, listed = [x["name"] for x in drones], [x["name"] for x in reported]
    faults = [f"{n} is listed {listed.count(n)} times, should be 1" for n in names if listed.count(n) != 1]
    faults += [f"{n} is not a real drone in options.json" for n in sorted(set(listed) - set(names))]
    if len(set(names)) != len(names):
        faults.append("two real drones in options.json share a name")
    used = [x for x in drones if x["use_in_test"] is True]
    aircraft = {x["name"].split(",")[0] for x in used}
    if len(used) < REAL_DRONES_MIN or len(aircraft) < REAL_AIRCRAFT_MIN:
        faults.append(f"{len(used)} flights of {len(aircraft)} aircraft in the test, needs {REAL_DRONES_MIN} of {REAL_AIRCRAFT_MIN}")
    by_name, (low, high) = {x["name"]: x for x in reported}, REAL_DRONE_RATIO
    for x in drones:
        name, mine, r = x["name"], minutes[x["name"]], by_name.get(x["name"])
        got = r["predicted_min"] if r else mine
        if r:
            faults += off(f"{name}: predicted minutes", got, mine, 0.01)
            if (r["published_min"], r["use_in_test"]) != (x["time_min"], x["use_in_test"]):
                faults.append(f"{name}: published_min or use_in_test differs from options.json")
        if x["use_in_test"] is True and not all(low <= v / x["time_min"] <= high for v in (got, mine)):
            faults.append(f"{name}: predicted / published is {got / x['time_min']:.3f} (recalculated {mine / x['time_min']:.3f}), "
                          f"must be {low:g} to {high:g}")
    return faults


REASON_VALUES = {"battery current": "pack_current_a", "battery current rating": "pack_current_a", "motor failure": "failure_ratio",
                 "hover time": "hover_min", "motor current": "hover_current_a", "no mass left": "other_mass_budget_kg"}


def differs(got, want):
    """More than 0.5% apart, and more than 0.002. A missing value only matches a missing value."""
    if isinstance(want, list):
        return not isinstance(got, list) or len(got) != len(want) or any(map(differs, got, want))
    if got is None or want is None:
        return got is not want
    return abs(got - want) > max(0.005 * abs(want), 0.002) + 1e-9


def show(value):
    return "[" + ", ".join(map(show, value)) + "]" if isinstance(value, list) else "null" if value is None else f"{value:.4f}"


def search_faults(designs, want):
    """want: {design key: recalculated values and reasons}, from expected_designs."""
    keys = [tuple(x[k] for k in SEARCH_KEY) for x in designs]
    count = collections.Counter(keys)
    faults = [f"{len(gone)} combinations are missing, first {gone[0]}"] if (gone := [k for k in want if k not in count]) else []
    faults += [f"{k} is listed {c} times" for k, c in count.items() if c > 1]
    faults += [f"{k} is not a combination in options.json" for k in count if k not in want]
    for key, x in zip(keys, designs):
        if key not in want:
            continue
        w = want[key]
        faults += [f"{key}: {v} is {show(x.get(v))}, recalculated {show(w[v])}" for v in SEARCH_VALUES if differs(x.get(v), w[v])]
        for group in ("rejected", "needs_confirmation"):
            for reason in sorted(set(x[group]) ^ set(w[group])):
                v = REASON_VALUES.get(reason)
                both = f" ({v} is {show(x.get(v))}, recalculated {show(w[v])})" if v else ""
                faults.append(f"{key}: {group} {'must not have' if reason in x[group] else 'lacks'} '{reason}'{both}")
            if len(set(x[group])) != len(x[group]):
                faults.append(f"{key}: {group} repeats a reason")
    rank = [(bool(x["rejected"]), math.inf if x.get("hover_min") is None else -x["hover_min"], k) for x, k in zip(designs, keys)]
    wrong = [b[2] for a, b in zip(rank, rank[1:]) if b < a]
    return faults + ([f"{len(wrong)} designs are out of order (ties go alphabetically), first {wrong[0]}"] if wrong else [])


# --- Checks: read the real design files, then apply rules. d has req, part, material, part_names, ev, text and unsure. ---

def same_faults(name, got, want):
    """Every value in want must be in got, within 0.1%. Whole numbers must be equal."""
    if isinstance(want, dict):
        if not isinstance(got, dict):
            return [f"{name} is missing"]
        return [f for k, v in want.items() for f in same_faults(f"{name} {k}".strip(), got.get(k), v)]
    if got is None:
        return [f"{name} is missing"]
    if got == want or isinstance(want, float) and math.isfinite(want) and abs(got - want) <= max(1e-3 * abs(want), 1e-5):
        return []
    return [f"{name} is {got:g}, recalculated {want:g}"]


def sample_faults(reported, seed, samples):
    """The samples must be the ones the seed gives; the first and last prove it."""
    wants = {"seed": seed, "count": len(samples) - 1, "order": [*SAMPLED_LOADS, *SAMPLED_JOINTS]}
    faults = [f"samples: {k} is {reported.get(k)}, should be {v}" for k, v in wants.items() if reported.get(k) != v]
    for name, mine in (("first", samples[1]), ("last", samples[-1])):
        got = reported.get(name) or []
        if len(got) != len(mine) or any(abs(a - b) > 1e-6 for a, b in zip(got, mine)):
            faults.append(f"samples: the {name} one is not what the seed gives")
    return faults


def allowance_faults(described, allowed):
    """No strength may be exceeded in the base case, nor in more samples than allowed."""
    failures = {"gear": described["gear"]["failures"], **described["root"]["failures"], "chute": described["chute"]["failures"]}
    return [f"{k} is overloaded in the base case: {v['base']:.2f} times its limit" for k, v in described["utilisation"].items() if v["base"] > 1] + \
        [f"{k} fails in {failures[k]} samples, {n} allowed" for k, n in allowed.items() if failures[k] > n] + \
        at_most("samples in which anything fails", described["union_failures"], sum(allowed.values()), "")


def budget_faults(total_kg, budget_kg, said_within):
    faults = [f"structure is {total_kg - budget_kg:.2f} kg over its mass budget ({total_kg:.2f} kg, {budget_kg:.2f} kg available)"] \
        if total_kg > budget_kg else []
    return faults + ([f"within_budget is {said_within}, should be {not faults}"] if said_within is not (not faults) else [])


def lighter_faults(total_kg, lightest_kg, what):
    """1 g covers rounding."""
    return [f"a lighter design holds: {lightest_kg:.3f} kg, not {total_kg:.3f} kg ({what})"] if total_kg > lightest_kg + 0.001 else []


def crosscheck_faults(listed, tops):
    """The structure's arm loads against the sizing loads recalculated here. tops: {case: [largest root moment for each way the case can go]}."""
    got, faults = {c["case"]: c for c in listed}, []
    for name, source in SIZING_CASES.items():
        if name not in got:
            faults.append(f"crosscheck: no {name}")
            continue
        for key in ("root_moment_nm", "loads_json_nm"):
            faults += min((off(f"crosscheck {name} {key}", got[name][key], real, 0.001) for real in tops[source]), key=len)
    return faults


def flight_run_faults(run, sim):
    faults = [f"{k} is {run.get(k)}, should be {v}" for k, v in (("seed", sim["seed"]), ("dtype", "float64")) if run.get(k) != v]
    faults += at_least("flights", run["flights"], sim["flights"], "")
    if run.get("cpu_gpu_max_difference") is None:
        return faults + ["CPU and GPU results have not been compared"]
    return faults + at_most("largest CPU to GPU difference", run["cpu_gpu_max_difference"], 1e-6, "")


def validation_faults(listed, wants):
    """The simulator's tests against known answers, judged by the answers and tolerances worked out here."""
    faults = []
    for name, (want, most) in wants.items():
        found = [v for v in listed if v["name"].startswith(name)]
        if len(found) != 1:
            faults.append(f"validation '{name}' is listed {len(found)} times, should be 1")
            continue
        v = found[0]
        if v["pass"] is not True or abs(v["value"] - v["expected"]) > v["tolerance"]:
            faults.append(f"validation '{name}' fails")
        faults += [f"validation '{name}' {k} is {v[k]:.6g}, should be {want:.6g}" for k in ("value", "expected") if abs(v[k] - want) > most]
        faults += at_most(f"validation '{name}' tolerance", v["tolerance"], most, "")
    return faults


def scenario_faults(scenarios, replay, flights, replay_flights):
    """Every scenario and quantity present, every flight counted and landed, and quantiles in order."""
    if [(s["name"], s["index"]) for s in scenarios] != [(n, k) for k, n in enumerate(SCENARIO_ORDER)]:
        return [f"scenarios are {[s['name'] for s in scenarios]}, should be {list(SCENARIO_ORDER)}"]
    faults = []
    for s in scenarios:
        name = s["name"]
        faults += [f"{name}: {s['flights']} flights, the run says {flights}"] if s["flights"] != flights else []
        faults += [f"{name}: {s.get('not_landed')} flights did not land"] if s.get("not_landed") != 0 else []
        for k in SCENARIOS[name]:
            low, m, some = k in LOWEST_COUNTS, s["metrics"].get(k, {}), replay.get(name, {}).get(k, [])
            row = [m.get(q) for q in (("min", "p0.1", "p50") if low else ("p50", "p99", "p999", "max"))]
            if None in row or row != sorted(row):
                faults.append(f"{name}: {k} quantiles are missing or out of order")
            elif len(some) != replay_flights or (min(some) < row[0] if low else max(some) > row[-1]):
                faults.append(f"{name}: {k} replay needs {replay_flights} flights within the reported extremes")
    return faults


def coverage_faults(proposed, scenarios, given):
    """The load inputs must reach at least as high as the simulation. Loads grow with each of them, so lower is covered."""
    by_name, faults = {s["name"]: s["metrics"] for s in scenarios}, []
    for name, (metric, places) in {**PROPOSED, **COVERED}.items():
        p = proposed.get(name, {})
        if (p or name in PROPOSED) and p.get("from") not in places or p and any(p.get(q) != by_name[p["from"]][metric][q] for q in ("p50", "p999", "max")):
            faults.append(f"proposed {name} is not what its scenario gives")
        if name not in COVERED:
            continue
        most, where = max((by_name[s][metric]["max"], s) for s in places)
        for what, limit in [("range to", given[name]["range"][1])] + ([("value", given[name]["value"])] if name in AT_VALUE else []):
            if most > limit:
                faults.append(f"{name} reaches {most:.4g} in {where}, above its {what} {limit:g}: "
                              "load input no longer covers the simulation")
    return faults


def opening_force_faults(entry, forces_n):
    """The parachute load input against the peak forces of every opening recalculated here."""
    least, most, (low, high) = min(forces_n), max(forces_n), entry["range"]
    return [f"parachute_opening_force_n {what} is {got:g} N, the openings recalculated here reach {real:.1f} N"
            for what, got, real, bad in (("value", entry["value"], most, entry["value"] < most), ("range top", high, most, high < most),
                                         ("range bottom", low, least, low > least)) if bad]


def unsettled(name, entry):
    """Why a load input is not confirmed, as a list of at most one text. Derived counts as unconfirmed unless it is recalculated here."""
    status = entry.get("status")
    why = "needs a source" if status != "derived" else \
        "line snatch is not included" if name == "parachute_opening_force_n" else "derived, not recalculated"
    return [] if status in SETTLED else [f"{name} ({why})"]


def nearly_faults(name, got, wants, tolerance):
    """got and wants: lists of numbers. Reports only the worst difference."""
    if len(got) != len(wants):
        return [f"{name}: {len(got)} values, should be {len(wants)}"]
    worst = max(range(len(wants)), key=lambda k: abs(got[k] - wants[k]) / abs(wants[k]))
    difference = abs(got[worst] - wants[worst]) / abs(wants[worst])
    return [f"{name} is {got[worst]:.9g}, recalculated {wants[worst]:.9g} (differs by {difference:.2g}, limit {tolerance:g})"] if difference > tolerance else []


def motor_choice(d):
    m = d.part("motor")
    faults = voltage_faults(m["bench_voltage_v"], d.part("battery_pack")["nominal_voltage_v"])
    faults += table_faults(bench(m), m["bench_voltage_v"])
    if not m.get("propeller_diameter_m"):
        faults.append("no propeller given")
    if faults:
        return faults
    rotor(m, d.req("takeoff_mass_max_kg") * G / m["count"], min(approved_densities(d.req)))  # raises Fault if beyond the table
    return []


def motor_data(d):
    m, used = d.part("motor"), d.ev("propulsion")
    return voltage_faults(used["voltage_v"], d.part("battery_pack")["nominal_voltage_v"]) + \
        off("model voltage", used["voltage_v"], m["bench_voltage_v"], 0.01) + curve_faults(used["curve"], bench(m))


def motor_rating(d):
    """ponytail: every motor carries an equal share; an off-centre centre of gravity loads some motors more."""
    if d.req("hover_within_motor_rated_thrust") is not True:
        return ["hover_within_motor_rated_thrust is not required, so this problem needs a new rule"]
    m = d.part("motor")
    return motor_rating_faults(worst_mass(d.ev("mass")["items"]), m["count"], m.get("rated_thrust_g"))


def arm_stiffness(d):
    return arm_tube_faults(d.ev("arm")["arm_tube"], d.part("arm_tube"))


def battery_size(d):
    cad, b = d.ev("cad"), d.part("battery_pack")
    if b.get("size_tolerance_mm") is None:
        return ["parts.json gives no size tolerance for battery_pack"]
    return battery_size_faults(cad["battery_packs"], cad["battery_bay"], b["size_mm"], b["size_tolerance_mm"], b["count"])


def battery_capacity(d):
    hits = re.findall(r"^\s*BAT1_CAPACITY\s+([\d.]+)", d.text(PARAMS), re.M)
    b = d.part("battery_pack")
    return battery_capacity_faults([float(h) for h in hits], b["capacity_ah"], b["count"]) if hits else ["BAT1_CAPACITY not set"]


def weight(d):
    mass, cad, options, tube = d.ev("mass"), d.ev("cad"), design_options(d), d.part("arm_tube")
    items, area = mass["items"], math.pi / 4 * (tube["outside_diameter_mm"] ** 2 - tube["inside_diameter_mm"] ** 2)
    for i in items:
        if i["part"] is None and i["name"] != "payload":
            d.material(i.get("material"))
            if not i["cad_parts"]:
                d.unsure(f"{i['name']} (volume not in the CAD)")
    d.unsure("own inertia of each part (only its upper bound is checked)")
    parts = [p for p in cad["parts"] if p["role"] != "payload"]
    return at_most("worst-case takeoff mass", worst_mass(items), d.req("takeoff_mass_max_kg"), "kg") + \
        made_mass_faults(items, parts, material_densities(d.materials, options), area) + balance_faults(mass, parts) + \
        mass_item_faults(items, {k: d.part(k) for k in d.part_names}, d.req("payload_mass_max_kg"),
                         [p["name"] for p in cad["parts"] if p["role"] != "payload" or any(p["name"] in i["cad_parts"] for i in items if i["name"] == "payload")])


def hover_minutes(d, mass_kg, avionics_w):
    m, b = d.part("motor"), d.part("battery_pack")
    power, _ = rotor(m, mass_kg * G / m["count"], hover_density(d.req))
    watts = m["count"] * power * (1 + d.req("hover_loss_allowance_pct") / 100) + d.req("payload_power_in_hover_time_w") + avionics_w
    return 60 * ENERGY_USE * b["capacity_ah"] * b["nominal_voltage_v"] * b["count"] / watts


def benchmark(d):
    """Needs only the mass list. Electronics power is the larger of the assumption and the sum of the typical powers in parts.json."""
    items, payload = d.ev("mass")["items"], d.req("benchmark_payload_kg")
    listed = sum(p["count"] * p["power_w"][0] for p in map(d.part, d.part_names) if "power_w" in p)
    avionics = max(design_options(d)["assumptions"]["avionics_power_w"]["value"], listed)
    mass_kg = worst_mass(items) - sum(i["qty"] * i["unit_mass_kg"] for i in items if i["name"] == "payload") + payload
    return at_least(f"hover with {payload:g} kg payload at {mass_kg:.2f} kg", hover_minutes(d, mass_kg, avionics), d.req("benchmark_hover_min"), "min")


def hover_time(d):
    flight = d.ev("flight")
    if d.req("hover_time_battery_state") != "new" or flight["avionics_power_w"] <= 0:
        return ["this check needs a new battery and an avionics power above zero"]
    estimate = hover_minutes(d, worst_mass(d.ev("mass")["items"]), flight["avionics_power_w"])
    return at_least("hover time", min(flight["hover_time_min"], estimate), d.req("hover_time_min"), "min") + \
        off("reported hover time against recalculated", flight["hover_time_min"], estimate, 0.05)


def flight_state(d):
    """Values shared by the motor-failure and battery-current checks."""
    flight, cad, items = d.ev("flight"), d.ev("cad"), d.ev("mass")["items"]
    m, b, volts = d.part("motor"), d.part("battery_pack"), flight["end_of_flight_voltage_v"]
    if not 0 < volts <= b["nominal_voltage_v"]:
        raise Fault(f"end-of-flight voltage {volts:g} V is not below nominal {b['nominal_voltage_v']:g} V")
    if len(cad["motors"]) != m["count"] or any(x["spin"] not in (1, -1) for x in cad["motors"]):
        raise Fault(f"CAD must list {m['count']} motors with spin 1 or -1")
    return flight, m, b, volts, cad["motors"], centre_of_mass(items), worst_mass(items) * G


def motor_failure(d):
    """With yaw held, alternating spins balance only if the centre of gravity is exactly central. The
    owner decides in motor_failure_may_yaw whether the drone may yaw; without that limit, yaw must be held."""
    _, m, _, volts, motors, cg, weight_n = flight_state(d)
    limit = max_thrust_n(m, air_density(d.req("altitude_max_m"), d.req("temperature_at_altitude_max_c")), volts)
    may_yaw, faults = d.req("motor_failure_may_yaw", False), []
    for n in range(len(motors)):
        held, free = (sum(best_balanced_thrusts(motors, cg, n, limit, y)) / weight_n for y in (False, True))
        faults += at_least(f"motor {n} failed (yaw held {held:.2f}, yaw free {free:.2f}): lift / weight",
                           free if may_yaw else held, d.req("motor_failure_lift_ratio_min"), "")
    return faults


def thrust_cases(d):
    """([(name, air density, thrust of each motor)], faults) for hover and each motor failed, in all approved air."""
    _, m, _, volts, motors, cg, weight_n = flight_state(d)
    cases, faults, may_yaw = [], [], d.req("motor_failure_may_yaw", False)
    for density in approved_densities(d.req):
        cases.append(("hover", density, [weight_n / len(motors)] * len(motors)))
        for n in range(len(motors)):
            best = best_balanced_thrusts(motors, cg, n, max_thrust_n(m, density, volts), may_yaw)
            if sum(best) < weight_n:
                faults.append(f"motor {n} failed: cannot hold the weight at {density:.3f} kg/m3")
            else:  # scaling keeps the balance
                cases.append((f"motor {n} failed", density, [t * weight_n / sum(best) for t in best]))
    return cases, faults


def battery_current(d):
    flight, m, b, volts, *_ = flight_state(d)
    rating = b.get("continuous_current_a")
    if not rating:
        return ["parts.json gives no continuous_current_a for battery_pack"]
    cases, faults = thrust_cases(d)
    for name, density, thrusts in cases:
        watts = sum(rotor(m, t, density)[0] for t in thrusts) * (1 + d.req("hover_loss_allowance_pct") / 100)
        watts += d.req("payload_power_in_hover_time_w") + flight["avionics_power_w"]
        faults += at_most(f"{name} at {density:.3f} kg/m3: pack current", watts / volts / b["count"], rating, "A")
    return faults


def motor_current(d):
    """ponytail: in hover every motor carries an equal share; an off-centre centre of gravity loads some motors more."""
    _, m, _, volts, *_ = flight_state(d)
    steady, peak = m.get("continuous_current_a"), m.get("peak_current_3s_a")
    if not steady or not peak:
        return ["parts.json gives no continuous_current_a or peak_current_3s_a for motor"]
    after_failure = peak if d.req("motor_failure_action") == "land_promptly" else min(steady, peak)
    cases, faults = thrust_cases(d)
    for name, density, thrusts in cases:
        amps = rotor(m, max(thrusts), density)[0] * (1 + d.req("hover_loss_allowance_pct") / 100) / volts
        faults += at_most(f"{name} at {density:.3f} kg/m3: motor current", amps, steady if name == "hover" else after_failure, "A")
    return faults


def vibration(d):
    """The levels are the design's own figures. Unbalance pushes sideways, so the vertical modes recalculated here cannot
    give them; that takes the lateral modes, the real mounts and a measured unbalance."""
    if d.req("vibration_limited_by_level") is not True:
        return ["vibration_limited_by_level is not required, so this problem needs a new rule"]
    limits = {k: d.req(f"vibration_max_{k}", math.inf) for k in ("flight_controller_m_s2", "payload_m_s2")}
    if open_ := [k for k, v in limits.items() if v == math.inf]:
        return [f"limit vibration_max_{k} is not decided" for k in open_]
    data, items, cad, m, tube = d.ev("arm_modes"), d.ev("mass")["items"], d.ev("cad"), d.part("motor"), d.part("arm_tube")
    faults, free_m, level = arm_tube_faults(data["arm_tube"], tube), data["free_length_mm"] / 1000, data["vibration"]
    motors = [[x / 1000 for x in p["position_mm"][:2]] for p in cad["motors"]]
    if len(motors) != m["count"] or not 0 < free_m < min(map(norm, motors)):
        return faults + [f"needs {m['count']} motors, and a free arm length above zero and less than the motor's distance from the centre"]
    clamped_hz, tip_kg = clamped_arm(tube, m["mass_kg"], free_m)
    for state in ("full", "empty"):
        s = data["states"].get(state)
        if not s or min(s["hub_mass_kg"], s["hub_roll_inertia_kg_m2"], s["hub_pitch_inertia_kg_m2"]) <= 0:
            faults.append(f"{state}: no hub mass and inertia above zero")
            continue
        hub_kg = sum(i["qty"] * i["unit_mass_kg"] for i in items if state == "full" or i["name"] != "payload") - len(motors) * tip_kg
        mine = free_modes(clamped_hz, tip_kg, hub_kg, s["hub_roll_inertia_kg_m2"], s["hub_pitch_inertia_kg_m2"], motors)
        faults += [f"{state}: {f}" for f in off("hub mass kg", s["hub_mass_kg"], hub_kg, 0.10) + mode_faults(s["modes"], mine)]
    if level["unbalance_kg_m"] <= 0 or not 0 < level["damping_ratio"] < 1:
        faults.append("propeller unbalance must be above zero, and damping between 0 and 1")
    d.unsure("vibration levels (reported by the design, not recalculated)")
    return faults + [f for k, limit in limits.items() for f in level_faults(k.removesuffix("_m_s2").replace("_", " "), level[k], limit)]


def parachute_landing(d):
    """The drawn legs first, full and without payload, then the landing calculation if there is one."""
    items, options, gear = d.ev("mass")["items"], design_options(d), d.ev("structure")["runs"][0]["gear"]

    def use(name):
        for why in unsettled(name, options["load_assumptions"][name]):
            d.unsure(why)
        return options["load_assumptions"][name]["value"]
    d.unsure("crush_strength_factor (needs a source)")
    mass, payload = worst_mass(items), sum(i["qty"] * i["unit_mass_kg"] for i in items if i["name"] == "payload")
    masses = {"full": mass, "empty": sum(i["qty"] * i["unit_mass_kg"] for i in items) - payload}  # the heavier needs more stroke, the lighter stops harder
    speeds = {k: max(use("landing_speed_m_s"), *(v for _, v, _ in parachute_descent(kg, approved_densities(d.req), use))) for k, kg in masses.items()}
    faults = crush_faults(leg_statics(gear, options, d.part("arm_tube")["outside_diameter_mm"]), masses, speeds, use("parachute_deceleration_limit_g"))
    try:
        e = d.ev("landing")
    except NoEvidence as gone:
        if faults:
            return faults + [f"no evidence yet: {gone}"]
        raise
    chute = d.part("parachute")
    if not chute:
        return faults + ["parts.json has no parachute"]
    if not 0 < e["absorber_efficiency"] < 1 or e["deceleration_g"] <= 0:
        return faults + ["absorber efficiency must be between 0 and 1, and deceleration above zero"]
    return faults + [f for density in approved_densities(d.req)
                     for f in at_most(f"landing stroke at {density:.3f} kg/m3",
                                      landing_stroke_mm(chute, mass, density, e["deceleration_g"], e["absorber_efficiency"]),
                                      e["available_stroke_mm"], "mm")]


def load_path(d):
    cad, bought = d.ev("cad"), {k: d.part(k) for k in d.part_names}
    for p in cad["parts"]:
        if p["material"]:
            d.material(p["material"])
    d.unsure("motor shape (no size in parts.json)")
    for name in filter(None, (tool_free(cad, j) for j in cad["joints"])):
        d.unsure(f"{name} (no strength data)")
    same = cad["cad_sha256"] == cad["inputs"].get(cad["cad_file"])
    return ([] if same else ["cad_sha256 is not the hash of cad_file"]) + load_path_faults(cad, {k: bought[k]["count"] for k in ("motor", "battery_pack", "arm_tube")}) + component_faults(cad, bought)


def clearances(d):
    cad, sensor = d.ev("cad"), d.part("_reference_payload")
    for k in d.part_names:
        d.part(k)
    d.unsure("parachute lines, canopy path and sensor view (reported by the design, not recalculated)")
    return clearance_faults(cad, 500 * d.part("motor")["propeller_diameter_m"], d.req("equipment_clearance_min_mm"), d.req("propeller_clearance_min_mm")) + \
        view_faults(cad["lines"], cad["view"]["half_angle_clear_deg"], sensor, [1000 * v for v in design_options(d)["structure_search"]["payload_box_m"]])


def cad_measured(d):
    """The only check of the CAD that does not trust cad.json."""
    m, cad = d.ev("measured"), d.ev("cad")
    return measured_faults(m) + report_faults(cad, m, d.req("equipment_clearance_min_mm"), d.req("propeller_clearance_min_mm"))


def service_data(d, what):
    d.unsure("service times (working guess, time them on a mock-up)")
    d.unsure("reach, clear paths and counts for service (reported by the design)")
    return d.ev("cad")["service"][what], json.loads(d.text(AIRFRAME), parse_float=finite, parse_constant=finite)["service_assumptions"]


def arm_change(d):
    s, seconds = service_data(d, "arm")
    return arm_change_faults(s, d.ev("cad"), seconds, d.req("arm_change_hex_keys_max"), d.req("arm_change_max_min"), d.req("arm_change_without_cutting_glue"))


def battery_and_electronics(d):
    s, seconds = service_data(d, "battery")
    electronics = {k for k in d.part_names if k not in NOT_ELECTRONICS}
    return battery_change_faults(s, seconds, d.req("battery_change_tools_max"), d.req("battery_change_max_min")) + \
        electronics_faults(d.ev("cad")["service"]["electronics"], d.ev("cad")["parts"], electronics, d.req("electronics_covers_to_open_max"))


def stress_model(d):
    """What the stress checks share. Loads from the sizing have other masses and landing forces than the CAD, so they cannot judge a stress."""
    data, loads, cad, options = d.ev("stress"), d.ev("loads"), d.ev("cad"), design_options(d)
    if loads.get("basis", "sizing") != "cad":
        raise Fault(f"stress.json needs loads calculated from the CAD, loads.json has basis {loads.get('basis', 'sizing')}")
    materials = {p["name"]: p["material"] or p["bought"] for p in cad["parts"] if p["structural"]}
    parts = {"arm_tube": d.part("arm_tube"), "_materials": d.materials}
    known, structure = {m: allowables(m, parts, options) for m in set(materials.values())}, d.ev("structure")["runs"][0]
    if structure["root"]["kind"] != "two_station":
        raise Fault(f"no hand calculation for a {structure['root']['kind']} arm clamp")
    return SimpleNamespace(data=data, analyses=data["analyses"], cases={c["name"]: c for c in loads["cases"]}, cad=cad, options=options, materials=materials,
                           strengths={m: k[0] for m, k in known.items()}, notes=[n for _, notes in known.values() for n in notes], root=structure["root"],
                           gear=structure["gear"], limits={n: known[m][0] for n, m in materials.items()}, thickness=data["thickness_mm"], tube=parts["arm_tube"])


def stress_geometry(d):
    s = stress_model(d)
    hub = [n for n in s.materials if n.startswith("hub_plate")]
    known = {**{n: s.root["plate_mm"] for n in hub}, **{n: s.root["web_mm"] for n in s.materials if "_web_" in n}}
    return ([] if len(hub) == 2 else [f"{len(hub)} hub plates in the CAD, should be 2"]) + arm_tube_faults(s.data["arm_tube"], s.tube) + \
        thickness_faults(s.thickness, known, s.cad["parts"]) + mesh_volume_faults(s.analyses, s.cad)


def each_analysis(analyses, rule):
    return [f"{a['name']}: {f}" for a in analyses for f in rule(a)] if analyses else ["no analyses"]


def equilibrium(d):
    s = stress_model(d)
    return each_analysis(s.analyses, lambda a: equilibrium_faults(a["loads"] + a["inertia"], a["reactions"]) + near_zero_faults(a) + case_faults(a, s.cases))


def hand_values(s, name, loads, body, leg):
    """{quantity: {part: (least, most, tolerance)}} for one load case, by hand from its outside loads."""
    root, wants, tube = s.root, collections.defaultdict(dict), s.tube
    area, z, _, _ = tube_section(tube["outside_diameter_mm"], tube["inside_diameter_mm"])
    outer, width, block = root["outer_radius_m"], root["station_width_mm"], tube["outside_diameter_mm"] + 2 * s.options["structure_search"]["clamp"]["crown_mm"]
    pitch = 1000 * (outer - root["inner_radius_m"]) - width
    for p in (p for p in s.cad["parts"] if p["role"] == "arm_tube"):
        x, y = (v / math.hypot(*p["centre_mm"][:2]) for v in p["centre_mm"][:2])
        azimuth = math.degrees(math.atan2(y, x))
        (force, face), (_, clamp) = (arm_section(loads, body, azimuth, r, True) for r in (outer, outer - width / 2000))
        bend, upright = math.hypot(face[0] * y - face[1] * x, face[2]), abs(clamp[0] * y - clamp[1] * x)
        for what, value, tolerance in (("arm_root_moment_nm", bend, HAND_EXACT), ("arm_root_stress_mpa", 1000 * bend / z + abs(dot(force, (x, y, 0))) / area, HAND),
                                       ("clamp_couple_n", 1000 * math.hypot(upright, clamp[2]) / pitch, HAND), ("plate_chord_n", 1000 * upright / (block + root["plate_mm"]), HAND)):
            wants[what][p["name"]] = value, value, tolerance
    if name not in LANDINGS:
        return wants
    by_name = {p["name"]: p for p in s.cad["parts"]}
    low, *_, high = sorted(p["centre_mm"][2] / 1000 for n, p in by_name.items() if n.startswith("hub_plate"))
    braces = [n for n in by_name if n.startswith("leg_") and n.endswith("_brace")]
    if len(braces) != 4:
        raise Fault(f"{len(braces)} leg braces in the CAD, should be 4")
    for brace in braces:
        guide, front, side = brace.removesuffix("brace") + "guide", *(1 if by_name[brace]["centre_mm"][k] > 0 else -1 for k in (0, 1))
        foot = [sum(f[k] for f, _, at in loads if at[0] * front > 0 and at[1] * side > 0) for k in range(3)]
        pins = [[h + v * b["grip_mm"] / 2 for h, v in zip(b["head_mm"], b["direction"])] for b in s.cad["bolts"] if any(t.startswith(brace + "_end") for t in b["through"])]
        if len(pins) != 2 or guide not in by_name:
            raise Fault(f"{brace} needs a pin at each end and a guide tube called {guide}")
        pins = sorted(([side * at[1] / 1000, at[2] / 1000] for at in pins), key=lambda at: -at[1])
        wants["brace_force_n"][brace] = *brace_range(leg, (side * foot[1], foot[2]), pins, high, low), HAND
        if name == "hard_landing_forward":  # the runner ties two feet together, so hub and foot share the moment; only the sum follows from statics
            whole = abs(foot[0]) * (low - leg.foot[2])
            wants["leg_bending_nm at hub plus foot"][guide] = whole, whole, HAND
    return wants


def mesh_quality(d):
    s = stress_model(d)
    body, leg = cad_body(d.ev("mass")["items"]), leg_statics(s.gear, s.options, s.tube["outside_diameter_mm"])
    size = s.options["structure_data"]["leg_tubes"].get(s.gear["guide"]) or s.options["arm_tubes"][s.gear["guide"]]

    def stress_of(moment_nm, t):
        return 1000 * moment_nm / tube_section(t["outside_diameter_mm"], t["inside_diameter_mm"])[1]

    def rule(a):
        if a["load_case"] not in s.cases:
            return [f"{a['load_case']} is not a case in loads.json"]
        by_fea, wants = a.get("by_fea") or {}, hand_values(s, a["load_case"], plain(s.cases[a["load_case"]]["applied"]), body, leg)
        bent = by_fea.get("leg_bending_nm", {})
        floors = {**{n: stress_of(v, s.tube) for n, (v, _, _) in wants["arm_root_moment_nm"].items()}, **{n: stress_of(v["hub"], size) for n, v in bent.items()}}
        return mesh_faults(a, s.limits, s.thickness, d.req("strength_safety_factor")) + \
            hand_faults({**by_fea, "leg_bending_nm at hub plus foot": {n: v["hub"] + v["foot"] for n, v in bent.items()}}, wants) + told_faults(a, floors)
    return each_analysis(s.analyses, rule)


def strength(d):
    if d.req("stress_within_allowable") is not True:
        return ["stress_within_allowable is not required, so this problem needs a new rule"]
    s, bolts, data, factor = stress_model(d), d.ev("cad").get("bolts", []), {}, d.req("strength_safety_factor")
    for m in s.strengths:
        if m in d.materials:
            d.material(m)
    for why in [*s.notes, "bolt preload, clamp slip and glued joints (not in the stress model)"]:
        d.unsure(why)
    for x in (x for a in s.analyses for x in a.get("strength", []) if x["kind"].startswith("hoop") and x["stress_mpa"] == 0):
        d.unsure(f"hoop stress in {s.materials.get(x['part'])} (not given by the stress model)")
    table = s.options["structure_data"]["bolts"]
    for n, b in enumerate(bolts):
        if sum(t in s.materials for t in b["through"]) > 1:
            size, grade = b["size"].split()[0], b.get("grade")
            strong = d.material(f"steel_bolt_{grade.replace('.', '_')}").get("bolt_tensile") if grade else None
            if grade and not strong:
                return [f"parts.json gives no bolt_tensile strength for grade {grade}"]
            if not grade:
                d.unsure(f"{b['size']} (no strength data)")
            data[n] = float(size[1:]), table[size]["tensile_area_mm2"], strong, table["shear_to_tensile_ratio"][grade] if grade else None
    if not data:
        return ["cad.json lists no bolts between structural parts"]
    return allowable_faults(s.data.get("allowables_mpa", {}), s.strengths) + strength_faults(s.analyses, s.materials, s.strengths, factor) + \
        each_analysis(s.analyses, lambda a: bolt_faults(a, bolts, s.thickness, s.limits, factor, data))


def load_cases(d):
    s = stress_model(d)
    for x in s.data.get("left_out", []):
        d.unsure(f"{x['part']} (left out of the stress model)")
    return load_case_faults(s.analyses, s.cad, [*CAD_LOADS, *(n for n in s.cases if n not in CAD_LOADS)], s.data.get("left_out", []),
                            [f["at_mm"] for c in s.cases.values() for f in c["applied"]])


def gazebo_motors(d):
    return gazebo_faults(d.text(SDF), d.part("motor")["count"])


def design_options(d):
    return json.loads(d.text(OPTIONS), parse_float=finite, parse_constant=finite)


def real_drones(d):
    data, options = d.ev("search"), design_options(d)
    return real_drone_faults(data["real_drone_test"], options["real_drones"],
                             real_drone_minutes(options, 1 + d.req("hover_loss_allowance_pct") / 100))


def design_search(d):
    runs, options = d.ev("search")["runs"], design_options(d)
    masses = [d.req("takeoff_mass_max_kg"), options["assumptions"]["what_if_takeoff_mass_kg"]["value"]]
    if [r["takeoff_mass_kg"] for r in runs] != masses:
        return [f"runs are at {[r['takeoff_mass_kg'] for r in runs]} kg, should be {masses}"]
    return [f"{mass:g} kg: {f}" for r, mass in zip(runs, masses)
            for f in search_faults(r["designs"], expected_designs(options, d.req, mass))]


def chosen_design(d):
    options, faults, names, counts = design_options(d), [], {}, {}
    fractions = options["assumptions"]["unknown_mass_tolerance_fraction"]["value"]
    for key, group, kind in (("motor", "motors", "motor"), ("battery_pack", "batteries", "battery"), ("arm_tube", "arm_tubes", "arm_tube")):
        p = d.part(key)
        names[key], counts[key], option = p.get("option"), p.get("count"), options[group].get(p.get("option"))
        if option is None:
            faults.append(f"{key} option {p.get('option')} is not in options.json")
            continue
        faults += [f"{key} {f}" for f in choice_faults(p, option) + (test_table_faults(p, option) if key == "motor" else [])]
        unit_kg = option.get("mass_kg", 1.0)  # a tube has no unit mass, so compare its fraction
        if option.get("mass_tolerance_kg") is None and (supplier_mass_tolerance(p, unit_kg) or 0) < fractions[kind] * unit_kg - 1e-9:
            faults.append(f"{key} mass tolerance is missing or below the {fractions[kind]:.0%} assumed in options.json")
    if counts["motor"] != counts["arm_tube"]:
        faults.append(f"{counts['motor']} motors on {counts['arm_tube']} arm tubes")
    run = d.ev("search")["runs"][0]
    if run["takeoff_mass_kg"] != d.req("takeoff_mass_max_kg"):
        faults.append(f"first search run is at {run['takeoff_mass_kg']} kg, the limit is {d.req('takeoff_mass_max_kg')} kg")
    return faults + accepted_faults(run["designs"], (names["motor"], counts["motor"], names["battery_pack"], counts["battery_pack"], names["arm_tube"]))


def sizing_body(d, options, use):
    """What tip_loads needs to know about the drone before a CAD exists."""
    a, m, tube = {k: v["value"] for k, v in options["assumptions"].items()}, d.part("motor"), d.part("arm_tube")
    radius_m, root_m = tip_gap_radius(m["propeller_diameter_m"], m["count"], a["tip_gap_min_fraction_of_diameter"]), a["arm_root_radius_m"]
    return d.req("takeoff_mass_max_kg"), m["mass_kg"], tube["mass_kg_per_m"] * (radius_m - root_m), root_m, radius_m, m["count"], \
        use("centre_inertia_kg_m2"), use("other_mass_centre_height_m")


def load_balance(d):
    data, options, m = d.ev("loads"), design_options(d), d.part("motor")
    a, given = {k: v["value"] for k, v in options["assumptions"].items()}, {**options["structure_search"]["sampled"], **options["load_assumptions"]}
    from_cad = {"sizing": False, "cad": True}.get(data.get("basis", "sizing"))
    if from_cad is None:
        return [f"basis is {data['basis']}, must be sizing or cad"]

    def value(name):
        return given.get(name, {}).get("value")

    def use(name):
        for why in unsettled(name, given.get(name, {})):
            d.unsure(why)
        return value(name)

    names, count, clamp_m = CAD_LOADS if from_cad else LOADS, m["count"], a["arm_clamp_end_radius_m"]
    radius_m = tip_gap_radius(m["propeller_diameter_m"], count, a["tip_gap_min_fraction_of_diameter"])
    if from_cad:
        frame = json.loads(d.text(AIRFRAME), parse_float=finite, parse_constant=finite)["values"]
        d.unsure(f"forward landing drag of {FORWARD_DRAG:g} x the vertical load (from the contract, not in a design file)")
        body, leg = cad_body(d.ev("mass")["items"]), leg_statics(d.ev("structure")["runs"][0]["gear"], options, d.part("arm_tube")["outside_diameter_mm"])
        riser, spots = [v / 1000 for v in d.ev("cad")["lines"]["riser_mm"]], frame["lug_positions"]["value"]
        pin_z = riser[2] - max(r for r, _ in spots) / 1000 * math.tan(math.radians(frame["parachute_line_angle"]["value"]))  # the longest line has this angle
        lugs = [(r / 1000 * math.cos(math.radians(w)), r / 1000 * math.sin(math.radians(w)), pin_z) for r, w in spots]
        lever = math.hypot(*body.motors[0][:2]) - clamp_m, body.motors[0][2]
        mass_kg, want = body.kg, cad_loads(body, m, radius_m, d.req, value, leg, lugs, riser)
    else:
        body = sizing_body(d, options, use)
        lever = radius_m - clamp_m, 0.0
        mass_kg, want = body[0], expected_loads(body[0], m, radius_m, d.req, use)
    faults = off("takeoff_mass_kg", data["takeoff_mass_kg"], mass_kg, 1e-6 if from_cad else 0)
    for name, mine in (("arm_radius_m", radius_m), ("clamp_end_radius_m", clamp_m), ("lever_m", radius_m - clamp_m)):
        faults += off(name, data["geometry"][name], mine, 0.01)

    listed = [c["name"] for c in data["cases"]]
    faults += [f"case {n} is listed {listed.count(n)} times, should be 1" for n in names if listed.count(n) != 1]
    faults += [f"no case for {c}" for c in LOAD_CASES if c not in {x["load_case"] for x in data["cases"]}]
    for c in data["cases"]:
        name, found, every = c["name"], [], c["applied"] + c["inertia"]
        for x in c["assumptions"]:
            use(x)
        if name in names:
            found += [f"load_case is {c['load_case']}, should be {names[name][0]}"] if c["load_case"] != names[name][0] else []
            found += [f"does not list assumption {x}" for x in names[name][1] if x not in c["assumptions"]]
        # Weight may be listed on either side, so the other side may be empty.
        found += equilibrium_faults(c["applied"], c["inertia"] or [{"force_n": [0] * 3, "moment_nm": [0] * 3, "at_mm": [0] * 3}])
        found += arm_load_faults(c["arms"], count, *lever)
        if name in want and from_cad:
            found += min((applied_faults(c["applied"], loads) + root_faults(c["arms"], loads, body, clamp_m, *lever) for loads in want[name]), key=len)
        elif name in want:
            found += min((tip_faults(c["arms"], tip_loads(loads, *body)) for loads in want[name]), key=len)
            if "centre_inertia_kg_m2" not in LOADS[name][1]:  # turning inertia also points up on some arms
                found += lift_faults(every, sum(f[2] for f, _, _ in want[name][0]))
        if name == "parachute_landing":
            found += descent_faults(c["extra"], parachute_descent(mass_kg, approved_densities(d.req), use))
        faults += [f"{name}: {f}" for f in found]
    return faults


def structure_sizing(d):
    """Recalculates every run from the design files, then searches every option for a lighter design that holds."""
    data, options, m, b, tube = d.ev("structure"), design_options(d), d.part("motor"), d.part("battery_pack"), d.part("arm_tube")
    q, given = options["structure_search"], options["load_assumptions"]
    for name in [n for n in SAMPLED_LOADS if n != "landing_one_side_share"] + [
            "rotor_inertia_kg_m2", "motor_failure_thrust_ratio", "parachute_rated_speed_m_s", "parachute_rated_mass_kg", "parachute_deceleration_limit_g"]:
        for why in unsettled(name, given[name]):
            d.unsure(why)
    d.unsure("structure_search settings (need sources)")
    materials = {k: {**v, "strengths_mpa": d.material(k)} for k, v in d.materials.items() if k in {
        "al6061_t651_plate", *(f"steel_bolt_{g.replace('.', '_')}" for g in q["clamp"]["grades"]), *(p["material"] for p in options["structure_data"]["plates"].values())}}
    key = m.get("option"), m["count"], b.get("option"), b["count"], tube.get("option")
    designs = expected_designs(options, d.req, d.req("takeoff_mass_max_kg"))
    if key not in designs:
        return ["the chosen parts are not a design in the search, so there is no mass budget"]
    budget = designs[key]["other_mass_budget_kg"] - sum(q["equipment_mass_kg"].values())
    if [r["name"] for r in data["runs"]] != list(SIZING_RUNS):
        return [f"runs are {[r['name'] for r in data['runs']]}, should be {list(SIZING_RUNS)}"]

    faults = []
    for run in data["runs"]:
        name, changed = run["name"], {**options, "structure_search": {**q}, "load_assumptions": {**given}}
        if held := SIZING_RUNS[name]:
            group = changed["load_assumptions"] if held in given else changed["structure_search"]
            entry = given[held] if held in given else q["sampled"][held]
            entry = {**entry, "range": [entry["value"]] * 2}
            if held in given:
                group[held] = entry
            else:
                group["sampled"] = {**q["sampled"], held: entry}
        if name == "base_only":
            changed["structure_search"]["samples"] = 0
        s = Sizing(changed, d.req, m, b, tube, materials)
        found = []
        try:
            mine = s.describe(s.reported_design(run))
            total = mine["mass_kg"]["total"]
            found += budget_faults(total, budget, run["within_budget"]) if name == "all_ranges" else []
            found += allowance_faults(mine, s.allowed) + same_faults("", run, {**mine, "budget_kg": budget})
        except Fault as e:
            found.append(str(e))
            total = run["mass_kg"]["total"]
        limit = given["parachute_deceleration_limit_g"]["value"]
        limits = sorted({limit, *q["gear"]["deceleration_limits_g"]})
        gears = s.lightest_gears(limits)
        used = next((g for g in limits if g >= limit and gears[g]), None)
        if used is None:
            faults += [f"{name}: {f}" for f in [*found, "no landing gear holds at any limit"]]
            continue
        if run["limit_g"] != used or run["limit_needs_owner"] is not (used > limit):
            found.append(f"limit {run['limit_g']} g, needs owner {run['limit_needs_owner']}; should be {used:g} g, {used > limit}")
        if used > limit:
            d.unsure(f"parachute landing at {used:g} g needs your decision ({limit:g} g cannot be met)")
        found += at_most("parachute landing deceleration", run["gear"]["deceleration_g"], used, "g")
        said = {x["limit_g"]: x["mass_kg"] for x in run["by_limit"]}
        for g in q["gear"]["deceleration_limits_g"]:
            if g not in said or (said[g] is None) != (gears[g] is None) or gears[g] and abs(said[g] - gears[g].kg) > 0.001:
                found.append(f"lightest gear at {g} g is {said.get(g)} kg, recalculated {gears[g] and round(gears[g].kg, 3)}")
        if best := s.lightest_design(used):
            gear, frame, plug, web, plate, lug = best
            least = gear.kg + sum(frame.kg.values()) + plug[0] + web[0] + plate[0] + lug.kg
            found += lighter_faults(total, least, f"feet {gear.half_width:g} m, {gear.core} {gear.core_mm} mm, clamp {frame.outer:g} to {frame.inner:g} m, "
                                                  f"{plate[1]} {plate[2]:g} mm")
        else:
            found.append("no design holds")
        faults += [f"{name}: {f}" for f in found]
    for group, names in (("plates", [r["root"]["plate"] for r in data["runs"]]), ("leg_tubes", [q["gear"]["brace"]])):
        for n in names:
            if options["structure_data"][group].get(n, {}).get("confirmed") is not True:
                d.unsure(n)

    def value(name):
        return given[name]["value"]
    body = sizing_body(d, options, value)  # loads.json may hold the loads of the CAD, so the sizing loads are recalculated here
    lever, tips = body[4] - options["assumptions"]["arm_clamp_end_radius_m"]["value"], arm_tips(m["count"], body[4])
    tops = {name: [max(root_section(force, moment, (x / body[4], y / body[4]), lever)[0] for (force, moment), (x, y, _) in zip(tip_loads(loads, *body), tips))
                   for loads in sets] for name, sets in expected_loads(body[0], m, body[4], d.req, value).items()}
    return faults + sample_faults(data["samples"], q["seed"], structure_samples(options)) + crosscheck_faults(data["crosscheck"], tops)


def flight_sim(d):
    """Repeats the random numbers, the whole parachute scenario, the known answers and the lift after a motor failure. The other
    flights need numpy, so their results are the simulator's own."""
    data, options, m = d.ev("flight_sim"), design_options(d), d.part("motor")
    sim, given, airs = options["flight_sim"], options["load_assumptions"], approved_densities(d.req)
    radius = tip_gap_radius(m["propeller_diameter_m"], m["count"], options["assumptions"]["tip_gap_min_fraction_of_diameter"]["value"])
    d.part("battery_pack")
    d.unsure("flight_sim settings (need sources)")
    d.unsure("flights other than the parachute (reported by the simulator, not recalculated)")
    for name in ("centre_inertia_kg_m2", "other_mass_centre_height_m", "rotor_inertia_kg_m2", "parachute_drag_coefficient", "parachute_diameter_m"):
        for why in unsettled(name, given[name]):
            d.unsure(why)
    replay, flights, few = data["replay"], data["run"]["flights"], sim["replay_flights"]
    faults = flight_run_faults(data["run"], sim) + scenario_faults(data["scenarios"], replay, flights, few)
    if any("scenarios are" in f or "quantiles" in f or "replay needs" in f for f in faults):
        return faults
    faults += coverage_faults(data["proposed"], data["scenarios"], given)
    faults += validation_faults(data["validation"], expected_validation(sim, given, m, radius, d.req))

    some = zip(*(opening_flight(sim, n, airs, given, (100, 1000)) for n in range(few)))
    every = list(zip(*(opening_flight(sim, n, airs, given) for n in range(sim["flights"]))))  # all of them, even if the evidence has fewer
    faults += opening_force_faults(given["parachute_opening_force_n"], every[1])
    for k, mine, values in zip(CHUTE_METRICS, some, every):
        faults += nearly_faults(f"parachute replay {k}", replay["parachute"][k], mine, REPLAY_TOLERANCE)
        row = data["scenarios"][-1]["metrics"][k]
        faults += nearly_faults(f"parachute {k} over all flights", [row[q] for q in ("p50", "p99", "p999", "max")],
                                [quantile(values[:flights], q) for q in (0.5, 0.99, 0.999, 1)], STEP_TOLERANCE)

    after, margins, name = replay["motor_failure_landing"], [], "motor_failure_landing"
    ring = [{"position_mm": [1000 * v for v in tip], "spin": 1 if k % 2 == 0 else -1} for k, tip in enumerate(arm_tips(m["count"], radius))]
    for n, volts in enumerate(after["pack_voltage_min_v"]):
        mass, x, y, air = (flight_draw(sim, name, n, c) for c in (0, 1, 2, 22))
        limit = max_thrust_n(m, airs[int(5 * air)], volts) / between(sim["mass_kg"], mass) / G
        margins.append((m["count"] - 2) * limit)
        cg = [1000 * between(sim["cg_xy_m"], u) for u in (x, y)]
        faults += at_least(f"flight {n} after a motor failure, at its lowest voltage: balanced lift / weight",
                           sum(best_balanced_thrusts(ring, cg, 0, 1.0, True)) * limit, d.req("motor_failure_lift_ratio_min"), "")
    return faults + nearly_faults("lift margin after a motor failure", after["lift_margin"], margins, 0.001)


def line_error(d):
    """How far the drone drifts while holding its place in wind."""
    names, held = {"p99": "line_error_p99_max_m", "max": "line_error_max_m"}, ("hover_turbulence", "gust_from_mean", "gust_from_calm")
    limits = {q: d.req(k, math.inf) for q, k in names.items()}
    if open_ := [k for q, k in names.items() if limits[q] == math.inf]:
        return [f"limit {k} is not decided" for k in open_]
    d.unsure("drift in wind (reported by the simulator, not recalculated)")
    found = {s["name"]: s["metrics"]["position_error_m"] for s in d.ev("flight_sim")["scenarios"] if s["name"] in held}
    return [f"no drift for {n}" for n in held if n not in found] + \
        [f for n, row in found.items() for q, limit in limits.items() for f in at_most(f"{n}: {q} drift", row[q], limit, "m")]


CHECKS = {f.__name__: f for f in (
    motor_choice, motor_data, motor_rating, motor_current, motor_failure, battery_size, battery_capacity, battery_current, weight,
    hover_time, arm_stiffness, vibration, parachute_landing, load_path, stress_geometry, equilibrium, mesh_quality, strength,
    load_cases, load_balance, structure_sizing, flight_sim, gazebo_motors, real_drones, design_search, chosen_design,
    benchmark, clearances, cad_measured, arm_change, battery_and_electronics, line_error)}


# --- Runner ---

def run_check(check, requirements, parts, ev=evidence, text=read_text):
    """Return (faults, names of data that is not confirmed). Raises NoEvidence if a file does not exist."""
    unconfirmed, input_problems = set(), []

    def req(key, default=None):
        entry = requirements.get(key, {})
        if entry.get("value") is None:
            if default is None:
                raise Fault(f"limit {key} is not decided")
            unconfirmed.add(f"{key} (undecided)")
            return default
        if entry["status"] != "decided":
            unconfirmed.add(key)
        return entry["value"]

    def part(key):
        placeholder = "PLACEHOLDER" in parts.get(key, {}).get("notes", "")
        if parts.get(key, {}).get("confirmed") is not True or placeholder:
            unconfirmed.add(key + " (placeholder)" * placeholder)
        return parts.get(key, {})

    def material(name):
        entry = parts.get("_materials", {}).get(name, {})
        if name != "arm_tube" and entry.get("confirmed") is not True:
            unconfirmed.add(f"material {name}")
        return entry.get("strengths_mpa", {})

    def get(name):
        data, faults = ev(name)
        input_problems.extend(f for f in faults if f not in input_problems)
        return data

    names = [k for k in parts if not k.startswith("_")]
    try:
        faults = check(SimpleNamespace(req=req, part=part, material=material, materials=parts.get("_materials", {}), part_names=names, ev=get, text=text,
                                       unsure=unconfirmed.add))
    except Fault as e:
        faults = [str(e)]
    return input_problems + faults, unconfirmed


def summary(faults, most=6):
    more = f"; and {len(faults) - most} more" if len(faults) > most else ""
    return "; ".join(faults[:most]) + more


def evaluate(problems, requirements, parts, checks=CHECKS, ev=evidence, text=read_text):
    """Return {id: (state, detail)}. States are always computed, never stored."""
    by_id = {p["id"]: p for p in problems}
    if len(by_id) != len(problems):
        raise ValueError("duplicate problem id")
    for p in problems:
        if missing := [n for n in p["needs"] if n not in by_id]:
            raise ValueError(f"problem {p['id']} needs unknown problems {missing}")

    out = {}
    for i in graphlib.TopologicalSorter({p["id"]: p["needs"] for p in problems}).static_order():
        p = by_id[i]

        def waiting(*fine):
            ids = sorted(n for n in p["needs"] if out[n][0] not in fine)
            return [f"waiting on {', '.join(map(str, ids))}"] if ids else []

        def not_started(why):
            blocked = waiting("SOLVED", "PROVISIONAL")
            return ("BLOCKED" if blocked else "READY", "; ".join([why] + blocked))

        if "decide" in p:
            open_ = [k for k in p["decide"] if requirements[k]["status"] != "decided" or requirements[k]["value"] is None]
            out[i] = ("FAILING", "needs your decision: " + ", ".join(open_)) if open_ else ("SOLVED", "")
        elif "check" in p:
            try:
                faults, unconfirmed = run_check(checks[p["check"]], requirements, parts, ev, text)
            except NoEvidence as e:
                out[i] = not_started(f"no evidence yet: {e}")
                continue
            except Exception as e:
                out[i] = ("ERROR", f"{type(e).__name__}: {e}")
                continue
            why = [f"unconfirmed: {', '.join(sorted(unconfirmed))}"] if unconfirmed else []
            if faults:
                out[i] = ("FAILING", "; ".join([summary(faults)] + why))
            else:
                why += waiting("SOLVED")
                out[i] = ("PROVISIONAL", "; ".join(why)) if why else ("SOLVED", "")
        else:
            out[i] = not_started("write its check first")
    return out


def exit_code(states, limits_committed):
    if "ERROR" in states:
        return 2
    if not limits_committed:
        return 3
    return 0 if set(states) == {"SOLVED"} else 1


# --- Self-test ---

def sample_search(rows, requirements):
    """Two motors, two batteries, two tubes and seven real flights, with search evidence that matches them."""
    def req(key, default=None):
        return requirements.get(key, {"value": default})["value"]

    motor = {"mass_kg": 1.0, "mass_tolerance_kg": 0.02, "continuous_current_a": 30.0, "confirmed": True, "rated_thrust_g": [5000, 7500], "propeller_diameter_m": 0.8, "tube_mount_mm": 40.0,
             "ambient_c": [-20, 50], "bench_temperature_c": 25.0, "table_columns": ["thrust_g", "current_a", "torque_nm", "rpm"],
             "tables": [{"voltage_v": 54.0, "rows": copy.deepcopy(rows)}]}
    low = {"voltage_v": 46.0, "rows": [[r[0] * 0.8, r[1] * 0.8, r[2] * 0.8, r[3] * 0.9] for r in rows]}
    battery = {"capacity_ah": 36.0, "nominal_voltage_v": 52.0, "mass_kg": 5.0, "mass_tolerance_kg": 0.2, "continuous_current_a": 60.0, "size_mm": [200, 150, 90],
               "continuous_current_highest_claim_a": 108, "confirmed": False}
    tube = {"outside_diameter_mm": 40.0, "inside_diameter_mm": 37.0, "mass_kg_per_m": 0.3, "axial_modulus_mpa": 100000.0,
            "temperature_max_c": 135.0, "confirmed": True}
    drone = {"rotors": 6, "propeller_diameter_m": 0.8, "air_density_kg_m3": 1.2, "battery_wh": 2000.0, "energy_used_fraction": 0.9}
    options = {
        "assumptions": {k: {"value": v} for k, v in {
            "avionics_power_w": 50.0, "usable_energy_fraction": 0.8, "tip_gap_min_fraction_of_diameter": 0.1, "arm_root_radius_m": 0.16,
            "arm_clamp_end_radius_m": 0.27, "end_of_flight_voltage_v": 49.0, "thrust_voltage_exponent_if_one_table": 2.0,
            "gust_thrust_ratio": [0.6, 1.4], "unknown_mass_tolerance_fraction": {"motor": 0.02, "battery": 0.04, "arm_tube": 0.04},
            "motor_counts": [6, 8], "pack_counts": [3], "what_if_takeoff_mass_kg": 46.0, "other_mass_min_kg": 0.0}.items()},
        "motors": {"one": motor, "two": {**motor, "mass_tolerance_kg": None, "continuous_current_a": None, "tables": [low, *motor["tables"]]}},
        "batteries": {"big": battery, "small": {**battery, "capacity_ah": 30.0, "mass_tolerance_kg": None, "continuous_current_a": None}},
        "arm_tubes": {"fits": tube, "wide": {**tube, "outside_diameter_mm": 50.0, "temperature_max_c": None}},
        "load_assumptions": {k: {"value": v, "status": "sourced"} for k, v in {
            "gust_thrust_ratio": 1.4, "handling_lift_factor": 1.5, "pitch_rate_rad_s": 3.0, "rotor_inertia_kg_m2": 0.01,
            "centre_inertia_kg_m2": 0.7, "other_mass_centre_height_m": 0.1, "landing_speed_m_s": 2.0, "landing_stroke_m": 0.1,
            "absorber_efficiency": 0.8, "landing_side_load_fraction": 0.5, "parachute_rated_speed_m_s": 4.0, "parachute_rated_mass_kg": 44.0,
            "parachute_diameter_m": 5.0, "parachute_drag_coefficient": 2.0, "parachute_opening_force_n": 4000.0,
            "motor_failure_thrust_ratio": 2.0, "foot_half_length_m": 0.16, "foot_half_width_m": 0.39, "leg_height_m": 0.505,
            "landing_one_side_share": 1.0, "parachute_deceleration_limit_g": 5.0}.items()},
        "real_drones": [{**drone, "name": f"{a}, {kg} kg", "flown_mass_kg": kg, "use_in_test": kg < 30} for a, kg in
                        (("Ant", 20.0), ("Ant", 22.0), ("Ant", 24.0), ("Bee", 21.0), ("Bee", 23.0), ("Bee", 25.0), ("Bee", 35.0))]}
    minutes = real_drone_minutes(options, 1.1)
    for x in options["real_drones"]:
        x["time_min"] = round(minutes[x["name"]] / 0.95, 1)

    def rounded(v):
        return [rounded(x) for x in v] if isinstance(v, list) else round(v, 4) if isinstance(v, float) else v

    runs = []
    for mass in (44.0, 46.0):
        designs = [{**dict(zip(SEARCH_KEY, k)), **{n: rounded(v) for n, v in w.items()}}
                   for k, w in expected_designs(options, req, mass).items()]
        designs.sort(key=lambda x: (bool(x["rejected"]), -x["hover_min"], [x[k] for k in SEARCH_KEY]))
        runs.append({"takeoff_mass_kg": mass, "designs": designs})
    return options, {"runs": runs, "real_drone_test": [
        {"name": x["name"], "published_min": x["time_min"], "predicted_min": round(minutes[x["name"]], 4), "use_in_test": x["use_in_test"]}
        for x in options["real_drones"]]}


def sample_loads(options, parts, requirements):
    """Correct arm loads, with one force and moment at the centre closing the balance of each case."""
    def use(name):
        return options["load_assumptions"][name]["value"]

    def req(key):
        return requirements[key]["value"]

    def load_at(force, moment, at_m):
        return {"what": "text", "force_n": list(force), "moment_nm": list(moment), "at_mm": [1000 * v for v in at_m]}

    motor, mass, lever, cases = parts["motor"], 44.0, 0.88 - 0.27, []
    for name, sets in expected_loads(mass, motor, 0.88, req, use).items():
        tips = tip_loads(sets[0], mass, motor["mass_kg"], 0.3 * (0.88 - 0.16), 0.16, 0.88, 6, 0.7, 0.1)
        arms = [{"azimuth_deg": 60.0 * k + 30, "tip_force_n": f, "tip_moment_nm": m} for k, (f, m) in enumerate(tips)]
        for a in arms:
            a.update(zip(("root_shear_n", "root_moment_nm", "root_torsion_nm"), arm_root_loads(a, lever)))
        moments = [[x + y for x, y in zip(cross(at, f), m)] for f, m, at in sets[0]]
        rest = [[-sum(v) for v in zip(*group)] for group in ([f for f, _, _ in sets[0]], moments)]
        cases.append({"name": name, "load_case": LOADS[name][0], "formula": "text", "assumptions": list(LOADS[name][1]), "arms": arms,
                      "applied": [load_at(*x) for x in sets[0]], "inertia": [load_at(*rest, (0, 0, 0))], "extra": {}})
    airs = parachute_descent(mass, approved_densities(req), use)
    next(c for c in cases if c["name"] == "parachute_landing")["extra"] = {
        k: v for n, (_, speed, stroke) in enumerate(airs) for k, v in ((f"speed_{n}_m_s", speed), (f"stroke_{n}_mm", 1000 * stroke))}
    return {"takeoff_mass_kg": mass, "geometry": {"arm_radius_m": 0.88, "clamp_end_radius_m": 0.27, "lever_m": lever}, "cases": cases}


SAMPLE_RANGES = {"gust_thrust_ratio": [1.2, 1.6], "handling_lift_factor": [1.2, 1.8], "pitch_rate_rad_s": [1.0, 5.0], "landing_speed_m_s": [1.8, 2.2],
                 "landing_side_load_fraction": [0.2, 0.6], "landing_one_side_share": [0.6, 1.0], "parachute_opening_force_n": [500.0, 4500.0],
                 "motor_failure_thrust_ratio": [1.2, 2.0], "centre_inertia_kg_m2": [0.6, 1.2], "other_mass_centre_height_m": [-0.1, 0.1]}


def sample_structure_options():
    """Search lists short enough to try every combination by hand."""
    def spread(value, low, high):
        return {"value": value, "range": [low, high]}
    data = {
        "plates": {"metal": {"material": "al6061_t651_plate", "thickness_mm": [2.0, 4.0], "density_kg_m3": 2700.0, "modulus_mpa": 69000.0,
                             "temperature_max_c": 75.0, "confirmed": True},
                   "black": {"material": "laminate", "thickness_mm": [3.0, 4.0], "mass_kg_m2": [4.5, 6.0], "modulus_mpa": None,
                             "temperature_max_c": 110.0, "confirmed": True}},
        "bolts": {"m4": {"tensile_area_mm2": 8.78, "8.8": [4.4, 3.0]}, "m5": {"tensile_area_mm2": 14.2, "8.8": [7.2, 5.9]},
                  "shear_to_tensile_ratio": {"8.8": 0.65}},
        "composite_joint_rules": {"edge_distance_over_diameter_min": 3.0},
        "leg_tubes": {"slim": {"outside_diameter_mm": 25.0, "inside_diameter_mm": 22.0, "mass_kg_per_m": 0.17, "axial_modulus_mpa": 64000.0,
                               "axial_tensile_strength_mpa": 650.0, "confirmed": True}},
        "crushable_absorbers": {"stroke_fraction": 0.7, "hexcel_soft": [0.8, 48], "hexcel_firm": [1.8, 72]}}
    search = {
        "seed": 7, "samples": 200, "allowed_failures": {"gear": 1, "frame": 1, "plug": 1, "web": 1, "plate": 1, "chute": 1},
        "sampled": {"crush_strength_factor": spread(1.0, 0.9, 1.3), "clamp_friction": spread(0.2, 0.1, 0.3),
                    "preload_loss_fraction": spread(0.2, 0.0, 0.4), "preload_scatter_factor": spread(1.0, 0.75, 1.25)},
        "equipment_mass_kg": {"parachute": 2.5, "other": 1.0}, "carbon_bearing_mpa": 313.0, "unnotched_open_hole_factor": {"laminate": 0.6},
        "aluminium_hot_factor": 0.93, "dark_surface_extra_c": 10.0, "plate_modulus_if_missing_mpa": 44000.0,
        "tube_strength_if_missing_mpa": {"axial": 650.0, "shear": 66.0}, "steel_density_kg_m3": 7850.0, "ring_moment_factor": 0.1,
        "clamp": {"kinds": ["two_station", "long"], "outer_radius_m": [0.24, 0.27], "inner_radius_m": [0.08, 0.12], "station_width_mm": [15, 20],
                  "bolts": ["m4", "m5"], "grades": ["8.8"], "preload_fraction": [0.7, 1.0], "plug_mm": [2.0, 4.0, 5.0], "web_mm": [1.0, 2.0],
                  "crown_mm": 4.0, "bolt_gap_mm": 2.0, "hole_over_bolt": 1.1, "plate_infill_fraction": 0.25},
        "gear": {"packing": ["top", "below"], "foot_half_width_m": [0.30, 0.36], "guide_plunger": [["fits", "slim"]], "brace": "slim",
                 "core_diameter_mm": [22, 33], "stroke_m": [0.2, 0.25], "overlap_m": [0.1, 0.15], "leg_node_x_m": 0.18, "leg_node_y_m": 0.20,
                 "end_gap_m": 0.02, "guide_above_hub_max_m": 0.25, "fitting_mass_kg": 0.08, "tip_angle_min_deg": 30.0, "deceleration_limits_g": [5, 8]},
        "payload_box_m": [0.3, 0.25, 0.214], "payload_ground_clearance_m": 0.05, "mount_height_m": 0.01, "pack_gap_mm": 5.0,
        "propeller_clearance_m": 0.05,
        "chute": {"lugs": 3, "leg_angle_deg": [45, 60], "lug_mm": [3, 5], "lug_width_mm": [20, 30], "bolts": ["m4", "m5"], "grades": ["8.8"], "pin_mm": 8.0}}
    flight = {"seed": 9, "flights": 40, "replay_flights": 4, "mass_kg": [34.0, 44.0], "cg_xy_m": [-0.02, 0.02], "body_drag_area_m2": [0.2, 0.5],
              "rotor_drag_per_thrust_s_m": [0.003, 0.015], "yaw_drag_nms2": [0.03, 0.12], "turbulence_height_m": 60.0,
              "parachute": {"deploy_delay_s": [0.5, 2.5], "fill_constant": [1.0, 8.0], "area_exponent": 2.0, "start_speed_m_s": [5.0, 15.0]}}
    return {"structure_data": data, "structure_search": search, "flight_sim": flight}


def sample_sizing(options, parts, requirements, **search):
    changed = {**options, "structure_search": {**options["structure_search"], **search}}
    return Sizing(changed, lambda k, default=None: requirements[k]["value"], parts["motor"], parts["battery_pack"], parts["arm_tube"], parts["_materials"])


def sample_structure(options, parts, requirements, loads):
    """Evidence for the lightest design of every run."""
    runs = []
    key = "one", 6, "big", 3, "fits"
    budget = expected_designs(options, lambda k, default=None: requirements.get(k, {"value": default})["value"], 44.0)[key]["other_mass_budget_kg"] - 3.5
    for name, held in SIZING_RUNS.items():
        o = copy.deepcopy(options)
        if held:
            entry = o["load_assumptions"].get(held) or o["structure_search"]["sampled"][held]
            entry["range"] = [entry["value"]] * 2
        s = sample_sizing(o, parts, requirements, **({"samples": 0} if name == "base_only" else {}))
        gears = s.lightest_gears([5, 8])
        design = gear, frame, plug, web, plate, lug = s.lightest_design(8)
        mine = s.describe(design)
        runs.append({**mine, "name": name, "limit_g": 8, "limit_needs_owner": True, "budget_kg": budget, "within_budget": True,
                     "by_limit": [{"limit_g": g, "mass_kg": x and x.kg} for g, x in gears.items()],
                     "gear": {**mine["gear"], "packing": gear.packing, "foot_half_width_m": gear.half_width, "guide": gear.guide, "plunger": gear.plunger,
                              "core_grade": gear.core, "core_diameter_mm": gear.core_mm, "stroke_m": gear.stroke, "overlap_m": gear.overlap},
                     "root": {**mine["root"], "kind": frame.kind, "outer_radius_m": frame.outer, "inner_radius_m": frame.inner, "station_width_mm": frame.width,
                              "bolt": frame.bolt, "grade": frame.grade, "preload_fraction": frame.preload, "plug_mm": plug[1], "web_mm": web[1],
                              "plate": plate[1], "plate_mm": plate[2]},
                     "chute": {**mine["chute"], "leg_angle_deg": lug.angle, "lug_mm": lug.lug_mm, "lug_width_mm": lug.width, "bolt": lug.bolt, "grade": lug.grade}})
    samples = structure_samples(options)
    tops = {c["name"]: max(a["root_moment_nm"] for a in c["arms"]) for c in loads["cases"]}
    return {"runs": runs, "crosscheck": [{"case": k, "root_moment_nm": tops[v], "loads_json_nm": tops[v]} for k, v in SIZING_CASES.items()],
            "samples": {"seed": 7, "count": 200, "order": [*SAMPLED_LOADS, *SAMPLED_JOINTS], "first": list(samples[1]), "last": list(samples[-1])}}


def sample_flight_sim(options, parts, requirements):
    def req(key):
        return requirements[key]["value"]
    sim, given, m, airs = options["flight_sim"], options["load_assumptions"], parts["motor"], approved_densities(req)
    few, name, scenarios, replay = sim["replay_flights"], "motor_failure_landing", [], {}
    for n, scenario in enumerate(SCENARIO_ORDER):
        metrics = {k: {"min": 1.0, "p0.1": 1.0, "p50": 1.2} if k in LOWEST_COUNTS else {"p50": 0.8, "p99": 1.1, "p999": 1.2, "max": 1.2}
                   for k in SCENARIOS[scenario]}
        replay[scenario] = {k: [1.0] * few for k in metrics}
        scenarios.append({"name": scenario, "index": n, "flights": sim["flights"], "not_landed": 0, "metrics": metrics})
    for k, some, every in zip(CHUTE_METRICS, zip(*(opening_flight(sim, n, airs, given, (100, 1000)) for n in range(few))),
                              zip(*(opening_flight(sim, n, airs, given) for n in range(sim["flights"])))):
        replay["parachute"][k] = list(some)
        scenarios[-1]["metrics"][k] = {n: quantile(every, q) for n, q in (("p50", 0.5), ("p99", 0.99), ("p999", 0.999), ("max", 1))}
    replay[name]["pack_voltage_min_v"], margins = [48.0] * few, []
    for n in range(few):
        mass, air = (flight_draw(sim, name, n, c) for c in (0, 22))
        margins.append(4 * max_thrust_n(m, airs[int(5 * air)], 48.0) / between(sim["mass_kg"], mass) / G)
    replay[name]["lift_margin"] = margins
    scenarios[4]["metrics"]["pack_voltage_min_v"], by_name = {"min": 47.0, "p0.1": 47.0, "p50": 50.0}, {s["name"]: s["metrics"] for s in scenarios}
    wants = expected_validation(sim, given, m, tip_gap_radius(0.8, 6, 0.1), req)
    return {"run": {"flights": sim["flights"], "seed": sim["seed"], "dtype": "float64", "cpu_gpu_max_difference": 1e-9}, "scenarios": scenarios, "replay": replay,
            "validation": [{"name": f"{k}, unit", "value": v, "expected": v, "tolerance": most, "pass": True} for k, (v, most) in wants.items()],
            "proposed": {k: {**{q: by_name[places[0]][metric][q] for q in ("p50", "p999", "max")}, "from": places[0]} for k, (metric, places) in PROPOSED.items()}}


def sample_measurement(cad):
    """What measure() would return for a CAD file that agrees with cad.json."""
    names = [p["name"] for p in cad["parts"]]
    parts = [{**{k: p[k] for k in ("name", "solids", "volume_mm3", "centre_mm", "box_mm")}, "label": p["name"], "valid": True, "hole_radii_mm": [1.6] * 4}
             for p in cad["parts"]]
    pairs = [{"a": names.index(j["a"]), "b": names.index(j["b"]), "gap_mm": 0.0, "overlap_mm3": 0.0, "contact_mm2": 500.0, "holes": [[1.6, 1.7]] * 4} for j in cad["joints"]]
    pairs += [{"a": names.index(c["a"]), "b": names.index(c["b"]), "gap_mm": 10.0, "overlap_mm3": 0.0, "contact_mm2": 0.0, "holes": []} for c in cad["clearances"]]
    return copy.deepcopy({"parts": parts, "pieces": list(range(len(names))), "pairs": pairs, "discs": [[60.0, f"arm_tube{n}"] for n in range(6)]})


@functools.cache
def fixed_sample():
    """A small made-up design that passes every check. Numbers are for testing only, not for the real drone."""
    def decided(value):
        return {"value": value, "status": "decided"}

    requirements = {k: decided(v) for k, v in {
        "payload_mass_max_kg": 10.0, "takeoff_mass_max_kg": 44.0, "hover_time_min": 44.0, "gust_m_s": 15.0, "steady_wind_max_m_s": 12.0,
        "temperature_max_c": 45.0, "temperature_min_c": 0.0, "altitude_max_m": 2000.0,
        "temperature_at_altitude_max_c": 30.0, "hover_time_condition": "Delhi_216m_45C",
        "payload_power_in_hover_time_w": 100.0, "hover_loss_allowance_pct": 10.0, "hover_time_battery_state": "new", "motor_failure_lift_ratio_min": 1.1,
        "vibration_limited_by_level": True, "vibration_max_flight_controller_m_s2": 30.0, "vibration_max_payload_m_s2": 10.0,
        "motor_failure_action": "land_promptly",
        "benchmark_payload_kg": 5.0, "benchmark_hover_min": 54.0, "battery_change_tools_max": 0, "battery_change_max_min": 2.0, "arm_change_hex_keys_max": 2,
        "arm_change_max_min": 10.0, "arm_change_without_cutting_glue": True, "electronics_covers_to_open_max": 1, "equipment_clearance_min_mm": 10.0,
        "propeller_clearance_min_mm": 50.0, "line_error_p99_max_m": 2.0, "line_error_max_m": 5.0,
        "hover_within_motor_rated_thrust": True, "stress_within_allowable": True, "strength_safety_factor": 1.5}.items()}
    rows = [[2000, 3.0, 0.8, 1400], [6000, 12.0, 2.2, 2400], [8000, 18.0, 2.9, 2800], [12000, 34.0, 4.3, 3400],
            [16000, 53.0, 5.6, 3900], [20000, 76.0, 7.0, 4400]]
    parts = {
        "_about": "text", "_materials": {
            "alloy": {"strengths_mpa": {"yield": 450.0}, "density_kg_m3": 2700.0, "confirmed": True},
            "al6061_t651_plate": {"strengths_mpa": {"yield": 241.0, "shear": 186.0, "bearing": 345.0}, "modulus_mpa": 68900.0,
                                  "density_kg_m3": 2700.0, "confirmed": True},
            "steel_bolt_8_8": {"strengths_mpa": {"bolt_tensile": 800.0}, "confirmed": True},
            "laminate": {"strengths_mpa": {"axial_tensile": 430.0, "axial_compressive": 380.0}, "confirmed": True}},
        "motor": {"count": 6, "bench_voltage_v": 54.0, "bench_temperature_c": 25.0, "mass_kg": 1.0, "mass_tolerance_kg": 0.02, "option": "one",
                  "bench_table": {"columns": ["thrust_g", "current_a", "torque_nm", "rpm"], "rows": rows},
                  "propeller_diameter_m": 0.8, "rated_thrust_g": [5000, 7500], "tube_mount_mm": 40.0, "ambient_c": [-20, 50],
                  "continuous_current_a": 30.0, "peak_current_3s_a": 60.0, "confirmed": True},
        "battery_pack": {"count": 3, "capacity_ah": 36.0, "nominal_voltage_v": 52.0, "mass_kg": 5.0, "size_mm": [200, 150, 90],
                         "mass_tolerance_kg": 0.2, "size_tolerance_mm": 5.0, "continuous_current_a": 60.0,
                         "continuous_current_highest_claim_a": 108, "option": "big", "confirmed": False},
        "arm_tube": {"count": 6, "outside_diameter_mm": 40.0, "inside_diameter_mm": 37.0, "mass_kg_per_m": 0.3,
                     "axial_tensile_strength_mpa": 750.0, "axial_compressive_strength_mpa": 900.0, "hoop_tensile_strength_mpa": 300.0,
                     "hoop_compressive_strength_mpa": 450.0, "shear_strength_mpa": 60.0,
                     "axial_modulus_mpa": 100000.0, "hoop_modulus_mpa": 44000.0, "mass_tolerance_fraction": 0.04, "temperature_max_c": 135.0,
                     "option": "fits", "confirmed": True},
        "radio": {"count": 1, "mass_kg": 0.05, "mass_tolerance_kg": 0.01, "size_mm": [58, 30, 13], "power_w": [40.0, 60.0], "confirmed": True},
        "_reference_payload": {"name": "sensor", "size_mm": [247, 126, 156], "field_of_view_deg": 75, "confirmed": True},
        "parachute": {"count": 1, "size_mm": [200, 200, 250], "mass_kg": 2.0, "mass_tolerance_kg": 0.1, "descent_speed_m_s": 4.0, "at_mass_kg": 44.0,
                      "at_density_kg_m3": 1.225, "confirmed": True}}
    tube = {k: parts["arm_tube"][k] for k in ("axial_modulus_mpa", "outside_diameter_mm", "inside_diameter_mm")}

    names = [("hub", "frame")] + [(f"{r}{n}", r) for r, c in (("arm_tube", 6), ("motor", 6), ("battery_pack", 3)) for n in range(c)]
    names += [("payload_mount", "payload_mount"), ("landing_gear", "landing_gear"), ("parachute", "parachute"), ("radio", "radio")]
    solid = ("frame", "arm_tube", "payload_mount", "landing_gear")
    ring = [(math.cos(n * math.pi / 3), math.sin(n * math.pi / 3)) for n in range(6)]
    made_mm3, tube_mm3 = 6.95 / 3 / 2700e-9, math.pi / 4 * (40 ** 2 - 37 ** 2) * 700
    shapes = {"hub": ([0, 0, 0], [500, 500, 40], made_mm3), "payload_mount": ([0, 0, -100], [300, 250, 20], made_mm3),
              "landing_gear": ([0, 0, -300], [600, 700, 500], made_mm3), "parachute": ([0, 0, 250], [200, 200, 250], 1e7), "radio": ([0, 0, 95], [58, 30, 13], 22620.0)}
    shapes |= {f"motor{n}": ([880 * x, 880 * y, 50], [90, 90, 110], 3e5) for n, (x, y) in enumerate(ring)}
    shapes |= {f"arm_tube{n}": ([530 * x, 530 * y, 0], [700 * abs(x) + 40 * abs(y), 700 * abs(y) + 40 * abs(x), 40], tube_mm3) for n, (x, y) in enumerate(ring)}
    shapes |= {f"battery_pack{n}": ([0, y, 0], [205, 95, 155], 3018625.0) for n, y in enumerate((-105, 0, 105))}

    def part(name, role):
        centre, size, volume = shapes[name]
        return {"name": name, "role": role, "structural": role in solid, "solids": 1, "volume_mm3": volume, "centre_mm": centre,
                "box_mm": [[c - w / 2 for c, w in zip(centre, size)], [c + w / 2 for c, w in zip(centre, size)]],
                "material": "alloy" if role in ("frame", "payload_mount", "landing_gear") else None,
                "bought": None if role in ("frame", "payload_mount", "landing_gear") else role}
    cad = {"inputs": {"cad/x.step": "abc"}, "cad_file": "cad/x.step", "cad_sha256": "abc", "frame": "hub", "parts": [part(*n) for n in names],
           "joints": [{"a": n, "b": n.replace("motor", "arm_tube") if r == "motor" else "hub", "type": "clamped" if r == "arm_tube" else "bolted",
                       "bolt": "m3", "grade": "12.9", "fasteners": 4, "contact_area_mm2": 500.0, "gap_mm": 0.0} for n, r in names[1:]],
           "overlaps": [], "pairs_checked": 190,
           "battery_packs": [{"center_mm": [0, y, 0], "size_mm": [200, 90, 150]} for y in (-105, 0, 105)],
           "battery_bay": {"min_mm": [-110, -160, -80], "max_mm": [110, 160, 80]},
           "motors": [{"position_mm": [880 * x, 880 * y, 100], "spin": 1 if n % 2 else -1} for n, (x, y) in enumerate(ring)],
           "clearances": [{"a": f"battery_pack{n}", "b": f"battery_pack{n + 1}", "gap_mm": 10.0} for n in (0, 1)],
           "service": {"battery": {"tools": [], "covers_removed": 0, "path_clear": True, "direction": "+z", "straps": 3, "plugs": 3, "minutes": 2.0},
                       "arm": {"hex_keys_mm": [2.5, 4], "screws": 8, "plugs": 3, "glue_cut": False, "key_paths_clear": True, "minutes": 6 + 1 / 3},
                       "electronics": {"radio": {"covers_removed": 1}}},
           "lines": {"parachute_line_gap_mm": 5.0, "canopy_path_gap_mm": 5.0}, "view": {"half_angle_clear_deg": 40.0}}

    def item(name, key, qty, unit, tolerance, *roles, **extra):
        mine = [n for n, r in names if r in roles]
        at = [shapes[n][0] for n in mine] if len(mine) == qty else [[0, 0, -200.0]]
        half = shapes[mine[0]][1] if len(mine) == qty else [300, 250, 200]
        own = [unit * (sum(h * h for h in half) - h2 * h2) / 12e6 for h2 in half]
        return {"name": name, "part": key, "qty": qty, "unit_mass_kg": unit, "tolerance_kg": tolerance, "cad_parts": mine,
                "position_mm": [round(statistics.fmean(p[k] for p in at), 9) + 0.0 for k in range(3)], "positions_mm": at, "own_inertia_kg_m2": own, **extra}
    items = [item("payload", None, 1, 10.0, 0), item("motors", "motor", 6, 1.0, 0.02, "motor"),
             item("batteries", "battery_pack", 3, 5.0, 0.2, "battery_pack"),
             item("arms", "arm_tube", 6, 0.21, 0.01, "arm_tube", length_m=0.7), item("chute", "parachute", 1, 2.0, 0.1, "parachute"),
             item("frame", None, 1, 6.95, 0.49, "frame", "payload_mount", "landing_gear", material="alloy", volume_mm3=3 * made_mm3, density_kg_m3=2700.0,
                  position_mm=[0, 0, -400 / 3], positions_mm=[[0, 0, -400 / 3]]),
             item("radio", "radio", 1, 0.05, 0.01, "radio")]
    total, centre, inertia = mass_properties(items)
    mass = {"items": items, "total_kg": total, "worst_case_kg": worst_mass(items), "centre_of_mass_mm": centre, "inertia_kg_m2": inertia}

    plugins = "".join(f'<joint name="r{n}"/><plugin name="x::MulticopterMotorModel"><jointName>r{n}</jointName>'
                      f"<motorNumber>{n}</motorNumber><turningDirection>{'cw' if n % 2 else 'ccw'}</turningDirection>"
                      "<motorConstant>9e-4</motorConstant><momentConstant>0.04</momentConstant>"
                      "<maxRotVelocity>440</maxRotVelocity></plugin>" for n in range(6))
    options, search = sample_search(rows, requirements)
    options.update(sample_structure_options())
    for k, limits in SAMPLE_RANGES.items():
        options["load_assumptions"][k]["range"] = limits
    loads = sample_loads(options, parts, requirements)
    (clamped_hz, tip_kg), states = clamped_arm(parts["arm_tube"], 1.0, 0.7), {}
    for state, total in (("full", 41.26), ("empty", 31.26)):
        hub = {"hub_mass_kg": total - 6 * tip_kg, "hub_roll_inertia_kg_m2": 0.7, "hub_pitch_inertia_kg_m2": 0.9}
        modes = free_modes(clamped_hz, tip_kg, *hub.values(), [[x / 1000 for x in m["position_mm"][:2]] for m in cad["motors"]])
        states[state] = {**hub, "modes": [{"name": k, "frequency_hz": v} for k, v in modes.items()]}
    return {
        "req": requirements, "parts": parts, "options": options,
        "ev": {"propulsion": {"voltage_v": 54.0, "curve": [[r[0], r[1], r[3]] for r in rows]}, "arm": {"arm_tube": dict(tube)},
               "cad": cad, "mass": mass,
               "flight": {"hover_time_min": 46.0, "avionics_power_w": 50.0, "end_of_flight_voltage_v": 49.0},
               "arm_modes": {"arm_tube": dict(tube), "free_length_mm": 700.0,
                             "states": states, "vibration": {"unbalance_kg_m": 1e-4, "damping_ratio": 0.02,
                                                             "flight_controller_m_s2": 30.0, "payload_m_s2": 10.0}},
               "landing": {"available_stroke_mm": 260.0, "deceleration_g": 5.0, "absorber_efficiency": 0.9},
               "search": search, "loads": loads, "measured": sample_measurement(cad), "structure": sample_structure(options, parts, requirements, loads),
               "flight_sim": sample_flight_sim(options, parts, requirements)},
        "files": {PARAMS: "BAT1_CAPACITY 108000.0\n", SDF: f"<sdf>{plugins}</sdf>",
                  AIRFRAME: '{"service_assumptions": {"seconds_per_screw": 20, "seconds_per_plug": 10}}'}}


def sample_design():
    return copy.deepcopy(fixed_sample())


@functools.cache
def fixed_airframe():
    """The same drone with a drawn airframe: loads from the CAD and a stress model of them. Made-up numbers."""
    s = sample_design()
    options, parts, req = s["options"], s["parts"], lambda k, default=None: s["req"][k]["value"]
    options["load_assumptions"]["parachute_rated_speed_m_s"]["value"], options["load_assumptions"]["parachute_deceleration_limit_g"]["value"] = 3.0, 8.0
    parts["_materials"].update({"woven": {"strengths_mpa": {"axial_tensile": 650.0}, "confirmed": True}, "sheet": {"confirmed": True}, "guide": {
        "strengths_mpa": {k: parts["arm_tube"][f"{k}_strength_mpa"] for k in TUBE_STRENGTHS}, "confirmed": True}})
    parts["_materials"]["laminate"]["strengths_mpa"]["shear"] = 75.0
    alu, legs = "al6061_t651_plate", [(f"leg_{a}_{b}", x, y) for a, x in (("front", 1), ("rear", -1)) for b, y in (("left", 1), ("right", -1))]
    made = [("hub_plate_lower", "hub_plate", "laminate", [0, 0, -26], [600, 600, 4]), ("hub_plate_upper", "hub_plate", "laminate", [0, 0, 26], [600, 600, 4]),
            ("arm_30_web_right", "bracket", alu, [180, 80, 0], [135, 78, 48]), ("cover", "cover", "sheet", [0, 0, 130], [500, 500, 150])]
    spots = [[math.cos(math.radians(60 * k + 30)), math.sin(math.radians(60 * k + 30))] for k in range(6)]
    made += [(f"arm_{60 * k + 30}_tube", "arm_tube", None, [520 * x, 520 * y, 0], [720, 720, 40]) for k, (x, y) in enumerate(spots)]
    bolts = [{"size": "m4", "grade": "8.8", "head_mm": [150 * x, 150 * y, -30], "direction": [0, 0, 1], "grip_mm": 60, "through": ["hub_plate_lower", "hub_plate_upper"]} for x, y in spots]
    bolts.append({"size": "m4", "grade": "8.8", "head_mm": [180, 80, 12], "direction": [0, 0, 1], "grip_mm": 6, "through": ["arm_30_web_right", "hub_plate_upper"]})
    joints = [("hub_plate_upper", "cover"), ("hub_plate_upper", "arm_30_web_right"), ("hub_plate_lower", "arm_30_web_right")]
    joints += [(h, f"arm_{60 * k + 30}_tube") for k in range(6) for h in ("hub_plate_lower", "hub_plate_upper")]
    for n, x, y in legs:
        made += [(f"{n}_guide", "landing_gear", "guide", [180 * x, 240 * y, -100], [40, 160, 500]), (f"{n}_brace", "landing_gear", "woven", [180 * x, 135 * y, -170], [25, 240, 250]),
                 (f"{n}_brace_end_upper", "landing_gear", alu, [180 * x, 20 * y, -50], [22, 38, 38]), (f"{n}_brace_end_lower", "landing_gear", alu, [180 * x, 250 * y, -290], [22, 38, 38])]
        bolts += [{"size": "m5", "grade": "8.8", "head_mm": [180 * x - 6, across * y, z], "direction": [1, 0, 0], "grip_mm": 12, "through": [f"{n}_brace_end_{end}", to]}
                  for end, across, z, to in (("upper", 13, -42, "hub_plate_lower"), ("lower", 257, -300, f"{n}_guide"))]
        joints += [("hub_plate_lower", f"{n}_guide"), ("hub_plate_lower", f"{n}_brace_end_upper"), (f"{n}_brace_end_upper", f"{n}_brace"),
                   (f"{n}_brace", f"{n}_brace_end_lower"), (f"{n}_brace_end_lower", f"{n}_guide")]
    cad = {"inputs": {"x": "abc"}, "cad_file": "x", "lines": {"riser_mm": [0, 0, 700]}, "bolts": bolts, "joints": [{"a": a, "b": b} for a, b in joints],
           "parts": [{"name": n, "role": role, "structural": True, "material": m, "bought": None if m else "arm_tube", "volume_mm3": 1000.0, "centre_mm": at,
                      "box_mm": [[c - w / 2 for c, w in zip(at, size)], [c + w / 2 for c, w in zip(at, size)]]} for n, role, m, at, size in made]}

    def item(name, key, kg, tolerance, positions, own, **extra):
        return {"name": name, "part": key, "qty": len(positions), "unit_mass_kg": kg, "tolerance_kg": tolerance, "positions_mm": positions, "own_inertia_kg_m2": own, **extra}
    items = [item("motors", "motor", 1.0, 0.02, [[880 * x, 880 * y, 40] for x, y in spots], [0.01, 0.01, 0.02]), item("payload", None, 10.0, 0, [[0, 0, -140]], [0.1] * 3),
             item("arms", "arm_tube", 0.216, 0.01, [[520 * x, 520 * y, 0] for x, y in spots], [0.005, 0.005, 0.009], length_m=0.72),
             item("rest", None, 26.0, 0.8, [[3, 1, 60]], [0.6, 0.6, 0.9])]
    gear = {"core_grade": "hexcel_firm", "core_diameter_mm": 18, "foot_half_width_m": 0.36, "height_m": 0.6, "stroke_m": 0.25, "guide": "fits"}
    root = {"kind": "two_station", "outer_radius_m": 0.27, "inner_radius_m": 0.12, "station_width_mm": 15, "plate_mm": 4.0, "web_mm": 1.0}

    def value(name):
        return options["load_assumptions"][name]["value"]

    def load_at(force, moment, at_m):
        return {"force_n": list(force), "moment_nm": list(moment), "at_mm": [1000 * v for v in at_m]}
    body, leg, cases = cad_body(items), leg_statics(gear, options, 40.0), []
    pin_z = 0.7 - 0.24 * math.tan(math.radians(70))
    lugs = [(r * math.cos(math.radians(w)), r * math.sin(math.radians(w)), pin_z) for r, w in ((0.195, 52), (0.195, -52), (0.24, 180))]
    for name, sets in cad_loads(body, parts["motor"], 0.88, req, value, leg, lugs, (0, 0, 0.7)).items():
        arms, loads = [], sets[0]
        for k, (x, y) in enumerate(spots):
            force, moment = arm_section(loads, body, 60 * k + 30, 0.27, False)
            arms.append({"azimuth_deg": 60 * k + 30, "tip_force_n": force, "tip_moment_nm": [m - c for m, c in zip(moment, cross((0.61 * x, 0.61 * y, 0.04), force))]})
            arms[-1].update(zip(("root_shear_n", "root_moment_nm", "root_torsion_nm"), arm_root_loads(arms[-1], 0.61, 0.04)))
        rest = [[-sum(v) for v in zip(*group)] for group in ([f for f, _, _ in loads], [[a + b for a, b in zip(cross(at, f), m)] for f, m, at in loads])]
        cases.append({"name": name, "load_case": CAD_LOADS[name][0], "assumptions": list(CAD_LOADS[name][1]), "arms": arms, "extra": {},
                      "applied": [load_at(*x) for x in loads if any(x[0])], "inertia": [load_at(*rest, (0, 0, 0))]})
    airs = parachute_descent(body.kg, approved_densities(req), value)
    next(c for c in cases if c["name"] == "parachute_landing")["extra"] = {k: v for n, (_, v1, v2) in enumerate(airs) for k, v in ((f"speed_{n}_m_s", v1), (f"stroke_{n}_m", v2))}

    names = {p["name"]: p["material"] or p["bought"] for p in cad["parts"] if p["name"] != "cover"}
    model = SimpleNamespace(root=root, options=options, cad=cad, tube=parts["arm_tube"])
    analyses = []
    for c in cases:
        by_hand = hand_values(model, c["name"], plain(c["applied"]), body, leg)
        by_fea = {what: {n: (low + high) / 2 for n, (low, high, _) in v.items()} for what, v in by_hand.items()}
        by_fea["leg_bending_nm"] = {n: {"hub": 0.6 * v, "foot": 0.4 * v} for n, v in by_fea.pop("leg_bending_nm at hub plus foot", {}).items()}
        told = []
        for n, material in names.items():
            axial = max(20.0, 1.05 * by_fea["arm_root_stress_mpa"].get(n, 0), by_fea["leg_bending_nm"].get(n, {"hub": 0})["hub"] * 0.65)
            states = {"yield": None} if material == alu else {
                "axial_tensile": [axial, 0, 2], "axial_compressive": [-axial, 0, 2], "shear": [0, 0, 10.0], "combined": [axial if material == "laminate" else -axial, 0, 10.0]}
            if material in ("arm_tube", "guide"):
                states |= {"hoop_tensile": [0, 5.0, 0], "hoop_compressive": [0, -5.0, 0]}
            for kind, state in states.items():
                told.append({"part": n, "material": material, "kind": kind, "at_mm": [0, 0, 0], "state_mpa": state})
                if kind != "combined":
                    mpa = max(map(abs, state), default=0) if state else 50.0
                    told[-1].update(stress_mpa=mpa, coarse_mpa=0.98 * mpa, peak_mpa=mpa, peak_at_mm=[0, 0, 0])
        analyses.append({"name": c["name"], "load_case": c["name"], "load_factor": 1, "parts": list(names), "cad_sha256": "abc", "elements": 1000, "elements_fine": 4000,
                         "mesh_volume_mm3": dict.fromkeys(names, 1000.0), "loads": c["applied"], "inertia": c["inertia"], "reactions": [load_at([0] * 3, [0] * 3, [0] * 3)],
                         "by_fea": by_fea, "strength": told, "bolts": [{"bolt": n, "tension_n": 500.0, "shear_n": 200.0, "bearing_n": dict.fromkeys(b["through"], 200.0)} for n, b in enumerate(bolts)]})
    tube = {k: parts["arm_tube"][k] for k in ("axial_modulus_mpa", "outside_diameter_mm", "inside_diameter_mm")}
    thickness = {**{n: 1.5 if m == "guide" else 6.0 if m == alu else 4.0 for n, m in names.items() if "tube" not in n and "_brace" != n[-6:]}, "arm_30_web_right": 1.0}
    frame = {"values": {"lug_positions": {"value": [[195, 52], [195, -52], [240, 180]]}, "parachute_line_angle": {"value": 70}}}
    return {**s, "files": {AIRFRAME: json.dumps(frame)}, "ev": {
        "cad": cad, "mass": {"items": items}, "structure": {"runs": [{"gear": gear, "root": root}]}, "landing": s["ev"]["landing"],
        "loads": {"basis": "cad", "takeoff_mass_kg": body.kg, "geometry": {"arm_radius_m": 0.88, "clamp_end_radius_m": 0.27, "lever_m": 0.61}, "cases": cases},
        "stress": {"arm_tube": tube, "thickness_mm": thickness, "left_out": [{"part": "cover", "why": "carries only itself"}], "analyses": analyses}}}


AIRFRAME_CHECKS = ("parachute_landing", "stress_geometry", "equilibrium", "mesh_quality", "strength", "load_cases")


GONE = object()


def faults_after(check, path=(), value=None, drawn=False):
    """Change one value of the sample design, then run one check on it. drawn: on the one with an airframe and loads from its CAD."""
    s = copy.deepcopy(fixed_airframe()) if drawn or check in AIRFRAME_CHECKS else sample_design()
    if path:
        *steps, last = path
        place = s
        for k in steps:
            place = place[k]
        if value is GONE:
            del place[last]
        else:
            place[last] = value(place[last]) if callable(value) else value
    return run_check(CHECKS[check], s["req"], s["parts"], lambda n: (s["ev"][n], []),
                     {**s["files"], OPTIONS: json.dumps(s["options"])}.__getitem__)[0]


def model_table(name):
    """Read a table of numbers from the old model file without running it."""
    for node in ast.parse(read_text("model/hexacopter_model.py")).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    raise LookupError(name)


CAD, MASS, FLIGHT, STRESS = ("ev", "cad"), ("ev", "mass", "items"), ("ev", "flight"), ("ev", "stress", "analyses")
LOAD, MODES = ("ev", "loads", "cases"), ("ev", "arm_modes", "states", "full")
RUN, SEARCH = ("ev", "structure", "runs", 0), ("options", "structure_search")
SIM, FLOWN = ("ev", "flight_sim"), ("ev", "flight_sim", "scenarios")
DRONES, FIRST = ("ev", "search", "real_drone_test"), ("ev", "search", "runs", 0, "designs")

def heavier(arms, factor):
    """Scale every load on the arms, so only the comparison with the recalculated loads can notice."""
    return [{**a, **{k: [v * factor for v in a[k]] for k in ("tip_force_n", "tip_moment_nm")},
             **{k: a[k] * factor for k in ("root_shear_n", "root_moment_nm", "root_torsion_nm")}} for a in arms]


def resized(a, factor):
    """A stress analysis with loads and matching reactions of another size."""
    return {**a, "loads": scaled(a["loads"], factor), "reactions": scaled(a["reactions"], factor)}


def with_payload(evidence, item):
    """A sensor drawn in the CAD and listed under one of the mass items."""
    sensor = {**evidence["cad"]["parts"][0], "name": "sensor", "role": "payload", "material": None}
    items = [{**i, "cad_parts": [*i["cad_parts"], "sensor"]} if i["name"] == item else i for i in evidence["mass"]["items"]]
    return {**evidence, "cad": {**evidence["cad"], "parts": [*evidence["cad"]["parts"], sensor]}, "mass": {**evidence["mass"], "items": items}}


def with_pins(cad, count, size="m5 lock pin"):
    first = {**cad["joints"][0], "bolt": "m5", "grade": None}
    return {**cad, "joints": [first, *cad["joints"][1:]], "bolts": [{"size": size, "grade": None, "through": [first["a"], first["b"]]}] * count}


def moved(arms, order):
    """The same arm loads at other arms."""
    return [{**a, "azimuth_deg": arms[k]["azimuth_deg"]} for a, k in zip(arms, order)]


# (check, what to change, new value, words expected in the faults; None means it must still pass)
CASES = [
    ("motor_choice", ("parts", "motor", "bench_voltage_v"), 48.0, "test voltage"),
    ("motor_choice", ("parts", "motor", "bench_table", "rows"), [], "only 0 rows"),
    ("motor_choice", ("parts", "motor", "bench_table", "rows", 2, 1), 11.0, "does not rise"),
    ("motor_choice", ("parts", "motor", "bench_table", "rows", 5, 2), 9.0, "shaft power"),
    ("motor_choice", ("parts", "motor", "propeller_diameter_m"), None, "no propeller"),
    ("motor_choice", ("req", "takeoff_mass_max_kg", "value"), 100.0, "outside the table"),
    ("motor_data", ("ev", "propulsion", "curve"), [], "empty"),
    ("motor_data", ("ev", "propulsion", "voltage_v"), 47.5, "test voltage"),
    ("motor_data", ("ev", "propulsion", "curve", 2, 1), 18.0 * 1.02, None),
    ("motor_data", ("ev", "propulsion", "curve", 2, 1), 18.0 * 1.021, "current_a at 8000 g"),
    ("motor_data", ("ev", "propulsion", "curve", 2, 2), 2800 * 0.979, "rpm at 8000 g"),
    ("motor_rating", (*MASS, 5, "unit_mass_kg"), 9.31, None),
    ("motor_rating", (*MASS, 5, "unit_mass_kg"), 9.32, "hover thrust per motor"),
    ("motor_rating", ("parts", "motor", "rated_thrust_g"), [5000, 7000], "at most 42 kg takeoff mass"),
    ("motor_rating", ("parts", "motor", "rated_thrust_g"), GONE, "no rated_thrust_g"),
    ("motor_rating", ("parts", "motor", "rated_thrust_g"), [7500], "no rated_thrust_g"),
    ("motor_rating", ("req", "hover_within_motor_rated_thrust", "value"), False, "needs a new rule"),
    ("motor_rating", ("req", "hover_within_motor_rated_thrust"), GONE, "not decided"),
    ("motor_rating", MASS, [], "empty"),
    ("arm_stiffness", ("ev", "arm", "arm_tube", "axial_modulus_mpa"), 101000.0, None),
    ("arm_stiffness", ("ev", "arm", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus"),  # Rev 4
    ("arm_stiffness", ("ev", "arm", "arm_tube", "axial_modulus_mpa"), 98900.0, "axial_modulus"),
    ("arm_stiffness", ("ev", "arm", "arm_tube", "outside_diameter_mm"), 50.0, "outside_diameter"),
    ("arm_stiffness", ("ev", "arm", "arm_tube", "inside_diameter_mm"), 36.0, "inside_diameter"),
    ("battery_size", (*CAD, "battery_packs"), [], "0 packs"),
    ("battery_size", (*CAD, "battery_packs", 0, "size_mm"), [240, 110, 78], "is drawn"),  # Rev 4
    ("battery_size", (*CAD, "battery_packs", 0, "center_mm", 1), -94.9, "overlap at maximum"),
    ("battery_size", (*CAD, "battery_packs", 0, "center_mm"), [10, -105, 0], "pack 1 at maximum size does not fit"),  # spoiled: 10 mm out of the bay
    ("battery_size", (*CAD, "battery_bay", "max_mm", 0), 102.5, None),
    ("battery_size", (*CAD, "battery_bay", "max_mm", 0), 102.4, "does not fit"),
    ("battery_size", ("parts", "battery_pack", "size_tolerance_mm"), GONE, "no size tolerance"),
    ("battery_capacity", ("files", PARAMS), "BAT1_CAPACITY 33000.0", "should be 108000"),  # Rev 4
    ("battery_capacity", ("files", PARAMS), "# BAT1_CAPACITY 108000", "not set"),
    ("weight", ("req", "takeoff_mass_max_kg", "value"), 42.64, None),
    ("weight", ("req", "takeoff_mass_max_kg", "value"), 42.63, "worst-case takeoff mass"),
    ("weight", MASS, [], "empty"),
    ("weight", (*MASS, 0, "unit_mass_kg"), 9.0, "payload item"),
    ("weight", (*MASS, 1, "unit_mass_kg"), 0.9, "motor mass"),
    ("weight", (*MASS, 1, "qty"), 5, "motor quantity"),
    ("weight", (*MASS, 2, "tolerance_kg"), 0.1, "supplier states"),
    ("weight", (*MASS, 3), GONE, "arm_tube from parts.json is listed 0 times"),
    ("weight", (*MASS, 5, "tolerance_kg"), 0, "no tolerance"),
    ("weight", (*MASS, 5, "unit_mass_kg"), -1.0, "above zero"),
    ("weight", (*MASS, 5, "cad_parts"), ["hub", "payload_mount"], "landing_gear is in 0 mass items"),
    ("weight", (*MASS, 5, "part"), "gimbal", "not in parts.json"),
    ("weight", ("ev",), lambda e: with_payload(e, "payload"), None),
    ("weight", ("ev",), lambda e: with_payload(e, "radio"), "mass list names sensor, not in the CAD"),
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), GONE, "no mass tolerance for arm_tube"),
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), 0.01 / 0.21, None),
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), 0.048, "arm_tube tolerance 0.01 kg, supplier states"),
    ("weight", (*MASS, 5, "unit_mass_kg"), 6.95 * 1.0009, None),
    ("weight", (*MASS, 5, "unit_mass_kg"), 6.95 * 1.0011, "frame: mass kg against volume x density"),  # Rev 4 masses were typed in
    ("weight", (*MASS, 5, "material"), None, "its mass has no basis"),
    ("weight", (*MASS, 5, "volume_mm3"), GONE, "its mass has no basis"),
    ("weight", (*MASS, 5), lambda i: {**i, "density_kg_m3": 1350.0, "unit_mass_kg": 3.475}, "density 1350 kg/m3, sources for alloy give 2700"),
    ("weight", ("parts", "_materials", "alloy", "density_kg_m3"), GONE, "sources for alloy give none"),
    ("weight", (*MASS, 5), lambda i: {**i, "volume_mm3": i["volume_mm3"] / 2, "unit_mass_kg": 3.475}, "frame: volume mm3 against the CAD"),
    ("weight", (*CAD, "parts", 0, "material"), "laminate", "CAD part hub is laminate, not alloy"),
    ("weight", (*CAD, "parts", 1, "bought"), "radio", "CAD part arm_tube0 is radio, not arm_tube"),
    ("weight", MASS[:2], lambda m: {**m, "worst_case_kg": 42.3585, "items": [{**i, "tolerance_kg": 0.03 * 6.95} if i["name"] == "frame" else i for i in m["items"]]},
     None),
    ("weight", (*MASS, 5, "tolerance_kg"), 0.208, "below 3% of its mass"),
    ("weight", (*CAD, "parts", 1, "volume_mm3"), lambda v: v * 0.85, "arm_tube volume in the CAD"),
    ("weight", (*MASS, 2, "positions_mm"), lambda x: x[:2], "batteries: 2 positions for 3 pieces"),
    ("weight", (*MASS, 2, "position_mm"), [10, 0, 0], "not the middle of positions_mm"),
    ("weight", (*MASS, 4), lambda i: {**i, "position_mm": [0, 0, 252], "positions_mm": [[0, 0, 252]]}, "chute: placed 2.0 mm from its CAD parts"),
    ("weight", (*MASS, 2, "positions_mm"), [[0, -100, 0], [0, 0, 0], [0, 100, 0]], "batteries: no piece at CAD part battery_pack0"),
    ("weight", (*MASS, 1, "own_inertia_kg_m2", 0), 1.0, "motors: own inertia 1 kg m2 about x"),
    ("weight", (*MASS, 0, "own_inertia_kg_m2"), [0.1, 0.1, 0.3], "payload: own inertia"),
    ("weight", (*MASS, 0, "own_inertia_kg_m2"), [0, 0, 0], "impossible for a real body"),
    ("weight", (*MASS[:2], "total_kg"), lambda v: v * 1.0011, "total_kg"),
    ("weight", (*MASS[:2], "worst_case_kg"), lambda v: v * 0.99, "worst_case_kg"),
    ("weight", (*MASS[:2], "centre_of_mass_mm", 2), lambda v: v + 0.49, None),
    ("weight", (*MASS[:2], "centre_of_mass_mm", 2), lambda v: v + 0.51, "centre_of_mass_mm z"),
    ("weight", (*MASS[:2], "inertia_kg_m2", 0), lambda v: v * 1.0049, None),
    ("weight", (*MASS[:2], "inertia_kg_m2", 0), lambda v: v * 1.0051, "inertia_kg_m2 x"),
    ("benchmark", ("req", "benchmark_hover_min", "value"), 54.9, None),
    ("benchmark", ("req", "benchmark_hover_min", "value"), 55.0, "hover with 5 kg payload at 37.64 kg"),
    ("benchmark", ("req", "benchmark_payload_kg", "value"), 10.0, "hover with 10 kg payload at 42.64 kg"),
    ("benchmark", ("parts", "radio", "power_w"), [400.0, 400.0], "hover with 5 kg"),  # electronics drawing more than assumed
    ("benchmark", ("parts", "radio", "power_w"), [50.0, 400.0], None),
    ("benchmark", (*MASS, 5, "unit_mass_kg"), 9.0, "hover with 5 kg"),
    ("benchmark", ("req", "benchmark_hover_min"), GONE, "not decided"),
    ("benchmark", MASS, [], "empty"),
    ("clearances", (*CAD, "clearances", 0, "gap_mm"), 9.8, "reported gap 9.8 mm, but their boxes are 10.0"),
    ("clearances", ("req", "equipment_clearance_min_mm", "value"), 10.1, "gap 10.00 mm, needs 10.1 mm"),
    ("clearances", (*CAD, "clearances"), [], None),  # boxes exactly 10 mm apart need no other proof
    ("clearances", (*CAD, "parts", 13, "box_mm", 1, 1), -57.0, None),
    ("clearances", (*CAD,), lambda c: {**c, "clearances": [], "parts": [{**p, "box_mm": [p["box_mm"][0], [102.5, -57.0, 77.5]]} if p["name"] == "battery_pack0" else p
                                                                       for p in c["parts"]]}, "boxes are 9.5 mm apart and no measured gap"),
    ("clearances", (*CAD, "joints"), lambda x: [*x, {**x[0], "a": "battery_pack0", "b": "battery_pack1"}], None),
    ("clearances", (*CAD, "motors", 0, "position_mm", 2), 90.0, None),
    ("clearances", (*CAD, "motors", 0, "position_mm", 2), 89.9, "propeller 1: the box of arm_tube0 is 49.9 mm away"),
    ("clearances", (*CAD, "clearances"), lambda x: [*x, {"a": "disc0", "b": "arm_tube0", "gap_mm": 60.0}], None),
    ("clearances", (*CAD, "clearances"), lambda x: [*x, {"a": "disc0", "b": "arm_tube0", "gap_mm": 49.0}], "disc0 to arm_tube0: gap 49.00 mm, needs 50"),
    ("clearances", (*CAD, "clearances"), lambda x: [*x, {"a": "p", "b": "q", "gap_mm": 60.0}], "names no part"),
    ("clearances", (*CAD, "motors"), [], "no propeller discs"),
    ("clearances", (*CAD, "lines", "parachute_line_gap_mm"), 0, "parachute_line_gap_mm is 0 mm"),  # lines through the batteries
    ("clearances", (*CAD, "lines", "canopy_path_gap_mm"), GONE, "canopy_path_gap_mm is None"),
    ("clearances", (*CAD, "view", "half_angle_clear_deg"), 37.5, None),
    ("clearances", (*CAD, "view", "half_angle_clear_deg"), 37.4, "clear view"),
    ("clearances", ("parts", "_reference_payload", "size_mm"), [301, 126, 156], "does not fit the payload space"),
    ("cad_measured", ("ev", "measured", "parts"), [], "no solids"),
    ("cad_measured", ("ev", "measured", "pairs", 0), lambda p: {**p, "gap_mm": 0.5, "contact_mm2": 0.0}, "measured gap 0.50 mm, limit 0.1 mm"),  # spoiled: clamp moved
    ("cad_measured", ("ev", "measured", "pairs", 0), lambda p: {**p, "gap_mm": 0.5, "contact_mm2": 0.0}, "arm_tube0 + motor0 touches no part of the frame"),
    ("cad_measured", ("ev", "measured", "pairs", 0, "gap_mm"), 0.02, None),
    ("cad_measured", ("ev", "measured", "pairs", 0, "gap_mm"), 0.021, "reported gap mm 0, should be 0.021"),
    ("cad_measured", ("ev", "measured", "pairs", 0, "contact_mm2"), 520.0, None),
    ("cad_measured", ("ev", "measured", "pairs", 0, "contact_mm2"), 250.0, "reported contact mm2 500, should be 250"),
    ("cad_measured", ("ev", "measured", "pairs", 6, "holes"), [[1.6, 1.7]] * 3, "4 m3 bolts reported, 3 matching holes") ,
    ("cad_measured", ("ev", "measured", "pairs", 6, "holes"), [[1.6, 2.5]] * 4, "0 matching holes"),
    ("cad_measured", ("ev", "measured", "pairs", 0, "holes"), [], None),  # clamp bolts pass beside the tube
    ("cad_measured", (*CAD, "joints", 6), lambda j: {**j, "bolt": "m5 lock pin", "grade": None}, "4 m5 lock pin bolts reported, 0 matching holes"),
    ("cad_measured", ("ev",), lambda e: {**e, "cad": {**e["cad"], "joints": [*e["cad"]["joints"][:12], {**e["cad"]["joints"][12], "type": "strapped"}, *e["cad"]["joints"][13:]]},
                                         "measured": {**e["measured"], "pairs": [{**p, "holes": []} if k == 12 else p for k, p in enumerate(e["measured"]["pairs"])]}}, None),
    ("cad_measured", ("ev", "measured", "pairs", 0, "overlap_mm3"), 0.02, "arm_tube0 and hub overlap by 0.02 mm3"),
    ("cad_measured", ("ev", "measured", "pairs"), lambda x: x[:12] + x[13:], "battery_pack0 touches no part of the frame, nearest is battery_pack1 at 10.00 mm"),  # Rev 4
    ("cad_measured", ("ev", "measured", "pairs", 19, "gap_mm"), 9.95, "battery_pack0 to battery_pack1: measured gap 9.95 mm"),
    ("cad_measured", ("ev", "measured", "parts", 0, "solids"), 2, "hub is 2 solids"),  # Rev 4 upper hub plate
    ("cad_measured", ("ev", "measured", "parts", 0, "valid"), False, "hub is not a valid solid"),
    ("cad_measured", ("ev", "measured", "parts", 0, "volume_mm3"), lambda v: v * 1.0009, None),
    ("cad_measured", ("ev", "measured", "parts", 0, "volume_mm3"), lambda v: v * 1.0011, "hub: reported volume"),
    ("cad_measured", ("ev", "measured", "parts", 0, "centre_mm", 0), 0.2, "hub: reported centre is 0.20 mm off"),
    ("cad_measured", ("ev", "measured", "parts", 0, "box_mm", 0, 0), -251.0, "hub: reported box is 1.00 mm off"),
    ("cad_measured", ("ev", "measured", "parts", 0), lambda p: {**p, "name": "x", "label": "x"}, "x is in the CAD file but not in cad.json"),
    ("cad_measured", ("ev", "measured", "parts", 0), lambda p: {**p, "name": "x", "label": "x"}, "hub is not one shape in the CAD file"),
    ("cad_measured", ("ev", "measured", "discs", 0), [49.0, "arm_tube0"], "propeller 1 to arm_tube0: measured gap 49.00 mm"),
    ("cad_measured", ("ev", "measured", "discs"), [], "propeller discs were not all measured"),
    ("arm_change", ("req", "arm_change_max_min", "value"), 6.33, "arm change 6.33 min"),
    ("arm_change", ("req", "arm_change_hex_keys_max", "value"), 1, "hex keys 2.00"),
    ("arm_change", (*CAD, "service", "arm", "hex_keys_mm"), [], "no hex key listed"),
    ("arm_change", (*CAD, "service", "arm", "glue_cut"), True, "glue must be cut"),  # Rev 4 arms were glued into sleeves
    ("arm_change", (*CAD, "joints", 0), lambda j: {**j, "type": "bonded", "fasteners": 0}, "arm_tube0 is glued to hub"),
    ("arm_change", (*CAD, "joints", 6), lambda j: {**j, "type": "bonded", "fasteners": 0}, None),
    ("arm_change", (*CAD, "service", "arm", "key_paths_clear"), False, "cannot reach every arm bolt"),
    ("arm_change", (*CAD, "service", "arm"), lambda a: {**a, "screws": 3, "minutes": 3.0}, "counts 3 screws, one joint of an arm has 4"),
    ("arm_change", (*CAD, "service", "arm"), lambda a: {**a, "plugs": 0, "minutes": 16 / 3}, "no plug for the motor"),
    ("arm_change", (*CAD, "service", "arm", "minutes"), 5.0, "arm change minutes 5"),
    ("arm_change", (*CAD, "service", "arm"), lambda a: {**a, "screws": 14, "minutes": 10 + 1 / 3}, "arm change 10.33 min"),
    ("battery_and_electronics", (*CAD, "service", "battery", "tools"), ["hex key"], "battery change tools 1.00"),
    ("battery_and_electronics", (*CAD, "service", "battery", "path_clear"), False, "way out for a battery"),
    ("battery_and_electronics", (*CAD, "service", "battery", "direction"), "-z", "must be upward or sideways"),
    ("battery_and_electronics", (*CAD, "service", "battery", "minutes"), GONE, "gives no minutes"),
    ("battery_and_electronics", (*CAD, "service", "battery", "minutes"), 1.0, "battery change minutes 1"),
    ("battery_and_electronics", (*CAD, "service", "battery"), lambda b: {**b, "plugs": 0, "minutes": 1.0}, "at least one plug"),
    ("battery_and_electronics", (*CAD, "service", "battery"), lambda b: {**b, "straps": 4, "minutes": 7 / 3}, "battery change 2.33 min"),
    ("battery_and_electronics", (*CAD, "service", "electronics", "radio", "covers_removed"), 2, "radio: covers to open 2.00"),
    ("battery_and_electronics", (*CAD, "service", "electronics"), {}, "radio is not in the electronics list"),
    ("battery_and_electronics", (*CAD, "parts", 19), GONE, "no electronics in the CAD"),
    ("line_error", ("req", "line_error_max_m"), GONE, "limit line_error_max_m is not decided"),  # today
    ("line_error", ("req", "line_error_p99_max_m", "value"), None, "limit line_error_p99_max_m is not decided"),
    ("line_error", ("req", "line_error_p99_max_m", "value"), 1.1, None),
    ("line_error", ("req", "line_error_p99_max_m", "value"), 1.09, "hover_turbulence: p99 drift 1.10 m"),
    ("line_error", (*FLOWN, 1, "metrics", "position_error_m", "max"), 82.8, "gust_from_mean: max drift 82.80 m"),  # Rev 5 at 12 m/s
    ("line_error", FLOWN, [], "no drift for hover_turbulence"),
    ("weight", ("parts", "motor", "mass_tolerance_kg"), GONE, "no mass tolerance for motor"),
    ("weight", ("parts", "battery_pack", "mass_tolerance_kg"), None, "no mass tolerance for battery_pack"),
    ("hover_time", ("req", "hover_time_min", "value"), 46.0, None),
    ("hover_time", ("req", "hover_time_min", "value"), 46.1, "hover time 46.00"),
    ("hover_time", (*FLIGHT, "hover_time_min"), 50.0, "against recalculated"),  # right only without the loss allowance
    ("hover_time", ("req", "hover_loss_allowance_pct", "value"), 20.0, "hover time 4"),
    ("hover_time", ("req", "hover_loss_allowance_pct"), GONE, "not decided"),
    ("hover_time", (*FLIGHT, "hover_time_min"), 55.0, "against recalculated"),
    ("hover_time", (*MASS, 5, "unit_mass_kg"), 12.0, "against recalculated"),
    ("hover_time", ("req",), lambda r: {**r, "hover_time_min": {"value": 45.9, "status": "decided"}, "payload_power_in_hover_time_w":
                                        {"value": 250.0, "status": "decided"}}, "hover time 4"),  # claims 46, really less
    ("hover_time", (*FLIGHT, "avionics_power_w"), 0, "avionics"),
    ("hover_time", ("req", "hover_time_battery_state", "value"), "aged", "new battery"),
    ("hover_time", MASS, [], "empty"),
    ("motor_failure", (*FLIGHT, "end_of_flight_voltage_v"), 42.0, "motor 0 failed"),
    ("motor_failure", (*FLIGHT, "end_of_flight_voltage_v"), 58.0, "not below nominal"),
    ("motor_failure", (*CAD, "motors"), [], "must list 6 motors"),
    ("motor_failure", (*MASS, 2, "position_mm"), [1, 0, 0], "motor 0 failed (yaw held 0.00, yaw free 1."),
    ("motor_failure", ("req", "motor_failure_lift_ratio_min", "value"), 1.19, None),
    ("motor_failure", ("req", "motor_failure_lift_ratio_min", "value"), 1.20, "motor 5 failed"),
    ("battery_current", ("parts", "battery_pack", "continuous_current_a"), GONE, "no continuous_current_a"),  # today
    ("battery_current", ("parts", "battery_pack", "continuous_current_a"), 45.0, "failed at"),
    ("battery_current", ("parts", "battery_pack", "continuous_current_a"), 36.0, "hover at"),
    ("battery_current", ("parts", "battery_pack", "continuous_current_a"), 54.2, None),
    ("battery_current", ("parts", "battery_pack", "continuous_current_a"), 54.0, "failed at"),  # 49.3 A without the allowance
    ("battery_current", (*FLIGHT, "end_of_flight_voltage_v"), 35.0, "cannot hold the weight"),
    ("motor_failure", ("parts", "motor"), lambda m: {**m, "low_voltage_v": 48.0, "low_voltage_max_thrust_g": 10000}, "motor 0 failed"),
    ("motor_current", ("parts", "motor", "continuous_current_a"), GONE, "no continuous_current_a"),
    ("motor_current", ("parts", "motor", "peak_current_3s_a"), None, "peak_current_3s_a for motor"),
    ("motor_current", ("parts", "motor", "continuous_current_a"), 21.37, None),
    ("motor_current", ("parts", "motor", "continuous_current_a"), 21.36, "hover at 0.914 kg/m3: motor current"),
    ("motor_current", ("parts", "motor", "peak_current_3s_a"), 39.87, None),
    ("motor_current", ("parts", "motor", "peak_current_3s_a"), 39.86, "failed at 0.914 kg/m3: motor current"),
    ("motor_current", ("req", "motor_failure_action", "value"), "continue", "limit 30 A"),  # only landing promptly allows more
    ("motor_current", ("req", "motor_failure_action"), GONE, "not decided"),
    ("motor_current", (*FLIGHT, "end_of_flight_voltage_v"), 35.0, "cannot hold the weight"),
    ("vibration", ("req", "vibration_max_payload_m_s2", "value"), None, "limit vibration_max_payload_m_s2 is not decided"),  # today
    ("vibration", ("req", "vibration_max_flight_controller_m_s2"), GONE, "limit vibration_max_flight_controller_m_s2 is not decided"),
    ("vibration", ("req", "vibration_limited_by_level", "value"), False, "needs a new rule"),
    ("vibration", ("req", "vibration_max_payload_m_s2", "value"), 9.99, "payload vibration 10.00 m/s2, limit 9.99"),
    ("vibration", ("ev", "arm_modes", "vibration", "flight_controller_m_s2"), 30.1, "flight controller vibration"),
    ("vibration", ("ev", "arm_modes", "vibration", "payload_m_s2"), 0, "must be above zero"),
    ("vibration", ("ev", "arm_modes", "vibration", "unbalance_kg_m"), 0, "unbalance must be above zero"),
    ("vibration", ("ev", "arm_modes", "vibration", "damping_ratio"), 1.0, "damping between 0 and 1"),
    ("vibration", ("ev", "arm_modes", "vibration"), GONE, "KeyError"),
    ("vibration", (*MODES, "modes", 1, "frequency_hz"), lambda v: v * 1.099, None),
    ("vibration", (*MODES, "modes", 1, "frequency_hz"), lambda v: v * 1.101, "full: heave mode Hz"),
    ("vibration", (*MODES, "modes", 2, "frequency_hz"), lambda v: v / 2, "full: roll mode Hz"),
    ("vibration", (*MODES, "modes"), lambda x: [{**m, "frequency_hz": x[0]["frequency_hz"]} for m in x], "full: pitch mode Hz"),  # Rev 4
    ("vibration", (*MODES, "modes", 3), GONE, "full: no pitch mode"),
    ("vibration", (*MODES, "modes"), lambda x: [*x, {"name": "lateral", "frequency_hz": 40.0}], None),
    ("vibration", (*MODES, "hub_mass_kg"), 44.0, "full: hub mass kg"),
    ("vibration", (*MODES, "hub_roll_inertia_kg_m2"), 1.4, "full: roll mode Hz"),
    ("vibration", (*MODES, "hub_pitch_inertia_kg_m2"), 0, "full: no hub mass and inertia"),
    ("vibration", ("ev", "arm_modes", "states", "empty"), GONE, "empty: no hub mass and inertia"),
    ("vibration", ("ev", "arm_modes", "free_length_mm"), 900.0, "free arm length"),
    ("vibration", (*CAD, "motors"), [], "needs 6 motors"),
    ("vibration", ("ev", "arm_modes", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus"),  # Rev 4
    ("load_path", (*CAD, "parts", 0, "solids"), 2, "hub is 2 solids"),  # Rev 4 upper hub plate
    ("load_path", (*CAD, "joints", 0, "gap_mm"), 2.6, "2.6 mm gap"),  # Rev 4 clamp bracket
    ("load_path", (*CAD, "joints", 0, "gap_mm"), 0.1, None),
    ("load_path", (*CAD, "joints", 0, "gap_mm"), 0.11, "motor0 is not joined"),
    ("load_path", (*CAD, "joints", 0, "gap_mm"), -0.5, "-0.5 mm gap"),
    ("load_path", (*CAD, "joints", 12), GONE, "battery_pack0 is not joined"),  # Rev 4
    ("load_path", (*CAD, "joints", 15), GONE, "payload_mount is not joined"),  # Rev 4
    ("load_path", (*CAD, "joints", 16), GONE, "landing_gear is not joined"),  # Rev 4
    ("load_path", (*CAD, "joints", 0, "contact_area_mm2"), 0, "contact area"),
    ("load_path", (*CAD, "joints", 0, "fasteners"), 0, "fasteners"),
    ("load_path", (*CAD, "joints", 0, "b"), "ghost", "does not name two parts"),
    ("load_path", (*CAD, "joints"), [], "not joined"),
    ("load_path", (*CAD, "parts"), [], "empty"),
    ("load_path", (*CAD, "parts", 18), GONE, "no parachute part"),
    ("load_path", (*CAD, "parts", 13), GONE, "2 battery_pack parts"),
    ("load_path", (*CAD, "parts", 1, "structural"), False, "motor0 is not joined"),
    ("load_path", (*CAD, "overlaps"), [{"a": "hub", "b": "arm_tube0", "volume_mm3": 3.0}], "overlap by 3"),
    ("load_path", (*CAD, "pairs_checked"), 0, "tested for overlap"),
    ("load_path", (*CAD, "cad_sha256"), "old", "not the hash of cad_file"),
    ("load_path", (*CAD, "joints", 0, "bolt"), None, "bolt size and grade"),
    ("load_path", (*CAD, "joints", 0, "grade"), "", "bolt size and grade"),
    ("load_path", (*CAD, "joints", 0), lambda j: {**j, "type": "bonded", "fasteners": 0, "bolt": None, "grade": None}, None),
    ("load_path", (*CAD, "joints", 0), lambda j: {**j, "bolt": "m5 lock pin", "grade": None}, None),
    ("load_path", (*CAD, "joints", 0), lambda j: {**j, "bolt": "m5 magic", "grade": None}, "bolt size and grade"),
    ("load_path", CAD, lambda c: with_pins(c, 4), None),  # named in the list of bolts instead
    ("load_path", CAD, lambda c: with_pins(c, 3), "bolt size and grade"),
    ("load_path", CAD, lambda c: with_pins(c, 4, "m5"), "bolt size and grade"),  # a screw without a grade is still a fault
    ("load_path", (*CAD, "parts", 19), GONE, "0 radio in the CAD, should be 1"),
    ("load_path", (*CAD, "parts", 19, "bought"), "ghost", "ghost is not in parts.json"),
    ("load_path", (*CAD, "parts", 19, "bought"), None, "radio needs either a material or a bought part"),
    ("load_path", (*CAD, "parts", 19, "material"), "alloy", "radio needs either"),
    ("load_path", (*CAD, "parts", 19, "role"), "motor", "radio has role motor"),
    ("load_path", (*CAD, "parts", 13, "role"), "box", "battery_pack0 has role box"),
    ("load_path", (*CAD, "parts", 13, "box_mm", 1, 0), 102.1, None),  # 0.5 mm short of 205
    ("load_path", (*CAD, "parts", 13, "box_mm", 1, 0), 101.9, "battery_pack0 is drawn"),
    ("load_path", (*CAD, "parts", 13, "box_mm", 1, 0), 100.0, "battery_pack0 is drawn"),  # nominal size, without the tolerance
    ("load_path", (*CAD, "parts", 13, "box_mm", 1, 0), 110.0, None),  # tilted: larger box, same volume
    ("load_path", (*CAD, "parts", 13), lambda p: {**p, "box_mm": [p["box_mm"][0], [110.0, *p["box_mm"][1][1:]]], "volume_mm3": 3.2e6}, "battery_pack0 is drawn"),
    ("load_path", (*CAD, "battery_packs", 0, "center_mm", 0), 1.1, "battery_packs entry 1 is not where"),
    ("load_path", (*CAD, "battery_packs", 0, "center_mm", 0), 1.0, None),
    ("load_path", (*CAD, "motors", 0, "position_mm", 0), 700.0, "motors entry 1 is not above"),
    # cases follow the order of LOADS: 0 hover, 3 yaw and pitch, 4 motor failure, 5 level and 6 one-sided landing, 8 parachute landing, 10 motor failure peak
    ("load_balance", LOAD, [], "case hover is listed 0 times"),
    ("load_balance", (*LOAD, 9), GONE, "no case for handling"),  # Rev 4 had no handling case
    ("load_balance", (*LOAD, 9, "load_case"), "hover", "should be handling"),
    ("load_balance", LOAD, lambda x: [*x, x[0]], "case hover is listed 2 times"),
    ("load_balance", ("ev", "loads", "takeoff_mass_kg"), 43.713, "takeoff_mass_kg"),  # Rev 4 mass
    ("load_balance", ("ev", "loads", "geometry", "arm_radius_m"), 0.88 * 1.009, None),
    ("load_balance", ("ev", "loads", "geometry", "arm_radius_m"), 0.88 * 1.011, "arm_radius_m"),
    ("load_balance", ("ev", "loads", "geometry", "lever_m"), 0.88, "lever_m"),
    ("load_balance", ("ev", "loads", "geometry", "clamp_end_radius_m"), 0.16, "clamp_end_radius_m"),
    ("load_balance", (*LOAD, 0, "applied"), [], "hover: loads or reactions are empty"),
    ("load_balance", (*LOAD, 0), lambda c: {**c, "applied": c["applied"] + c["inertia"], "inertia": []}, None),
    ("load_balance", (*LOAD, 3, "inertia"), [], "yaw_and_pitch: force out of balance"),
    ("load_balance", (*LOAD, 3, "inertia", 0, "moment_nm"), [0, 0, 0], "yaw_and_pitch: moment out of balance"),
    ("load_balance", (*LOAD, 7, "inertia", 0, "at_mm"), [50, 0, 0], "parachute_opening: moment out of balance"),
    ("load_balance", (*LOAD, 7, "inertia", 0, "force_n", 2), lambda v: v * 1.009, None),
    ("load_balance", (*LOAD, 7, "inertia", 0, "force_n", 2), lambda v: v * 1.011, "parachute_opening: force out of balance"),
    ("load_balance", (*LOAD, 0, "arms", 5), GONE, "arms must be at 30, 90"),
    ("load_balance", (*LOAD, 0, "arms", 5, "azimuth_deg"), 300.0, "arms must be at 30, 90"),
    ("load_balance", (*LOAD, 0, "arms", 0, "root_moment_nm"), lambda v: v * 1.009, None),
    ("load_balance", (*LOAD, 0, "arms", 0, "root_moment_nm"), lambda v: v * 1.011, "arm at 30 degrees: root_moment_nm"),
    ("load_balance", (*LOAD, 0, "arms", 0, "root_shear_n"), lambda v: v * 1.011, "root_shear_n"),
    ("load_balance", (*LOAD, 0, "arms", 0, "tip_moment_nm"), [1, 0, 0], "root_torsion_nm 0, should be 0.866"),
    ("load_balance", (*LOAD, 0, "arms"), lambda x: heavier(x, 1.009), None),
    ("load_balance", (*LOAD, 0, "arms"), lambda x: heavier(x, 1.011), "hover: arm at 30 degrees: tip_force_n"),
    ("load_balance", (*LOAD, 4, "arms"), lambda x: moved(x, (1, 0, 2, 3, 4, 5)), "motor_failure: arm at"),  # failed motors not opposite
    ("load_balance", (*LOAD, 4, "arms"), lambda x: moved(x, (1, 2, 3, 4, 5, 0)), None),  # another motor fails
    ("load_balance", (*LOAD, 3, "arms"), lambda x: [{**a, "tip_moment_nm": [0, 0, 0]} for a in x], "tip_moment_nm is [0.00"),
    ("load_balance", (*LOAD, 3, "arms"), lambda x: heavier(x, 1.011), "yaw_and_pitch: arm at 30 degrees: tip_force_n"),
    ("load_balance", (*LOAD, 6, "arms"), lambda x: heavier(x, 1.011), "hard_landing_one_side: arm at 30 degrees: tip_force_n"),
    ("load_balance", ("options", "load_assumptions", "centre_inertia_kg_m2", "value"), 1.25, "hard_landing_one_side: arm at"),
    ("load_balance", (*LOAD, 5, "arms"), lambda x: heavier(x, 0.5), "hard_landing_level: arm at 30 degrees: tip_force_n"),
    ("load_balance", (*LOAD, 5), lambda c: {**c, **{k: [{**f, "force_n": [v / 2 for v in f["force_n"]]} for f in c[k]] for k in ("applied", "inertia")}},
     "hard_landing_level: sum of upward forces"),  # balances, but with half the load
    ("load_balance", (*LOAD, 8, "extra", "stroke_3_mm"), lambda v: v * 1.009, None),
    ("load_balance", (*LOAD, 8, "extra", "stroke_3_mm"), lambda v: v * 1.011, "landing stroke (m) of"),  # Rev 4 ignored thin air
    ("load_balance", (*LOAD, 8, "extra", "speed_3_m_s"), GONE, "descent speed (m/s) of"),
    ("load_balance", (*LOAD, 8, "extra"), {}, "at 1.292 kg/m3"),
    ("load_balance", (*LOAD, 10), GONE, "case motor_failure_peak is listed 0 times"),  # Rev 4 had only the steady W/4 per motor
    ("load_balance", (*LOAD, 10, "arms"), lambda x: heavier(x, 1.009), None),
    ("load_balance", (*LOAD, 10, "arms"), lambda x: heavier(x, 1.011), "motor_failure_peak: arm at 30 degrees: tip_force_n"),
    ("load_balance", ("options", "load_assumptions", "motor_failure_thrust_ratio", "value"), 1.5, "motor_failure_peak: arm at"),  # the steady W/4
    ("load_balance", ("options", "load_assumptions", "motor_failure_thrust_ratio"), GONE, "TypeError"),
    ("load_balance", ("options", "load_assumptions", "parachute_opening_force_n", "value"), lambda v: v * 1.009, None),
    ("load_balance", ("options", "load_assumptions", "parachute_opening_force_n", "value"), lambda v: v * 1.011, "parachute_opening: arm at"),
    ("load_balance", ("options", "load_assumptions", "foot_half_width_m", "value"), 0.30, "hard_landing_one_side: arm at"),
    ("load_balance", ("options", "load_assumptions", "leg_height_m", "value"), 0.60, "hard_landing_one_side: arm at"),
    ("load_balance", ("options", "load_assumptions", "landing_one_side_share", "value"), 0.75, "hard_landing_one_side: arm at"),
    ("load_balance", (*LOAD, 6, "assumptions"), lambda x: [n for n in x if n != "leg_height_m"], "does not list assumption leg_height_m"),
    ("load_balance", (*LOAD, 1, "assumptions"), [], "gust: does not list assumption gust_thrust_ratio"),
    ("load_balance", ("options", "load_assumptions", "landing_speed_m_s", "value"), 3.0, "hard_landing_level: arm at 30 degrees: tip_force_n"),
    ("load_balance", ("options", "load_assumptions", "landing_speed_m_s"), GONE, "TypeError"),
    ("chosen_design", ("parts", "motor", "option"), GONE, "motor option None is not in options.json"),
    ("chosen_design", ("parts", "battery_pack", "option"), "small", "capacity_ah is 36.0, options.json gives 30.0"),
    ("chosen_design", ("parts", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus_mpa is 135000.0"),  # Rev 4
    ("chosen_design", ("parts", "motor", "ambient_c"), GONE, "ambient_c is None"),
    ("chosen_design", ("parts", "battery_pack", "confirmed"), True, "confirmed is True"),
    ("chosen_design", ("parts", "motor", "bench_table", "rows", 0, 1), 2.9, "not the 54 V table"),
    ("chosen_design", ("parts", "motor"), lambda m: {**m, "low_voltage_v": 48.0, "low_voltage_max_thrust_g": 16000}, "low_voltage_max_thrust_g is not"),
    ("chosen_design", ("options", "motors", "one", "mass_tolerance_kg"), None, None),  # 2% assumed, 2% in parts.json
    ("chosen_design", ("parts", "arm_tube", "mass_tolerance_fraction"), 0.039, "below the 4% assumed"),
    ("chosen_design", ("parts", "arm_tube", "mass_tolerance_fraction"), GONE, "arm_tube mass tolerance is missing"),
    ("chosen_design", ("parts", "arm_tube", "count"), 8, "6 motors on 8 arm tubes"),
    ("chosen_design", ("parts", "battery_pack", "count"), 4, "in the first search run 0 times"),
    ("chosen_design", FIRST, lambda x: [{**d, "rejected": ["hover time"]} for d in x], "rejected by the search: hover time"),
    ("chosen_design", ("ev", "search", "runs"), lambda x: x[::-1], "first search run is at 46.0 kg"),
    ("gazebo_motors", ("files", SDF), "<sdf/>", "0 motor plugins"),  # Rev 4
    ("gazebo_motors", ("files", SDF), lambda t: t.replace('joint name="r3"', 'joint name="q"'), "not in the model"),
    ("gazebo_motors", ("files", SDF), lambda t: t.replace(">ccw<", ">cw<"), "half the motors"),
    ("gazebo_motors", ("files", SDF), lambda t: t.replace("9e-4", "0"), "constant"),
    ("gazebo_motors", ("files", SDF), lambda t: t.replace("<motorNumber>5", "<motorNumber>4"), "motor numbers"),
    ("gazebo_motors", ("files", SDF), lambda t: t.replace("<jointName>r5", "<jointName>r4"), "one joint"),
    ("real_drones", (*DRONES, 0), GONE, "Ant, 20.0 kg is listed 0 times"),
    ("real_drones", DRONES, lambda x: [*x, x[0]], "Ant, 20.0 kg is listed 2 times"),
    ("real_drones", DRONES, lambda x: [*x, {**x[0], "name": "Cat, 1 kg"}], "Cat, 1 kg is not a real drone"),
    ("real_drones", DRONES, [], "listed 0 times"),
    ("real_drones", (*DRONES, 0, "predicted_min"), lambda v: v * 1.009, None),
    ("real_drones", (*DRONES, 0, "predicted_min"), lambda v: v * 1.011, "Ant, 20.0 kg: predicted minutes"),
    ("real_drones", (*DRONES, 0, "published_min"), 1.0, "differs from options.json"),
    ("real_drones", (*DRONES, 0, "use_in_test"), False, "differs from options.json"),  # hiding a bad result
    ("real_drones", ("options", "real_drones", 0, "time_min"), lambda v: v * 0.9, "must be 0.8 to 1.05"),
    ("real_drones", ("options", "real_drones", 0, "time_min"), lambda v: v * 1.2, "must be 0.8 to 1.05"),
    ("real_drones", ("options", "real_drones", 0, "use_in_test"), False, "5 flights of 2 aircraft"),
    ("real_drones", ("options", "real_drones"), lambda x: [{**d, "name": "Ant" + d["name"][3:]} for d in x], "of 1 aircraft"),
    ("real_drones", ("options", "real_drones", 0, "flown_mass_kg"), 2.0, "no motor table covers"),
    ("real_drones", ("req", "hover_loss_allowance_pct", "value"), 0.0, "predicted minutes"),  # Rev 4 had no loss allowance
    ("design_search", (*FIRST, 3), GONE, "44 kg: 1 combinations are missing"),
    ("design_search", FIRST, [], "16 combinations are missing"),  # Rev 4 never searched
    ("design_search", ("ev", "search", "runs", 1, "designs", 0), GONE, "46 kg: 1 combinations are missing"),
    ("design_search", FIRST, lambda x: [x[0], *x], "is listed 2 times"),
    ("design_search", (*FIRST, 0, "battery"), "ghost", "is not a combination"),
    ("design_search", ("ev", "search", "runs"), lambda x: x[:1], "should be [44.0, 46.0]"),
    ("design_search", ("ev", "search", "runs"), lambda x: x[::-1], "should be [44.0, 46.0]"),
    ("design_search", FIRST, lambda x: [{**d, "hover_min": d["hover_min"] * 1.004} for d in x], None),
    ("design_search", FIRST, lambda x: [{**d, "hover_min": d["hover_min"] * 1.006} for d in x], "hover_min is"),
    ("design_search", (*FIRST, 0, "arm_radius_m"), lambda v: v + 0.01, "arm_radius_m is"),
    ("design_search", (*FIRST, 0, "failure_ratio"), None, "failure_ratio is null, recalculated"),
    ("design_search", (*FIRST, 0, "pack_current_a"), GONE, "pack_current_a is null"),
    ("design_search", (*FIRST, 0, "hover_current_a"), lambda v: v * 0.99, "hover_current_a is"),
    ("design_search", (*FIRST, 0, "rejected"), ["arm vibration"], "must not have 'arm vibration'"),  # judged a clamped arm
    ("design_search", (*FIRST, 0, "arm_hz"), lambda v: v * 1.17, "arm_hz is"),  # Rev 4 arm stiffness
    ("design_search", (*FIRST, 0, "other_mass_budget_kg"), lambda v: v + 0.5, "other_mass_budget_kg is"),
    ("design_search", (*FIRST, 0, "rotor_hz", 1), 1.0, "rotor_hz is ["),
    ("design_search", (*FIRST, 0, "rejected"), lambda v: [*v, "hover time"], "must not have 'hover time' (hover_min is"),
    ("design_search", (*FIRST, 15, "rejected"), [], "rejected lacks 'tube does not fit motor clamp'"),
    ("design_search", (*FIRST, 15, "rejected"), lambda v: [*v, v[0]], "repeats a reason"),
    ("design_search", (*FIRST, 15, "rejected"), lambda v: v[::-1], None),
    ("design_search", (*FIRST, 0, "needs_confirmation"), [], "needs_confirmation lacks 'battery data'"),
    ("design_search", FIRST, lambda x: x[::-1], "out of order"),
    ("design_search", FIRST, lambda x: [x[1], x[0], *x[2:]], "1 designs are out of order"),
    ("design_search", ("req", "hover_loss_allowance_pct", "value"), 0.0, "hover_min is"),  # Rev 4 had no loss allowance
    ("design_search", ("options", "batteries", "big", "capacity_ah"), 40.0, "hover_min is"),
    ("design_search", ("options", "motors", "three"), {}, "KeyError"),
    ("structure_sizing", ("options", "structure_search", "seed"), 8, "samples: seed is 7, should be 8"),
    ("structure_sizing", ("ev", "structure", "samples", "count"), 100, "samples: count is 100"),
    ("structure_sizing", ("ev", "structure", "samples", "order"), lambda x: x[::-1], "samples: order is"),
    ("structure_sizing", ("ev", "structure", "samples", "first", 3), lambda v: v + 1e-5, "the first one is not what the seed gives"),
    ("structure_sizing", ("ev", "structure", "samples", "first", 3), lambda v: v + 1e-7, None),
    ("structure_sizing", ("ev", "structure", "samples", "last"), GONE, "the last one is not"),
    ("structure_sizing", (*RUN, "mass_kg", "plates"), lambda v: v * 0.95, "mass_kg plates is"),
    ("structure_sizing", (*RUN, "mass_kg", "plates"), lambda v: v * 1.0009, None),
    ("structure_sizing", (*RUN, "mass_kg", "lugs"), GONE, "mass_kg lugs is missing"),
    ("structure_sizing", (*RUN, "utilisation", "plate_bearing", "base"), lambda v: v * 313 / 1370, "plate_bearing base is"),  # bolt-torque dependent value
    ("structure_sizing", (*SEARCH, "carbon_bearing_mpa"), 100.0, "plate fails in"),
    ("structure_sizing", ("options", "structure_data", "plates", "black", "temperature_max_c"), 74.9, "not an option rated for 75 C"),
    ("structure_sizing", ("options", "structure_data", "plates", "black", "temperature_max_c"), 75.0, "temperature_margin_c is"),  # still allowed
    ("structure_sizing", (*RUN, "gear", "stroke_needed_m"), 0.30, "gear stroke_needed_m is 0.3"),
    ("structure_sizing", ("options", "load_assumptions", "landing_side_load_fraction"), {"value": 0.5, "range": [0.2, 1.2]}, "gear fails in"),
    ("structure_sizing", ("options", "load_assumptions", "parachute_rated_speed_m_s", "value"), 5.0, "overloaded in the base case"),
    ("structure_sizing", (*RUN, "root", "failures", "frame"), 5, "root failures frame is 5"),
    ("structure_sizing", (*RUN, "union_failures"), 17, "union_failures is 17"),
    ("structure_sizing", ("options", "structure_data", "plates", "wonder"), {
        "material": "laminate", "thickness_mm": [3.0], "mass_kg_m2": [2.0], "modulus_mpa": None, "temperature_max_c": 110.0}, "a lighter design holds"),
    ("structure_sizing", (*SEARCH, "clamp", "web_mm"), [0.95, 1.0, 2.0], "a lighter design holds"),
    ("structure_sizing", (*SEARCH, "gear", "tip_angle_min_deg"), 35.0, "tips over too easily"),
    ("structure_sizing", (*RUN, "gear", "foot_half_width_m"), 0.25, "not in the search lists: 0.25"),  # 24 degrees
    ("structure_sizing", (*SEARCH, "propeller_clearance_m"), 0.2, "too near a propeller"),
    ("structure_sizing", (*RUN, "root", "station_width_mm"), 12, "not in the search lists: 12"),
    ("structure_sizing", (*SEARCH, "equipment_mass_kg", "other"), 3.9, "over its mass budget"),
    ("structure_sizing", (*RUN, "within_budget"), False, "within_budget is False, should be True"),
    ("structure_sizing", (*RUN, "limit_needs_owner"), False, "should be 8 g, True"),
    ("structure_sizing", (*RUN, "by_limit", 1, "mass_kg"), 1.5, "lightest gear at 8 g is 1.5 kg"),
    ("structure_sizing", (*RUN, "by_limit", 0, "mass_kg"), 1.5, "lightest gear at 5 g is 1.5 kg"),
    ("structure_sizing", (*RUN, "gear", "deceleration_g"), 8.1, "parachute landing deceleration 8.10 g"),
    ("structure_sizing", ("ev", "structure", "runs"), lambda x: x[:4], "runs are"),
    ("structure_sizing", ("ev", "structure", "crosscheck", 0, "root_moment_nm"), lambda v: v * 1.002, "crosscheck gust root_moment_nm"),
    ("structure_sizing", ("ev", "structure", "crosscheck"), [], "crosscheck: no gust"),
    ("structure_sizing", ("ev", "structure", "runs", 3, "name"), "parachute_factor_base", "runs are"),  # the opening force used to be two inputs
    ("structure_sizing", ("ev", "structure", "samples", "first"), lambda x: [*x, 1.0], "the first one is not what the seed gives"),
    ("structure_sizing", ("options", "load_assumptions", "motor_failure_thrust_ratio", "value"), 6.0, "tube_bending base is"),
    ("structure_sizing", ("options", "load_assumptions", "parachute_opening_force_n", "value"), 40000.0, "lug_bolts is overloaded in the base case"),
    ("structure_sizing", (*RUN, "root", "plate_radius_m"), math.hypot(0.18, 0.20) + 0.010, "root plate_radius_m is"),  # leg node without its tube
    ("flight_sim", (*SIM, "validation"), lambda x: x[1:], "is listed 0 times"),
    ("flight_sim", (*SIM, "validation", 2, "expected"), 19.7, "'2 free fall' expected is 19.7"),
    ("flight_sim", (*SIM, "validation", 2, "tolerance"), 0.1, "'2 free fall' tolerance"),
    ("flight_sim", (*SIM, "validation", 2, "pass"), False, "'2 free fall' fails"),
    ("flight_sim", (*SIM, "validation", 8, "value"), 1.0, "'5 five rotors' fails"),
    ("flight_sim", (*SIM, "run", "seed"), 10, "seed is 10, should be 9"),
    ("flight_sim", ("options", "flight_sim", "seed"), 10, "parachute replay speed_at_release_m_s is"),
    ("flight_sim", (*SIM, "run", "flights"), 39, "flights 39.00, needs 40"),
    ("flight_sim", (*SIM, "run", "dtype"), "float32", "dtype is float32"),
    ("flight_sim", (*SIM, "run", "cpu_gpu_max_difference"), 1e-3, "largest CPU to GPU difference"),
    ("flight_sim", (*SIM, "run", "cpu_gpu_max_difference"), 1e-6, None),
    ("flight_sim", (*SIM, "run", "cpu_gpu_max_difference"), None, "have not been compared"),
    ("flight_sim", (*FLOWN, 0, "metrics", "tilt_deg", "p99"), 1.3, "tilt_deg quantiles are missing or out of order"),
    ("flight_sim", (*FLOWN, 0, "metrics", "tilt_deg", "p99"), 1.2, None),
    ("flight_sim", (*FLOWN, 0, "metrics", "pack_voltage_min_v", "p50"), 0.9, "pack_voltage_min_v quantiles"),
    ("flight_sim", (*FLOWN, 0, "metrics", "tilt_deg"), GONE, "tilt_deg quantiles are missing"),
    ("flight_sim", (*FLOWN, 3, "not_landed"), 1, "landing: 1 flights did not land"),
    ("flight_sim", (*FLOWN, 3, "not_landed"), GONE, "None flights did not land"),
    ("flight_sim", (*FLOWN, 3, "flights"), 20, "landing: 20 flights"),
    ("flight_sim", FLOWN, lambda x: x[:5], "scenarios are"),
    ("flight_sim", (*SIM, "replay", "landing", "tilt_deg"), [1.0], "tilt_deg replay needs 4 flights"),
    ("flight_sim", (*SIM, "replay", "landing", "tilt_deg", 2), 1.21, "within the reported extremes"),
    ("flight_sim", (*SIM, "replay", "parachute", "opening_factor", 0), 0.43, "opening_factor replay needs 4 flights within"),  # Rev 5 first guess, typed in
    ("flight_sim", (*SIM, "replay", "parachute", "opening_factor", 0), lambda v: v * 0.9, "parachute replay opening_factor is"),
    ("flight_sim", (*SIM, "replay", "parachute", "peak_force_n", 0), lambda v: v * (1 + 1.9e-5), None),
    ("flight_sim", (*SIM, "replay", "parachute", "peak_force_n", 0), lambda v: v * (1 + 2.1e-5), "parachute replay peak_force_n"),
    ("flight_sim", (*FLOWN, 5, "metrics", "peak_force_n", "p50"), lambda v: v * 1.004, None),
    ("flight_sim", (*FLOWN, 5, "metrics", "peak_force_n", "p50"), lambda v: v * 1.006, "parachute peak_force_n over all flights"),
    ("flight_sim", ("options", "load_assumptions", "gust_thrust_ratio", "range"), [1.1, 1.2], None),
    ("flight_sim", ("options", "load_assumptions", "gust_thrust_ratio", "range"), [1.1, 1.19], "gust_thrust_ratio reaches 1.2"),
    ("flight_sim", (*SIM, "proposed", "gust_thrust_ratio", "max"), 1.1, "proposed gust_thrust_ratio is not what"),
    ("flight_sim", (*SIM, "proposed", "gust_thrust_ratio", "from"), "motor_failure_landing", "proposed gust_thrust_ratio is not what"),
    ("flight_sim", (*SIM, "proposed", "parachute_opening_factor"), GONE, "proposed parachute_opening_factor is not what"),
    ("flight_sim", (*SIM, "proposed", "parachute_opening_force_n"), {"max": 1.0, "from": "parachute"}, "proposed parachute_opening_force_n is not what"),
    ("flight_sim", ("options", "load_assumptions", "motor_failure_thrust_ratio"), {"value": 1.2, "range": [1.1, 1.2]}, None),
    ("flight_sim", ("options", "load_assumptions", "motor_failure_thrust_ratio"), {"value": 1.2, "range": [1.1, 1.19]}, "above its range to 1.19"),
    ("flight_sim", ("options", "load_assumptions", "motor_failure_thrust_ratio"), {"value": 1.19, "range": [1.1, 2.0]}, "above its value 1.19"),
    ("flight_sim", ("options", "load_assumptions", "parachute_opening_force_n", "range", 1), 2000.0, "parachute_opening_force_n range top is 2000 N"),
    ("flight_sim", ("options", "load_assumptions", "parachute_opening_force_n", "value"), 2000.0, "parachute_opening_force_n value is 2000 N"),
    ("flight_sim", ("options", "load_assumptions", "parachute_opening_force_n", "range", 0), 1000.0, "parachute_opening_force_n range bottom is 1000 N"),
    ("flight_sim", (*SIM, "replay", "motor_failure_landing", "lift_margin", 0), lambda v: v * 1.002, "lift margin after a motor failure"),
    ("flight_sim", ("req", "motor_failure_lift_ratio_min", "value"), 9.0, "after a motor failure, at its lowest voltage"),
]


def told(part, kind, /, **changes):
    """Change one strength entry. GONE as the only change removes it."""
    def change(entries):
        hit = [e for e in entries if (e["part"], e["kind"]) == (part, kind)]
        assert len(hit) == 1
        return [e for e in entries if e is not hit[0]] if changes.get("gone") else [{**e, **changes} if e is hit[0] else e for e in entries]
    return change


def stressed(kind, mpa, state, part="hub_plate_lower"):
    return told(part, kind, stress_mpa=mpa, coarse_mpa=mpa, peak_mpa=mpa, state_mpa=state)


def without(part):
    """The same analysis, silent about one part."""
    return lambda all_: [{**a, "parts": [n for n in a["parts"] if n != part], "mesh_volume_mm3": {n: v for n, v in a["mesh_volume_mm3"].items() if n != part},
                          "strength": [e for e in a["strength"] if e["part"] != part]} for a in all_]


def near_peak(away_mm, why=None):
    return told("hub_plate_lower", "axial_tensile", at_mm=[away_mm, 0, 0], peak_mpa=300.0, singular=why)


HUB, ENTRY, BOLT = "hub_plate_lower", (*STRESS, 0, "strength"), (*STRESS, 0, "bolts", 0)
SEARCHED, GIVEN = ("options", "structure_search"), ("options", "load_assumptions")
# The same as CASES, on the sample with an airframe. Cases are in the order of CAD_LOADS: 5 level, 6 one side, 7 opening, 8 parachute landing, 11 forward.
DRAWN = [
    ("load_balance", ("ev", "loads", "basis"), "guess", "basis is guess"),
    ("load_balance", ("ev", "loads", "takeoff_mass_kg"), 47.0, "takeoff_mass_kg 47, should be 44."),
    ("load_balance", (*LOAD, 11), GONE, "case hard_landing_forward is listed 0 times"),
    ("load_balance", (*LOAD, 11, "applied"), lambda x: [{**f, "force_n": [0, 0, f["force_n"][2]]} for f in x], "hard_landing_forward: force out of balance"),
    ("load_balance", (*LOAD, 11), lambda c: {**c, **{k: scaled(c[k], 0.5) for k in ("applied", "inertia")}}, "hard_landing_forward: outside force at"),
    ("load_balance", (*LOAD, 5), lambda c: {**c, **{k: scaled(c[k], 1.009) for k in ("applied", "inertia")}}, None),
    ("load_balance", (*LOAD, 5), lambda c: {**c, **{k: scaled(c[k], 1.011) for k in ("applied", "inertia")}}, "hard_landing_level: outside force at"),
    ("load_balance", (*LOAD, 5, "arms"), lambda x: heavier(x, 1.009), None),
    ("load_balance", (*LOAD, 5, "arms"), lambda x: heavier(x, 1.011), "hard_landing_level: arm at 30 degrees: tip_force_n"),
    ("load_balance", (*LOAD, 6, "arms"), lambda x: heavier(x, 0.5), "hard_landing_one_side: arm at 30 degrees: tip_force_n"),
    ("load_balance", (*LOAD, 4, "arms"), lambda x: moved(x, (1, 0, 2, 3, 4, 5)), "motor_failure: arm at"),
    ("load_balance", (*LOAD, 0, "arms", 0, "tip_moment_nm"), [1, 0, 0], "hover: arm at 30 degrees: moment at the clamp"),
    ("load_balance", (*LOAD, 7, "applied", 0, "at_mm"), [0, 0, 41], "does not belong to this case"),
    ("load_balance", (*LOAD, 5, "applied", 0, "at_mm", 0), 186.0, "does not belong to this case"),
    ("load_balance", ("ev", "cad", "lines", "riser_mm"), [50, 0, 700], "parachute_opening: outside force at"),
    ("load_balance", (*SEARCHED, "sampled", "crush_strength_factor", "range", 1), 1.0, "hard_landing_level: outside force at"),  # at nominal crush strength
    ("load_balance", (*GIVEN, "landing_stroke_m", "value"), 0.05, None),  # a guess the drawn legs replace
    ("load_balance", (*GIVEN, "landing_side_load_fraction", "value"), 0.25, "hard_landing_one_side: outside force at"),
    ("load_balance", (*MASS, 3, "unit_mass_kg"), 28.0, "takeoff_mass_kg"),
    ("load_balance", (*LOAD, 5, "assumptions"), [], "does not list assumption crush_strength_factor"),
    ("parachute_landing", ("ev", "structure", "runs", 0, "gear", "stroke_m"), 0.23, None),
    ("parachute_landing", ("ev", "structure", "runs", 0, "gear", "stroke_m"), 0.20, "full (44.3 kg): stroke with the weakest core"),
    ("parachute_landing", ("ev", "structure", "runs", 0, "gear", "core_diameter_mm"), 21, "empty (33.3 kg): deceleration with the strongest core"),
    ("parachute_landing", ("ev", "structure", "runs", 0, "gear", "core_diameter_mm"), 5, "stroke with the weakest core inf mm"),  # cannot hold the weight
    ("parachute_landing", ("ev", "landing", "available_stroke_mm"), 200.0, "landing stroke at 0.914"),  # Rev 4
    ("parachute_landing", ("ev", "landing", "absorber_efficiency"), 1.0, "between 0 and 1"),  # Rev 4
    ("parachute_landing", ("parts", "parachute"), GONE, "no parachute"),
    *((c, ("ev", "loads", "basis"), "sizing", "needs loads calculated from the CAD") for c in AIRFRAME_CHECKS[1:]),
    *((c, ("ev", "loads", "basis"), GONE, "loads.json has basis sizing") for c in AIRFRAME_CHECKS[1:]),
    ("stress_geometry", STRESS, [], "no analyses"),
    ("stress_geometry", (*STRESS, 0, "cad_sha256"), "old", "not run on the current CAD"),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", HUB), 1019.9, None),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", HUB), 1021.0, "mesh volume of hub_plate_lower"),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", HUB), GONE, "do not match"),
    ("stress_geometry", ("ev", "stress", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus"),  # Rev 4
    ("stress_geometry", ("ev", "stress", "thickness_mm", HUB), 6.0, "hub_plate_lower thickness mm 6, should be 4"),
    ("stress_geometry", ("ev", "stress", "thickness_mm", HUB), GONE, "no thickness for hub_plate_lower"),
    ("stress_geometry", ("ev", "stress", "thickness_mm", "leg_front_left_brace_end_lower"), 30.0, "does not fit its box"),
    ("stress_geometry", ("ev", "structure", "runs", 0, "root", "kind"), "long", "no hand calculation for a long arm clamp"),
    ("equilibrium", STRESS, [], "no analyses"),
    ("equilibrium", (*STRESS, 0, "loads"), [], "empty"),
    ("equilibrium", (*STRESS, 0, "reactions"), [], "empty"),
    ("equilibrium", (*STRESS, 0, "inertia"), [], "inertia loads are missing"),
    ("equilibrium", (*STRESS, 5), lambda a: {**a, **{k: scaled(a[k], 0.5) for k in ("loads", "inertia")}}, "loads are not those of hard_landing_level: force out of balance"),
    ("equilibrium", STRESS, lambda x: [{**a, **{k: scaled(a[k], 0.5) for k in ("loads", "inertia")}} for a in x], "motor_failure_peak: loads are not those of"),
    ("equilibrium", (*STRESS, 5), lambda a: {**a, **{k: scaled(a[k], 0.991) for k in ("loads", "inertia")}}, None),
    ("equilibrium", (*STRESS, 5), lambda a: {**a, **{k: scaled(a[k], 0.989) for k in ("loads", "inertia")}}, "loads are not those of"),
    ("equilibrium", (*STRESS, 5, "inertia"), lambda x: scaled(x, 0.5), "inertia loads: force is off by"),
    ("equilibrium", (*STRESS, 5), lambda a: supported(a, 0.0099), None),
    ("equilibrium", (*STRESS, 5), lambda a: supported(a, 0.0201), "restraint reactions: force reaches"),
    ("equilibrium", (*STRESS, 5), lambda a: {**a, "inertia": scaled(a["inertia"], 1e-9), "reactions": a["inertia"]}, "restraint reactions: force reaches"),  # held at the supports
    ("equilibrium", (*STRESS, 5, "reactions"), lambda x: x * 7, "7 restraint reactions, at most 6"),
    ("equilibrium", (*STRESS, 5, "load_factor"), 1.001, "load_factor is 1.001"),
    ("equilibrium", (*STRESS, 5, "load_factor"), GONE, "load_factor is None"),
    ("equilibrium", (*STRESS, 5, "load_case"), "hard_landing", "hard_landing is not a case in loads.json"),
    ("equilibrium", (*STRESS, 5, "load_case"), "hover", "loads are not those of hover"),
    ("equilibrium", (*STRESS, 0, "loads"), lambda x: [{"force_n": [0, 0, sum(f["force_n"][2] for f in x)], "moment_nm": [0, 0, 0], "at_mm": [0, 0, 0]}],
     "sum of force x distance"),  # the same total in the middle, which bends no arm
    ("equilibrium", (*STRESS, 0, "loads"), lambda x: [y for f in x for y in scaled([f, f], 0.5)], None),
    ("mesh_quality", STRESS, [], "no analyses"),
    ("mesh_quality", (*STRESS, 0, "elements_fine"), 2000, None),
    ("mesh_quality", (*STRESS, 0, "elements_fine"), 1999, "twice the elements"),
    ("mesh_quality", (*STRESS, 0, "elements"), 0, "are missing"),
    ("mesh_quality", ENTRY, told("arm_30_web_right", "yield", coarse_mpa=47.5), None),
    ("mesh_quality", ENTRY, told("arm_30_web_right", "yield", coarse_mpa=47.4), "yield MPa on the coarse mesh against the finer"),
    ("mesh_quality", ENTRY, told(HUB, "axial_tensile", coarse_mpa=10.0), None),  # little used
    ("mesh_quality", ENTRY, told(HUB, "axial_tensile", peak_at_mm=None), "does not say where its highest stress is"),
    ("mesh_quality", ENTRY, near_peak(20.0), "read 20.0 mm from its peak of 300 MPa without saying so"),  # five thicknesses away
    ("mesh_quality", ENTRY, near_peak(20.0, "corner"), "at most one thickness (4.0 mm)"),
    ("mesh_quality", ENTRY, near_peak(4.0, "corner"), None),
    ("mesh_quality", ENTRY, near_peak(4.1, "corner"), "at most one thickness"),
    ("mesh_quality", ENTRY, near_peak(4.0), "without saying so"),
    ("mesh_quality", ENTRY, told(HUB, "axial_tensile", peak_mpa=19.0), "above its own highest value"),
    ("mesh_quality", (*STRESS, 0, "by_fea", "arm_root_moment_nm", "arm_30_tube"), lambda v: v * 1.049, None),
    ("mesh_quality", (*STRESS, 0, "by_fea", "arm_root_moment_nm", "arm_30_tube"), lambda v: v * 1.051, "arm_30_tube: arm_root_moment_nm is"),
    ("mesh_quality", (*STRESS, 0, "by_fea", "arm_root_stress_mpa", "arm_30_tube"), lambda v: v * 0.851, None),
    ("mesh_quality", (*STRESS, 0, "by_fea", "arm_root_stress_mpa", "arm_30_tube"), lambda v: v * 0.849, "arm_30_tube: arm_root_stress_mpa is"),
    ("mesh_quality", (*STRESS, 0, "by_fea", "clamp_couple_n", "arm_90_tube"), lambda v: v * 0.5, "arm_90_tube: clamp_couple_n is"),
    ("mesh_quality", (*STRESS, 0, "by_fea", "plate_chord_n", "arm_90_tube"), GONE, "by_fea gives no plate_chord_n for arm_90_tube"),
    ("mesh_quality", (*STRESS, 6, "by_fea", "brace_force_n", "leg_front_left_brace"), lambda v: v * 0.5, "leg_front_left_brace: brace_force_n is"),
    ("mesh_quality", (*STRESS, 5, "by_fea", "brace_force_n"), GONE, "by_fea gives no brace_force_n for leg_front_left_brace"),
    ("mesh_quality", (*STRESS, 11, "by_fea", "leg_bending_nm", "leg_front_left_guide"), lambda v: {"hub": v["foot"], "foot": v["hub"]}, None),
    ("mesh_quality", (*STRESS, 11, "by_fea", "leg_bending_nm", "leg_front_left_guide", "foot"), 0.0, "leg_front_left_guide: leg_bending_nm at hub plus foot is"),
    ("mesh_quality", (*STRESS, 11, "by_fea", "leg_bending_nm"), GONE, "gives no leg_bending_nm at hub plus foot"),
    ("mesh_quality", (*STRESS, 11, "strength"), lambda x: told("leg_front_left_guide", "axial_tensile", stress_mpa=1.0)(told("leg_front_left_guide", "axial_compressive", stress_mpa=1.0)(x)),
     "leg_front_left_guide: highest axial stress is 1 MPa, its bending moment alone gives"),
    ("mesh_quality", (*STRESS, 5, "strength"), lambda x: [{**e, "stress_mpa": 0.5 * e["stress_mpa"]} if e["part"] == "arm_30_tube" and e["kind"] != "combined" else e for e in x],
     "arm_30_tube: highest axial stress is"),
    ("mesh_quality", (*CAD, "bolts"), lambda x: x[:-1], "needs a pin at each end"),
    ("strength", STRESS, [], "no analyses"),
    ("strength", ENTRY, [], "hover: hub_plate_lower has no stress"),
    ("strength", ENTRY, told("arm_30_web_right", "yield", stress_mpa=241 * 0.93 / 1.5), None),
    ("strength", ENTRY, told("arm_30_web_right", "yield", stress_mpa=241 / 1.5), "arm_30_web_right yield: stress x 1.5 241.00 MPa, limit 224.13"),  # cold strength
    ("strength", ENTRY, told("arm_30_web_right", "yield", coarse_mpa=200.0), "yield: stress x 1.5 300.00"),  # the worse mesh counts
    ("strength", ENTRY, told("arm_30_web_right", "yield", stress_mpa=0, coarse_mpa=0), "above zero"),
    ("strength", ENTRY, told("arm_30_web_right", "yield", stress_mpa=-100.0), "above zero"),
    ("strength", ENTRY, told("arm_30_tube", "shear", gone=True), "arm_30_tube has no shear stress"),  # Rev 4 checked one arm stress
    ("strength", ENTRY, told("arm_30_tube", "hoop_tensile", gone=True), "arm_30_tube has no hoop_tensile stress"),
    ("strength", ENTRY, told("arm_30_tube", "shear", kind="allowable"), "no such strength for arm_tube"),  # Rev 4: 600 MPa
    ("strength", ENTRY, told("arm_30_tube", "shear", material="laminate"), "material is laminate, in the CAD arm_tube"),
    ("strength", ENTRY, told("arm_30_tube", "shear", part="ghost"), "not in both"),
    ("strength", ENTRY, lambda x: [*x, x[0]], "is listed twice"),
    ("strength", ENTRY, told(HUB, "combined", gone=True), "hub_plate_lower has no combined stress"),
    ("strength", ENTRY, told(HUB, "axial_tensile", state_mpa=None), "no state_mpa"),
    ("strength", ENTRY, told(HUB, "axial_tensile", state_mpa=[50.0, 0, 2]), "20 MPa, but its state_mpa gives 50"),
    ("strength", ENTRY, told(HUB, "combined", state_mpa=[1.0, 0, 0]), "the combined point has index 0.000, another point has"),
    # 0.6 x 430 / 1.5 = 172 MPa in tension and 75 / 1.5 = 50 MPa in shear: 80% of both at one point fails, though each alone passes.
    ("strength", ENTRY, told(HUB, "combined", state_mpa=[0.8 * 172, 0, 0.59 * 50]), None),
    ("strength", ENTRY, told(HUB, "combined", state_mpa=[0.8 * 172, 0, 0.61 * 50]), "hub_plate_lower: combined index 1.01, limit 1 (each stress alone may still pass)"),
    ("strength", ENTRY, stressed("axial_tensile", 173.0, [0, 173.0, 0]), "hub_plate_lower axial_tensile: stress x 1.5 259.50 MPa, limit 258"),
    ("strength", ENTRY, told("leg_front_left_brace", "combined", state_mpa=[-20.0, 0, 10]), None),
    ("strength", ENTRY, told("leg_front_left_brace", "combined", state_mpa=[-20.0, 3.0, 10]), "the design files give no hoop_tensile strength for woven"),
    ("strength", (*SEARCHED, "tube_strength_if_missing_mpa", "shear"), 14.0, "leg_front_left_brace shear: stress x 1.5 15.00 MPa, limit 14"),
    ("strength", ("ev", "stress", "allowables_mpa"), {"laminate": {"bearing": 313.0, "axial_tensile": 258.0}, "arm_tube": {"shear": 60.0}}, None),
    ("strength", ("ev", "stress", "allowables_mpa"), {"laminate": {"bearing": 1370.0}}, "laminate bearing: 1370 MPa was used, the design files give 313"),
    ("strength", BOLT, lambda b: pushed(b, 313 * 16 / 1.5), None),
    ("strength", BOLT, lambda b: pushed(b, 314 * 16 / 1.5), "bolt 0 (m4) on hub_plate_lower: bearing stress x 1.5 314.00 MPa, limit 313"),
    ("strength", BOLT, lambda b: pushed(b, 1370 * 16 / 1.5), "bearing stress x 1.5 1370.00 MPa, limit 313"),
    ("strength", (*BOLT, "tension_n"), 800 * 8.78 / 1.5, "uses 1.0"),  # full tension leaves nothing for shear
    ("strength", BOLT, lambda b: {**b, "tension_n": 0.99 * 800 * 8.78 / 1.5}, None),
    ("strength", (*BOLT, "shear_n"), 50.0, "pushes hub_plate_lower with 200 N but carries only 50 N"),
    ("strength", (*BOLT, "bearing_n", HUB), GONE, "bolt 0 (m4): no force on hub_plate_lower"),
    ("strength", (*BOLT, "tension_n"), -1.0, "without a sign"),
    ("strength", BOLT, GONE, "no force for 1 of 15 bolts"),
    ("strength", (*STRESS, 0, "bolts"), lambda x: [{**b, "tension_n": 0, "shear_n": 0, "bearing_n": dict.fromkeys(b["bearing_n"], 0)} for b in x], "the bolts carry nothing"),
    ("strength", ("ev", "stress", "thickness_mm", "arm_30_web_right"), GONE, "no thickness for arm_30_web_right"),
    ("strength", (*CAD, "bolts"), [], "no bolts between structural parts"),
    ("strength", ("parts", "_materials", "steel_bolt_8_8"), GONE, "no bolt_tensile strength for grade 8.8"),
    ("strength", ("parts", "arm_tube", "shear_strength_mpa"), GONE, "no such strength for arm_tube"),
    ("strength", ("req", "strength_safety_factor", "value"), 0.9, "below 1"),
    ("strength", ("req", "strength_safety_factor"), GONE, "not decided"),
    ("strength", ("req", "stress_within_allowable", "value"), False, "needs a new rule"),
    ("load_cases", STRESS, [], "no analysis for hover"),
    ("load_cases", (*STRESS, 11), GONE, "no analysis for hard_landing_forward"),
    ("load_cases", ("ev",), lambda e: {**e, "loads": {**e["loads"], "cases": e["loads"]["cases"][:11]}, "stress": {**e["stress"], "analyses": e["stress"]["analyses"][:11]}},
     "no analysis for hard_landing_forward"),  # missing from both files
    ("load_cases", (*STRESS, 9), GONE, "no analysis for handling_two_tips"),
    ("load_cases", STRESS, lambda x: [*x, x[0]], "2 analyses for hover"),
    ("load_cases", STRESS, without("leg_front_left_brace"), "hard_landing_one_side: leg_front_left_brace is not covered"),
    ("load_cases", STRESS, lambda x: [*without("leg_front_left_brace")(x[:1]), *x[1:]], "hover: leg_front_left_brace is not covered"),
    ("load_cases", ("ev", "stress", "left_out"), [], "cover is not covered"),
    ("load_cases", ("ev", "stress", "left_out", 0, "why"), "", "cover is left out without a reason"),
    ("load_cases", ("ev", "stress", "left_out"), lambda x: [*x, {"part": "leg_front_left_brace", "why": "small"}], "leg_front_left_brace is left out but joins 2 parts"),
    ("load_cases", (*CAD, "contacts_not_joints"), [{"a": "cover", "b": "leg_front_left_guide"}], "cover is left out but joins 2 parts"),
    ("load_cases", (*LOAD, 7, "applied", 0, "at_mm"), [0, 0, 100], "cover is left out but carries an outside load"),  # such as a parachute lug
    ("load_cases", (*CAD, "parts"), [], "no structural parts"),
]


def supported(a, share):
    """The restraints carry a share of the outside load, and the inertia loads carry less."""
    return {**a, "inertia": scaled(a["inertia"], 1 - share), "reactions": scaled(a["inertia"], share)}


def pushed(bolt, n):
    return {**bolt, "tension_n": 0.0, "shear_n": n / 2, "bearing_n": {**bolt["bearing_n"], HUB: n}}


def self_test():
    failed = []
    for name in CHECKS:
        if got := faults_after(name):
            failed.append(f"{name}: sample design should pass, got {got}")
    if got := faults_after("load_balance", drawn=True):
        failed.append(f"load_balance: sample airframe should pass, got {got}")
    for check, path, value, want, drawn in [(*c, False) for c in CASES] + [(*c, True) for c in DRAWN]:
        try:
            got = "; ".join(faults_after(check, path, value, drawn))
        except Exception as e:
            got = f"{type(e).__name__}: {e}"
        if (got != "") if want is None else (want not in got):
            failed.append(f"{check} {path[-3:]}: wanted {want!r}, got {got!r}")
    assert not failed, "\n" + "\n".join(failed)
    assert {c[0] for c in CASES + DRAWN} == set(CHECKS), "a check has no failing case"

    # The old motor's table must not pass for the chosen motor; the chosen motor's own table must.
    parts, rev4_curve = load("design/parts.json"), [[r[2], r[3], r[5]] for r in model_table("P80_III_G30_BENCH")]
    rows = bench(parts["motor"])
    assert curve_faults(rev4_curve, rows) and voltage_faults(47.5, parts["battery_pack"]["nominal_voltage_v"])
    assert not curve_faults([[r["thrust_g"], r["current_a"], r["rpm"]] for r in rows], rows)

    # Motor rating: 44 kg on six motors is 7.33 kg each, and 42 kg is exactly 7 kg each.
    assert "7.33 kg, limit 7 kg (the rating allows at most 42 kg" in motor_rating_faults(44.0, 6, [5000, 7000])[0]
    assert not motor_rating_faults(42.0, 6, [5000, 7000]) and motor_rating_faults(42.01, 6, [5000, 7000])

    # Whatever a strength result leans on without proof must be named, so it stays PROVISIONAL.
    s = copy.deepcopy(fixed_airframe())
    s["parts"]["_materials"]["al6061_t651_plate"]["confirmed"], s["req"]["strength_safety_factor"]["status"] = False, "proposed"
    s["ev"]["stress"]["analyses"][0]["strength"] = told("arm_30_tube", "hoop_tensile", stress_mpa=0, coarse_mpa=0, state_mpa=[0, 0, 0])(s["ev"]["stress"]["analyses"][0]["strength"])
    s["ev"]["cad"]["bolts"].append({"size": "m5 lock pin", "grade": None, "through": ["hub_plate_lower", "hub_plate_upper"]})
    for a in s["ev"]["stress"]["analyses"]:
        a["bolts"].append({"bolt": 15, "tension_n": 1.0, "shear_n": 1.0, "bearing_n": {"hub_plate_lower": 1.0, "hub_plate_upper": 1.0}})
    files = {**s["files"], OPTIONS: json.dumps(s["options"])}.__getitem__
    assert run_check(strength, s["req"], s["parts"], lambda n: (s["ev"][n], []), files) == ([], {
        "material al6061_t651_plate", "strength_safety_factor", "sheet (no strength data)", "laminate modulus (assumed)", "laminate bearing strength (assumed)",
        "laminate strength across (taken as along)", "woven axial_compressive strength (assumed)", "woven shear strength (assumed)", "woven hoop_tensile strength (missing)",
        "woven hoop_compressive strength (missing)", "bolt preload, clamp slip and glued joints (not in the stress model)",
        "hoop stress in arm_tube (not given by the stress model)", "m5 lock pin (no strength data)"})
    assert run_check(load_cases, s["req"], s["parts"], lambda n: (s["ev"][n], []), files)[1] == {"cover (left out of the stress model)"}
    # A leg that cannot meet its limits is reported even while the landing calculation is missing.
    def no_landing(name):
        if name == "landing":
            raise NoEvidence("landing.json")
        return s["ev"][name], []
    s["ev"]["structure"]["runs"][0]["gear"]["stroke_m"] = 0.1
    assert any("weakest core" in f for f in run_check(parachute_landing, s["req"], s["parts"], no_landing, files)[0])

    # Loads from the CAD, by hand. 10 kg lifted by 100 N: a 1 kg motor at 1 m holds back 10 N, half a metre of 1 kg/m tube 5 N at 0.75 m.
    body = SimpleNamespace(kg=10, cg=[0, 0, 0], inertia=[1, 2, 4], motor_kg=1, motor_own=[0, 0.5, 0], motors=[[1, 0, 0.1], [-1, 0, 0.1]], tube_kg_per_m=1, tube_end=1.0)
    lift = [((0, 0, 100), (0, 0, 0), (0, 0, 0))]
    for with_tube, force, moment in ((False, -10, 5), (True, -15, 6.25)):
        (_, _, z), (_, y, _) = arm_section(lift, body, 0, 0.5, with_tube)
        assert math.isclose(z, force) and math.isclose(y, moment), (z, y)
    # 2 Nm about y turns it at 1 rad/s2: the motor moves 0.1 m/s2 forward and 1 m/s2 down, and its own 0.5 kg m2 resists.
    (x, _, z), (_, y, _) = arm_section([((0, 0, 0), (0, 2, 0), (0, 0, 0))], body, 0, 0.5, False)
    assert math.isclose(x, -0.1) and math.isclose(z, 1) and math.isclose(y, -0.5 - 0.5 * 1 - 0.1 * 0.1)
    # Three lines at 45 degrees share 300 N as 100 N up and 100 N inwards each.
    corners = [(math.cos(w), math.sin(w), 0) for w in (0, 2 * math.pi / 3, -2 * math.pi / 3)]
    assert all(math.isclose(f[2], 100) and math.isclose(dot(f, at), -100) for f, _, at in line_loads(corners, (0, 0, 1), 300))
    # An upright leg with 1 N sideways at 2 m, braced at 1 m by a 45 degree brace: hinged, 2 N across the leg; over a plate 1 m higher, 2.25 N.
    upright = SimpleNamespace(node=(0, 0, 0), foot=(0, 0, -2), cos=1, sin=0)
    assert all(map(math.isclose, brace_range(upright, (1, 0), ((-1, 0), (0, -1)), 1, 0), (2 * math.sqrt(2), 2.25 * math.sqrt(2))))
    assert combined_index([100, -50, 30], {"axial_tensile": 300, "hoop_compressive": 150, "shear": 90}, 1.5) == (0.75, [])
    assert combined_index([-100, 0, 0], {"axial_tensile": 300}, 1.5) == (0, ["axial_compressive"])
    # 4 x 500 N under 40 kg stops at 50 - g: 3 m/s needs 4.5 / 40.19 = 112 mm. 4 x 1000 N gives 4000 / 392.3 - 1 = 9.2 g.
    legs = SimpleNamespace(weak_n=500, limit_n=1000, cos=1.0, room_m=0.112)
    assert not crush_faults(legs, {"full": 40}, {"full": 3.0}, 9.2) and len(crush_faults(SimpleNamespace(**{**vars(legs), "room_m": 0.1119}), {"full": 40}, {"full": 3.0}, 9.19)) == 2
    real = leg_statics({"core_grade": "x", "core_diameter_mm": 36, "foot_half_width_m": 0.33, "height_m": 0.551, "stroke_m": 0.25}, {
        "structure_data": {"crushable_absorbers": {"x": [0.83, 48]}}, "structure_search": {
            "gear": {"leg_node_x_m": 0.18, "leg_node_y_m": 0.2}, "clamp": {"crown_mm": 4.0}, "sampled": {"crush_strength_factor": {"range": [0.9, 1.3]}}}}, 40.0)
    assert math.isclose(math.degrees(math.asin(real.sin)), 13.857, abs_tol=0.001) and math.isclose(real.limit_n, 1098.3, abs_tol=0.1) and math.isclose(real.weak_n, 760.4, abs_tol=0.1)

    # Physics against known answers.
    assert math.isclose(air_density(0, 25), 1.184, abs_tol=0.001) and math.isclose(air_density(216, 45), 1.0814, abs_tol=0.001)
    motors = sample_design()["ev"]["cad"]["motors"]
    assert math.isclose(sum(best_balanced_thrusts(motors, [0, 0, 0], 0, 1.0)), 4)  # the opposite motor must stop
    assert sum(best_balanced_thrusts(motors, [1, 0, 0], 0, 1.0)) == 0  # weight towards the failed motor
    assert 3.9 < sum(best_balanced_thrusts(motors, [1, 0, 0], 0, 1.0, may_yaw=True)) <= 4
    lopsided = best_balanced_thrusts(motors, [-50, 20, 0], 0, 1.0)
    assert 3.9 < sum(lopsided) < 4.001 and lopsided[3] > 0 and all(0 <= t <= 1 for t in lopsided)
    assert all(abs(sum(t * (m["position_mm"][k] - c) for t, m in zip(lopsided, motors))) < 1e-6 for k, c in ((0, -50), (1, 20)))
    assert abs(sum(t * m["spin"] for t, m in zip(lopsided, motors))) < 1e-9
    rev4_chute = {"descent_speed_m_s": 4.12, "at_mass_kg": 43.71, "at_density_kg_m3": 1.225}
    assert math.isclose(landing_stroke_mm(rev4_chute, 43.71, 1.0814, 5, 1), 196.5, abs_tol=1)
    # Vibration, 44 kg on six X9 G2L units: known clamped, heave, roll and pitch frequencies.
    tube = {"axial_modulus_mpa": 97560.0, "outside_diameter_mm": 40.0, "inside_diameter_mm": 37.0, "mass_kg_per_m": 0.277}
    radius = tip_gap_radius(0.914, 6, 0.1)
    clamped_hz, tip_kg = clamped_arm(tube, 1.532, radius - 0.275)
    known = free_modes(clamped_hz, tip_kg, 44 - 6 * tip_kg, 0.7, 1.25, [t[:2] for t in arm_tips(6, radius)])
    for name, hz, tolerance in (("arms", 20.1, 0.05), ("heave", 22.7, 0.05), ("roll", 56, 0.5), ("pitch", 44, 0.5)):
        assert abs(known[name] - hz) < tolerance, known

    # Maximum thrust through both measured voltages; one test falls back to rpm proportional to voltage.
    two_tests = {**parts["motor"], "count": 6, "bench_voltage_v": 54.0, "low_voltage_v": 48.0, "low_voltage_max_thrust_g": 20000}
    top, still = max(r["thrust_g"] for r in rows), bench_density(two_tests)
    assert math.isclose(max_thrust_n(two_tests, still, 48.0), 20 * G) and math.isclose(max_thrust_n(two_tests, still, 60.0), top / 1000 * G)
    assert math.isclose(max_thrust_n(two_tests, still, math.sqrt(48 * 54)), math.sqrt(20000 * top) / 1000 * G)
    assert math.isclose(max_thrust_n({**two_tests, "low_voltage_v": None}, still, 27.0), top / 4000 * G)

    # Load cases, by hand. The second arm has 100 N pulling along it, which bends nothing.
    hover_arm = {"azimuth_deg": 30, "tip_force_n": [0, 0, 60.474], "tip_moment_nm": [0, 0, 0]}
    side_arm = {"azimuth_deg": 90, "tip_force_n": [3, 100, 4], "tip_moment_nm": [0, 2, 0]}
    for arm, by_hand in ((hover_arm, (60.474, 42.332, 0)), (side_arm, (5, 3.5, 2))):
        assert all(math.isclose(got, w, abs_tol=0.001) for got, w in zip(arm_root_loads(arm, 0.7), by_hand)), arm
    given = {**{k: 1.0 for _, names in LOADS.values() for k in names}, "gust_thrust_ratio": 1.43, "motor_failure_thrust_ratio": 2.6, "landing_speed_m_s": 2.5, "landing_stroke_m": 0.1,
             "absorber_efficiency": 0.7, "parachute_rated_speed_m_s": 4.6, "parachute_rated_mass_kg": 51.7, "parachute_deceleration_limit_g": 5.0}
    want = expected_loads(46.0, two_tests, 1.0, {
        "temperature_min_c": 0.0, "temperature_max_c": 45.0, "altitude_max_m": 2000.0, "temperature_at_altitude_max_c": 30.0,
        "hover_time_condition": "Delhi_216m_45C"}.__getitem__, given.__getitem__)
    lift = {name: sum(f[2] for f, _, _ in sets[0]) / 46 / G for name, sets in want.items()}
    for name, factor in (("hover", 1), ("gust", 1.43), ("yaw_and_pitch", 1), ("motor_failure", 1), ("hard_landing_level", 5.552),
                         ("hard_landing_one_side", 5.552), ("parachute_landing", 6), ("handling_two_tips", 1), ("motor_failure_peak", 2.6 * 4 / 6)):
        assert math.isclose(lift[name], factor, abs_tol=0.001), (name, lift[name])
    assert math.isclose(want["motor_failure"][0][1][0][2], 112.776, abs_tol=0.001)
    assert [round(f[2], 2) for f, _, _ in want["motor_failure_peak"][0]] == [0, 195.48, 195.48, 0, 195.48, 195.48]
    assert all(f[1] * at[1] > 0 > at[2] for loads in want["hard_landing_one_side"] for f, _, at in loads if any(f))  # outwards, adding to the roll
    # Three quarters of the load on the feet 1 m to the left tilts the drone by half the load x 1 m; the side load acts 1 m down.
    given["landing_one_side_share"] = 0.75
    req = {"temperature_min_c": 0.0, "temperature_max_c": 45.0, "altitude_max_m": 2000.0, "temperature_at_altitude_max_c": 30.0, "hover_time_condition": "Delhi_216m_45C"}
    shared = expected_loads(46.0, two_tests, 1.0, req.__getitem__, given.__getitem__)["hard_landing_one_side"][0]
    total = 5.5524 * 46 * G
    for got, by_hand in ((sum(f[2] for f, _, _ in shared), total), (sum(f[1] for f, _, _ in shared), total), (sum(cross(at, f)[0] for f, _, at in shared), 1.5 * total)):
        assert math.isclose(got, by_hand, rel_tol=1e-4), (got, by_hand)
    (_, speed, stroke), = parachute_descent(46.0, [1.0814], given.__getitem__)
    assert math.isclose(speed, 4.618, abs_tol=0.002) and math.isclose(stroke, 0.3107, abs_tol=0.0003)
    assert all(map(math.isclose, torque_and_speed(two_tests, rows[0]["thrust_g"] / 4000 * G, still),
                   (rows[0]["torque_nm"] / 4, rows[0]["rpm"] / 2 * math.pi / 30)))
    # 10 kg with 1 kg on each of six 1 m arms, no tubes: tilt inertia is 1 + 3 = 4 and yaw inertia 1 + 6 = 7 kg m2.
    turned = tip_loads([((0, 0, 100), (4, 0, 7), (0, 0, 0))], 10, 1, 0, 0.1, 1.0, 6, 1, 0)
    for (x, y, _), (force, moment) in zip(arm_tips(6, 1.0), turned):
        assert all(math.isclose(got, w, abs_tol=1e-9) for got, w in zip(force, (y, -x, -10 - y))) and moment == [0, 0, 0]
    # Six 1 kg tubes from the centre to 1 m have tilt inertia 6 x (1/3) / 2 = 1, so 2 Nm on 1 + 1 gives 1 rad/s2.
    (_, _, z), _ = tip_loads([((0, 0, 0), (2, 0, 0), (0, 0, 0))], 10, 1e-9, 1, 0, 1.0, 6, 1, 0)[1]
    assert math.isclose(z, -1e-9, rel_tol=1e-6)
    # 4 kg at 0.5 m height lifts the centre of gravity to 0.2 m; tilt inertia is 1 + 3 + 6 x 0.04 + 4 x 0.09 = 4.6.
    (_, y, z), _ = tip_loads([((0, 0, 0), (4.6, 0, 0), (0, 0, 0))], 10, 1, 0, 0.1, 1.0, 6, 1, 0.5)[1]
    assert math.isclose(z, -1) and math.isclose(y, -0.2)

    # Unsourced assumptions must be named, so the result stays PROVISIONAL.
    s = sample_design()
    s["options"]["load_assumptions"]["gust_thrust_ratio"]["status"] = "needs a source"
    s["options"]["load_assumptions"]["motor_failure_thrust_ratio"]["status"] = "derived"
    s["options"]["load_assumptions"]["parachute_opening_force_n"]["status"] = "derived"
    s["ev"]["loads"]["cases"][0]["assumptions"] = ["something else"]
    files = {**s["files"], OPTIONS: json.dumps(s["options"])}
    assert run_check(load_balance, s["req"], s["parts"], lambda n: (s["ev"][n], []), files.__getitem__) == (
        [], {"gust_thrust_ratio (needs a source)", "something else (needs a source)", "motor_failure_thrust_ratio (derived, not recalculated)",
             "parachute_opening_force_n (line snatch is not included)"})
    assert run_check(vibration, s["req"], s["parts"], lambda n: (s["ev"][n], []))[1] == {
        "vibration levels (reported by the design, not recalculated)"}

    # Design search, against hand calculations.
    s = sample_design()
    motor, two = s["options"]["motors"].values()
    volts, table = hover_table(two, 52.0)
    assert volts == 54.0 and hover_table(two, 48.0)[0] == 46.0
    assert all(map(math.isclose, table_point(volts, table, 7000), (54 * 15, 2600)))
    assert all(map(math.isclose, table_point(volts, table, 500), (54 * 3 / 8, 700)))  # a quarter of the first row
    assert table_point(volts, table, 20001) is None
    assert math.isclose(full_thrust_g(table_tops(motor), 27.0, 2.0), 5000) and full_thrust_g(table_tops(motor), 60.0, 2.0) == 20000
    assert math.isclose(full_thrust_g(table_tops(two), 54.0, 2.0), 20000) and math.isclose(full_thrust_g(table_tops(two), 46.0, 2.0), 16000)
    assert full_thrust_g([(46.0, 100), (54.0, 90)], 40.0, 2.0) == 100  # never above the lowest-voltage test
    assert differs(1.0, None) and differs(None, 1.0) and differs(1.0, [1.0, 2.0]) and not differs(None, None)
    assert not differs(0.012, 0.01) and differs(0.0121, 0.01) and not differs(100.5, 100.0) and differs(100.51, 100.0)

    s["req"]["motor_failure_may_yaw"] = {"value": True, "status": "decided"}

    def reasons(**changes):
        o = copy.deepcopy(s["options"])
        for path, value in changes.items():
            group, key, field = path.split("__")
            o[group][key][field] = value
        return expected_designs(o, lambda k, default=None: s["req"][k]["value"], 44.0)

    key = ("one", 8, "big", 3, "fits")
    base = reasons()[key]
    assert math.isclose(base["arm_radius_m"], 0.88 / (2 * math.sin(math.pi / 8)))
    # Eight motors with one stopped: the opposite one stops too and six carry the drone.
    assert math.isclose(base["failure_ratio"], 6 * 20 * (49 / 54) ** 2 * air_density(2000, 30) / air_density(0, 25) / 44)
    low = reasons(assumptions__end_of_flight_voltage_v__value=47.0)  # six motors have less in hand than eight
    assert "motor failure" in low["one", 6, "big", 3, "fits"]["rejected"] and "motor failure" not in low[key]["rejected"]
    for change, value, group, reason in (
            ("motors__one__tube_mount_mm", 30.0, "rejected", "tube does not fit motor clamp"),
            ("motors__one__ambient_c", [-20, 44], "rejected", "motor too hot"),
            ("arm_tubes__fits__temperature_max_c", 64.9, "rejected", "tube too hot"),
            ("arm_tubes__fits__temperature_max_c", None, "rejected", "tube too hot"),
            ("motors__one__rated_thrust_g", [5000, 5499], "rejected", "motor above rating"),
            ("batteries__big__continuous_current_highest_claim_a", 30, "rejected", "battery current"),
            ("assumptions__end_of_flight_voltage_v__value", 35.0, "rejected", "motor failure"),
            ("batteries__big__capacity_ah", 20.0, "rejected", "hover time"),
            ("motors__one__continuous_current_a", 10.0, "rejected", "motor current"),
            ("motors__one__continuous_current_a", None, "needs_confirmation", "motor current rating"),
            ("batteries__big__mass_kg", 9.0, "rejected", "no mass left"),
            ("assumptions__other_mass_min_kg__value", 99.0, "rejected", "no mass left"),
            ("batteries__big__continuous_current_a", None, "needs_confirmation", "battery current rating"),
            ("arm_tubes__fits__confirmed", False, "needs_confirmation", "tube data")):
        good = {"batteries__big__continuous_current_a": 108}
        assert reason not in reasons(**good)[key][group] and reason in reasons(**{**good, change: value})[key][group], reason
    amps, thin = base["hover_current_a"], air_density(2000, 30) / air_density(0, 25)  # with losses, no avionics or payload
    assert math.isclose(amps, table_point(54.0, table, 5500 / thin)[0] * thin * 1.1 / 49)
    assert "motor current" not in reasons(motors__one__continuous_current_a=amps)[key]["rejected"]
    assert "motor current" in reasons(motors__one__continuous_current_a=amps - 0.001)[key]["rejected"]
    short = reasons(motors__one__tables=[{"voltage_v": 54.0, "rows": motor["tables"][0]["rows"][:2]}])[key]
    assert short["pack_current_a"] is short["hover_current_a"] is short["rotor_hz"] is None and {"motor failure", "motor above rating"} <= set(short["rejected"])

    # Structure, by hand. 334 Nm held over 90 mm shears a 40/37 mm tube at about 41 MPa.
    area, _, _, peak = tube_section(40.0, 37.0)
    assert math.isclose(334000 / 90 * peak / area, 41, abs_tol=0.2)
    s = sample_design()
    o, p, load_inputs = s["options"], s["parts"], s["options"]["load_assumptions"]
    z = sample_sizing(o, p, s["req"])
    assert z.samples[0][:2] == (1.4, 1.5) and len(z.samples) == 201
    assert z.samples[1][0] == 1.2 + random.Random(7).random() * (1.6 - 1.2) and structure_samples(o) == z.samples
    assert stop_distance(3, 0) == stop_distance(3, -1) == math.inf and stop_distance(3, 9) == 0.5
    for i in (0, 1, 50):  # the short load formulas against the general rigid-body ones, which load_balance uses
        gust, handling, pitch, _, side, _, _, centre, high = z.samples[i][:9]
        given = {k: v["value"] for k, v in load_inputs.items()} | {
            "gust_thrust_ratio": gust, "handling_lift_factor": handling, "pitch_rate_rad_s": pitch}
        general = expected_loads(z.mass, p["motor"], z.radius, lambda k: s["req"][k]["value"], given.__getitem__)
        body = z.mass, 1.0, 0.3 * (z.radius - z.root), z.root, z.radius, 6, centre, high
        gear = next(g for g in z.all_gears())
        crush = gear.crush * z.samples[i][9]
        up, at = 2 * crush / (gear.cos - side * gear.sin), (0, gear.half_width, -gear.height)
        rest = [((0, 0, z.opening_n(i)), (0, 0, 0), (0, 0, 0))], [((0, 0, 4 * crush / gear.cos), (0, 0, 0), (0, 0, 0))], [((0, side * up, up), (0, 0, 0), at)]
        wants = [general[k][-1 if k == "yaw_and_pitch" else 0] for k in ("gust", "full_thrust", "motor_failure_peak", "handling_two_tips")]
        turn = next(x for x in general["yaw_and_pitch"] if x[0][1][0] < 0 and x[0][1][2] < 0)
        for mine, loads in zip(z.flying(i, 0.25) + z.landing(i, gear, 0.25), [*wants, rest[0], turn, *rest[1:]], strict=True):
            tips = [root_section(f, m, arm, z.radius - 0.25) for (f, m), arm in zip(tip_loads(loads, *body), z.arms)]
            assert all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6) for a, b in zip(mine, map(max, *tips))), (i, mine, tips)
    # A brace holds the leg against F at the foot: moments about the hub pin give brace force x its distance = F x leg length.
    x, y, node = gear.half_width - 0.2, gear.height - z.block / 2000, 0.2
    leg = math.hypot(x, y)
    held = leg - gear.stroke - 0.02
    end = node + held * x / leg, -held * y / leg  # where the brace meets the guide; its other end is at the centre
    distance = abs(node * end[1]) / math.hypot(*end)
    area, _, second, _ = tube_section(25.0, 22.0)
    most = min(650 * area, math.pi ** 2 * 64000 * second / (1000 * math.hypot(*end)) ** 2)
    assert math.isclose(gear.factors[-1], 1.5 * leg / distance / most, rel_tol=1e-9)
    # The star of six 100 mm strips reaching 250 mm: strips of 25000 mm2, less the overlap of a hexagon 100 mm across.
    frame = next(f for f in z.all_frames("fits") if f.bolt == "m4" and f.outer == 0.24 and f.width == 15 and f.kind == "two_station")
    strip, end = 2 * (24.2 + 3 * 4), 240 + 3 * 4 - 15 / 2
    star = 6 * (strip * end - strip ** 2 * math.sqrt(3) / 2) + 6 * strip ** 2 * math.sqrt(3) / 4  # six strips from the hexagon's faces, plus it
    rim = 1000 * (math.hypot(0.18, 0.20) + 0.010) + 40 / 2  # 10 mm outside a 40 mm guide tube
    black = next(q for q in frame.plates if q[1:3] == ("black", 3.0))
    assert math.isclose(black[0] - black[3], 2 * 4.5e-6 * (star + 0.25 * (math.pi * rim ** 2 - star)), rel_tol=1e-9)
    slim = z.make_frame("slim", "two_station", 0.24, 0.12, 15, "m4", "8.8", 1.0)
    assert math.isclose(1000 * (black[4] - next(q[4] for q in slim.plates if q[1:3] == ("black", 3.0))), 15 / 2)  # a 25 mm guide tube needs less plate
    # Webs 48 mm tall and 1 mm thick with 300 N over the spacing. The plate factor is 5.34 + 4 (48/96)^2, or 4 + 5.34 (48/24)^2 when closer than the height.
    unit = math.pi ** 2 * 68900 / (12 * (1 - 0.33 ** 2)) / 48 ** 2
    for apart, k in ((96, 6.34), (48, 9.34), (24, 25.36)):
        use = z.web_use(0, frame._replace(pitch=apart), [300 * apart], 1.0)[0]
        assert math.isclose(use, 1.5 * 300 / (2 * 48) / min(0.93 * 186, k * unit), rel_tol=1e-9), apart
    assert math.isclose(z.web_use(0, frame._replace(pitch=24), [300 * 24], 0.2)[0], 1.5 * 300 / (2 * 48 * 0.2) / (25.36 * unit * 0.2 ** 2), rel_tol=1e-9)
    assert z.make_frame("fits", "two_station", 0.24, 0.19, 20, "m4", "8.8", 1.0) == "stations too close or too narrow"
    assert z.make_frame("fits", "two_station", 0.24, 0.05, 20, "m4", "8.8", 1.0) == "neighbouring blocks touch"
    assert z.make_gear("below", 0.30, "fits", "slim", "hexcel_firm", 22, 0.25, 0.1) == "tips over too easily"  # 25 degrees
    assert z.make_gear("top", 0.36, "fits", "slim", "hexcel_firm", 37, 0.25, 0.1) == "core does not fit"

    # The search must agree with trying every combination in full, sample by sample.
    def passes_all(use):
        return max(use(0)) <= 1 and sum(max(use(i)) > 1 for i in range(1, 41)) <= 1
    # The wide guide weighs the same and is stronger, but needs larger plates.
    short = sample_sizing(o, p, s["req"], samples=40, gear={**o["structure_search"]["gear"], "guide_plunger": [["wide", "slim"], ["fits", "slim"]]})
    least = math.inf
    for gear in short.all_gears():
        if gear.decel_g > 8 or not passes_all(lambda i: short.gear_use(i, gear)):
            continue
        for f in short.all_frames(gear.guide):
            need = [short.demand(i, f, gear) for i in range(41)]
            if passes_all(lambda i: short.frame_use(i, f, need[i])):
                fits = [[x[0] for x in options if passes_all(lambda i: use(i, f, need[i], *pick(x)))] for options, use, pick in (
                    (f.plugs, short.plug_use, lambda x: x[1:]), (f.webs, short.web_use, lambda x: x[1:]), (f.plates, short.plate_use, lambda x: x[1:3]))]
                if all(fits):
                    least = min(least, gear.kg + sum(f.kg.values()) + sum(map(min, fits)))
    gear, frame, plug, web, plate, _ = short.lightest_design(8)
    assert math.isclose(least, gear.kg + sum(frame.kg.values()) + plug[0] + web[0] + plate[0], abs_tol=1e-6), least
    assert short.lightest_design(5) is None

    # Allowances and budget at their edges.
    described = {"gear": {"failures": 4}, "root": {"failures": {"frame": 4, "plug": 2, "web": 2, "plate": 2}}, "chute": {"failures": 2},
                 "union_failures": 16, "utilisation": {"brace": {"base": 1.0}}}
    allowed = {"gear": 4, "frame": 4, "plug": 2, "web": 2, "plate": 2, "chute": 2}
    assert not allowance_faults(described, allowed)
    assert "anything fails" in allowance_faults({**described, "union_failures": 17}, allowed)[0]
    assert "gear fails in 5 samples, 4 allowed" in allowance_faults({**described, "gear": {"failures": 5}}, allowed)
    assert "base case" in allowance_faults({**described, "utilisation": {"brace": {"base": 1.001}}}, allowed)[0]
    assert not budget_faults(3.0, 3.0, True) and "1.88 kg over" in budget_faults(4.86, 2.98, False)[0]
    assert len(budget_faults(4.86, 2.98, True)) == 2  # says it fits when it does not
    assert not lighter_faults(3.001, 3.0, "") and lighter_faults(3.002, 3.0, "")

    # A limit that nothing can meet is named for the owner; a decided one that can be met is settled.
    def structure_result(**limit):
        x = sample_design()
        x["options"]["load_assumptions"]["parachute_deceleration_limit_g"].update(limit)
        for r in x["ev"]["structure"]["runs"]:
            r["limit_needs_owner"] = limit.get("value") != 8.0
        return run_check(structure_sizing, x["req"], x["parts"], lambda n: (x["ev"][n], []), {**x["files"], OPTIONS: json.dumps(x["options"])}.__getitem__)
    always = {"structure_search settings (need sources)", "battery_pack", "motor_failure_may_yaw (undecided)"}
    assert structure_result() == ([], always | {"parachute landing at 8 g needs your decision (5 g cannot be met)"})
    assert structure_result(value=8.0, status="decided") == ([], always)
    assert "parachute_deceleration_limit_g (needs a source)" in structure_result(status="needs a source")[1]

    # Flight simulation, by hand. The published first number of splitmix64 for this seed; then falls with known answers.
    assert splitmix(1234567, 0) == 6457827717110365317
    assert flight_draw({"seed": 1234562}, "parachute", 0, 0) == (6457827717110365317 >> 11) / 2 ** 53
    release, _, factor = opening(1e7, 1.2, 0.0, 40.0, 2.0, 0.001, 2.0, 3000.0)
    assert math.isclose(release, math.hypot(3000, 2 * G)) and math.isclose(factor, 1, abs_tol=0.001)  # too heavy to slow down
    _, peak, _ = opening(40.0, 1.2, 0.0, 40.0, 0.01, 0.0001, 2.0, 0.0)
    assert peak == 40 * G  # opened almost at rest, the drag only climbs to the weight
    coarse, fine = (opening(41.0, 1.2, 0.35, 41.15, 1.7, 19.5, 2.0, 7.0, n) for n in ((100, 1000), (400, 8000)))
    assert all(math.isclose(a, b, rel_tol=1e-7) for a, b in zip(coarse, fine))
    force = {"value": 5100.0, "range": [550.0, 5100.0]}
    assert not opening_force_faults(force, [550.0, 1000.0, 5100.0])
    assert [len(opening_force_faults(force, f)) for f in ([550.0, 5100.1], [549.9, 5100.0])] == [2, 1]
    assert [quantile(range(1, 1001), q) for q in (0.5, 0.99, 0.999, 1)] == [500, 990, 999, 1000]

    # Mass properties by hand: 2 kg at x = +/-1 m and 4 kg at the centre, each piece with its own 0.1 kg m2 about every axis.
    pieces = [{"unit_mass_kg": 2.0, "positions_mm": [[1000, 0, 0], [-1000, 0, 0]], "own_inertia_kg_m2": [0.1] * 3},
              {"unit_mass_kg": 4.0, "positions_mm": [[0, 0, 0]], "own_inertia_kg_m2": [0.1] * 3}]
    total, centre, inertia = mass_properties(pieces)
    assert total == 8 and centre == [0, 0, 0] and all(map(math.isclose, inertia, (0.3, 4.3, 4.3)))
    pieces[1]["positions_mm"] = [[0, 0, 800]]  # the centre rises to 400: 4 x 0.4^2 above it and 4 x 0.4^2 below
    assert mass_properties(pieces)[1] == [0, 0, 400] and all(map(math.isclose, mass_properties(pieces)[2], (1.58, 5.58, 4.3)))
    unit = [[0, 0, 0], [1, 1, 1]]
    assert box_gap(unit, [[4, 5, 0], [6, 6, 1]]) == 5 and box_gap(unit, [[0.5, 0.5, 0.5], [2, 2, 2]]) == 0
    assert disc_gap([0, 0, 10], 100, 4, [[-5, -5, 0], [5, 5, 3]]) == 5 and disc_gap([0, 0, 0], 100, 4, [[103, -1, 6], [110, 1, 9]]) == 5
    assert service_minutes(8, 1, 1, {"seconds_per_screw": 20, "seconds_per_plug": 10}) == 6
    assert material_densities({"_about": "text", "steel_bolt_8_8": {}, "laminate": {}}, sample_design()["options"]) == {
        "steel_bolt_8_8": [7850.0], "laminate": [1500.0, 1500.0], "al6061_t651_plate": [2700.0]}
    # Without --measure-cad the CAD is reported as not measured, with the hash of the file as it is now.
    global ROOT
    real_root = ROOT
    with tempfile.TemporaryDirectory() as folder:
        try:
            ROOT = Path(folder)
            (ROOT / OUT).mkdir(parents=True)
            (ROOT / "x.step").write_text("solid")
            (ROOT / OUT / "cad.json").write_text('{"cad_file": "x.step"}')
            evidence("measured")
        except NoEvidence as e:
            message = str(e)
        finally:
            ROOT = real_root
    assert message == f"direct measurement of x.step {hashlib.sha256(b'solid').hexdigest()[:12]}, run with --measure-cad", message
    s = sample_design()
    s["ev"]["cad"] = with_pins(s["ev"]["cad"], 4)
    assert "m5 lock pin (no strength data)" in run_check(load_path, s["req"], s["parts"], lambda n: (s["ev"][n], []))[1]
    # Placeholders are named even if someone marks them confirmed.
    s = sample_design()
    s["parts"]["radio"]["notes"] = "PLACEHOLDER: size"
    assert "radio (placeholder)" in run_check(load_path, s["req"], s["parts"], lambda n: (s["ev"][n], []))[1]

    # Tampered evidence files.
    good = {"design/parts.json": "a", "cad/rev5/x.py": "b"}
    assert not input_faults(good, ["design/parts.json"], good)
    assert "stale" in input_faults(good, [], {**good, "cad/rev5/x.py": "c"})[0]
    assert "is missing" in input_faults(good, [], {**good, "cad/rev5/x.py": None})[0]
    assert "does not list input" in input_faults(good, ["design/requirements.json"], good)[0]
    assert "generating script" in input_faults({"design/parts.json": "a"}, [], good)[0]
    assert "Rev 4" in input_faults({"cad/rev4/x.py": "b"}, [], {"cad/rev4/x.py": "b"})[0]
    assert len(input_faults({}, ["design/parts.json"], {})) == 2
    assert OWN_INPUTS["search"] == [OPTIONS, "design/requirements.json", "model/rev5.py", "model/search.py"]
    assert len(input_faults({"model/rev5.py": "a"}, OWN_INPUTS["search"], {"model/rev5.py": "a"})) == 3
    assert OWN_INPUTS["loads"] == [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/loads.py"]
    assert OWN_INPUTS["structure"] == [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/structure.py"]
    assert OWN_INPUTS["flight_sim"] == [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/flight_sim.py"]
    assert set(OWN_INPUTS) == {"search", "loads", "structure", "flight_sim"}  # every other file must still list design/parts.json
    for bad in ("NaN", "Infinity", "1e999"):
        try:
            json.loads(bad, parse_float=finite, parse_constant=finite)
        except ValueError:
            continue
        raise AssertionError(f"{bad} was accepted")

    # States.
    problems = [{"id": 1, "needs": [], "decide": ["r"]}, {"id": 2, "needs": [1], "check": "c"}, {"id": 3, "needs": [2]},
                {"id": 4, "needs": [2], "check": "absent"}]

    def absent(d):
        raise NoEvidence("outputs/rev5/x.json")

    def states(status, confirmed, check, value=1, ev=None):
        got = evaluate(problems, {"r": {"value": value, "status": status}}, {"x": {"confirmed": confirmed}},
                       {"c": check, "absent": absent}, ev)
        assert "outputs/rev5/x.json" in got[4][1]
        return [got[i][0] for i in (1, 2, 3, 4)]

    def passes(d):
        d.part("x")
        return []

    def crashes(d):
        raise KeyError("gone")

    def undecided(d):
        d.req("margin", 0)
        return []

    assert states("decided", True, passes) == ["SOLVED", "SOLVED", "READY", "READY"]
    assert states("decided", False, passes) == ["SOLVED", "PROVISIONAL", "READY", "READY"]
    assert states("proposed", True, passes) == ["FAILING", "PROVISIONAL", "READY", "READY"]
    assert states("decided", True, passes, value=None)[0] == "FAILING"
    assert states("decided", True, undecided)[1] == "PROVISIONAL"
    assert states("decided", True, lambda d: ["bad"]) == ["SOLVED", "FAILING", "BLOCKED", "BLOCKED"]
    assert states("decided", True, lambda d: d.req("margin")) == ["SOLVED", "FAILING", "BLOCKED", "BLOCKED"]
    assert states("decided", True, crashes) == ["SOLVED", "ERROR", "BLOCKED", "BLOCKED"]
    assert states("decided", True, absent) == ["SOLVED", "READY", "BLOCKED", "BLOCKED"]
    stale = lambda name: ({}, ["is stale"])
    assert states("decided", True, lambda d: d.ev("x") and [] or [], ev=stale)[1] == "FAILING"
    assert [exit_code(s, c) for s, c in ((["SOLVED"], True), (["SOLVED"], False), (["READY"], True), (["ERROR"], False))] == [0, 3, 1, 2]

    used = {p["check"] for p in load("checks/problems.json") if "check" in p}
    assert used == set(CHECKS), f"checks and problems.json disagree: {used ^ set(CHECKS)}"
    print(f"self-test passed: {len(CHECKS)} checks, {len(CASES) + len(DRAWN)} changed designs")


def measuring_test():
    """Needs FreeCAD. Shapes with known answers, spoiled ones, then a copy of the frozen Rev 4 CAD."""
    def sample(**changed):
        job = {"cut_mm": 0, "block_up_mm": 0, "pack_up_mm": 0, **changed}
        with tempfile.TemporaryDirectory() as folder:
            in_freecad(changed.get("function", "sample_cad"), {**job, "path": f"{folder}/s.FCStd"})
            return measure_cad(f"{folder}/s.FCStd", [{"centre_mm": [40, 0, 90], "radius_mm": 30, "depth_mm": 40}], ["plate"])

    m = sample()
    assert m == sample(), "two measurements differ"
    names = [p["name"] for p in m["parts"]]
    pair = {(names[p["a"]], names[p["b"]]): p for p in m["pairs"]}
    holes = 2 * math.pi * 1.6 ** 2
    by_name = dict(zip(names, m["parts"]))
    assert math.isclose(by_name["plate"]["volume_mm3"], (4000 - holes) * 3, rel_tol=1e-6) and by_name["plate"]["solids"] == 1
    joint = pair["plate", "block"]
    assert joint["gap_mm"] < 1e-6 and math.isclose(joint["contact_mm2"], 600 - holes, rel_tol=1e-6) and joint["holes"] == [[1.6, 1.6]] * 2, joint
    glued = pair["rod", "sleeve"]
    assert math.isclose(glued["gap_mm"], 0.05, abs_tol=1e-6) and math.isclose(glued["contact_mm2"], 2 * math.pi * 10 * 20, rel_tol=0.03), glued
    assert math.isclose(pair["block", "pack"]["gap_mm"], 20, abs_tol=1e-6) and math.isclose(m["discs"][0][0], 47, abs_tol=1e-6) and m["discs"][0][1] == "pack"
    assert measured_faults(m) == [], measured_faults(m)
    for changed, words in (({"block_up_mm": 0.5}, "block touches no part of the frame, nearest is plate at 0.50 mm"),
                           ({"block_up_mm": -0.5}, "overlap by"), ({"pack_up_mm": 10}, "pack touches no part of the frame"),
                           ({"cut_mm": 4}, "plate is 2 solids, up to 4.00 mm apart"), ({"block_up_mm": 0.1}, None), ({"block_up_mm": 0.11}, "block touches no")):
        got = "; ".join(measured_faults(sample(**changed)))
        assert (got == "") if words is None else (words in got), (changed, got)

    # A narrow split block on a long tube: each half touches it over 180 degrees less the 0.5 mm split.
    half = 9 * 20 * (math.pi - 2 * math.asin(0.25 / 20))

    def clamp(loose=0, down=0):
        m = sample(function="sample_clamp", loose_mm=loose, down_mm=down)
        names = [p["name"] for p in m["parts"]]
        return m, {frozenset((names[p["a"]], names[p["b"]])): p for p in m["pairs"]}
    for loose, tolerance in ((0, 1e-6), (0.05, 0.02)):
        m, pair = clamp(loose)
        for side in ("upper", "lower"):
            assert math.isclose(pair[frozenset(("tube", side))]["contact_mm2"], half, rel_tol=tolerance), (loose, side, half, pair)
        assert len(pair[frozenset(("lower", "web"))]["holes"]) == 2 and not measured_faults(m), (pair, measured_faults(m))
    assert clamp(0.11)[1][frozenset(("tube", "upper"))]["contact_mm2"] == 0  # looser than a joint may be
    assert clamp(down=0.5)[1][frozenset(("tube", "lower"))]["contact_mm2"] == 0  # the spoiled clamp, which still meets the tube at its edges

    rev4 = measured_faults(measure_cad(ROOT / "cad/hexa_x_rev4_master.FCStd", near_mm=4.0))
    for words in ("CenterPlate_Upper_SIMP is 2 solids", *(f"BoomClamp_{n} is 3 solids, up to 2.60 mm apart" for n in range(6)),
                  *(f"Battery_14S1P_11Ah_{n} touches no part of the frame" for n in range(3))):
        assert any(words in f for f in rev4), (words, rev4)
    print(f"CAD measuring test passed: Rev 4 has {len(rev4)} faults")


# --- Main ---

def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)


def main():
    flags = set(sys.argv[1:])
    if flags - {"--self-test", "--measure-cad"}:
        sys.exit(__doc__)
    measure = "--measure-cad" in flags
    if "--self-test" in flags:
        self_test()
        return measuring_test() if measure else print("CAD measuring not tested, add --measure-cad")
    problems = load("checks/problems.json")
    results = evaluate(problems, load("design/requirements.json"), load("design/parts.json"), ev=functools.partial(evidence, measure=measure))
    titles = {p["id"]: p["title"] for p in problems}
    for state in ("ERROR", "FAILING", "PROVISIONAL", "READY", "BLOCKED", "SOLVED"):
        rows = sorted((i, d) for i, (s, d) in results.items() if s == state)
        print(f"\n{state} ({len(rows)})")
        for i, detail in rows:
            print(f"  {i:>2}  {titles[i]}" + (f"\n        {detail}" if detail else ""))

    limits = "design/requirements.json"
    committed = git("show", f"HEAD:{limits}")
    same = committed.returncode == 0 and committed.stdout == (ROOT / limits).read_bytes()
    print(f"\nLimits: {'unchanged since last commit' if same else 'DIFFERENT FROM THE LAST COMMIT, so this run cannot pass'}")
    status = git("status", "--porcelain", "--", "checks")
    print("Checks: " + ("git failed, so changes cannot be detected" if status.returncode else
                        "uncommitted changes:\n" + status.stdout.decode().rstrip() if status.stdout else "unchanged since last commit"))
    sys.exit(exit_code([s for s, _ in results.values()], same))


if __name__ == "__main__":
    main()
