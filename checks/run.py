#!/usr/bin/env python3
"""Decide which Rev 5 design problems are solved. Standard library only.

    python3 checks/run.py              run every check
    python3 checks/run.py --self-test  prove the checks can both fail and pass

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
            parts: [{name, role, structural: true|false, solids, volume_mm3}]
              role: motor, battery_pack, arm_tube, payload_mount, landing_gear, parachute, or any other word
            joints: [{a, b, type, fasteners, contact_area_mm2, gap_mm}]   type "bonded" may have 0 fasteners
            overlaps: [{a, b, volume_mm3}], pairs_checked: number of part pairs tested for overlap (all of them)
            battery_packs: [{center_mm: [x,y,z], size_mm: [x,y,z]}], battery_bay: {min_mm, max_mm}
            motors: [{position_mm: [x,y,z], spin: 1|-1}]
mass        [cad]  items: [{name, part, qty, unit_mass_kg, tolerance_kg, position_mm, cad_parts: [names]}]
              part: key in design/parts.json or null. Arm tubes also give length_m. position_mm: centre of all qty.
              One item is named "payload". Every CAD part belongs to exactly one item.
flight      [propulsion, mass, cad]  hover_time_min, avionics_power_w, end_of_flight_voltage_v (pack, under load)
arm_modes   [arm, mass, cad]  arm_tube (as above), free_length_mm, and the free-flying modes, not clamped ones:
            states: {full: STATE, empty: STATE}   with and without the payload
              STATE: {hub_mass_kg, hub_roll_inertia_kg_m2, hub_pitch_inertia_kg_m2, modes: [{name, frequency_hz}]}
              hub: everything except the motor units and the 33/140 of the free tube that moves with them
              name: heave, roll, pitch, arms (arms bending while the hub stays still). Others are allowed, not checked.
            vibration: {unbalance_kg_m, damping_ratio, flight_controller_m_s2, payload_m_s2}   the assumptions, and
              the worst level over both states and every approved rotor speed
stress      [cad, loads]  arm_tube (as above), analyses: [{name, load_case, parts: [names], cad_sha256,
              mesh_volume_mm3: {part: volume}, loads: [LOAD], reactions: [LOAD],
              elements, elements_fine, peak_mpa, peak_fine_mpa, hand_calc: {what, by_hand, by_fea},
              strength: [{part, material, kind, stress_mpa}]}]
              LOAD: {force_n: [x,y,z], moment_nm: [x,y,z], at_mm: [x,y,z]}
              load_case: hover, gust, motor_failure, hard_landing, parachute_opening, handling
              strength: the highest stress of each kind in each part, as a size without a sign. kind: yield,
                axial_tensile, axial_compressive, hoop_tensile, hoop_compressive, shear, bearing, bond_shear,
                bolt_tensile. Every structural part needs every kind that parts.json gives for its material. Arm tubes
                use material "arm_tube" and need all five kinds in TUBE_STRENGTHS. Never put strengths here.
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
            takeoff_mass_kg, geometry: {arm_radius_m, clamp_end_radius_m, lever_m}
            cases: [{name, load_case, formula, assumptions: [names in load_assumptions], applied: [LOAD], inertia: [LOAD],
              arms: [{azimuth_deg, tip_force_n, tip_moment_nm, root_shear_n, root_moment_nm, root_torsion_nm}],
              extra: {name: number}}]   the ten names in LOADS. Twist is about the arm axis pointing outwards.
              parachute_landing extra: for each approved air, a name with "speed" (m/s) and one with "stroke" (_m or _mm)

Read directly: design/options.json, sim/hexa_x_rev5/hexa_x_rev5.params and sim/hexa_x_rev5/model.sdf.
Still to be added to design/parts.json:
parachute: {mass_kg, mass_tolerance_kg, descent_speed_m_s, at_mass_kg, at_density_kg_m3}, and
_materials: {name: {strengths_mpa: {kind: value}, confirmed, source}} for everything except the arm tubes.
Keys starting with an underscore are not bought parts.

CONSTANTS agreed in the search and load contracts only, not yet in a design file:
REAL_DRONE_RATIO       0.80 to 1.05  predicted / published flight time of real drones
REAL_DRONE_AVIONICS_W  50 W          avionics power of those drones
SUN_HEATING_C          20 C          added to the air temperature for a tube in direct sun
FEET_M                 0.16, 0.39, -0.505 m  landing feet at +/-x, +/-y and z, a guess from Rev 4
"""
import ast
import collections
import copy
import functools
import graphlib
import hashlib
import itertools
import json
import math
import re
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
OUT = "outputs/rev5/"
PARAMS = "sim/hexa_x_rev5/hexa_x_rev5.params"
SDF = "sim/hexa_x_rev5/model.sdf"
OPTIONS = "design/options.json"
UPSTREAM = {"propulsion": [], "arm": [], "cad": [], "mass": ["cad"], "flight": ["propulsion", "mass", "cad"],
            "arm_modes": ["arm", "mass", "cad"], "stress": ["cad", "loads"], "landing": ["mass"], "search": [], "loads": []}
