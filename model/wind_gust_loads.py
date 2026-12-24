#!/usr/bin/env python3
"""
Rev 2 Phase 2: Coupled Wind, 1-Cosine Gust, MIL-HDBK-1797 Dryden Turbulence,
Control Allocation Saturation, EOD Voltage Sag, Payload Mount & Combined Arm
Structural/Modal Load Model.

Pure Python 3 stdlib (zero external dependencies, deterministic seed).
"""

from __future__ import annotations

import csv
import json
import math
import random
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MODEL_DIR))

import hexacopter_model as hm  # reuse exact Rev 1 atmosphere & motor physics

RESEARCH_DIR = ROOT / "research"
OUT_DIR = ROOT / "outputs"

# Exact published 9-point T-Motor P80 III KV120 + G29x9.5 @ 12S (~47.7 V) bench table
# Source: https://www.tmotor.jp/
P80_III_KV120_G29_BENCH = [
    (40, 47.88, 3371, 6.60, 316, 2020),
    (46, 47.81, 4498, 9.72, 465, 2332),
    (52, 47.74, 5850, 13.90, 664, 2657),
    (58, 47.66, 7230, 18.52, 883, 2936),
    (64, 47.58, 8330, 22.86, 1088, 3149),
    (70, 47.48, 9632, 28.43, 1350, 3381),
    (82, 47.26, 12235, 40.64, 1921, 3792),
    (94, 46.99, 15086, 56.17, 2640, 4185),
    (100, 46.82, 16504, 65.18, 3052, 4371),
]


def load_all_research_params() -> dict[str, float]:
    params = hm.load_research_params()
    b8 = json.loads((RESEARCH_DIR / "bucket_8_rev2_upgrades.json").read_text(encoding="utf-8"))
    for entry in b8["parameters"]:
        params[entry["name"]] = float(entry["value"])
    return params


def wind_shear_speed(v10: float, z_m: float, alpha: float = 0.20) -> float:
    return v10 * ((max(1.0, z_m) / 10.0) ** alpha)


def dryden_params_low_alt(h_m: float, sigma_w_m_s: float) -> dict[str, float]:
    """MIL-HDBK-1797 low-altitude (< 304.8 m / 1000 ft) Dryden scale lengths & RMS intensities."""
    h_ft = max(10.0, h_m * 3.28084)
    l_w = h_m
    denom_l = (0.177 + 0.000823 * h_ft) ** 1.2
    denom_s = (0.177 + 0.000823 * h_ft) ** 0.4
    l_u = h_m / denom_l
    l_v = l_u
    sigma_u = sigma_w_m_s / denom_s
    sigma_v = sigma_u
    return {
        "h_m": h_m,
        "L_u_m": l_u,
        "L_v_m": l_v,
        "L_w_m": l_w,
        "sigma_u_m_s": sigma_u,
        "sigma_v_m_s": sigma_v,
        "sigma_w_m_s": sigma_w_m_s,
    }


