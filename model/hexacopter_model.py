#!/usr/bin/env python3
"""
Phase 3: First-Principles Heavy-Lift Hexacopter (India) Physics Digital Twin.
Pure Python 3 stdlib (zero external dependencies).

Loads validated SI parameters from ./research/bucket_1..7.json, calibrates
rotor/motor/ESC aerodynamic & electrical models directly against published
T-Motor bench thrust tables, and evaluates:
  1. ISA & India Hot/High atmospheric envelope (MSL, Delhi, Hyderabad, Bengaluru, 2000 m)
  2. Propulsion trade study (P80 III KV100, U12 II KV120, U13 II KV130)
  3. Battery configuration trade study (12S2P..4P semi-solid vs Molicel P50B)
  4. Hover & forward-flight Glauert momentum/profile/parasitic power polar
  5. Time-stepped mission battery discharge (OCV(SoC), IR sag, Peukert)
  6. Payload & altitude endurance sweeps
  7. Cantilever carbon-fiber arm structural stress, deflection & modal check
  8. Mass breakdown, CG, and full inertia tensor (loaded & empty)
  9. PX4 + Gazebo Harmonic motor & control allocation parameters

Outputs:
  ./outputs/model_results.json
  ./outputs/sweep_payload.csv
  ./outputs/sweep_speed_polar.csv
  ./outputs/sweep_altitude.csv
  ./outputs/mission_discharge.csv
  ./outputs/propulsion_calibration.csv
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RESEARCH_DIR = ROOT / "research"
OUTPUT_DIR = ROOT / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Published Manufacturer Bench Test Tables (SI-converted inside loader)
# ---------------------------------------------------------------------------
# Source: T-Motor P80 III KV100 + G30x10.5 @ ~48 V (12S), ~24 C ambient
# URL: https://www.tmotor.jp/
P80_III_G30_BENCH = [
    # (throttle_pct, voltage_v, thrust_gf, current_a, power_w, rpm)
    (40, 47.91, 2850, 4.97, 238, 1719),
    (44, 47.88, 3331, 6.07, 291, 1849),
    (48, 47.87, 3859, 7.29, 349, 1981),
    (52, 47.84, 4439, 8.80, 421, 2125),
    (56, 47.79, 5143, 10.89, 520, 2292),
    (60, 47.75, 5886, 13.11, 626, 2459),
    (64, 47.71, 6649, 15.56, 742, 2610),
    (68, 47.66, 7434, 18.22, 868, 2755),
    (72, 47.62, 7886, 20.15, 960, 2836),
    (76, 47.54, 9074, 24.34, 1157, 3030),
    (82, 47.45, 10215, 29.34, 1392, 3223),
    (88, 47.36, 11500, 34.75, 1646, 3397),
    (94, 47.26, 12603, 40.33, 1906, 3569),
    (100, 47.15, 14011, 46.99, 2215, 3747),
]

# Source: T-Motor U13 II KV130 + G32x11 @ 48 V (12S), ~24 C ambient
# URL: https://www.robotshop.com/
U13_II_G32_BENCH = [
    # (throttle_pct, voltage_v, thrust_gf, current_a, power_w, rpm)
    (50, 48.0, 7700, 20.40, 979, 2612),
    (55, 48.0, 10000, 30.80, 1478, 3000),
    (60, 48.0, 11500, 38.40, 1843, 3215),
    (65, 48.0, 13500, 46.70, 2242, 3428),
    (75, 48.0, 16700, 65.40, 3139, 3832),
    (85, 48.0, 19700, 83.70, 4018, 4164),
    (100, 48.0, 24300, 117.90, 5659, 4609),
]

# Source: T-Motor U12 II KV120 + G30x10.5 @ 48 V (12S) — sparse published points
# URL: https://www.robotshop.com/
# Note: mid/max electrical power reported as 14.5 A @ 48 V (~696 W), 49.2 A (~2362 W), 94.3 A (~4526 W)
U12_II_G30_BENCH = [
    (50, 48.0, 5500, 14.5, 696.0, 2548),
    (75, 48.0, 13300, 49.2, 2361.6, 3882),
    (100, 48.0, 20400, 94.3, 4526.4, 4742),
]

# Physical constants for atmosphere
R_AIR = 287.05287  # J/(kg*K)
LAPSE_RATE = 0.0065  # K/m


def load_research_params() -> dict[str, float]:
    params: dict[str, float] = {}
    for i in range(1, 8):
        path = RESEARCH_DIR / f"bucket_{i}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for entry in data["parameters"]:
            params[entry["name"]] = float(entry["value"])
    return params


def air_density(altitude_m: float, temp_k: float, p0: float, t0: float, g: float) -> tuple[float, float]:
    """Return (pressure_pa, density_kg_m3) for given geometric altitude & temperature."""
    pressure = p0 * (1.0 - (LAPSE_RATE * altitude_m) / t0) ** (g / (R_AIR * LAPSE_RATE))
    rho = pressure / (R_AIR * temp_k)
    return pressure, rho


def ocv_per_cell(soc: float) -> float:
    """
    Smooth semi-solid-state NMC/Si-C Li-ion OCV curve per cell (V vs SoC in [0, 1]).
    Anchors: 100%->4.18 V, 80%->3.97 V, 50%->3.71 V, 20%->3.52 V, 10%->3.40 V, 0%->3.05 V.
    """
    s = max(0.0, min(1.0, soc))
    # Piecewise-linear anchored interpolation (smooth & monotonic)
    knots = [
        (0.00, 3.05),
        (0.05, 3.25),
        (0.10, 3.40),
        (0.20, 3.52),
        (0.35, 3.62),
        (0.50, 3.71),
        (0.65, 3.83),
        (0.80, 3.97),
        (0.90, 4.07),
        (1.00, 4.18),
    ]
    for i in range(len(knots) - 1):
        s0, v0 = knots[i]
        s1, v1 = knots[i + 1]
        if s0 <= s <= s1:
            t = (s - s0) / (s1 - s0)
            return v0 + t * (v1 - v0)
    return 4.18


def calibrate_propulsion(
    name: str,
    bench_rows: list[tuple[float, float, float, float, float, float]],
    prop_diam_m: float,
    kv_rpm_v: float,
    rm_ohm: float,
    io_a: float,
    i_max_a: float,
    p_max_w: float,
    motor_mass_kg: float,
    esc_mass_kg: float,
    prop_mass_kg: float,
    g: float,
    rho_ref: float,
) -> dict[str, Any]:
    """Fit quadratic thrust/torque constants and electrical balance from bench data."""
    ke = 60.0 / (2.0 * math.pi * kv_rpm_v)  # V/(rad/s) == Kt (N*m/A)
    area = math.pi * (prop_diam_m / 2.0) ** 2

    omegas: list[float] = []
    thrusts: list[float] = []
    shaft_powers: list[float] = []
    torques: list[float] = []
    rows_out: list[dict[str, float]] = []

    for thr, v_bus, t_gf, i_bus, p_elec, rpm in bench_rows:
        t_n = t_gf * 1e-3 * g
        omega = rpm * 2.0 * math.pi / 60.0

        # Coupled DC-bus -> phase current balance:
        # P_elec = V_bus * I_bus ≈ (K_e * omega + I_m * R_m) * I_m  (neglecting small switching loss)
        # Solve R_m * I_m^2 + K_e * omega * I_m - P_elec = 0 for positive root I_m.
        disc = (ke * omega) ** 2 + 4.0 * rm_ohm * p_elec
        i_m = (-ke * omega + math.sqrt(max(0.0, disc))) / (2.0 * rm_ohm)
        i_m = max(i_m, io_a + 1e-6)
        p_cu = (i_m ** 2) * rm_ohm
        p_core = ke * io_a * omega
        p_shaft = max(0.0, p_elec - p_cu - p_core)
        # Alternatively cross-check against K_t * (I_m - I_0) * omega (equal up to rounding)
        torque = p_shaft / omega if omega > 0 else 0.0
        p_ideal = (t_n ** 1.5) / math.sqrt(2.0 * rho_ref * area)
        fm = p_ideal / p_shaft if p_shaft > 0 else 0.0
        eta_drive = p_shaft / p_elec if p_elec > 0 else 0.0

        omegas.append(omega)
        thrusts.append(t_n)
        shaft_powers.append(p_shaft)
        torques.append(torque)
        rows_out.append(
            {
                "throttle_pct": thr,
                "voltage_v": v_bus,
                "rpm": rpm,
                "omega_rad_s": omega,
                "thrust_n": t_n,
                "thrust_kgf": t_n / g,
                "current_bus_a": i_bus,
                "current_motor_a": i_m,
                "power_elec_w": p_elec,
                "power_shaft_w": p_shaft,
                "torque_nm": torque,
                "eff_gf_per_w": t_gf / p_elec,
                "eff_n_per_w": t_n / p_elec,
                "figure_of_merit": fm,
                "motor_esc_eff": eta_drive,
            }
        )

    # OLS through origin: T = k_F * omega^2, Q = k_Q * omega^2
    sum_w4 = sum(w ** 4 for w in omegas)
    k_f = sum((w ** 2) * t for w, t in zip(omegas, thrusts)) / sum_w4
    k_q = sum((w ** 2) * q for w, q in zip(omegas, torques)) / sum_w4
    moment_const = k_q / k_f  # m

    # R^2 for thrust fit
    t_mean = sum(thrusts) / len(thrusts)
    ss_res = sum((t - k_f * (w ** 2)) ** 2 for w, t in zip(omegas, thrusts))
    ss_tot = sum((t - t_mean) ** 2 for t in thrusts)
    r2_kf = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 1.0

    # R^2 for torque fit
    q_mean = sum(torques) / len(torques)
    ss_res_q = sum((q - k_q * (w ** 2)) ** 2 for w, q in zip(omegas, torques))
    ss_tot_q = sum((q - q_mean) ** 2 for q in torques)
    r2_kq = 1.0 - (ss_res_q / ss_tot_q) if ss_tot_q > 0 else 1.0

    # Nondimensional rotor coefficients (T = C_T * rho * n^2 * D^4)
    c_t = k_f * (2.0 * math.pi) ** 2 / (rho_ref * (prop_diam_m ** 4))
    c_q = k_q * (2.0 * math.pi) ** 2 / (rho_ref * (prop_diam_m ** 5))

    # Induced power factor kappa = P_shaft / P_ideal (median in hover band)
    hover_fms = [r["figure_of_merit"] for r in rows_out if 0.35 <= r["thrust_n"] / max(thrusts) <= 0.70]
    avg_fm = sum(hover_fms) / len(hover_fms) if hover_fms else sum(r["figure_of_merit"] for r in rows_out) / len(rows_out)
    kappa_eff = 1.0 / max(0.3, avg_fm)

    omega_max_bench = max(omegas)
    t_max_bench = max(thrusts)

    return {
        "name": name,
        "prop_diam_m": prop_diam_m,
        "disk_area_m2": area,
        "kv_rpm_v": kv_rpm_v,
        "ke_vs_rad": ke,
        "rm_ohm": rm_ohm,
        "io_a": io_a,
        "i_max_a": i_max_a,
        "p_max_w": p_max_w,
        "motor_mass_kg": motor_mass_kg,
        "esc_mass_kg": esc_mass_kg,
        "prop_mass_kg": prop_mass_kg,
        "pod_mass_kg": motor_mass_kg + esc_mass_kg + prop_mass_kg,
        "rho_ref": rho_ref,
        "k_f_n_s2": k_f,
        "k_q_nm_s2": k_q,
        "moment_constant_m": moment_const,
        "c_t": c_t,
        "c_q": c_q,
        "r2_kf": r2_kf,
        "r2_kq": r2_kq,
        "hover_fm": avg_fm,
        "kappa_eff": kappa_eff,
        "omega_max_bench": omega_max_bench,
        "t_max_bench_n": t_max_bench,
        "bench_points": rows_out,
    }


def solve_hover_point(
    prop_sys: dict[str, Any],
    thrust_per_rotor_n: float,
    rho: float,
    bus_voltage_v: float,
    esc_eff: float = 0.96,
) -> dict[str, float]:
    """
    Compute exact coupled aerodynamic + motor + ESC hover operating point
    for a single rotor at arbitrary thrust and air density.
    """
    dens_ratio = rho / prop_sys["rho_ref"]
    k_f_eff = prop_sys["k_f_n_s2"] * dens_ratio
    k_q_eff = prop_sys["k_q_nm_s2"] * dens_ratio

    omega = math.sqrt(max(0.0, thrust_per_rotor_n) / k_f_eff)
    torque = k_q_eff * (omega ** 2)
    p_shaft = torque * omega

    ke = prop_sys["ke_vs_rad"]
    rm = prop_sys["rm_ohm"]
    io = prop_sys["io_a"]

    i_m = (torque / ke) + io
    v_req = ke * omega + i_m * rm
    p_cu = (i_m ** 2) * rm
    p_core = ke * io * omega
    # Bench regression already reflects real winding+iron loss; add minor ESC switching delta (~2% for off-nominal)
    p_motor_in = p_shaft + p_cu + p_core
    p_bus = p_motor_in / max(0.90, min(1.0, esc_eff))
    i_bus = p_bus / max(1.0, bus_voltage_v)
    duty = min(1.5, v_req / max(1.0, bus_voltage_v))

    return {
        "thrust_n": thrust_per_rotor_n,
        "omega_rad_s": omega,
        "rpm": omega * 60.0 / (2.0 * math.pi),
        "torque_nm": torque,
        "p_shaft_w": p_shaft,
        "p_cu_w": p_cu,
        "p_core_w": p_core,
        "p_bus_w": p_bus,
        "i_motor_a": i_m,
        "i_bus_a": i_bus,
        "v_req_v": v_req,
        "duty": duty,
        "eff_n_per_w": thrust_per_rotor_n / p_bus if p_bus > 0 else 0.0,
    }


def solve_max_thrust_per_rotor(
    prop_sys: dict[str, Any],
    rho: float,
    bus_voltage_v: float,
    modulation_limit: float = 0.86,
) -> dict[str, float]:
    """
    Solve max static thrust limited by:
      1) Voltage/BEMF + IR limit: K_e*omega + (k_Q_eff*omega^2/K_t + I_0)*R_m <= modulation_limit * V_bus
         (modulation_limit calibrated so P80 III @ 47.15 V matches 14.01 kgf!)
      2) Motor current limit: I_m <= I_max
      3) Motor electrical power limit: P_elec <= P_max
    """
    dens_ratio = rho / prop_sys["rho_ref"]
    k_f_eff = prop_sys["k_f_n_s2"] * dens_ratio
    k_q_eff = prop_sys["k_q_nm_s2"] * dens_ratio
    ke = prop_sys["ke_vs_rad"]
    rm = prop_sys["rm_ohm"]
    io = prop_sys["io_a"]

    # Bisection on omega
    lo, hi = 0.0, 900.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        q = k_q_eff * (mid ** 2)
        i_m = q / ke + io
        v_req = ke * mid + i_m * rm
        p_elec = q * mid + (i_m ** 2) * rm + ke * io * mid
        if v_req <= modulation_limit * bus_voltage_v and i_m <= prop_sys["i_max_a"] and p_elec <= prop_sys["p_max_w"]:
            lo = mid
        else:
            hi = mid

    omega_max = lo
    t_max = k_f_eff * (omega_max ** 2)
    pt = solve_hover_point(prop_sys, t_max, rho, bus_voltage_v, esc_eff=0.98)
    pt["omega_max_rad_s"] = omega_max
    pt["t_max_n"] = t_max
    return pt


def calibrate_modulation_limit(prop_sys: dict[str, Any]) -> float:
    """Calibrate effective inverter modulation limit so solver reproduces bench max thrust."""
    v_max = prop_sys["bench_points"][-1]["voltage_v"]
    t_target = prop_sys["t_max_bench_n"]
    # Find modulation factor via bisection
    lo, hi = 0.60, 1.05
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        res = solve_max_thrust_per_rotor(prop_sys, prop_sys["rho_ref"], v_max, modulation_limit=mid)
        if res["t_max_n"] < t_target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def forward_flight_power(
    prop_sys: dict[str, Any],
    mtow_kg: float,
    v_inf: float,
    rho: float,
    bus_voltage_v: float,
    cd_a_m2: float,
    g: float,
    n_rotors: int = 6,
    v_climb: float = 0.0,
) -> dict[str, float]:
    """
    Glauert momentum + calibrated induced/profile + parasitic drag flight power model.
    Supports level forward flight (v_climb=0) and vertical climb/descent (v_inf=0).
    """
    weight_n = mtow_kg * g
    area_total = n_rotors * prop_sys["disk_area_m2"]
    drag_n = 0.5 * rho * (v_inf ** 2) * cd_a_m2
    thrust_total_n = math.sqrt(weight_n ** 2 + drag_n ** 2)
    alpha = math.atan2(drag_n, weight_n)  # disk forward tilt angle (rad)

    # Ideal hover induced velocity for current total thrust
    v_h = math.sqrt(thrust_total_n / (2.0 * rho * area_total))

    # Solve Glauert inflow v_i:
    # Vertical climb/descent component + forward component:
    # (V_inf*sin(alpha) + v_climb + v_i)^2 + (V_inf*cos(alpha))^2 = (v_h^2 / v_i)^2
    v_perp = v_inf * math.sin(alpha) + v_climb
    v_par = v_inf * math.cos(alpha)

    if abs(v_inf) < 1e-6 and v_climb >= 0.0:
        # Exact vertical climb momentum formula
        v_i = -0.5 * v_climb + math.sqrt((0.5 * v_climb) ** 2 + v_h ** 2)
    elif abs(v_inf) < 1e-6 and v_climb < 0.0:
        # Mild descent (avoiding VRS since |v_climb| << v_h)
        v_i = max(0.2 * v_h, -0.5 * v_climb + math.sqrt(max(0.01, (0.5 * v_climb) ** 2 - v_h ** 2) if abs(v_climb) >= 2 * v_h else (v_h ** 2) * 0.6))
    else:
        # Newton-Raphson / bisection on f(vi) = vi*sqrt((v_perp+vi)^2 + v_par^2) - v_h^2 = 0
        lo, hi = 0.05 * v_h, 3.0 * v_h
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            val = mid * math.sqrt((v_perp + mid) ** 2 + v_par ** 2) - (v_h ** 2)
            if val < 0.0:
                lo = mid
            else:
                hi = mid
        v_i = 0.5 * (lo + hi)

    # Calibrate induced+profile baseline to datasheet hover point
    t_per_rotor = thrust_total_n / n_rotors
    hover_ref = solve_hover_point(prop_sys, t_per_rotor, rho, bus_voltage_v, esc_eff=0.98)
    p_shaft_hover_total = hover_ref["p_shaft_w"] * n_rotors
    p_ideal_hover = thrust_total_n * v_h

    # Split shaft hover power into induced (~78%) and profile (~22%) calibrated to match hover_ref exactly
    p_ind_hover = thrust_total_n * v_h * (0.78 * prop_sys["kappa_eff"])
    p_prof_hover = max(0.05 * p_shaft_hover_total, p_shaft_hover_total - p_ind_hover)
    if p_ind_hover > 0.95 * p_shaft_hover_total:
        p_ind_hover = 0.80 * p_shaft_hover_total
        p_prof_hover = 0.20 * p_shaft_hover_total

    # Forward flight scaling
    p_induced_ff = p_ind_hover * (v_i / v_h)
    r_prop = 0.5 * prop_sys["prop_diam_m"]
    v_tip = hover_ref["omega_rad_s"] * r_prop
    mu = v_par / max(1.0, v_tip)
    # Standard helicopter/multirotor profile power factor (1 + 4.65 * mu^2)
    p_profile_ff = p_prof_hover * (1.0 + 4.65 * (mu ** 2))
    p_parasitic = drag_n * v_inf
    p_climb = weight_n * v_climb
    # Prevent negative total shaft power in shallow descent
    p_shaft_total = max(0.35 * p_shaft_hover_total, p_induced_ff + p_profile_ff + p_parasitic + p_climb)

    # Convert shaft power back to electrical DC bus power using hover motor/ESC efficiency
    eta_elec = (hover_ref["p_shaft_w"] / hover_ref["p_bus_w"]) if hover_ref["p_bus_w"] > 0 else 0.78
    # Slightly higher motor loss at high load/climb
    load_ratio = p_shaft_total / max(1.0, p_shaft_hover_total)
    eta_eff = max(0.68, min(0.86, eta_elec - 0.025 * max(0.0, load_ratio - 1.0)))
    p_bus_total = p_shaft_total / eta_eff

    return {
        "speed_m_s": v_inf,
        "tilt_deg": math.degrees(alpha),
        "drag_n": drag_n,
        "thrust_total_n": thrust_total_n,
        "v_induced_m_s": v_i,
        "advance_ratio_mu": mu,
        "p_induced_w": p_induced_ff,
        "p_profile_w": p_profile_ff,
        "p_parasitic_w": p_parasitic,
        "p_climb_w": p_climb,
        "p_shaft_total_w": p_shaft_total,
        "p_prop_bus_w": p_bus_total,
        "eta_elec": eta_eff,
    }


def simulate_discharge(
    prop_sys: dict[str, Any],
    mod_limit: float,
    mtow_kg: float,
    rho: float,
    n_cells: int,
    n_parallel: int,
    pack_cap_ah: float,
    pack_ir_ohm: float,
    pdb_r_ohm: float,
    peukert_k: float,
    avionics_w: float,
    dod_limit: float,
    v_cell_cutoff: float,
    g: float,
    cd_a_m2: float,
    mission_profile: bool = False,
    cruise_speed_m_s: float = 12.0,
    climb_rate_m_s: float = 3.0,
    descent_rate_m_s: float = 2.0,
    dt_s: float = 2.0,
) -> dict[str, Any]:
    """
    Time-stepped discharge integrator with OCV(SoC), internal + PDB resistance sag,
    I^2*R heat loss, and Peukert capacity exponent.
    """
    cap_total_ah = n_parallel * pack_cap_ah
    r_total = (pack_ir_ohm / n_parallel) + pdb_r_ohm
    soc = 1.0
    t_s = 0.0
    ah_used = 0.0
    wh_delivered = 0.0
    wh_loss_ir = 0.0
    trace: list[dict[str, float]] = []
    stop_reason = "dod_limit"
    min_twr = 99.0
    min_v_pack = 99.0
    max_i_bus = 0.0
    max_c_rate = 0.0

    # Mission profile segments: climb 33s -> outbound 300s -> hover/loiter -> return 300s -> descent 50s
    # Note: we integrate forward in time; for mission_profile we inject climb/cruise/loiter/return/descent
    while t_s < 10800.0:
        v_ocv = n_cells * ocv_per_cell(soc)

        if mission_profile:
            if t_s < 34.0:
                seg = "climb"
                fp = forward_flight_power(prop_sys, mtow_kg, 0.0, rho, v_ocv * 0.96, cd_a_m2, g, v_climb=climb_rate_m_s)
            elif t_s < 334.0:
                seg = "cruise_out"
                fp = forward_flight_power(prop_sys, mtow_kg, cruise_speed_m_s, rho, v_ocv * 0.96, cd_a_m2, g)
            elif soc > dod_limit * 0.0 + (1.0 - dod_limit) + 0.14:
                seg = "hover_ops"
                fp = forward_flight_power(prop_sys, mtow_kg, 0.0, rho, v_ocv * 0.96, cd_a_m2, g)
            elif t_s < 10000.0 and soc > (1.0 - dod_limit) + 0.025:
                seg = "cruise_return"
                fp = forward_flight_power(prop_sys, mtow_kg, cruise_speed_m_s, rho, v_ocv * 0.96, cd_a_m2, g)
            else:
                seg = "descent"
                fp = forward_flight_power(prop_sys, mtow_kg, 0.0, rho, v_ocv * 0.96, cd_a_m2, g, v_climb=-descent_rate_m_s)
        else:
            seg = "hover"
            fp = forward_flight_power(prop_sys, mtow_kg, 0.0, rho, v_ocv * 0.96, cd_a_m2, g)

        p_load = fp["p_prop_bus_w"] + avionics_w

        # Solve quadratic for DC bus current: V_term * I = P_load, V_term = V_ocv - I * R_total
        disc = v_ocv ** 2 - 4.0 * r_total * p_load
        if disc <= 0.0:
            stop_reason = "voltage_collapse"
            break
        i_bus = (v_ocv - math.sqrt(disc)) / (2.0 * r_total)
        v_term = v_ocv - i_bus * r_total
        c_rate = i_bus / cap_total_ah
        p_ir = (i_bus ** 2) * r_total

        # Instantaneous max static thrust-to-weight ratio at current terminal voltage & density
        max_pt = solve_max_thrust_per_rotor(prop_sys, rho, v_term, modulation_limit=mod_limit)
        twr_inst = (6.0 * max_pt["t_max_n"]) / (mtow_kg * g)

        min_twr = min(min_twr, twr_inst)
        min_v_pack = min(min_v_pack, v_term)
        max_i_bus = max(max_i_bus, i_bus)
        max_c_rate = max(max_c_rate, c_rate)

        if len(trace) == 0 or int(t_s) % 30 == 0:
            trace.append(
                {
                    "time_s": t_s,
                    "time_min": t_s / 60.0,
                    "segment": seg,
                    "soc_pct": soc * 100.0,
                    "v_ocv_v": v_ocv,
                    "v_term_v": v_term,
                    "v_cell_v": v_term / n_cells,
                    "i_bus_a": i_bus,
                    "c_rate": c_rate,
                    "p_load_w": p_load,
                    "p_ir_loss_w": p_ir,
                    "twr_static": twr_inst,
                }
            )

        if v_term / n_cells <= v_cell_cutoff:
            stop_reason = "cell_voltage_cutoff"
            break
        if (1.0 - soc) >= dod_limit:
            stop_reason = "dod_limit"
            break

        # Peukert effective discharge (referenced to 1C nominal rating)
        peukert_factor = max(1.0, (max(0.05, c_rate)) ** (peukert_k - 1.0))
        d_ah = (i_bus * dt_s / 3600.0) * peukert_factor
        soc -= d_ah / cap_total_ah
        ah_used += i_bus * dt_s / 3600.0
        wh_delivered += p_load * dt_s / 3600.0
        wh_loss_ir += p_ir * dt_s / 3600.0
        t_s += dt_s

    return {
        "endurance_s": t_s,
        "endurance_min": t_s / 60.0,
        "stop_reason": stop_reason,
        "soc_end_pct": max(0.0, soc * 100.0),
        "ah_used": ah_used,
        "wh_delivered": wh_delivered,
        "wh_loss_ir": wh_loss_ir,
        "avg_power_w": (wh_delivered / (t_s / 3600.0)) if t_s > 0 else 0.0,
        "min_v_pack_v": min_v_pack,
        "min_v_cell_v": min_v_pack / n_cells,
        "max_i_bus_a": max_i_bus,
        "max_c_rate": max_c_rate,
        "eod_twr_static": min_twr,
        "trace": trace,
    }


def structural_arm_check(
    arm_radius_m: float,
    hub_radius_m: float,
    od_m: float,
    wall_m: float,
    e_mod_pa: float,
    allow_stress_pa: float,
    peak_rotor_thrust_n: float,
    pod_mass_kg: float,
    arm_linear_mass_kg_m: float,
    safety_factor_load: float = 1.5,
) -> dict[str, float]:
    """Cantilever CF tube bending stress, deflection, and 1st modal frequency check."""
    id_m = od_m - 2.0 * wall_m
    l_free = arm_radius_m - hub_radius_m
    inertia = (math.pi / 64.0) * (od_m ** 4 - id_m ** 4)
    c_outer = 0.5 * od_m
    load_n = peak_rotor_thrust_n * safety_factor_load
    m_root = load_n * l_free
    stress_pa = (m_root * c_outer) / inertia
    sf_stress = allow_stress_pa / stress_pa
    deflection_m = (load_n * (l_free ** 3)) / (3.0 * e_mod_pa * inertia)
    defl_pct = 100.0 * deflection_m / l_free

    # Rayleigh approximation for first cantilever bending natural frequency (Hz)
    m_beam = arm_linear_mass_kg_m * l_free
    m_eff = pod_mass_kg + 0.236 * m_beam
    k_tip = (3.0 * e_mod_pa * inertia) / (l_free ** 3)
    f_n_hz = (1.0 / (2.0 * math.pi)) * math.sqrt(k_tip / m_eff)

    return {
        "free_length_m": l_free,
        "id_m": id_m,
        "second_moment_m4": inertia,
        "design_limit_load_n": load_n,
        "root_bending_moment_nm": m_root,
        "root_bending_stress_mpa": stress_pa / 1e6,
        "allowable_stress_mpa": allow_stress_pa / 1e6,
        "stress_safety_factor": sf_stress,
        "tip_deflection_mm": deflection_m * 1e3,
        "tip_deflection_pct_len": defl_pct,
        "first_bending_freq_hz": f_n_hz,
    }


def compute_inertia_tensor(
    arm_radius_m: float,
    hub_radius_m: float,
    prop_z_m: float,
    batt_mass_kg: float,
    payload_mass_kg: float,
    bare_frame_kg: float,
    payload_mount_kg: float,
    avionics_kg: float,
    pod_mass_kg: float,
    arm_linear_mass_kg_m: float,
) -> dict[str, Any]:
    """
    Compute composite CG (z) and principal moments of inertia (Ixx, Iyy, Izz)
    in FLU/FRD body axes centered at hub geometric center (x,y = 0,0).
    """
    # Build discrete mass elements: (name, mass, x, y, z, ixx_loc, iyy_loc, izz_loc)
    elements: list[tuple[str, float, float, float, float, float, float, float]] = []

    # 6 arms (approx 0.76 m each from r=0.12 to r=0.88)
    l_arm = arm_radius_m - 0.12
    m_arm_each = arm_linear_mass_kg_m * l_arm
    m_arms_total = 6.0 * m_arm_each
    # Remaining bare frame (center plates, clamps, landing gear, canopy, folding joints)
    m_center_struct = max(0.5, bare_frame_kg - m_arms_total)

    # Center hub structure modeled as solid cylinder R=0.22, H=0.14
    r_h, h_h = hub_radius_m, 0.14
    elements.append(
        (
            "center_struct",
            m_center_struct,
            0.0,
            0.0,
            -0.04,
            m_center_struct * (3 * r_h ** 2 + h_h ** 2) / 12.0,
            m_center_struct * (3 * r_h ** 2 + h_h ** 2) / 12.0,
            0.5 * m_center_struct * (r_h ** 2),
        )
    )

    # 3x Battery packs arranged side-by-side in central bay (approx 0.30 x 0.22 x 0.12 m envelope)
    bx, by, bz = 0.22, 0.28, 0.12
    elements.append(
        (
            "battery_bank",
            batt_mass_kg,
            0.0,
            0.0,
            0.02,
            batt_mass_kg * (by ** 2 + bz ** 2) / 12.0,
            batt_mass_kg * (bx ** 2 + bz ** 2) / 12.0,
            batt_mass_kg * (bx ** 2 + by ** 2) / 12.0,
        )
    )

    # Avionics + PDB + Orin + RTK
    ax, ay, az = 0.18, 0.18, 0.08
    elements.append(
        (
            "avionics",
            avionics_kg,
            0.0,
            0.0,
            0.09,
            avionics_kg * (ay ** 2 + az ** 2) / 12.0,
            avionics_kg * (ax ** 2 + az ** 2) / 12.0,
            avionics_kg * (ax ** 2 + ay ** 2) / 12.0,
        )
    )

    # Payload mount
    elements.append(
        ("payload_mount", payload_mount_kg, 0.0, 0.0, -0.10, 0.004, 0.004, 0.007)
    )

    # Slung 10 kg payload (box 0.30 x 0.30 x 0.25 m centered below belly)
    if payload_mass_kg > 0.0:
        px, py, pz = 0.30, 0.30, 0.25
        elements.append(
            (
                "payload",
                payload_mass_kg,
                0.0,
                0.0,
                -0.23,
                payload_mass_kg * (py ** 2 + pz ** 2) / 12.0,
                payload_mass_kg * (px ** 2 + pz ** 2) / 12.0,
                payload_mass_kg * (px ** 2 + py ** 2) / 12.0,
            )
        )

    # 6 arms + 6 motor/prop/ESC pods at PX4 Hexa-X angles: +30, -30, +90, -90, +150, -150 deg
    angles_deg = [30.0, -30.0, 90.0, -90.0, 150.0, -150.0]
    r_arm_mid = 0.5 * (0.12 + arm_radius_m)
    i_arm_trans = (1.0 / 12.0) * m_arm_each * (l_arm ** 2)
    for k, ang_d in enumerate(angles_deg):
        ang = math.radians(ang_d)
        ca, sa = math.cos(ang), math.sin(ang)
        # Arm local inertia rotated by ang around z
        ixx_a = i_arm_trans * (sa ** 2)
        iyy_a = i_arm_trans * (ca ** 2)
        elements.append(
            (f"arm_{k}", m_arm_each, r_arm_mid * ca, r_arm_mid * sa, 0.04, ixx_a, iyy_a, i_arm_trans)
        )
        # Motor + prop + ESC pod
        elements.append(
            (f"pod_{k}", pod_mass_kg, arm_radius_m * ca, arm_radius_m * sa, prop_z_m, 0.005, 0.005, 0.008)
        )

    total_mass = sum(e[1] for e in elements)
    cg_x = sum(e[1] * e[2] for e in elements) / total_mass
    cg_y = sum(e[1] * e[3] for e in elements) / total_mass
    cg_z = sum(e[1] * e[4] for e in elements) / total_mass

    ixx = sum(e[5] + e[1] * ((e[3] - cg_y) ** 2 + (e[4] - cg_z) ** 2) for e in elements)
    iyy = sum(e[6] + e[1] * ((e[2] - cg_x) ** 2 + (e[4] - cg_z) ** 2) for e in elements)
    izz = sum(e[7] + e[1] * ((e[2] - cg_x) ** 2 + (e[3] - cg_y) ** 2) for e in elements)

    return {
        "total_mass_kg": total_mass,
        "cg_m": [cg_x, cg_y, cg_z],
        "ixx_kg_m2": ixx,
        "iyy_kg_m2": iyy,
        "izz_kg_m2": izz,
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    p = load_research_params()
    g = p["gravity_accel"]
    p0 = p["isa_sea_level_pressure_pa"]
    t0 = p["isa_sea_level_temp_k"]
    rho_sl = p["isa_sea_level_density"]

    # Airframe & avionics mass budgets (from validated buckets)
    payload_target = p["payload_mass_target"]
    arm_radius_m = p["arm_radius_m"]
    hub_radius_m = p["center_hub_radius_m"]
    bare_frame_kg = p["bare_frame_structure_mass_kg"]
    payload_mount_kg = p["payload_mount_mass_kg"]
    avionics_mass_kg = (
        p["fc_cube_orange_plus_mass_kg"]
        + p["gnss_dual_here4_mass_kg"]
        + p["companion_orin_nx_mass_kg"]
        + p["telemetry_rfd868x_ind_mass_kg"]
        + p["datalink_siyi_hm30_mass_kg"]
        + p["misc_avionics_wiring_sensors_mass_kg"]
    )
    avionics_power_w = (
        p["fc_cube_orange_plus_power_w"]
        + p["gnss_dual_here4_power_w"]
        + p["companion_orin_nx_power_w"]
        + p["telemetry_rfd868x_ind_power_w"]
        + p["datalink_siyi_hm30_power_w"]
        + p["misc_avionics_power_w"]
    )
    cd_a_m2 = p["airframe_drag_coeff_cd"] * p["frontal_area_m2"]
    n_cells = int(p["px4_battery_cells_series"])
    n_parallel = int(p["parallel_pack_count_baseline"])
    pack_cap_ah = p["tattu_12s_33ah_capacity_ah"]
    pack_mass_kg = p["tattu_12s_33ah_pack_mass_kg"]
    pack_ir_ohm = p["pack_internal_resistance_est_ohm"]
    pdb_r_ohm = p["pdb_wiring_resistance_ohm"]
    peukert_k = p["peukert_exponent"]
    dod_nom = p["usable_dod_nominal"]
    dod_cons = p["usable_dod_conservative"]
    v_cell_cutoff = p["cell_cutoff_voltage_v"]
    v_nom_bus = p["tattu_12s_33ah_nominal_voltage_v"]

    # 1. Calibrate all 3 propulsion candidates directly from published datasheets
    p80 = calibrate_propulsion(
        "P80_III_KV100_G30x10.5",
        P80_III_G30_BENCH,
        prop_diam_m=p["g30x105_diameter_m"],
        kv_rpm_v=100.0,
        rm_ohm=p["p80_iii_kv100_rm_ohm"],
        io_a=p["p80_iii_kv100_io_a"],
        i_max_a=p["p80_iii_kv100_i_max_a"],
        p_max_w=p["p80_iii_kv100_p_max_w"],
        motor_mass_kg=p["p80_iii_kv100_mass"],
        esc_mass_kg=p["flame_80a_12s_mass_kg"],
        prop_mass_kg=p["g30x105_assembly_mass_kg"],
        g=g,
        rho_ref=rho_sl,
    )
    u12 = calibrate_propulsion(
        "U12_II_KV120_G30x10.5",
        U12_II_G30_BENCH,
        prop_diam_m=p["g30x105_diameter_m"],
        kv_rpm_v=120.0,
        rm_ohm=p["u12_ii_kv120_rm_ohm"],
        io_a=1.5,
        i_max_a=95.0,
        p_max_w=4560.0,
        motor_mass_kg=p["u12_ii_kv120_mass_kg"],
        esc_mass_kg=0.145,  # 100-120A HV ESC allowance
        prop_mass_kg=p["g30x105_assembly_mass_kg"],
        g=g,
        rho_ref=rho_sl,
    )
    u13 = calibrate_propulsion(
        "U13_II_KV130_G32x11",
        U13_II_G32_BENCH,
        prop_diam_m=p["g32x11_diameter_m"],
        kv_rpm_v=130.0,
        rm_ohm=p["u13_ii_kv130_rm_ohm"],
        io_a=1.5,
        i_max_a=118.0,
        p_max_w=5659.0,
        motor_mass_kg=p["u13_ii_kv130_mass_kg"],
        esc_mass_kg=0.175,  # 120-150A HV ESC allowance
        prop_mass_kg=p["g32x11_assembly_mass_kg"],
        g=g,
        rho_ref=rho_sl,
    )

    for sys_obj in (p80, u12, u13):
        sys_obj["mod_limit"] = calibrate_modulation_limit(sys_obj)

    # Save P80 calibration CSV
    write_csv(OUTPUT_DIR / "propulsion_calibration.csv", p80["bench_points"])

    # 2. Baseline mass breakdown (P80 III KV100 + 12S3P Tattu 33 Ah)
    batt_mass_kg = n_parallel * pack_mass_kg
    prop_mass_total_kg = 6.0 * p80["pod_mass_kg"]
    empty_mass_kg = prop_mass_total_kg + bare_frame_kg + payload_mount_kg + avionics_mass_kg
    mtow_kg = empty_mass_kg + batt_mass_kg + payload_target
    batt_energy_wh = n_parallel * p["tattu_12s_33ah_energy_wh"]

    # 3. Baseline hover & max thrust across 5 India atmospheric cases
    atm_cases = [
        ("ISA_MSL_15C", 0.0, t0),
        ("Delhi_216m_45C", p["delhi_elevation_m"], p["delhi_hot_day_temp_k"]),
        ("Hyderabad_536m_42C", p["hyderabad_elevation_m"], p["hyderabad_hot_day_temp_k"]),
        ("Bengaluru_920m_34C", p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"]),
        ("HighAlt_2000m_17C", p["high_altitude_design_envelope_m"], 290.15),
    ]

    atm_results: list[dict[str, Any]] = []
    for label, alt_m, temp_k in atm_cases:
        press_pa, rho = air_density(alt_m, temp_k, p0, t0, g)
        t_rotor_hover = (mtow_kg * g) / 6.0
        hov = solve_hover_point(p80, t_rotor_hover, rho, v_nom_bus, esc_eff=0.98)
        mx_nom = solve_max_thrust_per_rotor(p80, rho, v_nom_bus, modulation_limit=p80["mod_limit"])
        sim80 = simulate_discharge(
            p80, p80["mod_limit"], mtow_kg, rho, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        sim85 = simulate_discharge(
            p80, p80["mod_limit"], mtow_kg, rho, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_nom, v_cell_cutoff, g, cd_a_m2
        )
        atm_results.append(
            {
                "case": label,
                "altitude_m": alt_m,
                "temp_k": temp_k,
                "temp_c": round(temp_k - 273.15, 1),
                "pressure_pa": round(press_pa, 1),
                "density_kg_m3": round(rho, 4),
                "hover_rpm": round(hov["rpm"], 1),
                "hover_power_total_w": round(6.0 * hov["p_bus_w"] + avionics_power_w, 1),
                "hover_eff_gf_w": round((mtow_kg * 1000.0) / (6.0 * hov["p_bus_w"]), 2),
                "twr_nominal_v": round((6.0 * mx_nom["t_max_n"]) / (mtow_kg * g), 3),
                "twr_eod_80dod": round(sim80["eod_twr_static"], 3),
                "endurance_hover_80dod_min": round(sim80["endurance_min"], 2),
                "endurance_hover_85dod_min": round(sim85["endurance_min"], 2),
                "stop_reason_85dod": sim85["stop_reason"],
            }
        )

    # 4. Forward-flight power polar (ISA MSL)
    speed_polar: list[dict[str, float]] = []
    for spd_i in range(0, 21):
        spd = float(spd_i)
        fp = forward_flight_power(p80, mtow_kg, spd, rho_sl, v_nom_bus, cd_a_m2, g)
        p_tot = fp["p_prop_bus_w"] + avionics_power_w
        end_80_min = (batt_energy_wh * dod_cons * 0.97 / p_tot) * 60.0
        rng_80_km = (spd * (end_80_min * 60.0)) / 1000.0
        speed_polar.append(
            {
                "speed_m_s": spd,
                "tilt_deg": round(fp["tilt_deg"], 2),
                "drag_n": round(fp["drag_n"], 2),
                "p_induced_w": round(fp["p_induced_w"], 1),
                "p_profile_w": round(fp["p_profile_w"], 1),
                "p_parasitic_w": round(fp["p_parasitic_w"], 1),
                "p_prop_bus_w": round(fp["p_prop_bus_w"], 1),
                "p_total_w": round(p_tot, 1),
                "est_endurance_80dod_min": round(end_80_min, 2),
                "est_range_80dod_km": round(rng_80_km, 2),
                "specific_range_wh_per_km": round((p_tot / max(0.5, spd)) / 3.6, 2) if spd > 0 else 0.0,
            }
        )
    write_csv(OUTPUT_DIR / "sweep_speed_polar.csv", speed_polar)
    best_end_pt = min(speed_polar, key=lambda r: r["p_total_w"])
    best_rng_pt = max(speed_polar[1:], key=lambda r: r["est_range_80dod_km"])

    # 5. Full time-stepped mission profile (80% and 85% DoD)
    mission_80 = simulate_discharge(
        p80, p80["mod_limit"], mtow_kg, rho_sl, n_cells, n_parallel, pack_cap_ah,
        pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff,
        g, cd_a_m2, mission_profile=True,
        cruise_speed_m_s=p["design_cruise_speed"],
        climb_rate_m_s=p["design_climb_rate"],
        descent_rate_m_s=p["design_descent_rate"],
    )
    mission_85 = simulate_discharge(
        p80, p80["mod_limit"], mtow_kg, rho_sl, n_cells, n_parallel, pack_cap_ah,
        pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_nom, v_cell_cutoff,
        g, cd_a_m2, mission_profile=True,
        cruise_speed_m_s=p["design_cruise_speed"],
        climb_rate_m_s=p["design_climb_rate"],
        descent_rate_m_s=p["design_descent_rate"],
    )
    write_csv(OUTPUT_DIR / "mission_discharge.csv", mission_85["trace"])

    # 6. Payload sweep (0 to 16 kg) at ISA MSL & Bengaluru Summer
    _, rho_blr = air_density(p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"], p0, t0, g)
    payload_sweep: list[dict[str, Any]] = []
    for pl in [0, 2, 4, 6, 8, 10, 12, 14, 16]:
        w_tot = empty_mass_kg + batt_mass_kg + pl
        s_sl_80 = simulate_discharge(
            p80, p80["mod_limit"], w_tot, rho_sl, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        s_sl_85 = simulate_discharge(
            p80, p80["mod_limit"], w_tot, rho_sl, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_nom, v_cell_cutoff, g, cd_a_m2
        )
        s_blr_80 = simulate_discharge(
            p80, p80["mod_limit"], w_tot, rho_blr, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        mx_sl = solve_max_thrust_per_rotor(p80, rho_sl, v_nom_bus, modulation_limit=p80["mod_limit"])
        payload_sweep.append(
            {
                "payload_kg": pl,
                "mtow_kg": round(w_tot, 2),
                "twr_nom_sl": round((6.0 * mx_sl["t_max_n"]) / (w_tot * g), 3),
                "twr_eod_sl_80": round(s_sl_80["eod_twr_static"], 3),
                "hover_power_sl_w": round(s_sl_80["avg_power_w"], 1),
                "endurance_sl_80_min": round(s_sl_80["endurance_min"], 2),
                "endurance_sl_85_min": round(s_sl_85["endurance_min"], 2),
                "endurance_blr_80_min": round(s_blr_80["endurance_min"], 2),
            }
        )
    write_csv(OUTPUT_DIR / "sweep_payload.csv", payload_sweep)

    # 7. Altitude sweep (0 to 3500 m, ISA vs Hot +15 C)
    alt_sweep: list[dict[str, Any]] = []
    for alt in range(0, 3600, 500):
        t_isa = t0 - LAPSE_RATE * alt
        _, rho_isa = air_density(float(alt), t_isa, p0, t0, g)
        _, rho_hot = air_density(float(alt), t_isa + 15.0, p0, t0, g)
        s_isa = simulate_discharge(
            p80, p80["mod_limit"], mtow_kg, rho_isa, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        s_hot = simulate_discharge(
            p80, p80["mod_limit"], mtow_kg, rho_hot, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        mx_hot = solve_max_thrust_per_rotor(p80, rho_hot, v_nom_bus, modulation_limit=p80["mod_limit"])
        alt_sweep.append(
            {
                "altitude_m": alt,
                "rho_isa": round(rho_isa, 4),
                "rho_isa_plus_15c": round(rho_hot, 4),
                "endurance_isa_80_min": round(s_isa["endurance_min"], 2),
                "endurance_hot15_80_min": round(s_hot["endurance_min"], 2),
                "twr_nom_hot15": round((6.0 * mx_hot["t_max_n"]) / (mtow_kg * g), 3),
                "twr_eod_hot15_80": round(s_hot["eod_twr_static"], 3),
            }
        )
    write_csv(OUTPUT_DIR / "sweep_altitude.csv", alt_sweep)

    # 8. Propulsion trade study (12S3P 33 Ah, 10 kg payload)
    prop_trade: list[dict[str, Any]] = []
    for sys_obj in (p80, u12, u13):
        w_tot = 6.0 * sys_obj["pod_mass_kg"] + bare_frame_kg + payload_mount_kg + avionics_mass_kg + batt_mass_kg + payload_target
        s80 = simulate_discharge(
            sys_obj, sys_obj["mod_limit"], w_tot, rho_sl, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        s85 = simulate_discharge(
            sys_obj, sys_obj["mod_limit"], w_tot, rho_sl, n_cells, n_parallel, pack_cap_ah,
            pack_ir_ohm, pdb_r_ohm, peukert_k, avionics_power_w, dod_nom, v_cell_cutoff, g, cd_a_m2
        )
        mx = solve_max_thrust_per_rotor(sys_obj, rho_sl, v_nom_bus, modulation_limit=sys_obj["mod_limit"])
        hov = solve_hover_point(sys_obj, (w_tot * g) / 6.0, rho_sl, v_nom_bus, esc_eff=0.98)
        prop_trade.append(
            {
                "system": sys_obj["name"],
                "mtow_kg": round(w_tot, 2),
                "propulsion_mass_kg": round(6.0 * sys_obj["pod_mass_kg"], 2),
                "hover_fm": round(sys_obj["hover_fm"], 3),
                "k_f_n_s2": sys_obj["k_f_n_s2"],
                "moment_constant_m": round(sys_obj["moment_constant_m"], 4),
                "r2_kf": round(sys_obj["r2_kf"], 5),
                "hover_power_w": round(6.0 * hov["p_bus_w"] + avionics_power_w, 1),
                "hover_eff_gf_w": round((w_tot * 1000.0) / (6.0 * hov["p_bus_w"]), 2),
                "twr_nom_sl": round((6.0 * mx["t_max_n"]) / (w_tot * g), 3),
                "twr_eod_80": round(s80["eod_twr_static"], 3),
                "endurance_80dod_min": round(s80["endurance_min"], 2),
                "endurance_85dod_min": round(s85["endurance_min"], 2),
                "tip_gap_m": round(arm_radius_m - sys_obj["prop_diam_m"], 3),
                "tip_gap_pct_d": round(100.0 * (arm_radius_m - sys_obj["prop_diam_m"]) / sys_obj["prop_diam_m"], 1),
            }
        )

    # 9. Battery configuration trade study (on P80 III KV100, 10 kg payload)
    batt_configs = [
        ("12S2P_Tattu_33Ah", 2, 33.0, 4.866, 0.036, 44.4),
        ("12S3P_Tattu_30Ah", 3, 30.0, 4.900, 0.040, 44.4),
        ("12S3P_Tattu_33Ah_BASELINE", 3, 33.0, 4.866, 0.036, 44.4),
        ("12S4P_Tattu_25Ah", 4, 25.0, 3.788, 0.045, 44.4),
        ("12S4P_Tattu_33Ah", 4, 33.0, 4.866, 0.036, 44.4),
        ("12S20P_Molicel_P50B_est", 20, 5.0, 1.005, 0.154, 43.2),  # 12*71g=852g cells + 18% pack overhead = 1.005 kg/string
    ]
    batt_trade: list[dict[str, Any]] = []
    for label, np_, cap_ah, m_unit, ir_unit, v_n in batt_configs:
        m_b = np_ * m_unit
        e_wh = np_ * cap_ah * v_n
        w_tot = empty_mass_kg + m_b + payload_target
        s80 = simulate_discharge(
            p80, p80["mod_limit"], w_tot, rho_sl, n_cells, np_, cap_ah,
            ir_unit, pdb_r_ohm, peukert_k, avionics_power_w, dod_cons, v_cell_cutoff, g, cd_a_m2
        )
        s85 = simulate_discharge(
            p80, p80["mod_limit"], w_tot, rho_sl, n_cells, np_, cap_ah,
            ir_unit, pdb_r_ohm, peukert_k, avionics_power_w, dod_nom, v_cell_cutoff, g, cd_a_m2
        )
        mx = solve_max_thrust_per_rotor(p80, rho_sl, v_n, modulation_limit=p80["mod_limit"])
        batt_trade.append(
            {
                "config": label,
                "battery_mass_kg": round(m_b, 2),
                "nominal_energy_wh": round(e_wh, 1),
                "pack_wh_kg": round(e_wh / m_b, 1),
                "mtow_kg": round(w_tot, 2),
                "twr_nom_sl": round((6.0 * mx["t_max_n"]) / (w_tot * g), 3),
                "twr_eod_80": round(s80["eod_twr_static"], 3),
                "endurance_80dod_min": round(s80["endurance_min"], 2),
                "endurance_85dod_min": round(s85["endurance_min"], 2),
                "max_c_rate": round(s80["max_c_rate"], 2),
            }
        )

    # 10. Structural check on baseline 40x2 mm T700 CF arm
    struct = structural_arm_check(
        arm_radius_m=arm_radius_m,
        hub_radius_m=hub_radius_m,
        od_m=p["arm_tube_od_m"],
        wall_m=p["arm_tube_wall_m"],
        e_mod_pa=p["t700_composite_modulus_pa"],
        allow_stress_pa=p["t700_composite_allowable_stress_pa"],
        peak_rotor_thrust_n=p80["t_max_bench_n"],
        pod_mass_kg=p80["pod_mass_kg"],
        arm_linear_mass_kg_m=p["arm_tube_linear_mass_kg_m"],
        safety_factor_load=1.5,
    )

    # 11. Inertia tensor (loaded 10 kg & empty 0 kg)
    inertia_loaded = compute_inertia_tensor(
        arm_radius_m, hub_radius_m, p["prop_hub_z_offset_m"],
        batt_mass_kg, payload_target, bare_frame_kg, payload_mount_kg,
        avionics_mass_kg, p80["pod_mass_kg"], p["arm_tube_linear_mass_kg_m"],
    )
    inertia_empty = compute_inertia_tensor(
        arm_radius_m, hub_radius_m, p["prop_hub_z_offset_m"],
        batt_mass_kg, 0.0, bare_frame_kg, payload_mount_kg,
        avionics_mass_kg, p80["pod_mass_kg"], p["arm_tube_linear_mass_kg_m"],
    )

    # 12. PX4 & Gazebo Harmonic simulation export parameters
    hover_sl = solve_hover_point(p80, (mtow_kg * g) / 6.0, rho_sl, v_nom_bus, esc_eff=0.98)
    mx_full_charge = solve_max_thrust_per_rotor(p80, rho_sl, 50.4, modulation_limit=p80["mod_limit"])
    mx_nom_bus = solve_max_thrust_per_rotor(p80, rho_sl, v_nom_bus, modulation_limit=p80["mod_limit"])
    mpc_thr_hover = (mtow_kg * g) / (6.0 * mx_nom_bus["t_max_n"])
    # One-motor-out static thrust check (5 healthy motors — note: Hexa-X can hold altitude if
    # remaining 5 motors produce >= W, though yaw authority requires shedding opposite motor -> quad!)
    omo_5_twr = (5.0 * mx_nom_bus["t_max_n"]) / (mtow_kg * g)
    omo_4_twr = (4.0 * mx_nom_bus["t_max_n"]) / (mtow_kg * g)

    # 1P blade excitation vs arm first bending frequency
    max_1p_hz = mx_full_charge["omega_max_rad_s"] / (2.0 * math.pi)
    hover_1p_hz = hover_sl["omega_rad_s"] / (2.0 * math.pi)

    results = {
        "baseline_summary": {
            "configuration": "Flat Hexa-X | 6x T-Motor P80 III KV100 + G30x10.5 + FLAME 80A 12S V2.0 | 12S3P Tattu 33 Ah Semi-Solid",
            "india_category": "DGCA Medium UAS (>25 kg to <=150 kg)",
            "wpc_rf_bands_mhz": ["865-867 (telemetry)", "2400-2483.5 (backup RC)", "5725-5875 (HD video/C2)"],
            "uses_915_mhz": False,
            "payload_kg": payload_target,
            "mtow_kg": round(mtow_kg, 3),
            "empty_with_battery_kg": round(mtow_kg - payload_target, 3),
            "battery_mass_kg": round(batt_mass_kg, 3),
            "battery_energy_wh": round(batt_energy_wh, 1),
            "battery_mass_fraction": round(batt_mass_kg / mtow_kg, 4),
            "payload_mass_fraction": round(payload_target / mtow_kg, 4),
            "wheelbase_m": round(2.0 * arm_radius_m, 3),
            "tip_to_tip_outer_diam_m": round(2.0 * arm_radius_m + p["g30x105_diameter_m"], 3),
            "rotor_tip_clearance_m": round(arm_radius_m - p["g30x105_diameter_m"], 3),
            "rotor_tip_clearance_pct_d": round(100.0 * (arm_radius_m - p["g30x105_diameter_m"]) / p["g30x105_diameter_m"], 2),
            "disk_loading_kg_m2": round(mtow_kg / (6.0 * p80["disk_area_m2"]), 2),
            "disk_loading_n_m2": round((mtow_kg * g) / (6.0 * p80["disk_area_m2"]), 1),
            "hover_power_sl_total_w": round(6.0 * hover_sl["p_bus_w"] + avionics_power_w, 1),
            "hover_power_sl_prop_w": round(6.0 * hover_sl["p_bus_w"], 1),
            "avionics_power_w": round(avionics_power_w, 1),
            "hover_eff_gf_per_w": round((mtow_kg * 1000.0) / (6.0 * hover_sl["p_bus_w"]), 2),
            "hover_rpm_sl": round(hover_sl["rpm"], 1),
            "hover_current_per_motor_a": round(hover_sl["i_bus_a"], 2),
            "hover_bus_current_a": round((6.0 * hover_sl["p_bus_w"] + avionics_power_w) / v_nom_bus, 2),
            "twr_nominal_v_sl": round((6.0 * mx_nom_bus["t_max_n"]) / (mtow_kg * g), 3),
            "twr_full_charge_50_4v_sl": round((6.0 * mx_full_charge["t_max_n"]) / (mtow_kg * g), 3),
            "omo_5_motor_twr_nom": round(omo_5_twr, 3),
            "omo_4_motor_twr_nom_symmetric": round(omo_4_twr, 3),
            "endurance_hover_sl_80dod_min": round(atm_results[0]["endurance_hover_80dod_min"], 2),
            "endurance_hover_sl_85dod_min": round(atm_results[0]["endurance_hover_85dod_min"], 2),
            "endurance_mission_sl_80dod_min": round(mission_80["endurance_min"], 2),
            "endurance_mission_sl_85dod_min": round(mission_85["endurance_min"], 2),
            "best_endurance_speed_m_s": best_end_pt["speed_m_s"],
            "best_endurance_power_w": best_end_pt["p_total_w"],
            "best_range_speed_m_s": best_rng_pt["speed_m_s"],
            "best_range_80dod_km": best_rng_pt["est_range_80dod_km"],
            "target_45min_met_80dod_hover": atm_results[0]["endurance_hover_80dod_min"] >= 45.0,
            "target_45min_met_85dod_hover": atm_results[0]["endurance_hover_85dod_min"] >= 45.0,
            "target_45min_met_85dod_mission": mission_85["endurance_min"] >= 45.0,
        },
        "mass_breakdown_kg": {
            "payload": round(payload_target, 3),
            "battery_3x_12s_33ah": round(batt_mass_kg, 3),
            "motors_6x_p80_iii": round(6.0 * p80["motor_mass_kg"], 3),
            "escs_6x_flame_80a": round(6.0 * p80["esc_mass_kg"], 3),
            "props_6x_g30x105": round(6.0 * p80["prop_mass_kg"], 3),
            "airframe_bare_cf": round(bare_frame_kg, 3),
            "payload_mount": round(payload_mount_kg, 3),
            "avionics_wiring_sensors": round(avionics_mass_kg, 3),
        },
        "propulsion_calibration_p80": {
            "k_f_n_s2": p80["k_f_n_s2"],
            "k_q_nm_s2": p80["k_q_nm_s2"],
            "moment_constant_m": p80["moment_constant_m"],
            "c_t_nondim": p80["c_t"],
            "c_q_nondim": p80["c_q"],
            "r2_kf": p80["r2_kf"],
            "r2_kq": p80["r2_kq"],
            "hover_figure_of_merit": p80["hover_fm"],
            "kappa_effective": p80["kappa_eff"],
            "calibrated_mod_limit": p80["mod_limit"],
        },
        "atmosphere_envelope": atm_results,
        "mission_80dod_summary": {k: v for k, v in mission_80.items() if k != "trace"},
        "mission_85dod_summary": {k: v for k, v in mission_85.items() if k != "trace"},
        "propulsion_trade_study": prop_trade,
        "battery_trade_study": batt_trade,
        "structural_check": {
            **struct,
            "hover_1p_freq_hz": round(hover_1p_hz, 2),
            "max_1p_freq_hz": round(max_1p_hz, 2),
            "freq_ratio_fn_over_hover_1p": round(struct["first_bending_freq_hz"] / hover_1p_hz, 2),
        },
        "inertia_loaded": inertia_loaded,
        "inertia_empty": inertia_empty,
        "px4_gazebo_params": {
            "SYS_AUTOSTART": int(p["px4_sys_autostart_hexa_x"]),
            "arm_radius_m": arm_radius_m,
            "prop_diam_m": p["g30x105_diameter_m"],
            "prop_z_offset_m": p["prop_hub_z_offset_m"],
            "motorConstant": p80["k_f_n_s2"],
            "momentConstant": p80["moment_constant_m"],
            "maxRotVelocity": mx_full_charge["omega_max_rad_s"],
            "rotorDragCoefficient": p["gazebo_rotor_drag_coeff"],
            "rollingMomentCoefficient": p["gazebo_rolling_moment_coeff"],
            "timeConstantUp": p["gazebo_time_constant_up_s"],
            "timeConstantDown": p["gazebo_time_constant_down_s"],
            "MPC_THR_HOVER": round(mpc_thr_hover, 4),
            "MPC_THR_MIN": p["px4_mpc_thr_min"],
            "MPC_THR_MAX": p["px4_mpc_thr_max"],
            "MPC_TILTMAX_AIR_DEG": round(math.degrees(p["px4_mpc_tiltmax_air_rad"]), 1),
            "BAT1_N_CELLS": n_cells,
            "BAT1_CAPACITY_MAH": int(n_parallel * pack_cap_ah * 1000.0),
            "BAT1_V_CHARGED": 4.20,
            "BAT1_V_EMPTY": v_cell_cutoff,
            "BAT1_R_INTERNAL": round(pack_ir_ohm / n_parallel, 4),
            "CA_MC_R_CT_MAX_N": round(mx_nom_bus["t_max_n"], 2),
            "sim_update_rate_hz": int(p["gazebo_sim_update_rate_hz"]),
            "ros2_uxrce_dds_hz": int(p["ros2_uxrce_dds_baud_or_eth_hz"]),
        },
    }

    (OUTPUT_DIR / "model_results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    # Clean stdout engineering summary
    b = results["baseline_summary"]
    print("=" * 72)
    print("HEXACOPTER FIRST-PRINCIPLES DIGITAL TWIN — CONVERGED BASELINE")
    print("=" * 72)
    print(f"Configuration:          {b['configuration']}")
    print(f"India Category:         {b['india_category']} (915 MHz used: {b['uses_915_mhz']})")
    print(f"MTOW / Empty+Batt:      {b['mtow_kg']:.2f} kg / {b['empty_with_battery_kg']:.2f} kg (Payload {b['payload_kg']:.1f} kg)")
    print(f"Battery Bank:           {b['battery_mass_kg']:.2f} kg | {b['battery_energy_wh']:.1f} Wh ({100*b['battery_mass_fraction']:.1f}% MTOW)")
    print(f"Wheelbase / Outer D:    {b['wheelbase_m']:.3f} m / {b['tip_to_tip_outer_diam_m']:.3f} m (Tip gap {b['rotor_tip_clearance_m']:.3f} m = {b['rotor_tip_clearance_pct_d']:.1f}% D)")
    print(f"Hover Power (ISA MSL):  {b['hover_power_sl_total_w']:.1f} W ({b['hover_eff_gf_per_w']:.2f} gf/W @ {b['hover_rpm_sl']:.0f} RPM, {b['hover_bus_current_a']:.1f} A bus)")
    print(f"TWR (44.4 V / 50.4 V):  {b['twr_nominal_v_sl']:.2f}:1 / {b['twr_full_charge_50_4v_sl']:.2f}:1 | OMO-5: {b['omo_5_motor_twr_nom']:.2f}:1 | OMO-4: {b['omo_4_motor_twr_nom_symmetric']:.2f}:1")
    print(f"Hover Endurance (MSL):  {b['endurance_hover_sl_80dod_min']:.1f} min (80% DoD) | {b['endurance_hover_sl_85dod_min']:.1f} min (85% DoD)")
    print(f"Mission Endurance:      {b['endurance_mission_sl_80dod_min']:.1f} min (80% DoD) | {b['endurance_mission_sl_85dod_min']:.1f} min (85% DoD)")
    print(f"Optimal Speeds:         Endurance {b['best_endurance_speed_m_s']:.0f} m/s ({b['best_endurance_power_w']:.0f} W) | Range {b['best_range_speed_m_s']:.0f} m/s ({b['best_range_80dod_km']:.1f} km)")
    print(f"Motor Fit (P80+G30):    k_F={p80['k_f_n_s2']:.5e} N/(rad/s)^2 (R^2={p80['r2_kf']:.5f}), k_M/k_F={p80['moment_constant_m']:.4f} m, FM={p80['hover_fm']:.3f}")
    print(f"Arm Structure (40x2mm): sigma={struct['root_bending_stress_mpa']:.1f} MPa (SF={struct['stress_safety_factor']:.2f}), defl={struct['tip_deflection_mm']:.1f} mm ({struct['tip_deflection_pct_len']:.2f}%), f_n={struct['first_bending_freq_hz']:.1f} Hz")
    print(f"Inertia (loaded):       Ixx={inertia_loaded['ixx_kg_m2']:.3f}, Iyy={inertia_loaded['iyy_kg_m2']:.3f}, Izz={inertia_loaded['izz_kg_m2']:.3f} kg*m^2")
    print(f"45+ min target met?     80% DoD Hover={b['target_45min_met_80dod_hover']} | 85% DoD Hover={b['target_45min_met_85dod_hover']} | 85% DoD Mission={b['target_45min_met_85dod_mission']}")
    print("=" * 72)


if __name__ == "__main__":
    main()