DESIGN_INPUTS = ["design/requirements.json", "design/parts.json"]  # for every file except these:
OWN_INPUTS = {"search": [OPTIONS, "design/requirements.json", "model/rev5.py", "model/search.py"],
              "loads": [OPTIONS, *DESIGN_INPUTS, "model/rev5.py", "model/loads.py"]}
LOAD_CASES = ("hover", "gust", "motor_failure", "hard_landing", "parachute_opening", "handling")
TUBE_STRENGTHS = ("axial_tensile", "axial_compressive", "hoop_tensile", "hoop_compressive", "shear")
ENERGY_USE = 0.8  # requirements.json states this only in the source text of hover_time_min
G = 9.80665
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
    "hard_landing_one_side": ("hard_landing", (*LANDING, "landing_side_load_fraction", "centre_inertia_kg_m2")),
    "parachute_opening": ("parachute_opening", ("parachute_opening_factor", "parachute_opening_speed_m_s",
                                                "parachute_drag_coefficient", "parachute_diameter_m")),
    "parachute_landing": ("hard_landing", ("parachute_rated_speed_m_s", "parachute_rated_mass_kg",
                                           "parachute_deceleration_limit_g", "absorber_efficiency")),
    "handling_two_tips": ("handling", ("handling_lift_factor",))}
FEET_M = (0.16, 0.39, -0.505)  # Rev 4 stance, a first guess stated only in the load contract: feet at +/-x, +/-y, z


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


def evidence(name):
    """Return (data, faults about its inputs)."""
    data = load(f"{OUT}{name}.json")
    listed = data.get("inputs") or {}
    needed = OWN_INPUTS.get(name, DESIGN_INPUTS) + [f"{OUT}{n}.json" for n in UPSTREAM[name]]
    if name == "cad":
        needed.append(data["cad_file"])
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
    tips, half, stance_x, (_, foot_y, foot_z) = arm_tips(n, radius_m), n // 2, (-FEET_M[0], FEET_M[0]), FEET_M

    def up(forces, places=tips, moments=itertools.repeat(none)):
        return [((0, 0, f), m, at) for f, m, at in zip(forces, moments, places)]

    gust, handling, net = use("gust_thrust_ratio"), use("handling_lift_factor"), use("parachute_deceleration_limit_g")
    full = max_thrust_n(motor, air_density(0, req("temperature_min_c")), motor["bench_voltage_v"])
    landing = weight * (1 + use("landing_speed_m_s") ** 2 / (2 * use("landing_stroke_m") * use("absorber_efficiency") * G))
    canopy = math.pi / 4 * use("parachute_diameter_m") ** 2 * use("parachute_drag_coefficient")
    opening = use("parachute_opening_factor") * 0.5 * air_density(0, 15) * use("parachute_opening_speed_m_s") ** 2 * canopy
    side = landing * use("landing_side_load_fraction")

    def turning(spin, pitch):  # every other rotor speeds up; torque and gyroscopic moment follow each rotor's spin
        shares, spins = [gust, 2 - gust] * half, [spin, -spin] * half
        worst = [[max(v) for v in zip(*(torque_and_speed(motor, s * weight / n, rho) for rho in approved_densities(req)))] for s in shares]
        gyro = pitch * use("rotor_inertia_kg_m2") * use("pitch_rate_rad_s")
        return up([s * weight / n for s in shares], moments=[(way * gyro * speed, 0, way * q) for way, (q, speed) in zip(spins, worst)])

    return {
        "hover": [up([weight / n] * n)], "gust": [up([gust * weight / n] * n)], "full_thrust": [up([full] * n)],
        "yaw_and_pitch": [turning(*way) for way in itertools.product((1, -1), repeat=2)],
        "motor_failure": [up([0 if k % half == p else weight / (n - 2) for k in range(n)]) for p in range(half)],
        "hard_landing_level": [up([landing], middle)],
        "hard_landing_one_side": [[((0, way * side / 2, landing / 2), none, (x, way * foot_y, foot_z)) for x in stance_x] for way in (1, -1)],
        "parachute_opening": [up([opening], middle)], "parachute_landing": [up([(net + 1) * weight], middle)],
        "handling_two_tips": [up([handling * weight / 2 if k % half == p else 0 for k in range(n)]) for p in range(half)]}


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


def parachute_descent(mass_kg, densities, use):
    """[(density, descent speed m/s, landing stroke m)]"""
    out = []
    for rho in densities:
        speed = use("parachute_rated_speed_m_s") * math.sqrt(mass_kg / use("parachute_rated_mass_kg") * air_density(0, 15) / rho)
        out.append((rho, speed, speed ** 2 / (2 * use("parachute_deceleration_limit_g") * G * use("absorber_efficiency"))))
    return out


def norm(v):
    return math.sqrt(sum(x * x for x in v))


# --- Rules: plain values in, list of faults out. Empty list means pass. ---

