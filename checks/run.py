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
                                 and the files in brackets below. No Rev 4 files. search lists its own four.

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
flight      [propulsion, mass, cad]  hover_time_min, avionics_power_w, end_of_flight_voltage_v (pack, under load),
            gust: {speed_m_s, thrust_ratio_min, thrust_ratio_max}   one rotor's thrust / its hover thrust
arm_modes   [arm, mass, cad]  arm_tube (as above), free_length_mm,
            modes: [{direction: vertical|lateral, payload: empty|full, frequency_hz}]
stress      [cad]  arm_tube (as above), analyses: [{name, load_case, parts: [names], cad_sha256,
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
              hover_min, other_mass_budget_kg, failure_ratio, pack_current_a, arm_hz, rotor_hz: [low, high],
              rejected: [reasons], needs_confirmation: [reasons]}]}]
              Two runs: takeoff_mass_max_kg, then what_if_takeoff_mass_kg. Every combination once in each, in the
              order: not rejected, longest hover_min, then motor ... arm_tube alphabetically. The reasons are the
              strings in expected_designs. A value that cannot be calculated is null.

Read directly: design/options.json, sim/hexa_x_rev5/hexa_x_rev5.params and sim/hexa_x_rev5/model.sdf.
Optional limit, treated as undecided until the owner adds it: arm_frequency_margin_pct.
Still to be added to design/parts.json: battery_pack.continuous_current_a, a mass tolerance for arm_tube, and
parachute: {mass_kg, descent_speed_m_s, at_mass_kg, at_density_kg_m3}, and
_materials: {name: {strengths_mpa: {kind: value}, confirmed, source}} for everything except the arm tubes.
Keys starting with an underscore are not bought parts.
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
            "arm_modes": ["arm", "mass", "cad"], "stress": ["cad"], "landing": ["mass"], "search": []}
DESIGN_INPUTS = ["design/requirements.json", "design/parts.json"]  # for every file except these:
OWN_INPUTS = {"search": [OPTIONS, "design/requirements.json", "model/rev5.py", "model/search.py"]}
LOAD_CASES = ("hover", "gust", "motor_failure", "hard_landing", "parachute_opening", "handling")
TUBE_STRENGTHS = ("axial_tensile", "axial_compressive", "hoop_tensile", "hoop_compressive", "shear")
ENERGY_USE = 0.8  # requirements.json states this only in the source text of hover_time_min
G = 9.80665
# Agreed for the design search, but not yet in requirements.json or options.json:
REAL_DRONE_RATIO = (0.80, 1.05)  # predicted / published flight time
REAL_DRONE_AVIONICS_W = 50.0
REAL_DRONES_MIN, REAL_AIRCRAFT_MIN = 6, 2
SUN_HEATING_C = 20.0  # allowance for direct sun on a tube
SEARCH_KEY = ("motor", "motor_count", "battery", "pack_count", "arm_tube")
SEARCH_VALUES = ("arm_radius_m", "hover_min", "other_mass_budget_kg", "failure_ratio", "pack_current_a", "arm_hz", "rotor_hz")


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
    """Full-throttle rpm taken as proportional to voltage. Slightly low, because a less loaded motor slows less.
    ponytail: replace with a low-voltage test table once T-Motor supplies one."""
    top = max(r["thrust_g"] for r in bench(motor)) * G / 1000
    return top * density / bench_density(motor) * min(1, voltage / motor["bench_voltage_v"]) ** 2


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


def lightest_empty_mass(items):
    return sum(i["qty"] * (i["unit_mass_kg"] - i["tolerance_kg"]) for i in items if i["name"] != "payload")


def centre_of_mass(items):
    total = sum(i["qty"] * i["unit_mass_kg"] for i in items)
    return [sum(i["qty"] * i["unit_mass_kg"] * i["position_mm"][k] for i in items) / total for k in range(3)]


