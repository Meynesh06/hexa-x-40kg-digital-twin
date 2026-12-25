"""Rev 5 structure sizing: landing gear, arm roots, hub plates and parachute lugs.

Writes outputs/rev5/structure.{json,svg,md}. Formulas use N, mm and MPa unless the name says otherwise.
Usage: python model/structure.py [--png PATH] | --self-test
"""
import hashlib
import json
import math
import random
import sys
import time
from itertools import product
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import rev5

G = rev5.G_M_S2
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "rev5"
INPUTS = ["design/options.json", "design/requirements.json", "design/parts.json", "model/rev5.py",
          "model/structure.py"]

# Constants written into the specification's formulas (not part data, not limits).
STANDARD_DENSITY_KG_M3 = 1.225      # density the parachute's rated descent speed refers to
POISSON_AL, POISSON_PLATE = 0.33, 0.3
FITTING_HEIGHT_M = 0.003            # between hub underside and payload stack
NODE_EDGE_M = 0.010                 # plate beyond the leg node
NET_HOLE_CLEARANCE_MM = 0.5         # lug pin hole over pin
LONG_STATION_PITCH_MM = 40.0
WEB_BOLTS, WEB_BOLT_GRIP_MM = 48, 12.0
FASTENER_EXTRA_DIAMETERS = 4.5      # head, nut and washers as extra shank length
BRANCH_SPRING_EFFICIENCY = 0.5

LOAD_ORDER = ["gust_thrust_ratio", "handling_lift_factor", "pitch_rate_rad_s", "landing_speed_m_s",
              "landing_side_load_fraction", "landing_one_side_share", "parachute_opening_force_n",
              "centre_inertia_kg_m2", "other_mass_centre_height_m"]
SEARCH_ORDER = ["crush_strength_factor", "clamp_friction", "preload_loss_fraction", "preload_scatter_factor"]
ORDER = LOAD_ORDER + SEARCH_ORDER
RERUNS = [("all_ranges", None), ("base_only", "*"), ("side_load_base", "landing_side_load_fraction"),
          ("parachute_force_base", "parachute_opening_force_n"), ("friction_base", "clamp_friction")]
GROUPS = ["gear", "frame", "plug", "web", "plate", "chute"]
CHECKS = {"gear": ["gear_stroke", "plunger_bending", "plunger_shear", "guide_bending", "guide_shear", "brace"],
          "frame": ["tube_bending", "tube_shear", "clamp_slip", "bolt_separation", "bolt_strength"],
          "plug": ["tube_wall_hoop", "plug_bending"],
          "web": ["web_shear", "web_bearing"],
          "plate": ["plate_bearing", "plate_net_section", "plate_buckling"],
          "chute": ["lug_pin_bearing", "lug_net_section", "lug_tear_out", "lug_bolts"]}
MASS_PARTS = ["gear", "blocks", "plugs", "webs", "fasteners", "plates", "extra_tube", "lugs"]


class Data:
    """The parsed input files."""

    def __init__(self):
        self.o, self.r, self.p = (json.loads((ROOT / f).read_text()) for f in INPUTS[:3])
        o, r, p = self.o, self.r, self.p
        self.Q, self.SD = o["structure_search"], o["structure_data"]
        self.L = {k: v for k, v in o["load_assumptions"].items() if k != "_about"}
        self.mat = p["_materials"]
        self.al = self.mat["al6061_t651_plate"]
        self.FS = r["strength_safety_factor"]["value"]
        self.M = r["takeoff_mass_max_kg"]["value"]
        self.W = self.M * G
        self.m = p["motor"]["mass_kg"]
        self.n_arms = p["motor"]["count"]
        self.a0 = rev5.assumption(o, "arm_root_radius_m")
        self.R = rev5.arm_radius_m(p["motor"]["propeller_diameter_m"], self.n_arms,
                                   rev5.assumption(o, "tip_gap_min_fraction_of_diameter"))
        self.m_t = p["arm_tube"]["mass_kg_per_m"] * (self.R - self.a0)
        self.azimuths = [30 + 60 * i for i in range(self.n_arms)]
        assert self.n_arms == 6, "written for six arms"
        self.e = [np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0]) for a in self.azimuths]
        self.cold = (0.0, r["temperature_min_c"]["value"])
        self.airs = rev5.approved_air(r)
        self.v_chute = max(self.L["parachute_rated_speed_m_s"]["value"] * math.sqrt(
            self.M / self.L["parachute_rated_mass_kg"]["value"] * STANDARD_DENSITY_KG_M3
            / rev5.density_kg_m3(*air)) for air in self.airs)
        self.h_b = p["arm_tube"]["outside_diameter_mm"] + 2 * self.Q["clamp"]["crown_mm"]
        self.plate_temperature_c = (r["temperature_max_c"]["value"] + 20
                                    + self.Q["dark_surface_extra_c"])
        pack, tol = p["battery_pack"]["size_mm"], p["battery_pack"]["size_tolerance_mm"]
        gap, packs = self.Q["pack_gap_mm"], p["battery_pack"]["count"]
        # Packs side by side across the hub, long side fore-aft.
        self.pack_corner_m = math.hypot((pack[0] + tol) / 2,
                                        (packs * (pack[1] + tol) + (packs - 1) * gap) / 2) / 1000
        self.pack_below_m = (pack[2] + tol + gap) / 1000


def draw_samples(d, override=None):
    """Arrays by name. Index 0 is the base case, then Q.samples random draws in the fixed order."""
    spec = [d.L[k] for k in LOAD_ORDER] + [d.Q["sampled"][k] for k in SEARCH_ORDER]
    count = d.Q["samples"]
    rng = random.Random(d.Q["seed"])
    table = np.empty((count + 1, len(ORDER)))
    table[0] = [s["value"] for s in spec]
    for i in range(1, count + 1):
        table[i] = [s["range"][0] + rng.random() * (s["range"][1] - s["range"][0]) for s in spec]
    if override == "*":
        table = table[:1]
    elif override:
        table[:, ORDER.index(override)] = table[0, ORDER.index(override)]
    return {name: table[:, j] for j, name in enumerate(ORDER)}


# ---------------------------------------------------------------- loads (SI)

def inertia(d, s):
    """Roll (= pitch) and yaw inertia and the height of the centre of gravity, per sample."""
    R, a0, m, m_t = d.R, d.a0, d.m, d.m_t
    m_c = d.M - d.n_arms * (m + m_t)
    z_c = s["other_mass_centre_height_m"]
    z_g = m_c * z_c / d.M
    mid, half = (R + a0) / 2, (R - a0) / 2
    tube = mid ** 2 + half ** 2 / 3
    roll = (s["centre_inertia_kg_m2"] + 3 * m * R ** 2 + 3 * m_t * tube + m_c * (z_c - z_g) ** 2
            + 6 * (m + m_t) * z_g ** 2)
    yaw = s["centre_inertia_kg_m2"] + 6 * m * R ** 2 + 6 * m_t * tube
    return roll, yaw, z_g


def tip_loads(d, s, applied):
    """applied: list of (position (3,), force (n,3), moment (n,3), tip index or None).

    Returns force and moment passed into each arm tip, shape (6, n, 3): applied minus motor inertia.
    """
    n = len(s["centre_inertia_kg_m2"])
    roll, yaw, z_g = inertia(d, s)
    cg = np.zeros((n, 3))
    cg[:, 2] = z_g
    force, moment = np.zeros((n, 3)), np.zeros((n, 3))
    for x, f, mom, _ in applied:
        force += f
        moment += mom + np.cross(x - cg, f)
    alpha = moment / np.stack([roll, roll, yaw], axis=1)
    tips, moments = np.zeros((6, n, 3)), np.zeros((6, n, 3))
    for k in range(6):
        tips[k] = -d.m * (force / d.M + np.cross(alpha, d.R * d.e[k] - cg))
        for _, f, mom, tip in applied:
            if tip == k:
                tips[k] += f
                moments[k] += mom
    return tips, moments


def vec(n, x=0.0, y=0.0, z=0.0):
    out = np.empty((n, 3))
    out[:, 0], out[:, 1], out[:, 2] = x, y, z
    return out


def flight_cases(d, s):
    """Tip loads of every load case that does not depend on the landing gear."""
    n = len(s["gust_thrust_ratio"])
    zero = vec(n)
    W, motor = d.W, d.p["motor"]
    table = {"voltage_v": motor["bench_voltage_v"], "rows": motor["bench_table"]["rows"]}
    tip = [d.R * e for e in d.e]

    def thrusts(values):
        return [(tip[k], vec(n, z=t), zero, k) for k, t in enumerate(values)]

    k = s["gust_thrust_ratio"]
    out = {"gust": tip_loads(d, s, thrusts([k * W / 6] * 6))}
    full_n = table["rows"][-1][2] / 1000 * G * rev5.density_ratio(motor, d.cold)
    out["full_thrust"] = tip_loads(d, s, thrusts([full_n] * 6))

    ratios = [rev5.density_ratio(motor, air) for air in d.airs]

    def rotor_state(thrust_n):
        """Largest torque (Nm) and speed (rad/s) over the approved air."""
        torque, speed = np.empty(n), np.empty(n)
        for i, t in enumerate(thrust_n):
            values = [(rev5.table_value(table, t / G * 1000 / q, 3, 1.0), rev5.rpm(table, t / G * 1000 / q), q)
                      for q in ratios]
            assert all(a is not None and b is not None for a, b, _ in values), "thrust beyond the maker's table"
            torque[i] = max(a * q for a, _, q in values)
            speed[i] = max(b for _, b, _ in values) * 2 * math.pi / 60
        return torque, speed

    fast, slow = k * W / 6, (2 - k) * W / 6
    states = [(fast, 1.0, *rotor_state(fast)), (slow, -1.0, *rotor_state(slow))]
    applied = []
    for i in range(6):
        thrust, spin, torque, speed = states[i % 2]
        gyro = d.L["rotor_inertia_kg_m2"]["value"] * speed * s["pitch_rate_rad_s"]
        applied.append((tip[i], vec(n, z=thrust), vec(n, x=-spin * gyro, z=-spin * torque), i))
    out["yaw_and_pitch"] = tip_loads(d, s, applied)
    # Peak after a failure, at the base ratio (not sampled): 90, 150, 270, 330 lift; 30 failed and 210 stopped.
    peak_n = d.L["motor_failure_thrust_ratio"]["value"] * W / 6
    out["motor_failure"] = tip_loads(d, s, thrusts([0 if a in (30, 210) else peak_n for a in d.azimuths]))
    held = [(tip[i], vec(n, z=s["handling_lift_factor"] * W / 2), zero, i)
            for i in (d.azimuths.index(90), d.azimuths.index(270))]
    out["handling"] = tip_loads(d, s, held)
    out["parachute_opening"] = tip_loads(d, s, [(np.zeros(3), vec(n, z=s["parachute_opening_force_n"]), zero, None)])
    return out


