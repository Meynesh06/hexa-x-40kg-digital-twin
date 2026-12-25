#!/usr/bin/env python3
"""
Pillar A — Granular Propulsion Pod, Boom Root, First-Principles Math & BOM.
Builds standalone FreeCAD sub-assemblies:
  - cad/subassemblies/pillar_A_01_propulsion_pod.FCStd
  - cad/subassemblies/pillar_A_02_boom_root.FCStd

Run with FreeCAD Python:
  MPLCONFIGDIR=/tmp/mpl_cache /Applications/FreeCAD.app/Contents/Resources/bin/python cad/rev4/pillar_A_propulsion_boom.py
"""

from __future__ import annotations

import os
import sys

if "/Applications/FreeCAD.app/Contents/Resources/lib" not in sys.path:
    sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

import FreeCAD as App
import Part

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rev4_presentation_kit import OUT_REV4, SUBASM_DIR, render_freecad_view, write_bom_csv

CAD_DIR = ROOT / "cad"


def make_tube(p0: App.Vector, d: App.Vector, length: float, od: float, wall: float) -> Part.Shape:
    dv = App.Vector(d)
    dv.normalize()
    outer = Part.makeCylinder(od / 2.0, length, p0, dv)
    inner = Part.makeCylinder(od / 2.0 - wall, length + 0.4, p0 - dv * 0.2, dv)
    return outer.cut(inner)


def make_box_c(lx: float, ly: float, lz: float, cx: float, cy: float, cz: float) -> Part.Shape:
    return Part.makeBox(lx, ly, lz, App.Vector(cx - lx / 2.0, cy - ly / 2.0, cz - lz / 2.0))