def supplier_mass_tolerance(p):
    """parts.json gives tolerances only in text: '+/-2%' or 'Mass is +/-0.2 kg'. None if not stated."""
    text = p.get("mass_includes", "") + " " + p.get("notes", "")
    if m := re.search(r"Mass is \+/-([\d.]+) kg", text):
        return float(m[1])
    if m := re.search(r"\+/-([\d.]+)%", text):
        return p["mass_kg"] * float(m[1]) / 100
    return None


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


def full_thrust_g(motor, voltage, exponent_if_one_table):
    """Greatest bench thrust at a voltage. Two tables give the power law; never above a test when going past it."""
    tops = sorted((t["voltage_v"], max(r[motor["table_columns"].index("thrust_g")] for r in t["rows"])) for t in motor["tables"])
    (low_v, low_g), (high_v, high_g) = tops[0], tops[-1]
    exponent = math.log(high_g / low_g) / math.log(high_v / low_v) if high_v > low_v else exponent_if_one_table
    return min(low_g * (voltage / low_v) ** exponent, low_g if voltage < low_v else high_g)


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
        radius = m["propeller_diameter_m"] * (1 + a["tip_gap_min_fraction_of_diameter"]) / (2 * math.sin(math.pi / n))
        balanced = balance[n]
        bench_rho, each_g = bench_density(m), mass_kg * 1000 / n
        full_g = full_thrust_g(m, end_v, a["thrust_voltage_exponent_if_one_table"])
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
            inertia = math.pi / 64 * (t["outside_diameter_mm"] ** 4 - t["inside_diameter_mm"] ** 4) * 1e-12
            arm_hz = math.sqrt(3 * t["axial_modulus_mpa"] * 1e6 * inertia / free ** 3
                               / (m["mass_kg"] + 33 / 140 * t["mass_kg_per_m"] * free)) / (2 * math.pi)
            claim, rating = b["continuous_current_highest_claim_a"], b["continuous_current_a"]
            rejected = {
                "tube does not fit motor clamp": t["outside_diameter_mm"] != m["tube_mount_mm"],
                "motor too hot": m["ambient_c"][1] < hot,
                "tube too hot": t["temperature_max_c"] is None or t["temperature_max_c"] < hot + SUN_HEATING_C,
                "motor above rating": each_g > max(m["rated_thrust_g"]) or most_hover_w is None or hz is None,
                "battery current": amps is not None and amps > claim,
                "motor failure": failure < req("motor_failure_lift_ratio_min") or most_failed_w is None,
                "hover time": minutes is not None and minutes < req("hover_time_min"),
                "arm vibration": hz is not None and any(k * hz[0] <= arm_hz <= k * hz[1] for k in (1, 2)),
                "no mass left": budget < a["other_mass_min_kg"]}
            confirm = {"battery current rating": amps is not None and amps <= claim and (rating is None or amps > rating),
                       "battery data": b["confirmed"] is not True, "tube data": t["confirmed"] is not True}
            out[mk, n, bk, packs, tk] = {
                "arm_radius_m": radius, "hover_min": minutes, "other_mass_budget_kg": budget, "failure_ratio": failure,
                "pack_current_a": amps, "arm_hz": arm_hz, "rotor_hz": hz,
                "rejected": [k for k, bad in rejected.items() if bad], "needs_confirmation": [k for k, bad in confirm.items() if bad]}
    return out


def norm(v):
    return math.sqrt(sum(x * x for x in v))


# --- Rules: plain values in, list of faults out. Empty list means pass. ---

def off(name, got, want, tolerance):
    if abs(got - want) <= tolerance * abs(want) * (1 + 1e-9):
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
        tolerance = supplier_mass_tolerance(p)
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