def landing_cases(d, s, level_n, side_n, foot_y_m, foot_h_m):
    """Level landing at the origin and one-side landing at (0, foot_y, -foot_h). Forces per sample."""
    n = len(s["gust_thrust_ratio"])
    zero = vec(n)
    one = (np.array([0.0, foot_y_m, -foot_h_m]), vec(n, y=s["landing_side_load_fraction"] * side_n, z=side_n),
           zero, None)
    return {"landing_level": tip_loads(d, s, [(np.zeros(3), vec(n, z=level_n), zero, None)]),
            "landing_one_side": tip_loads(d, s, [one])}


def root_loads(d, tips_moments, r_o):
    """Largest bending Mf, shear V, twist T (Nm) and axial N over the six arms at radius r_o."""
    tips, moments = tips_moments
    out = np.zeros((4, tips.shape[1]))
    for k in range(6):
        e, f = d.e[k], tips[k]
        q = moments[k] + (d.R - r_o) * np.cross(e, f)
        q_t, f_n = q @ e, f @ e
        out = np.maximum(out, [np.linalg.norm(q - q_t[:, None] * e, axis=1),
                               np.linalg.norm(f - f_n[:, None] * e, axis=1), np.abs(q_t), np.abs(f_n)])
    return out


def crosscheck(d):
    """Base values and loads.json's own inputs must reproduce its root moments."""
    data = json.loads((OUT / "loads.json").read_text())
    cases = {c["name"]: c for c in data["cases"]}
    s = draw_samples(d, "*")
    one = cases["hard_landing_one_side"]
    foot = one["applied"][0]["at_mm"]
    total = one["extra"]["total_force_n"]
    loads = flight_cases(d, s)
    loads.update(landing_cases(d, s, total, total, foot[1] / 1000, -foot[2] / 1000))
    r_o = data["geometry"]["clamp_end_radius_m"]
    names = [("gust", "gust"), ("full_thrust", "full_thrust"), ("yaw_and_pitch", "yaw_and_pitch"),
             ("motor_failure", "motor_failure_peak"), ("landing_one_side", "hard_landing_one_side"),
             ("parachute_opening", "parachute_opening"), ("handling", "handling_two_tips")]
    rows = [{"case": ours, "root_moment_nm": float(root_loads(d, loads[ours], r_o)[0, 0]),
             "loads_json_nm": max(a["root_moment_nm"] for a in cases[theirs]["arms"])} for ours, theirs in names]
    bad = [x for x in rows if abs(x["root_moment_nm"] / x["loads_json_nm"] - 1) > 0.001]
    if bad:
        sys.exit(f"cross-check against loads.json FAILED, search not run: {bad}")
    return rows


# ---------------------------------------------------------------- landing gear

def stop_m(v, a):
    return np.where(a > 0, v ** 2 / (2 * np.where(a > 0, a, 1.0)), np.inf)


def tube_section(tube):
    """Area mm2, section modulus mm3, shear factor, second moment mm4 of a round tube."""
    ro, ri = tube["outside_diameter_mm"] / 2, tube["inside_diameter_mm"] / 2
    area = math.pi * (ro ** 2 - ri ** 2)
    second = math.pi / 4 * (ro ** 4 - ri ** 4)
    return area, second / ro, 4 / 3 * (ro ** 2 + ro * ri + ri ** 2) / (ro ** 2 + ri ** 2), second


def leg_tube(d, key):
    """Dimensions and (axial, shear) strength of a tube used in the landing gear."""
    missing = d.Q["tube_strength_if_missing_mpa"]
    if key == d.p["arm_tube"]["option"]:
        t = d.p["arm_tube"]
        return t, min(t["axial_tensile_strength_mpa"], t["axial_compressive_strength_mpa"]), t["shear_strength_mpa"]
    if key in d.SD["leg_tubes"]:
        t = d.SD["leg_tubes"][key]
        return t, t["axial_tensile_strength_mpa"], missing["shear"]
    return d.o["arm_tubes"][key], missing["axial"], missing["shear"]


def brace_force_n(f_t, y_h, l_ap, theta, l_g):
    """Force in the brace for a transverse foot force f_t on a leg pinned at the hub."""
    b_l = math.hypot(y_h + l_ap * math.sin(theta), l_ap * math.cos(theta))
    lever = y_h * l_ap * math.cos(theta) / b_l
    return f_t * l_g / lever, b_l


def gear_options(d):
    g = d.Q["gear"]
    grades = [k for k in d.SD["crushable_absorbers"] if k.startswith("hexcel_")]
    return product(g["packing"], g["foot_half_width_m"], g["guide_plunger"], grades, g["core_diameter_mm"],
                   g["stroke_m"], g["overlap_m"])


def gear_geometry(d, opt):
    """Dimensions and mass of one gear option, or None if it breaks a geometry rule."""
    packing, y_f, (guide_key, plunger_key), grade, dia, stroke, overlap = opt
    g, Q = d.Q["gear"], d.Q
    x_h, y_h = g["leg_node_x_m"], g["leg_node_y_m"]
    h_z = d.h_b / 2000
    box = Q["payload_box_m"]
    height = (h_z + FITTING_HEIGHT_M + (d.pack_below_m if packing == "below" else 0.0) + Q["mount_height_m"]
              + box[2] + Q["payload_ground_clearance_m"] + stroke)
    if math.degrees(math.atan(y_f / height)) < g["tip_angle_min_deg"]:
        return None
    theta = math.atan((y_f - y_h) / (height - h_z))
    l_g = math.hypot(y_f - y_h, height - h_z)
    l_ap = l_g - stroke - g["end_gap_m"]
    if l_ap < 0.10:
        return None
    absorbers = d.SD["crushable_absorbers"]
    fraction = absorbers["stroke_fraction"]
    l_guide = max(overlap + stroke / fraction, l_ap)
    if l_guide - l_ap > g["guide_above_hub_max_m"]:
        return None
    guide, plunger = leg_tube(d, guide_key)[0], leg_tube(d, plunger_key)[0]
    brace = leg_tube(d, g["brace"])[0]
    if dia > guide["inside_diameter_mm"] - 1 or plunger["outside_diameter_mm"] > guide["inside_diameter_mm"] - 1:
        return None
    reach = math.hypot(x_h, y_h) + guide["outside_diameter_mm"] / 2000
    if reach > d.R - d.p["motor"]["propeller_diameter_m"] / 2 - Q["propeller_clearance_m"]:
        return None
    strength, density = absorbers[grade]
    b_l = brace_force_n(0.0, y_h, l_ap, theta, l_g)[1]
    leg = (l_guide * guide["mass_kg_per_m"] + (stroke + g["end_gap_m"] + overlap) * plunger["mass_kg_per_m"]
           + b_l * brace["mass_kg_per_m"] + density * math.pi / 4 * dia ** 2 * 1e-6 * stroke / fraction
           + g["fitting_mass_kg"])
    runners = 2 * 2 * height * math.tan(math.radians(g["tip_angle_min_deg"])) * brace["mass_kg_per_m"]
    crush_n = strength * math.pi / 4 * dia ** 2
    c = math.cos(theta)
    return {"packing": packing, "foot_half_width_m": y_f, "guide": guide_key, "plunger": plunger_key,
            "brace": g["brace"], "core_grade": grade, "core_diameter_mm": dia, "stroke_m": stroke,
            "overlap_m": overlap, "height_m": height, "leg_angle_deg": math.degrees(theta), "leg_length_m": l_g,
            "node_to_guide_end_m": l_ap, "guide_length_m": l_guide, "brace_length_m": b_l,
            "crush_force_n": crush_n, "deceleration_g": (4 * crush_n / c / d.M - G) / G,
            "stroke_available_m": stroke * c, "mass_kg": 4 * leg + runners}


