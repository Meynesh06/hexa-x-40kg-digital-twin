#!/usr/bin/env python3
"""
Pillar C Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, SUBASM_DIR, build_pillar_html, update_loop_progress


def main() -> int:
    data = json.loads((OUT_REV4 / "pillar_C_math.json").read_text(encoding="utf-8"))
    m = data["math"]
    cad = data["cad"]
    emi = m["emi_biot_savart"]
    th = m["thermal_45c_delhi"]

    with (OUT_REV4 / "pillar_C_bom.csv").open(encoding="utf-8") as f:
        bom_dict = list(csv.DictReader(f))
    bom_rows = [[r["part_number"], r["name"], r["qty"], r["material"], r["unit_mass_g"], r["total_mass_g"], r["fastener_spec"], r["torque_nm"], r["loctite_adhesive"]] for r in bom_dict]
    tot_avio_kg = sum(float(r["total_mass_g"]) for r in bom_dict) / 1000.0

    rf_rows = [[r["link"], r["wpc_band_mhz"], f"{r['range_km']:.0f} km", f"{r['p_tx_dbm']:.1f} dBm", f"{r['fspl_db']:.1f} dB", f"{r['rain_fade_db']:.1f} dB", f"{r['p_rx_dbm']:.1f} dBm", f"{r['margin_db']:.1f} dB"] for r in m["wpc_rf_links"]]
    lev_rows = [[l["sensor"], str(l["abs_flu_mm"]), str(l["lever_flu_mm"]), str(l["lever_frd_mm"])] for l in m["lever_arms"]]

    gates = {
        "emi_hover_lt_0_5ut": (emi["b_hover_100a_ut"] < 0.5, f"{emi['b_hover_100a_ut']:.4f} µT", "< 0.500 µT"),
        "emi_gust_lt_0_5ut": (emi["b_gust_240a_ut"] < 0.5, f"{emi['b_gust_240a_ut']:.4f} µT", "< 0.500 µT"),
        "gnss_emi_clearance_ge_300mm": (emi["gnss_to_pdb_clear_mm"] >= 300.0, f"{emi['gnss_to_pdb_clear_mm']:.1f} mm", ">= 300.0 mm"),
        "rtk_baseline_ge_0_35m": (emi["rtk_baseline_m"] >= 0.35, f"{emi['rtk_baseline_m']:.2f} m", ">= 0.35 m"),
        "zero_915_mhz_wpc_compliant": (not m["uses_915_mhz"], "0% 915 MHz", "Strictly 0%"),
        "rf_margin_5km_ge_10db": (m["min_margin_5km_db"] >= 10.0, f"{m['min_margin_5km_db']:.1f} dB", ">= 10.0 dB"),
        "stereo_fov_0pct_occlusion": (cad["stereo_fov_occlusion_pct"] == 0.0, f"{cad['stereo_fov_occlusion_pct']:.3f}%", "0.0%"),
        "downward_fov_0pct_occlusion": (cad["downward_fov_occlusion_pct"] == 0.0, f"{cad['downward_fov_occlusion_pct']:.3f}%", "0.0%"),
        "thermal_45c_dt_le_15k": (th["dt_worst_case_k"] <= 15.0, f"{th['dt_worst_case_k']:.2f} K", "<= 15.0 K"),
        "orin_nx_tj_lt_85c": (th["orin_nx_tj_est_c"] < 85.0, f"{th['orin_nx_tj_est_c']:.1f} °C", "< 85.0 °C"),
        "zero_cad_collisions": (len(cad["avionics_collisions"]) == 0, f"{len(cad['avionics_collisions'])}", "0"),
        "subasm_fcstd_exists": ((SUBASM_DIR / "pillar_C_05_avionics_autonomy.FCStd").exists(), "saved", "saved"),
    }

    html_path = build_pillar_html(
        pillar_id="C",
        title="Avionics Stack, Navigation, WPC Comms, Mission Computer, Cameras & Lights",
        subtitle="Cube Orange+ on gel-isolated tray, Jetson Orin NX w/ CNC finned heatsink, dual-antenna RTK GNSS mast (0.36 m baseline), WPC India 865–868 / 2.4 / 5.85 GHz radios (0% 915 MHz), forward stereo & downward cameras, heated pitot & baffled DGCA lighting.",
        kpis=[
            ("EMI @ Mag/GNSS", f"{emi['b_hover_100a_ut']:.3f} µT", f"{emi['suppression_factor']}× reduction vs unlaminated"),
            ("Min 5 km RF Margin", f"{m['min_margin_5km_db']:.1f} dB", "WPC India (0% 915 MHz)"),
            ("RTK Baseline", f"{emi['rtk_baseline_m']:.2f} m", f"{emi['gnss_to_pdb_clear_mm']:.0f} mm above PDB"),
            ("FoV Occlusion", "0.0%", "Stereo + Downward + LiDAR"),
            ("45 °C Bay ΔT", f"{th['dt_worst_case_k']:.1f} K", f"Orin Tj = {th['orin_nx_tj_est_c']:.1f} °C"),
        ],
        images=[
            ("Gel-Isolated Avionics, Orin NX & WPC Radio Stack", OUT_REV4 / "pillar_C_avionics_bay.png", "Cube Orange+ FC, CNC-finned Jetson Orin NX, RFD868ux-IND (865–868 MHz), 2.4 GHz RC, SIYI HM30 (5.85 GHz), and 4G/5G LTE modem with zero internal collisions."),
            ("RTK GNSS Mast, Cameras, Pitot & FoV Envelope", OUT_REV4 / "pillar_C_fov_mast.png", "Dual ZED-F9P pucks + RM3100 magnetometers (0.36 m baseline), forward heated pitot, flush stereo obstacle cameras, downward optical-flow/LiDAR pod, and baffled DGCA strobes."),
        ],
        svgs=[
            ("Avionics, WPC Comms & ROS 2 / uXRCE-DDS Wiring Architecture", OUT_REV4 / "pillar_C_wiring_ros2.svg", "Complete signal, power, Ethernet/1PPS, DroneCAN, and RF data-path architecture between FC, Orin NX, sensors, cameras, and payload."),
            ("WPC India Friis RF Link Budgets & Biot-Savart EMI Map", OUT_REV4 / "pillar_C_rf_emi_map.svg", "5 km & 10 km rain-fade link margins across WPC-compliant bands and 2D Biot-Savart magnetic field contour showing <0.5 µT at RM3100/GNSS."),
        ],
        tables=[
            ("Pillar C Part-Level BOM", ["P/N", "Name", "Qty", "Material", "Unit (g)", "Total (g)", "Fastener", "Torque (N·m)", "Lock/Bond"], bom_rows),
            ("WPC India RF Link Budget Matrix (0% 915 MHz)", ["Link", "Band (MHz)", "Range", "P_tx", "FSPL", "Rain Fade", "P_rx", "Margin"], rf_rows),
            ("3D Sensor Lever-Arm Coordinates (ref FC IMU)", ["Sensor", "Abs FLU (mm)", "Lever FLU (mm)", "Lever FRD (mm)"], lev_rows),
        ],
        gates=gates,
        math_notes=[
            f"Biot-Savart dipole pair cancellation (4.5 mm stacked Cu busbar spacing) yields {emi['b_hover_100a_ut']:.4f} µT at 100 A hover and {emi['b_gust_240a_ut']:.4f} µT at 240 A gust ({emi['suppression_factor']}× quieter than an unlaminated 40 mm pair).",
            f"All 3 WPC license-exempt bands exceed 10 dB margin at 5 km including monsoon rain fade and 1.5 dB Quartz radome loss; 915 MHz strictly excluded.",
            f"Dual 90×22.5 mm NACA ducts + 35 L/s hover blower reject {th['q_worst_case_total_w']} W worst-case enclosed hub heat with ΔT = {th['dt_worst_case_k']} K at 45 °C Delhi (ρ = 1.0814 kg/m³).",
            f"Total Pillar C mass = {tot_avio_kg:.3f} kg (delta vs Rev 3's 0.695 kg avionics+tray+mast = +{tot_avio_kg - 0.695:.3f} kg).",
        ],
        out_path=PRES_DIR / "pillar_C_review.html",
    )

    gate_bools = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "C",
        "PASS" if all(gate_bools.values()) else "FAIL",
        {
            "b_hover_ut": emi["b_hover_100a_ut"],
            "b_gust_ut": emi["b_gust_240a_ut"],
            "min_margin_5km_db": m["min_margin_5km_db"],
            "stereo_occ_pct": cad["stereo_fov_occlusion_pct"],
            "down_occ_pct": cad["downward_fov_occlusion_pct"],
            "dt_worst_k": th["dt_worst_case_k"],
            "total_avionics_kg": round(tot_avio_kg, 4),
        },
        gate_bools,
        [
            "cad/subassemblies/pillar_C_05_avionics_autonomy.FCStd",
            "outputs/rev4/pillar_C_bom.csv",
            "outputs/presentations/pillar_C_review.html",
        ],
        notes="100% WPC-India compliant (0% 915 MHz), full autonomous Orin NX + stereo + downward sensor suite.",
    )
    n_pass = sum(1 for v in gate_bools.values() if v)
    print(f"PILLAR C GATES: {n_pass}/{len(gate_bools)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gate_bools.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
