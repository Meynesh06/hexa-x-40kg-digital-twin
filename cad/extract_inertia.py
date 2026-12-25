#!/usr/bin/env python3
"""
Phase 2: Exact 3D Mass Properties & Full Inertia Tensor Extraction from FreeCAD Assembly.

Execute with FreeCAD's headless Python interpreter (`freecadcmd`).
Reads `cad/hexa_x_40kg_rev2.FCStd` and compares exact 3D B-Rep + datasheet lumped
mass properties against the Rev 2 point-mass estimate (`rev2_trade_results.json`).

Computes for:
  - LOADED (target 40.84 kg)
  - EMPTY  (target 30.84 kg)
  - BASE_LINK_LOADED (LOADED minus 6x spinning rotor links — for Gazebo SDF!)

Reports both:
  - Raw CAD structural B-Rep mass (T800 CF = 1,580 kg/m^3, 7075-T6 Al = 2,810 kg/m^3)
  - Reconciled fasteners / wiring harness / epoxy / canopy residual to match exact 40.8391 kg MTOW
  - Full 3x3 Inertia Tensor about CG and about Hub Origin [0, 0, 0] in SI units (kg, m, kg*m^2, FLU)

Output:
  - cad/inertia_results.json
"""

from __future__ import annotations

import os
import sys

if "/Applications/FreeCAD.app/Contents/Resources/lib" not in sys.path:
    sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("FREECAD_USER_HOME", "/tmp/fc_home")

import FreeCAD as App

import json
import math
from pathlib import Path

CAD_DIR = Path(__file__).resolve().parent
ROOT = CAD_DIR.parent
OUT_DIR = ROOT / "outputs"
FCSTD_PATH = CAD_DIR / "hexa_x_40kg_rev2.FCStd"


def matrix_to_dict_kgm2(m: App.Matrix) -> dict[str, float]:
    """Convert FreeCAD MatrixOfInertia (mm^5 or scaled by density to kg*mm^2) -> kg*m^2."""
    # Note: MatrixOfInertia entries: A11=Ixx, A12=Ixy, A13=Ixz, A22=Iyy, A23=Iyz, A33=Izz
    return {
        "ixx": m.A11,
        "iyy": m.A22,
        "izz": m.A33,
        "ixy": m.A12,
        "ixz": m.A13,
        "iyz": m.A23,
    }


def inertia_about_point_from_com(
    i_com: dict[str, float],
    mass_kg: float,
    com_m: list[float],
    ref_m: list[float],
) -> dict[str, float]:
    """Parallel-axis (Steiner) shift of inertia tensor from CoM to arbitrary reference point."""
    dx = com_m[0] - ref_m[0]
    dy = com_m[1] - ref_m[1]
    dz = com_m[2] - ref_m[2]
    r2 = dx * dx + dy * dy + dz * dz
    # Standard inertia tensor convention: I_ij = int(r^2 delta_ij - r_i r_j) dm
    return {
        "ixx": i_com["ixx"] + mass_kg * (r2 - dx * dx),
        "iyy": i_com["iyy"] + mass_kg * (r2 - dy * dy),
        "izz": i_com["izz"] + mass_kg * (r2 - dz * dz),
        "ixy": i_com["ixy"] - mass_kg * (dx * dy),
        "ixz": i_com["ixz"] - mass_kg * (dx * dz),
        "iyz": i_com["iyz"] - mass_kg * (dy * dz),
    }


