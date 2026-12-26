"""Rev 5 load cases: write outputs/rev5/loads.json and loads.md.

SI units; points are given in mm in the output (at_mm). Axes: x forward, y left, z up, origin at the hub
centre in the arm plane. Every load is a LIMIT load: no safety factor is included.

Plain run: sizing loads from the mass budget, used before a CAD exists. With --cad: loads of the drawn aircraft
(measured masses at the worst-case mass, crushable legs).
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
CAD_INPUTS = ["outputs/rev5/cad.json", "outputs/rev5/mass.json", "outputs/rev5/structure.json"]
# Rearward drag at each foot as a fraction of its vertical load: 14 CFR 27.501,
# https://www.law.cornell.edu/cfr/text/14/27.501
LANDING_DRAG_FRACTION = 0.5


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

    def __init__(self, o, r, p, drawn=None):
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
        self.own = {0: self.centre_inertia_kg_m2 * np.eye(3)}  # own inertia of a mass, by its index in masses
        self.drawn = drawn
        if drawn:
            self.use_drawn(drawn)

    def use_drawn(self, drawn):
        """Replace the mass budget by the masses measured in the CAD, scaled to the worst-case mass.

        Motors and tubes keep their places; one central mass takes what is left, so that total mass, centre of mass
        and inertia equal the measured ones. mass.json gives no products of inertia, so they are zero.
        """
        mass = drawn["mass"]
        items = {i["name"]: i for i in mass["items"]}
        motor, tube = items["motor"], items["arm_tube"]
        self.takeoff_kg = mass["worst_case_kg"]
        self.scale = self.takeoff_kg / mass["total_kg"]
        self.motor_kg = motor["unit_mass_kg"] * self.scale
        self.tube_kg = tube["unit_mass_kg"] * self.scale
        self.centre_kg = self.takeoff_kg - self.n * (self.motor_kg + self.tube_kg)
        assert self.centre_kg > 0

        def at_arm(item):
            points = [np.array(x, float) / 1000.0 for x in item["positions_mm"]]
            assert len(points) == self.n
            found = [max(points, key=lambda x: x @ e / np.linalg.norm(x[:2])) for e in self.axes]
            assert all(np.linalg.norm(np.cross(x, e)[2]) < 1e-3 for x, e in zip(found, self.axes))
            return found

        self.tips = at_arm(motor)
        self.radius_m = float(np.mean([np.linalg.norm(x[:2]) for x in self.tips]))
        self.lever_m = self.radius_m - self.clamp_m
        motor_own = np.diag(motor["own_inertia_kg_m2"]) * self.scale
        half = tube["length_m"] / 2.0
        points, own = [], {}
        for azimuth, e, tip, middle in zip(self.azimuths, self.axes, self.tips, at_arm(tube)):
            own[len(points) + 1] = motor_own
            points.append((f"motor unit {azimuth}", self.motor_kg, tip))
            for k, sign in enumerate((-1.0, 1.0), 1):
                points.append((f"tube {azimuth} point {k}", self.tube_kg / 2.0,
                               middle + sign * half / math.sqrt(3.0) * e))
        self.cg = np.array(mass["centre_of_mass_mm"], float) / 1000.0
        self.inertia_kg_m2 = np.diag(mass["inertia_kg_m2"]) * self.scale
        centre = (self.takeoff_kg * self.cg - sum(m * x for _, m, x in points)) / self.centre_kg
        self.masses = [("centre mass (everything but motors and arm tubes)", self.centre_kg, centre)] + points
        rest = self.inertia_kg_m2 - sum(own.values()) - sum(
            m * ((d @ d) * np.eye(3) - np.outer(d, d)) for _, m, x in self.masses for d in [x - self.cg])
        assert np.linalg.eigvalsh(rest).min() > 0, "the central mass would need a negative inertia"
        self.centre_inertia_kg_m2 = rest
        self.own = {0: rest, **own}

    def inertia_loads(self, applied):
        """Weight plus inertial reaction on every mass, for a rigid body starting with no rotation rate.

        Gravity cancels: on each mass it is -m (F / M + alpha x d), F the applied force total.
        """
        force, moment = resultant(applied)
        alpha = np.linalg.solve(self.inertia_kg_m2, moment - np.cross(self.cg, force))
        loads = [load(what, -m * (force / self.takeoff_kg + np.cross(alpha, x - self.cg)), x)
                 for what, m, x in self.masses]
        for i, own_kg_m2 in self.own.items():
            loads[i]["moment_nm"] = -(own_kg_m2 @ alpha)
        return loads, force, alpha

    def arm(self, i, applied):
        e, tip = self.axes[i], self.tips[i]
        here = [q for q in applied if np.allclose(q["at"], tip)]
        unit = next(q for q in self.inertia_loads(applied)[0] if np.allclose(q["at"], tip)
                    and q["what"].startswith("motor"))
        force = unit["force_n"] + sum((q["force_n"] for q in here), np.zeros(3))
        moment = unit["moment_nm"] + sum((q["moment_nm"] for q in here), np.zeros(3))
        root = moment + np.cross(self.lever_m * e + np.array([0.0, 0.0, tip[2]]), force)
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
                "assumptions": assumptions + ([] if self.drawn else ["other_mass_centre_height_m"]),
                "applied": [out(q) for q in applied], "inertia": [out(q) for q in inertia],
                "arms": [self.arm(i, applied) for i in range(self.n)], "extra": extra}


def build_cases(o, r, p, drawn=None):
    f = Frame(o, r, p, drawn)
    centre_inertia = [] if drawn else ["centre_inertia_kg_m2"]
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
        ["gust_thrust_ratio", "rotor_inertia_kg_m2", "pitch_rate_rad_s"] + centre_inertia,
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
    four = ((1, 0.5, 0.5), (-1, 0.5, 0.5))
    n_g = L["parachute_deceleration_limit_g"]
    share = L["landing_one_side_share"]
    fraction = L["landing_side_load_fraction"]
    if drawn:
        gear = drawn["structure"]["runs"][0]["gear"]
        lean = math.radians(gear["leg_angle_deg"])
        strongest = o["structure_search"]["sampled"]["crush_strength_factor"]["range"][1]
        push_n = gear["crush_force_n"] * strongest  # the most one leg passes along its axis
        feet_x = [abs(q["centre_mm"][0]) for q in drawn["cad"]["parts"]
                  if q["name"].startswith("leg_") and q["name"].endswith("_foot")]
        assert len(feet_x) == 4
        foot_x = float(np.mean(feet_x))
        foot_x, foot_y, foot_z = foot_x / 1000.0, gear["foot_half_width_m"], -gear["height_m"]
        total_n = parachute_n = 4.0 * push_n / math.cos(lean)
        decel = total_n / f.takeoff_kg - G
        share = 1.0  # the two feet of one side
        side_vertical_n = 2.0 * push_n / (math.cos(lean) - fraction * math.sin(lean))
        side_n = fraction * side_vertical_n
        names = ["crush_strength_factor"]
        foot_names, chute_names = [], []
        level_formula = "F = 4 P / cos t, P = crush force x upper strength factor, t = leg angle; four feet; rotors off"
        side_formula = ("two left feet only: V = P / (cos t - f sin t) each, side force f V outward (+y); "
                        "rotors off")
        chute_formula = "F = 4 P / cos t on four feet (the crushable leg sets the force, not the sink speed)"
    else:
        foot_x, foot_y, foot_z = L["foot_half_length_m"], L["foot_half_width_m"], -L["leg_height_m"]
        decel = speed ** 2 / (2.0 * stroke * eta)
        total_n = side_vertical_n = f.takeoff_kg * (G + decel)
        parachute_n = (n_g + 1.0) * weight_n
        side_n = fraction * total_n
        names = ["landing_speed_m_s", "landing_stroke_m", "absorber_efficiency"]
        foot_names = ["foot_half_length_m", "foot_half_width_m", "leg_height_m"]
        chute_names = ["parachute_rated_speed_m_s", "parachute_rated_mass_kg", "parachute_deceleration_limit_g",
                       "absorber_efficiency"]
        level_formula = "F = M (g + v^2 / (2 s eta)), shared by four feet; rotors off"
        side_formula = ("share s of the same F on the two left feet, 1 - s on the two right feet, plus side fraction "
                        "x F toward the left (+y) at the left feet; rotors off")
        chute_formula = "v = rated speed x sqrt(M / rated mass x 1.225 / rho); stroke = v^2 / (2 n g eta); " \
                        "F = (n + 1) M g on four feet"

    def feet(sides, vertical_n, side_n=0.0, drag_n=0.0):
        """sides: (+1 left or -1 right, share of the vertical force, share of the side force). Drag acts rearward."""
        return [load(f"landing foot x={x * foot_x:+.2f} y={y * foot_y:+.2f}",
                     (-drag_n / 4.0 if drag_n else 0.0, side_n * side_share / 2.0, vertical_n * share / 2.0),
                     (x * foot_x, y * foot_y, foot_z))
                for y, share, side_share in sides if share or side_share for x in (1, -1)]

    cases.append(f.case(
        "hard_landing_level", "hard_landing", level_formula,
        names + foot_names, feet(four, total_n),
        {"deceleration_m_s2": number(decel), "total_force_n": number(total_n),
         "force_per_foot_n": number(total_n / 4.0)}))
    applied = feet(((1, share, 1.0), (-1, 1.0 - share, 0.0)), side_vertical_n, side_n)
    if drawn:
        force, moment = resultant(applied)
        roll_nm = (moment - np.cross(f.cg, force))[0]
    else:
        roll_nm = (2.0 * share - 1.0) * total_n * foot_y + side_n * (f.cg[2] - foot_z)
    cases.append(f.case(
        "hard_landing_one_side", "hard_landing", side_formula,
        names + ["landing_side_load_fraction"] + centre_inertia + ([] if drawn else ["landing_one_side_share"])
        + foot_names, applied,
        {"total_force_n": number(side_vertical_n), "side_force_n": number(side_n),
         "force_per_foot_n": number(share * side_vertical_n / 2.0),
         "roll_inertia_kg_m2": number(f.inertia_kg_m2[0, 0]),
         "roll_moment_about_mass_centre_nm": number(roll_nm)}))
    if drawn:
        drag_n = LANDING_DRAG_FRACTION * total_n
        applied = feet(four, total_n, drag_n=drag_n)
        force, moment = resultant(applied)
        cases.append(f.case(
            "hard_landing_forward", "hard_landing",
            "vertical as hard_landing_level on four feet, plus rearward drag 0.5 x vertical at each foot; "
            "the aircraft pitches as a free body (14 CFR 27.501)",
            names, applied,
            {"total_force_n": number(total_n), "drag_force_n": number(drag_n),
             "force_per_foot_n": number(total_n / 4.0), "drag_per_foot_n": number(drag_n / 4.0),
             "pitch_inertia_kg_m2": number(f.inertia_kg_m2[1, 1]),
             "pitch_moment_about_mass_centre_nm": number((moment - np.cross(f.cg, force))[1])}))

    open_n = L["parachute_opening_force_n"]
    lines_extra, lugs = {}, [load("parachute riser", open_n * up, (0.0, 0.0, 0.0))]
    if drawn:
        width_mm = drawn["structure"]["runs"][0]["chute"]["lug_width_mm"]
        eyes = [np.array([q["centre_mm"][0], q["centre_mm"][1], q["box_mm"][1][2] - width_mm / 2.0]) / 1000.0
                for q in drawn["cad"]["parts"] if q["role"] == "parachute_lug"]
        assert len(eyes) == 3
        riser = np.array(drawn["cad"]["lines"]["riser_mm"], float) / 1000.0
        pulls = np.column_stack([(riser - e) / np.linalg.norm(riser - e) for e in eyes])
        tensions_n = np.linalg.solve(pulls, open_n * up)  # three lines through one point carry any force there
        assert tensions_n.min() > 0, "a parachute line would have to push"
        lugs = [load(f"parachute lug {i + 1}", t * pulls[:, i], e)
                for i, (t, e) in enumerate(zip(tensions_n, eyes))]
        lines_extra = {f"lug_{i + 1}_tension_n": number(t) for i, t in enumerate(tensions_n)}
    cases.append(f.case(
        "parachute_opening", "parachute_opening",
        "F = opening force from the flight simulation, " + (
            "upward at the riser point, shared by the three lug lines" if drawn else "upward at the centre"),
        ["parachute_opening_force_n"], lugs,
        {"force_n": number(open_n), "load_factor_g": number(open_n / weight_n), **lines_extra}))

    by_air = {}
    for altitude_m, temperature_c in airs:
        rho = rev5.density_kg_m3(altitude_m, temperature_c)
        v = L["parachute_rated_speed_m_s"] * math.sqrt(
            f.takeoff_kg / L["parachute_rated_mass_kg"] * 1.225 / rho)
        air = f"{altitude_m:g}m_{temperature_c:g}C"
        by_air.update({f"density_{air}_kg_m3": number(rho), f"speed_{air}_m_s": number(v),
                       f"stroke_{air}_m": number(v ** 2 / (2.0 * n_g * G * eta))})
    cases.append(f.case(
        "parachute_landing", "hard_landing", chute_formula,
        (names if drawn else []) + chute_names + foot_names, feet(four, parachute_n),
        {"total_force_n": number(parachute_n),
         "force_per_foot_n": number(parachute_n / 4.0),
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


def markdown(o, r, p, data, f):
    L = o["load_assumptions"]
    geometry, cases = data["geometry"], {c["name"]: c for c in data["cases"]}
    M, lever = data["takeoff_mass_kg"], geometry["lever_m"]
    W = M * G
    tube, motor = p["arm_tube"], p["motor"]
    drawn = f.drawn
    m = f.motor_kg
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
        f"This sheet lists the loads proposed for the airframe of a {f'{M:.2f}' if drawn else f'{M:g}'} kg six-rotor drone (a hexacopter: six "
        "propellers, each with its motor, at the end of a carbon tube arm). Every value is a LIMIT load, the "
        f"largest load expected in service, before the safety factor of {factor:g}. Each case is a free body: "
        "applied loads plus weight and inertia (d'Alembert) sum to zero force and zero moment. The stresses are "
        "simple beam-theory values for the plain tube; they do not include clamps, holes, local crushing or "
        "fatigue. Many inputs still need a source (last table). Generated by `model/loads.py`; do not edit.",
        "",
        *(drawn_summary(data, f) if drawn else []),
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
        f"Z = {z_m3 * 1e9:.0f} mm3. Motor unit {m:{'.3f' if drawn else 'g'}} kg at each tip. Root values are at the clamp "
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

    mt = f"{m:.3f}" if drawn else f"{m:g}"  # motor unit mass as printed
    Mt = f"{M:.3f}" if drawn else f"{M:g}"
    e = {name: c["extra"] for name, c in cases.items()}

    def block(name, body, formula_lines, sketch=()):
        a = worst(cases[name])
        lines.extend(["", f"### {list(cases).index(name) + 1}. {name}", "", body, "", *sketch])
        lines.extend(f"- {x}" for x in formula_lines)
        lines.append(f"- Result, arm {a['azimuth_deg']}: tip force {np.linalg.norm(a['tip_force_n']):.1f} N, "
                     f"shear {a['root_shear_n']:.1f} N, moment {a['root_moment_nm']:.1f} Nm, "
                     f"twist {round(a['root_torsion_nm'], 1) + 0.0:.1f} Nm.")

    lines.extend(["", "## Cases"])
    t = e["hover"]["thrust_per_rotor_n"]
    block("hover", "Six equal thrusts up, weight down, no acceleration.",
          [f"T = M g / 6 = {Mt} x {G:.3f} / 6 = {t:.1f} N",
           f"Tip = T - m g = {t:.1f} - {mt} x {G:.3f} = {t - m * G:.1f} N up; moment = tip x {lever:.3f} m"])
    k = L["gust_thrust_ratio"]["value"]
    t = e["gust"]["thrust_per_rotor_n"]
    block("gust", "All six thrusts raised by the gust ratio k; the drone accelerates upward.",
          [f"T = k M g / 6 = {k:g} x {W:.1f} / 6 = {t:.1f} N",
           f"Tip = k (M g / 6 - m g) = {k:g} x ({W / 6:.1f} - {m * G:.1f}) = {k * (W / 6 - m * G):.1f} N up"])
    x = e["full_thrust"]
    t = x["thrust_per_rotor_n"]
    block("full_thrust",
          "All six at the most the maker measured, in the coldest (densest) air at sea level.",
          [f"T = {x['table_max_thrust_g']} g x {G:.3f} / 1000 x {x['density_ratio']:.4f} (density, "
           f"{x['temperature_c']:g} C) = {t:.1f} N",
           f"Tip = T - m T / (M / 6) = {t:.1f} x (1 - {mt} x 6 / {Mt}) = {t * (1 - 6 * m / M):.1f} N up"])
    x = e["yaw_and_pitch"]
    block("yaw_and_pitch",
          "Turning about the vertical axis while pitching. Arms 30/150/270 spin one way and speed up; the other "
          "three slow down. Each motor pushes its torque (reaction to driving the propeller, bends the arm "
          "sideways) and a gyroscopic moment (resistance of a spinning rotor to being tilted, partly twists the "
          "arm) into the tip. Total lift equals weight. Angular acceleration balances the net moment, resisted by "
          +
          (f"the measured rotational inertia ({f.inertia_kg_m2[2, 2]:.2f} kg m2 about the vertical). " if drawn else
           f"motors, tubes and {v('centre_inertia_kg_m2')} kg m2 of rotational inertia for the centre mass. ")
          + "Torque and speed are the highest over the approved air.",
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
    block("motor_failure",
          "Motor 30 fails; the opposite motor 210 is stopped to keep balance; four carry the weight. By symmetry "
          "any failed motor gives the same loads."
          + (" On the drawn aircraft this is only nearly true, because the mass centre is slightly off the middle; "
             "the worst arm below may differ from the hand value by under 1 N." if drawn else ""),
          [f"T = M g / 4 = {W:.1f} / 4 = {t:.1f} N; tip = {t:.1f} - {m * G:.1f} = {t - m * G:.1f} N up",
           f"Stopped arms carry their tip weight only, {m * G:.1f} N down"])
    x = e["motor_failure_peak"]
    t = x["thrust_per_rotor_n"]
    ratio = L["motor_failure_thrust_ratio"]["value"]
    block("motor_failure_peak",
          "The brief peak just after the failure, while the flight controller recovers: the four working motors "
          "push harder than needed to hover, and the drone accelerates upward. The ratio comes from trial flight "
          "simulations (source in design/options.json).",
          [f"T = ratio x M g / 6 = {ratio:g} x {W:.1f} / 6 = {t:.1f} N",
           f"Upward load factor = 4 T / (M g) = {4 * t / W:.2f}; tip = T - m x 4 T / M = {t:.1f} - "
           f"{m * 4 * t / M:.1f} = {t - m * 4 * t / M:.1f} N up",
           f"Stopped arms carry their tip inertia, {m * 4 * t / M:.1f} N down"])
    if drawn:
        drawn_landings(f, e, block)
    else:
        x = e["hard_landing_level"]
        block("hard_landing_level",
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
        block("hard_landing_one_side",
              f"The same vertical force with share {share:g} on the two left feet and the rest on the right, with a side "
              "force pointing outward (left). The "
              "unbalanced moment rolls the drone; only rotational inertia (resistance to being spun up) resists it. "
              "The touchdown speed and side load come from manned-helicopter rules (sources in design/options.json).",
              [f"Vertical = {x['total_force_n']:.0f} N, side = {v('landing_side_load_fraction')} x vertical = "
               f"{x['side_force_n']:.0f} N",
               f"Roll moment about the centre of mass = (2 x {share:g} - 1) x {x['total_force_n']:.0f} x {y_f:g} + "
               f"{x['side_force_n']:.0f} x {f.cg[2] - z_f:.3f} = {x['roll_moment_about_mass_centre_nm']:.0f} Nm",
               f"Roll acceleration = moment / {x['roll_inertia_kg_m2']:.2f} kg m2 = "
               f"{alpha:.0f} rad/s2. The inertia is motors and tubes plus {v('centre_inertia_kg_m2')} kg m2 for "
               "the centre mass (payload, batteries, frame)"])
    x = e["parachute_opening"]
    block("parachute_opening",
          (f"The three parachute lines pull the lugs towards the riser point, "
           f"{drawn['cad']['lines']['riser_mm'][2]:.0f} mm above the arm plane, and together give a "
           f"straight upward force: lug tensions {x['lug_1_tension_n']:.0f}, {x['lug_2_tension_n']:.0f} and "
           f"{x['lug_3_tension_n']:.0f} N. All mass resists. The mass centre is not exactly under the riser, so the "
           f"drone also starts to rotate slightly. The whole {x['force_n'] / 1000:.1f} kN passes through the lugs "
           "and hub, which the stress model must check.") if drawn else
          f"The parachute line pulls up at the centre; all mass resists. The whole {x['force_n'] / 1000:.1f} kN "
          "passes through the hub and parachute attachment, which the hub design must carry. It is not checked "
          "here.",
          [f"F = {x['force_n']:.0f} N = {x['load_factor_g']:.1f} g. This is taken from the openings simulated by "
           "model/flight_sim.py and rounded up (source in design/options.json). LINE SNATCH, the jerk when the "
           "lines pull tight, IS NOT INCLUDED: the maker's opening force figure is still needed",
           f"Tip = m F / M = {mt} x {x['force_n']:.0f} / {Mt} = {m * x['force_n'] / M:.1f} N down"])
    if drawn:
        x = e["parachute_landing"]
        block("parachute_landing",
              "Touchdown under the parachute on four feet. A crushable leg holds a nearly constant force however "
              "fast it arrives, so the loads are the same as in the level hard landing; the sink speed only decides "
              "how much stroke is used (table below). Any lift left in the parachute is ignored.",
              [f"F = 4 P / cos t = {x['total_force_n']:.0f} N = {x['total_force_n'] / W:.2f} g on the feet, "
               f"{x['force_per_foot_n']:.0f} N per foot; net deceleration n = {x['total_force_n'] / W - 1:.2f} g "
               f"against the approved {v('parachute_deceleration_limit_g')} g",
               f"Tip = m F / M = {mt} x {x['total_force_n']:.0f} / {Mt} = {m * x['total_force_n'] / M:.1f} N down"])
    else:
        x = e["parachute_landing"]
        n_g = L["parachute_deceleration_limit_g"]["value"]
        block("parachute_landing",
              "Touchdown under the parachute on four feet. n is the net upward deceleration, so the feet also carry "
              "the weight. Any lift still in the parachute is ignored, which is cautious. Speed and stroke depend on "
              "the air (table below).",
              [f"F = (n + 1) M g = {n_g + 1:g} x {W:.1f} = {x['total_force_n']:.0f} N, {x['force_per_foot_n']:.0f} N per foot",
               f"Tip = (n + 1) m g = {n_g + 1:g} x {m:g} x {G:.3f} = {(n_g + 1) * m * G:.1f} N down"])
    block("handling_two_tips",
          "Lifted by hand at the two side arm tips (90 and 270), with a jerk.",
          [f"Each hand = factor x M g / 2 = {v('handling_lift_factor')} x {W:.1f} / 2 = "
           f"{e['handling_two_tips']['force_per_hand_n']:.0f} N",
           f"Tip = hand - factor x m g = {e['handling_two_tips']['force_per_hand_n']:.1f} - "
           f"{L['handling_lift_factor']['value'] * m * G:.1f} = "
           f"{e['handling_two_tips']['force_per_hand_n'] - L['handling_lift_factor']['value'] * m * G:.1f} N up"])

    if drawn:
        lines.extend(drawn_stroke_table(o, r, f, e["parachute_landing"]))
    else:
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
        *([
            f"| crush_strength_factor, upper end | {o['structure_search']['sampled']['crush_strength_factor']['range'][1]:g} "
            "| landings | design/options.json: honeycomb up to 30% stronger when hit fast |",
            "| Masses, mass centre and turning inertia of the CAD, all scaled to the worst-case mass; no products of "
            "inertia | - | all | outputs/rev5/mass.json |",
            "| Every mass is rigidly attached and the whole drone moves as one body; batteries and payload do not "
            "bounce on their mounts | - | all | Simplification |",
        ] if drawn else ["| Nominal motor mass, no supplier tolerance | " f"{m:g} kg | all | design/parts.json |"]),
        "",
        "Not covered: fatigue and vibration, clamp and hub stresses, landing gear strength, side drift under the "
        "parachute, and buckling or crushing of the tube.",
        ""])
    return "\n".join(lines)


def drawn_summary(data, f):
    """What changes when the loads come from the drawn aircraft."""
    mass = f.drawn["mass"]
    gear = f.drawn["structure"]["runs"][0]["gear"]
    cg_mm = 1000.0 * f.cg
    inertia = np.diag(f.inertia_kg_m2)
    return [
        "## Where these loads come from",
        "",
        f"From the drawn aircraft (the CAD model) at its real worst case of {f.takeoff_kg:.2f} kg. As drawn it weighs "
        f"{mass['total_kg']:.2f} kg; the worst case adds supplier mass tolerances. Every mass is scaled by "
        f"{f.scale:.4f}, so the mass centre stays where it was measured.",
        "",
        "| Mass | Number | kg each | Position |",
        "|---|---|---|---|",
        f"| Motor unit | 6 | {f.motor_kg:.3f} | radius {f.radius_m:.3f} m, {1000 * f.tips[0][2]:.0f} mm above the "
        "arm plane |",
        f"| Arm tube | 6 | {f.tube_kg:.3f} | along its arm |",
        f"| Everything else, as one central mass | 1 | {f.centre_kg:.3f} | "
        + ", ".join(f"{a} {1000 * b:.1f}" for a, b in zip("xyz", f.masses[0][2])) + " mm |",
        "",
        f"Mass centre: x {cg_mm[0]:.1f}, y {cg_mm[1]:.1f}, z {cg_mm[2]:.1f} mm. Turning inertia about it: roll "
        f"{inertia[0]:.2f}, pitch {inertia[1]:.2f}, yaw {inertia[2]:.2f} kg m2. Because the mass centre is slightly "
        "off the middle, equal rotor thrusts also turn the drone a little; the flight controller would trim this out, "
        "here it is left to inertia. The short formulae under each case ignore that offset, so the result lines "
        "differ from them slightly.",
        "",
        "**What a crushable leg changes.** Each leg has a honeycomb core that collapses at a nearly constant force, "
        f"so it cannot pass more than that force into the airframe: {gear['crush_force_n']:.0f} N nominal, taken at "
        "the upper end of its strength scatter. The landing loads are set by this force, not by an assumed touchdown "
        "speed and shock stroke. This holds only while the core has stroke left (table near the end).",
        "",
        "**New case:** hard_landing_forward, a landing with forward drift where the ground drags the feet backwards.",
        "",
    ]


def drawn_landings(f, e, block):
    gear = f.drawn["structure"]["runs"][0]["gear"]
    lean = math.radians(gear["leg_angle_deg"])
    W, m = f.takeoff_kg * G, f.motor_kg
    height = gear["height_m"]
    x = e["hard_landing_level"]
    push = x["total_force_n"] * math.cos(lean) / 4.0
    block("hard_landing_level",
          "Four feet push up together, rotors off. Each leg is at its crushing force P. Arms bend downward under the "
          "inertia of the motors.",
          [f"P = {gear['crush_force_n']:.0f} N x {push / gear['crush_force_n']:.1f} = {push:.0f} N along each leg; "
           f"leg angle t = {gear['leg_angle_deg']:.1f} degrees from vertical",
           f"F = 4 P / cos t = 4 x {push:.0f} / {math.cos(lean):.4f} = {x['total_force_n']:.0f} N = "
           f"{x['total_force_n'] / W:.2f} g, {x['force_per_foot_n']:.0f} N per foot",
           f"Tip = m F / M = {m:.3f} x {x['total_force_n']:.0f} / {f.takeoff_kg:.3f} = "
           f"{m * x['total_force_n'] / f.takeoff_kg:.1f} N down"])
    x = e["hard_landing_one_side"]
    side_fraction = x["side_force_n"] / x["total_force_n"]
    block("hard_landing_one_side",
          "Only the two left feet touch, with a side force pointing outward (left). The unbalanced moment rolls the "
          "drone; only its turning inertia resists. The side force changes the force along the leg, so the vertical "
          "force the leg can take changes too.",
          [f"Per left foot, V = P / (cos t - f sin t) = {push:.0f} / ({math.cos(lean):.4f} - {side_fraction:g} x "
           f"{math.sin(lean):.4f}) = {x['force_per_foot_n']:.0f} N up, and f V = "
           f"{x['side_force_n'] / 2:.0f} N outward",
           f"Roll moment about the mass centre = {x['roll_moment_about_mass_centre_nm']:.0f} Nm",
           f"Roll acceleration = moment / {x['roll_inertia_kg_m2']:.2f} kg m2 = "
           f"{x['angular_acceleration_rad_s2'][0]:.0f} rad/s2"])
    x = e["hard_landing_forward"]
    down = height + f.cg[2]
    sketch = [
        "Free body, seen from the left side:",
        "",
        "```",
        "                  direction of drift  --->  +x (forward)",
        "",
        "                              G   mass centre: weight down, inertia forward",
        "                              |",
        f"                              |   h = {down:.3f} m",
        "                              |",
        "                  ^ V                     ^ V",
        "            <-- D |                 <-- D |",
        "   ground  =======o===========+===========o=======",
        "           rear feet (two)         front feet (two)",
        "",
        "   V = vertical force per foot (up),  D = drag per foot (rearward)",
        "```",
        "",
    ]
    ax = -x["drag_force_n"] / f.takeoff_kg
    az = x["total_force_n"] / f.takeoff_kg - G
    alpha = x["angular_acceleration_rad_s2"][1]
    rear = min(f.tips, key=lambda t: t[0])
    arm_x, arm_z = f.cg[0] - rear[0], rear[2] - f.cg[2]
    tip_down = m * (x["total_force_n"] / f.takeoff_kg + alpha * arm_x)
    tip_along = m * (-ax - alpha * arm_z)
    block("hard_landing_forward",
          "Landing while drifting forward. Vertical forces as in the level landing; each foot also gets a rearward "
          "drag of half its vertical force (14 CFR 27.501, a rule for manned-helicopter skids). The drag acts far "
          "below the mass centre, so the drone pitches nose down; nothing holds it but its turning inertia.",
          [f"Vertical = {x['total_force_n']:.0f} N total, {x['force_per_foot_n']:.0f} N per foot; drag D = "
           f"{LANDING_DRAG_FRACTION:g} x vertical = {x['drag_force_n']:.0f} N total, {x['drag_per_foot_n']:.0f} N "
           "per foot",
           f"Pitch moment about the mass centre = D h = {x['drag_force_n']:.0f} x {down:.3f} = "
           f"{x['drag_force_n'] * down:.0f} Nm from drag; with the small offset of the vertical forces "
           f"{x['pitch_moment_about_mass_centre_nm']:.0f} Nm in total",
           f"Pitch acceleration = {x['pitch_moment_about_mass_centre_nm']:.0f} / {x['pitch_inertia_kg_m2']:.2f} = "
           f"{x['angular_acceleration_rad_s2'][1]:.0f} rad/s2 nose down",
           f"Deceleration of the mass centre: {-ax:.1f} m/s2 rearward, {az:.1f} m/s2 upward (net of weight)",
           "The nose-down pitching adds to the downward load on the rear motors and takes load off the front "
           "ones, so the rear arms (150 and 210) bend hardest",
           f"Rear motor, {arm_x:.3f} m behind the mass centre: down = m (F / M + alpha x distance) = {m:.3f} x "
           f"({x['total_force_n'] / f.takeoff_kg:.1f} + {alpha:.0f} x {arm_x:.3f}) = {tip_down:.0f} N; forward = "
           f"m (drag / M - alpha x height) = {m:.3f} x ({-ax:.1f} - {alpha:.0f} x {arm_z:.3f}) = "
           f"{tip_along:.0f} N; together {math.hypot(tip_down, tip_along):.0f} N"], sketch)


def drawn_stroke_table(o, r, f, x):
    """Vertical stroke a parachute landing uses against what the drawn leg has."""
    gear = f.drawn["structure"]["runs"][0]["gear"]
    cos_t = math.cos(math.radians(gear["leg_angle_deg"]))
    scatter = o["structure_search"]["sampled"]["crush_strength_factor"]
    low, high = scatter["range"]
    available = gear["stroke_available_m"]

    def needed(factor, speed):
        return speed ** 2 / (2.0 * (4.0 * gear["crush_force_n"] * factor / cos_t / f.takeoff_kg - G))

    lines = ["", "## Parachute landing: is there enough crushing stroke?", "",
             "Stroke needed = v^2 / (2 a), with a = 4 P / (M cos t) - g. A weak core needs more stroke than a strong "
             f"one. Available vertical stroke: {1000 * available:.0f} mm. Drift speed from wind is not included.", "",
             f"| Altitude m | Temperature C | Sink speed m/s | Stroke needed, weakest core ({low:g}) mm | Nominal mm | "
             f"Strongest ({high:g}) mm |", "|---|---|---|---|---|---|"]
    short = False
    for altitude_m, temperature_c in rev5.approved_air(r):
        speed = x[f"speed_{altitude_m:g}m_{temperature_c:g}C_m_s"]
        strokes = [needed(k, speed) for k in (low, scatter["value"], high)]
        short = short or max(strokes) > available
        lines.append(f"| {altitude_m:g} | {temperature_c:g} | {speed:.2f} | " + " | ".join(
            f"{1000 * q:.0f}{' (too short)' if q > available else ''}" for q in strokes) + " |")
    if short:
        lines += ["", "**Warning:** where marked, the core is used up before the drone stops. The leg then becomes "
                  "rigid and the loads rise above those on this sheet; no case here covers that."]
    return lines


def json_text(data):
    """One load or arm per line."""
    def rows(items):
        return "[\n" + ",\n".join(json.dumps(i) for i in items) + "\n]"

    cases = []
    for c in data["cases"]:
        head = json.dumps({k: c[k] for k in ("name", "load_case", "formula", "assumptions")})[1:-1]
        body = ",\n".join(f'"{k}": {rows(c[k])}' for k in ("applied", "inertia", "arms"))
        cases.append("{%s,\n%s,\n\"extra\": %s}" % (head, body, json.dumps(c["extra"])))
    head = json.dumps({k: data[k] for k in ("basis", "inputs", "takeoff_mass_kg", "geometry")}, indent=1)[1:-2]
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
    self_test_drawn(o, r, p)
    print("self-test passed")


def self_test_drawn(o, r, p):
    """Drawn aircraft with round numbers: 30 kg as drawn, 60 kg worst case (scale 2), motors 0.1 m above the
    arm plane, mass centre at the hub centre. P = 300 g / sqrt(5) N with tan t = 0.5, so 4 P / cos t = 600 g."""
    o = json.loads(json.dumps(o))
    o["load_assumptions"]["landing_side_load_fraction"]["value"] = 0.5
    o["structure_search"] = {"sampled": {"crush_strength_factor": {"range": [0.9, 1.3]}}}
    p["arm_tube"]["mass_kg_per_m"] = 0.0
    az = [math.radians(30 + 60 * i) for i in range(6)]

    def ring(radius_mm, z_mm):
        return [[radius_mm * math.cos(a), radius_mm * math.sin(a), z_mm] for a in az]

    def drawn(tube_kg):
        return {
            "mass": {"total_kg": 30.0, "worst_case_kg": 60.0, "centre_of_mass_mm": [0.0, 0.0, 0.0],
                     "inertia_kg_m2": [4.0, 4.0, 10.0], "items": [
                         {"name": "motor", "unit_mass_kg": 0.5, "positions_mm": ring(1100.0, 100.0),
                          "own_inertia_kg_m2": [0.005, 0.01, 0.015]},
                         {"name": "arm_tube", "unit_mass_kg": tube_kg, "positions_mm": ring(600.0, 0.0),
                          "length_m": 0.9}]},
            "structure": {"runs": [{"gear": {"leg_angle_deg": math.degrees(math.atan(0.5)),
                                             "crush_force_n": 300 * G / math.sqrt(5) / 1.3,
                                             "foot_half_width_m": 0.4, "height_m": 0.5},
                                    "chute": {"lug_width_mm": 20}}]},
            "cad": {"lines": {"riser_mm": [0.0, 0.0, 300.0]}, "parts": [
                {"name": f"leg_{i}_foot", "role": "landing_gear", "centre_mm": [x, 0, 0]} for i, x in enumerate((160, -160, 160, -160))] + [
                {"name": "lug", "role": "parachute_lug", "centre_mm": [200 * math.cos(a), 200 * math.sin(a), 0],
                 "box_mm": [[0, 0, 0], [0, 0, 110]]} for a in (0, 2 * math.pi / 3, -2 * math.pi / 3)]}}

    def near(a, b):
        assert np.allclose(a, b, rtol=0, atol=1e-5), (a, b)

    f, cases = build_cases(o, r, p, drawn(0.0))
    c = {x["name"]: x for x in cases}
    near([f.takeoff_kg, f.motor_kg, f.centre_kg, f.radius_m, f.lever_m], [60, 1, 54, 1.1, 1.0])
    near(f.masses[0][2], [0, 0, -0.6 / 54])
    near(c["hard_landing_level"]["extra"]["force_per_foot_n"], 150 * G)
    near(c["hard_landing_level"]["extra"]["deceleration_m_s2"], 9 * G)
    near(c["parachute_landing"]["extra"]["force_per_foot_n"], 150 * G)
    # One side: cos t - 0.5 sin t = 1.5 / sqrt(5), V = 200 g per foot, side 100 g per foot.
    near([q["force_n"] for q in c["hard_landing_one_side"]["applied"]], [[0, 100 * G, 200 * G]] * 2)
    near(c["hard_landing_one_side"]["extra"]["roll_moment_about_mass_centre_nm"], 400 * G * 0.4 + 200 * G * 0.5)
    near(c["hard_landing_one_side"]["extra"]["angular_acceleration_rad_s2"], [260 * G / 8.0, 0, 0])
    # Forward: drag 75 g per foot; pitch moment 300 g x 0.5 = 150 g over 8 kg m2, nose down.
    q = c["hard_landing_forward"]
    near([x["force_n"] for x in q["applied"]], [[-75 * G, 0, 150 * G]] * 4)
    pitch = 150 * G / 8.0
    near(q["extra"]["angular_acceleration_rad_s2"], [0, pitch, 0])
    arm = next(a for a in q["arms"] if a["azimuth_deg"] == 90)
    fx = 5 * G - 0.1 * pitch  # 1 kg motor: drag reaction less the pitching at 0.1 m height
    near(arm["tip_force_n"], [fx, 0, -10 * G])
    near(arm["tip_moment_nm"], [0, -0.02 * pitch, 0])
    near([arm["root_shear_n"], arm["root_moment_nm"], arm["root_torsion_nm"]],
         [math.hypot(fx, 10 * G), math.hypot(10 * G, fx), 0.1 * fx - 0.02 * pitch])
    # Lines from radius 0.2 and height 0.1 to the riser at 0.3 are at 45 degrees: T = 120 sqrt(2) / 3.
    near([c["parachute_opening"]["extra"][f"lug_{i}_tension_n"] for i in (1, 2, 3)], [40 * math.sqrt(2)] * 3)
    near(c["parachute_opening"]["extra"]["angular_acceleration_rad_s2"], 0)

    # With tube mass the masses and their own inertia still add up to the measured totals.
    g, more = build_cases(o, r, p, drawn(0.25))
    near(sum(m for _, m, _ in g.masses), 60)
    near(sum(m * x for _, m, x in g.masses), [0, 0, 0])
    near(sum(g.own.values()) + sum(m * ((x @ x) * np.eye(3) - np.outer(x, x)) for _, m, x in g.masses),
         np.diag([8.0, 8.0, 20.0]))
    for x in cases + more:
        assert x["extra"]["residual_force_n"] < 1e-5 and x["extra"]["residual_moment_nm"] < 1e-5, x["name"]


def main(cad=False):
    o, r, p = (json.loads((ROOT / f"design/{n}.json").read_text()) for n in ("options", "requirements", "parts"))
    drawn = {Path(x).stem: json.loads((ROOT / x).read_text()) for x in CAD_INPUTS} if cad else None
    f, cases = build_cases(o, r, p, drawn)
    data = {"basis": "cad" if cad else "sizing",
            "inputs": {x: hashlib.sha256((ROOT / x).read_bytes()).hexdigest()
                       for x in INPUTS + (CAD_INPUTS if cad else [])},
            "takeoff_mass_kg": f.takeoff_kg,
            "geometry": {"arm_radius_m": number(f.radius_m), "clamp_end_radius_m": number(f.clamp_m),
                         "lever_m": number(f.lever_m)},
            "cases": cases}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "loads.json").write_text(json_text(data))
    (OUT / "loads.md").write_text(markdown(o, r, p, data, f))

    for c in cases:
        force, moment = np.zeros(3), np.zeros(3)
        for q in c["applied"] + c["inertia"]:  # from the written values
            force += q["force_n"]
            moment += np.array(q["moment_nm"]) + np.cross(np.array(q["at_mm"]) / 1000.0, q["force_n"])
        print(f"{c['name']:22} residual {np.abs(force).max():.1e} N {np.abs(moment).max():.1e} Nm")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:] == ["--cad"]:
        main(cad=True)
    elif sys.argv[1:]:
        sys.exit("usage: python model/loads.py [--self-test | --cad]")
    else:
        main()