def off(name, got, want, tolerance, floor=0.0):
    """floor: the smallest difference that counts, for values that may be zero."""
    if abs(got - want) <= max(tolerance * abs(want), floor) * (1 + 1e-9):
        return []
    return [f"{name} {got:g}, should be {want:g} within {tolerance:.0%}"]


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


def arm_root_loads(arm, lever_m):
    """(shear, bending moment, twist) at the clamp end from the load at the tip. Twist is about the outward arm axis."""
    azimuth = math.radians(arm["azimuth_deg"])
    along, force = (math.cos(azimuth), math.sin(azimuth), 0), arm["tip_force_n"]
    pull = sum(a * f for a, f in zip(along, force))
    moment = [m + lever_m * c for m, c in zip(arm["tip_moment_nm"], cross(along, force))]
    twist = sum(a * m for a, m in zip(along, moment))
    return norm([f - pull * a for f, a in zip(force, along)]), norm([m - twist * a for m, a in zip(moment, along)]), twist


def arm_load_faults(arms, count, lever_m):
    want = [360 / count * (k + 0.5) for k in range(count)]
    if sorted(round(a["azimuth_deg"], 6) for a in arms) != want:
        return [f"arms must be at {', '.join(f'{w:g}' for w in want)} degrees, once each"]
    return [f for a in arms for name, mine in zip(("root_shear_n", "root_moment_nm", "root_torsion_nm"), arm_root_loads(a, lever_m))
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
        elif not 0 <= j["gap_mm"] <= 0.1:
            faults.append(f"{label} has a {j['gap_mm']:g} mm gap, limit 0.1 mm")
        elif not j["type"] or j["contact_area_mm2"] <= 0 or (j["fasteners"] < 1 and j["type"] != "bonded"):
            faults.append(f"{label} has no type, contact area or fasteners")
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


def mesh_faults(a):
    hand = a["hand_calc"]
    if min(a["peak_mpa"], a["peak_fine_mpa"], a["elements"]) <= 0 or not hand["what"] or not hand["by_hand"]:
        return ["peak stress, element count or hand calculation is missing"]
    faults = [] if a["elements_fine"] >= 2 * a["elements"] else ["finer mesh needs at least twice the elements"]
    return faults + off("peak MPa against finer mesh", a["peak_mpa"], a["peak_fine_mpa"], 0.05) + \
        off(f"{hand['what']} against hand calculation", hand["by_fea"], hand["by_hand"], 0.10)


def strength_faults(analyses, cad_parts, strengths, factor):
    """strengths: {material: {kind: MPa}}, from parts.json. The arm tube counts as a material."""
    if not analyses:
        return ["no analyses"]
    if factor < 1:
        return [f"strength_safety_factor {factor:g} is below 1"]
    parts, faults, materials = {p["name"]: p for p in cad_parts}, [], {}
    for a in analyses:
        kinds = {n: set() for n in a["parts"]}
        for s in a.get("strength", []):
            n, material, kind, stress = s["part"], s["material"], s["kind"], s["stress_mpa"]
            label = f"{a['name']}: {n} {kind}"
            if n not in kinds or n not in parts:
                faults.append(f"{label}: part is not in both this analysis and the CAD")
                continue
            kinds[n].add(kind)
            if materials.setdefault(n, material) != material:
                faults.append(f"{label}: material is {material}, elsewhere {materials[n]}")
            limit = strengths.get(material, {}).get(kind)
            if (parts[n]["role"] == "arm_tube") != (material == "arm_tube"):
                faults.append(f"{label}: arm tubes, and only arm tubes, use material arm_tube")
            elif not limit or limit <= 0:
                faults.append(f"{label}: parts.json gives no {kind} strength for {material}")
            elif stress <= 0:
                faults.append(f"{label}: stress must be above zero")
            else:
                faults += at_most(f"{label}: stress x {factor:g}", stress * factor, limit, "MPa")
        for n in kinds:
            if n in parts and parts[n]["role"] == "arm_tube":
                faults += [f"{a['name']}: {n} has no {k} stress" for k in TUBE_STRENGTHS if k not in kinds[n]]
            elif n in parts and parts[n]["structural"]:
                needed = sorted(strengths.get(materials.get(n), {})) or [""]
                faults += [f"{a['name']}: {n} has no {k} stress".replace("  ", " ") for k in needed if k not in kinds[n]]
    return faults


def load_case_faults(analyses, structural):
    if not structural:
        return ["no structural parts"]
    cases = {a["load_case"] for a in analyses}
    covered = {n for a in analyses for n in a["parts"]}
    return [f"no analysis for {c}" for c in LOAD_CASES if c not in cases] + \
        [f"{n} is in no analysis" for n in structural if n not in covered]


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
    items, cad = d.ev("mass")["items"], d.ev("cad")
    return at_most("worst-case takeoff mass", worst_mass(items), d.req("takeoff_mass_max_kg"), "kg") + \
        mass_item_faults(items, {k: d.part(k) for k in d.part_names}, d.req("payload_mass_max_kg"),
                         [p["name"] for p in cad["parts"] if p["role"] != "payload"])


def hover_time(d):
    flight, m, b = d.ev("flight"), d.part("motor"), d.part("battery_pack")
    if d.req("hover_time_battery_state") != "new" or flight["avionics_power_w"] <= 0:
        return ["this check needs a new battery and an avionics power above zero"]
    power, _ = rotor(m, worst_mass(d.ev("mass")["items"]) * G / m["count"], hover_density(d.req))
    watts = m["count"] * power * (1 + d.req("hover_loss_allowance_pct") / 100) + d.req("payload_power_in_hover_time_w") + flight["avionics_power_w"]
    estimate = 60 * ENERGY_USE * b["capacity_ah"] * b["nominal_voltage_v"] * b["count"] / watts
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
    e, chute, mass = d.ev("landing"), d.part("parachute"), worst_mass(d.ev("mass")["items"])
    if not chute:
        return ["parts.json has no parachute"]
    if not 0 < e["absorber_efficiency"] < 1 or e["deceleration_g"] <= 0:
        return ["absorber efficiency must be between 0 and 1, and deceleration above zero"]
    return [f for density in approved_densities(d.req)
            for f in at_most(f"landing stroke at {density:.3f} kg/m3",
                             landing_stroke_mm(chute, mass, density, e["deceleration_g"], e["absorber_efficiency"]),
                             e["available_stroke_mm"], "mm")]


def load_path(d):
    return load_path_faults(d.ev("cad"), {k: d.part(k)["count"] for k in ("motor", "battery_pack", "arm_tube")})


def stress_geometry(d):
    data = d.ev("stress")
    return arm_tube_faults(data["arm_tube"], d.part("arm_tube")) + mesh_volume_faults(data["analyses"], d.ev("cad"))


def each_analysis(d, rule):
    analyses = d.ev("stress")["analyses"]
    return [f"{a['name']}: {f}" for a in analyses for f in rule(a)] if analyses else ["no analyses"]


def equilibrium(d):
    return each_analysis(d, lambda a: equilibrium_faults(a["loads"], a["reactions"]))


def mesh_quality(d):
    return each_analysis(d, mesh_faults)


def strength(d):
    if d.req("stress_within_allowable") is not True:
        return ["stress_within_allowable is not required, so this problem needs a new rule"]
    analyses, tube = d.ev("stress")["analyses"], d.part("arm_tube")
    strengths = {s["material"]: d.material(s["material"]) for a in analyses for s in a.get("strength", [])}
    strengths["arm_tube"] = {k: tube.get(f"{k}_strength_mpa") for k in TUBE_STRENGTHS}
    return strength_faults(analyses, d.ev("cad")["parts"], strengths, d.req("strength_safety_factor"))


def load_cases(d):
    return load_case_faults(d.ev("stress")["analyses"], [p["name"] for p in d.ev("cad")["parts"] if p["structural"]])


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


def load_balance(d):
    data, options, m, tube = d.ev("loads"), design_options(d), d.part("motor"), d.part("arm_tube")
    a, given = {k: v["value"] for k, v in options["assumptions"].items()}, options["load_assumptions"]

    def use(name):
        if given.get(name, {}).get("status") not in ("sourced", "derived"):
            d.unsure(f"{name} (needs a source)")
        return given.get(name, {}).get("value")

    mass_kg, count, clamp_m = d.req("takeoff_mass_max_kg"), m["count"], a["arm_clamp_end_radius_m"]
    radius_m = tip_gap_radius(m["propeller_diameter_m"], count, a["tip_gap_min_fraction_of_diameter"])
    faults = off("takeoff_mass_kg", data["takeoff_mass_kg"], mass_kg, 0)
    for name, mine in (("arm_radius_m", radius_m), ("clamp_end_radius_m", clamp_m), ("lever_m", radius_m - clamp_m)):
        faults += off(name, data["geometry"][name], mine, 0.01)

    listed = [c["name"] for c in data["cases"]]
    faults += [f"case {n} is listed {listed.count(n)} times, should be 1" for n in LOADS if listed.count(n) != 1]
    faults += [f"no case for {c}" for c in LOAD_CASES if c not in {x["load_case"] for x in data["cases"]}]
    want, root_m = expected_loads(mass_kg, m, radius_m, d.req, use), a["arm_root_radius_m"]
    body = (mass_kg, m["mass_kg"], tube["mass_kg_per_m"] * (radius_m - root_m), root_m, radius_m, count,
            use("centre_inertia_kg_m2"), use("other_mass_centre_height_m"))
    d.unsure("landing foot positions (needs a source)")
    for c in data["cases"]:
        name, found, every = c["name"], [], c["applied"] + c["inertia"]
        for x in c["assumptions"]:
            use(x)
        if name in LOADS:
            found += [f"load_case is {c['load_case']}, should be {LOADS[name][0]}"] if c["load_case"] != LOADS[name][0] else []
            found += [f"does not list assumption {x}" for x in LOADS[name][1] if x not in c["assumptions"]]
        # Weight may be listed on either side, so the other side may be empty.
        found += equilibrium_faults(c["applied"], c["inertia"] or [{"force_n": [0] * 3, "moment_nm": [0] * 3, "at_mm": [0] * 3}])
        found += arm_load_faults(c["arms"], count, radius_m - clamp_m)
        if name in want:
            found += min((tip_faults(c["arms"], tip_loads(loads, *body)) for loads in want[name]), key=len)
        if name in want and "centre_inertia_kg_m2" not in LOADS[name][1]:  # turning inertia also points up on some arms
            found += lift_faults(every, sum(f[2] for f, _, _ in want[name][0]))
        if name == "parachute_landing":
            found += descent_faults(c["extra"], parachute_descent(mass_kg, approved_densities(d.req), use))
        faults += [f"{name}: {f}" for f in found]
    return faults


CHECKS = {f.__name__: f for f in (
    motor_choice, motor_data, motor_rating, motor_current, motor_failure, battery_size, battery_capacity, battery_current, weight,
    hover_time, arm_stiffness, vibration, parachute_landing, load_path, stress_geometry, equilibrium, mesh_quality, strength,
    load_cases, load_balance, gazebo_motors, real_drones, design_search, chosen_design)}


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
        if parts.get(key, {}).get("confirmed") is not True:
            unconfirmed.add(key)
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
        faults = check(SimpleNamespace(req=req, part=part, material=material, part_names=names, ev=get, text=text,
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
            "parachute_diameter_m": 5.0, "parachute_drag_coefficient": 2.0, "parachute_opening_speed_m_s": 20.0,
            "parachute_opening_factor": 0.4, "parachute_deceleration_limit_g": 5.0}.items()},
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


@functools.cache
def fixed_sample():
    """A small made-up design that passes every check. Numbers are for testing only, not for the real drone."""
    def decided(value):
        return {"value": value, "status": "decided"}

    requirements = {k: decided(v) for k, v in {
        "payload_mass_max_kg": 10.0, "takeoff_mass_max_kg": 44.0, "hover_time_min": 44.0, "gust_m_s": 15.0,
        "temperature_max_c": 45.0, "temperature_min_c": 0.0, "altitude_max_m": 2000.0,
        "temperature_at_altitude_max_c": 30.0, "hover_time_condition": "Delhi_216m_45C",
        "payload_power_in_hover_time_w": 100.0, "hover_loss_allowance_pct": 10.0, "hover_time_battery_state": "new", "motor_failure_lift_ratio_min": 1.1,
        "vibration_limited_by_level": True, "vibration_max_flight_controller_m_s2": 30.0, "vibration_max_payload_m_s2": 10.0,
        "motor_failure_action": "land_promptly",
        "hover_within_motor_rated_thrust": True, "stress_within_allowable": True, "strength_safety_factor": 1.5}.items()}
    rows = [[2000, 3.0, 0.8, 1400], [6000, 12.0, 2.2, 2400], [8000, 18.0, 2.9, 2800], [12000, 34.0, 4.3, 3400],
            [16000, 53.0, 5.6, 3900], [20000, 76.0, 7.0, 4400]]
    parts = {
        "_about": "text", "_materials": {"alloy": {"strengths_mpa": {"yield": 450.0}, "confirmed": True}},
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
                     "axial_modulus_mpa": 100000.0, "mass_tolerance_fraction": 0.04, "temperature_max_c": 135.0,
                     "option": "fits", "confirmed": True},
        "parachute": {"mass_kg": 2.0, "mass_tolerance_kg": 0.1, "descent_speed_m_s": 4.0, "at_mass_kg": 44.0,
                      "at_density_kg_m3": 1.225, "confirmed": True}}
    tube = {k: parts["arm_tube"][k] for k in ("axial_modulus_mpa", "outside_diameter_mm", "inside_diameter_mm")}

    names = [("hub", "frame")] + [(f"{r}{n}", r) for r, c in (("arm_tube", 6), ("motor", 6), ("battery_pack", 3)) for n in range(c)]
    names += [("payload_mount", "payload_mount"), ("landing_gear", "landing_gear"), ("parachute", "parachute")]
    solid = ("frame", "arm_tube", "payload_mount", "landing_gear")
    cad = {"inputs": {"cad/x.step": "abc"}, "cad_file": "cad/x.step", "frame": "hub",
           "parts": [{"name": n, "role": r, "structural": r in solid, "solids": 1, "volume_mm3": 1000.0} for n, r in names],
           "joints": [{"a": n, "b": n.replace("motor", "arm_tube") if r == "motor" else "hub", "type": "bolted",
                       "fasteners": 4, "contact_area_mm2": 500.0, "gap_mm": 0.0} for n, r in names[1:]],
           "overlaps": [], "pairs_checked": 171,
           "battery_packs": [{"center_mm": [0, y, 0], "size_mm": [200, 90, 150]} for y in (-95, 0, 95)],
           "battery_bay": {"min_mm": [-110, -150, -80], "max_mm": [110, 150, 80]},
           "motors": [{"position_mm": [880 * math.cos(n * math.pi / 3), 880 * math.sin(n * math.pi / 3), 50],
                       "spin": 1 if n % 2 else -1} for n in range(6)]}

    def item(name, part, qty, unit, tolerance, *roles, **extra):
        return {"name": name, "part": part, "qty": qty, "unit_mass_kg": unit, "tolerance_kg": tolerance, "position_mm": [0, 0, 0],
                "cad_parts": [n for n, r in names if r in roles], **extra}
    items = [item("payload", None, 1, 10.0, 0), item("motors", "motor", 6, 1.0, 0.02, "motor"),
             item("batteries", "battery_pack", 3, 5.0, 0.2, "battery_pack"),
             item("arms", "arm_tube", 6, 0.21, 0.01, "arm_tube", length_m=0.7), item("chute", "parachute", 1, 2.0, 0.1, "parachute"),
             item("frame and wiring", None, 1, 7.0, 0.5, "frame", "payload_mount", "landing_gear")]

    def load_at(force, moment, x):
        return {"force_n": [0, 0, force], "moment_nm": [0, moment, 0], "at_mm": [x, 0, 0]}
    stresses = [{"part": n, "material": "alloy", "kind": "yield", "stress_mpa": 100.0} for n, r in names if r in solid and r != "arm_tube"]
    stresses += [{"part": n, "material": "arm_tube", "kind": k, "stress_mpa": 20.0} for n, r in names if r == "arm_tube" for k in TUBE_STRENGTHS]
    analyses = [{"name": c, "strength": copy.deepcopy(stresses), "load_case": c, "parts": [n for n, r in names if r in solid], "cad_sha256": "abc",
                 "mesh_volume_mm3": {n: 1000.0 for n, r in names if r in solid},
                 "loads": [load_at(100.0, 0, 700)], "reactions": [load_at(-100.0, 70.0, 0)],
                 "elements": 1000, "elements_fine": 4000, "peak_mpa": 98.0, "peak_fine_mpa": 100.0,
                 "hand_calc": {"what": "root bending stress", "by_hand": 60.0, "by_fea": 62.0}} for c in LOAD_CASES]
    plugins = "".join(f'<joint name="r{n}"/><plugin name="x::MulticopterMotorModel"><jointName>r{n}</jointName>'
                      f"<motorNumber>{n}</motorNumber><turningDirection>{'cw' if n % 2 else 'ccw'}</turningDirection>"
                      "<motorConstant>9e-4</motorConstant><momentConstant>0.04</momentConstant>"
                      "<maxRotVelocity>440</maxRotVelocity></plugin>" for n in range(6))
    options, search = sample_search(rows, requirements)
    (clamped_hz, tip_kg), states = clamped_arm(parts["arm_tube"], 1.0, 0.7), {}
    for state, total in (("full", 41.26), ("empty", 31.26)):
        hub = {"hub_mass_kg": total - 6 * tip_kg, "hub_roll_inertia_kg_m2": 0.7, "hub_pitch_inertia_kg_m2": 0.9}
        modes = free_modes(clamped_hz, tip_kg, *hub.values(), [[x / 1000 for x in m["position_mm"][:2]] for m in cad["motors"]])
        states[state] = {**hub, "modes": [{"name": k, "frequency_hz": v} for k, v in modes.items()]}
    return {
        "req": requirements, "parts": parts, "options": options,
        "ev": {"propulsion": {"voltage_v": 54.0, "curve": [[r[0], r[1], r[3]] for r in rows]}, "arm": {"arm_tube": dict(tube)},
               "cad": cad, "mass": {"items": items},
               "flight": {"hover_time_min": 46.0, "avionics_power_w": 50.0, "end_of_flight_voltage_v": 49.0},
               "arm_modes": {"arm_tube": dict(tube), "free_length_mm": 700.0,
                             "states": states, "vibration": {"unbalance_kg_m": 1e-4, "damping_ratio": 0.02,
                                                             "flight_controller_m_s2": 30.0, "payload_m_s2": 10.0}},
               "stress": {"arm_tube": dict(tube), "analyses": analyses},
               "landing": {"available_stroke_mm": 260.0, "deceleration_g": 5.0, "absorber_efficiency": 0.9},
               "search": search, "loads": sample_loads(options, parts, requirements)},
        "files": {PARAMS: "BAT1_CAPACITY 108000.0\n", SDF: f"<sdf>{plugins}</sdf>"}}