def frequency_faults(modes, slow_rpm, fast_rpm, margin, stiffest_hz):
    """No arm mode may lie in the once-per-turn or twice-per-turn range. The edges count as inside.
    stiffest_hz: the arm clamped rigidly with only the motor on its end. A real arm cannot be higher."""
    seen = {(m["direction"], m["payload"]) for m in modes}
    faults = [f"no {d} mode with {p} payload"
              for d in ("vertical", "lateral") for p in ("empty", "full") if (d, p) not in seen]
    for m in modes:
        f, label = m["frequency_hz"], f"{m['direction']} mode, {m['payload']} payload, {m['frequency_hz']:.1f} Hz"
        if f <= 0 or f > stiffest_hz * 1.05:
            faults.append(f"{label} is not possible; a rigidly clamped arm gives {stiffest_hz:.1f} Hz")
        for blade in (1, 2):
            low, high = blade * slow_rpm / 60 * (1 - margin), blade * fast_rpm / 60 * (1 + margin)
            if low <= f <= high:
                faults.append(f"{label} is inside the {blade}P range {low:.1f} to {high:.1f} Hz")
    return faults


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
        moment = [sum(arm(f)[k - 2] * f["force_n"][k - 1] - arm(f)[k - 1] * f["force_n"][k - 2] + f["moment_nm"][k]
                      for f in group) for k in range(3)]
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
                 "hover time": "hover_min", "arm vibration": "arm_hz", "no mass left": "other_mass_budget_kg"}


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


# --- Checks: read the real design files, then apply rules. d has req, part, material, part_names, ev and text. ---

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
    tolerance = re.search(r"size \+/-([\d.]+) mm", b["notes"])
    if not tolerance:
        return ["parts.json gives no size tolerance for battery_pack"]
    return battery_size_faults(cad["battery_packs"], cad["battery_bay"], b["size_mm"], float(tolerance[1]), b["count"])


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


def battery_current(d):
    flight, m, b, volts, motors, cg, weight_n = flight_state(d)
    rating = b.get("continuous_current_a")
    if not rating:
        return ["parts.json gives no continuous_current_a for battery_pack"]
    faults, may_yaw = [], d.req("motor_failure_may_yaw", False)
    for density in approved_densities(d.req):
        cases = {"hover": [weight_n / len(motors)] * len(motors)}
        for n in range(len(motors)):
            best = best_balanced_thrusts(motors, cg, n, max_thrust_n(m, density, volts), may_yaw)
            if sum(best) < weight_n:
                faults.append(f"motor {n} failed: cannot hold the weight at {density:.3f} kg/m3")
            else:
                cases[f"motor {n} failed"] = [t * weight_n / sum(best) for t in best]  # scaling keeps the balance
        for name, thrusts in cases.items():
            watts = sum(rotor(m, t, density)[0] for t in thrusts) * (1 + d.req("hover_loss_allowance_pct") / 100)
            watts += d.req("payload_power_in_hover_time_w") + flight["avionics_power_w"]
            faults += at_most(f"{name} at {density:.3f} kg/m3: pack current", watts / volts / b["count"], rating, "A")
    return faults


def arm_frequency(d):
    if d.req("arm_frequency_outside_rotor_range") is not True:
        return ["arm_frequency_outside_rotor_range is not required, so this problem needs a new rule"]
    data, items, cad, gust = d.ev("arm_modes"), d.ev("mass")["items"], d.ev("cad"), d.ev("flight")["gust"]
    m, tube, length = d.part("motor"), d.part("arm_tube"), data["free_length_mm"] / 1000
    faults = arm_tube_faults(data["arm_tube"], tube) + at_least("gust speed", gust["speed_m_s"], d.req("gust_m_s"), "m/s")
    if not 0 < gust["thrust_ratio_min"] < 1 < gust["thrust_ratio_max"]:
        faults.append("gust thrust must go both below and above hover thrust")
    if not cad["motors"] or not 0 < length < min(norm(x["position_mm"][:2]) for x in cad["motors"]) / 1000:
        return faults + ["arm free length must be above zero and less than the motor's distance from the centre"]
    inertia = math.pi / 64 * (tube["outside_diameter_mm"] ** 4 - tube["inside_diameter_mm"] ** 4) * 1e-12
    stiffness = 3 * tube["axial_modulus_mpa"] * 1e6 * inertia / length ** 3
    stiffest = math.sqrt(stiffness / (m["mass_kg"] + 33 / 140 * tube["mass_kg_per_m"] * length)) / (2 * math.pi)
    rpm = [rotor(m, mass * G / m["count"] * ratio, density)[1] for density in approved_densities(d.req)
           for mass, ratio in ((lightest_empty_mass(items), gust["thrust_ratio_min"]), (worst_mass(items), gust["thrust_ratio_max"]))]
    margin = d.req("arm_frequency_margin_pct", 0) / 100
    return faults + frequency_faults(data["modes"], min(rpm), max(rpm), margin, stiffest)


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


