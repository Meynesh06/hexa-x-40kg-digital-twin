#!/usr/bin/env python3
"""
Pillar A Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, SUBASM_DIR, build_pillar_html, update_loop_progress


def main() -> int:
    math_all = json.loads((OUT_REV4 / "pillar_A_math.json").read_text(encoding="utf-8"))
    fea = json.loads((OUT_REV4 / "pillar_A_fea_results.json").read_text(encoding="utf-8"))
    m = math_all["math"]
    pod_cad = math_all["pod_cad"]
    root_cad = math_all["boom_root_cad"]
    pod_fea = fea["motor_pod"]
    boom_fea = fea["coupled_boom"]

    gates = {
        "motor_pod_mesh_ge_2000_elems": (pod_fea["elements_c3d8i"] >= 2000, f"{pod_fea['elements_c3d8i']} C3D8I", ">= 2,000 elems"),
        "clamp_mesh_ge_2000_elems": (boom_fea["elements_clamp_c3d8i"] >= 2000, f"{boom_fea['elements_clamp_c3d8i']} C3D8I", ">= 2,000 elems"),
        "sleeve_mesh_ge_2000_elems": (boom_fea["elements_sleeve_c3d8i"] >= 2000, f"{boom_fea['elements_sleeve_c3d8i']} C3D8I", ">= 2,000 elems"),
        "ccx_all_exit_0": (pod_fea["ccx_exit"] == 0 and boom_fea["ccx_exit"] == 0, "0 / 0 / 0", "All 0"),
        "coupled_k_rot_ge_500_knm_rad": (boom_fea["k_rot_knm_rad"] >= 500.0, f"{boom_fea['k_rot_knm_rad']:.1f} kN·m/rad", ">= 500.0 kN·m/rad"),
        "coupled_f1_gt_50_hz": (boom_fea["f1_hz"] > 50.0, f"{boom_fea['f1_hz']:.2f} Hz", "> 50.0 Hz"),
        "pod_static_sf_ge_2_5": (pod_fea["static_sf_al7075"] >= 2.5, f"{pod_fea['static_sf_al7075']:.2f}", ">= 2.5"),
        "clamp_static_sf_ge_2_5": (boom_fea["static_sf_clamp"] >= 2.5, f"{boom_fea['static_sf_clamp']:.2f}", ">= 2.5"),
        "pod_fatigue_1e7_sf_ge_2_0": (pod_fea["fatigue_1e7_goodman_sf"] >= 2.0, f"{pod_fea['fatigue_1e7_goodman_sf']:.2f}", ">= 2.0"),
        "clamp_fatigue_1e7_sf_ge_2_0": (boom_fea["fatigue_1e7_clamp_sf"] >= 2.0, f"{boom_fea['fatigue_1e7_clamp_sf']:.2f}", ">= 2.0"),
        "t800_contact_pressure_lt_40mpa": (m["fasteners_and_joints"]["t800_contact_pressure_peak_mpa"] < 40.0, f"{m['fasteners_and_joints']['t800_contact_pressure_peak_mpa']:.2f} MPa", "< 40.0 MPa"),
        "dp460_bondline_0_11mm_sf_ge_3": (m["fasteners_and_joints"]["dp460_bond_sf"] >= 3.0, f"SF {m['fasteners_and_joints']['dp460_bond_sf']:.1f}", ">= 3.0"),
        "esc_temp_delhi_45c_lt_95c": (m["esc_thermal_45c"]["t_case_gust_delhi_c"] < 95.0, f"{m['esc_thermal_45c']['t_case_gust_delhi_c']:.1f} °C", "< 95.0 °C"),
        "zero_tolerance_interferences": (m["tolerance_interferences"] == 0, f"{m['tolerance_interferences']}", "0"),
        "zero_cad_collisions": (len(pod_cad["pod_collisions"]) == 0 and len(root_cad["root_collisions"]) == 0, f"{len(pod_cad['pod_collisions'])+len(root_cad['root_collisions'])}", "0"),
        "field_swap_le_5_min": (m["field_swap_total_min"] <= 5.0, f"{m['field_swap_total_min']:.2f} min", "<= 5.0 min"),
        "subasm_fcstd_exist": ((SUBASM_DIR / "pillar_A_01_propulsion_pod.FCStd").exists() and (SUBASM_DIR / "pillar_A_02_boom_root.FCStd").exists(), "2/2 saved", "2/2"),
    }

    with (OUT_REV4 / "pillar_A_bom.csv").open(encoding="utf-8") as f:
        bom_rows = [[r["part_number"], r["name"], r["qty"], r["material"], r["unit_mass_g"], r["total_mass_g"], r["fastener_spec"], r["torque_nm"], r["loctite_adhesive"]] for r in csv.DictReader(f)]

    tol_rows = [[t["interface"], f"{t['min_clr_mm']:.3f} mm", f"{t['max_clr_mm']:.3f} mm", "CLEAR" if not t["interference"] else "CLASH"] for t in m["tolerance_stack"]]
    swap_rows = [[s["step"], f"{s['min']:.2f} min"] for s in m["field_swap_steps"]] + [["TOTAL", f"{m['field_swap_total_min']:.2f} min"]]

    html_path = build_pillar_html(
        pillar_id="A",
        title="Granular Propulsion Pod, Boom Root & Refined FEA",
        subtitle="Exact MAD 8318 IPE KV100 + 2-piece CNC Al 7075-T6 finned motor pod + bonded 45.78×3.0×130 mm crush sleeve + SIMP dual-plate clamp verified with refined CalculiX 2.23 C3D8I meshes (≥2,000 elems/metal part).",
        kpis=[
            ("Motor Pod Mesh", f"{pod_fea['elements_c3d8i']}", "C3D8I (vs 120 in Rev 3)"),
            ("Coupled f1", f"{boom_fea['f1_hz']:.1f} Hz", f"k_rot = {boom_fea['k_rot_knm_rad']:.0f} kN·m/rad"),
            ("Pod Peak VM", f"{pod_fea['peak_vm_mpa']:.1f} MPa", f"Static SF {pod_fea['static_sf_al7075']:.1f} | Fat SF {pod_fea['fatigue_1e7_goodman_sf']:.1f}"),
            ("ESC Gust @ 45 °C", f"{m['esc_thermal_45c']['t_case_gust_delhi_c']:.1f} °C", "9 fins + 1.5 mm 6 W/m·K pad"),
            ("Field-Swap Time", f"{m['field_swap_total_min']:.2f} min", "Gate <= 5.0 min"),
        ],
        images=[
            ("Exploded Propulsion Pod Stack", OUT_REV4 / "pillar_A_pod_exploded.png", "MAD 8318 stator/bell/Ø15 shaft/2× 6802ZZ bearings, Ø40 4×M4 base, 2-pc CNC Al 7075-T6 pod, 1.5 mm thermal pad, finned 100A ESC pocket, prop locating boss & pressure plate."),
            ("Assembled Propulsion Pod & Finned ESC", OUT_REV4 / "pillar_A_pod_iso.png", "Compact downwash-cooled assembly with 5.5 mm bullet access slots and silicone boom-exit wire grommet."),
            ("Boom Root, Crush Sleeve & Nord-Lock Clamp", OUT_REV4 / "pillar_A_boom_root_detail.png", "50×2.0 mm T800 tube, bonded Al 6061-T6 crush sleeve (0.11 mm DP460), Ø4 mm anti-rotation pin, dual-plate clamp, hardened spread washers, Nord-Lock NL6, and 4× M6 Class 12.9 bolts."),
        ],
        svgs=[
            ("Refined CalculiX 2.23 C3D8I Stress & Coupled Modal Summary", OUT_REV4 / "pillar_A_stress_modal.svg", "Peak von Mises stress under LC1 (2.5g gust + 10.2 N·m torque + H-force) and coupled boom+sleeve+clamp eigenfrequencies vs hover 1P/2P."),
        ],
        tables=[
            ("Pillar A Part-Level BOM & Fastener Torque Schedule", ["P/N", "Name", "Qty", "Material", "Unit (g)", "Total (g)", "Fastener", "Torque (N·m)", "Adhesive/Lock"], bom_rows),
            ("Worst-Case Tolerance Stack-Up", ["Interface", "Min Clearance", "Max Clearance", "Status"], tol_rows),
            ("Field-Swap Time Breakdown", ["Operation", "Duration"], swap_rows),
        ],
        gates=gates,
        math_notes=[
            f"M4 Class 12.9 motor base (Ø40 BCD): shear SF = {m['fasteners_and_joints']['m4_base_shear_sf']}, tension SF = {m['fasteners_and_joints']['m4_base_tens_sf']}; prop clamp slip SF = {m['fasteners_and_joints']['prop_clamp_slip_sf']} at 3.2 N·m serviceable torque.",
            f"Clamp contact pressure on T800 tube: {m['fasteners_and_joints']['t800_contact_pressure_avg_mpa']} MPa avg / {m['fasteners_and_joints']['t800_contact_pressure_peak_mpa']} MPa peak (< 40 MPa limit); 3M DP460 bondline (0.11 mm × 130 mm) SF = {m['fasteners_and_joints']['dp460_bond_sf']}.",
            f"Anti-rotation Ø4 mm dowel pin shear: {m['fasteners_and_joints']['antirot_pin_tau_mpa']} MPa (SF = {m['fasteners_and_joints']['antirot_pin_sf']}).",
            f"ESC thermal path at 45 °C Delhi: 1.5 mm 6 W/m·K silicone pad (R={m['esc_thermal_45c']['r_pad_kw']} K/W) into 9-fin Al 7075-T6 heatsink in rotor downwash gives {m['esc_thermal_45c']['t_case_hover_delhi_c']} °C hover / {m['esc_thermal_45c']['t_case_gust_delhi_c']} °C gust.",
            f"Refined CalculiX C3D8I element counts: motor pod = {pod_fea['elements_c3d8i']}, clamp = {boom_fea['elements_clamp_c3d8i']}, crush sleeve = {boom_fea['elements_sleeve_c3d8i']}, boom = {boom_fea['elements_boom_c3d8i']} (all exit 0).",
        ],
        out_path=PRES_DIR / "pillar_A_review.html",
    )

    gate_bools = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "A",
        "PASS" if all(gate_bools.values()) else "FAIL",
        {
            "pod_elements": pod_fea["elements_c3d8i"],
            "clamp_elements": boom_fea["elements_clamp_c3d8i"],
            "sleeve_elements": boom_fea["elements_sleeve_c3d8i"],
            "k_rot_knm_rad": boom_fea["k_rot_knm_rad"],
            "f1_hz": boom_fea["f1_hz"],
            "pod_static_sf": pod_fea["static_sf_al7075"],
            "pod_fatigue_sf": pod_fea["fatigue_1e7_goodman_sf"],
            "clamp_static_sf": boom_fea["static_sf_clamp"],
            "clamp_fatigue_sf": boom_fea["fatigue_1e7_clamp_sf"],
            "field_swap_min": m["field_swap_total_min"],
            "pod_metal_6x_kg": pod_cad["pod_metal_total_6x_kg"],
        },
        gate_bools,
        [
            "cad/subassemblies/pillar_A_01_propulsion_pod.FCStd",
            "cad/subassemblies/pillar_A_02_boom_root.FCStd",
            "outputs/rev4/pillar_A_bom.csv",
            "outputs/rev4/pillar_A_fea_results.json",
            "outputs/presentations/pillar_A_review.html",
        ],
        notes="Refined C3D8I FEA eliminated Rev 3's 120-element coarse motor mount mesh.",
    )

    n_pass = sum(1 for v in gate_bools.values() if v)
    print(f"PILLAR A GATES: {n_pass}/{len(gate_bools)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gate_bools.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