def generate_dryden_60s(
    h_m: float,
    v_ref_m_s: float,
    sigma_w_m_s: float,
    span_m: float,
    duration_s: float = 60.0,
    dt_s: float = 0.01,
    seed: int = 42,
) -> list[dict[str, float]]:
    """
    Generate 60 s @ 100 Hz continuous 3D Dryden turbulence (u_g, v_g, w_g, p_g, q_g, r_g)
    superimposed with discrete 1-cosine horizontal (15 m/s) and vertical (+/-5 m/s) gusts.
    """
    rng = random.Random(seed)
    dp = dryden_params_low_alt(h_m, sigma_w_m_s)
    va = max(8.0, v_ref_m_s)
    n_steps = int(round(duration_s / dt_s))

    # First-order discrete shaping coefficients for u, v, w (variance-preserving AR(1)/AR(2))
    tau_u = dp["L_u_m"] / va
    tau_v = dp["L_v_m"] / va
    tau_w = dp["L_w_m"] / va
    au = math.exp(-dt_s / tau_u)
    av = math.exp(-dt_s / tau_v)
    aw = math.exp(-dt_s / tau_w)
    bu = dp["sigma_u_m_s"] * math.sqrt(max(0.0, 1.0 - au * au))
    bv = dp["sigma_v_m_s"] * math.sqrt(max(0.0, 1.0 - av * av))
    bw = dp["sigma_w_m_s"] * math.sqrt(max(0.0, 1.0 - aw * aw))

    # Rotational gust variance scaling (MIL-HDBK-1797 band-limited approximations)
    tau_r = max(0.08, (4.0 * span_m) / (math.pi * va))
    ap = math.exp(-dt_s / tau_r)
    sigma_p = dp["sigma_w_m_s"] * math.sqrt(0.8 / max(1.0, (dp["L_w_m"] / span_m) ** 0.333)) / span_m
    sigma_q = dp["sigma_w_m_s"] * (math.pi / (4.0 * span_m)) * 0.25
    sigma_r = dp["sigma_v_m_s"] * (math.pi / (4.0 * span_m)) * 0.20
    bp = sigma_p * math.sqrt(max(0.0, 1.0 - ap * ap))
    bq = sigma_q * math.sqrt(max(0.0, 1.0 - ap * ap))
    br = sigma_r * math.sqrt(max(0.0, 1.0 - ap * ap))

    ug = vg = wg = pg = qg = rg = 0.0
    series: list[dict[str, float]] = []

    for i in range(n_steps):
        t = i * dt_s
        ug = au * ug + bu * rng.gauss(0.0, 1.0)
        vg = av * vg + bv * rng.gauss(0.0, 1.0)
        wg = aw * wg + bw * rng.gauss(0.0, 1.0)
        pg = ap * pg + bp * rng.gauss(0.0, 1.0)
        qg = ap * qg + bq * rng.gauss(0.0, 1.0)
        rg = ap * rg + br * rng.gauss(0.0, 1.0)

        # Inject certification 1-cosine gusts:
        # 1) t in [12, 13.5] s: 15 m/s horizontal gust (Tg=1.5 s)
        # 2) t in [28, 31.0] s: 15 m/s horizontal gust (Tg=3.0 s)
        # 3) t in [42, 43.5] s: +5 m/s vertical updraft (Tg=1.5 s)
        # 4) t in [50, 51.5] s: -5 m/s vertical downdraft (Tg=1.5 s)
        g_h_1cos = 0.0
        g_w_1cos = 0.0
        if 12.0 <= t <= 13.5:
            g_h_1cos = 0.5 * 15.0 * (1.0 - math.cos(2.0 * math.pi * (t - 12.0) / 1.5))
        elif 28.0 <= t <= 31.0:
            g_h_1cos = 0.5 * 15.0 * (1.0 - math.cos(2.0 * math.pi * (t - 28.0) / 3.0))
        if 42.0 <= t <= 43.5:
            g_w_1cos = 0.5 * 5.0 * (1.0 - math.cos(2.0 * math.pi * (t - 42.0) / 1.5))
        elif 50.0 <= t <= 51.5:
            g_w_1cos = -0.5 * 5.0 * (1.0 - math.cos(2.0 * math.pi * (t - 50.0) / 1.5))

        series.append(
            {
                "time_s": t,
                "u_g": ug,
                "v_g": vg,
                "w_g": wg,
                "p_g": pg,
                "q_g": qg,
                "r_g": rg,
                "gust_h_1cos": g_h_1cos,
                "gust_w_1cos": g_w_1cos,
            }
        )
    return series


def hexa_control_allocation_peak_factor(
    t_coll_per_rotor_n: float,
    d_tau_roll_nm: float,
    d_tau_pitch_nm: float,
    d_tau_yaw_nm: float,
    arm_r_m: float,
    moment_const_m: float,
) -> float:
    """
    Exact Hexa-X 4x6 pseudo-inverse differential thrust allocation.
    Returns peak single-motor thrust (N) across the 6 upwind/downwind rotors.
    Rotor angles: +30(ccw), -150(cw), +90(cw), -90(ccw), +150(ccw), -30(cw).
    """
    angles_deg = [30.0, -150.0, 90.0, -90.0, 150.0, -30.0]
    signs = [1.0, -1.0, -1.0, 1.0, 1.0, -1.0]
    t_max = 0.0
    for ang_d, s in zip(angles_deg, signs):
        ang = math.radians(ang_d)
        px = arm_r_m * math.cos(ang)
        py = arm_r_m * math.sin(ang)
        # Pseudo-inverse of symmetric regular Hexa-X:
        # sum(px^2) = 3*R^2, sum(py^2) = 3*R^2, sum((s*km)^2) = 6*km^2
        df = (
            (py / (3.0 * arm_r_m ** 2)) * d_tau_roll_nm
            + (-px / (3.0 * arm_r_m ** 2)) * d_tau_pitch_nm
            + (s / (6.0 * max(1e-4, moment_const_m))) * d_tau_yaw_nm
        )
        t_max = max(t_max, t_coll_per_rotor_n + df)
    return t_max


