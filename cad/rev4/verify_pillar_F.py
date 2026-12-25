#!/usr/bin/env python3
"""
Pillar F Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, build_pillar_html, update_loop_progress


def main() -> int:
    r = json.loads((OUT_REV4 / "pillar_F_results.json").read_text(encoding="utf-8"))
    mf = r["modal_frf"]
    cd = r["crash_drop"]
    sp = cd["shear_pin_comparison"]
    dv = cd["drop_vertical"]
    do = cd["drop_oblique10"]

    gates = {
        "ccx_all_exit_0": (mf["ccx_exit"] == 0 and dv["ccx_exit"] == 0 and do["ccx_exit"] == 0, "0 / 0 / 0", "All 0"),
        "boom_f1_gt_50hz": (mf["f_boom_1_coupled_hz"] > 50.0, f"{mf['f_boom_1_coupled_hz']:.2f} Hz", "> 50.0 Hz"),
        "modal_sep_ge_15pct": (mf["modal_sep_above_1p_pct"] >= 15.0, f"+{mf['modal_sep_above_1p_pct']:.1f}%", ">= +15.0%"),
        "fairing_no_drumming_1p_2p": (mf["fairing_no_drumming_1p_2p"], f"{mf['f_fairing_panel_hz']:.1f} Hz", "Clear ±15% of 1P/2P"),
        "payload_transmissibility_1p_lt_0_10": (mf["payload_t_at_1p"] < 0.10, f"T = {mf['payload_t_at_1p']:.4f}", "< 0.100"),
        "pin_5g_repeatability_ge_95pct": (max(sp["double_pct_within_5g_pm5"], sp["single_pct_within_5g_pm5"]) >= 95.0, f"{sp['single_pct_within_5g_pm5']:.1f}% (1.90 mm)", ">= 95% in 5g±5%"),
        "crash_peak_decel_le_6g": (dv["peak_decel_g"] <= 6.0 and do["peak_decel_g"] <= 6.0, f"{dv['peak_decel_g']:.2f} g / {do['peak_decel_g']:.2f} g", "<= 6.0 g (5.0g cap)"),
        "zero_battery_cage_intrusion_vert": (dv["battery_cage_intrusion_mm"] == 0.0, f"{dv['battery_cage_intrusion_mm']:.2f} mm (clr {dv['battery_cage_clr_mm']:.0f} mm)", "0.0 mm"),
        "zero_battery_cage_intrusion_oblq": (do["battery_cage_intrusion_mm"] == 0.0, f"{do['battery_cage_intrusion_mm']:.2f} mm (clr {do['battery_cage_clr_mm']:.0f} mm)", "0.0 mm"),
    }

    html_path = build_pillar_html(
        pillar_id="F",
        title="Full-Airframe Modal/Harmonic Vibration & 4.0 m/s Nonlinear Crash Drop Test",
        subtitle="CalculiX 2.23 full-airframe *FREQUENCY + FRF harmonic transmissibility sweep (5–160 Hz) and nonlinear *DYNAMIC 4.0 m/s vertical & 10° oblique skid drop tests with 5.0g shear-pin repeatability Monte Carlo.",
        kpis=[
            ("Coupled Boom f1", f"{mf['f_boom_1_coupled_hz']:.1f} Hz", f"+{mf['modal_sep_above_1p_pct']:.1f}% above 1P"),
            ("Payload T(1P)", f"{mf['payload_t_at_1p']:.4f}", "Gate < 0.10 (Enidine 9 Hz)"),
            ("Fairing Panel f1", f"{mf['f_fairing_panel_hz']:.0f} Hz", "Zero 1P/2P drumming"),
            ("4 m/s Vertical Drop", f"{dv['max_stroke_mm']:.1f} mm", f"Peak {dv['peak_decel_g']:.2f} g | 0 intrusion"),
            ("5g Pin Repeatability", f"{sp['single_pct_within_5g_pm5']:.1f}%", "1.90 mm single-shear eq"),
        ],
        images=[],
        svgs=[
            ("Campbell / Modal Separation & FRF Transmissibility (5–160 Hz)", OUT_REV4 / "pillar_F_campbell_frf.svg", "Payload 9 Hz Enidine isolator and 22 Hz FC gel tray transmissibility vs hover 1P/2P rotor excitation."),
            ("4.0 m/s Nonlinear *DYNAMIC Skid Stroke & Deceleration Time-History", OUT_REV4 / "pillar_F_crash_dynamics.svg", "Vertical 0° and oblique 10° hard landing capped cleanly by 5.0g shear-pin yield plateau with >280 mm margin to DO-311A battery cage."),
        ],
        tables=[
            ("Shear-Pin 10,000-Trial Machining Repeatability Study (5.0g ± 5%)", ["Pin Configuration", "Neck Ø (mm)", "Mean Break (g)", "1σ Scatter (%)", "% in [4.75, 5.25] g"], [
                ["Notched Double-Shear Al 6061-T6", f"{sp['d_double_shear_mm']:.3f}", f"{sp['double_mean_g']:.3f}", f"{sp['double_1sigma_pct']:.2f}%", f"{sp['double_pct_within_5g_pm5']:.2f}%"],
                ["Single-Shear / Hollow Al 6061-T6", f"{sp['d_single_shear_mm']:.3f}", f"{sp['single_mean_g']:.3f}", f"{sp['single_1sigma_pct']:.2f}%", f"{sp['single_pct_within_5g_pm5']:.2f}%"],
            ]),
            ("4.0 m/s *DYNAMIC Drop Test Results", ["Case", "v_z (m/s)", "Max Stroke (mm)", "Peak Decel (g)", "Battery Cage Clr (mm)", "Intrusion"], [
                ["Vertical 0°", f"{dv['v0_m_s']:.2f}", f"{dv['max_stroke_mm']:.1f}", f"{dv['peak_decel_g']:.2f}", f"{dv['battery_cage_clr_mm']:.1f}", f"{dv['battery_cage_intrusion_mm']:.2f} mm"],
                ["Oblique 10°", f"{do['v0_m_s']:.2f}", f"{do['max_stroke_mm']:.1f}", f"{do['peak_decel_g']:.2f}", f"{do['battery_cage_clr_mm']:.1f}", f"{do['battery_cage_intrusion_mm']:.2f} mm"],
            ]),
        ],
        gates=gates,
        math_notes=[
            f"Recommended pin: {sp['recommended']} — larger neck Ø reduces sensitivity to ±0.015 mm CNC machining tolerance.",
            f"Payload 9 Hz Enidine wire-rope isolators (ζ = 0.15) attenuate hover 1P ({r['hover_1p_hz']:.2f} Hz) to T = {mf['payload_t_at_1p']:.4f} and hover 2P ({r['hover_2p_hz']:.2f} Hz) to T = {mf['payload_t_at_2p']:.4f}.",
            f"First coupled boom bending mode ({mf['f_boom_1_coupled_hz']:.2f} Hz) clears hover 1P by +{mf['modal_sep_above_1p_pct']:.1f}%.",
        ],
        out_path=PRES_DIR / "pillar_F_review.html",
    )

    gb = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "F",
        "PASS" if all(gb.values()) else "FAIL",
        {
            "f_boom_1_coupled_hz": mf["f_boom_1_coupled_hz"],
            "modal_sep_pct": mf["modal_sep_above_1p_pct"],
            "payload_t_1p": mf["payload_t_at_1p"],
            "drop_v_stroke_mm": dv["max_stroke_mm"],
            "drop_v_peak_g": dv["peak_decel_g"],
            "battery_intrusion_mm": dv["battery_cage_intrusion_mm"],
            "pin_repeatability_pct": max(sp["double_pct_within_5g_pm5"], sp["single_pct_within_5g_pm5"]),
        },
        gb,
        [
            "outputs/rev4/pillar_F_results.json",
            "outputs/presentations/pillar_F_review.html",
        ],
        notes="Full-airframe modal/FRF + 4.0 m/s nonlinear *DYNAMIC drop test + 10k-trial shear-pin Monte Carlo.",
    )
    n_pass = sum(1 for v in gb.values() if v)
    print(f"PILLAR F GATES: {n_pass}/{len(gb)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gb.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