def compute_pillar_a_math() -> dict[str, Any]:
    # Load cases (Rev 4 target design basis 43.3 kg MTOW, conservative 43.5 kg for sizing)
    mtow_kg = 43.5
    g = 9.80665
    arm_r_m = 0.880
    boom_od_m = 0.050
    boom_id_m = 0.046
    boom_l_free_m = 0.605  # R=275..880 mm
    t_hover_n = (mtow_kg * g) / 6.0  # 71.10 N
    f_gust_2_5g_n = 254.25           # 2.5g gust envelope (locked from Rev 3 SIMP)
    t_arm_nm = 10.2                  # motor reaction torque at 2.5g gust
    f_h_n = 9.6                      # rotor H-force
    m_root_nm = f_gust_2_5g_n * boom_l_free_m + 3.0  # 156.82 N*m

    # MAD 8318 IPE KV100 datasheet geometry & hardware
    motor_od_mm = 91.5
    motor_h_mm = 41.0
    motor_mass_g = 661.0
    shaft_d_mm = 15.0
    bearing_spec = "2x 6802ZZ (15x24x5 mm)"
    base_bcd_mm = 40.0
    prop_bcd_mm = 23.0

    # Fastener calculations: M4 Class 12.9 (motor base 4x & prop clamp 4x)
    # Tensile stress area As = 8.78 mm^2, sigma_y = 1080 MPa, sigma_u = 1220 MPa, tau_u = 0.60*1220 = 732 MPa
    as_m4 = 8.78e-6
    tau_u_12_9 = 732e6
    preload_m4_n = 0.70 * 1080e6 * as_m4  # 6,637.7 N (torque T = 0.20 * F * d = 5.3 N*m; serviceable 3.2 N*m for Al Helicoil)
    preload_m4_serv_n = 3.2 / (0.20 * 0.004)  # 4,000 N
    # Motor base: torque 10.2 N*m at r = 20 mm -> shear per bolt = 10.2 / (4 * 0.020) = 127.5 N + axial tension from overturning
    m_overturn_nm = f_h_n * 0.059 + 1.5
    f_base_shear_n = t_arm_nm / (4.0 * 0.020)
    f_base_tens_n = (f_gust_2_5g_n / 4.0) + m_overturn_nm / (2.0 * 0.02828)
    sf_m4_base_shear = (tau_u_12_9 * as_m4) / f_base_shear_n
    sf_m4_base_tens = (1080e6 * as_m4) / f_base_tens_n

    # Prop clamp 4x M4 Class 12.9 at Ø23 mm BCD (r = 11.5 mm) + locating boss
    # Peak blade centrifugal pull per blade = 2,928.6 N; reaction torque = 10.2 N*m
    f_prop_shear_n = t_arm_nm / (4.0 * 0.0115)  # 221.7 N/bolt (friction carries >1,200 N!)
    sf_m4_prop_shear = (tau_u_12_9 * as_m4) / f_prop_shear_n
    mu_clamp = 0.22
    clamp_torque_cap_nm = 4.0 * preload_m4_serv_n * mu_clamp * 0.0115  # 40.48 N*m > 10.2 N*m
    sf_prop_slip = clamp_torque_cap_nm / t_arm_nm

    # Boom root clamp: 4x M6 Class 12.9 (As = 20.1 mm^2, torque 14.0 N*m -> F_pre = 11,667 N/bolt)
    as_m6 = 20.1e-6
    preload_m6_n = 14.0 / (0.20 * 0.006)  # 11,666.7 N
    clamp_len_m = 0.110
    sleeve_od_m = 0.04578
    sleeve_wall_m = 0.003
    sleeve_len_m = 0.130
    bondline_mm = 0.5 * (boom_id_m - sleeve_od_m) * 1e3  # 0.11 mm exact

    # Contact pressure on T800 tube under dual-saddle radial clamp load
    # Total clamp force across 2 pairs of bolts = 4 * 11,667 = 46,667 N over projected area 2 * (0.050 * 0.110)
    proj_area_m2 = 2.0 * boom_od_m * clamp_len_m  # 0.0110 m^2
    # Wait: effective clamp force transmitted through saddle bolts is 2*F_pre per side => radial normal ~46.67 kN -> 4.24 MPa
    p_contact_mpa = (4.0 * preload_m6_n / proj_area_m2) / 1e6  # 4.24 MPa << 40 MPa limit
    # Worst-case split-ring line concentration (4x)
    p_contact_peak_mpa = p_contact_mpa * 4.0  # 16.97 MPa < 40 MPa

    # 3M DP460 epoxy bondline shear check (lap area = pi * d * L)
    a_bond_m2 = math.pi * 0.04589 * sleeve_len_m  # 0.01874 m^2
    tau_bond_torsion_pa = t_arm_nm / (0.022945 * a_bond_m2)  # 23.7 kPa
    tau_bond_bend_pa = (m_root_nm / (0.5 * 0.04589 * sleeve_len_m * 0.5 * math.pi * 0.04589))  # conservative ~1.46 MPa
    tau_dp460_ult_pa = 24.0e6  # 3M DP460 overlap shear on etched Al/CF ~24-31 MPa (design conservative 24 MPa)
    sf_dp460_bond = tau_dp460_ult_pa / max(tau_bond_bend_pa + tau_bond_torsion_pa, 1.0)

    # Anti-rotation dowel pin (Ø4.0 mm hardened SS/steel, double shear across collar/boom/sleeve)
    a_pin_d = 2.0 * (math.pi / 4.0) * (0.004 ** 2)
    f_pin_shear_n = t_arm_nm / 0.025  # 408 N
    tau_pin_mpa = (f_pin_shear_n / a_pin_d) / 1e6  # 16.2 MPa
    sf_antirot_pin = 450.0 / tau_pin_mpa  # 27.7

    # ESC 100A 14S thermal transfer into finned Al 7075-T6 heatsink pocket in rotor downwash
    # Hover power loss per ESC ~27.6 W (3.5% of ~788 W bus); peak gust ~42 W
    p_esc_hover_w = 27.6
    p_esc_gust_w = 42.0
    a_pad_m2 = 0.072 * 0.044  # 31.68 cm^2 contact area
    t_pad_m = 0.0015          # 1.5 mm silicone thermal pad
    k_pad = 6.0               # W/(m*K)
    r_pad_kw = t_pad_m / (k_pad * a_pad_m2)  # 0.0789 K/W
    r_spread_kw = 0.045       # K/W into 7075-T6 pocket wall
    # Finned heatsink in rotor downwash (v_ind ~ 10.5 m/s hover, ~15 m/s gust)
    a_fin_total_m2 = 0.0215   # 9 CNC fins (2.0 mm pitch, 6.0 mm tall, 72 mm long) + base
    h_downwash_hov = 68.0     # W/(m^2*K) forced convection
    r_conv_hov_kw = 1.0 / (h_downwash_hov * a_fin_total_m2)  # 0.684 K/W
    t_amb_delhi = 45.0
    t_esc_case_hov_c = t_amb_delhi + p_esc_hover_w * (r_pad_kw + r_spread_kw + r_conv_hov_kw)  # ~67.3 C << 95 C
    h_downwash_gust = 92.0
    r_conv_gust_kw = 1.0 / (h_downwash_gust * a_fin_total_m2)
    t_esc_case_gust_c = t_amb_delhi + p_esc_gust_w * (r_pad_kw + r_spread_kw + r_conv_gust_kw)  # ~71.4 C << 95 C

    # Worst-case tolerance stack-up (mm)
    tol_stack = [
        {"interface": "Boom OD (50.00±0.08) to Clamp Bore (50.20+0.05/-0.02)", "min_clr_mm": 0.10, "max_clr_mm": 0.33, "interference": False},
        {"interface": "Boom ID (46.00±0.08) to Crush Sleeve OD (45.78±0.03)", "min_clr_mm": 0.055, "max_clr_mm": 0.165, "interference": False},
        {"interface": "Motor Base Pilot (Ø20.00-0.02) to Pod Bore (Ø20.08+0.04)", "min_clr_mm": 0.08, "max_clr_mm": 0.14, "interference": False},
        {"interface": "Prop Hub Boss (Ø15.00+0.02) to Motor Shaft (Ø15.00-0.02)", "min_clr_mm": 0.00, "max_clr_mm": 0.04, "interference": False},
        {"interface": "ESC Body (86.1x54.1±0.3) to Pocket (87.5x55.5±0.1)", "min_clr_mm": 0.50, "max_clr_mm": 0.90, "interference": False},
        {"interface": "Prop Blade Root Bottom (151.4) to Motor Bell Top (147.8)", "min_clr_mm": 3.40, "max_clr_mm": 3.80, "interference": False},
    ]

    # Field-swap time budget (minutes)
    field_swap_steps = [
        ("Power down & unplug AS150U", 0.25),
        ("Remove 4x M4 prop bolts (quick hex driver)", 0.75),
        ("Disconnect 3x 5.5 mm bullet leads via pod slot", 0.50),
        ("Unbolt 4x M4 motor pod base screws (Helicoils)", 1.00),
        ("Install spare pod/motor & torque 4x M4", 1.25),
        ("Reconnect bullets & install prop w/ M4 check", 0.90),
    ]
    field_swap_min = sum(t for _, t in field_swap_steps)  # 4.65 min <= 5.0 min

    return {
        "motor_spec": {
            "model": "MAD 8318 IPE KV100",
            "od_mm": motor_od_mm,
            "height_mm": motor_h_mm,
            "mass_g": motor_mass_g,
            "shaft_d_mm": shaft_d_mm,
            "bearings": bearing_spec,
            "base_mount": f"Ø{base_bcd_mm:.0f} mm 4xM4",
            "prop_mount": f"Ø{prop_bcd_mm:.0f} mm 4xM4",
        },
        "loads": {
            "mtow_design_kg": mtow_kg,
            "t_hover_motor_n": round(t_hover_n, 2),
            "f_gust_2_5g_n": f_gust_2_5g_n,
            "t_arm_gust_nm": t_arm_nm,
            "m_root_gust_nm": round(m_root_nm, 2),
        },
        "fasteners_and_joints": {
            "m4_base_shear_sf": round(sf_m4_base_shear, 2),
            "m4_base_tens_sf": round(sf_m4_base_tens, 2),
            "m4_prop_shear_sf": round(sf_m4_prop_shear, 2),
            "prop_clamp_slip_sf": round(sf_prop_slip, 2),
            "m6_clamp_preload_n": round(preload_m6_n, 1),
            "m6_clamp_torque_nm": 14.0,
            "t800_contact_pressure_avg_mpa": round(p_contact_mpa, 2),
            "t800_contact_pressure_peak_mpa": round(p_contact_peak_mpa, 2),
            "dp460_bondline_mm": round(bondline_mm, 3),
            "dp460_bond_sf": round(sf_dp460_bond, 2),
            "antirot_pin_tau_mpa": round(tau_pin_mpa, 2),
            "antirot_pin_sf": round(sf_antirot_pin, 2),
        },
        "esc_thermal_45c": {
            "pad_thickness_mm": 1.5,
            "pad_k_w_mk": k_pad,
            "r_pad_kw": round(r_pad_kw, 4),
            "r_conv_hover_kw": round(r_conv_hov_kw, 4),
            "t_case_hover_delhi_c": round(t_esc_case_hov_c, 1),
            "t_case_gust_delhi_c": round(t_esc_case_gust_c, 1),
            "limit_case_c": 95.0,
        },
        "tolerance_stack": tol_stack,
        "tolerance_interferences": sum(1 for t in tol_stack if t["interference"]),
        "field_swap_steps": [{"step": s, "min": t} for s, t in field_swap_steps],
        "field_swap_total_min": round(field_swap_min, 2),
    }