def arm_combined_stress_modal(
    name: str,
    od_m: float,
    wall_m: float,
    rho_comp: float,
    e_mod_pa: float,
    g_mod_pa: float,
    sigma_allow_pa: float,
    tau_allow_pa: float,
    arm_radius_m: float,
    hub_radius_m: float,
    pod_mass_kg: float,
    peak_gust_rotor_thrust_n: float,
    inplane_drag_force_n: float,
    reaction_torque_nm: float,
    flapping_hub_moment_nm: float,
    load_factor: float = 1.5,
) -> dict[str, Any]:
    """
    Combined vertical bending (M_z), in-plane drag bending (M_y), and torsion (T_arm)
    with Von Mises AND Tsai-Hill equivalent failure index, plus tip deflection & 1st bending mode.
    """
    id_m = od_m - 2.0 * wall_m
    l_free = arm_radius_m - hub_radius_m
    area = (math.pi / 4.0) * (od_m ** 2 - id_m ** 2)
    linear_mass = area * rho_comp
    i_bend = (math.pi / 64.0) * (od_m ** 4 - id_m ** 4)
    j_polar = 2.0 * i_bend
    c_out = 0.5 * od_m

    # Factored limit loads
    mz_nm = (peak_gust_rotor_thrust_n * load_factor) * l_free
    my_nm = (inplane_drag_force_n * load_factor) * l_free
    m_res_nm = math.hypot(mz_nm, my_nm)
    t_arm_nm = (reaction_torque_nm + flapping_hub_moment_nm) * load_factor

    sigma_bend = (m_res_nm * c_out) / i_bend
    tau_tors = (t_arm_nm * c_out) / j_polar
    # Von Mises equivalent stress
    sigma_vm = math.sqrt(sigma_bend ** 2 + 3.0 * (tau_tors ** 2))
    sf_vm = sigma_allow_pa / sigma_vm

    # Tsai-Hill laminate failure index (conservative axial/shear interaction)
    fi_tsai_hill = (sigma_bend / sigma_allow_pa) ** 2 + (tau_tors / tau_allow_pa) ** 2
    sf_tsai_hill = 1.0 / math.sqrt(max(1e-12, fi_tsai_hill))

    # Tip deflection under combined resultant force
    f_res = math.hypot(peak_gust_rotor_thrust_n, inplane_drag_force_n) * load_factor
    defl_m = (f_res * (l_free ** 3)) / (3.0 * e_mod_pa * i_bend)
    defl_pct = 100.0 * defl_m / l_free

    # Torsional twist angle
    twist_deg = math.degrees((t_arm_nm * l_free) / (g_mod_pa * j_polar))

    # First cantilever bending mode (Rayleigh quotient)
    m_beam = linear_mass * l_free
    m_eff = pod_mass_kg + 0.236 * m_beam
    k_tip = (3.0 * e_mod_pa * i_bend) / (l_free ** 3)
    f_n_hz = (1.0 / (2.0 * math.pi)) * math.sqrt(k_tip / m_eff)

    return {
        "tube": name,
        "od_mm": round(od_m * 1e3, 1),
        "wall_mm": round(wall_m * 1e3, 1),
        "linear_mass_kg_m": round(linear_mass, 3),
        "arm_mass_delta_6x_kg": round(6.0 * (arm_radius_m - 0.12) * (linear_mass - 0.382), 3),
        "e_mod_gpa": round(e_mod_pa / 1e9, 1),
        "g_mod_gpa": round(g_mod_pa / 1e9, 1),
        "m_vertical_nm": round(mz_nm, 1),
        "m_inplane_nm": round(my_nm, 1),
        "t_torsion_nm": round(t_arm_nm, 1),
        "sigma_bend_mpa": round(sigma_bend / 1e6, 2),
        "tau_torsion_mpa": round(tau_tors / 1e6, 2),
        "sigma_von_mises_mpa": round(sigma_vm / 1e6, 2),
        "sf_von_mises": round(sf_vm, 2),
        "tsai_hill_fi": round(fi_tsai_hill, 5),
        "sf_tsai_hill": round(sf_tsai_hill, 2),
        "tip_deflection_mm": round(defl_m * 1e3, 2),
        "tip_deflection_pct": round(defl_pct, 2),
        "twist_deg": round(twist_deg, 2),
        "first_bending_freq_hz": round(f_n_hz, 1),
        "pass_fn_gt_50hz": f_n_hz > 50.0,
        "pass_sf_ge_3": min(sf_vm, sf_tsai_hill) >= 3.0,
        "pass_defl_lt_1_5pct": defl_pct < 1.5,
    }