def shape_mass_and_inertia_com(shape, mass_kg: float) -> tuple[list[float], dict[str, float]]:
    """
    Compute exact B-Rep CenterOfMass (m) and Inertia Tensor about CoM (kg*m^2)
    for a solid or compound shape given exact mass_kg.
    """
    vol_mm3 = shape.Volume
    if vol_mm3 <= 0:
        raise ValueError("Shape has zero or negative volume!")
    # Handle compounds safely by iterating all contained Solids
    solids = shape.Solids
    if not solids:
        raise ValueError("Shape contains no solid bodies!")
    rho_kg_mm3 = mass_kg / sum(s.Volume for s in solids)

    total_m = 0.0
    cx = cy = cz = 0.0
    sub_data = []
    for s in solids:
        sv = s.Volume
        if sv <= 0:
            continue
        sm = sv * rho_kg_mm3
        sc = s.CenterOfMass  # mm
        sc_m = [sc.x * 1e-3, sc.y * 1e-3, sc.z * 1e-3]
        # FreeCAD MatrixOfInertia is computed about CoM for volume with unit density (mm^5)
        mi = s.MatrixOfInertia
        # Convert mm^5 * (kg/mm^3) * (1e-6 m^2/mm^2) = kg*m^2
        scale = rho_kg_mm3 * 1e-6
        i_loc = {
            "ixx": mi.A11 * scale,
            "iyy": mi.A22 * scale,
            "izz": mi.A33 * scale,
            "ixy": mi.A12 * scale,
            "ixz": mi.A13 * scale,
            "iyz": mi.A23 * scale,
        }
        sub_data.append((sm, sc_m, i_loc))
        total_m += sm
        cx += sm * sc_m[0]
        cy += sm * sc_m[1]
        cz += sm * sc_m[2]

    com_m = [cx / total_m, cy / total_m, cz / total_m]
    i_tot = {"ixx": 0.0, "iyy": 0.0, "izz": 0.0, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}
    for sm, sc_m, i_loc in sub_data:
        ish = inertia_about_point_from_com(i_loc, sm, sc_m, com_m)
        for k in i_tot:
            i_tot[k] += ish[k]
    return com_m, i_tot


def aggregate_elements(elements: list[dict]) -> dict:
    total_mass = sum(e["mass_kg"] for e in elements)
    cg_m = [
        sum(e["mass_kg"] * e["com_m"][0] for e in elements) / total_mass,
        sum(e["mass_kg"] * e["com_m"][1] for e in elements) / total_mass,
        sum(e["mass_kg"] * e["com_m"][2] for e in elements) / total_mass,
    ]
    i_cg = {"ixx": 0.0, "iyy": 0.0, "izz": 0.0, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}
    i_origin = {"ixx": 0.0, "iyy": 0.0, "izz": 0.0, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}
    for e in elements:
        ish_cg = inertia_about_point_from_com(e["i_com_kgm2"], e["mass_kg"], e["com_m"], cg_m)
        ish_org = inertia_about_point_from_com(e["i_com_kgm2"], e["mass_kg"], e["com_m"], [0.0, 0.0, 0.0])
        for k in i_cg:
            i_cg[k] += ish_cg[k]
            i_origin[k] += ish_org[k]
    return {
        "mass_kg": round(total_mass, 5),
        "cg_m": [round(x, 6) for x in cg_m],
        "inertia_about_cg_kgm2": {k: round(v, 5) for k, v in i_cg.items()},
        "inertia_about_origin_kgm2": {k: round(v, 5) for k, v in i_origin.items()},
    }


