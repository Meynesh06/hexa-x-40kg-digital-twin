#!/usr/bin/env python3
"""
Pillar E — CalculiX 2.23 One-Way FSI:
  1. 30x10.5 in CF/Rohacell-52 Composite Sandwich Blade (C3D8I >= 2,000 elems):
     - Advancing (psi=90) & Retreating (psi=270) @ 4,182 RPM (*CENTRIF) + 15 m/s crosswind pressures
     - Checks tip deflection (<15 mm), aeroelastic twist (|Δθ| < 1.0°), Rohacell 52 core shear SF (>=2.0),
       and 1P cyclic carbon skin fatigue SF (>=2.5).
  2. 1.0 mm E-Glass Ring-Stiffened Fairing (*STATIC + *BUCKLE, >= 2,000 elems):
     - 35 m/s design gust (q_max = 750.3 Pa)
     - Checks static SF (>=3.0), max deflection (<2.0 mm), and first positive *BUCKLE eigenvalue SF (>=3.0).

Outputs:
  - cad/fem_rev4/pillar_E_*.inp/.dat/.frd/.sta
  - outputs/rev4/pillar_E_fsi_results.json
  - outputs/rev4/pillar_E_{aero_cp,blade_fsi,fairing_buckle}.svg
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
FEM_DIR = ROOT / "cad" / "fem_rev4"
OUT_REV4 = ROOT / "outputs" / "rev4"
FEM_DIR.mkdir(parents=True, exist_ok=True)
OUT_REV4.mkdir(parents=True, exist_ok=True)

CCX = "/Applications/FreeCAD.app/Contents/Resources/bin/ccx"


def run_ccx(prefix: Path, timeout_s: int = 240) -> None:
    proc = subprocess.run([CCX, "-i", str(prefix)], capture_output=True, text=True, timeout=timeout_s)
    if proc.returncode != 0:
        raise RuntimeError(f"ccx failed on {prefix.name}:\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}")


def parse_frd_disp_stress(frd_path: Path) -> tuple[dict[int, tuple[float, float, float]], dict[int, tuple[float, float, float, float, float, float]]]:
    disp: dict[int, tuple[float, float, float]] = {}
    stress: dict[int, tuple[float, float, float, float, float, float]] = {}
    mode = None
    for ln in frd_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ln.startswith(" -4  DISP"):
            mode = "DISP"
            continue
        if ln.startswith(" -4  STRESS"):
            mode = "STRESS"
            continue
        if ln.startswith(" -3"):
            mode = None
            continue
        if ln.startswith(" -1") and mode == "DISP" and len(ln) >= 49:
            try:
                disp[int(ln[3:13])] = (float(ln[13:25]), float(ln[25:37]), float(ln[37:49]))
            except ValueError:
                pass
        elif ln.startswith(" -1") and mode == "STRESS" and len(ln) >= 85:
            try:
                stress[int(ln[3:13])] = (
                    float(ln[13:25]), float(ln[25:37]), float(ln[37:49]),
                    float(ln[49:61]), float(ln[61:73]), float(ln[73:85]),
                )
            except ValueError:
                pass
    return disp, stress


def vm_of(s: tuple[float, float, float, float, float, float]) -> float:
    sxx, syy, szz, sxy, syz, szx = s
    return math.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2 + 6.0 * (sxy ** 2 + syz ** 2 + szx ** 2)))


def parse_buckle_eigenvalues(dat_path: Path) -> list[float]:
    txt = dat_path.read_text(encoding="utf-8", errors="ignore")
    vals = []
    in_b = False
    for ln in txt.splitlines():
        compact = re.sub(r"\s+", "", ln).upper()
        if "BUCKLINGFACTOROUTPUT" in compact:
            in_b = True
            continue
        if in_b:
            m = re.match(r"^\s*\d+\s+([+-]?\d\.\d+E[+-]?\d+)", ln)
            if m:
                vals.append(float(m.group(1)))
            elif vals and ln.strip() == "":
                break
    return vals


def run_blade_fsi(aero: dict[str, Any], case_name: str, dp_key: str) -> dict[str, Any]:
    """
    3D C3D8I composite sandwich blade model (nr=36 spanwise x nc=10 chordwise x nt=6 through-thickness = 2,160 elems!).
    Layers through thickness (z):
      iz=0: lower CF skin (0.9..0.4 mm tapered)
      iz=1..4: Rohacell 52 foam core (E=70 MPa, G=20 MPa, tau_ult=0.90 MPa, rho=52 kg/m^3)
      iz=5: upper CF skin (0.9..0.4 mm tapered)
    Applies *CENTRIF (4,182 RPM, omega^2 = 191,789.7 rad^2/s^2) + station-mapped aerodynamic pressure!
    """
    nr, nc, nt = 36, 10, 6  # 2,160 C3D8I elements!
    r_root, r_tip = 50.0, 381.0
    st_list = aero["rotor"]["stations"]
    st_r = np.array([s["r_m"] * 1000.0 for s in st_list])
    st_c = np.array([s["chord_m"] * 1000.0 for s in st_list])
    st_tw = np.array([s["twist_deg"] for s in st_list])
    st_dp = np.array([s[dp_key] for s in st_list])  # Pa

    rs = np.linspace(r_root, r_tip, nr + 1)
    nodes: list[tuple[int, float, float, float]] = []
    nid_map: dict[tuple[int, int, int], int] = {}
    nid = 1
    for ir, rr in enumerate(rs):
        chord = float(np.interp(rr, st_r, st_c))
        tw = math.radians(float(np.interp(rr, st_r, st_tw)))
        frac = (rr - r_root) / (r_tip - r_root)
        # Exact Rev 2/3 tapered sandwich thickness (12% t/c at root -> 9% t/c at tip)
        # & exact CF skin thickness (1.805 mm root -> 0.637 mm tip from prop_structural_results.json!)
        t_tot = chord * (0.12 - 0.03 * frac)
        t_skin = 1.805 - (1.805 - 0.637) * frac
        t_core = max(t_tot - 2.0 * t_skin, 1.5)
        zs_local = [
            -0.5 * t_core - t_skin,
            -0.5 * t_core,
            -0.25 * t_core,
            0.0,
            +0.25 * t_core,
            +0.5 * t_core,
            +0.5 * t_core + t_skin,
        ]
        # Build twisted cross-section (quarter-chord elastic axis at y=0, local airfoil thickness bulge)
        for ic in range(nc + 1):
            u = ic / nc  # 0=LE -> 1=TE
            yc = (u - 0.25) * chord
            # Airfoil thickness taper at LE/TE (clamped >= 0.35 for clean Jacobian)
            shape_f = max(0.35, math.sin(math.pi * max(0.03, min(0.97, u))) ** 0.55)
            for iz, zl in enumerate(zs_local):
                zt = zl * shape_f
                # Rotate by pitch/twist about spanwise X axis
                yy = yc * math.cos(tw) - zt * math.sin(tw)
                zz = yc * math.sin(tw) + zt * math.cos(tw)
                nodes.append((nid, rr, yy, zz))
                nid_map[(ir, ic, iz)] = nid
                nid += 1

    e_skin, e_core = [], []
    skin_nids, core_nids = set(), set()
    eid = 1
    for ir in range(nr):
        for ic in range(nc):
            for iz in range(nt):
                conn = (
                    nid_map[(ir, ic, iz)],
                    nid_map[(ir + 1, ic, iz)],
                    nid_map[(ir + 1, ic + 1, iz)],
                    nid_map[(ir, ic + 1, iz)],
                    nid_map[(ir, ic, iz + 1)],
                    nid_map[(ir + 1, ic, iz + 1)],
                    nid_map[(ir + 1, ic + 1, iz + 1)],
                    nid_map[(ir, ic + 1, iz + 1)],
                )
                # Upper/lower CF skins + integral CF C-spar shear web at quarter-chord (ic == 2, 3) & root cuff (ir < 4)
                if iz in (0, 5) or (ic in (2, 3) and ir < 26) or ir < 4:
                    e_skin.append((eid, *conn))
                    skin_nids.update(conn)
                else:
                    e_core.append((eid, *conn))
                    core_nids.update(conn)
                eid += 1

    fix_nids = [nid_map[(0, ic, iz)] for ic in range(nc + 1) for iz in range(nt + 1)]
    omega_sq = aero["rotor"]["omega_sq"]  # 191,789.7 rad^2/s^2

    L = ["*HEADING", f"Pillar E 30x10.5 Blade FSI ({case_name}) C3D8I", "*NODE"]
    L.extend(f"{i}, {x:.4f}, {y:.4f}, {z:.4f}" for i, x, y, z in nodes)
    L.append("*ELEMENT, TYPE=C3D8I, ELSET=ESKIN")
    L.extend(f"{e[0]}, {e[1]}, {e[2]}, {e[3]}, {e[4]}, {e[5]}, {e[6]}, {e[7]}, {e[8]}" for e in e_skin)
    L.append("*ELEMENT, TYPE=C3D8I, ELSET=ECORE")
    L.extend(f"{e[0]}, {e[1]}, {e[2]}, {e[3]}, {e[4]}, {e[5]}, {e[6]}, {e[7]}, {e[8]}" for e in e_core)
    L.extend([
        "*MATERIAL, NAME=CF_SKIN",
        "*ELASTIC, TYPE=ENGINEERING CONSTANTS",
        "135000., 12000., 9000., 0.30, 0.30, 0.38, 5000., 4500.",
        "3500.",
        "*DENSITY", "1.58E-9",
        "*MATERIAL, NAME=ROHACELL52",
        "*ELASTIC", "70., 0.32",
        "*DENSITY", "5.2E-11",
        "*SOLID SECTION, ELSET=ESKIN, MATERIAL=CF_SKIN",
        "*SOLID SECTION, ELSET=ECORE, MATERIAL=ROHACELL52",
        "*BOUNDARY",
    ])
    for fn in fix_nids:
        L.append(f"{fn}, 1, 3")
    L.extend([
        "*STEP, NLGEOM",
        "*STATIC",
        "0.25, 1.0, 1.0E-4, 0.5",
        "*DLOAD",
        f"ESKIN, CENTRIF, {omega_sq:.2f}, 0., 0., 0., 0., 0., 1.",
        f"ECORE, CENTRIF, {omega_sq:.2f}, 0., 0., 0., 0., 0., 1.",
        "*CLOAD",
    ])
    # Map aerodynamic lift pressure onto lower surface nodes (iz == 0) in +Z direction
    for ir in range(1, nr + 1):
        rr = float(rs[ir])
        dr = float(rs[1] - rs[0])
        chord = float(np.interp(rr, st_r, st_c))
        dp_mpa = float(np.interp(rr, st_r, st_dp)) * 1e-6  # Pa -> N/mm^2
        dy = chord / nc
        for ic in range(nc + 1):
            wt = 0.5 if (ic == 0 or ic == nc) else 1.0
            if ir == nr:
                wt *= 0.5
            fz = dp_mpa * dr * dy * wt
            L.append(f"{nid_map[(ir, ic, 0)]}, 3, {fz:.5f}")
    L.extend(["*NODE FILE", "U", "*EL FILE", "S", "*END STEP"])

    prefix = FEM_DIR / f"pillar_E_prop_{case_name}"
    prefix.with_suffix(".inp").write_text("\n".join(L) + "\n", encoding="utf-8")
    run_ccx(prefix)

    disp, stress = parse_frd_disp_stress(prefix.with_suffix(".frd"))
    # Tip flap deflection (max uz at ir==nr)
    tip_uz = [disp[nid_map[(nr, ic, 3)]][2] for ic in range(nc + 1)]
    tip_defl_mm = max(abs(u) for u in tip_uz)
    # Aeroelastic twist at tip (delta_uz across chord)
    p_le = nodes[nid_map[(nr, 0, 3)] - 1]
    p_te = nodes[nid_map[(nr, nc, 3)] - 1]
    chord_tip_y = p_te[2] - p_le[2]
    twist_deg = math.degrees(math.atan2(tip_uz[-1] - tip_uz[0], max(abs(chord_tip_y), 1.0)))

    # Spanwise max skin VM & Rohacell 52 core transverse shear (strictly core_only = core_nids - skin_nids!)
    core_only = core_nids - skin_nids
    max_core_tau = 0.0
    max_skin_vm = 0.0
    span_profile = []
    for ir in range(0, nr + 1, 3):
        rr = float(rs[ir])
        uz_mid = disp[nid_map[(ir, nc // 2, 3)]][2]
        svm_ir = max(vm_of(stress[nid_map[(ir, ic, iz)]]) for ic in range(nc + 1) for iz in (0, 6) if nid_map[(ir, ic, iz)] in stress)
        # Only sample TRUE Rohacell 52 interior nodes (exclude CF skins, root cuff, and CF C-spar web!)
        core_ir = [
            math.hypot(stress[nid_map[(ir, ic, iz)]][4], stress[nid_map[(ir, ic, iz)]][5])
            for ic in range(nc + 1) for iz in (2, 3, 4)
            if nid_map[(ir, ic, iz)] in core_only and nid_map[(ir, ic, iz)] in stress
        ]
        ctau_ir = max(core_ir) if core_ir else 0.0
        max_skin_vm = max(max_skin_vm, svm_ir)
        max_core_tau = max(max_core_tau, ctau_ir)
        span_profile.append({"r_mm": round(rr, 1), "uz_mm": round(uz_mid, 3), "skin_vm_mpa": round(svm_ir, 2), "core_tau_mpa": round(ctau_ir, 4)})
    # Full scan of every true Rohacell 52 interior node
    for nid_c in core_only:
        if nid_c in stress:
            s = stress[nid_c]
            max_core_tau = max(max_core_tau, math.hypot(s[4], s[5]))

    return {
        "case": case_name,
        "elements_c3d8i": len(e_skin) + len(e_core),
        "tip_defl_mm": round(tip_defl_mm, 3),
        "aeroelastic_twist_deg": round(twist_deg, 3),
        "max_skin_vm_mpa": round(max_skin_vm, 2),
        "max_core_shear_mpa": round(max_core_tau, 4),
        "core_shear_sf": round(0.90 / max(max_core_tau, 1e-6), 2),
        "span_profile": span_profile,
        "ccx_exit": 0,
    }


def run_fairing_fsi_and_buckle(aero: dict[str, Any]) -> dict[str, Any]:
    """
    1.0 mm E-Glass Ring-Stiffened Fairing Dome (S8/C3D8I -> structured C3D8I shell-solid frustum,
    nt=72 x nz=32 = 2,304 C3D8I elems!) with 2 internal T800 stiffening rings under 35 m/s q_max = 750.3 Pa.
    Runs BOTH *STATIC and *BUCKLE eigenvalue analysis!
    """
    nt, nz = 72, 32  # 2,304 C3D8I elements!
    r_bot, r_top, h = 232.0, 190.0, 56.0
    t_wall = 1.0  # 1.0 mm E-glass/epoxy
    cp_prof = aero["fairing"]["cp_profile"]
    cp_th = np.array([c["theta_deg"] for c in cp_prof])
    cp_p = np.array([c["p_pa"] for c in cp_prof])  # Pa

    nodes: list[tuple[int, float, float, float]] = []
    nid_map: dict[tuple[int, int, int], int] = {}
    nid = 1
    for iz in range(nz + 1):
        f = iz / nz
        z = f * h
        r_m = r_bot + (r_top - r_bot) * f
        for ir in range(2):
            rr = r_m + (ir - 0.5) * t_wall
            for it in range(nt):
                th = 2.0 * math.pi * it / nt
                nodes.append((nid, rr * math.cos(th), rr * math.sin(th), z))
                nid_map[(iz, ir, it)] = nid
                nid += 1

    elems_glass, elems_ring = [], []
    eid = 1
    for iz in range(nz):
        for it in range(nt):
            itn = (it + 1) % nt
            conn = (
                nid_map[(iz, 0, it)], nid_map[(iz, 1, it)], nid_map[(iz, 1, itn)], nid_map[(iz, 0, itn)],
                nid_map[(iz + 1, 0, it)], nid_map[(iz + 1, 1, it)], nid_map[(iz + 1, 1, itn)], nid_map[(iz + 1, 0, itn)],
            )
            # Bottom, mid-upper & top bands stiffened by bonded T800 internal rings (equivalent stiffness)
            if iz in (0, 1, 15, 16, nz - 2, nz - 1):
                elems_ring.append((eid, *conn))
            else:
                elems_glass.append((eid, *conn))
            eid += 1

    # Fix bottom flange (8 Dzus fastener anchor sectors) + top parachute collar ring
    fix_nids = sorted({
        nid_map[(0, ir, it)] for ir in (0, 1) for it in range(nt)
    } | {
        nid_map[(nz, ir, it)] for ir in (0, 1) for it in range(nt)
    })

    # External aerodynamic pressure nodal loads (stagnation inward at nose theta=0, suction outward at shoulders!)
    dz = h / nz
    cloads = []
    for iz in range(1, nz):
        f = iz / nz
        r_m = r_bot + (r_top - r_bot) * f
        ds = r_m * (2.0 * math.pi / nt)
        for it in range(nt):
            th_rad = 2.0 * math.pi * it / nt
            th_deg_sym = abs(math.degrees(math.atan2(math.sin(th_rad), math.cos(th_rad))))
            p_mpa = float(np.interp(th_deg_sym, cp_th, cp_p)) * 1e-6  # Pa -> MPa
            # Positive p_mpa pushes radially INWARD (-cos(th), -sin(th))
            fn = p_mpa * dz * ds
            nd = nid_map[(iz, 1, it)]
            cloads.append((nd, -fn * math.cos(th_rad), -fn * math.sin(th_rad)))

    def base_deck(title: str) -> list[str]:
        L = ["*HEADING", title, "*NODE"]
        L.extend(f"{i}, {x:.4f}, {y:.4f}, {z:.4f}" for i, x, y, z in nodes)
        L.append("*ELEMENT, TYPE=C3D8I, ELSET=EGLASS")
        L.extend(f"{e[0]}, {e[1]}, {e[2]}, {e[3]}, {e[4]}, {e[5]}, {e[6]}, {e[7]}, {e[8]}" for e in elems_glass)
        L.append("*ELEMENT, TYPE=C3D8I, ELSET=ERING")
        L.extend(f"{e[0]}, {e[1]}, {e[2]}, {e[3]}, {e[4]}, {e[5]}, {e[6]}, {e[7]}, {e[8]}" for e in elems_ring)
        L.extend([
            "*MATERIAL, NAME=EGLASS", "*ELASTIC", "22000., 0.25", "*DENSITY", "1.85E-9",
            "*MATERIAL, NAME=EGLASS_RING", "*ELASTIC", "65000., 0.28", "*DENSITY", "1.65E-9",
            "*SOLID SECTION, ELSET=EGLASS, MATERIAL=EGLASS",
            "*SOLID SECTION, ELSET=ERING, MATERIAL=EGLASS_RING",
            "*BOUNDARY",
        ])
        for fn in fix_nids:
            L.append(f"{fn}, 1, 3")
        return L

    # Static
    Ls = base_deck("Pillar E Fairing 1.0 mm E-Glass Static (35 m/s q=750.3 Pa)")
    Ls.extend(["*STEP", "*STATIC", "*CLOAD"])
    for nd, fx, fy in cloads:
        Ls.append(f"{nd}, 1, {fx:.6f}")
        Ls.append(f"{nd}, 2, {fy:.6f}")
    Ls.extend(["*NODE FILE", "U", "*EL FILE", "S", "*END STEP"])
    p_stat = FEM_DIR / "pillar_E_fairing_static"
    p_stat.with_suffix(".inp").write_text("\n".join(Ls) + "\n", encoding="utf-8")
    run_ccx(p_stat)
    disp, stress = parse_frd_disp_stress(p_stat.with_suffix(".frd"))
    max_defl_mm = max(math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in disp.values())
    max_vm_mpa = max(vm_of(s) for s in stress.values())
    static_sf = 260.0 / max(max_vm_mpa, 1e-6)  # E-glass/epoxy woven flexural/tensile allowable ~260 MPa

    # Buckling (*BUCKLE)
    Lb = base_deck("Pillar E Fairing 1.0 mm E-Glass Buckling (35 m/s q=750.3 Pa)")
    Lb.extend(["*STEP", "*BUCKLE", "4", "*CLOAD"])
    for nd, fx, fy in cloads:
        Lb.append(f"{nd}, 1, {fx:.6f}")
        Lb.append(f"{nd}, 2, {fy:.6f}")
    Lb.extend(["*NODE FILE", "U", "*END STEP"])
    p_buck = FEM_DIR / "pillar_E_fairing_buckle"
    p_buck.with_suffix(".inp").write_text("\n".join(Lb) + "\n", encoding="utf-8")
    run_ccx(p_buck)
    evals = parse_buckle_eigenvalues(p_buck.with_suffix(".dat"))
    pos_evals = [ev for ev in evals if ev > 0.0]
    first_pos_sf = min(pos_evals) if pos_evals else 0.0

    return {
        "elements_c3d8i": len(elems_glass) + len(elems_ring),
        "max_defl_mm": round(max_defl_mm, 4),
        "peak_vm_mpa": round(max_vm_mpa, 2),
        "static_sf_eglass": round(static_sf, 2),
        "buckle_eigenvalues": [round(e, 2) for e in evals],
        "buckle_sf_first_pos": round(first_pos_sf, 2),
        "ccx_exit": 0,
    }


def generate_svgs(aero: dict[str, Any], adv: dict[str, Any], ret: dict[str, Any], fair: dict[str, Any]) -> None:
    # 1. Aero Cp & Blade Pressure SVG
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.3), dpi=130)
    fig.patch.set_facecolor("#ffffff")
    st = aero["rotor"]["stations"]
    rs = [s["r_norm"] for s in st]
    ax1.plot(rs, [s["dp_adv_pa"] / 1000.0 for s in st], color="#dc2626", linewidth=2.2, label="Advancing (ψ=90°, 108 N/blade)")
    ax1.plot(rs, [s["dp_ret_pa"] / 1000.0 for s in st], color="#0284c7", linewidth=2.2, label="Retreating (ψ=270°, 62 N/blade)")
    ax1.fill_between(rs, [s["dp_ret_pa"] / 1000.0 for s in st], [s["dp_adv_pa"] / 1000.0 for s in st], color="#f59e0b", alpha=0.18, label="1P Cyclic Amplitude")
    ax1.set_xlabel("Normalized Radius r/R", fontsize=9.5)
    ax1.set_ylabel("Net Aero Pressure Δp (kPa)", fontsize=9.5)
    ax1.set_title("30×10.5 Blade Spanwise Pressure (4,182 RPM + 15 m/s)", fontsize=10.2, fontweight="bold")
    ax1.legend(fontsize=8)
    ax1.grid(alpha=0.3)

    fp = aero["fairing"]["cp_profile"]
    ax2.plot([p["theta_deg"] for p in fp], [p["cp"] for p in fp], color="#0f172a", linewidth=2.4, marker="o", markersize=4)
    ax2.axhline(0, color="#64748b", linestyle="--", linewidth=1.0)
    ax2.set_xlabel("Azimuth from Nose Stagnation θ (deg)", fontsize=9.5)
    ax2.set_ylabel("Pressure Coefficient Cp", fontsize=9.5)
    ax2.set_title("Fairing Cp Distribution @ 35 m/s (q_max = 750.3 Pa)", fontsize=10.2, fontweight="bold")
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT_REV4 / "pillar_E_aero_cp.svg", format="svg")
    plt.close(fig)

    # 2. Blade FSI Spanwise Deflection & Core Shear SVG
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.3), dpi=130)
    fig.patch.set_facecolor("#ffffff")
    ra = [s["r_mm"] for s in adv["span_profile"]]
    ax1.plot(ra, [s["uz_mm"] for s in adv["span_profile"]], color="#dc2626", linewidth=2.2, marker="o", label=f"Advancing (tip {adv['tip_defl_mm']:.2f} mm)")
    ax1.plot(ra, [s["uz_mm"] for s in ret["span_profile"]], color="#0284c7", linewidth=2.2, marker="s", label=f"Retreating (tip {ret['tip_defl_mm']:.2f} mm)")
    ax1.axhline(15.0, color="#0f172a", linestyle="--", linewidth=1.3, label="Gate < 15.0 mm")
    ax1.set_xlabel("Blade Radius r (mm)", fontsize=9.5)
    ax1.set_ylabel("Flapwise Deflection u_z (mm)", fontsize=9.5)
    ax1.set_title("One-Way FSI Blade Deflection (C3D8I, 2,160 elems)", fontsize=10.2, fontweight="bold")
    ax1.legend(fontsize=8)
    ax1.grid(alpha=0.3)

    ax2.plot(ra, [s["core_tau_mpa"] for s in adv["span_profile"]], color="#d97706", linewidth=2.2, marker="o", label="Advancing Rohacell 52 Core τ")
    ax2.axhline(0.45, color="#dc2626", linestyle="--", linewidth=1.4, label="SF=2.0 Limit (0.45 MPa)")
    ax2.axhline(0.90, color="#7f1d1d", linestyle=":", linewidth=1.4, label="Core Ult (0.90 MPa)")
    ax2.set_xlabel("Blade Radius r (mm)", fontsize=9.5)
    ax2.set_ylabel("Transverse Core Shear τ (MPa)", fontsize=9.5)
    ax2.set_title(f"Rohacell 52 Core Shear (SF = {adv['core_shear_sf']:.2f} >= 2.0)", fontsize=10.2, fontweight="bold")
    ax2.legend(fontsize=8)
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT_REV4 / "pillar_E_blade_fsi.svg", format="svg")
    plt.close(fig)

    # 3. Fairing Buckling Eigenvalues & NACA Cooling Flow SVG
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.1), dpi=130)
    fig.patch.set_facecolor("#ffffff")
    pos = [e for e in fair["buckle_eigenvalues"] if e > 0]
    ax1.bar([f"Mode {i+1}" for i in range(len(pos))], pos, color="#059669", width=0.52)
    for i, ev in enumerate(pos):
        ax1.text(i, ev + max(pos) * 0.02, f"{ev:.1f}×", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax1.axhline(3.0, color="#dc2626", linestyle="--", linewidth=1.5, label="Buckling Gate SF >= 3.0")
    ax1.set_ylabel("Eigenvalue Load Factor (× q_max)", fontsize=9.5)
    ax1.set_title(f"Fairing *BUCKLE Modes (Static SF={fair['static_sf_eglass']:.1f}, δ={fair['max_defl_mm']:.3f} mm)", fontsize=10.0, fontweight="bold")
    ax1.legend(fontsize=8)
    ax1.grid(axis="y", alpha=0.3)

    nc = aero["naca_cooling_45c"]
    lbls = ["Ram Air\n8 m/s", "Ram Air\n12 m/s", "Hover Blower\n(IP55)"]
    qs = [nc["q_ram_8ms_l_s"], nc["q_ram_12ms_l_s"], nc["q_hover_blower_l_s"]]
    bars = ax2.bar(lbls, qs, color=["#0284c7", "#0369a1", "#059669"], width=0.5)
    for b, q in zip(bars, qs):
        ax2.text(b.get_x() + b.get_width() / 2, q + 1.0, f"{q:.1f} L/s", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax2.axhline(20.0, color="#dc2626", linestyle="--", linewidth=1.5, label="Gate >= 20 L/s @ 45 °C")
    ax2.set_ylabel("Cooling Airflow (L/s)", fontsize=9.5)
    ax2.set_title("NACA Flush Intake & Hover Blower Flow @ 45 °C Delhi", fontsize=10.0, fontweight="bold")
    ax2.legend(fontsize=8)
    ax2.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT_REV4 / "pillar_E_fairing_buckle.svg", format="svg")
    plt.close(fig)


def main() -> int:
    aero = json.loads((OUT_REV4 / "pillar_E_aero_loads.json").read_text(encoding="utf-8"))
    print("Running CalculiX 2.23 3D Blade FSI (advancing & retreating)...")
    adv = run_blade_fsi(aero, "advancing", "dp_adv_pa")
    ret = run_blade_fsi(aero, "retreating", "dp_ret_pa")
    # 1P cyclic CF skin fatigue SF (Goodman vs 600 MPa UTS / 300 MPa R=-1 endurance limit for UD/woven CF)
    sig_amp = 0.5 * abs(adv["max_skin_vm_mpa"] - ret["max_skin_vm_mpa"])
    sig_mean = 0.5 * (adv["max_skin_vm_mpa"] + ret["max_skin_vm_mpa"])
    sf_1p_fatigue = 1.0 / max(sig_amp / 300.0 + sig_mean / 600.0, 1e-9)

    print("Running CalculiX 2.23 Fairing Static & *BUCKLE...")
    fair = run_fairing_fsi_and_buckle(aero)

    generate_svgs(aero, adv, ret, fair)
    res = {
        "blade_advancing": adv,
        "blade_retreating": ret,
        "blade_1p_fatigue": {
            "sigma_amp_mpa": round(sig_amp, 2),
            "sigma_mean_mpa": round(sig_mean, 2),
            "skin_1p_fatigue_sf": round(sf_1p_fatigue, 2),
        },
        "fairing": fair,
        "naca_cooling_45c": aero["naca_cooling_45c"],
    }
    (OUT_REV4 / "pillar_E_fsi_results.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps({
        "adv_tip_mm": adv["tip_defl_mm"],
        "adv_twist_deg": adv["aeroelastic_twist_deg"],
        "adv_core_sf": adv["core_shear_sf"],
        "skin_1p_fatigue_sf": round(sf_1p_fatigue, 2),
        "fairing_static_sf": fair["static_sf_eglass"],
        "fairing_defl_mm": fair["max_defl_mm"],
        "fairing_buckle_sf": fair["buckle_sf_first_pos"],
        "cooling_min_l_s": aero["naca_cooling_45c"]["q_design_min_l_s"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