def evaluate_gust_envelope_for_config(
    label: str,
    prop_sys: dict[str, Any],
    mod_limit: float,
    mtow_kg: float,
    n_cells: int,
    n_parallel: int,
    pack_cap_ah: float,
    pack_ir_ohm: float,
    pdb_r_ohm: float,
    esc_i_cont_a: float,
    esc_i_peak_a: float,
    avionics_w: float,
    arm_r_m: float,
    cd_a_side_m2: float,
    k_h: float,
    g: float,
    p0: float,
    t0: float,
    atm_cases: list[tuple[str, float, float]],
    gust_speed_m_s: float = 15.0,
    v_cell_eod_ocv: float = 3.60,
    v_cell_hard: float = 3.30,
    v_cell_cons: float = 3.50,
    use_payload_derating: bool = False,
) -> list[dict[str, Any]]:
    """Evaluate coupled 15 m/s monsoon gust response across all 5 Indian atmospheric cases."""
    r_total = (pack_ir_ohm / n_parallel) + pdb_r_ohm
    v_ocv_eod = n_cells * v_cell_eod_ocv
    rows: list[dict[str, Any]] = []

    for city, alt_m, temp_k in atm_cases:
        m_eff = mtow_kg
        pl_used = 10.0
        if use_payload_derating and (alt_m >= 900.0 or (temp_k - 273.15) >= 40.0):
            m_eff = mtow_kg - 2.5
            pl_used = 7.5

        _, rho = hm.air_density(alt_m, temp_k, p0, t0, g)
        w_n = m_eff * g
        # Estimate hover rotor speed for H-force
        hov = hm.solve_hover_point(prop_sys, w_n / 6.0, rho, n_cells * 3.7, esc_eff=0.98)
        f_drag_body = 0.5 * rho * cd_a_side_m2 * (gust_speed_m_s ** 2)
        f_h_rotors = 6.0 * k_h * hov["omega_rad_s"] * gust_speed_m_s
        f_drag_tot = f_drag_body + f_h_rotors
        theta_rad = math.atan2(f_drag_tot, w_n)
        t_coll_tot_n = math.sqrt(w_n ** 2 + f_drag_tot ** 2)

        # Transient gust-rejection differential torque (updraft + rotational gust disturbance)
        d_tau_roll = 18.0 * (gust_speed_m_s / 15.0)
        d_tau_pitch = 22.0 * (gust_speed_m_s / 15.0)
        d_tau_yaw = 4.5 * (gust_speed_m_s / 15.0)
        t_peak_motor_n = hexa_control_allocation_peak_factor(
            t_coll_tot_n / 6.0, d_tau_roll, d_tau_pitch, d_tau_yaw, arm_r_m, prop_sys["moment_constant_m"]
        )

        # Electrical load at EOD voltage (transient peak + collective)
        mx_eod = hm.solve_max_thrust_per_rotor(prop_sys, rho, v_ocv_eod * 0.94, modulation_limit=mod_limit)
        pt_coll = hm.solve_hover_point(prop_sys, t_coll_tot_n / 6.0, rho, v_ocv_eod * 0.94, esc_eff=0.96)
        pt_peak = hm.solve_hover_point(prop_sys, min(t_peak_motor_n, mx_eod["t_max_n"]), rho, v_ocv_eod * 0.94, esc_eff=0.96)

        # Total bus current during transient gust peak (conservative: 3 upwind motors at peak, 3 downwind slightly lower)
        p_bus_gust = 3.0 * pt_peak["p_bus_w"] + 3.0 * max(0.75 * pt_coll["p_bus_w"], 2.0 * pt_coll["p_bus_w"] - pt_peak["p_bus_w"]) + avionics_w
        disc = max(0.0, v_ocv_eod ** 2 - 4.0 * r_total * p_bus_gust)
        i_bus_peak = (v_ocv_eod - math.sqrt(disc)) / (2.0 * r_total) if disc > 0 else 999.0
        v_load_eod = v_ocv_eod - i_bus_peak * r_total
        v_cell_load = v_load_eod / n_cells

        throttle_pct = 100.0 * (t_peak_motor_n / max(1.0, mx_eod["t_max_n"]))
        twr_eod = (6.0 * mx_eod["t_max_n"]) / w_n
        omo4_twr = (4.0 * mx_eod["t_max_n"]) / w_n

        rows.append(
            {
                "config": label,
                "case": city,
                "payload_kg": pl_used,
                "mtow_kg": round(m_eff, 2),
                "density_kg_m3": round(rho, 4),
                "gust_m_s": gust_speed_m_s,
                "drag_total_n": round(f_drag_tot, 1),
                "tilt_deg": round(math.degrees(theta_rad), 1),
                "t_peak_motor_n": round(t_peak_motor_n, 1),
                "t_max_eod_motor_n": round(mx_eod["t_max_n"], 1),
                "upwind_throttle_pct": round(throttle_pct, 1),
                "motor_saturated": throttle_pct > 100.0,
                "esc_peak_i_a": round(pt_peak["i_motor_a"], 1),
                "esc_limit_ok": pt_peak["i_motor_a"] <= esc_i_peak_a and pt_coll["i_motor_a"] <= esc_i_cont_a,
                "bus_peak_i_a": round(i_bus_peak, 1),
                "v_cell_load_eod": round(v_cell_load, 3),
                "pass_3_30v": v_cell_load >= v_cell_hard,
                "pass_3_50v": v_cell_load >= v_cell_cons,
                "twr_eod": round(twr_eod, 3),
                "omo4_twr_eod": round(omo4_twr, 3),
            }
        )
    return rows