CHECKS = {f.__name__: f for f in (
    motor_choice, motor_data, motor_rating, motor_failure, battery_size, battery_capacity, battery_current, weight, hover_time,
    arm_stiffness, arm_frequency, parachute_landing, load_path, stress_geometry, equilibrium, mesh_quality, strength,
    load_cases, gazebo_motors, real_drones, design_search)}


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
        faults = check(SimpleNamespace(req=req, part=part, material=material, part_names=names, ev=get, text=text))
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

    motor = {"mass_kg": 1.2, "mass_tolerance_kg": 0.02, "rated_thrust_g": [5000, 7500], "propeller_diameter_m": 0.8, "tube_mount_mm": 40.0,
             "ambient_c": [-20, 50], "bench_temperature_c": 25.0, "table_columns": ["thrust_g", "current_a", "torque_nm", "rpm"],
             "tables": [{"voltage_v": 54.0, "rows": rows}]}
    low = {"voltage_v": 46.0, "rows": [[r[0] * 0.8, r[1] * 0.8, r[2] * 0.8, r[3] * 0.9] for r in rows]}
    battery = {"capacity_ah": 36.0, "nominal_voltage_v": 52.0, "mass_kg": 5.0, "mass_tolerance_kg": 0.2, "continuous_current_a": 36,
               "continuous_current_highest_claim_a": 108, "confirmed": False}
    tube = {"outside_diameter_mm": 40.0, "inside_diameter_mm": 37.0, "mass_kg_per_m": 0.3, "axial_modulus_mpa": 100000.0,
            "temperature_max_c": 135.0, "confirmed": True}
    drone = {"rotors": 6, "propeller_diameter_m": 0.8, "air_density_kg_m3": 1.2, "battery_wh": 2000.0, "energy_used_fraction": 0.9}
    options = {
        "assumptions": {k: {"value": v} for k, v in {
            "avionics_power_w": 50.0, "usable_energy_fraction": 0.8, "tip_gap_min_fraction_of_diameter": 0.1, "arm_root_radius_m": 0.16,
            "arm_clamp_end_radius_m": 0.27, "end_of_flight_voltage_v": 47.0, "thrust_voltage_exponent_if_one_table": 2.0,
            "gust_thrust_ratio": [0.6, 1.4], "unknown_mass_tolerance_fraction": {"motor": 0.02, "battery": 0.04, "arm_tube": 0.05},
            "motor_counts": [6, 8], "pack_counts": [3], "what_if_takeoff_mass_kg": 46.0, "other_mass_min_kg": 0.0}.items()},
        "motors": {"one": motor, "two": {**motor, "mass_tolerance_kg": None, "tables": [low, *motor["tables"]]}},
        "batteries": {"big": battery, "small": {**battery, "capacity_ah": 30.0, "mass_tolerance_kg": None, "continuous_current_a": None}},
        "arm_tubes": {"fits": tube, "wide": {**tube, "outside_diameter_mm": 50.0, "temperature_max_c": None}},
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
        "arm_frequency_outside_rotor_range": True, "arm_frequency_margin_pct": 5.0,
        "hover_within_motor_rated_thrust": True, "stress_within_allowable": True, "strength_safety_factor": 1.5}.items()}
    rows = [[2000, 3.0, 0.8, 1400], [6000, 12.0, 2.2, 2400], [8000, 18.0, 2.9, 2800], [12000, 34.0, 4.3, 3400],
            [16000, 53.0, 5.6, 3900], [20000, 76.0, 7.0, 4400]]
    parts = {
        "_about": "text", "_materials": {"alloy": {"strengths_mpa": {"yield": 450.0}, "confirmed": True}},
        "motor": {"count": 6, "bench_voltage_v": 54.0, "bench_temperature_c": 25.0, "mass_kg": 1.0, "mass_includes": "+/-2%",
                  "bench_table": {"columns": ["thrust_g", "current_a", "torque_nm", "rpm"], "rows": rows},
                  "propeller_diameter_m": 0.8, "rated_thrust_g": [5000, 7500], "confirmed": True},
        "battery_pack": {"count": 3, "capacity_ah": 36.0, "nominal_voltage_v": 52.0, "mass_kg": 5.0, "size_mm": [200, 150, 90],
                         "notes": "Mass is +/-0.2 kg, size +/-5 mm.", "continuous_current_a": 60.0, "confirmed": True},
        "arm_tube": {"count": 6, "outside_diameter_mm": 40.0, "inside_diameter_mm": 37.0, "mass_kg_per_m": 0.3,
                     "axial_tensile_strength_mpa": 750.0, "axial_compressive_strength_mpa": 900.0, "hoop_tensile_strength_mpa": 300.0,
                     "hoop_compressive_strength_mpa": 450.0, "shear_strength_mpa": 60.0,
                     "axial_modulus_mpa": 100000.0, "notes": "Mass is +/-0.01 kg", "confirmed": True},
        "parachute": {"mass_kg": 2.0, "notes": "Mass is +/-0.1 kg", "descent_speed_m_s": 4.0, "at_mass_kg": 44.0,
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
    return {
        "req": requirements, "parts": parts, "options": options,
        "ev": {"propulsion": {"voltage_v": 54.0, "curve": [[r[0], r[1], r[3]] for r in rows]}, "arm": {"arm_tube": dict(tube)},
               "cad": cad, "mass": {"items": items},
               "flight": {"hover_time_min": 46.0, "avionics_power_w": 50.0, "end_of_flight_voltage_v": 49.0,
                          "gust": {"speed_m_s": 15.0, "thrust_ratio_min": 0.8, "thrust_ratio_max": 1.3}},
               "arm_modes": {"arm_tube": dict(tube), "free_length_mm": 700.0,
                             "modes": [{"direction": a, "payload": b, "frequency_hz": 22.0}
                                       for a in ("vertical", "lateral") for b in ("empty", "full")]},
               "stress": {"arm_tube": dict(tube), "analyses": analyses},
               "landing": {"available_stroke_mm": 260.0, "deceleration_g": 5.0, "absorber_efficiency": 0.9},
               "search": search},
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
DRONES, FIRST = ("ev", "search", "real_drone_test"), ("ev", "search", "runs", 0, "designs")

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
    ("battery_size", ("parts", "battery_pack", "notes"), "", "no size tolerance"),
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
    ("weight", ("parts", "arm_tube", "notes"), "", "no mass tolerance for arm_tube"),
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
    ("arm_frequency", ("ev", "arm_modes", "modes"), [], "no vertical mode with empty"),
    ("arm_frequency", ("ev", "arm_modes", "modes", 0, "frequency_hz"), 53.1, "inside the 1P range"),  # Rev 4 arm
    ("arm_frequency", ("ev", "arm_modes", "modes", 3), GONE, "no lateral mode with full"),
    ("arm_frequency", ("ev", "arm_modes", "free_length_mm"), 900.0, "free length"),
    ("arm_frequency", ("ev", "arm_modes", "modes", 0, "frequency_hz"), 28.5, "not possible"),
    ("arm_frequency", ("ev", "arm_modes", "arm_tube", "axial_modulus_mpa"), 135000.0, "axial_modulus"),
    ("arm_frequency", (*FLIGHT, "gust", "speed_m_s"), 10.0, "gust speed"),
    ("arm_frequency", (*FLIGHT, "gust", "thrust_ratio_max"), 1.0, "both below and above"),
    ("arm_frequency", (*FLIGHT, "gust", "thrust_ratio_min"), 0.3, "inside the 1P range"),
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
    same = [{"direction": a, "payload": b, "frequency_hz": 25.0} for a in ("vertical", "lateral") for b in ("empty", "full")]
    assert frequency_faults(same, 1500, 3000, 0, 30) and not frequency_faults(same, 1501, 3000, 0, 30)
    assert frequency_faults(same, 1501, 3000, 0.05, 30)

    # Design search, against hand calculations.
    s = sample_design()
    motor, two = s["options"]["motors"].values()
    volts, table = hover_table(two, 52.0)
    assert volts == 54.0 and hover_table(two, 48.0)[0] == 46.0
    assert all(map(math.isclose, table_point(volts, table, 7000), (54 * 15, 2600)))
    assert all(map(math.isclose, table_point(volts, table, 500), (54 * 3 / 8, 700)))  # a quarter of the first row
    assert table_point(volts, table, 20001) is None
    assert math.isclose(full_thrust_g(motor, 27.0, 2.0), 5000) and full_thrust_g(motor, 60.0, 2.0) == 20000
    assert math.isclose(full_thrust_g(two, 54.0, 2.0), 20000) and math.isclose(full_thrust_g(two, 46.0, 2.0), 16000)
    rising = {**two, "tables": [{"voltage_v": 46.0, "rows": [[100] * 4]}, {"voltage_v": 54.0, "rows": [[90] * 4]}]}
    assert full_thrust_g(rising, 40.0, 2.0) == 100  # never above the lowest-voltage test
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
    assert math.isclose(base["failure_ratio"], 6 * 20 * (47 / 54) ** 2 * air_density(2000, 30) / air_density(0, 25) / 44)
    assert reasons()["one", 6, "big", 3, "fits"]["rejected"] != base["rejected"]
    for change, value, group, reason in (
            ("motors__one__tube_mount_mm", 30.0, "rejected", "tube does not fit motor clamp"),
            ("motors__one__ambient_c", [-20, 44], "rejected", "motor too hot"),
            ("arm_tubes__fits__temperature_max_c", 64.9, "rejected", "tube too hot"),
            ("arm_tubes__fits__temperature_max_c", None, "rejected", "tube too hot"),
            ("motors__one__rated_thrust_g", [5000, 5499], "rejected", "motor above rating"),
            ("batteries__big__continuous_current_highest_claim_a", 30, "rejected", "battery current"),
            ("assumptions__end_of_flight_voltage_v__value", 35.0, "rejected", "motor failure"),
            ("batteries__big__capacity_ah", 20.0, "rejected", "hover time"),
            ("arm_tubes__fits__axial_modulus_mpa", 300000.0, "rejected", "arm vibration"),
            ("batteries__big__mass_kg", 9.0, "rejected", "no mass left"),
            ("assumptions__other_mass_min_kg__value", 99.0, "rejected", "no mass left"),
            ("batteries__big__continuous_current_a", None, "needs_confirmation", "battery current rating"),
            ("arm_tubes__fits__confirmed", False, "needs_confirmation", "tube data")):
        good = {"batteries__big__continuous_current_a": 108}
        assert reason not in reasons(**good)[key][group] and reason in reasons(**{**good, change: value})[key][group], reason
    short = reasons(motors__one__tables=[{"voltage_v": 54.0, "rows": motor["tables"][0]["rows"][:2]}])[key]
    assert short["pack_current_a"] is short["rotor_hz"] is None and {"motor failure", "motor above rating"} <= set(short["rejected"])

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
    assert set(OWN_INPUTS) == {"search"}  # every other file must still list design/parts.json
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