def gear_checks(d, s, geo):
    """{check: (demand, capacity)} per sample, and the loads the gear passes to the airframe."""
    g = d.Q["gear"]
    theta = math.radians(geo["leg_angle_deg"])
    c, t = math.cos(theta), math.sin(theta)
    y_f, stroke, gap = geo["foot_half_width_m"], geo["stroke_m"], g["end_gap_m"]
    omega, f = s["crush_strength_factor"], s["landing_side_load_fraction"]
    push = geo["crush_force_n"] * omega
    den = c - f * t
    ok = den > 0
    f_z = np.where(ok, push / np.where(ok, den, 1.0), np.inf)
    level_n, side_n = 4 * push / c, 2 * f_z
    v = s["landing_speed_m_s"]
    roll = inertia(d, s)[0]
    k_i = 1 / d.M + y_f ** 2 / roll
    v2 = v * np.maximum(1.0, 2 * (y_f ** 2 / roll) / k_i)
    needed = np.maximum.reduce([stop_m(v, level_n / d.M - G), stop_m(d.v_chute, level_n / d.M - G),
                                stop_m(v2, 2 * push / c * k_i - G)])

    f_t = f_z * (f * c + t)
    f_a = push
    guide, s_a_g, s_s_g = leg_tube(d, geo["guide"])
    plunger, s_a, s_s = leg_tube(d, geo["plunger"])
    brace, s_a_b, _ = leg_tube(d, geo["brace"])
    area, z, k_s, _ = tube_section(plunger)
    area_g, z_g, k_s_g, _ = tube_section(guide)
    area_b, _, _, second_b = tube_section(brace)
    arm_mm = (stroke + gap) * 1000
    n_b = brace_force_n(f_t, g["leg_node_y_m"], geo["node_to_guide_end_m"], theta, geo["leg_length_m"])[0]
    buckling = math.pi ** 2 * brace["axial_modulus_mpa"] * second_b / (1000 * geo["brace_length_m"]) ** 2
    checks = {
        "gear_stroke": (needed, stroke * c),
        "plunger_bending": (d.FS * (f_t * arm_mm / z + f_a / area), s_a),
        "plunger_shear": (d.FS * k_s * f_t * (stroke + gap) / geo["overlap_m"] / area, s_s),
        "guide_bending": (d.FS * (f_t * arm_mm / z_g + f_a / area_g), s_a_g),
        "guide_shear": (d.FS * k_s_g * f_t * (stroke + gap) / geo["node_to_guide_end_m"] / area_g, s_s_g),
        "brace": (d.FS * n_b, min(s_a_b * area_b, buckling)),
    }
    info = {"level_n": level_n, "side_n": side_n, "needed_m": needed, "f_t": f_t, "f_a": f_a, "f_z": f_z,
            "brace_n": n_b}
    return checks, info


# ---------------------------------------------------------------- arm root

def util(checks):
    return {k: np.broadcast_to(np.asarray(a / b, float), np.shape(np.asarray(a / b))) for k, (a, b) in
            checks.items()}


def fails(checks):
    """(samples that fail any check, utilisation envelope)."""
    worst = np.maximum.reduce(list(util(checks).values()))
    return worst > 1, worst


def holds(d, group, checks):
    bad, worst = fails(checks)
    count = int(bad[1:].sum())
    return bool(worst[0] <= 1) and count <= d.Q["allowed_failures"][group], count


def demands(loads, kind, l_c, b):
    """Clamp demands: each quantity taken per case, then the largest over cases."""
    m_f, v, t, n = loads[:, 0], loads[:, 1], loads[:, 2], loads[:, 3]
    if kind == "two_station":
        s = l_c - b
        m_c = 1000 * m_f + v * b / 2
        r_in = m_c / s
        r_out = r_in + v
        shear = np.maximum(r_in, v)
        line = r_out / b
    else:
        m_c = 1000 * m_f + v * l_c / 2
        shear = np.maximum(1.5 * m_c / l_c - v / 2 + v ** 2 * l_c / (24 * m_c), v)
        line = v / l_c + 6 * m_c / l_c ** 2
        r_out = 1.5 * m_c / l_c
    return {"m_c": m_c.max(0), "shear": shear.max(0), "w": line.max(0), "r_out": r_out.max(0),
            "t": t.max(0), "n": n.max(0)}


def bolt(d, size, grade):
    """Tensile area mm2, preload table N, ultimate MPa, shear/tensile ratio."""
    bolts = d.SD["bolts"]
    name = "steel_bolt_" + grade.replace(".", "_")
    return (bolts[size]["tensile_area_mm2"], bolts[size][grade][0] * 1000,
            d.mat[name]["strengths_mpa"]["bolt_tensile"], bolts["shear_to_tensile_ratio"][grade])


def clamp_sizes(d, size):
    c = d.Q["clamp"]
    dia = float(size[1:])
    hole = c["hole_over_bolt"] * dia
    c_b = d.p["arm_tube"]["outside_diameter_mm"] / 2 + c["bolt_gap_mm"] + hole / 2
    return dia, hole, c_b, 2 * (c_b + 1.5 * dia)


def preload_n(d, s, table_n, fraction):
    applied = table_n * np.minimum(1.0, fraction * s["preload_scatter_factor"])
    return applied * (1 - s["preload_loss_fraction"]), applied


def tube_wall(d):
    tube = d.p["arm_tube"]
    outer, inner = tube["outside_diameter_mm"], tube["inside_diameter_mm"]
    wall = (outer - inner) / 2
    return outer, inner, wall, (outer - wall) / 2


def frame_checks(d, s, dem, size, grade, fraction, n_b):
    tube = d.p["arm_tube"]
    outer, inner, wall, r_mean = tube_wall(d)
    area, z, k_s, _ = tube_section(tube)
    a_s, table_n, f_u, rho_s = bolt(d, size, grade)
    f_min = preload_n(d, s, table_n, fraction)[0]
    torsion = 1000 * dem["t"]
    return {
        "tube_bending": (d.FS * dem["m_c"] / z,
                         min(tube["axial_tensile_strength_mpa"], tube["axial_compressive_strength_mpa"])),
        "tube_shear": (d.FS * (k_s * dem["shear"] / area + torsion / (2 * math.pi * r_mean ** 2 * wall)),
                       tube["shear_strength_mpa"]),
        "clamp_slip": (d.FS * np.hypot(torsion / (outer / 2), dem["n"]), 2 * s["clamp_friction"] * n_b * f_min),
        "bolt_separation": (dem["r_out"] / 2, f_min),
        "bolt_strength": ((d.FS * dem["r_out"] / 2 / (f_u * a_s)) ** 2
                          + (d.FS * dem["m_c"] / (d.h_b * n_b) / (rho_s * f_u * a_s)) ** 2, 1.0),
    }


def plug_checks(d, s, dem, size, grade, fraction, b_eff, t_p):
    tube = d.p["arm_tube"]
    outer, _, wall, r_mean = tube_wall(d)
    e_h, e_al = tube["hoop_modulus_mpa"], d.al["modulus_mpa"]
    chi = e_h * wall ** 3 / (e_h * wall ** 3 + e_al * t_p ** 3)
    k_r, w = d.Q["ring_moment_factor"], dem["w"]
    p = 2 * preload_n(d, s, bolt(d, size, grade)[1], fraction)[1] / (b_eff * outer)
    return {
        "tube_wall_hoop": (d.FS * 6 * k_r * w * r_mean * chi / wall ** 2
                           + p * r_mean * e_h / (e_h * wall + e_al * t_p), tube["hoop_tensile_strength_mpa"]),
        "plug_bending": (d.FS * 6 * k_r * w * r_mean * (1 - chi) / t_p ** 2,
                         d.Q["aluminium_hot_factor"] * d.al["strengths_mpa"]["yield"]),
    }


def web_capacity(d, s_mm, t_w):
    """Allowable shear stress of a web panel s_mm long and h_b high: the lower of yield and buckling."""
    h = d.h_b
    k = 5.34 + 4 * (h / s_mm) ** 2 if s_mm >= h else 4 + 5.34 * (h / s_mm) ** 2
    tau_cr = k * math.pi ** 2 * d.al["modulus_mpa"] / (12 * (1 - POISSON_AL ** 2)) * (t_w / h) ** 2
    return min(d.Q["aluminium_hot_factor"] * d.al["strengths_mpa"]["shear"], tau_cr)


def web_checks(d, dem, size, s_mm, t_w):
    couple = dem["m_c"] / s_mm
    return {"web_shear": (d.FS * couple / (2 * d.h_b * t_w), web_capacity(d, s_mm, t_w)),
            "web_bearing": (d.FS * couple / 4 / (float(size[1:]) * t_w),
                            d.Q["aluminium_hot_factor"] * d.al["strengths_mpa"]["bearing"])}


def plate_list(d):
    """(name, plate data, thickness mm) for every allowed plate and thickness."""
    return [(name, plate, t) for name, plate in d.SD["plates"].items()
            if plate["temperature_max_c"] >= d.plate_temperature_c for t in plate["thickness_mm"]]


def plate_strip_mm(d, plate, size):
    dia, hole, c_b, _ = clamp_sizes(d, size)
    edge = 1.5 if plate["material"].startswith("al") else 3.0
    return edge, dia, hole, c_b, 2 * (c_b + edge * dia)


def plate_checks(d, dem, plate, t_pl, size, n_b):
    edge, dia, hole, c_b, w_p = plate_strip_mm(d, plate, size)
    hot = d.Q["aluminium_hot_factor"]
    mat = d.mat[plate["material"]]["strengths_mpa"]
    if plate["material"].startswith("al"):
        bearing, net = hot * mat["bearing"], hot * mat["yield"]
    else:
        bearing = d.Q["carbon_bearing_mpa"]
        net = (min(mat["axial_tensile"], mat["axial_compressive"])
               * d.Q["unnotched_open_hole_factor"][plate["material"]])
    modulus = plate["modulus_mpa"] or d.Q["plate_modulus_if_missing_mpa"]
    chord = dem["m_c"] / (d.h_b + t_pl)
    stress = d.FS * chord / ((w_p - 2 * hole) * t_pl)
    return {"plate_bearing": (d.FS * chord / (n_b * dia * t_pl), bearing),
            "plate_net_section": (stress, net),
            "plate_buckling": (stress, 4 * math.pi ** 2 * modulus / (12 * (1 - POISSON_PLATE ** 2))
                               * (t_pl / (2 * c_b)) ** 2)}