def main() -> None:
    p = load_all_research_params()
    rev1 = json.loads((OUT_DIR / "model_results.json").read_text(encoding="utf-8"))
    g = p["gravity_accel"]
    p0 = p["isa_sea_level_pressure_pa"]
    t0 = p["isa_sea_level_temp_k"]
    rho_sl = p["isa_sea_level_density"]
    arm_r_m = p["arm_radius_m"]
    hub_r_m = p["center_hub_radius_m"]
    cd_a_side = p["cd_a_side_body_payload_m2"]
    k_h = p["rotor_h_force_coeff_kh"]
    avionics_w = rev1["baseline_summary"]["avionics_power_w"]
    mtow_rev1 = rev1["baseline_summary"]["mtow_kg"]

    # Calibrate P80 III KV100 (baseline)
    p80 = hm.calibrate_propulsion(
        "P80_III_KV100_G30x10.5", hm.P80_III_G30_BENCH,
        prop_diam_m=p["g30x105_diameter_m"], kv_rpm_v=100.0,
        rm_ohm=p["p80_iii_kv100_rm_ohm"], io_a=p["p80_iii_kv100_io_a"],
        i_max_a=p["p80_iii_kv100_i_max_a"], p_max_w=p["p80_iii_kv100_p_max_w"],
        motor_mass_kg=p["p80_iii_kv100_mass"], esc_mass_kg=p["flame_80a_12s_mass_kg"],
        prop_mass_kg=p["g30x105_assembly_mass_kg"], g=g, rho_ref=rho_sl,
    )
    p80["mod_limit"] = hm.calibrate_modulation_limit(p80)

    atm_cases = [
        ("ISA_MSL_15C", 0.0, t0),
        ("Delhi_216m_45C", p["delhi_elevation_m"], p["delhi_hot_day_temp_k"]),
        ("Hyderabad_536m_42C", p["hyderabad_elevation_m"], p["hyderabad_hot_day_temp_k"]),
        ("Bengaluru_920m_34C", p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"]),
        ("HighAlt_2000m_17C", p["high_altitude_design_envelope_m"], 290.15),
    ]

    # 1. Wind shear profile (0-120 m AGL)
    shear_table = []
    for z_m in [10, 30, 60, 90, 120]:
        shear_table.append(
            {
                "height_agl_m": z_m,
                "v_for_v10_12ms": round(wind_shear_speed(12.0, z_m, p["wind_shear_alpha"]), 2),
                "v_for_v10_15ms": round(wind_shear_speed(15.0, z_m, p["wind_shear_alpha"]), 2),
                "v_for_v10_18ms": round(wind_shear_speed(18.0, z_m, p["wind_shear_alpha"]), 2),
            }
        )

    # 2. 60 s @ 100 Hz Dryden turbulence + 1-cosine gust simulation (Rev 1 baseline @ Bengaluru 920 m 34 C EOD)
    _, rho_blr = hm.air_density(p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"], p0, t0, g)
    span_m = 2.0 * arm_r_m + p["g30x105_diameter_m"]
    dryden_severe = generate_dryden_60s(60.0, 12.0, p["dryden_sigma_w_severe_m_s"], span_m, 60.0, 0.01, seed=42)
    dryden_params = dryden_params_low_alt(60.0, p["dryden_sigma_w_severe_m_s"])

    # Compute time-series response (throttle %, ESC current, voltage sag, arm Von Mises stress)
    # Using Rev 1 baseline (12S3P 33 Ah, P80 III KV100, 40x2 T700) vs Rev 2 stiff arm (50x2 T800)
    r_tot_12s = (p["pack_internal_resistance_est_ohm"] / 3.0) + p["pdb_wiring_resistance_ohm"]
    v_ocv_eod_12s = 12 * 3.65  # ~43.8 V near end-of-discharge hover (before sag)
    mx_blr = hm.solve_max_thrust_per_rotor(p80, rho_blr, v_ocv_eod_12s * 0.94, modulation_limit=p80["mod_limit"])
    i_bend_40 = (math.pi / 64.0) * (0.040 ** 4 - 0.036 ** 4)
    i_bend_50 = (math.pi / 64.0) * (0.050 ** 4 - 0.046 ** 4)
    l_free = arm_r_m - hub_r_m

    ts_rows: list[dict[str, float]] = []
    peak_stats = {"max_v_rel": 0.0, "max_thr_pct": 0.0, "max_i_esc": 0.0, "min_v_cell": 9.9, "max_vm_40": 0.0, "max_vm_50": 0.0}
    for idx, s in enumerate(dryden_severe):
        v_rel = math.hypot(max(0.0, 6.0 + s["u_g"] + s["gust_h_1cos"]), s["v_g"])
        w_tot = mtow_rev1 * g
        hov_t = hm.solve_hover_point(p80, w_tot / 6.0, rho_blr, 44.4, esc_eff=0.98)
        f_drag = 0.5 * rho_blr * cd_a_side * (v_rel ** 2) + 6.0 * k_h * hov_t["omega_rad_s"] * v_rel
        # Vertical gust changes required thrust roughly proportionally to w_g
        f_vert = max(0.70 * w_tot, w_tot + 0.5 * rho_blr * 2.74 * abs(s["w_g"] + s["gust_w_1cos"]) * (s["w_g"] + s["gust_w_1cos"]))
        t_coll = math.hypot(f_vert, f_drag) / 6.0
        # Rotational gust rejection torques (proportional to inertia * rate error)
        d_roll = 3.45 * abs(s["p_g"]) * 2.5 + 8.0 * (s["gust_h_1cos"] / 15.0)
        d_pitch = 3.42 * abs(s["q_g"]) * 2.5 + 12.0 * (s["gust_h_1cos"] / 15.0)
        d_yaw = 5.50 * abs(s["r_g"]) * 1.5
        t_up = hexa_control_allocation_peak_factor(t_coll, d_roll, d_pitch, d_yaw, arm_r_m, p80["moment_constant_m"])

        t_up_clamped = min(t_up, mx_blr["t_max_n"])
        pt_up = hm.solve_hover_point(p80, t_up_clamped, rho_blr, v_ocv_eod_12s * 0.94, esc_eff=0.96)
        pt_c = hm.solve_hover_point(p80, min(t_coll, mx_blr["t_max_n"]), rho_blr, v_ocv_eod_12s * 0.94, esc_eff=0.96)
        p_bus = 3.0 * pt_up["p_bus_w"] + 3.0 * max(0.7 * pt_c["p_bus_w"], 2.0 * pt_c["p_bus_w"] - pt_up["p_bus_w"]) + avionics_w
        disc = max(0.0, v_ocv_eod_12s ** 2 - 4.0 * r_tot_12s * p_bus)
        i_bus = (v_ocv_eod_12s - math.sqrt(disc)) / (2.0 * r_tot_12s) if disc > 0 else 250.0
        v_cell = (v_ocv_eod_12s - i_bus * r_tot_12s) / 12.0

        # Instantaneous arm root Von Mises (unfactored operational load)
        f_h_each = k_h * pt_up["omega_rad_s"] * v_rel
        m_res = math.hypot(t_up_clamped * l_free, f_h_each * l_free)
        t_arm = pt_up["torque_nm"] + 0.08 * f_h_each * p["g30x105_diameter_m"]
        vm_40 = math.sqrt(((m_res * 0.020) / i_bend_40) ** 2 + 3.0 * ((t_arm * 0.020) / (2.0 * i_bend_40)) ** 2) / 1e6
        vm_50 = math.sqrt(((m_res * 0.025) / i_bend_50) ** 2 + 3.0 * ((t_arm * 0.025) / (2.0 * i_bend_50)) ** 2) / 1e6
        thr_pct = 100.0 * t_up / max(1.0, mx_blr["t_max_n"])

        peak_stats["max_v_rel"] = max(peak_stats["max_v_rel"], v_rel)
        peak_stats["max_thr_pct"] = max(peak_stats["max_thr_pct"], thr_pct)
        peak_stats["max_i_esc"] = max(peak_stats["max_i_esc"], pt_up["i_motor_a"])
        peak_stats["min_v_cell"] = min(peak_stats["min_v_cell"], v_cell)
        peak_stats["max_vm_40"] = max(peak_stats["max_vm_40"], vm_40)
        peak_stats["max_vm_50"] = max(peak_stats["max_vm_50"], vm_50)

        # Downsample 10 Hz for clean CSV/SVG plotting (600 points)
        if idx % 10 == 0:
            ts_rows.append(
                {
                    "time_s": round(s["time_s"], 2),
                    "v_rel_m_s": round(v_rel, 2),
                    "w_tot_g_m_s": round(s["w_g"] + s["gust_w_1cos"], 2),
                    "upwind_throttle_pct": round(thr_pct, 2),
                    "esc_current_a": round(pt_up["i_motor_a"], 2),
                    "v_cell_load_v": round(v_cell, 3),
                    "arm_vm_40x2_mpa": round(vm_40, 2),
                    "arm_vm_50x2_mpa": round(vm_50, 2),
                }
            )

    with (OUT_DIR / "wind_gust_timeseries.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(ts_rows[0].keys()))
        w.writeheader()
        w.writerows(ts_rows)

    # 3. Rev 1 baseline gust matrix across all 5 Indian atmospheric cases (15 m/s monsoon gust)
    gust_matrix_rev1 = evaluate_gust_envelope_for_config(
        "Config0_Rev1_12S_KV100_40x2", p80, p80["mod_limit"], mtow_rev1,
        12, 3, 33.0, p["pack_internal_resistance_est_ohm"], p["pdb_wiring_resistance_ohm"],
        p["flame_80a_12s_i_cont_a"], 120.0, avionics_w, arm_r_m, cd_a_side, k_h, g, p0, t0, atm_cases,
        gust_speed_m_s=15.0, v_cell_eod_ocv=3.60,
    )

    # 4. Payload mount lateral shear & pendulum torque (15 m/s lateral gust + 30 deg bank)
    m_pl = 10.0
    f_pl_gust = 0.5 * rho_sl * 0.14 * (15.0 ** 2)
    f_pl_bank_shear = m_pl * g * math.sin(math.radians(30.0)) + f_pl_gust
    f_pl_axial = m_pl * g * math.cos(math.radians(30.0))
    tau_pendulum_nm = f_pl_bank_shear * 0.23  # 0.23 m CG arm below mount
    payload_mount_check = {
        "lateral_gust_force_n": round(f_pl_gust, 1),
        "total_shear_at_30deg_bank_n": round(f_pl_bank_shear, 1),
        "axial_tension_n": round(f_pl_axial, 1),
        "pendulum_torque_nm": round(tau_pendulum_nm, 1),
        "mount_shear_allowable_n": p["payload_mount_shear_allowable_n"],
        "shear_safety_factor": round(p["payload_mount_shear_allowable_n"] / f_pl_bank_shear, 2),
        "pass_sf_ge_4": (p["payload_mount_shear_allowable_n"] / f_pl_bank_shear) >= 4.0,
    }

    # 5. Combined arm structural & modal comparison (4 tube options under worst-case 18 m/s gust peak thrust)
    peak_gust_t_n = p80["t_max_bench_n"] * 1.05  # peak 14S / gust rejection margin (~144 N/rotor)
    inplane_f_n = k_h * 410.0 * 18.0 + 1.5  # rotor H-force + motor body drag @ 18 m/s
    q_react_nm = p80["k_q_nm_s2"] * (410.0 ** 2)
    m_flap_nm = 0.10 * inplane_f_n * p["g30x105_diameter_m"]
    arm_comparison = [
        arm_combined_stress_modal(
            "40x2.0mm_T700_Rev1", 0.040, 0.0020, 1600.0, 70e9, 4.5e9, 600e6, 60e6,
            arm_r_m, hub_r_m, p80["pod_mass_kg"], peak_gust_t_n, inplane_f_n, q_react_nm, m_flap_nm,
        ),
        arm_combined_stress_modal(
            "50x2.0mm_T700", 0.050, 0.0020, 1550.0, 70e9, 4.5e9, 600e6, 60e6,
            arm_r_m, hub_r_m, p80["pod_mass_kg"], peak_gust_t_n, inplane_f_n, q_react_nm, m_flap_nm,
        ),
        arm_combined_stress_modal(
            "50x2.0mm_T800_UD", 0.050, 0.0020, 1550.0, 135e9, 5.0e9, 800e6, 70e6,
            arm_r_m, hub_r_m, p80["pod_mass_kg"], peak_gust_t_n, inplane_f_n, q_react_nm, m_flap_nm,
        ),
        arm_combined_stress_modal(
            "50x2.5mm_T800_UD", 0.050, 0.0025, 1550.0, 135e9, 5.0e9, 800e6, 70e6,
            arm_r_m, hub_r_m, p80["pod_mass_kg"], peak_gust_t_n, inplane_f_n, q_react_nm, m_flap_nm,
        ),
    ]

    out = {
        "wind_shear_profile": shear_table,
        "dryden_low_alt_params_60m_severe": {k: round(v, 3) for k, v in dryden_params.items()},
        "dryden_60s_peak_stats_rev1_blr": {k: round(v, 3) for k, v in peak_stats.items()},
        "rev1_gust_matrix_15ms": gust_matrix_rev1,
        "payload_mount_check": payload_mount_check,
        "arm_structural_modal_comparison": arm_comparison,
    }
    (OUT_DIR / "wind_gust_results.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    print("=" * 74)
    print("REV 2 PHASE 2: WIND, GUST & TURBULENCE LOAD ANALYSIS")
    print("=" * 74)
    print(f"Dryden 60m Severe: L_u={dryden_params['L_u_m']:.1f} m, L_w={dryden_params['L_w_m']:.1f} m, sigma_u={dryden_params['sigma_u_m_s']:.2f} m/s, sigma_w={dryden_params['sigma_w_m_s']:.2f} m/s")
    print(f"60s Peak (Rev 1 BLR): V_rel={peak_stats['max_v_rel']:.1f} m/s, Upwind Thr={peak_stats['max_thr_pct']:.1f}%, I_ESC={peak_stats['max_i_esc']:.1f} A, Min V_cell={peak_stats['min_v_cell']:.3f} V")
    print(f"Payload Mount (15 m/s + 30 deg): Shear={payload_mount_check['total_shear_at_30deg_bank_n']:.1f} N (SF={payload_mount_check['shear_safety_factor']:.2f}), Pendulum={payload_mount_check['pendulum_torque_nm']:.1f} N*m")
    print("\nArm Structural & Modal Comparison (1.5x peak gust thrust + drag + torsion):")
    for a in arm_comparison:
        print(f"  {a['tube']:20s} | dM6={a['arm_mass_delta_6x_kg']:+.2f} kg | VM={a['sigma_von_mises_mpa']:5.1f} MPa (SF={a['sf_von_mises']:4.1f}) | TH-SF={a['sf_tsai_hill']:4.1f} | Defl={a['tip_deflection_pct']:.2f}% | f_n={a['first_bending_freq_hz']:4.1f} Hz")
    print("=" * 74)


if __name__ == "__main__":
    main()
