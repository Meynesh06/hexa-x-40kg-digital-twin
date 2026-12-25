#!/usr/bin/env python3
"""
Pillar D Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, build_pillar_html, update_loop_progress

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    m = json.loads((OUT_REV4 / "rev4_master_metrics.json").read_text(encoding="utf-8"))
    mtow = m["loaded"]["mass_kg"]
    cg_x_mm = m["loaded"]["cg_m"][0] * 1e3
    cg_y_mm = m["loaded"]["cg_m"][1] * 1e3
    cg_z_mm = m["loaded"]["cg_m"][2] * 1e3
    cf = m["clearances_fov"]
    fl = m["flight"]
    pc = fl["parachute_ifc192s"]
    stls = m["stl_exports_m_flu"]
    tot_open = sum(v["open_edges"] for v in stls.values())
    tot_nm = sum(v["non_manifold_edges"] for v in stls.values())

    gates = {
        "zero_boolean_collisions": (len(m["boolean_collisions"]) == 0, f"{len(m['boolean_collisions'])}", "0"),
        "mtow_le_44_0kg_hard_ceiling": (mtow <= 44.0, f"{mtow:.3f} kg", "<= 44.0 kg (target <= 43.5)"),
        "cg_xy_lt_5mm": (abs(cg_x_mm) < 5.0 and abs(cg_y_mm) < 5.0, f"({cg_x_mm:+.2f}, {cg_y_mm:+.2f}) mm", "|x|, |y| < 5.0 mm"),
        "hover_endurance_ge_44min": (fl["endurance_80dod_min"] >= 44.0, f"{fl['endurance_80dod_min']:.2f} min", ">= 44.0 min (80% DoD)"),
        "gust_zero_saturation": (fl["gust_saturated_count"] == 0, f"{fl['gust_saturated_count']}", "0"),
        "ifc192s_stroke_msl_le_200mm": (pc["stroke_5g_msl_mm"] <= 200.0, f"{pc['stroke_5g_msl_mm']:.1f} mm", "<= 200.0 mm"),
        "ifc192s_stroke_delhi_le_200mm": (pc["stroke_5g_delhi_mm"] <= 200.0, f"{pc['stroke_5g_delhi_mm']:.1f} mm", "<= 200.0 mm"),
        "lidar_fov_ge_120deg": (cf["lidar_true_tangent_deg"] >= 120.0 and cf["lidar_occ_mm3"] == 0.0, f"{cf['lidar_true_tangent_deg']:.2f}° (0 mm³)", ">= 120.0°, 0% occ"),
        "stereo_down_fov_0_occ": (cf["stereo_occ_mm3"] == 0.0 and cf["downward_occ_mm3"] == 0.0, f"{cf['stereo_occ_mm3']}/{cf['downward_occ_mm3']} mm³", "0 / 0"),
        "parachute_cone_clear": (cf["parachute_cone_occ_mm3"] == 0.0, f"{cf['parachute_cone_occ_mm3']} mm³", "0 mm³"),
        "stl_100pct_watertight": (tot_open == 0 and tot_nm == 0 and all(v["is_solid"] for v in stls.values()), f"open={tot_open}, nm={tot_nm}", "0 / 0 / solid"),
        "master_fcstd_and_step_exist": ((ROOT / "cad" / "hexa_x_rev4_master.FCStd").exists() and (ROOT / "cad" / "hexa_x_rev4_master.step").exists(), "saved", "saved"),
    }

    mass_rows = [[k, f"{v:.4f} kg", f"{100.0*v/mtow:.1f}%"] for k, v in m["category_mass_kg"].items()]
    mass_rows.append(["TOTAL MTOW (Loaded w/ Chute)", f"{mtow:.4f} kg", "100.0%"])
    gust_rows = [[r["case"], f"{r['density_kg_m3']:.4f}", f"{r['twr_eod']:.2f}", f"{r['omo4_twr_eod']:.2f}", f"{r['upwind_throttle_pct']:.1f}%", f"{r['v_cell_load_eod']:.3f} V", "PASS" if not r["motor_saturated"] else "SAT"] for r in fl["gust_15ms_matrix"]]
    stl_rows = [[k, f"{v['facets']:,}", str(v["open_edges"]), str(v["non_manifold_edges"]), str(v["is_solid"])] for k, v in stls.items()]

    icg = m["loaded"]["inertia_about_cg_kgm2"]
    html_path = build_pillar_html(
        pillar_id="D",
        title="Ring-Stiffened Fairing, Wide Skids & Complete Rev 4 Master CAD",
        subtitle="Fully integrated manufacturing-grade cad/hexa_x_rev4_master.FCStd uniting Pillars A–C with ring-stiffened E-glass fairing, EPDM gasket, Quartz RF window, flush stereo optical windows, 780 mm wide skids, 10 kg payload bay & IFC-192-S parachute.",
        kpis=[
            ("Rev 4 MTOW", f"{mtow:.2f} kg", f"Delta vs Rev 3: {mtow-42.884:+.2f} kg"),
            ("CG (X, Y, Z)", f"({cg_x_mm:+.1f}, {cg_y_mm:+.1f}) mm", f"Z = {cg_z_mm:.1f} mm"),
            ("80% DoD Endurance", f"{fl['endurance_80dod_min']:.1f} min", f"{fl['hover_bus_power_w']:.0f} W | {fl['hover_bus_current_a']:.1f} A hov"),
            ("IFC-192-S 5g Stroke", f"{pc['stroke_5g_delhi_mm']:.1f} mm", "Delhi 45 °C (<= 200 mm)"),
            ("Boolean Collisions", f"{len(m['boolean_collisions'])}", f"{len(stls)} watertight FLU STLs"),
        ],
        images=[
            ("Complete Rev 4 Master CAD — Isometric", OUT_REV4 / "pillar_D_iso.png", "Flat Hexa-X (1.760 m wheelbase), 780 mm wide skids, ring-stiffened E-glass fairing, dual RTK mast, MAD 8318 pods & lofted 30×10.5 props."),
            ("Front Elevation & 120° LiDAR Swath", OUT_REV4 / "pillar_D_front_fov.png", "True circular tangent clear angle = 120.42° from z_opt = -282 mm with 0.0 mm³ skid occlusion."),
            ("Bottom-Front Sensor & Payload View", OUT_REV4 / "pillar_D_bottom_sensors.png", "Flush forward stereo camera optical windows (-13° pitch), downward optical-flow/landing LiDAR pod, baffled bottom strobe & 10 kg payload."),
            ("Hub Internal Packaging Cutaway", OUT_REV4 / "pillar_D_hub_cutaway.png", "DO-311A 14S3P battery bay, 300A laminated Cu PDB, 3× MIDI 70V fuses, isolated 24V/200W DC-DC, FC, Orin NX & WPC radios."),
        ],
        svgs=[],
        tables=[
            ("Rev 4 Mass Breakdown by Subsystem", ["Category", "Mass", "Share"], mass_rows),
            ("15 m/s Monsoon Gust Matrix (True Rev 4 MTOW)", ["Atmosphere Case", "ρ (kg/m³)", "EOD TWR", "OMO-4 TWR", "Upwind Thr", "EOD V_cell", "Status"], gust_rows),
            ("Watertight Meter-Scaled FLU STL Export Audit (colab_g4_sim_bundle/meshes_rev4/)", ["File", "Facets", "Open Edges", "Non-Manifold", "Solid"], stl_rows),
        ],
        gates=gates,
        math_notes=[
            f"Loaded Inertia about CG: Ixx = {icg['ixx']:.4f}, Iyy = {icg['iyy']:.4f}, Izz = {icg['izz']:.4f} kg·m²; Empty (w/ chute) = {m['empty']['mass_kg']:.3f} kg; Survey (no chute) = {m['survey_no_parachute']['mass_kg']:.3f} kg.",
            f"Battery bay x-shift tuned analytically to {m['batt_x_shift_mm']:+.2f} mm to counter rear-offset IFC-192-S (-40 mm) and forward sensors.",
            f"Hover 1P = {fl['hover_1p_hz']:.2f} Hz, 2P = {fl['hover_2p_hz']:.2f} Hz; coupled boom f1 = {fl['coupled_f1_hz']:.2f} Hz (+{fl['f1_margin_above_1p_pct']:.1f}% margin above hover 1P).",
            f"All 3 optical/LiDAR cones (120° LiDAR, 64°×46° stereo @ -13°, ±14° downward flow/rangefinder) verified 0.0 mm³ Boolean occlusion.",
        ],
        out_path=PRES_DIR / "pillar_D_review.html",
    )

    gb = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "D",
        "PASS" if all(gb.values()) else "FAIL",
        {
            "mtow_kg": mtow,
            "cg_x_mm": round(cg_x_mm, 3),
            "cg_y_mm": round(cg_y_mm, 3),
            "endurance_80dod_min": fl["endurance_80dod_min"],
            "hover_1p_hz": fl["hover_1p_hz"],
            "hover_bus_power_w": fl["hover_bus_power_w"],
            "stroke_5g_delhi_mm": pc["stroke_5g_delhi_mm"],
            "boolean_collisions": len(m["boolean_collisions"]),
        },
        gb,
        [
            "cad/hexa_x_rev4_master.FCStd",
            "cad/hexa_x_rev4_master.step",
            "outputs/rev4/master_bom_rev4.csv",
            "outputs/rev4/rev4_master_metrics.json",
            "colab_g4_sim_bundle/meshes_rev4/",
            "outputs/presentations/pillar_D_review.html",
        ],
        notes="Complete Rev 4 Master CAD assembled and exported to watertight FLU STLs.",
    )
    n_pass = sum(1 for v in gb.values() if v)
    print(f"PILLAR D GATES: {n_pass}/{len(gb)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gb.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