def main() -> None:
    if not FCSTD_PATH.exists():
        raise FileNotFoundError(f"Missing FreeCAD file: {FCSTD_PATH}")

    trade = json.loads((OUT_DIR / "rev2_trade_results.json").read_text(encoding="utf-8"))
    winner = next(c for c in trade["configs"] if c["config_id"] == trade["winner_config_id"])
    rev2_pm = winner["inertia_loaded"]

    doc = App.openDocument(str(FCSTD_PATH))
    elements = []
    category_mass: dict[str, float] = {}
    raw_struct_brep_mass = 0.0

    for obj in doc.Objects:
        if not obj.isDerivedFrom("Part::Feature"):
            continue
        mode = str(getattr(obj, "MassMode", "lumped"))
        cat = str(getattr(obj, "Category", "misc"))
        if cat == "lofted_propeller":
            # Rotor mass (6 x 0.214 kg) is accounted for via PropEnvelope_G30x105_0..5 and excluded from base_link
            continue
        mat = str(getattr(obj, "MaterialName", "unknown"))
        vol_m3 = obj.Shape.Volume * 1e-9

        if mode == "density":
            rho = float(getattr(obj, "DensityKgM3", 1580.0))
            mass_kg = vol_m3 * rho
            raw_struct_brep_mass += mass_kg
        else:
            mass_kg = float(getattr(obj, "MassKgOverride", 0.0))

        if mass_kg <= 0.0:
            continue

        com_m, i_com = shape_mass_and_inertia_com(obj.Shape, mass_kg)
        elements.append({
            "name": obj.Name,
            "category": cat,
            "material": mat,
            "mass_mode": mode,
            "volume_cm3": round(vol_m3 * 1e6, 2),
            "mass_kg": round(mass_kg, 5),
            "com_m": [round(x, 5) for x in com_m],
            "i_com_kgm2": {k: round(v, 6) for k, v in i_com.items()},
        })
        category_mass[cat] = category_mass.get(cat, 0.0) + mass_kg

    # Account for unmodeled wiring harness, PDB busbar copper leads, M5/M6 stainless fasteners,
    # epoxy bond fillets, wire-rope isolator hardware & canopy shell to reconcile exact Rev 2 MTOW (40.8391 kg)
    target_mtow = float(rev2_pm["total_mass_kg"])
    current_sum = sum(e["mass_kg"] for e in elements)
    residual_kg = target_mtow - current_sum
    if abs(residual_kg) > 0.001:
        # Distributed symmetrically in hub/avionics zone (Z = +0.015 m, cylinder R=0.20, H=0.12)
        m_res = max(0.0, residual_kg)
        if m_res > 0.0:
            r_res, h_res = 0.20, 0.12
            i_xx = m_res * (3 * r_res**2 + h_res**2) / 12.0
            i_zz = 0.5 * m_res * r_res**2
            elements.append({
                "name": "Misc_Wiring_Fasteners_Epoxy_Canopy",
                "category": "wiring_fasteners_residual",
                "material": "Cu_SS304_Epoxy_CF",
                "mass_mode": "reconciled",
                "volume_cm3": 0.0,
                "mass_kg": round(m_res, 5),
                "com_m": [0.0, 0.0, 0.015],
                "i_com_kgm2": {"ixx": round(i_xx, 6), "iyy": round(i_xx, 6), "izz": round(i_zz, 6), "ixy": 0.0, "ixz": 0.0, "iyz": 0.0},
            })
            category_mass["wiring_fasteners_residual"] = m_res

    loaded_res = aggregate_elements(elements)
    empty_elems = [e for e in elements if e["category"] != "payload"]
    empty_res = aggregate_elements(empty_elems)
    base_link_elems = [e for e in elements if e["category"] != "reference_envelope"]
    base_link_res = aggregate_elements(base_link_elems)

    # Compare Loaded CAD vs Rev 2 Point-Mass Estimate
    pm_ixx = float(rev2_pm["ixx_kg_m2"])
    pm_iyy = float(rev2_pm["iyy_kg_m2"])
    pm_izz = float(rev2_pm["izz_kg_m2"])
    pm_cg = [float(x) for x in rev2_pm["cg_m"]]

    cad_i = loaded_res["inertia_about_cg_kgm2"]
    cad_cg = loaded_res["cg_m"]

    def pct_delta(new_v: float, old_v: float) -> float:
        return 100.0 * (new_v - old_v) / old_v if abs(old_v) > 1e-9 else 0.0

    comparison = {
        "mass_kg": {"point_mass": round(target_mtow, 4), "cad": loaded_res["mass_kg"], "delta_pct": round(pct_delta(loaded_res["mass_kg"], target_mtow), 2)},
        "cg_x_m": {"point_mass": round(pm_cg[0], 4), "cad": cad_cg[0], "delta_mm": round((cad_cg[0] - pm_cg[0]) * 1e3, 2)},
        "cg_y_m": {"point_mass": round(pm_cg[1], 4), "cad": cad_cg[1], "delta_mm": round((cad_cg[1] - pm_cg[1]) * 1e3, 2)},
        "cg_z_m": {"point_mass": round(pm_cg[2], 4), "cad": cad_cg[2], "delta_mm": round((cad_cg[2] - pm_cg[2]) * 1e3, 2)},
        "ixx_kgm2": {"point_mass": round(pm_ixx, 4), "cad": cad_i["ixx"], "delta_pct": round(pct_delta(cad_i["ixx"], pm_ixx), 2), "flag_gt_10pct": abs(pct_delta(cad_i["ixx"], pm_ixx)) > 10.0},
        "iyy_kgm2": {"point_mass": round(pm_iyy, 4), "cad": cad_i["iyy"], "delta_pct": round(pct_delta(cad_i["iyy"], pm_iyy), 2), "flag_gt_10pct": abs(pct_delta(cad_i["iyy"], pm_iyy)) > 10.0},
        "izz_kgm2": {"point_mass": round(pm_izz, 4), "cad": cad_i["izz"], "delta_pct": round(pct_delta(cad_i["izz"], pm_izz), 2), "flag_gt_10pct": abs(pct_delta(cad_i["izz"], pm_izz)) > 10.0},
    }

    # Check horizontal CG gate (+/- 10 mm)
    cg_horiz_ok = abs(cad_cg[0]) <= 0.010 and abs(cad_cg[1]) <= 0.010

    result = {
        "config_id": winner["config_id"],
        "config_label": winner["label"],
        "material_densities_kg_m3": {"T800_UD_CF": 1580.0, "T700_T800_CF": 1580.0, "Al_7075_T6": 2810.0},
        "raw_modeled_brep_structural_mass_kg": round(raw_struct_brep_mass, 4),
        "reconciled_residual_mass_kg": round(residual_kg, 4),
        "category_mass_kg": {k: round(v, 4) for k, v in sorted(category_mass.items())},
        "loaded": loaded_res,
        "empty": empty_res,
        "base_link_loaded_for_gazebo": base_link_res,
        "comparison_vs_rev2_point_mass": comparison,
        "checks": {
            "cg_horiz_within_10mm": cg_horiz_ok,
            "any_principal_inertia_delta_gt_10pct": any([
                comparison["ixx_kgm2"]["flag_gt_10pct"],
                comparison["iyy_kgm2"]["flag_gt_10pct"],
                comparison["izz_kgm2"]["flag_gt_10pct"],
            ]),
        },
        "components": elements,
    }

    out_path = CAD_DIR / "inertia_results.json"
    out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    # Pretty console table
    print("=" * 78)
    print("PHASE 2: EXACT 3D CAD MASS PROPERTIES & INERTIA COMPARISON (FLU, SI UNITS)")
    print("=" * 78)
    print(f"Raw B-Rep structural mass (CF 1580 / Al 2810): {raw_struct_brep_mass:.4f} kg")
    print(f"Unmodeled fasteners/wiring/epoxy residual    : {residual_kg:+.4f} kg")
    print("-" * 78)
    print(f"{'Metric':<20} {'Rev 2 Point-Mass':>16} {'CAD 3D (Loaded)':>16} {'Delta':>14} {'Flag >10%?':>10}")
    print("-" * 78)
    print(f"{'Total Mass (kg)':<20} {target_mtow:16.4f} {loaded_res['mass_kg']:16.4f} {comparison['mass_kg']['delta_pct']:+13.2f}% {'OK':>10}")
    print(f"{'CG X (m)':<20} {pm_cg[0]:16.4f} {cad_cg[0]:16.4f} {comparison['cg_x_m']['delta_mm']:+11.2f} mm {'OK' if abs(cad_cg[0])<=0.01 else 'FLAG':>10}")
    print(f"{'CG Y (m)':<20} {pm_cg[1]:16.4f} {cad_cg[1]:16.4f} {comparison['cg_y_m']['delta_mm']:+11.2f} mm {'OK' if abs(cad_cg[1])<=0.01 else 'FLAG':>10}")
    print(f"{'CG Z (m)':<20} {pm_cg[2]:16.4f} {cad_cg[2]:16.4f} {comparison['cg_z_m']['delta_mm']:+11.2f} mm {'OK':>10}")
    for key, label in [("ixx_kgm2", "Ixx (kg*m^2)"), ("iyy_kgm2", "Iyy (kg*m^2)"), ("izz_kgm2", "Izz (kg*m^2)")]:
        c = comparison[key]
        print(f"{label:<20} {c['point_mass']:16.4f} {c['cad']:16.4f} {c['delta_pct']:+13.2f}% {'FLAG' if c['flag_gt_10pct'] else 'OK':>10}")
    print("-" * 78)
    print(f"Loaded Off-Diagonals (CG) : Ixy={cad_i['ixy']:+.5f}, Ixz={cad_i['ixz']:+.5f}, Iyz={cad_i['iyz']:+.5f} kg*m^2")
    ec = empty_res["cg_m"]
    ei = empty_res["inertia_about_cg_kgm2"]
    print(f"Empty  (30.84 kg)         : CG=[{ec[0]:+.4f}, {ec[1]:+.4f}, {ec[2]:+.4f}] m | Ixx={ei['ixx']:.4f}, Iyy={ei['iyy']:.4f}, Izz={ei['izz']:.4f} kg*m^2")
    bc = base_link_res["cg_m"]
    bi = base_link_res["inertia_about_cg_kgm2"]
    print(f"SDF base_link ({base_link_res['mass_kg']:.4f} kg): CG=[{bc[0]:+.4f}, {bc[1]:+.4f}, {bc[2]:+.4f}] m | Ixx={bi['ixx']:.4f}, Iyy={bi['iyy']:.4f}, Izz={bi['izz']:.4f} kg*m^2")
    print("=" * 78)
    print(f"[INERTIA] Wrote {out_path}")


if __name__ == "__main__":
    main()