def star_area(w, r_e):
    """Six strips of width w out to radius r_e."""
    return 6 * w * r_e - 2.598 * w ** 2


def fastener_kg(d, dia, grip_mm):
    return d.Q["steel_density_kg_m3"] * math.pi * dia ** 2 / 4 * (grip_mm + FASTENER_EXTRA_DIAMETERS * dia) * 1e-9


def plate_mass_kg(d, plate, t_pl, size, r_o, b_eff, guide_od_mm):
    edge, dia, _, _, w_p = plate_strip_mm(d, plate, size)
    g = d.Q["gear"]
    r_e = r_o + max(0.0, edge * dia - b_eff / 2) / 1000
    node_m = math.hypot(g["leg_node_x_m"], g["leg_node_y_m"]) + guide_od_mm / 2000 + NODE_EDGE_M
    r_p = max(r_e, node_m, d.pack_corner_m)
    star = star_area(w_p / 1000, r_e)
    area = star + d.Q["clamp"]["plate_infill_fraction"] * (math.pi * r_p ** 2 - star)
    areal = plate.get("mass_kg_m2")
    if areal:
        areal = areal[plate["thickness_mm"].index(t_pl)]
    else:
        areal = plate["density_kg_m3"] * t_pl / 1000
    return 2 * area * areal, r_p


def frame_options(d):
    """(kind, r_o, r_i, b, bolt, grade, preload fraction) obeying the geometry limits."""
    c = d.Q["clamp"]
    for kind, r_o, r_i in product(c["kinds"], c["outer_radius_m"], c["inner_radius_m"]):
        l_c = round(1000 * (r_o - r_i), 6)
        for b in (c["station_width_mm"] if kind == "two_station" else [None]):
            for size in c["bolts"]:
                dia, _, _, w_b = clamp_sizes(d, size)
                ok = l_c > 0 and r_i * 1000 >= 0.866 * w_b
                if kind == "two_station":
                    ok = ok and l_c - b >= 2 * b and b >= 3 * dia
                for grade, fraction in product(c["grades"], c["preload_fraction"]):
                    yield ok, (kind, r_o, r_i, b, size, grade, fraction)