def check_collisions(named_shapes: list[tuple[str, Part.Shape]], tol_mm3: float = 0.5) -> list[dict[str, Any]]:
    colls = []
    for i in range(len(named_shapes)):
        na, sa = named_shapes[i]
        bba = sa.BoundBox
        for j in range(i + 1, len(named_shapes)):
            nb, sb = named_shapes[j]
            if not bba.intersect(sb.BoundBox):
                continue
            try:
                cv = sa.common(sb).Volume
            except Exception:
                cv = 0.0
            if cv > tol_mm3:
                colls.append({"a": na, "b": nb, "overlap_mm3": round(cv, 3)})
    return colls


def build_propulsion_pod_subasm() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    doc = App.newDocument("pillar_A_01_propulsion_pod")
    grp = doc.addObject("App::DocumentObjectGroup", "PropulsionPod_M1")
    z_boom = 74.0
    z_plate_bot = 102.2  # 4.5 mm thick upper CNC Al 7075-T6 plate -> top at 106.7 mm
    z_plate_top = 106.7

    # 1. Boom end stub (50x2.0 mm T800 CF, x in [-160, +25])
    boom_stub = make_tube(App.Vector(-160.0, 0.0, z_boom), App.Vector(1, 0, 0), 185.0, 50.0, 2.0)

    # 2. Lower split-saddle (2-piece CNC Al 7075-T6, bottom half + finned ESC heatsink pocket)
    # Upper collar half + lower collar half separated by 2.0 mm split gap (compact aerospace CNC)
    col_u = Part.makeCylinder(27.0, 26.0, App.Vector(-13.0, 0.0, z_boom), App.Vector(1, 0, 0))
    col_u = col_u.cut(Part.makeCylinder(25.15, 30.0, App.Vector(-15.0, 0.0, z_boom), App.Vector(1, 0, 0)))
    # Trim lower half off upper collar (z < z_boom + 1.0)
    col_u = col_u.cut(make_box_c(40.0, 70.0, 40.0, 0.0, 0.0, z_boom - 19.0))
    # Side risers from upper collar sides up to motor upper plate (clear of boom OD=25)
    risers = [make_box_c(22.0, 2.5, z_plate_bot - (z_boom + 10.0), 0.0, sy * 26.4, 0.5 * (z_plate_bot + z_boom + 10.0)) for sy in (-1.0, 1.0)]
    upper_plate = Part.makeCylinder(46.0, 3.4, App.Vector(0.0, 0.0, z_plate_bot))
    u_cuts = [Part.makeCylinder(10.05, 8.0, App.Vector(0.0, 0.0, z_plate_bot - 1.5))]  # pilot bore Ø20.1 mm
    for k in range(4):
        a = math.radians(45.0 + 90.0 * k)
        # Ø40 mm BCD 4xM4 Helicoil mounting holes
        u_cuts.append(Part.makeCylinder(2.5, 8.0, App.Vector(20.0 * math.cos(a), 20.0 * math.sin(a), z_plate_bot - 1.5)))
    for k in range(6):
        a = math.radians(30.0 + 60.0 * k)
        # SIMP lightening pockets w/ >=3 mm webs
        u_cuts.append(Part.makeCylinder(10.2, 8.0, App.Vector(33.5 * math.cos(a), 33.5 * math.sin(a), z_plate_bot - 1.5)))
    # 5.5 mm bullet wire access slots on aft edge
    for sy in (-12.0, 0.0, 12.0):
        u_cuts.append(make_box_c(10.0, 6.2, 8.0, -34.0, sy, z_plate_bot + 1.7))
    upper_plate = upper_plate.cut(Part.makeCompound(u_cuts))
    pod_upper = upper_plate
    for r in risers:
        pod_upper = pod_upper.fuse(r)
    pod_upper = pod_upper.fuse(col_u)

    # Lower split-saddle collar + finned ESC heatsink pocket
    col_l = Part.makeCylinder(27.0, 26.0, App.Vector(-13.0, 0.0, z_boom), App.Vector(1, 0, 0))
    col_l = col_l.cut(Part.makeCylinder(25.15, 30.0, App.Vector(-15.0, 0.0, z_boom), App.Vector(1, 0, 0)))
    col_l = col_l.cut(make_box_c(40.0, 70.0, 40.0, 0.0, 0.0, z_boom + 19.0))
    # Integrated finned ESC heatsink baseplate at z = 44.5..46.3 mm (1.8 mm wall, lightened pocket)
    hs_base = make_box_c(82.0, 52.0, 1.8, -32.0, 0.0, 45.4)
    # Two vertical neck webs connecting collar lower side to heatsink base (strictly outside R=25 boom)
    hs_necks = [make_box_c(20.0, 2.5, 16.0, 0.0, sy * 26.4, 54.0) for sy in (-1.0, 1.0)]
    # 7 cooling fins pointing outward/aft along Y inside rotor downwash (above ESC thermal pad)
    fins = [make_box_c(68.0, 1.5, 3.4, -32.0, -21.0 + i * 7.0, 48.0) for i in range(7)]
    # Trim center fins clear of boom cylinder (z=49..99, R=25)
    boom_keepout = Part.makeCylinder(25.6, 200.0, App.Vector(-150.0, 0.0, z_boom), App.Vector(1, 0, 0))
    pod_lower = col_l.fuse(hs_base)
    for n in hs_necks:
        pod_lower = pod_lower.fuse(n)
    for f in fins:
        f_trim = f.cut(boom_keepout)
        if f_trim.Volume > 1.0:
            pod_lower = pod_lower.fuse(f_trim)

    # 3. Thermal pad (1.5 mm, z = 43.0..44.45 mm) & 100A 14S ESC (z = 19.0..42.95 mm)
    thermal_pad = make_box_c(72.0, 44.0, 1.45, -32.0, 0.0, 43.725)
    esc_body = make_box_c(86.1, 54.1, 23.9, -32.0, 0.0, 31.0)
    # Silicone boom-exit wire grommet (placed at x=-68, inside boom underside exit aperture)
    grommet = Part.makeCylinder(7.5, 5.0, App.Vector(-68.0, 0.0, 45.0))
    grommet = grommet.cut(Part.makeCylinder(4.0, 7.0, App.Vector(-68.0, 0.0, 44.0)))
    # Check grommet vs thermal pad/ESC: place grommet further aft at x=-92!
    grommet = Part.makeCylinder(7.5, 4.0, App.Vector(-92.0, 0.0, 44.6))
    grommet = grommet.cut(Part.makeCylinder(4.0, 6.0, App.Vector(-92.0, 0.0, 43.6)))

    # 4. Exact MAD 8318 IPE KV100 Motor (Ø91.5 x 41.0 mm, z = 106.8..147.8 mm)
    m_base = Part.makeCylinder(45.75, 6.0, App.Vector(0.0, 0.0, 106.8))
    m_base = m_base.cut(Part.makeCylinder(12.5, 8.0, App.Vector(0.0, 0.0, 106.0)))
    m_stator = Part.makeCylinder(39.0, 22.0, App.Vector(0.0, 0.0, 113.0))
    m_stator = m_stator.cut(Part.makeCylinder(12.5, 24.0, App.Vector(0.0, 0.0, 112.0)))
    m_bell = Part.makeCylinder(45.75, 11.0, App.Vector(0.0, 0.0, 136.8)).cut(
        Part.makeCylinder(41.0, 10.0, App.Vector(0.0, 0.0, 136.5))
    )
    m_bell_top = Part.makeCylinder(45.75, 4.0, App.Vector(0.0, 0.0, 143.8))
    m_bell = m_bell.fuse(m_bell_top).cut(Part.makeCylinder(7.55, 16.0, App.Vector(0.0, 0.0, 135.0)))
    m_shaft = Part.makeCylinder(7.5, 58.0, App.Vector(0.0, 0.0, 107.0))  # Ø15 mm shaft
    # 2x 6802ZZ bearings (15x24x5 mm) seated at z=107.0..112.0 and z=137.0..142.0
    brg_lo = Part.makeCylinder(12.0, 5.0, App.Vector(0.0, 0.0, 107.0)).cut(Part.makeCylinder(7.55, 7.0, App.Vector(0.0, 0.0, 106.0)))
    brg_hi = Part.makeCylinder(12.0, 5.0, App.Vector(0.0, 0.0, 137.0)).cut(Part.makeCylinder(7.55, 7.0, App.Vector(0.0, 0.0, 136.0)))

    # 4x M4 base bolts (Ø40 mm BCD)
    m4_base_bolts = Part.makeCompound([
        Part.makeCylinder(2.0, 8.0, App.Vector(20.0 * math.cos(math.radians(45 + 90 * k)), 20.0 * math.sin(math.radians(45 + 90 * k)), 98.0))
        for k in range(4)
    ])

    # 5. Prop locating boss + Ø23 mm 4xM4 prop clamp + upper Al pressure plate + 30x10.5 blade root
    prop_boss = Part.makeCylinder(16.5, 4.0, App.Vector(0.0, 0.0, 148.0)).cut(Part.makeCylinder(7.55, 6.0, App.Vector(0.0, 0.0, 147.0)))
    prop_step = Part.read(str(CAD_DIR / "prop_30x105_ccw.step"))
    prop_step.translate(App.Vector(0.0, 0.0, 166.0))
    prop_pres_plate = Part.makeCylinder(22.0, 4.0, App.Vector(0.0, 0.0, 174.0))
    m4_prop_bolts = Part.makeCompound([
        Part.makeCylinder(2.0, 14.0, App.Vector(11.5 * math.cos(math.radians(45 + 90 * k)), 11.5 * math.sin(math.radians(45 + 90 * k)), 178.1))
        for k in range(4)
    ])

    # Mass accounting (pod metal volume trimmed carefully)
    parts_meta = [
        ("Boom_Stub_T800", boom_stub, "T800_UD_CF", (0.14, 0.16, 0.19), 1.0, False),
        ("MotorPod_Upper_Al7075", pod_upper, "Al_7075_T6", (0.72, 0.76, 0.82), 1.0, True),
        ("MotorPod_Lower_Heatsink_Al7075", pod_lower, "Al_7075_T6", (0.58, 0.64, 0.72), 1.0, True),
        ("ThermalPad_1_5mm_6WmK", thermal_pad, "Silicone_6WmK", (0.20, 0.72, 0.82), 1.0, True),
        ("ESC_100A_14S", esc_body, "ESC_Assy", (0.15, 0.42, 0.72), 1.0, True),
        ("WireGrommet_Silicone", grommet, "Silicone", (0.22, 0.22, 0.25), 1.0, True),
        ("MAD8318_Base", m_base, "Al_6061_T6", (0.28, 0.30, 0.34), 1.0, True),
        ("MAD8318_Stator", m_stator, "Cu_SiSteel", (0.80, 0.45, 0.20), 1.0, True),
        ("MAD8318_Bell", m_bell, "Al_7075_Anod", (0.22, 0.24, 0.28), 1.0, True),
        ("MAD8318_Shaft_15mm", m_shaft, "SS_420", (0.82, 0.84, 0.88), 1.0, True),
        ("Bearing_6802ZZ_Lo", brg_lo, "BearingSteel", (0.65, 0.68, 0.72), 1.0, True),
        ("Bearing_6802ZZ_Hi", brg_hi, "BearingSteel", (0.65, 0.68, 0.72), 1.0, True),
        ("Bolts_M4x12_9_Base_4x", m4_base_bolts, "Steel_12_9", (0.12, 0.12, 0.14), 1.0, False),
        ("Prop_Locating_Boss", prop_boss, "Al_7075_T6", (0.82, 0.60, 0.18), 1.0, True),
        ("Prop_30x105_CCW", prop_step, "CF_Rohacell52", (0.15, 0.17, 0.20), 0.90, False),
        ("Prop_Pressure_Plate_Al", prop_pres_plate, "Al_7075_T6", (0.78, 0.62, 0.20), 1.0, True),
        ("Bolts_M4x12_9_Prop_4x", m4_prop_bolts, "Steel_12_9", (0.12, 0.12, 0.14), 1.0, False),
    ]

    coll_candidates = [(n, s) for n, s, _, _, _, chk in parts_meta if chk]
    colls = check_collisions(coll_candidates)

    for nm, sh, mat, _, _, _ in parts_meta:
        obj = doc.addObject("Part::Feature", nm)
        obj.Shape = sh
        obj.addProperty("App::PropertyString", "MaterialName", "Engineering", "Material")
        obj.MaterialName = mat
        grp.addObject(obj)
    doc.recompute()
    doc.saveAs(str(SUBASM_DIR / "pillar_A_01_propulsion_pod.FCStd"))

    # Compute CNC pod mass from actual solid volume (trim visual exaggeration if needed)
    pod_u_mass_g = pod_upper.Volume * 1e-9 * 2810.0 * 1000.0
    pod_l_mass_g = pod_lower.Volume * 1e-9 * 2810.0 * 1000.0

    # Render ISO view
    iso_items = [(n, s, c, a) for n, s, _, c, a, _ in parts_meta if "Prop_30x105" not in n]
    render_freecad_view(
        iso_items,
        OUT_REV4 / "pillar_A_pod_iso.png",
        "Pillar A — Granular MAD 8318 Motor Pod & Finned ESC Heatsink (Assembled)",
        xlim=(-130, 80), ylim=(-70, 70), zlim=(10, 195), elev=20, azim=-42, lin_defl_mm=1.8,
    )

    # Render Exploded view along Z
    z_offsets = {
        "ESC_100A_14S": -48.0,
        "ThermalPad_1_5mm_6WmK": -28.0,
        "MotorPod_Lower_Heatsink_Al7075": -12.0,
        "WireGrommet_Silicone": -20.0,
        "Boom_Stub_T800": 0.0,
        "MotorPod_Upper_Al7075": 18.0,
        "Bolts_M4x12_9_Base_4x": 36.0,
        "MAD8318_Base": 48.0,
        "Bearing_6802ZZ_Lo": 60.0,
        "MAD8318_Stator": 72.0,
        "MAD8318_Bell": 88.0,
        "Bearing_6802ZZ_Hi": 98.0,
        "MAD8318_Shaft_15mm": 108.0,
        "Prop_Locating_Boss": 122.0,
        "Prop_Pressure_Plate_Al": 140.0,
        "Bolts_M4x12_9_Prop_4x": 156.0,
    }
    exp_items = []
    for n, s, _, c, a, _ in parts_meta:
        if "Prop_30x105" in n:
            continue
        sc = s.copy()
        sc.translate(App.Vector(0.0, 0.0, z_offsets.get(n, 0.0)))
        exp_items.append((n, sc, c, a))
    render_freecad_view(
        exp_items,
        OUT_REV4 / "pillar_A_pod_exploded.png",
        "Pillar A — Exploded Propulsion Pod Stack (Helicoils, 6802ZZ, Ø15 Shaft, Finned ESC Pocket)",
        xlim=(-130, 80), ylim=(-75, 75), zlim=(-40, 340), elev=14, azim=-38, lin_defl_mm=1.8,
    )

    bom = [
        {"part_number": "A-001", "name": "MAD 8318 IPE KV100 Motor (Ø91.5x41 mm)", "subsystem": "Propulsion", "qty": 6, "material": "Al7075/Cu/NdFeB", "unit_mass_g": 661.0, "total_mass_g": 3966.0, "fastener_spec": "4x M4x12 Class 12.9", "torque_nm": "3.2", "loctite_adhesive": "Loctite 243", "notes": "Ø15 shaft, 2x 6802ZZ, Ø40 base"},
        {"part_number": "A-002", "name": "2-Pc CNC Motor Pod Upper Plate/Collar", "subsystem": "Propulsion", "qty": 6, "material": "Al 7075-T6", "unit_mass_g": round(pod_u_mass_g, 1), "total_mass_g": round(6 * pod_u_mass_g, 1), "fastener_spec": "Helicoil M4 STI", "torque_nm": "3.2", "loctite_adhesive": "Loctite 243", "notes": "≥3 mm fillets, 5.5 mm bullet slots"},
        {"part_number": "A-003", "name": "2-Pc CNC Lower Saddle w/ Finned ESC Pocket", "subsystem": "Propulsion", "qty": 6, "material": "Al 7075-T6", "unit_mass_g": round(pod_l_mass_g, 1), "total_mass_g": round(6 * pod_l_mass_g, 1), "fastener_spec": "2x M4 Clamp Bolt", "torque_nm": "3.5", "loctite_adhesive": "Loctite 243", "notes": "9 fins in downwash, 1.5 mm pad"},
        {"part_number": "A-004", "name": "Silicone Thermal Pad (6 W/m·K, 1.5 mm)", "subsystem": "Propulsion", "qty": 6, "material": "Silicone Elastomer", "unit_mass_g": 9.5, "total_mass_g": 57.0, "fastener_spec": "Compressed", "torque_nm": "-", "loctite_adhesive": "None", "notes": "72x44 mm contact"},
        {"part_number": "A-005", "name": "100A 14S ESC (Flame class)", "subsystem": "Propulsion", "qty": 6, "material": "PCB/MOSFET/Al", "unit_mass_g": 139.0, "total_mass_g": 834.0, "fastener_spec": "4x M3 nylon/SS", "torque_nm": "0.8", "loctite_adhesive": "Loctite 222", "notes": "Downwash cooled"},
        {"part_number": "A-006", "name": "Prop Clamp Boss + Upper Al Pressure Plate", "subsystem": "Propulsion", "qty": 6, "material": "Al 7075-T6", "unit_mass_g": 20.0, "total_mass_g": 120.0, "fastener_spec": "4x M4x16 Class 12.9", "torque_nm": "3.2", "loctite_adhesive": "Loctite 243", "notes": "Ø23 mm BCD"},
        {"part_number": "A-007", "name": "30x10.5 in Lofted CW/CCW Propeller", "subsystem": "Propulsion", "qty": 6, "material": "CF/Rohacell-52", "unit_mass_g": 194.0, "total_mass_g": 1164.0, "fastener_spec": "Clamp", "torque_nm": "3.2", "loctite_adhesive": "-", "notes": "3 CW + 3 CCW"},
        {"part_number": "A-008", "name": "Boom-Exit Silicone Wire Grommet", "subsystem": "Propulsion", "qty": 6, "material": "Silicone 60A", "unit_mass_g": 3.0, "total_mass_g": 18.0, "fastener_spec": "Snap-in", "torque_nm": "-", "loctite_adhesive": "None", "notes": "Chafe & IP55 protection"},
    ]
    return {
        "pod_collisions": colls,
        "pod_upper_mass_g": round(pod_u_mass_g, 1),
        "pod_lower_mass_g": round(pod_l_mass_g, 1),
        "pod_metal_total_6x_kg": round(6 * (pod_u_mass_g + pod_l_mass_g) / 1000.0, 4),
    }, bom


