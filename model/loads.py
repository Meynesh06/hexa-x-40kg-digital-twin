"""Rev 5 load cases: write outputs/rev5/loads.json and loads.md.

SI units; points are given in mm in the output (at_mm). Axes: x forward, y left, z up, origin at the hub
centre in the arm plane. Every load is a LIMIT load: no safety factor is included.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

import rev5

G = rev5.G_M_S2
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "rev5"
INPUTS = ["design/options.json", "design/requirements.json", "design/parts.json", "model/rev5.py",
          "model/loads.py"]


def number(x):
    return round(float(x), 6) + 0.0  # + 0.0 turns -0.0 into 0.0


def vector(v):
    return [number(x) for x in v]


def load(what, force_n, at_m, moment_nm=(0.0, 0.0, 0.0)):
    return {"what": what, "force_n": np.array(force_n, float), "moment_nm": np.array(moment_nm, float),
            "at": np.array(at_m, float)}


def resultant(loads):
    """Total force and total moment about the origin."""
    force = sum((q["force_n"] for q in loads), np.zeros(3))
    moment = sum((q["moment_nm"] + np.cross(q["at"], q["force_n"]) for q in loads), np.zeros(3))
    return force, moment


class Frame:
    """Geometry and the mass model used for inertia loads."""

    def __init__(self, o, r, p):
        motor, tube = p["motor"], p["arm_tube"]
        self.n = motor["count"]
        assert self.n == 6, "the load cases are written for six arms"
        self.takeoff_kg = r["takeoff_mass_max_kg"]["value"]
        self.radius_m = rev5.arm_radius_m(motor["propeller_diameter_m"], self.n,
                                          rev5.assumption(o, "tip_gap_min_fraction_of_diameter"))
        self.clamp_m = rev5.assumption(o, "arm_clamp_end_radius_m")
        self.lever_m = self.radius_m - self.clamp_m
        root_m = rev5.assumption(o, "arm_root_radius_m")
        self.motor_kg = motor["mass_kg"]
        self.tube_kg = tube["mass_kg_per_m"] * (self.radius_m - root_m)
        self.centre_kg = self.takeoff_kg - self.n * (self.motor_kg + self.tube_kg)
        assert self.centre_kg > 0
        self.azimuths = [180 // self.n + 360 // self.n * i for i in range(self.n)]
        self.axes = [np.array([math.cos(math.radians(a)), math.sin(math.radians(a)), 0.0])
                     for a in self.azimuths]
        self.tips = [self.radius_m * e for e in self.axes]

        height_m = o["load_assumptions"]["other_mass_centre_height_m"]["value"]
        self.masses = [("centre mass (payload, batteries, frame)", self.centre_kg,
                        np.array([0.0, 0.0, height_m]))]
        mid, half = (self.radius_m + root_m) / 2.0, (self.radius_m - root_m) / 2.0
        for azimuth, e, tip in zip(self.azimuths, self.axes, self.tips):
            self.masses.append((f"motor unit {azimuth}", self.motor_kg, tip))
            # Two Gauss points give the exact mass, centre and inertia of a thin uniform tube.
            for k, sign in enumerate((-1.0, 1.0), 1):
                self.masses.append((f"tube {azimuth} point {k}", self.tube_kg / 2.0,
                                    (mid + sign * half / math.sqrt(3.0)) * e))
        self.centre_inertia_kg_m2 = o["load_assumptions"]["centre_inertia_kg_m2"]["value"]
        self.cg = sum(m * x for _, m, x in self.masses) / self.takeoff_kg
        self.inertia_kg_m2 = sum(m * ((d @ d) * np.eye(3) - np.outer(d, d))
                                 for _, m, x in self.masses for d in [x - self.cg])
        self.inertia_kg_m2 = self.inertia_kg_m2 + self.centre_inertia_kg_m2 * np.eye(3)

    def inertia_loads(self, applied):
        """Weight plus inertial reaction on every mass, for a rigid body starting with no rotation rate.

        Gravity cancels: on each mass it is -m (F / M + alpha x d), F the applied force total.
        """
        force, moment = resultant(applied)
        alpha = np.linalg.solve(self.inertia_kg_m2, moment - np.cross(self.cg, force))
        loads = [load(what, -m * (force / self.takeoff_kg + np.cross(alpha, x - self.cg)), x)
                 for what, m, x in self.masses]
        loads[0]["moment_nm"] = -self.centre_inertia_kg_m2 * alpha  # loads[0] is the centre mass
        return loads, force, alpha

    def arm(self, i, applied):
        e, tip = self.axes[i], self.tips[i]
        here = [q for q in applied if np.allclose(q["at"], tip)]
        inertia_n = next(q["force_n"] for q in self.inertia_loads(applied)[0] if np.allclose(q["at"], tip)
                         and q["what"].startswith("motor"))
        force = inertia_n + sum((q["force_n"] for q in here), np.zeros(3))
        moment = sum((q["moment_nm"] for q in here), np.zeros(3))
        root = moment + np.cross(self.lever_m * e, force)
        return {"azimuth_deg": self.azimuths[i], "tip_force_n": vector(force), "tip_moment_nm": vector(moment),
                "root_shear_n": number(np.linalg.norm(force - (force @ e) * e)),
                "root_moment_nm": number(np.linalg.norm(root - (root @ e) * e)),
                "root_torsion_nm": number(root @ e)}

    def case(self, name, load_case, formula, assumptions, applied, extra):
        inertia, force, alpha = self.inertia_loads(applied)
        residual_f, residual_m = resultant(applied + inertia)
        extra = dict(extra, applied_total_n=vector(force), angular_acceleration_rad_s2=vector(alpha),
                     residual_force_n=number(np.abs(residual_f).max()),
                     residual_moment_nm=number(np.abs(residual_m).max()))

        def out(q):
            return {"what": q["what"], "force_n": vector(q["force_n"]), "moment_nm": vector(q["moment_nm"]),
                    "at_mm": vector(1000.0 * q["at"])}

        return {"name": name, "load_case": load_case, "formula": formula,
                "assumptions": assumptions + ["other_mass_centre_height_m"],
                "applied": [out(q) for q in applied], "inertia": [out(q) for q in inertia],
                "arms": [self.arm(i, applied) for i in range(self.n)], "extra": extra}


def build_cases(o, r, p):
    f = Frame(o, r, p)
    L = {k: v["value"] for k, v in o["load_assumptions"].items() if k != "_about"}
    motor = p["motor"]
    table = {"voltage_v": motor["bench_voltage_v"], "rows": motor["bench_table"]["rows"]}
    weight_n = f.takeoff_kg * G
    hover_n = weight_n / f.n
    airs = rev5.approved_air(r)
    up = np.array([0.0, 0.0, 1.0])

    def rotors(thrusts_n):
        return [load(f"rotor thrust {a}", t * up, tip)
                for a, t, tip in zip(f.azimuths, thrusts_n, f.tips) if t]

    cases = [
        f.case("hover", "hover", "T = M g / 6 on each rotor", [], rotors([hover_n] * 6),
               {"thrust_per_rotor_n": number(hover_n)}),
        f.case("gust", "gust", "T = k M g / 6 on each rotor, k = gust thrust ratio", ["gust_thrust_ratio"],
               rotors([L["gust_thrust_ratio"] * hover_n] * 6),
               {"thrust_per_rotor_n": number(L["gust_thrust_ratio"] * hover_n)}),
    ]

    cold = (0.0, r["temperature_min_c"]["value"])
    ratio = rev5.density_ratio(motor, cold)
    max_g = table["rows"][-1][2]
    full_n = max_g / 1000.0 * G * ratio
    cases.append(f.case(
        "full_thrust", "gust", "T = largest table thrust x air density / bench density, on each rotor", [],
        rotors([full_n] * 6),
        {"thrust_per_rotor_n": number(full_n), "table_max_thrust_g": max_g, "density_ratio": number(ratio),
         "temperature_c": cold[1]}))

    # Yaw and pitch: rotors 30, 150, 270 (spin +1) sped up, the other three slowed by the same thrust.
    k = L["gust_thrust_ratio"]

    def rotor_state(thrust_n):
        """Largest torque (Nm) and speed (rad/s) over the approved air at this real thrust."""
        torques, speeds = [], []
        for air in airs:
            d = rev5.density_ratio(motor, air)
            bench_g = thrust_n / G * 1000.0 / d
            torque, rpm = rev5.table_value(table, bench_g, 3, 1.0), rev5.rpm(table, bench_g)
            assert torque is not None and rpm is not None, "thrust is beyond the maker's table"
            torques.append(torque * d)
            speeds.append(rpm * 2.0 * math.pi / 60.0)
        return max(torques), max(speeds)

    applied, extra = [], {}
    for name, factor, spin, first in (("fast", k, 1.0, 0), ("slow", 2.0 - k, -1.0, 1)):
        thrust_n = factor * hover_n
        torque_nm, speed_rad_s = rotor_state(thrust_n)
        gyro_nm = L["rotor_inertia_kg_m2"] * speed_rad_s * L["pitch_rate_rad_s"]
        for i in range(first, 6, 2):
            # Both are reactions on the airframe: torque against the spin, gyroscopic about x for a pitch rate.
            applied.append(load(f"rotor thrust, torque and gyroscopic moment {f.azimuths[i]}", thrust_n * up,
                                f.tips[i], (-spin * gyro_nm, 0.0, -spin * torque_nm)))
        extra.update({f"{name}_thrust_n": number(thrust_n), f"{name}_torque_nm": number(torque_nm),
                      f"{name}_speed_rad_s": number(speed_rad_s), f"{name}_gyroscopic_nm": number(gyro_nm)})
    cases.append(f.case(
        "yaw_and_pitch", "gust",
        "arms 30/150/270: T = k M g / 6; arms 90/210/330: T = (2 - k) M g / 6; "
        "torque Q about z against spin; gyroscopic moment I Omega q about x",
        ["gust_thrust_ratio", "rotor_inertia_kg_m2", "pitch_rate_rad_s", "centre_inertia_kg_m2"],
        applied, extra))

    # Failed motor at 30 degrees; by symmetry every failed motor gives the same loads on a turned frame.
    cases.append(f.case(
        "motor_failure", "motor_failure", "T = M g / 4 on four rotors; failed (30) and opposite (210) zero",
        [], rotors([0 if a in (30, 210) else weight_n / 4.0 for a in f.azimuths]),
        {"thrust_per_rotor_n": number(weight_n / 4.0), "failed_azimuth_deg": 30}))
    peak_n = L["motor_failure_thrust_ratio"] * hover_n
    cases.append(f.case(
        "motor_failure_peak", "motor_failure",
        "T = peak thrust ratio x M g / 6 on four rotors; failed (30) and opposite (210) zero; "
        "the drone accelerates upward",
        ["motor_failure_thrust_ratio"], rotors([0 if a in (30, 210) else peak_n for a in f.azimuths]),
        {"thrust_per_rotor_n": number(peak_n), "failed_azimuth_deg": 30}))

    speed, stroke, eta = L["landing_speed_m_s"], L["landing_stroke_m"], L["absorber_efficiency"]
    decel = speed ** 2 / (2.0 * stroke * eta)
    total_n = f.takeoff_kg * (G + decel)
    names = ["landing_speed_m_s", "landing_stroke_m", "absorber_efficiency"]

    foot_x, foot_y, foot_z = L["foot_half_length_m"], L["foot_half_width_m"], -L["leg_height_m"]
    foot_names = ["foot_half_length_m", "foot_half_width_m", "leg_height_m"]

    def feet(sides, vertical_n, side_n=0.0):
        """sides: (+1 left or -1 right, share of the vertical force, share of the side force)."""
        return [load(f"landing foot x={x * foot_x:+.2f} y={y * foot_y:+.2f}",
                     (0.0, side_n * side_share / 2.0, vertical_n * share / 2.0), (x * foot_x, y * foot_y, foot_z))
                for y, share, side_share in sides if share or side_share for x in (1, -1)]

    four = ((1, 0.5, 0.5), (-1, 0.5, 0.5))

    cases.append(f.case(
        "hard_landing_level", "hard_landing", "F = M (g + v^2 / (2 s eta)), shared by four feet; rotors off",
        names + foot_names, feet(four, total_n),
        {"deceleration_m_s2": number(decel), "total_force_n": number(total_n),
         "force_per_foot_n": number(total_n / 4.0)}))
    side_n = L["landing_side_load_fraction"] * total_n
    s = L["landing_one_side_share"]
    cases.append(f.case(
        "hard_landing_one_side", "hard_landing",
        "share s of the same F on the two left feet, 1 - s on the two right feet, plus side fraction x F toward "
        "the left (+y) at the left feet; rotors off",
        names + ["landing_side_load_fraction", "centre_inertia_kg_m2", "landing_one_side_share"] + foot_names,
        feet(((1, s, 1.0), (-1, 1.0 - s, 0.0)), total_n, side_n),
        {"total_force_n": number(total_n), "side_force_n": number(side_n),
         "force_per_foot_n": number(s * total_n / 2.0),
         "roll_inertia_kg_m2": number(f.inertia_kg_m2[0, 0]),
         "roll_moment_about_mass_centre_nm": number((2.0 * s - 1.0) * total_n * foot_y
                                                    + side_n * (f.cg[2] - foot_z))}))

    open_n = L["parachute_opening_force_n"]
    cases.append(f.case(
        "parachute_opening", "parachute_opening", "F = opening force from the flight simulation, upward at the centre",
        ["parachute_opening_force_n"], [load("parachute riser", open_n * up, (0.0, 0.0, 0.0))],
        {"force_n": number(open_n), "load_factor_g": number(open_n / weight_n)}))

    n_g = L["parachute_deceleration_limit_g"]
    by_air = {}
    for altitude_m, temperature_c in airs:
        rho = rev5.density_kg_m3(altitude_m, temperature_c)
        v = L["parachute_rated_speed_m_s"] * math.sqrt(
            f.takeoff_kg / L["parachute_rated_mass_kg"] * 1.225 / rho)
        air = f"{altitude_m:g}m_{temperature_c:g}C"
        by_air.update({f"density_{air}_kg_m3": number(rho), f"speed_{air}_m_s": number(v),
                       f"stroke_{air}_m": number(v ** 2 / (2.0 * n_g * G * eta))})
    cases.append(f.case(
        "parachute_landing", "hard_landing",
        "v = rated speed x sqrt(M / rated mass x 1.225 / rho); stroke = v^2 / (2 n g eta); "
        "F = (n + 1) M g on four feet",
        ["parachute_rated_speed_m_s", "parachute_rated_mass_kg", "parachute_deceleration_limit_g",
         "absorber_efficiency"] + foot_names, feet(four, (n_g + 1.0) * weight_n),
        {"total_force_n": number((n_g + 1.0) * weight_n),
         "force_per_foot_n": number((n_g + 1.0) * weight_n / 4.0),
         **by_air}))

    factor = L["handling_lift_factor"]
    held = [load(f"hand lifting tip {a}", factor * weight_n / 2.0 * up, f.tips[f.azimuths.index(a)])
            for a in (90, 270)]
    cases.append(f.case(
        "handling_two_tips", "handling", "F = lift factor x M g / 2 at each of the tips at 90 and 270",
        ["handling_lift_factor"], held, {"force_per_hand_n": number(factor * weight_n / 2.0)}))
    return f, cases


def tube_section(p):
    outer = p["arm_tube"]["outside_diameter_mm"] / 1000.0
    inner = p["arm_tube"]["inside_diameter_mm"] / 1000.0
    return math.pi * (outer ** 4 - inner ** 4) / 64.0 / (outer / 2.0)


def markdown(o, r, p, data, f_cg_z):
    L = o["load_assumptions"]
    geometry, cases = data["geometry"], {c["name"]: c for c in data["cases"]}
    M, lever = data["takeoff_mass_kg"], geometry["lever_m"]
    W = M * G
    tube, motor = p["arm_tube"], p["motor"]
    factor = r["strength_safety_factor"]["value"]
    z_m3 = tube_section(p)
    strength = min(tube["axial_tensile_strength_mpa"], tube["axial_compressive_strength_mpa"])

    def worst(c):
        return max(c["arms"], key=lambda a: a["root_moment_nm"])

    def v(name):
        return f"{L[name]['value']:g}"

    lines = [
        "# Rev 5 load cases (for review)",
        "",
        f"This sheet lists the loads proposed for the airframe of a {M:g} kg six-rotor drone (a hexacopter: six "
        "propellers, each with its motor, at the end of a carbon tube arm). Every value is a LIMIT load, the "
        f"largest load expected in service, before the safety factor of {factor:g}. Each case is a free body: "
        "applied loads plus weight and inertia (d'Alembert) sum to zero force and zero moment. The stresses are "
        "simple beam-theory values for the plain tube; they do not include clamps, holes, local crushing or "
        "fatigue. Many inputs still need a source (last table). Generated by `model/loads.py`; do not edit.",
        "",
        "## Geometry",
        "",
        "Axes: x forward, y left, z up, origin at the hub centre in the arm plane. Arms at 30, 90, ... 330 degrees. "
        "One arm as a cantilever, fixed where the tube leaves its clamp:",
        "",
        "```",
        "  hub centre      clamp end (fixed)                    arm tip: motor + propeller",
        "      o----------------|====================================O   <- tip force and moment",
        f"      |<-- a = {geometry['clamp_end_radius_m']:.3f} m -->|<-------- l = {lever:.3f} m -------->|",
        f"      |<------------------- R = {geometry['arm_radius_m']:.3f} m ------------------->|",
        "```",
        "",
        f"R keeps the required gap between neighbouring {motor['propeller_diameter_m']:g} m propellers. "
        f"Tube {tube['outside_diameter_mm']:g} x {tube['inside_diameter_mm']:g} mm, section modulus "
        f"Z = {z_m3 * 1e9:.0f} mm3. Motor unit {motor['mass_kg']:g} kg at each tip. Root values are at the clamp "
        "end, from the tip load only; the tube's own weight and inertia are left out of them.",
        "",
        "## Summary (limit loads, worst arm)",
        "",
        "Shear is the force across the arm; moment is bending about both axes combined; twist is about the tube "
        "axis. Tip force is on the arm with the largest moment. Stress = moment / Z. The maker's strength is the "
        f"lower of tension {tube['axial_tensile_strength_mpa']:g} and compression "
        f"{tube['axial_compressive_strength_mpa']:g} MPa (not guaranteed by the maker).",
        "",
        "| Case | Tip force N | Root shear N | Root moment Nm | Twist Nm | Stress MPa | Stress x "
        f"{factor:g} MPa | Maker strength MPa |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in data["cases"]:
        moment = max(a["root_moment_nm"] for a in c["arms"])
        stress = moment / z_m3 / 1e6
        lines.append(
            f"| {c['name']} | {np.linalg.norm(worst(c)['tip_force_n']):.1f} | "
            f"{max(a['root_shear_n'] for a in c['arms']):.1f} | {moment:.1f} | "
            f"{max(abs(a['root_torsion_nm']) for a in c['arms']):.1f} | {stress:.1f} | {factor * stress:.1f} | "
            f"{strength:g} |")

    m = motor["mass_kg"]
    e = {name: c["extra"] for name, c in cases.items()}

    def block(name, title, body, formula_lines):
        a = worst(cases[name])
        lines.extend(["", f"### {title}", "", body, ""])
        lines.extend(f"- {x}" for x in formula_lines)
        lines.append(f"- Result, arm {a['azimuth_deg']}: tip force {np.linalg.norm(a['tip_force_n']):.1f} N, "
                     f"shear {a['root_shear_n']:.1f} N, moment {a['root_moment_nm']:.1f} Nm, "
                     f"twist {a['root_torsion_nm']:.1f} Nm.")

    lines.extend(["", "## Cases"])
    t = e["hover"]["thrust_per_rotor_n"]
    block("hover", "1. hover", "Six equal thrusts up, weight down, no acceleration.",
          [f"T = M g / 6 = {M:g} x {G:.3f} / 6 = {t:.1f} N",
           f"Tip = T - m g = {t:.1f} - {m:g} x {G:.3f} = {t - m * G:.1f} N up; moment = tip x {lever:.3f} m"])
    k = L["gust_thrust_ratio"]["value"]
    t = e["gust"]["thrust_per_rotor_n"]
    block("gust", "2. gust", "All six thrusts raised by the gust ratio k; the drone accelerates upward.",
          [f"T = k M g / 6 = {k:g} x {W:.1f} / 6 = {t:.1f} N",
           f"Tip = k (M g / 6 - m g) = {k:g} x ({W / 6:.1f} - {m * G:.1f}) = {k * (W / 6 - m * G):.1f} N up"])
    x = e["full_thrust"]
    t = x["thrust_per_rotor_n"]
    block("full_thrust", "3. full_thrust",
          "All six at the most the maker measured, in the coldest (densest) air at sea level.",
          [f"T = {x['table_max_thrust_g']} g x {G:.3f} / 1000 x {x['density_ratio']:.4f} (density, "
           f"{x['temperature_c']:g} C) = {t:.1f} N",
           f"Tip = T - m T / (M / 6) = {t:.1f} x (1 - {m:g} x 6 / {M:g}) = {t * (1 - 6 * m / M):.1f} N up"])
    x = e["yaw_and_pitch"]
    block("yaw_and_pitch", "4. yaw_and_pitch",
          "Turning about the vertical axis while pitching. Arms 30/150/270 spin one way and speed up; the other "
          "three slow down. Each motor pushes its torque (reaction to driving the propeller, bends the arm "
          "sideways) and a gyroscopic moment (resistance of a spinning rotor to being tilted, partly twists the "
          "arm) into the tip. Total lift equals weight. Angular acceleration balances the net moment, resisted by "
          f"motors, tubes and {v('centre_inertia_kg_m2')} kg m2 of rotational inertia for the centre mass. Torque "
          "and speed are the highest over the approved air.",
          [f"Fast: T = {k:g} x {W / 6:.1f} = {x['fast_thrust_n']:.1f} N, Q = {x['fast_torque_nm']:.2f} Nm, "
           f"Omega = {x['fast_speed_rad_s']:.0f} rad/s",
           f"Slow: T = {2 - k:g} x {W / 6:.1f} = {x['slow_thrust_n']:.1f} N, Q = {x['slow_torque_nm']:.2f} Nm, "
           f"Omega = {x['slow_speed_rad_s']:.0f} rad/s",
           f"Largest on any arm: shear {max(a['root_shear_n'] for a in cases['yaw_and_pitch']['arms']):.1f} N, "
           f"twist {max(abs(a['root_torsion_nm']) for a in cases['yaw_and_pitch']['arms']):.1f} Nm (the result "
           "line below is the arm with the largest bending moment)",
           f"Gyroscopic (fast) = I Omega q = {v('rotor_inertia_kg_m2')} x {x['fast_speed_rad_s']:.0f} x "
           f"{v('pitch_rate_rad_s')} = {x['fast_gyroscopic_nm']:.1f} Nm"])
    t = e["motor_failure"]["thrust_per_rotor_n"]
    block("motor_failure", "5. motor_failure",
          "Motor 30 fails; the opposite motor 210 is stopped to keep balance; four carry the weight. By symmetry "
          "any failed motor gives the same loads.",
          [f"T = M g / 4 = {W:.1f} / 4 = {t:.1f} N; tip = {t:.1f} - {m * G:.1f} = {t - m * G:.1f} N up",
           f"Stopped arms carry their tip weight only, {m * G:.1f} N down"])
    x = e["motor_failure_peak"]
    t = x["thrust_per_rotor_n"]
    ratio = L["motor_failure_thrust_ratio"]["value"]
    block("motor_failure_peak", "6. motor_failure_peak",
          "The brief peak just after the failure, while the flight controller recovers: the four working motors "
          "push harder than needed to hover, and the drone accelerates upward. The ratio comes from trial flight "
          "simulations (source in design/options.json).",
          [f"T = ratio x M g / 6 = {ratio:g} x {W:.1f} / 6 = {t:.1f} N",
           f"Upward load factor = 4 T / (M g) = {4 * t / W:.2f}; tip = T - m x 4 T / M = {t:.1f} - "
           f"{m * 4 * t / M:.1f} = {t - m * 4 * t / M:.1f} N up",
           f"Stopped arms carry their tip inertia, {m * 4 * t / M:.1f} N down"])
    x = e["hard_landing_level"]
    block("hard_landing_level", "7. hard_landing_level",
          "Four feet push up together, rotors off. Arms bend downward under the inertia of the motors. The "
          "touchdown speed comes from manned-helicopter rules (source in design/options.json).",
          [f"a = v^2 / (2 s eta) = {v('landing_speed_m_s')}^2 / (2 x {v('landing_stroke_m')} x "
           f"{v('absorber_efficiency')}) = {x['deceleration_m_s2']:.1f} m/s2 (v touchdown speed, s shock stroke, "
           "eta absorber efficiency)",
           f"F = M (g + a) = {M:g} x ({G:.3f} + {x['deceleration_m_s2']:.1f}) = {x['total_force_n']:.0f} N, "
           f"{x['force_per_foot_n']:.0f} N per foot",
           f"Tip = m (g + a) = {m:g} x {G + x['deceleration_m_s2']:.1f} = "
           f"{m * (G + x['deceleration_m_s2']):.1f} N down"])
    x = e["hard_landing_one_side"]
    alpha = x["angular_acceleration_rad_s2"][0]
    share = L["landing_one_side_share"]["value"]
    y_f, z_f = L["foot_half_width_m"]["value"], -L["leg_height_m"]["value"]
    block("hard_landing_one_side", "8. hard_landing_one_side",
          f"The same vertical force with share {share:g} on the two left feet and the rest on the right, with a side "
          "force pointing outward (left). The "
          "unbalanced moment rolls the drone; only rotational inertia (resistance to being spun up) resists it. "
          "The touchdown speed and side load come from manned-helicopter rules (sources in design/options.json).",
          [f"Vertical = {x['total_force_n']:.0f} N, side = {v('landing_side_load_fraction')} x vertical = "
           f"{x['side_force_n']:.0f} N",
           f"Roll moment about the centre of mass = (2 x {share:g} - 1) x {x['total_force_n']:.0f} x {y_f:g} + "
           f"{x['side_force_n']:.0f} x {f_cg_z - z_f:.3f} = {x['roll_moment_about_mass_centre_nm']:.0f} Nm",
           f"Roll acceleration = moment / {x['roll_inertia_kg_m2']:.2f} kg m2 = "
           f"{alpha:.0f} rad/s2. The inertia is motors and tubes plus {v('centre_inertia_kg_m2')} kg m2 for "
           "the centre mass (payload, batteries, frame)"])
    x = e["parachute_opening"]
    block("parachute_opening", "9. parachute_opening",
          f"The parachute line pulls up at the centre; all mass resists. The whole {x['force_n'] / 1000:.1f} kN "
          "passes through the hub and parachute attachment, which the hub design must carry. It is not checked "
          "here.",
          [f"F = {x['force_n']:.0f} N = {x['load_factor_g']:.1f} g. This is taken from the openings simulated by "
           "model/flight_sim.py and rounded up (source in design/options.json). LINE SNATCH, the jerk when the "
           "lines pull tight, IS NOT INCLUDED: the maker's opening force figure is still needed",
           f"Tip = m F / M = {m:g} x {x['force_n']:.0f} / {M:g} = {m * x['force_n'] / M:.1f} N down"])
    x = e["parachute_landing"]
    n_g = L["parachute_deceleration_limit_g"]["value"]
    block("parachute_landing", "10. parachute_landing",
          "Touchdown under the parachute on four feet. n is the net upward deceleration, so the feet also carry "
          "the weight. Any lift still in the parachute is ignored, which is cautious. Speed and stroke depend on "
          "the air (table below).",
          [f"F = (n + 1) M g = {n_g + 1:g} x {W:.1f} = {x['total_force_n']:.0f} N, {x['force_per_foot_n']:.0f} N per foot",
           f"Tip = (n + 1) m g = {n_g + 1:g} x {m:g} x {G:.3f} = {(n_g + 1) * m * G:.1f} N down"])
    block("handling_two_tips", "11. handling_two_tips",
          "Lifted by hand at the two side arm tips (90 and 270), with a jerk.",
          [f"Each hand = factor x M g / 2 = {v('handling_lift_factor')} x {W:.1f} / 2 = "
           f"{e['handling_two_tips']['force_per_hand_n']:.0f} N",
           f"Tip = hand - factor x m g = {e['handling_two_tips']['force_per_hand_n']:.1f} - "
           f"{L['handling_lift_factor']['value'] * m * G:.1f} = "
           f"{e['handling_two_tips']['force_per_hand_n'] - L['handling_lift_factor']['value'] * m * G:.1f} N up"])

    lines.extend(["", "## Parachute landing stroke needed", "",
                  f"v = {v('parachute_rated_speed_m_s')} x sqrt({M:g} / {v('parachute_rated_mass_kg')} x 1.225 / "
                  f"rho) m/s; stroke = v^2 / (2 x {n_g:g} x g x {v('absorber_efficiency')}). The hard-landing cases "
                  f"assume a stroke of {v('landing_stroke_m')} m. Drift speed from wind is not included.", "",
                  "| Altitude m | Temperature C | Air density kg/m3 | Sink speed m/s | Stroke needed m |",
                  "|---|---|---|---|---|"])
    for altitude_m, temperature_c in rev5.approved_air(r):
        air = f"{altitude_m:g}m_{temperature_c:g}C"
        lines.append(f"| {altitude_m:g} | {temperature_c:g} | {x[f'density_{air}_kg_m3']:.3f} | "
                     f"{x[f'speed_{air}_m_s']:.2f} | {x[f'stroke_{air}_m']:.3f} |")

    def used(name):
        hits = [i for i, c in enumerate(data["cases"], 1) if name in c["assumptions"]]
        return "all" if len(hits) == len(data["cases"]) else ", ".join(map(str, hits))

    lines.extend(["", "## Assumptions that still need a source", "",
                  "| Assumption | Value | Cases | Where it came from |", "|---|---|---|---|"])
    lines.extend(f"| {name} | {item['value']} | {used(name)} | {item['source']} |"
                 for name, item in L.items() if name != "_about" and item["status"] != "sourced" and used(name))
    lines.extend([
        "| Yaw command: three rotors at k x hover, three at (2 - k) x hover with opposite torque | - | 4 | "
        "Needs control-system data |",
        "| Propeller torque left out except in the yaw case; thrust acts on the arm axis; spin-rate "
        "centrifugal forces left out | - | all but 4 (torque) | Simplification |",
        "| Nominal motor mass, no supplier tolerance | "
        f"{m:g} kg | all | design/parts.json |",
        "",
        "Not covered: fatigue and vibration, clamp and hub stresses, landing gear strength, side drift under the "
        "parachute, and buckling or crushing of the tube.",
        ""])
    return "\n".join(lines)


def json_text(data):
    """One load or arm per line."""
    def rows(items):
        return "[\n" + ",\n".join(json.dumps(i) for i in items) + "\n]"

    cases = []
    for c in data["cases"]:
        head = json.dumps({k: c[k] for k in ("name", "load_case", "formula", "assumptions")})[1:-1]
        body = ",\n".join(f'"{k}": {rows(c[k])}' for k in ("applied", "inertia", "arms"))
        cases.append("{%s,\n%s,\n\"extra\": %s}" % (head, body, json.dumps(c["extra"])))
    head = json.dumps({k: data[k] for k in ("inputs", "takeoff_mass_kg", "geometry")}, indent=1)[1:-2]
    return "{%s,\n\"cases\": [\n%s\n]}\n" % (head, ",\n".join(cases))


def self_test():
    """Round made-up numbers, worked by hand. Massless tubes, so only the motors and the centre have mass."""
    def value(x):
        return {"value": x}

    o = {"assumptions": {"tip_gap_min_fraction_of_diameter": value(0.1), "arm_root_radius_m": value(0.1),
                         "arm_clamp_end_radius_m": value(0.1)},
         "load_assumptions": {k: value(x) for k, x in {
             "gust_thrust_ratio": 1.5, "handling_lift_factor": 1.5, "pitch_rate_rad_s": 3.0,
             "rotor_inertia_kg_m2": 0.01, "landing_speed_m_s": 2.0, "landing_stroke_m": 4.0 / G,
             "absorber_efficiency": 0.5, "landing_side_load_fraction": 0.5, "parachute_rated_speed_m_s": 5.0,
             "parachute_rated_mass_kg": 60.0, "parachute_diameter_m": 2.0 / math.sqrt(math.pi),
             "parachute_drag_coefficient": 2.0, "parachute_opening_force_n": 120.0,
             "motor_failure_thrust_ratio": 2.0, "landing_one_side_share": 1.0, "foot_half_length_m": 0.16,
             "foot_half_width_m": 0.39, "leg_height_m": 0.505, "parachute_deceleration_limit_g": 5.0,
             "centre_inertia_kg_m2": 0.37, "other_mass_centre_height_m": 0.0}.items()}}
    # One air everywhere, equal to the bench air, so every density ratio is 1.
    r = {"takeoff_mass_max_kg": value(60.0), "temperature_min_c": value(15), "temperature_max_c": value(15),
         "altitude_max_m": value(0), "temperature_at_altitude_max_c": value(15),
         "hover_time_condition": value("x_0m_15C")}
    p = {"motor": {"count": 6, "propeller_diameter_m": 1.0, "mass_kg": 1.0, "bench_temperature_c": 15.0,
                   "bench_voltage_v": 54.0,
                   "bench_table": {"rows": [[50, 1, 5000, 1.0, 1000], [100, 4, 20000, 4.0, 4000]]}},
         "arm_tube": {"mass_kg_per_m": 0.0}}
    f, cases = build_cases(o, r, p)
    c = {x["name"]: x for x in cases}
    assert math.isclose(f.radius_m, 1.1) and math.isclose(f.lever_m, 1.0)

    def arm(name, azimuth):
        return next(a for a in c[name]["arms"] if a["azimuth_deg"] == azimuth)

    def near(a, b):
        assert np.allclose(a, b, rtol=0, atol=1e-5), (a, b)

    # Lever is 1 m, so root moment equals the vertical tip force where there is nothing else.
    for name, azimuth, fz in [
            ("hover", 30, 9 * G),             # 10 g thrust - 1 g
            ("gust", 30, 13.5 * G),           # 1.5 x 9 g
            ("full_thrust", 30, 18 * G),      # 20 g thrust - 1 kg x 2 g
            ("motor_failure", 90, 14 * G),    # 60 g / 4 - g
            ("motor_failure", 30, -G),
            ("motor_failure_peak", 90, (20 - 4 / 3) * G),  # 2 x 10 g thrust - 1 kg x 80 g / 60
            ("motor_failure_peak", 30, -4 / 3 * G),
            ("hard_landing_level", 30, -2 * G),       # deceleration = 4 / (2 x 4/g x 0.5) = g
            ("parachute_opening", 30, -2),                # 1 kg x 120 N / 60 kg
            ("parachute_landing", 30, -6 * G),        # (5 + 1) g on the 1 kg tip
            ("handling_two_tips", 90, 43.5 * G)]:     # 45 g hand - 1.5 g
        a = arm(name, azimuth)
        near(a["tip_force_n"], [0, 0, fz])
        near([a["root_shear_n"], a["root_moment_nm"], a["root_torsion_nm"]], [abs(fz), abs(fz), 0])
    near(c["hard_landing_level"]["extra"]["force_per_foot_n"], 30 * G)
    near(c["parachute_landing"]["extra"]["force_per_foot_n"], 90 * G)   # 6 x 60 g / 4
    near(c["parachute_landing"]["extra"]["stroke_0m_15C_m"],
         (5 * math.sqrt(1.225 / rev5.density_kg_m3(0, 15))) ** 2 / (5 * G))

    # One side: roll inertia 3 x 1.1^2 + 0.37 = 4.0; moment 120 g x 0.39 + 60 g x 0.505 = 77.1 g Nm.
    alpha = 77.1 * G / 4.0
    near(arm("hard_landing_one_side", 90)["tip_force_n"], [0, -G, -2 * G - 1.1 * alpha])
    near(c["hard_landing_one_side"]["inertia"][0]["moment_nm"], [-0.37 * alpha, 0, 0])

    # Yaw: fast 15000 g -> 3 Nm, 3000 rpm; slow 5000 g -> 1 Nm, 1000 rpm. Gyro = 0.01 x 100 pi x 3 = 3 pi.
    ax = -(3 * 3 * math.pi - 3 * math.pi) / 4.0      # net gyro over roll inertia
    az = -(3 * 3 - 3 * 1) / 7.63                     # net torque over yaw inertia 6 x 1.1^2 + 0.37
    fx, fz = -az * 1.1, 14 * G + ax * 1.1
    a = arm("yaw_and_pitch", 270)
    near(a["tip_force_n"], [fx, 0, fz])
    near([a["root_moment_nm"], a["root_torsion_nm"]], [math.hypot(-3 * math.pi - fz, -3 + fx), 0])
    near(arm("yaw_and_pitch", 30)["root_torsion_nm"], -3 * math.pi * math.cos(math.radians(30)))

    # Share 0.75: net roll moment (2 x 0.75 - 1) x 120 g x 0.39 + 60 g x 0.505 = 53.7 g Nm, over 4.0 kg m2.
    o["load_assumptions"]["landing_one_side_share"] = value(0.75)
    shared = next(x for x in build_cases(o, r, p)[1] if x["name"] == "hard_landing_one_side")
    near([q["force_n"] for q in shared["applied"]], [[0, 30 * G, 45 * G]] * 2 + [[0, 0, 15 * G]] * 2)
    near(shared["extra"]["angular_acceleration_rad_s2"], [53.7 * G / 4.0, 0, 0])
    o["load_assumptions"]["landing_one_side_share"] = value(1.0)

    for x in cases:
        assert x["extra"]["residual_force_n"] < 1e-5 and x["extra"]["residual_moment_nm"] < 1e-5, x["name"]

    # Two Gauss points reproduce a rod's second moment: (b^3 - a^3) / 3 per unit mass per length.
    p["arm_tube"]["mass_kg_per_m"] = 1.0
    f = Frame(o, r, p)
    near(f.inertia_kg_m2[2, 2], 6 * (1.1 ** 2 + (1.1 ** 3 - 0.1 ** 3) / 3) + 0.37)
    print("self-test passed")


def main():
    o, r, p = (json.loads((ROOT / f"design/{n}.json").read_text()) for n in ("options", "requirements", "parts"))
    f, cases = build_cases(o, r, p)
    data = {"inputs": {x: hashlib.sha256((ROOT / x).read_bytes()).hexdigest() for x in INPUTS},
            "takeoff_mass_kg": f.takeoff_kg,
            "geometry": {"arm_radius_m": number(f.radius_m), "clamp_end_radius_m": number(f.clamp_m),
                         "lever_m": number(f.lever_m)},
            "cases": cases}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "loads.json").write_text(json_text(data))
    (OUT / "loads.md").write_text(markdown(o, r, p, data, f.cg[2]))

    for c in cases:
        force, moment = np.zeros(3), np.zeros(3)
        for q in c["applied"] + c["inertia"]:  # from the written values
            force += q["force_n"]
            moment += np.array(q["moment_nm"]) + np.cross(np.array(q["at_mm"]) / 1000.0, q["force_n"])
        print(f"{c['name']:22} residual {np.abs(force).max():.1e} N {np.abs(moment).max():.1e} Nm")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:]:
        sys.exit("usage: python model/loads.py [--self-test]")
    else:
        main()