def frame_layout(d, kind, r_o, r_i, b):
    """Clamp length, station count, bolt count, block length and the width of one station, mm."""
    l_c = round(1000 * (r_o - r_i), 6)
    n_s = 2 if kind == "two_station" else max(2, int(l_c // LONG_STATION_PITCH_MM) + 1)
    b_eff = b if kind == "two_station" else l_c / n_s
    block = 2 * b if kind == "two_station" else l_c
    return l_c, n_s, 2 * n_s, block, b_eff


def root_search(d, s, loads_by_ro, plate_mass_cache, guide_od_mm):
    """Lightest arm root that holds. Returns (design or None, frames tried, frames holding)."""
    best, tried, held = None, 0, 0
    cache = {}
    density = d.al["density_kg_m3"]
    _, inner, _, _ = tube_wall(d)
    outer = d.p["arm_tube"]["outside_diameter_mm"]
    plates = plate_list(d)
    for ok, opt in frame_options(d):
        tried += 1
        if not ok:
            continue
        kind, r_o, r_i, b, size, grade, fraction = opt
        l_c, n_s, n_b, l_b, b_eff = frame_layout(d, kind, r_o, r_i, b)
        key = (kind, r_o, r_i, b)
        if key not in cache:
            cache[key] = demands(loads_by_ro[r_o], kind, l_c, b)
        dem = cache[key]
        ok_frame, n_frame = holds(d, "frame", frame_checks(d, s, dem, size, grade, fraction, n_b))
        if not ok_frame:
            continue
        held += 1
        plug = None
        for t_p in d.Q["clamp"]["plug_mm"]:
            good, count = holds(d, "plug", plug_checks(d, s, dem, size, grade, fraction, b_eff, t_p))
            if good:
                plug = (t_p, count)
                break
        web = (0.0, 0) if kind == "long" else None
        if kind == "two_station":
            for t_w in d.Q["clamp"]["web_mm"]:
                good, count = holds(d, "web", web_checks(d, dem, size, l_c - b, t_w))
                if good:
                    web = (t_w, count)
                    break
        if plug is None or web is None:
            continue
        dia, _, _, w_b = clamp_sizes(d, size)
        plate = None
        for name, data, t_pl in plates:
            good, count = holds(d, "plate", plate_checks(d, dem, data, t_pl, size, n_b))
            if not good:
                continue
            k = (name, t_pl, size, r_o, b_eff, guide_od_mm)
            if k not in plate_mass_cache:
                plate_mass_cache[k] = plate_mass_kg(d, data, t_pl, size, r_o, b_eff, guide_od_mm)
            mass, r_p = plate_mass_cache[k]
            total = mass + 6 * n_b * fastener_kg(d, dia, d.h_b + 2 * t_pl)
            if plate is None or round(total, 9) < round(plate[0], 9):
                plate = (total, mass, r_p, name, data, t_pl, count)
        if plate is None:
            continue
        _, plates_kg, r_p, name, data, t_pl, n_plate = plate
        t_p, t_w = plug[0], web[0]
        fasteners = 6 * n_b * fastener_kg(d, dia, d.h_b + 2 * t_pl)
        if kind == "two_station":
            fasteners += WEB_BOLTS * fastener_kg(d, dia, WEB_BOLT_GRIP_MM)
        mass = {"blocks": 6 * density * 1e-9 * l_b * (w_b * d.h_b - math.pi * outer ** 2 / 4),
                "plugs": 6 * density * 1e-9 * l_b * math.pi / 4 * (inner ** 2 - (inner - 2 * t_p) ** 2),
                "webs": 12 * density * 1e-9 * t_w * d.h_b * l_c,
                "fasteners": fasteners, "plates": plates_kg,
                "extra_tube": 6 * d.p["arm_tube"]["mass_kg_per_m"] * (d.a0 - r_i)}
        total = sum(mass.values())
        if best is None or round(total, 9) < round(best["total_kg"], 9):
            best = {"total_kg": total, "mass": mass, "opt": opt, "plug_mm": t_p, "web_mm": t_w,
                    "plate": name, "plate_mm": t_pl, "plate_radius_m": r_p,
                    "temperature_margin_c": data["temperature_max_c"] - d.plate_temperature_c,
                    "failures": {"frame": n_frame, "plug": plug[1], "web": web[1], "plate": n_plate}}
    return best, tried, held


# ---------------------------------------------------------------- parachute lugs

def chute_checks(d, force_n, angle_deg, t_l, w, size, grade):
    phi = math.radians(angle_deg)
    lugs, pin = d.Q["chute"]["lugs"], d.Q["chute"]["pin_mm"]
    hot, al = d.Q["aluminium_hot_factor"], d.al["strengths_mpa"]
    f_v = force_n / lugs
    f_h = force_n / (lugs * math.tan(phi))
    t = force_n / (lugs * math.sin(phi))
    a_s, _, f_u, rho_s = bolt(d, size, grade)
    e, g_b = w / 2 + 2, w + 3.3 * float(size[1:])
    return {"lug_pin_bearing": (d.FS * t / (pin * t_l), hot * al["bearing"]),
            "lug_net_section": (d.FS * t / ((w - pin - NET_HOLE_CLEARANCE_MM) * t_l), hot * al["yield"]),
            "lug_tear_out": (d.FS * t / (2 * t_l * (w / 2 - pin / 2)), hot * al["shear"]),
            "lug_bolts": ((d.FS * (f_v / 2 + f_h * e / g_b) / (f_u * a_s)) ** 2
                          + (d.FS * f_h / 2 / (rho_s * f_u * a_s)) ** 2, 1.0)}


def chute_search(d, s, t_pl):
    c = d.Q["chute"]
    force = s["parachute_opening_force_n"]
    density = d.al["density_kg_m3"]
    best, tried, held = None, 0, 0
    for angle, t_l, w, size, grade in product(c["leg_angle_deg"], c["lug_mm"], c["lug_width_mm"], c["bolts"],
                                              c["grades"]):
        tried += 1
        good, count = holds(d, "chute", chute_checks(d, force, angle, t_l, w, size, grade))
        if not good:
            continue
        held += 1
        dia = float(size[1:])
        g_b = w + 3.3 * dia
        mass = c["lugs"] * (density * 1e-9 * t_l * w * (w / 2 + 2 + w / 2) + density * 1e-9 * t_l * w * (g_b + 3 * dia)
                            + 2 * fastener_kg(d, dia, d.h_b + 2 * t_pl + t_l))
        if best is None or round(mass, 9) < round(best["mass_kg"], 9):
            best = {"leg_angle_deg": angle, "lug_mm": t_l, "lug_width_mm": w, "bolt": size, "grade": grade,
                    "mass_kg": mass, "failures": count}
    return best, tried, held


# ---------------------------------------------------------------- search

def budget_kg(d):
    p, o = d.p, d.o
    other = rev5.other_mass_budget_kg(
        o, d.r, d.M, o["motors"][p["motor"]["option"]], p["motor"]["count"],
        o["batteries"][p["battery_pack"]["option"]], p["battery_pack"]["count"],
        o["arm_tubes"][p["arm_tube"]["option"]])
    return other - sum(d.Q["equipment_mass_kg"].values())


def gear_search(d, s):
    """Every gear option. Returns options tried and the holding ones as (mass, index, geometry, failures)."""
    base = {k: v[:1] for k, v in s.items()}
    holding, tried = [], 0
    for index, opt in enumerate(gear_options(d)):
        tried += 1
        geo = gear_geometry(d, opt)
        if geo is None or fails(gear_checks(d, base, geo)[0])[0][0]:
            continue
        good, count = holds(d, "gear", gear_checks(d, s, geo)[0])
        if good:
            holding.append((round(geo["mass_kg"], 9), index, geo, count))
    holding.sort(key=lambda h: h[:2])
    return tried, holding


def utilisations(d, s, gear, root, chute):
    """Every check of one complete design: {group: {check: (demand, capacity)}} and the loads."""
    kind, r_o, r_i, b, size, grade, fraction = root["opt"]
    l_c, _, n_b, _, b_eff = frame_layout(d, kind, r_o, r_i, b)
    g_checks, info = gear_checks(d, s, gear)
    loads = flight_cases(d, s)
    loads.update(landing_cases(d, s, info["level_n"], info["side_n"], gear["foot_half_width_m"], gear["height_m"]))
    per_case = {name: root_loads(d, v, r_o) for name, v in loads.items()}
    dem = demands(np.stack(list(per_case.values())), kind, l_c, b)
    data = d.SD["plates"][root["plate"]]
    checks = {"gear": g_checks,
              "frame": frame_checks(d, s, dem, size, grade, fraction, n_b),
              "plug": plug_checks(d, s, dem, size, grade, fraction, b_eff, root["plug_mm"]),
              "web": web_checks(d, dem, size, l_c - b, root["web_mm"]) if kind == "two_station" else {},
              "plate": plate_checks(d, dem, data, root["plate_mm"], size, n_b),
              "chute": chute_checks(d, s["parachute_opening_force_n"], chute["leg_angle_deg"], chute["lug_mm"],
                                    chute["lug_width_mm"], chute["bolt"], chute["grade"])}
    return checks, {"gear": info, "demands": dem, "per_case": per_case, "l_c": l_c, "n_b": n_b, "b_eff": b_eff}


def run(job):
    name, override = job
    d = Data()
    s = draw_samples(d, override)
    g = d.Q["gear"]
    tried, holding = gear_search(d, s)
    by_limit = []
    for limit in g["deceleration_limits_g"]:
        hit = next((h for h in holding if h[2]["deceleration_g"] <= limit), None)
        by_limit.append({"limit_g": limit, "gear": hit and hit[2], "mass_kg": hit and hit[2]["mass_kg"]})
    owner = d.L["parachute_deceleration_limit_g"]["value"]
    limit, needs_owner = owner, False
    if not any(h[2]["deceleration_g"] <= owner for h in holding):
        needs_owner = True
        limit = min((x["limit_g"] for x in by_limit if x["gear"]), default=None)
        assert limit is not None, f"{name}: no landing gear holds at any listed limit"
    at_limit = [h for h in holding if h[2]["deceleration_g"] <= limit]
    candidates, seen = [], set()
    for h in at_limit:
        key = tuple(h[2][k] for k in ("packing", "foot_half_width_m", "core_grade", "core_diameter_mm", "stroke_m"))
        if key not in seen:
            seen.add(key)
            candidates.append(h)
        if len(candidates) == g["candidates"]:
            break

    flight = flight_cases(d, s)
    radii = d.Q["clamp"]["outer_radius_m"]
    flight_roots = {r: [root_loads(d, v, r) for v in flight.values()] for r in radii}
    counts = {"gear_tried": tried, "gear_hold": len(at_limit), "frame_tried": 0, "frame_hold": 0,
              "chute_tried": 0, "chute_hold": 0}
    best, plate_cache, per_candidate = None, {}, []
    for _, _, gear, gear_fail in candidates:
        _, info = gear_checks(d, s, gear)
        landing = landing_cases(d, s, info["level_n"], info["side_n"], gear["foot_half_width_m"], gear["height_m"])
        loads = {r: np.stack(flight_roots[r] + [root_loads(d, v, r) for v in landing.values()]) for r in radii}
        guide_od_mm = leg_tube(d, gear["guide"])[0]["outside_diameter_mm"]
        root, n_tried, n_held = root_search(d, s, loads, plate_cache, guide_od_mm)
        counts["frame_tried"] += n_tried
        counts["frame_hold"] += n_held
        if root is None:
            continue
        chute, n_tried, n_held = chute_search(d, s, root["plate_mm"])
        counts["chute_tried"] += n_tried
        counts["chute_hold"] += n_held
        if chute is None:
            continue
        total = gear["mass_kg"] + root["total_kg"] + chute["mass_kg"]
        per_candidate.append({"gear_kg": gear["mass_kg"], "total_kg": total})
        if best is None or round(total, 9) < round(best[0], 9):
            best = (total, gear, gear_fail, root, chute)
    assert best is not None, f"{name}: no complete design holds"
    total, gear, gear_fail, root, chute = best

    checks, extra = utilisations(d, s, gear, root, chute)
    union = np.zeros(len(s["clamp_friction"]), bool)
    failures, utilisation = {}, {}
    for group in GROUPS:
        allowed = d.Q["allowed_failures"][group]
        if checks[group]:
            union |= fails(checks[group])[0]
            failures[group] = int(fails(checks[group])[0][1:].sum())
        for check in CHECKS[group]:
            if check not in checks[group]:
                continue
            u = util(checks[group])[check] * np.ones_like(union, float)
            ranked = np.sort(u[1:])[::-1]
            utilisation[check] = {"base": float(u[0]),
                                  "worst_allowed": float(ranked[allowed] if len(ranked) else u[0])}
    kind, r_o, r_i, b, size, grade, fraction = root["opt"]
    budget = budget_kg(d)
    mass = {"gear": gear["mass_kg"], **root["mass"], "lugs": chute["mass_kg"], "total": total}
    return {"name": name, "limit_g": limit, "limit_needs_owner": needs_owner, "by_limit": by_limit,
            "gear": dict(gear, failures=gear_fail, stroke_needed_m=float(extra["gear"]["needed_m"][0])
                         if override == "*" else float(np.sort(extra["gear"]["needed_m"][1:])[::-1]
                                                       [d.Q["allowed_failures"]["gear"]])),
            "root": {"kind": kind, "outer_radius_m": r_o, "inner_radius_m": r_i,
                     "station_width_mm": b, "station_spacing_mm": extra["l_c"] - b if b else None,
                     "clamp_length_mm": extra["l_c"], "bolt": size, "grade": grade, "preload_fraction": fraction,
                     "bolts_per_arm": extra["n_b"], "plug_mm": root["plug_mm"], "web_mm": root["web_mm"],
                     "plate": root["plate"], "plate_mm": root["plate_mm"],
                     "plate_radius_m": root["plate_radius_m"],
                     "temperature_margin_c": root["temperature_margin_c"], "failures": root["failures"]},
            "chute": {k: v for k, v in chute.items() if k != "mass_kg"},
            "mass_kg": mass, "budget_kg": budget, "within_budget": bool(total <= budget),
            "union_failures": int(union[1:].sum()), "utilisation": utilisation, "counts": counts}


def comparison(d, s, first):
    gear, root = first["gear"], first["root"]
    theta = math.radians(gear["leg_angle_deg"])
    spring = d.Q["coil_spring"]
    force = d.M * (G + d.v_chute ** 2 / (2 * gear["stroke_m"] * math.cos(theta) * BRANCH_SPRING_EFFICIENCY))
    energy_per_kg = ((spring["shear_stress_mpa"] * 1e6) ** 2
                     / (4 * spring["shear_modulus_mpa"] * 1e6 * d.Q["steel_density_kg_m3"]))
    plate_stress = None
    if root["kind"] == "two_station":
        base = {k: v[:1] for k, v in s.items()}
        _, info = utilisations(d, base, gear, dict(root, opt=opt_of(root)), first["chute"])
        data = d.SD["plates"][root["plate"]]
        w_p = plate_strip_mm(d, data, root["bolt"])[4]
        space = root["station_spacing_mm"]
        moment = info["demands"]["m_c"][0] / space / 2 * (space - root["station_width_mm"]) / 2
        plate_stress = float(6 * moment / (w_p * root["plate_mm"] ** 2))
    clamps = d.SD["bought_arm_clamps_40mm"]["rjx_tube_clamp"]["mass_kg"]
    return {"spring_mass_kg": 4 * force * gear["stroke_m"] / 4 / energy_per_kg,
            "no_web_plate_stress_mpa": plate_stress, "bought_clamps_kg": 12 * clamps}


def opt_of(root):
    return tuple(root[k] for k in ("kind", "outer_radius_m", "inner_radius_m", "station_width_mm", "bolt",
                                   "grade", "preload_fraction"))


NOT_CHECKED = [
    "Contact pressure and ovalisation of the tube in a real, imperfect clamp; the inner 0-degree plies may crack "
    "when the wall bends.",
    "How load is shared between plates, webs and blocks; local block stresses; pull-through of bolts in the carbon.",
    "Buckling of plates with cut-outs, and the hub twisting between arms.",
    "Leg tubes jamming or binding while sliding, and honeycomb crushed at an angle.",
    "Fatigue, and loss of bolt preload over time beyond the sampled range.",
    "Forward or drag loads on landing, and sideways drift under the parachute.",
    "Load reversal in the brace.",
    "Battery tray and payload mount (they must hold the parachute deceleration and are not sized here).",
    "Cut from the search: aluminium leg tubes, pocketed blocks, clamps bonded without bolts.",
]


def rounded(x):
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rounded(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return round(float(x), 6) + 0.0 if math.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    return x


# ---------------------------------------------------------------- report

def list_ends(d, run0):
    """Selected sizes that sit at the first or last entry of their search list."""
    g, c, ch = d.Q["gear"], d.Q["clamp"], d.Q["chute"]
    gear, root, chute = run0["gear"], run0["root"], run0["chute"]
    picks = [("foot half width m", gear["foot_half_width_m"], g["foot_half_width_m"]),
             ("core diameter mm", gear["core_diameter_mm"], g["core_diameter_mm"]),
             ("stroke m", gear["stroke_m"], g["stroke_m"]),
             ("tube overlap m", gear["overlap_m"], g["overlap_m"]),
             ("clamp outer radius m", root["outer_radius_m"], c["outer_radius_m"]),
             ("clamp inner radius m", root["inner_radius_m"], c["inner_radius_m"]),
             ("station width mm", root["station_width_mm"], c["station_width_mm"]),
             ("clamp bolt", root["bolt"], c["bolts"]),
             ("clamp bolt grade", root["grade"], c["grades"]),
             ("preload fraction", root["preload_fraction"], c["preload_fraction"]),
             ("plug mm", root["plug_mm"], c["plug_mm"]),
             ("web mm", root["web_mm"] or None, c["web_mm"]),
             ("plate thickness mm", root["plate_mm"], d.SD["plates"][root["plate"]]["thickness_mm"]),
             ("lug line angle deg", chute["leg_angle_deg"], ch["leg_angle_deg"]),
             ("lug thickness mm", chute["lug_mm"], ch["lug_mm"]),
             ("lug width mm", chute["lug_width_mm"], ch["lug_width_mm"]),
             ("lug bolt", chute["bolt"], ch["bolts"]),
             ("lug bolt grade", chute["grade"], ch["grades"])]
    return [f"{what} {value} ({'smallest' if value == values[0] else 'largest'} of {values[0]} to {values[-1]})"
            for what, value, values in picks if value is not None and value in (values[0], values[-1])]

def markdown(d, data):
    run0 = data["runs"][0]
    gear, root, chute, mass, ut = (run0[k] for k in ("gear", "root", "chute", "mass_kg", "utilisation"))
    s = {k: v[:1] for k, v in draw_samples(d).items()}
    checks, info = utilisations(d, s, gear, dict(root, opt=opt_of(root)), chute)
    dem = {k: float(v[0]) for k, v in info["demands"].items()}
    gi = {k: float(v[0]) for k, v in info["gear"].items()}
    budget, total = run0["budget_kg"], mass["total"]
    over = total - budget
    area, z, k_s, _ = tube_section(d.p["arm_tube"])
    verdict = (f"**OVER BUDGET: the structure weighs {total:.2f} kg against {budget:.2f} kg available, "
               f"{over:.2f} kg too heavy.**" if over > 0 else
               f"**Within budget: {total:.2f} kg against {budget:.2f} kg available.**")
    two = root["kind"] == "two_station"

    def base_max(check, group):
        a, b = checks[group][check]
        return float(np.ravel(a)[0]), float(np.ravel(b)[0]) if np.ndim(b) else float(b)

    def row(group, check, what, fmt, unit):
        a, b = base_max(check, group)
        u = ut[check]
        return (f"| {check} | {what} | {format(a, fmt)} vs {format(b, fmt)} {unit} | {u['base']:.2f} | "
                f"{u['worst_allowed']:.2f} |")

    governing = {g: max((c for c in CHECKS[g] if c in ut), key=lambda c: ut[c]["worst_allowed"])
                 for g in GROUPS if any(c in ut for c in CHECKS[g])}
    r_o, l_c = root["outer_radius_m"], info["l_c"]
    case_moment = {k: float(v[0, 0]) for k, v in info["per_case"].items()}
    top_case = max(case_moment, key=case_moment.get)
    plate = d.SD["plates"][root["plate"]]
    lines = [
        "# Rev 5 structure sizing", "",
        "Generated by `model/structure.py`; do not edit. The subject is a "
        f"{d.M:g} kg hexacopter: a small aircraft with six propellers, each with its motor at the end of a "
        f"{d.R:.3f} m carbon-tube arm. The six arms are clamped between two flat plates (the hub), it stands on "
        "four sliding legs with crushable honeycomb inside, and a parachute is hung from three lugs. "
        "These are hand-type calculations on assumed inputs. They do not show that anything is safe.", "",
        "## Result", "", verdict, "",
        f"The {budget:.2f} kg is what is left of the {d.M:g} kg take-off mass after payload, motors, batteries, arm "
        "tubes and listed equipment. Parachute landing limit used: "
        f"{run0['limit_g']:g} g ({'needs an owner decision' if run0['limit_needs_owner'] else 'set by the owner'}).",
        "",
        f"A design is accepted when it passes the base case and each group of checks fails in no more than its "
        f"allowance out of {d.Q['samples']} random input sets (seed {d.Q['seed']}). This design fails in "
        f"{run0['union_failures']} of them. That is coverage of judged input ranges, not a reliability figure.", "",
        "| Part | kg |", "|---|---|",
        *[f"| {k.replace('_', ' ')} | {mass[k]:.3f} |" for k in MASS_PARTS],
        f"| total | {total:.3f} |", "",
        "## What drives the mass", "",
        "Each row repeats the whole search with one input held at its base value.", "",
        "| Run | gear kg | arm roots + plates kg | lugs kg | total kg | change kg | over budget by kg |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in data["runs"]:
        m = r["mass_kg"]
        lines.append(f"| {r['name']} | {m['gear']:.2f} | {m['total'] - m['gear'] - m['lugs']:.2f} | {m['lugs']:.2f} "
                     f"| {m['total']:.2f} | {m['total'] - total:+.2f} | {m['total'] - r['budget_kg']:+.2f} |")
    by_name = {r["name"]: r["mass_kg"]["total"] for r in data["runs"]}
    single = {k: total - v for k, v in by_name.items() if k not in ("all_ranges", "base_only")}
    largest = max(single, key=single.get)
    lines += ["", f"Designing for the whole input ranges instead of the base values adds {total - by_name['base_only']:.2f} kg. "
              f"The largest single contributor is {largest.replace('_base', '').replace('_', ' ')} "
              f"({single[largest]:.2f} kg). "
              + ("Even with every input at its base value the design is over budget."
                 if by_name["base_only"] > budget else "At base values alone the design is within budget.")]
    lines += ["", "Lightest landing gear at each possible parachute landing deceleration limit (all input ranges):", "",
              "| Limit g | " + " | ".join(f"{x['limit_g']:g}" for x in run0["by_limit"]) + " |",
              "|---|" + "---|" * len(run0["by_limit"]),
              "| Gear kg | " + " | ".join("none passes" if x["mass_kg"] is None else f"{x['mass_kg']:.2f}"
                                          for x in run0["by_limit"]) + " |", "",
              "## Free body of one arm root", "",
              "```",
              "                  upper plate: chord force C = M / (h + t) ----->",
              "        ====================================================================",
              "           |R_in|            web (side plate)            |R_out|",
              "           [ block ]======================================[ block ]",
              "  hub  o---[  in   ]----------- arm tube -----------------[  out  ]------------> to motor",
              "           [_______]======================================[_______]      moment M, shear V",
              "        ====================================================================",
              "           |                <-------------- s ----------->|",
              "                  <----- lower plate: chord force C",
              "",
              "  The tube hands the clamp a moment M and a shear V. Two blocks a distance s apart hold it:",
              "  R_in = M / s (one way),  R_out = R_in + V (the other way).",
              "```", ""]
    if not two:
        lines += ["The selected clamp is the long type (one continuous block, linear pressure, no webs).", ""]
    lines += [
        "## Selected sizes", "",
        f"- **Arm root ({root['kind']}):** tube clamped from radius {1000 * root['inner_radius_m']:g} to "
        f"{1000 * r_o:g} mm (length {l_c:g} mm)"
        + (f", two blocks {root['station_width_mm']:g} mm wide at {root['station_spacing_mm']:g} mm centres" if two else "")
        + f"; {root['bolts_per_arm']} {root['bolt'].upper()} grade {root['grade']} bolts per arm at "
        f"{100 * root['preload_fraction']:g}% of table preload; aluminium plug inside the tube {root['plug_mm']:g} mm; "
        + (f"webs {root['web_mm']:g} mm; " if two else "")
        + f"two plates of {root['plate']}, {root['plate_mm']:g} mm, outline radius {1000 * root['plate_radius_m']:.0f} mm "
        f"(temperature margin {root['temperature_margin_c']:g} C over the {d.plate_temperature_c:g} C required).",
        f"- **Landing gear:** battery packs {gear['packing']} the hub; feet {gear['foot_half_width_m']:g} m each side of "
        f"centre; hub height {gear['height_m']:.3f} m; guide tube {gear['guide']} {1000 * gear['guide_length_m']:.0f} mm, "
        f"sliding tube {gear['plunger']} with {1000 * gear['overlap_m']:.0f} mm overlap, brace {gear['brace']} "
        f"{1000 * gear['brace_length_m']:.0f} mm; leg {gear['leg_angle_deg']:.1f} degrees from vertical; honeycomb "
        f"{gear['core_grade']} {gear['core_diameter_mm']:g} mm diameter ({gear['crush_force_n']:.0f} N), stroke "
        f"{1000 * gear['stroke_m']:.0f} mm; {gear['deceleration_g']:.1f} g in a parachute landing. Vertical stroke "
        f"needed, worst allowed value: {1000 * gear['stroke_needed_m']:.0f} mm; available: "
        f"{1000 * gear['stroke_available_m']:.0f} mm.",
        f"- **Parachute lugs:** three, {chute['lug_mm']:g} mm aluminium, {chute['lug_width_mm']:g} mm wide, two "
        f"{chute['bolt'].upper()} grade {chute['grade']} bolts each, lines at {chute['leg_angle_deg']:g} degrees from "
        "horizontal. Battery tray and payload must hang from the same bolts.", "",
        "## Sizes at the end of their search list", "",
        "A size at the end of its list may be held there by the list, not by the structure; a longer list could "
        "change the result.", "",
        *([f"- {x}" for x in list_ends(d, run0)] or ["- none"]), "",
        "## One worked number per check (base case)", "",
        f"Safety factor {d.FS:g} is already in the left-hand number where the rule applies it. 'Use' is demand over "
        "capacity (at most 1 passes). 'Worst allowed' is the use after discarding the allowed failures. "
        "N = newton, MPa = N/mm2, g = multiples of gravity.", "",
        f"Arm root demands: the largest base-case bending moment at radius {1000 * r_o:g} mm is "
        f"{case_moment[top_case]:.0f} N m ({top_case.replace('_', ' ')}). Clamp moment M = {dem['m_c'] / 1000:.0f} N m, "
        f"tube shear S = {dem['shear']:.0f} N, outer block force R_out = {dem['r_out']:.0f} N, line load w = "
        f"{dem['w']:.0f} N/mm. Gear: foot force up {gi['f_z']:.0f} N, across the leg F_t = {gi['f_t']:.0f} N, along "
        f"the leg {gi['f_a']:.0f} N; brace force {gi['brace_n']:.0f} N.", "",
        "| Check | Hand formula | Demand vs capacity | Use | Worst allowed |", "|---|---|---|---|---|",
        row("gear", "gear_stroke", "largest of v^2/(2a) for level, parachute and one-side landings", ".3f", "m"),
        row("gear", "plunger_bending", f"{d.FS:g} (F_t x (stroke + gap) / Z + F_a / A)", ".0f", "MPa"),
        row("gear", "plunger_shear", f"{d.FS:g} k F_t (stroke + gap) / overlap / A", ".1f", "MPa"),
        row("gear", "guide_bending", "as plunger bending, guide tube", ".0f", "MPa"),
        row("gear", "guide_shear", "as plunger shear over guide length below the hub", ".1f", "MPa"),
        row("gear", "brace", f"{d.FS:g} F_t L / lever arm; capacity = crushing or Euler buckling", ".0f", "N"),
        row("frame", "tube_bending", f"{d.FS:g} M / Z, Z = {z:.0f} mm3", ".0f", "MPa"),
        row("frame", "tube_shear", f"{d.FS:g} (k S / A + twist / (2 pi r^2 t)), k = {k_s:.2f}, A = {area:.0f} mm2",
            ".1f", "MPa"),
        row("frame", "clamp_slip", f"{d.FS:g} sqrt((twist/r)^2 + axial^2) vs 2 x friction x bolts x preload", ".0f", "N"),
        row("frame", "bolt_separation", "R_out / 2 vs lowest preload (no safety factor)", ".0f", "N"),
        row("frame", "bolt_strength", "(tension ratio)^2 + (shear ratio)^2", ".2f", "(ratio)"),
        row("plug", "tube_wall_hoop", f"ring bending {d.FS:g} x 6 k w r / t^2 share + preload hoop stress", ".0f", "MPa"),
        row("plug", "plug_bending", f"{d.FS:g} x 6 k w r (plug share) / t_plug^2", ".0f", "MPa"),
    ]
    if two:
        lines += [row("web", "web_shear", f"{d.FS:g} (M/s) / (2 h t_web); capacity = yield or buckling", ".1f", "MPa"),
                  row("web", "web_bearing", f"{d.FS:g} (M/s) / 4 / (bolt dia x t_web)", ".0f", "MPa")]
    lines += [
        row("plate", "plate_bearing", f"{d.FS:g} C / (bolts x dia x thickness), C = M / (h + t)", ".0f", "MPa"),
        row("plate", "plate_net_section", f"{d.FS:g} C / ((strip width - 2 holes) x thickness)", ".0f", "MPa"),
        row("plate", "plate_buckling", "same stress vs flat-strip buckling stress", ".0f", "MPa"),
        row("chute", "lug_pin_bearing", f"{d.FS:g} T / (pin x thickness), T = line tension", ".0f", "MPa"),
        row("chute", "lug_net_section", f"{d.FS:g} T / ((width - hole) x thickness)", ".0f", "MPa"),
        row("chute", "lug_tear_out", f"{d.FS:g} T / (2 x thickness x edge)", ".0f", "MPa"),
        row("chute", "lug_bolts", "(tension with prying lever)^2 + (shear)^2", ".2f", "(ratio)"),
        "",
        "Governing check in each group: " + ", ".join(f"{g}: {c} ({ut[c]['worst_allowed']:.2f})"
                                                      for g, c in governing.items()) + ".",
        "",
        f"Motor failure is the brief peak: four motors at {d.L['motor_failure_thrust_ratio']['value']:g} times hover "
        "thrust (base value, not sampled).",
        "",
        f"Parachute opening force in the base case: {float(s['parachute_opening_force_n'][0]):.0f} N, from the flight "
        "simulation, sampled over "
        f"{d.L['parachute_opening_force_n']['range'][0]:g} to {d.L['parachute_opening_force_n']['range'][1]:g} N. It "
        "does not include line snatch (the jerk when the lines pull tight); the maker's figure is still needed.", "",
        "## Resting on unconfirmed or assumed data", "",
        *[f"- Leg tube {key}: the maker lists no strength; {d.Q['tube_strength_if_missing_mpa']['axial']:g} MPa "
          f"axial and {d.Q['tube_strength_if_missing_mpa']['shear']:g} MPa shear are assumed."
          for key in (gear["guide"], gear["plunger"], gear["brace"])
          if key != d.p["arm_tube"]["option"] and key not in d.SD["leg_tubes"]],
        *[f"- Leg tube {key}: the maker lists no shear strength; {d.Q['tube_strength_if_missing_mpa']['shear']:g} MPa "
          "is assumed, and the shear checks rest on it."
          for key in dict.fromkeys((gear["guide"], gear["plunger"])) if key in d.SD["leg_tubes"]],
        f"- Plate {root['plate']}: data confirmed = {plate['confirmed']}. Arm tube: confirmed = "
        f"{d.p['arm_tube']['confirmed']}. Battery pack size: confirmed = {d.p['battery_pack']['confirmed']}.",
        f"- The battery packs are assumed to lie side by side; their outer corner is then {1000 * d.pack_corner_m:.0f} mm "
        "from the centre.",
        f"- The plate outline reaches at least {1000 * NODE_EDGE_M:g} mm beyond the guide tube at each leg; the "
        "leg-to-plate joint itself is not drawn or sized.", "",
        "## For comparison", "",
        f"- Steel coil springs instead of honeycomb: about {data['comparison']['spring_mass_kg']:.1f} kg of spring alone.",
    ]
    stress = data["comparison"]["no_web_plate_stress_mpa"]
    if stress is not None:
        lines.append(f"- Without webs the {root['plate_mm']:g} mm plates would have to carry the block forces in "
                     f"bending: {stress:.0f} MPa before any safety factor, against a material strength of "
                     f"{d.mat[plate['material']]['strengths_mpa'].get('axial_compressive', d.al['strengths_mpa']['yield']):g} MPa. "
                     "That is why the webs are there.")
    lines += [
        f"- Twelve bought 40 mm tube clamps would weigh {data['comparison']['bought_clamps_kg']:.2f} kg; they have no "
        "rated load, so they remain a candidate to test.", "",
        "## Not checked", "", *[f"- {t}" for t in data["not_checked"]], "",
    ]
    return "\n".join(lines)


def figure(d, data, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Rectangle

    matplotlib.rcParams.update({"svg.hashsalt": "rev5-structure", "font.size": 10})
    run0 = data["runs"][0]
    root = run0["root"]
    fig = plt.figure(figsize=(12, 11))
    grid = fig.add_gridspec(2, 2, height_ratios=[1.15, 1], width_ratios=[1.35, 1], hspace=0.28, wspace=0.12)

    ax = fig.add_subplot(grid[0, :])
    names = [r["name"].replace("_", "\n") for r in data["runs"]]
    bottom, spare = np.zeros(len(names)), np.zeros(len(names))
    colours = plt.cm.tab10(np.arange(len(MASS_PARTS)))
    for part, colour in zip(MASS_PARTS, colours):
        values = np.array([r["mass_kg"][part] for r in data["runs"]])
        pos, neg = np.maximum(values, 0), np.minimum(values, 0)
        ax.bar(names, pos, bottom=bottom, color=colour, label=part.replace("_", " "), width=0.6)
        ax.bar(names, neg, bottom=spare, color=colour, width=0.6)
        bottom += pos
        spare += neg
    for i, r in enumerate(data["runs"]):
        ax.text(i, bottom[i] + 0.08, f"net {r['mass_kg']['total']:.2f} kg", ha="center", va="bottom")
    ax.axhline(run0["budget_kg"], color="black", linestyle="--", label=f"budget {run0['budget_kg']:.2f} kg")
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_ylim(min(spare.min() - 0.2, -0.3), bottom.max() * 1.15)
    ax.set_ylabel("structure mass, kg")
    ax.set_title("Structure mass by run (parts below zero are tube length saved)")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False)

    def dim(ax, p, q, text, offset=(0, 0), **kw):
        ax.annotate("", xy=p, xytext=q, arrowprops={"arrowstyle": "<->", "linewidth": 0.8})
        ax.text((p[0] + q[0]) / 2 + offset[0], (p[1] + q[1]) / 2 + offset[1], text, **kw)

    outer, inner, _, _ = tube_wall(d)
    plate = d.SD["plates"][root["plate"]]
    t_pl, t_p, t_w, h = root["plate_mm"], root["plug_mm"], root["web_mm"], d.h_b
    dia, hole, c_b, w_b = clamp_sizes(d, root["bolt"])
    w_p = plate_strip_mm(d, plate, root["bolt"])[4]
    half = h / 2

    # side view along the arm
    a = fig.add_subplot(grid[1, 0])
    r_i, r_o = 1000 * root["inner_radius_m"], 1000 * root["outer_radius_m"]
    b = root["station_width_mm"] or (r_o - r_i)
    end = r_o + 35
    a.add_patch(Rectangle((r_i, -outer / 2), end - r_i, outer, fill=False, edgecolor="black"))
    for y in (half, -half - t_pl):
        a.add_patch(Rectangle((r_i - 8, y), r_o - r_i + 16, t_pl, color="dimgray"))
    blocks = [r_i, r_o - b] if root["station_width_mm"] else [r_i]
    for x in blocks:
        a.add_patch(Rectangle((x, -half), b, h, facecolor="lightsteelblue", edgecolor="black", alpha=0.8))
    if t_w:
        a.add_patch(Rectangle((r_i, -half), r_o - r_i, h, fill=False, edgecolor="tab:blue", linestyle="--"))
    a.text((r_i + r_o) / 2, 0, f"web {t_w:g} mm\n(dashed)" if t_w else "one block", ha="center", va="center")
    a.text(end + 3, 0, "to motor", va="center")
    top = half + t_pl
    for x in (r_i, r_o):
        a.plot([x, x], [-top - 34, -top - 2], color="gray", linewidth=0.5)
    dim(a, (r_i, -top - 28), (r_o, -top - 28), f"clamp length {r_o - r_i:g} mm", (0, -3), ha="center", va="top")
    if root["station_width_mm"]:
        dim(a, (r_i + b / 2, top + 10), (r_o - b / 2, top + 10), f"s = {root['station_spacing_mm']:g} mm", (0, 3),
            ha="center", va="bottom")
        dim(a, (r_o - b, -top - 9), (r_o, -top - 9), "")
        a.text(r_o - b - 3, -top - 9, f"b = {b:g}", ha="right", va="center")
    a.text(r_i, top + 30, f"inner radius {r_i:g} mm", ha="left")
    a.text(r_o, top + 30, f"outer radius {r_o:g} mm", ha="right")
    a.set_xlim(r_i - 15, end + 40)
    a.set_ylim(-top - 48, top + 42)
    a.set_aspect("equal")
    a.axis("off")
    a.set_title("Clamp, side view of one arm")

    # cross-section looking along the arm
    c = fig.add_subplot(grid[1, 1])
    for y in (half, -half - t_pl):
        c.add_patch(Rectangle((-w_p / 2, y), w_p, t_pl, color="dimgray"))
    c.add_patch(Rectangle((-w_b / 2, -half), w_b, h, facecolor="lightsteelblue", edgecolor="black"))
    c.add_patch(Circle((0, 0), outer / 2, facecolor="#333333"))
    c.add_patch(Circle((0, 0), inner / 2, facecolor="silver"))
    c.add_patch(Circle((0, 0), inner / 2 - t_p, facecolor="white"))
    for x in (-c_b, c_b):
        c.add_patch(Rectangle((x - dia / 2, -half - t_pl - 3), dia, h + 2 * t_pl + 6, color="tab:red"))
    c.text(0, 0, f"tube {outer:g}/{inner:g}\nplug {t_p:g}", ha="center", va="center")
    dim(c, (-w_p / 2, top + 9), (w_p / 2, top + 9), f"plate width {w_p:.1f} mm", (0, 2), ha="center", va="bottom")
    dim(c, (-c_b, -top - 9), (c_b, -top - 9), f"bolts {2 * c_b:.1f} mm apart", (0, -2), ha="center", va="top")
    dim(c, (w_p / 2 + 6, -half), (w_p / 2 + 6, half), f"h = {h:g}", (2, 0), ha="left", va="center")
    c.text(0, -top - 24, f"plates {t_pl:g} mm, block width {w_b:.1f} mm, {root['bolt'].upper()} bolts",
           ha="center", va="top")
    c.set_xlim(-w_p / 2 - 8, w_p / 2 + 30)
    c.set_ylim(-top - 40, top + 24)
    c.set_aspect("equal")
    c.axis("off")
    c.set_title("Section through a block")

    fig.savefig(OUT / "structure.svg", metadata={"Date": None}, bbox_inches="tight")
    if png:
        fig.savefig(png, dpi=110, bbox_inches="tight")
    plt.close(fig)


def self_test():
    d = Data()
    # Tube shear for 334 N m reacted by a couple 90 mm apart is about 41 MPa.
    area, _, k_s, _ = tube_section(d.p["arm_tube"])
    assert 40 < k_s * 334e3 / 90 / area < 42
    # Vertical leg at the node, foot 0.3 m below it, brace to the centreline from 0.2 m down:
    # the brace runs at 45 degrees, its lever arm is 0.2 sin 45 = 0.1414 m, force = 100 * 0.3 / 0.1414.
    force, length = brace_force_n(100.0, 0.2, 0.2, 0.0, 0.3)
    assert math.isclose(force, 212.132, abs_tol=1e-3) and math.isclose(length, math.hypot(0.2, 0.2))
    # Star area against a rasterised drawing of six strips.
    w, r_e, n = 0.1, 0.25, 1500
    axis = (np.arange(n) + 0.5) / n * 0.6 - 0.3
    x, y = np.meshgrid(axis, axis)
    inside = np.zeros_like(x, bool)
    for a in range(6):
        c, s = math.cos(math.radians(60 * a)), math.sin(math.radians(60 * a))
        u, v = c * x + s * y, -s * x + c * y
        inside |= (u >= 0) & (u <= r_e) & (np.abs(v) <= w / 2)
    drawn = inside.sum() * (0.6 / n) ** 2
    assert abs(drawn / star_area(w, r_e) - 1) < 0.005, (drawn, star_area(w, r_e))
    first = d.L[LOAD_ORDER[0]]["range"]
    assert draw_samples(d)[ORDER[0]][1] == first[0] + random.Random(d.Q["seed"]).random() * (first[1] - first[0])
    # Web panel half as long as it is high: k = 4 + 5.34 x 2^2 = 25.36; square panel: 5.34 + 4 = 9.34.
    plate_k = math.pi ** 2 * d.al["modulus_mpa"] / (12 * (1 - POISSON_AL ** 2)) * (0.1 / d.h_b) ** 2
    assert math.isclose(web_capacity(d, d.h_b / 2, 0.1), 25.36 * plate_k)
    assert math.isclose(web_capacity(d, d.h_b, 0.1), 9.34 * plate_k)
    # Failure peak: four motors at k W / 6 lift the whole mass, so the tip at 90 takes k W / 6 x (1 - 4 m / M).
    s = draw_samples(d, "*")
    cases = flight_cases(d, s)
    peak_n = d.L["motor_failure_thrust_ratio"]["value"] * d.W / 6
    assert math.isclose(cases["motor_failure"][0][1, 0, 2], peak_n * (1 - 4 * d.m / d.M))
    # Parachute: the tip takes the motor's share of the opening force, downward.
    force = d.L["parachute_opening_force_n"]["value"]
    assert math.isclose(cases["parachute_opening"][0][0, 0, 2], -d.m * force / d.M)
    # Plate outline: the leg node plus guide radius plus edge (a 200 mm guide makes this the largest radius).
    name, plate, t_pl = plate_list(d)[0]
    r_p = plate_mass_kg(d, plate, t_pl, d.Q["clamp"]["bolts"][0], 0.2, 10.0, 200.0)[1]
    g = d.Q["gear"]
    assert math.isclose(r_p, math.hypot(g["leg_node_x_m"], g["leg_node_y_m"]) + 0.1 + NODE_EDGE_M)
    crosscheck(d)
    print("self-test passed")


def main(png=None):
    start = time.time()
    d = Data()
    check = crosscheck(d)
    for row in check:
        print(f"cross-check {row['case']:18s} {row['root_moment_nm']:8.2f} N m, loads.json {row['loads_json_nm']:8.2f}")
    hashes = {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in INPUTS}
    with Pool(5) as pool:
        runs = pool.map(run, RERUNS, chunksize=1)
    s = draw_samples(d)
    data = {"inputs": hashes,
            "samples": {"seed": d.Q["seed"], "count": d.Q["samples"], "order": ORDER,
                        "first": [s[k][1] for k in ORDER], "last": [s[k][-1] for k in ORDER]},
            "crosscheck": check, "runs": runs, "comparison": comparison(d, s, runs[0]),
            "not_checked": NOT_CHECKED}
    data = rounded(data)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "structure.json").write_text(json.dumps(data, indent=1, sort_keys=True, allow_nan=False) + "\n")
    (OUT / "structure.md").write_text(markdown(d, data))
    figure(d, data, png)
    for r in runs:
        print(f"{r['name']:22s} total {r['mass_kg']['total']:.3f} kg, budget {r['budget_kg']:.3f}, "
              f"limit {r['limit_g']:g} g, union failures {r['union_failures']}, {r['counts']}")
    print(f"run time {time.time() - start:.0f} s")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--self-test"]:
        self_test()
    elif not args or (len(args) == 2 and args[0] == "--png"):
        main(args[1] if args else None)
    else:
        sys.exit("usage: python model/structure.py [--png PATH] | --self-test")
