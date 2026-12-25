#!/usr/bin/env python3
"""
Pillar B Verification Gate Checker & Executive HTML Review Generator.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, PRES_DIR, SUBASM_DIR, build_pillar_html, update_loop_progress


def main() -> int:
    data = json.loads((OUT_REV4 / "pillar_B_math.json").read_text(encoding="utf-8"))
    m = data["math"]
    pe = m["pdb_electrical"]
    pr = m["protection"]
    th = m["thermal_45c_budget_w"]
    pdb_c = data["pdb_cad"]["pdb_collisions"]
    bat_c = data["battery_cad"]["battery_collisions"]

    with (OUT_REV4 / "pillar_B_bom.csv").open(encoding="utf-8") as f:
        bom_dict = list(csv.DictReader(f))
    bom_rows = [[r["part_number"], r["name"], r["qty"], r["material"], r["unit_mass_g"], r["total_mass_g"], r["fastener_spec"], r["torque_nm"], r["loctite_adhesive"]] for r in bom_dict]
    tot_elec_kg = sum(float(r["total_mass_g"]) for r in bom_dict) / 1000.0
    clr_rows = [[c["path"], f"{c['gap_mm']:.2f} mm", f"{c['req_mm']:.2f} mm", c["insulation"], "SAFE" if not c["short_risk"] else "RISK"] for c in m["clearance_checks"]]

    gates = {
        "v_drop_hover_lt_0_5pct": (pe["v_drop_hover_pct"] < 0.5, f"{pe['v_drop_hover_pct']:.3f}%", "< 0.500%"),
        "busbar_dt_gust_30s_lt_25k": (pe["busbar_dt_gust_30s_k"] < 25.0, f"{pe['busbar_dt_gust_30s_k']:.2f} K", "< 25.0 K"),
        "busbar_dt_gust_steady_lt_25k": (pe["busbar_dt_gust_steady_k"] < 25.0, f"{pe['busbar_dt_gust_steady_k']:.2f} K", "< 25.0 K"),
        "fuse_voltage_ge_70v": (pr["fuse_voltage_rating_v"] >= 70.0, f"{pr['fuse_voltage_rating_v']:.0f} V", ">= 70 V"),
        "fuse_aic_ge_2500a": (pr["fuse_aic_a"] >= 2500.0, f"{pr['fuse_aic_a']:.0f} A", ">= 2,500 A"),
        "dcdc_isolation_ge_1500v": (pr["dcdc_isolation_v"] >= 1500.0, f"{pr['dcdc_isolation_v']:.0f} V", ">= 1,500 V"),
        "zero_cf_short_paths": (m["short_paths"] == 0, f"{m['short_paths']}", "0"),
        "zero_cad_collisions": (len(pdb_c) == 0 and len(bat_c) == 0, f"{len(pdb_c) + len(bat_c)}", "0"),
        "electrical_mass_verified": (17.0 <= tot_elec_kg <= 17.5, f"{tot_elec_kg:.3f} kg", "17.0–17.5 kg"),
        "subasm_fcstd_exist": ((SUBASM_DIR / "pillar_B_03_power_pdb.FCStd").exists() and (SUBASM_DIR / "pillar_B_04_battery_bay.FCStd").exists(), "2/2 saved", "2/2"),
    }

    html_path = build_pillar_html(
        pillar_id="B",
        title="Granular Power, 70V Protection & DO-311A Battery Bay",
        subtitle="3× removable 14S1P 11 Ah semi-solid slide-in trays with Nomex/mica DO-311A barriers, 300A laminated Cu PDB, 3× Littelfuse MIDI/MEGA 70V (2,500 A AIC) fuses, AS150U anti-spark, isolated 24V/200W DC-DC & dual redundant BECs.",
        kpis=[
            ("Hover V-Drop", f"{pe['v_drop_hover_pct']:.3f}%", f"{pe['v_drop_hover_v']:.3f} V @ 100 A"),
            ("Peak Gust ΔT (30s)", f"{pe['busbar_dt_gust_30s_k']:.1f} K", f"{pe['busbar_temp_gust_30s_c']:.1f} °C @ 45 °C amb"),
            ("Fuse Protection", "70V / 2500A", "3× MIDI/MEGA 125 A/string"),
            ("Total Energy", "5,128 Wh", "14S3P 33 Ah (16.46 kg)"),
            ("45 °C Power Heat", f"{th['total_power_heat_hover_w']:.1f} W", "Battery IR + PDB + DC-DC + BEC"),
        ],
        images=[
            ("Power Distribution & Protection Deck", OUT_REV4 / "pillar_B_pdb_iso.png", "300A laminated Cu busbars (1.5 mm Kapton/FR4 spacing), 3× AS150U, 3× MIDI 70V fuses, isolated 24V/200W DC-DC + ferrite choke, and dual redundant 5V/12V BECs on FR4/PEEK standoffs."),
            ("DO-311A Slide-In Battery Bay Cutaway", OUT_REV4 / "pillar_B_battery_cutaway.png", "3× 14S1P 11 Ah packs, Nomex/mica thermal-runaway dividers, bottom silicone compression pads, dual mechanical latches, secondary Kevlar straps & NTC thermistor blocks."),
        ],
        svgs=[
            ("Power-Tree, Protection & Isolation Schematic", OUT_REV4 / "pillar_B_power_tree.svg", "Full 14S3P parallel string fusing, AS150U pre-charge, laminated PDB, motor ESC bus, 1,500 V isolated payload DC-DC, and dual redundant avionics BECs."),
            ("PDB Voltage Drop & Busbar Thermal Rise", OUT_REV4 / "pillar_B_thermal_vdrop.svg", "Hover (100 A) and peak gust (240 A) resistance loss and transient/steady temperature rise above 45 °C Delhi ambient."),
        ],
        tables=[
            ("Pillar B Part-Level BOM & Torque Schedule", ["P/N", "Name", "Qty", "Material", "Unit (g)", "Total (g)", "Fastener", "Torque (N·m)", "Lock/Bond"], bom_rows),
            ("Dielectric & Carbon-Fiber Short-Circuit Clearance Audit", ["Creepage / Clearance Path", "Actual Gap", "IPC-2221B Req", "Barrier", "Status"], clr_rows),
        ],
        gates=gates,
        math_notes=[
            f"Effective PDB resistance (busbars + 3× parallel MIDI 70V + 3× AS150U + joints) = {pe['r_pdb_total_mohm']} mΩ at 65 °C copper temp.",
            f"Hover loss (100 A) = {pe['p_loss_hover_w']} W ({pe['v_drop_hover_pct']}% drop); 240 A peak gust loss = {pe['p_loss_gust_w']} W ({pe['v_drop_gust_pct']}% drop).",
            f"Thermal budget @ 45 °C hover: Battery I²R = {th['battery_3p_ir_hover_w']} W + PDB = {th['pdb_hover_w']} W + DC-DC 200W = {th['dcdc_24v_200w_loss_w']} W + Dual BEC = {th['dual_bec_loss_w']} W → {th['total_power_heat_hover_w']} W total.",
            "All conductive paths isolated from structural T800/T700 CF via FR4/PEEK standoffs, Kapton HN + FR4 lamination, Nomex 410 + mica liners, and UL94-V0 PA66 housings.",
        ],
        out_path=PRES_DIR / "pillar_B_review.html",
    )

    gate_bools = {k: v[0] for k, v in gates.items()}
    update_loop_progress(
        "B",
        "PASS" if all(gate_bools.values()) else "FAIL",
        {
            "v_drop_hover_pct": pe["v_drop_hover_pct"],
            "busbar_dt_gust_30s_k": pe["busbar_dt_gust_30s_k"],
            "busbar_dt_gust_steady_k": pe["busbar_dt_gust_steady_k"],
            "r_pdb_total_mohm": pe["r_pdb_total_mohm"],
            "total_power_heat_hover_w": th["total_power_heat_hover_w"],
            "total_electrical_kg": round(tot_elec_kg, 4),
        },
        gate_bools,
        [
            "cad/subassemblies/pillar_B_03_power_pdb.FCStd",
            "cad/subassemblies/pillar_B_04_battery_bay.FCStd",
            "outputs/rev4/pillar_B_bom.csv",
            "outputs/presentations/pillar_B_review.html",
        ],
        notes="Laminated Cu PDB (1.5 mm gap) lowers both inductance/EMI and I^2R drop.",
    )
    n_pass = sum(1 for v in gate_bools.values() if v)
    print(f"PILLAR B GATES: {n_pass}/{len(gate_bools)} PASS")
    for k, (ok, act, tgt) in gates.items():
        if not ok:
            print(f"  FAIL: {k} actual={act} target={tgt}")
    print(f"HTML: {html_path}")
    return 0 if all(gate_bools.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