def sample_design():
    return copy.deepcopy(fixed_sample())


GONE = object()


def faults_after(check, path=(), value=None):
    """Change one value of the sample design, then run one check on it."""
    s = sample_design()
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
DRONES, FIRST = ("ev", "search", "real_drone_test"), ("ev", "search", "runs", 0, "designs")

def heavier(arms, factor):
    """Scale every load on the arms, so only the comparison with the recalculated loads can notice."""
    return [{**a, **{k: [v * factor for v in a[k]] for k in ("tip_force_n", "tip_moment_nm")},
             **{k: a[k] * factor for k in ("root_shear_n", "root_moment_nm", "root_torsion_nm")}} for a in arms]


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
    ("motor_rating", (*MASS, 5, "unit_mass_kg"), 9.36, None),
    ("motor_rating", (*MASS, 5, "unit_mass_kg"), 9.37, "hover thrust per motor"),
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
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), GONE, "no mass tolerance for arm_tube"),
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), 0.01 / 0.21, None),
    ("weight", ("parts", "arm_tube", "mass_tolerance_fraction"), 0.048, "arm_tube tolerance 0.01 kg, supplier states"),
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
    ("parachute_landing", ("ev", "landing", "available_stroke_mm"), 200.0, "landing stroke at 0.914"),  # Rev 4
    ("parachute_landing", ("ev", "landing", "absorber_efficiency"), 1.0, "between 0 and 1"),  # Rev 4
    ("parachute_landing", ("parts", "parachute"), GONE, "no parachute"),  # today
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
    ("stress_geometry", STRESS, [], "no analyses"),
    ("stress_geometry", (*STRESS, 0, "cad_sha256"), "old", "not run on the current CAD"),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", "hub"), 1020.0, None),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", "hub"), 1021.0, "mesh volume of hub"),
    ("stress_geometry", (*STRESS, 0, "mesh_volume_mm3", "hub"), GONE, "do not match"),
    ("stress_geometry", ("ev", "stress", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus"),
    ("equilibrium", STRESS, [], "no analyses"),
    ("equilibrium", (*STRESS, 0, "loads"), [], "empty"),
    ("equilibrium", (*STRESS, 0, "reactions"), [], "empty"),
    ("equilibrium", (*STRESS, 0, "reactions", 0, "force_n", 2), -101.1, "force out of balance"),
    ("equilibrium", (*STRESS, 0, "reactions", 0, "moment_nm", 1), 70.3, None),
    ("equilibrium", (*STRESS, 0, "reactions", 0, "moment_nm", 1), 0, "moment out of balance"),
    ("equilibrium", (*STRESS, 0, "loads", 0, "force_n", 2), 0, "no load applied"),
    ("mesh_quality", STRESS, [], "no analyses"),
    ("mesh_quality", (*STRESS, 0, "peak_mpa"), 95.0, None),
    ("mesh_quality", (*STRESS, 0, "peak_mpa"), 94.9, "finer mesh"),
    ("mesh_quality", (*STRESS, 0, "elements_fine"), 1000, "twice the elements"),
    ("mesh_quality", (*STRESS, 0, "hand_calc", "by_fea"), 66.0, None),
    ("mesh_quality", (*STRESS, 0, "hand_calc", "by_fea"), 66.1, "hand calculation"),
    ("mesh_quality", (*STRESS, 0, "hand_calc", "what"), "", "missing"),
    # strength entries 0-2 are the hub, payload mount and landing gear; 3-7 are arm_tube0
    ("strength", STRESS, [], "no analyses"),
    ("strength", (*STRESS, 0, "strength"), GONE, "hover: hub has no stress"),
    ("strength", (*STRESS, 0, "strength", 0), GONE, "hover: hub has no stress"),
    ("strength", (*STRESS, 0, "strength", 0, "stress_mpa"), 300.0, None),
    ("strength", (*STRESS, 0, "strength", 0, "stress_mpa"), 300.1, "hub yield: stress x 1.5 450.15 MPa, limit 450"),
    ("strength", (*STRESS, 5, "strength", 7, "stress_mpa"), 40.0, None),
    ("strength", (*STRESS, 5, "strength", 7, "stress_mpa"), 40.1, "arm_tube0 shear: stress x 1.5"),
    ("strength", (*STRESS, 0, "strength", 0, "stress_mpa"), 0, "above zero"),
    ("strength", (*STRESS, 0, "strength", 0, "stress_mpa"), -100.0, "above zero"),
    ("strength", (*STRESS, 0, "strength", 7), GONE, "arm_tube0 has no shear stress"),  # Rev 4 checked one arm stress
    ("strength", (*STRESS, 0, "strength", 3, "kind"), "allowable", "no allowable strength for arm_tube"),  # Rev 4: 600 MPa
    ("strength", (*STRESS, 0, "strength", 3, "material"), "alloy", "only arm tubes"),
    ("strength", (*STRESS, 0, "strength", 0, "material"), "arm_tube", "only arm tubes"),
    ("strength", (*STRESS, 0, "strength", 0, "material"), "steel", "elsewhere steel"),
    ("strength", (*STRESS, 0, "strength", 0, "kind"), "bearing", "no bearing strength for alloy"),
    ("strength", (*STRESS, 0, "strength", 0, "part"), "ghost", "not in both"),
    ("strength", ("parts", "_materials"), GONE, "no yield strength for alloy"),  # today
    ("strength", ("parts", "_materials", "alloy", "strengths_mpa"), {"yield": 450.0, "bearing": 600.0}, "hub has no bearing stress"),
    ("strength", ("parts", "arm_tube", "shear_strength_mpa"), GONE, "no shear strength for arm_tube"),
    ("strength", ("req", "strength_safety_factor", "value"), 3.0, None),
    ("strength", ("req", "strength_safety_factor", "value"), 3.01, "shear: stress x 3.01"),
    ("strength", ("req", "strength_safety_factor", "value"), 0.9, "below 1"),
    ("strength", ("req", "strength_safety_factor"), GONE, "not decided"),
    ("strength", ("req", "stress_within_allowable", "value"), False, "needs a new rule"),
    ("load_cases", STRESS, [], "no analysis for hover"),
    ("load_cases", (*STRESS, 5), GONE, "no analysis for handling"),
    ("load_cases", STRESS, lambda all_: [{**a, "parts": ["hub"]} for a in all_], "arm_tube0 is in no analysis"),
    ("load_cases", (*CAD, "parts"), [], "no structural parts"),
    # cases follow the order of LOADS: 0 hover, 3 yaw and pitch, 4 motor failure, 5 level and 6 one-sided landing, 8 parachute landing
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
]


def self_test():
    failed = []
    for name in CHECKS:
        if got := faults_after(name):
            failed.append(f"{name}: sample design should pass, got {got}")
    for check, path, value, want in CASES:
        try:
            got = "; ".join(faults_after(check, path, value))
        except Exception as e:
            got = f"{type(e).__name__}: {e}"
        if (got != "") if want is None else (want not in got):
            failed.append(f"{check} {path[-3:]}: wanted {want!r}, got {got!r}")
    assert not failed, "\n" + "\n".join(failed)
    assert {c[0] for c in CASES} == set(CHECKS), "a check has no failing case"

    # The old motor's table must not pass for the chosen motor; the chosen motor's own table must.
    parts, rev4_curve = load("design/parts.json"), [[r[2], r[3], r[5]] for r in model_table("P80_III_G30_BENCH")]
    rows = bench(parts["motor"])
    assert curve_faults(rev4_curve, rows) and voltage_faults(47.5, parts["battery_pack"]["nominal_voltage_v"])
    assert not curve_faults([[r["thrust_g"], r["current_a"], r["rpm"]] for r in rows], rows)

    # Motor rating: 44 kg on six motors is 7.33 kg each, and 42 kg is exactly 7 kg each.
    assert "7.33 kg, limit 7 kg (the rating allows at most 42 kg" in motor_rating_faults(44.0, 6, [5000, 7000])[0]
    assert not motor_rating_faults(42.0, 6, [5000, 7000]) and motor_rating_faults(42.01, 6, [5000, 7000])

    # Unconfirmed strengths or a proposed safety factor must be named, so the result stays PROVISIONAL.
    s = sample_design()
    s["parts"]["_materials"]["alloy"]["confirmed"] = False
    s["req"]["strength_safety_factor"]["status"] = "proposed"
    assert run_check(strength, s["req"], s["parts"], lambda n: (s["ev"][n], [])) == ([], {"material alloy", "strength_safety_factor"})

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
    given = {**{k: 1.0 for _, names in LOADS.values() for k in names}, "gust_thrust_ratio": 1.43, "landing_speed_m_s": 2.5, "landing_stroke_m": 0.1,
             "absorber_efficiency": 0.7, "parachute_rated_speed_m_s": 4.6, "parachute_rated_mass_kg": 51.7, "parachute_deceleration_limit_g": 5.0}
    want = expected_loads(46.0, two_tests, 1.0, {
        "temperature_min_c": 0.0, "temperature_max_c": 45.0, "altitude_max_m": 2000.0, "temperature_at_altitude_max_c": 30.0,
        "hover_time_condition": "Delhi_216m_45C"}.__getitem__, given.__getitem__)
    lift = {name: sum(f[2] for f, _, _ in sets[0]) / 46 / G for name, sets in want.items()}
    for name, factor in (("hover", 1), ("gust", 1.43), ("yaw_and_pitch", 1), ("motor_failure", 1), ("hard_landing_level", 5.552),
                         ("hard_landing_one_side", 5.552), ("parachute_landing", 6), ("handling_two_tips", 1)):
        assert math.isclose(lift[name], factor, abs_tol=0.001), (name, lift[name])
    assert math.isclose(want["motor_failure"][0][1][0][2], 112.776, abs_tol=0.001)
    assert all(f[1] * at[1] > 0 > at[2] for loads in want["hard_landing_one_side"] for f, _, at in loads)  # outwards, adding to the roll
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
    s["ev"]["loads"]["cases"][0]["assumptions"] = ["something else"]
    files = {**s["files"], OPTIONS: json.dumps(s["options"])}
    assert run_check(load_balance, s["req"], s["parts"], lambda n: (s["ev"][n], []), files.__getitem__) == (
        [], {"gust_thrust_ratio (needs a source)", "something else (needs a source)", "landing foot positions (needs a source)"})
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
    assert set(OWN_INPUTS) == {"search", "loads"}  # every other file must still list design/parts.json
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
    print(f"self-test passed: {len(CHECKS)} checks, {len(CASES)} changed designs")


# --- Main ---

def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    if sys.argv[1:]:
        sys.exit(__doc__)
    problems = load("checks/problems.json")
    results = evaluate(problems, load("design/requirements.json"), load("design/parts.json"))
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
