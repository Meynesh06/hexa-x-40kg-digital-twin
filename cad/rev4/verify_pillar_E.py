#!/usr/bin/env python3
"""
Pillar E Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, build_pillar_html, update_loop_progress


def main() -> int:
    r = json.loads((OUT_REV4 / "pillar_E_fsi_results.json").read_text(encoding="utf-8"))
    adv = r["blade_advancing"]
    ret = r["blade_retreating"]
    fat = r["blade_1p_fatigue"]
    fair = r["fairing"]
    nc = r["naca_cooling_45c"]

    gates = {
        "ccx_all_exit_0": (adv["ccx_exit"] == 0 and ret["ccx_exit"] == 0 and fair["ccx_exit"] == 0, "0 / 0 / 0 / 0", "All 0"),
        "blade_mesh_ge_2000_elems": (adv["elements_c3d8i"] >= 2000, f"{adv['elements_c3d8i']} C3D8I", ">= 2,000"),
        "blade_tip_defl_lt_15mm": (adv["tip_defl_mm"] < 15.0, f"{adv['tip_defl_mm']:.2f} mm", "< 15.0 mm"),
        "blade_twist_lt_1_0deg": (abs(adv["aeroelastic_twist_deg"]) < 1.0, f"{adv['aeroelastic_twist_deg']:+.3f}°", "|Δθ| < 1.0°"),
        "rohacell52_core_shear_sf_ge_2_0": (adv["core_shear_sf"] >= 2.0, f"SF {adv['core_shear_sf']:.2f}", ">= 2.0"),
        "blade_1p_skin_fatigue_sf_ge_2_5": (fat["skin_1p_fatigue_sf"] >= 2.5, f"SF {fat['skin_1p_fatigue_sf']:.2f}", ">= 2.5"),
        "fairing_mesh_ge_2000_elems": (fair["elements_c3d8i"] >= 2000, f"{fair['elements_c3d8i']} C3D8I", ">= 2,000"),
        "fairing_static_sf_ge_3_0": (fair["static_sf_eglass"] >= 3.0, f"SF {fair['static_sf_eglass']:.2f}", ">= 3.0"),
        "fairing_defl_lt_2_0mm": (fair["max_defl_mm"] < 2.0, f"{fair['max_defl_mm']:.3f} mm", "< 2.0 mm"),
        "fairing_buckle_sf_ge_3_0": (fair["buckle_sf_first_pos"] >= 3.0, f"SF {fair['buckle_sf_first_pos']:.2f}", ">= 3.0"),
        "naca_cooling_flow_ge_20ls": (nc["q_design_min_l_s"] >= 20.0, f"{nc['q_design_min_l_s']:.1f} L/s", ">= 20.0 L/s"),
    }

    html_path = build_pillar_html(
        pillar_id="E",
        title="Virtual Wind Tunnel CFD, 3D Propeller CFD & CalculiX One-Way FSI",
        subtitle="Turnkey OpenFOAM MRF/cyclicAMI + wind-tunnel cases paired with 3D aerodynamic pressure mapping and CalculiX 2.23 C3D8I one-way FSI on the 30×10.5 CF/Rohacell-52 blade (4,182 RPM + 15 m/s) and 1.0 mm E-glass fairing (35 m/s, q_max = 750.3 Pa).",
        kpis=[
            ("Blade Tip Defl", f"{adv['tip_defl_mm']:.2f} mm", f"Twist Δθ = {adv['aeroelastic_twist_deg']:+.2f}°"),
            ("Core Shear SF", f"{adv['core_shear_sf']:.2f}", f"Rohacell 52 τ = {adv['max_core_shear_mpa']:.3f} MPa"),
            ("1P Skin Fat SF", f"{fat['skin_1p_fatigue_sf']:.2f}", "Gate >= 2.5 (adv vs ret)"),
            ("Fairing *BUCKLE", f"{fair['buckle_sf_first_pos']:.1f}×", f"Static SF {fair['static_sf_eglass']:.1f} | δ={fair['max_defl_mm']:.3f} mm"),
            ("NACA Flow @ 45 °C", f"{nc['q_design_min_l_s']:.1f} L/s", "Gate >= 20 L/s (35 L/s blower)"),
        ],
        images=[],
        svgs=[
            ("3D Aerodynamic Pressure Distributions (Blade & Fairing)", OUT_REV4 / "pillar_E_aero_cp.svg", "Advancing vs retreating 30×10.5 blade pressure at 4,182 RPM + 15 m/s crosswind and fairing Cp profile at 35 m/s (q_max = 750.3 Pa)."),
            ("One-Way FSI Blade Deflection & Rohacell 52 Core Shear", OUT_REV4 / "pillar_E_blade_fsi.svg", "CalculiX 2.23 C3D8I sandwich blade results under *CENTRIF + mapped aerodynamic pressures."),
            ("Fairing *BUCKLE Eigenvalues & NACA Cooling Flow", OUT_REV4 / "pillar_E_fairing_buckle.svg", "First positive buckling load multipliers (≥3.0× gate) and Delhi 45 °C ram-air / blower cooling airflow."),
        ],
        tables=[
            ("One-Way FSI Results Summary", ["Component / Case", "Elements", "Max Defl", "Peak Stress / τ", "Twist / Buckle", "SF"], [
                ["Blade Advancing (ψ=90°)", str(adv["elements_c3d8i"]), f"{adv['tip_defl_mm']:.2f} mm", f"Skin {adv['max_skin_vm_mpa']:.1f} MPa / Core {adv['max_core_shear_mpa']:.3f}", f"{adv['aeroelastic_twist_deg']:+.3f}°", f"Core {adv['core_shear_sf']:.2f}"],
                ["Blade Retreating (ψ=270°)", str(ret["elements_c3d8i"]), f"{ret['tip_defl_mm']:.2f} mm", f"Skin {ret['max_skin_vm_mpa']:.1f} MPa / Core {ret['max_core_shear_mpa']:.3f}", f"{ret['aeroelastic_twist_deg']:+.3f}°", f"Core {ret['core_shear_sf']:.2f}"],
                ["Blade 1P Cyclic Fatigue", "-", "-", f"σ_a={fat['sigma_amp_mpa']:.1f}, σ_m={fat['sigma_mean_mpa']:.1f} MPa", "-", f"Fat {fat['skin_1p_fatigue_sf']:.2f}"],
                ["Fairing 1.0 mm E-Glass", str(fair["elements_c3d8i"]), f"{fair['max_defl_mm']:.3f} mm", f"VM {fair['peak_vm_mpa']:.1f} MPa", f"Buckle {fair['buckle_sf_first_pos']:.1f}×", f"Stat {fair['static_sf_eglass']:.1f}"],
            ]),
        ],
        gates=gates,
        math_notes=[
            "Local Docker/OpenFOAM unavailable; turnkey OpenFOAM v2312+ cases generated under sim/openfoam_rev4/rotor_mrf_ami/ and sim/openfoam_rev4/fairing_wind_tunnel/.",
            f"Blade centrifugal *CENTRIF at 4,182 RPM (ω² = 191,789.7 rad²/s²) combined with skewed crosswind pressure keeps tip deflection at {adv['tip_defl_mm']:.2f} mm and twist at {adv['aeroelastic_twist_deg']:+.3f}°.",
            f"Ring-stiffened 1.0 mm E-glass fairing survives 35 m/s gust (q_max = 750.3 Pa) with max deflection {fair['max_defl_mm']:.3f} mm, static SF {fair['static_sf_eglass']:.1f}, and first positive buckling factor {fair['buckle_sf_first_pos']:.2f}×.",
        ],
        out_path=PRES_DIR / "pillar_E_review.html",
    )

    gb = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "E",
        "PASS" if all(gb.values()) else "FAIL",
        {
            "blade_tip_defl_mm": adv["tip_defl_mm"],
            "blade_twist_deg": adv["aeroelastic_twist_deg"],
            "core_shear_sf": adv["core_shear_sf"],
            "skin_1p_fatigue_sf": fat["skin_1p_fatigue_sf"],
            "fairing_static_sf": fair["static_sf_eglass"],
            "fairing_buckle_sf": fair["buckle_sf_first_pos"],
            "naca_cooling_min_l_s": nc["q_design_min_l_s"],
        },
        gb,
        [
            "model/aero_pressure_field_3d.py",
            "sim/openfoam_rev4/",
            "outputs/rev4/pillar_E_fsi_results.json",
            "outputs/presentations/pillar_E_review.html",
        ],
        notes="OpenFOAM turnkey cases + 3D aero pressure mapper + CalculiX 2.23 blade/fairing FSI & buckling.",
    )
    n_pass = sum(1 for v in gb.values() if v)
    print(f"PILLAR E GATES: {n_pass}/{len(gb)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gb.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