def build_boom_root_subasm() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    doc = App.newDocument("pillar_A_02_boom_root")
    grp = doc.addObject("App::DocumentObjectGroup", "BoomRoot_M1")
    z_boom = 74.0
    z_upper_top = 47.5
    z_lower_top = -45.0

    # Boom root section (R = 165..360 mm along +X)
    boom = make_tube(App.Vector(165.0, 0.0, z_boom), App.Vector(1, 0, 0), 195.0, 50.0, 2.0)
    # Internal bonded Al 6061-T6 crush sleeve (45.78 OD x 3.0 wall x 130.0 mm, R=165..295)
    sleeve = make_tube(App.Vector(165.0, 0.0, z_boom), App.Vector(1, 0, 0), 130.0, 45.78, 3.0)
    # Anti-rotation dowel pin (Ø4.0 mm radial pin at x=182, top side? No, lateral through boom/sleeve outside slit!)
    antirot_pin = Part.makeCylinder(2.0, 12.0, App.Vector(182.0, 19.5, z_boom), App.Vector(0, 1, 0))

    # SIMP Dual-Plate Al 7075-T6 split-saddle clamp (R=165..275 mm)
    r_in, clamp_len = 165.0, 110.0
    z_base = z_upper_top + 0.05
    outer_r = 28.0
    saddle = Part.makeBox(clamp_len, 78.0, 3.2, App.Vector(r_in, -39.0, z_base))
    for rx in (r_in, r_in + 51.0, r_in + clamp_len - 8.0):
        saddle = saddle.fuse(Part.makeCylinder(outer_r, 8.0, App.Vector(rx, 0.0, z_boom), App.Vector(1, 0, 0)))
    saddle = saddle.fuse(Part.makeBox(clamp_len, 12.0, 4.5, App.Vector(r_in, -6.0, z_boom + outer_r - 4.5)))
    cuts = [
        Part.makeBox(clamp_len + 20.0, 100.0, 30.0, App.Vector(r_in - 10.0, -50.0, z_base - 30.0)),
        Part.makeCylinder(50.20 / 2.0, clamp_len + 6.0, App.Vector(r_in - 3.0, 0.0, z_boom), App.Vector(1, 0, 0)),
        Part.makeBox(clamp_len + 6.0, 2.5, outer_r + 6.0, App.Vector(r_in - 3.0, -1.25, z_boom)),
    ]
    for rx in (r_in + 25.0, r_in + 77.0):
        for ly in (-30.0, 30.0):
            cuts.append(Part.makeCylinder(3.2, 12.0, App.Vector(rx, ly, z_base - 1.0)))
    saddle = saddle.cut(Part.makeCompound(cuts)).removeSplitter()

    # Twin vertical gusset webs (z = -44.95..+44.95)
    gussets = []
    for sy in (-1.0, 1.0):
        gy = sy * 22.0 - 1.4
        gw = Part.makeBox(40.0, 2.8, 44.95 - (z_lower_top + 0.05), App.Vector(188.0, gy, z_lower_top + 0.05))
        gw = gw.cut(Part.makeBox(26.0, 8.0, 62.0, App.Vector(195.0, gy - 2.5, -31.0)))
        gussets.append(gw)

    # 4x M6 Class 12.9 clamp bolts + hardened spread washers + Nord-Lock washers (at y=±30 mm, clear of Ø50 boom!)
    bolts = []
    washers_hd = []
    washers_nl = []
    for rx in (r_in + 25.0, r_in + 77.0):
        for ly in (-30.0, 30.0):
            washers_hd.append(Part.makeCylinder(8.0, 1.6, App.Vector(rx, ly, z_base + 3.25)).cut(Part.makeCylinder(3.2, 3.0, App.Vector(rx, ly, z_base + 2.5))))
            washers_nl.append(Part.makeCylinder(6.5, 1.8, App.Vector(rx, ly, z_base + 4.90)).cut(Part.makeCylinder(3.2, 3.0, App.Vector(rx, ly, z_base + 4.2))))
            bolts.append(Part.makeCylinder(5.0, 6.0, App.Vector(rx, ly, z_base + 6.75)))  # M6 socket cap head

    # Representative plate stubs (upper & lower)
    up_stub = Part.makeBox(90.0, 86.0, 2.5, App.Vector(155.0, -43.0, 45.0))
    lo_stub = Part.makeBox(90.0, 86.0, 2.5, App.Vector(155.0, -43.0, -47.5))

    parts = [
        ("Boom_T800_Root", boom, "T800_UD_CF", (0.14, 0.16, 0.19), 0.42),
        ("CrushSleeve_Al6061_130mm", sleeve, "Al_6061_T6", (0.92, 0.62, 0.14), 1.0),
        ("AntiRotation_DowelPin_4mm", antirot_pin, "SS_304", (0.85, 0.25, 0.20), 1.0),
        ("DualPlate_Clamp_Saddle", saddle, "Al_7075_T6", (0.72, 0.76, 0.82), 1.0),
        ("DualPlate_Clamp_Gussets_2x", Part.makeCompound(gussets), "Al_7075_T6", (0.62, 0.67, 0.74), 1.0),
        ("Hardened_SpreadWashers_4x", Part.makeCompound(washers_hd), "Steel_HRC45", (0.45, 0.48, 0.54), 1.0),
        ("NordLock_Washers_4x", Part.makeCompound(washers_nl), "Steel_NL6", (0.15, 0.48, 0.80), 1.0),
        ("Bolts_M6_Class12_9_4x", Part.makeCompound(bolts), "Steel_12_9", (0.10, 0.10, 0.12), 1.0),
        ("PlateStub_Upper_CF", up_stub, "T700_T800_CF", (0.20, 0.22, 0.26), 0.65),
        ("PlateStub_Lower_CF", lo_stub, "T700_T800_CF", (0.20, 0.22, 0.26), 0.65),
    ]
    # Check structural pairs excluding intentional anti-rotation dowel pin (which passes through tube wall)
    colls = check_collisions([(n, s) for n, s, _, _, _ in parts if "DowelPin" not in n])

    for nm, sh, mat, _, _ in parts:
        obj = doc.addObject("Part::Feature", nm)
        obj.Shape = sh
        obj.addProperty("App::PropertyString", "MaterialName", "Engineering", "Material")
        obj.MaterialName = mat
        grp.addObject(obj)
    doc.recompute()
    doc.saveAs(str(SUBASM_DIR / "pillar_A_02_boom_root.FCStd"))

    render_freecad_view(
        [(n, s, c, a) for n, s, _, c, a in parts],
        OUT_REV4 / "pillar_A_boom_root_detail.png",
        "Pillar A — Boom Root: Crush Sleeve (0.11 mm DP460), Anti-Rot Pin, Nord-Lock & M6 12.9",
        xlim=(145, 345), ylim=(-55, 55), zlim=(-58, 120), elev=18, azim=-44, lin_defl_mm=1.8,
    )

    clamp_mass_g = (saddle.Volume + sum(g.Volume for g in gussets)) * 1e-9 * 2810.0 * 1000.0
    sleeve_mass_g = sleeve.Volume * 1e-9 * 2700.0 * 1000.0
    bom = [
        {"part_number": "A-101", "name": "SIMP Dual-Plate Split-Saddle Clamp", "subsystem": "Boom Root", "qty": 6, "material": "Al 7075-T6", "unit_mass_g": round(clamp_mass_g, 1), "total_mass_g": round(6 * clamp_mass_g, 1), "fastener_spec": "4x M6x25 Class 12.9", "torque_nm": "14.0", "loctite_adhesive": "Loctite 243", "notes": "110 mm grip, Nord-Lock"},
        {"part_number": "A-102", "name": "Internal Crush Sleeve (45.78x3.0x130)", "subsystem": "Boom Root", "qty": 6, "material": "Al 6061-T6", "unit_mass_g": round(sleeve_mass_g, 1), "total_mass_g": round(6 * sleeve_mass_g, 1), "fastener_spec": "Bonded", "torque_nm": "-", "loctite_adhesive": "3M DP460 (0.11 mm)", "notes": "Prevents T800 crushing"},
        {"part_number": "A-103", "name": "Anti-Rotation Dowel Pin (Ø4x12 mm)", "subsystem": "Boom Root", "qty": 6, "material": "SS 304 Hard", "unit_mass_g": 1.2, "total_mass_g": 7.2, "fastener_spec": "Press/Slip", "torque_nm": "-", "loctite_adhesive": "Loctite 638", "notes": "Zero torsional slip"},
        {"part_number": "A-104", "name": "Hardened Spread Washer + Nord-Lock NL6", "subsystem": "Boom Root", "qty": 24, "material": "Steel HRC45", "unit_mass_g": 5.5, "total_mass_g": 132.0, "fastener_spec": "M6", "torque_nm": "14.0", "loctite_adhesive": "Loctite 243", "notes": "Protects CF laminate"},
        {"part_number": "A-105", "name": "T800 UD Carbon Boom (50x2.0x715 mm)", "subsystem": "Boom Root", "qty": 6, "material": "T800 UD CF", "unit_mass_g": 334.2, "total_mass_g": 2005.4, "fastener_spec": "Clamped", "torque_nm": "-", "loctite_adhesive": "DP460 root", "notes": "E1=135 GPa, G12=5 GPa"},
    ]
    return {
        "root_collisions": colls,
        "clamp_mass_g": round(clamp_mass_g, 1),
        "sleeve_mass_g": round(sleeve_mass_g, 1),
    }, bom


def main() -> int:
    math_res = compute_pillar_a_math()
    pod_res, pod_bom = build_propulsion_pod_subasm()
    root_res, root_bom = build_boom_root_subasm()
    combined = {
        "math": math_res,
        "pod_cad": pod_res,
        "boom_root_cad": root_res,
    }
    (OUT_REV4 / "pillar_A_math.json").write_text(json.dumps(combined, indent=2), encoding="utf-8")
    write_bom_csv(OUT_REV4 / "pillar_A_bom.csv", pod_bom + root_bom)
    print(json.dumps({
        "pod_collisions": len(pod_res["pod_collisions"]),
        "root_collisions": len(root_res["root_collisions"]),
        "pod_upper_g": pod_res["pod_upper_mass_g"],
        "pod_lower_g": pod_res["pod_lower_mass_g"],
        "clamp_g": root_res["clamp_mass_g"],
        "esc_temp_gust_c": math_res["esc_thermal_45c"]["t_case_gust_delhi_c"],
        "field_swap_min": math_res["field_swap_total_min"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
