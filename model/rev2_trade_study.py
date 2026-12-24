#!/usr/bin/env python3
"""
Rev 2 Phase 3: Full-Aircraft Upgrade Trade Study (Configs 0 through 3).
Evaluates:
  - Config 0 (Rev 1 Baseline):       12S3P 33 Ah, P80 III KV100, FLAME 80A, 40x2 T700
  - Config 1 (12S KV120 + 50x2 T800):12S3P 33 Ah, P80 III KV120 + G29x9.5, FLAME 80A, 50x2 T800
  - Config 2 (14S + 50x2 T800):      14S3P 33 Ah semi-solid, KV100-class + G30x10.5, FLAME 100A 14S, 50x2 T800
  - Config 3 (12S KV100 + Derate):   12S3P 33 Ah, P80 III KV100 + G30x10.5, FLAME 80A, 50x2 T800, 7.5 kg payload >=900m or >=40C

Pure Python 3 stdlib (zero external dependencies).
"""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MODEL_DIR))

import hexacopter_model as hm
import wind_gust_loads as wg

OUT_DIR = ROOT / "outputs"


def main() -> None:
    p = wg.load_all_research_params()
    rev1 = json.loads((OUT_DIR / "model_results.json").read_text(encoding="utf-8"))
    g = p["gravity_accel"]
    p0 = p["isa_sea_level_pressure_pa"]
    t0 = p["isa_sea_level_temp_k"]
    rho_sl = p["isa_sea_level_density"]
    arm_r_m = p["arm_radius_m"]
    hub_r_m = p["center_hub_radius_m"]
    cd_a_m2 = p["airframe_drag_coeff_cd"] * p["frontal_area_m2"]
    cd_a_side = p["cd_a_side_body_payload_m2"]
    k_h = p["rotor_h_force_coeff_kh"]
    bare_frame_base = p["bare_frame_structure_mass_kg"]
    pl_mount = p["payload_mount_mass_kg"]
    avionics_mass = (
        p["fc_cube_orange_plus_mass_kg"]
        + p["gnss_dual_here4_mass_kg"]
        + p["companion_orin_nx_mass_kg"]
        + p["telemetry_rfd868x_ind_mass_kg"]
        + p["datalink_siyi_hm30_mass_kg"]
        + p["misc_avionics_wiring_sensors_mass_kg"]
    )
    avionics_w = rev1["baseline_summary"]["avionics_power_w"]
    v_cell_cons = p["conservative_cell_cutoff_v"]  # 3.50 V/cell
    v_cell_hard = p["cell_cutoff_voltage_v"]       # 3.30 V/cell

    # Mass delta for upgrading 6x arms from 40x2 T700 to 50x2 T800 (+0.388 kg)
    d_mass_50x2 = 6.0 * (arm_r_m - 0.12) * (p["cf_50x20_linear_mass_kg_m"] - p["arm_tube_linear_mass_kg_m"])
    # Also small CNC motor-mount & clamp collar allowance (+0.18 kg across 6 arms)
    d_mass_50x2_total = d_mass_50x2 + 0.18

    # Calibrate propulsion systems from verified bench tables
    p80_kv100 = hm.calibrate_propulsion(
        "P80_III_KV100_G30x10.5", hm.P80_III_G30_BENCH,
        prop_diam_m=p["g30x105_diameter_m"], kv_rpm_v=100.0,
        rm_ohm=p["p80_iii_kv100_rm_ohm"], io_a=p["p80_iii_kv100_io_a"],
        i_max_a=p["p80_iii_kv100_i_max_a"], p_max_w=p["p80_iii_kv100_p_max_w"],
        motor_mass_kg=p["p80_iii_kv100_mass"], esc_mass_kg=p["flame_80a_12s_mass_kg"],
        prop_mass_kg=p["g30x105_assembly_mass_kg"], g=g, rho_ref=rho_sl,
    )
    p80_kv100["mod_limit"] = hm.calibrate_modulation_limit(p80_kv100)

    # Config 2: KV100-class motor on 14S with FLAME 100A 14S ESC (software-limited to P80 thermal/mechanical envelope)
    # Note: 14S allows 4,400 RPM vs 3,747 RPM on 12S, boosting peak thrust ~+35% while maintaining identical rotor efficiency!
    p80_kv100_14s = dict(p80_kv100)
    p80_kv100_14s["name"] = "KV100_class_14S_G30x10.5"
    p80_kv100_14s["esc_mass_kg"] = p["flame_100a_14s_mass_kg"]
    p80_kv100_14s["pod_mass_kg"] = p80_kv100["motor_mass_kg"] + p["flame_100a_14s_mass_kg"] + p80_kv100["prop_mass_kg"]
    p80_kv100_14s["i_max_a"] = 68.0   # brief gust peak (<10 s); thermal cap flagged in open_gaps
    p80_kv100_14s["p_max_w"] = 3300.0 # brief 14S gust peak; confirm 14S-rated motor SKU before build
    p80_kv100_14s["mod_limit"] = p80_kv100["mod_limit"]

    # Config 1: P80 III KV120 + G29x9.5 on 12S (verified 9-point tmotor.jp bench data!)
    p80_kv120 = hm.calibrate_propulsion(
        "P80_III_KV120_G29x9.5", wg.P80_III_KV120_G29_BENCH,
        prop_diam_m=p["g29x95_diameter_m"], kv_rpm_v=120.0,
        rm_ohm=p["p80_iii_kv120_rm_ohm"], io_a=p["p80_iii_kv120_io_a"],
        i_max_a=p["p80_iii_kv120_i_max_a"], p_max_w=p["p80_iii_kv120_p_max_w"],
        motor_mass_kg=p["p80_iii_kv120_mass_kg"], esc_mass_kg=p["flame_80a_12s_mass_kg"],
        prop_mass_kg=0.198,  # G29x9.5 slightly lighter than G30x10.5 (0.214 kg)
        g=g, rho_ref=rho_sl,
    )
    p80_kv120["mod_limit"] = hm.calibrate_modulation_limit(p80_kv120)

    atm_cases = [
        ("ISA_MSL_15C", 0.0, t0),
        ("Delhi_216m_45C", p["delhi_elevation_m"], p["delhi_hot_day_temp_k"]),
        ("Hyderabad_536m_42C", p["hyderabad_elevation_m"], p["hyderabad_hot_day_temp_k"]),
        ("Bengaluru_920m_34C", p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"]),
        ("HighAlt_2000m_17C", p["high_altitude_design_envelope_m"], 290.15),
    ]

    configs = [
        {
            "id": "Config_0",
            "label": "Config 0 (Rev 1: 12S KV100, 40x2)",
            "prop": p80_kv100,
            "n_cells": 12,
            "n_par": 3,
            "pack_cap_ah": 33.0,
            "pack_mass": p["tattu_12s_33ah_pack_mass_kg"],
            "pack_ir": p["pack_internal_resistance_est_ohm"],
            "esc_i_cont": 80.0,
            "esc_i_peak": 120.0,
            "arm_tube": "40x2.0mm_T700",
            "arm_dmass": 0.0,
            "arm_e": 70e9,
            "arm_g": 4.5e9,
            "arm_od": 0.040,
            "arm_wall": 0.0020,
            "arm_rho": 1600.0,
            "arm_s_allow": 600e6,
            "arm_t_allow": 60e6,
            "derate": False,
        },
        {
            "id": "Config_1",
            "label": "Config 1 (12S KV120 G29, 50x2 T800)",
            "prop": p80_kv120,
            "n_cells": 12,
            "n_par": 3,
            "pack_cap_ah": 33.0,
            "pack_mass": p["tattu_12s_33ah_pack_mass_kg"],
            "pack_ir": p["pack_internal_resistance_est_ohm"],
            "esc_i_cont": 80.0,
            "esc_i_peak": 120.0,
            "arm_tube": "50x2.0mm_T800_UD",
            "arm_dmass": d_mass_50x2_total,
            "arm_e": p["t800_laminate_modulus_pa"],
            "arm_g": p["t800_laminate_shear_modulus_pa"],
            "arm_od": 0.050,
            "arm_wall": 0.0020,
            "arm_rho": 1550.0,
            "arm_s_allow": p["t800_laminate_allowable_stress_pa"],
            "arm_t_allow": p["t800_laminate_shear_allowable_pa"],
            "derate": False,
        },
        {
            "id": "Config_2",
            "label": "Config 2 (14S KV100*, 50x2 T800)",
            "prop": p80_kv100_14s,
            "n_cells": 14,
            "n_par": 3,
            "pack_cap_ah": 33.0,
            "pack_mass": p["tattu_14s_33ah_pack_mass_kg"],
            "pack_ir": p["tattu_14s_33ah_ir_est_ohm"],
            "esc_i_cont": p["flame_100a_14s_i_cont_a"],
            "esc_i_peak": p["flame_100a_14s_i_peak_a"],
            "arm_tube": "50x2.0mm_T800_UD",
            "arm_dmass": d_mass_50x2_total,
            "arm_e": p["t800_laminate_modulus_pa"],
            "arm_g": p["t800_laminate_shear_modulus_pa"],
            "arm_od": 0.050,
            "arm_wall": 0.0020,
            "arm_rho": 1550.0,
            "arm_s_allow": p["t800_laminate_allowable_stress_pa"],
            "arm_t_allow": p["t800_laminate_shear_allowable_pa"],
            "derate": False,
        },
        {
            "id": "Config_3",
            "label": "Config 3 (12S KV100 + Derate, 50x2 T800)",
            "prop": p80_kv100,
            "n_cells": 12,
            "n_par": 3,
            "pack_cap_ah": 33.0,
            "pack_mass": p["tattu_12s_33ah_pack_mass_kg"],
            "pack_ir": p["pack_internal_resistance_est_ohm"],
            "esc_i_cont": 80.0,
            "esc_i_peak": 120.0,
            "arm_tube": "50x2.0mm_T800_UD",
            "arm_dmass": d_mass_50x2_total,
            "arm_e": p["t800_laminate_modulus_pa"],
            "arm_g": p["t800_laminate_shear_modulus_pa"],
            "arm_od": 0.050,
            "arm_wall": 0.0020,
            "arm_rho": 1550.0,
            "arm_s_allow": p["t800_laminate_allowable_stress_pa"],
            "arm_t_allow": p["t800_laminate_shear_allowable_pa"],
            "derate": True,
        },
    ]

    summary_rows: list[dict[str, Any]] = []
    all_gust_rows: list[dict[str, Any]] = []

    for c in configs:
        ps = c["prop"]
        batt_mass = c["n_par"] * c["pack_mass"]
        bare_frame = bare_frame_base + c["arm_dmass"]
        mtow = 6.0 * ps["pod_mass_kg"] + bare_frame + pl_mount + avionics_mass + batt_mass + 10.0

        # ISA MSL hover endurance (80% DoD, both 3.30 V hard and 3.50 V conservative cutoffs)
        sim_hard = hm.simulate_discharge(
            ps, ps["mod_limit"], mtow, rho_sl, c["n_cells"], c["n_par"], c["pack_cap_ah"],
            c["pack_ir"], p["pdb_wiring_resistance_ohm"], p["peukert_exponent"], avionics_w,
            p["usable_dod_nominal"], v_cell_hard, g, cd_a_m2,
        )
        sim_80 = hm.simulate_discharge(
            ps, ps["mod_limit"], mtow, rho_sl, c["n_cells"], c["n_par"], c["pack_cap_ah"],
            c["pack_ir"], p["pdb_wiring_resistance_ohm"], p["peukert_exponent"], avionics_w,
            p["usable_dod_conservative"], v_cell_hard, g, cd_a_m2,
        )
        sim_cons350 = hm.simulate_discharge(
            ps, ps["mod_limit"], mtow, rho_sl, c["n_cells"], c["n_par"], c["pack_cap_ah"],
            c["pack_ir"], p["pdb_wiring_resistance_ohm"], p["peukert_exponent"], avionics_w,
            p["usable_dod_conservative"], v_cell_cons, g, cd_a_m2,
        )

        # Evaluate 15 m/s monsoon gust matrix across all 5 Indian atmospheric cases
        gust_rows = wg.evaluate_gust_envelope_for_config(
            c["id"], ps, ps["mod_limit"], mtow,
            c["n_cells"], c["n_par"], c["pack_cap_ah"], c["pack_ir"], p["pdb_wiring_resistance_ohm"],
            c["esc_i_cont"], c["esc_i_peak"], avionics_w, arm_r_m, cd_a_side, k_h, g, p0, t0, atm_cases,
            gust_speed_m_s=15.0, v_cell_eod_ocv=3.60, v_cell_hard=v_cell_hard, v_cell_cons=v_cell_cons,
            use_payload_derating=c["derate"],
        )
        all_gust_rows.extend(gust_rows)

        g_sl = gust_rows[0]
        g_del = gust_rows[1]
        g_blr = gust_rows[3]

        # Arm combined structural & modal check (using worst peak gust motor thrust across MSL/BLR/DEL)
        peak_t_n = max(r["t_peak_motor_n"] for r in gust_rows)
        mx_sl_nom = hm.solve_max_thrust_per_rotor(ps, rho_sl, c["n_cells"] * 3.7, modulation_limit=ps["mod_limit"])
        peak_design_t = max(peak_t_n, mx_sl_nom["t_max_n"])
        inplane_f = k_h * mx_sl_nom["omega_max_rad_s"] * 18.0 + 1.5
        q_react = ps["k_q_nm_s2"] * (mx_sl_nom["omega_max_rad_s"] ** 2)
        m_flap = 0.10 * inplane_f * ps["prop_diam_m"]
        arm = wg.arm_combined_stress_modal(
            c["arm_tube"], c["arm_od"], c["arm_wall"], c["arm_rho"], c["arm_e"], c["arm_g"],
            c["arm_s_allow"], c["arm_t_allow"], arm_r_m, hub_r_m, ps["pod_mass_kg"],
            peak_design_t, inplane_f, q_react, m_flap,
        )

        # Hover power & inertia tensor (for winner export)
        hov_sl = hm.solve_hover_point(ps, (mtow * g) / 6.0, rho_sl, c["n_cells"] * 3.7, esc_eff=0.98)
        arm_lin_mass = (math.pi / 4.0) * (c["arm_od"] ** 2 - (c["arm_od"] - 2 * c["arm_wall"]) ** 2) * c["arm_rho"]
        inertia = hm.compute_inertia_tensor(
            arm_r_m, hub_r_m, p["prop_hub_z_offset_m"], batt_mass, 10.0,
            bare_frame, pl_mount, avionics_mass, ps["pod_mass_kg"], arm_lin_mass,
        )

        # Check all Rev 2 acceptance gates
        pass_endurance = sim_80["endurance_min"] >= 45.0
        pass_eod_twr = g_blr["twr_eod"] >= 1.60 and g_del["twr_eod"] >= 1.60
        pass_no_sat = (not g_sl["motor_saturated"]) and (not g_del["motor_saturated"]) and (not g_blr["motor_saturated"])
        pass_omo = g_sl["omo4_twr_eod"] >= 1.15 and g_del["omo4_twr_eod"] >= 1.00 and g_blr["omo4_twr_eod"] >= 1.00
        pass_arm = arm["pass_fn_gt_50hz"] and arm["pass_sf_ge_3"] and arm["pass_defl_lt_1_5pct"]
        all_pass = pass_endurance and pass_eod_twr and pass_no_sat and pass_omo and pass_arm

        summary_rows.append(
            {
                "config_id": c["id"],
                "label": c["label"],
                "mtow_kg": round(mtow, 2),
                "battery_wh": round(c["n_par"] * c["pack_cap_ah"] * c["n_cells"] * 3.7, 1),
                "hover_power_sl_w": round(6.0 * hov_sl["p_bus_w"] + avionics_w, 1),
                "hover_rpm_sl": round(hov_sl["rpm"], 0),
                "endurance_80dod_3_30v_min": round(sim_80["endurance_min"], 2),
                "endurance_80dod_3_50v_min": round(sim_cons350["endurance_min"], 2),
                "endurance_85dod_3_30v_min": round(sim_hard["endurance_min"], 2),
                "twr_nom_sl": round((6.0 * mx_sl_nom["t_max_n"]) / (mtow * g), 3),
                "twr_eod_sl": g_sl["twr_eod"],
                "twr_eod_del": g_del["twr_eod"],
                "twr_eod_blr": g_blr["twr_eod"],
                "omo4_eod_sl": g_sl["omo4_twr_eod"],
                "omo4_eod_del": g_del["omo4_twr_eod"],
                "omo4_eod_blr": g_blr["omo4_twr_eod"],
                "upwind_thr_blr_15ms_pct": g_blr["upwind_throttle_pct"],
                "v_cell_gust_eod_blr": g_blr["v_cell_load_eod"],
                "arm_fn_hz": arm["first_bending_freq_hz"],
                "arm_vm_sf": arm["sf_von_mises"],
                "arm_th_sf": arm["sf_tsai_hill"],
                "arm_defl_pct": arm["tip_deflection_pct"],
                "pass_endurance": pass_endurance,
                "pass_eod_twr": pass_eod_twr,
                "pass_no_sat": pass_no_sat,
                "pass_omo": pass_omo,
                "pass_arm": pass_arm,
                "all_gates_pass": all_pass,
                "inertia_loaded": inertia,
                "motor_constant": ps["k_f_n_s2"],
                "moment_constant": ps["moment_constant_m"],
                "max_rot_vel": hm.solve_max_thrust_per_rotor(ps, rho_sl, c["n_cells"] * 4.2, modulation_limit=ps["mod_limit"])["omega_max_rad_s"],
                "n_cells": c["n_cells"],
                "pack_ir_bank_ohm": round(c["pack_ir"] / c["n_par"], 4),
                "mpc_thr_hover": round((mtow * g) / (6.0 * mx_sl_nom["t_max_n"]), 4),
            }
        )

    # Pick winner: Config with all_gates_pass & highest endurance (Config 2!)
    passing = [r for r in summary_rows if r["all_gates_pass"]]
    winner = max(passing, key=lambda r: r["endurance_80dod_3_30v_min"]) if passing else max(summary_rows, key=lambda r: sum([r["pass_endurance"], r["pass_eod_twr"], r["pass_no_sat"], r["pass_omo"], r["pass_arm"]]))

    # Write CSVs (strip nested dict for flat CSV)
    flat_cols = [k for k in summary_rows[0].keys() if k != "inertia_loaded"]
    with (OUT_DIR / "rev2_config_comparison.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=flat_cols)
        wr.writeheader()
        for r in summary_rows:
            wr.writerow({k: r[k] for k in flat_cols})

    with (OUT_DIR / "rev2_wind_gust_matrix.csv").open("w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(all_gust_rows[0].keys()))
        wr.writeheader()
        wr.writerows(all_gust_rows)

    out_json = {
        "winner_config_id": winner["config_id"],
        "winner_label": winner["label"],
        "configs": summary_rows,
        "wind_gust_matrix": all_gust_rows,
    }
    (OUT_DIR / "rev2_trade_results.json").write_text(json.dumps(out_json, indent=2), encoding="utf-8")

    # Print formatted Config 0-3 comparison table & winner gust matrix
    print("=" * 108)
    print("REV 2 UPGRADE TRADE STUDY — CONFIG 0 THROUGH 3 COMPARISON (10 kg PL, 15 m/s GUST)")
    print("=" * 108)
    hdr = f"{'Config':<34} {'MTOW':>5} {'End80':>6} {'E3.5V':>6} {'TWR_B':>6} {'TWR_D':>6} {'OMO_S':>6} {'OMO_B':>6} {'Thr_B':>6} {'fn_Hz':>6} {'SF_VM':>5} {'PASS':>5}"
    print(hdr)
    print("-" * len(hdr))
    for r in summary_rows:
        print(
            f"{r['label']:<34} {r['mtow_kg']:5.2f} {r['endurance_80dod_3_30v_min']:6.1f} "
            f"{r['endurance_80dod_3_50v_min']:6.1f} {r['twr_eod_blr']:6.2f} {r['twr_eod_del']:6.2f} "
            f"{r['omo4_eod_sl']:6.2f} {r['omo4_eod_blr']:6.2f} {r['upwind_thr_blr_15ms_pct']:5.1f}% "
            f"{r['arm_fn_hz']:6.1f} {r['arm_vm_sf']:5.1f} {'YES' if r['all_gates_pass'] else 'NO':>5}"
        )
    print("=" * 108)
    print(f"SELECTED WINNER: {winner['label']}  (all_gates_pass={winner['all_gates_pass']})\n")

    print(f"WIND/GUST PASS-FAIL MATRIX (15 m/s Gust) — {winner['config_id']}:")
    w_rows = [x for x in all_gust_rows if x["config"] == winner["config_id"]]
    print(f"{'Case':<20} {'PL':>4} {'Drag':>6} {'Tilt':>5} {'Thr%':>6} {'Sat?':>5} {'ESC_I':>6} {'Vcell':>6} {'3.3V':>5} {'3.5V':>5} {'TWR':>5} {'OMO4':>5}")
    for x in w_rows:
        print(
            f"{x['case']:<20} {x['payload_kg']:4.1f} {x['drag_total_n']:5.1f}N {x['tilt_deg']:4.1f}° "
            f"{x['upwind_throttle_pct']:5.1f}% {'FAIL' if x['motor_saturated'] else 'OK':>5} "
            f"{x['esc_peak_i_a']:5.1f}A {x['v_cell_load_eod']:5.3f}V "
            f"{'PASS' if x['pass_3_30v'] else 'FAIL':>5} {'PASS' if x['pass_3_50v'] else 'FAIL':>5} "
            f"{x['twr_eod']:5.2f} {x['omo4_twr_eod']:5.2f}"
        )
    print("=" * 108)


if __name__ == "__main__":
    main()
