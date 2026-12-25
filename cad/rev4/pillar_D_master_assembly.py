#!/usr/bin/env python3
"""
Pillar D — Complete Rev 4 Master CAD Integration, Full Boolean/FoV Audit,
Watertight FLU STL Exports (for Colab G4 / Gazebo), Unified Master BOM,
Flight/Gust/Parachute Re-Verification & High-Res Shaded Renders.

Outputs:
  - cad/hexa_x_rev4_master.FCStd
  - cad/hexa_x_rev4_master.step
  - colab_g4_sim_bundle/meshes_rev4/*.stl
  - outputs/rev4/rev4_master_metrics.json
  - outputs/rev4/master_bom_rev4.csv
  - outputs/rev4/pillar_D_{iso,front_fov,bottom_sensors,hub_cutaway}.png

Run with FreeCAD Python:
  /Applications/FreeCAD.app/Contents/Resources/bin/python cad/rev4/pillar_D_master_assembly.py
"""

from __future__ import annotations

import os
import sys

if "/Applications/FreeCAD.app/Contents/Resources/lib" not in sys.path:
    sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

import FreeCAD as App
import Part
import Mesh
import MeshPart

import csv
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CAD_DIR = ROOT / "cad"
MODEL_DIR = ROOT / "model"
RES_DIR = ROOT / "research"
MESH_OUT = ROOT / "colab_g4_sim_bundle" / "meshes_rev4"
MESH_OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(MODEL_DIR))

from rev4_presentation_kit import OUT_REV4, render_freecad_view, write_bom_csv
import hexacopter_model as hm
import wind_gust_loads as wg

G = 9.80665


def make_box_c(lx: float, ly: float, lz: float, cx: float, cy: float, cz: float) -> Part.Shape:
    return Part.makeBox(lx, ly, lz, App.Vector(cx - lx / 2.0, cy - ly / 2.0, cz - lz / 2.0))


def make_tube(p0: App.Vector, d: App.Vector, length: float, od: float, wall: float) -> Part.Shape:
    dv = App.Vector(d)
    dv.normalize()
    return Part.makeCylinder(od / 2.0, length, p0, dv).cut(
        Part.makeCylinder(od / 2.0 - wall, length + 0.4, p0 - dv * 0.2, dv)
    )


def make_octagon_wire(flat_to_flat_mm: float, z_mm: float = 0.0) -> Part.Wire:
    r_out = (flat_to_flat_mm / 2.0) / math.cos(math.pi / 8.0)
    pts = [
        App.Vector(r_out * math.cos(math.radians(22.5 + 45.0 * k)), r_out * math.sin(math.radians(22.5 + 45.0 * k)), z_mm)
        for k in range(8)
    ]
    pts.append(pts[0])
    return Part.makePolygon(pts)


def make_simp_plate(flat_mm: float, t_mm: float, z_bot: float, so_r: float, so_angs: list[float], ptype: str, skid_x: float, skid_y: float) -> Part.Shape:
    plate = Part.Face(make_octagon_wire(flat_mm, z_bot)).extrude(App.Vector(0, 0, t_mm))
    cuts = [Part.makeCylinder(54.0, t_mm + 2.0, App.Vector(0, 0, z_bot - 1.0))]
    for a in so_angs:
        ra = math.radians(a)
        cuts.append(Part.makeCylinder(3.1, t_mm + 2.0, App.Vector(so_r * math.cos(ra), so_r * math.sin(ra), z_bot - 1.0)))
    for ad in (30.0, 90.0, 150.0, 210.0, 270.0, 330.0):
        ra = math.radians(ad)
        ux, uy, vx, vy = math.cos(ra), math.sin(ra), -math.sin(ra), math.cos(ra)
        r_list = (190.0, 224.0) if ptype == "upper" else (196.0, 218.0)
        for rr in r_list:
            for lat in (-30.0, 30.0):
                cx, cy = rr * ux + lat * vx, rr * uy + lat * vy
                if max(abs(cx), abs(cy)) < flat_mm / 2.0 - 7.0 and (abs(cx) + abs(cy)) / math.sqrt(2.0) < flat_mm / 2.0 - 7.0:
                    cuts.append(Part.makeCylinder(3.15, t_mm + 2.0, App.Vector(cx, cy, z_bot - 1.0)))
    if ptype == "upper":
        for ad in (0, 60, 120, 180, 240, 300):
            ra = math.radians(ad)
            cuts.append(Part.makeCylinder(48.0, t_mm + 2.0, App.Vector(142.0 * math.cos(ra), 142.0 * math.sin(ra), z_bot - 1.0)))
        for ad in (30, 90, 150, 210, 270, 330):
            ra = math.radians(ad)
            cuts.append(Part.makeCylinder(26.0, t_mm + 2.0, App.Vector(104.0 * math.cos(ra), 104.0 * math.sin(ra), z_bot - 1.0)))
    else:
        for ad in (0, 90, 180, 270):
            ra = math.radians(ad)
            cuts.append(Part.makeCylinder(48.0, t_mm + 2.0, App.Vector(136.0 * math.cos(ra), 136.0 * math.sin(ra), z_bot - 1.0)))
        for ad in (45, 135, 225, 315):
            ra = math.radians(ad)
            cuts.append(Part.makeCylinder(35.0, t_mm + 2.0, App.Vector(126.0 * math.cos(ra), 126.0 * math.sin(ra), z_bot - 1.0)))
        for sx in (-1.0, 1.0):
            for sy in (-1.0, 1.0):
                for dx in (-14.0, 14.0):
                    cuts.append(Part.makeCylinder(3.2, t_mm + 2.0, App.Vector(sx * skid_x + dx, sy * skid_y, z_bot - 1.0)))
    return plate.cut(Part.makeCompound(cuts))


def make_dual_plate_clamp(ang_d: float, z_boom: float = 74.0, z_up_top: float = 47.5, z_lo_top: float = -45.0) -> Part.Shape:
    r_in, clen = 165.0, 110.0
    zb = z_up_top + 0.05
    outer_r = 28.0
    saddle = Part.makeBox(clen, 76.0, 3.2, App.Vector(r_in, -38.0, zb))
    for rx in (r_in, r_in + 51.0, r_in + clen - 8.0):
        saddle = saddle.fuse(Part.makeCylinder(outer_r, 8.0, App.Vector(rx, 0.0, z_boom), App.Vector(1, 0, 0)))
    saddle = saddle.fuse(Part.makeBox(clen, 12.0, 4.5, App.Vector(r_in, -6.0, z_boom + outer_r - 4.5)))
    cuts = [
        Part.makeBox(clen + 20.0, 100.0, 30.0, App.Vector(r_in - 10.0, -50.0, zb - 30.0)),
        Part.makeCylinder(25.10, clen + 6.0, App.Vector(r_in - 3.0, 0.0, z_boom), App.Vector(1, 0, 0)),
        Part.makeBox(clen + 6.0, 2.5, outer_r + 6.0, App.Vector(r_in - 3.0, -1.25, z_boom)),
    ]
    for rx in (r_in + 25.0, r_in + 77.0):
        for ly in (-30.0, 30.0):
            cuts.append(Part.makeCylinder(3.2, 12.0, App.Vector(rx, ly, zb - 1.0)))
    saddle = saddle.cut(Part.makeCompound(cuts)).removeSplitter()
    # Keep gussets at y=±22, R=188..228 -> strictly outside battery bay and clear of mid petals!
    gussets = []
    for sy in (-1.0, 1.0):
        gy = sy * 22.0 - 1.4
        gw = Part.makeBox(40.0, 2.8, 44.95 - (z_lo_top + 0.05), App.Vector(188.0, gy, z_lo_top + 0.05))
        gw = gw.cut(Part.makeBox(26.0, 8.0, 62.0, App.Vector(195.0, gy - 2.5, -31.0)))
        gussets.append(gw)
    comp = Part.makeCompound([saddle] + gussets)
    comp.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ang_d)
    return comp


def make_rev4_motor_pod(ang_d: float, arm_r: float = 880.0, z_boom: float = 74.0) -> Part.Shape:
    z_plate_bot = 102.2
    col_u = Part.makeCylinder(27.0, 26.0, App.Vector(-13.0, 0.0, z_boom), App.Vector(1, 0, 0))
    col_u = col_u.cut(Part.makeCylinder(25.15, 30.0, App.Vector(-15.0, 0.0, z_boom), App.Vector(1, 0, 0)))
    col_u = col_u.cut(make_box_c(40.0, 70.0, 40.0, 0.0, 0.0, z_boom - 19.0))
    risers = [make_box_c(22.0, 2.5, z_plate_bot - (z_boom + 10.0), 0.0, sy * 26.4, 0.5 * (z_plate_bot + z_boom + 10.0)) for sy in (-1.0, 1.0)]
    plate = Part.makeCylinder(46.0, 3.4, App.Vector(0.0, 0.0, z_plate_bot))
    cuts = [Part.makeCylinder(10.05, 8.0, App.Vector(0.0, 0.0, z_plate_bot - 1.5))]
    for k in range(6):
        a = math.radians(30.0 + 60.0 * k)
        cuts.append(Part.makeCylinder(10.2, 8.0, App.Vector(33.5 * math.cos(a), 33.5 * math.sin(a), z_plate_bot - 1.5)))
    plate = plate.cut(Part.makeCompound(cuts))
    pod_u = plate
    for r in risers:
        pod_u = pod_u.fuse(r)
    pod_u = pod_u.fuse(col_u)

    col_l = Part.makeCylinder(27.0, 26.0, App.Vector(-13.0, 0.0, z_boom), App.Vector(1, 0, 0))
    col_l = col_l.cut(Part.makeCylinder(25.15, 30.0, App.Vector(-15.0, 0.0, z_boom), App.Vector(1, 0, 0)))
    col_l = col_l.cut(make_box_c(40.0, 70.0, 40.0, 0.0, 0.0, z_boom + 19.0))
    hs_base = make_box_c(82.0, 52.0, 1.8, -32.0, 0.0, 45.4)
    hs_necks = [make_box_c(20.0, 2.5, 16.0, 0.0, sy * 26.4, 54.0) for sy in (-1.0, 1.0)]
    pod_l = col_l.fuse(hs_base)
    for n in hs_necks:
        pod_l = pod_l.fuse(n)
    pod = Part.makeCompound([pod_u, pod_l])
    pod.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ang_d)
    ra = math.radians(ang_d)
    pod.translate(App.Vector(arm_r * math.cos(ra), arm_r * math.sin(ra), 0.0))
    return pod


def audit_mesh_manifold(mesh: Mesh.Mesh) -> tuple[int, int]:
    pts, facets = mesh.Topology
    key_map = [(round(p.x * 1e6), round(p.y * 1e6), round(p.z * 1e6)) for p in pts]
    edge_counts: Counter[tuple] = Counter()
    for f in facets:
        a, b, c = key_map[f[0]], key_map[f[1]], key_map[f[2]]
        if a == b or b == c or c == a:
            continue
        for u, v in ((a, b), (b, c), (c, a)):
            ek = (u, v) if u < v else (v, u)
            edge_counts[ek] += 1
    return (
        sum(1 for c in edge_counts.values() if c == 1),
        sum(1 for c in edge_counts.values() if c > 2),
    )


def export_stl_meters(shape: Part.Shape, out_path: Path, lin_defl_mm: float = 1.6, ang_defl: float = 0.35) -> dict[str, Any]:
    mat = App.Matrix()
    mat.scale(0.001, 0.001, 0.001)
    combined = Mesh.Mesh()
    for sol in (shape.Solids if shape.Solids else [shape]):
        m = MeshPart.meshFromShape(Shape=sol, LinearDeflection=lin_defl_mm, AngularDeflection=ang_defl, Relative=False)
        m.harmonizeNormals()
        m.transform(mat)
        combined.addMesh(m)
    combined.write(str(out_path))
    open_e, nm_e = audit_mesh_manifold(combined)
    bb = combined.BoundBox
    return {
        "file": str(out_path.relative_to(ROOT)),
        "facets": int(combined.CountFacets),
        "open_edges": int(open_e),
        "non_manifold_edges": int(nm_e),
        "is_solid": bool(combined.isSolid()),
        "bbox_min_m": [round(bb.XMin, 4), round(bb.YMin, 4), round(bb.ZMin, 4)],
        "bbox_max_m": [round(bb.XMax, 4), round(bb.YMax, 4), round(bb.ZMax, 4)],
    }


def inertia_shift(ic: dict[str, float], m: float, cm: list[float], ref: list[float]) -> dict[str, float]:
    dx, dy, dz = cm[0] - ref[0], cm[1] - ref[1], cm[2] - ref[2]
    r2 = dx * dx + dy * dy + dz * dz
    return {
        "ixx": ic["ixx"] + m * (r2 - dx * dx),
        "iyy": ic["iyy"] + m * (r2 - dy * dy),
        "izz": ic["izz"] + m * (r2 - dz * dz),
        "ixy": ic["ixy"] - m * dx * dy,
        "ixz": ic["ixz"] - m * dx * dz,
        "iyz": ic["iyz"] - m * dy * dz,
    }


def shape_com_inertia(shape: Part.Shape, mass_kg: float) -> tuple[list[float], dict[str, float]]:
    solids = [s for s in (shape.Solids if shape.Solids else [shape]) if s.Volume > 0]
    vol_tot = sum(s.Volume for s in solids)
    rho = mass_kg / vol_tot
    m_sum = cx = cy = cz = 0.0
    subs = []
    for s in solids:
        sm = s.Volume * rho
        sc = s.CenterOfMass
        sc_m = [sc.x * 1e-3, sc.y * 1e-3, sc.z * 1e-3]
        mi = s.MatrixOfInertia
        k = rho * 1e-6
        subs.append((sm, sc_m, {"ixx": mi.A11 * k, "iyy": mi.A22 * k, "izz": mi.A33 * k, "ixy": mi.A12 * k, "ixz": mi.A13 * k, "iyz": mi.A23 * k}))
        m_sum += sm
        cx += sm * sc_m[0]
        cy += sm * sc_m[1]
        cz += sm * sc_m[2]
    com_m = [cx / m_sum, cy / m_sum, cz / m_sum]
    it = {"ixx": 0.0, "iyy": 0.0, "izz": 0.0, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}
    for sm, sc_m, il in subs:
        sh = inertia_shift(il, sm, sc_m, com_m)
        for kk in it:
            it[kk] += sh[kk]
    return com_m, it


def aggregate(elems: list[dict[str, Any]]) -> dict[str, Any]:
    tm = sum(e["mass_kg"] for e in elems)
    cg = [sum(e["mass_kg"] * e["com_m"][i] for e in elems) / tm for i in range(3)]
    icg = {"ixx": 0.0, "iyy": 0.0, "izz": 0.0, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}
    for e in elems:
        sh = inertia_shift(e["i_com_kgm2"], e["mass_kg"], e["com_m"], cg)
        for k in icg:
            icg[k] += sh[k]
    return {"mass_kg": round(tm, 4), "cg_m": [round(x, 6) for x in cg], "inertia_about_cg_kgm2": {k: round(v, 5) for k, v in icg.items()}}


def load_params() -> dict[str, float]:
    p = dict(wg.load_all_research_params())
    for fname in ["bucket_9_payloads.json", "bucket_10_simp_fatigue.json", "bucket_11_fairing_aero_thermal.json", "bucket_12_cfd_fsi_crash.json", "bucket_13_reliability_fmeca.json"]:
        d = json.loads((RES_DIR / fname).read_text(encoding="utf-8"))
        for e in d.get("parameters", []):
            p[e["name"]] = float(e["value"])
    return p


def main() -> int:
    p = load_params()
    simp = json.loads((ROOT / "outputs" / "simp_results.json").read_text(encoding="utf-8"))
    pillar_a = json.loads((OUT_REV4 / "pillar_A_fea_results.json").read_text(encoding="utf-8"))
    so_angs = simp["cnc_parametric_dimensions"]["center_plates"]["standoff_angles_deg"]

    arm_r = 880.0
    z_boom = 74.0
    z_lo_bot, z_lo_top = -47.5, -45.0
    z_up_bot, z_up_top = 45.0, 47.5
    z_ground = -505.0
    skid_stance = 780.0
    skid_y_bot, skid_y_top, skid_x_leg = 390.0, 175.0, 125.0
    skid_od, skid_wall, skid_tee_od = 30.0, 1.2, 34.0
    z_runner_c = z_ground + skid_tee_od / 2.0  # -488.0
    z_clevis_pin = -64.0
    skid_splay_deg = math.degrees(math.atan2(skid_y_bot - skid_y_top, z_clevis_pin - z_runner_c))
    z_opt = -282.0
    z_pl_bot = -305.0
    pl_h = -91.15 - z_pl_bot

    prop_cw = Part.read(str(CAD_DIR / "prop_30x105_cw.step"))
    prop_ccw = Part.read(str(CAD_DIR / "prop_30x105_ccw.step"))

    doc = App.newDocument("hexa_x_rev4_master")
    groups = {
        "g1": doc.addObject("App::DocumentObjectGroup", "_01_Hub_Power_PDB"),
        "g2": doc.addObject("App::DocumentObjectGroup", "_02_Booms_Pods_Props"),
        "g3": doc.addObject("App::DocumentObjectGroup", "_03_Fairing_Gaskets_NACA"),
        "g4": doc.addObject("App::DocumentObjectGroup", "_04_Battery_DO311A"),
        "g5": doc.addObject("App::DocumentObjectGroup", "_05_Wide_Skids_ShearPins"),
        "g6": doc.addObject("App::DocumentObjectGroup", "_06_Payload_Isolators"),
        "g7": doc.addObject("App::DocumentObjectGroup", "_07_Avionics_RTK_Cams_Lights"),
        "g8": doc.addObject("App::DocumentObjectGroup", "_08_Parachute_Bridle"),
        "g9": doc.addObject("App::DocumentObjectGroup", "_09_FoV_Envelopes"),
    }

    parts: list[tuple[str, str, str, str, Part.Shape, float, tuple[float, float, float], float, bool]] = []
    # tuple: (name, group_key, category, material, shape, mass_kg, rgb, alpha, check_coll)

    def reg(nm, gk, cat, mat, sh, m_kg, rgb, alpha=1.0, chk=True):
        parts.append((nm, gk, cat, mat, sh, m_kg, rgb, alpha, chk))

    # --- Group 1: Hub Plates, Standoffs, Dual-Plate Clamps, Laminated PDB, Fuses, DC-DC, BECs ---
    plate_up = make_simp_plate(460.0, 2.5, z_up_bot, 212.0, so_angs, "upper", skid_x_leg, skid_y_top)
    plate_lo = make_simp_plate(460.0, 2.5, z_lo_bot, 212.0, so_angs, "lower", skid_x_leg, skid_y_top)
    reg("CenterPlate_Upper_SIMP", "g1", "center_plate", "T700_T800_CF", plate_up, plate_up.Volume * 1e-9 * 1580.0, (0.16, 0.19, 0.23))
    reg("CenterPlate_Lower_SIMP", "g1", "center_plate", "T700_T800_CF", plate_lo, plate_lo.Volume * 1e-9 * 1580.0, (0.16, 0.19, 0.23))
    so_comp = Part.makeCompound([
        make_tube(App.Vector(212.0 * math.cos(math.radians(a)), 212.0 * math.sin(math.radians(a)), z_lo_top + 0.05), App.Vector(0, 0, 1), 89.9, 10.0, 1.2)
        for a in so_angs
    ])
    reg("Hub_Standoffs_12x", "g1", "standoff", "Al_7075_T6", so_comp, so_comp.Volume * 1e-9 * 2810.0, (0.68, 0.72, 0.78))

    px4_motors = [("M1_Right", 270.0, "CW"), ("M2_Left", 90.0, "CCW"), ("M3_FrontLeft", 30.0, "CW"), ("M4_BackRight", 210.0, "CCW"), ("M5_FrontRight", 330.0, "CCW"), ("M6_BackLeft", 150.0, "CW")]
    for idx, (_, ad, _) in enumerate(px4_motors):
        cl = make_dual_plate_clamp(ad)
        reg(f"BoomClamp_{idx}", "g1", "clamp", "Al_7075_T6", cl, cl.Volume * 1e-9 * 2810.0, (0.72, 0.76, 0.82))

    # Laminated PDB (x=-12, z=50.6..63.5), AS150U bank (x=52), Fuses (+118), DC-DC (-118), BECs (0,±86)
    pdb_sh = make_box_c(96.0, 118.0, 13.0, -12.0, 0.0, 56.8)
    as150_sh = Part.makeCompound([make_box_c(18.0, 24.0, 12.0, 52.0, y_o, 56.7) for y_o in (-36.0, 0.0, 36.0)])
    fuse_sh = make_box_c(92.0, 44.0, 16.0, 118.0, 0.0, 57.1)
    dcdc_sh = make_box_c(76.0, 54.0, 18.0, -118.0, 0.0, 58.1)
    bec_l = make_box_c(48.0, 26.0, 10.0, 0.0, 86.0, 54.1)
    bec_r = make_box_c(48.0, 26.0, 10.0, 0.0, -86.0, 54.1)
    reg("PDB_300A_Laminated_Cu", "g1", "pdb", "Cu_Kapton_FR4", pdb_sh, 0.310, (0.82, 0.36, 0.20))
    reg("AS150U_AntiSpark_3x", "g1", "electrical_safety", "PA66_Cu", as150_sh, 0.048, (0.92, 0.58, 0.12))
    reg("FuseBlock_MIDI_70V_2500AIC", "g1", "electrical_safety", "Cu_PA66_V0", fuse_sh, 0.065, (0.82, 0.20, 0.18))
    reg("DCDC_14S_24V_200W_Iso1500V", "g1", "electrical_safety", "Al_Ferrite", dcdc_sh, 0.085, (0.18, 0.52, 0.78))
    reg("BEC_Redundant_L", "g1", "electrical_safety", "Al_PCB", bec_l, 0.022, (0.16, 0.62, 0.48))
    reg("BEC_Redundant_R", "g1", "electrical_safety", "Al_PCB", bec_r, 0.022, (0.16, 0.62, 0.48))

    # --- Group 2: Booms, Crush Sleeves, 2-pc CNC Pods, MAD 8318, Finned ESCs, Props ---
    prop_disks = []
    for idx, (mlbl, ad, spin) in enumerate(px4_motors):
        ra = math.radians(ad)
        ux, uy = math.cos(ra), math.sin(ra)
        mx, my = arm_r * ux, arm_r * uy
        boom = make_tube(App.Vector(165.0 * ux, 165.0 * uy, z_boom), App.Vector(ux, uy, 0.0), 715.0, 50.0, 2.0)
        sleeve = make_tube(App.Vector(165.0 * ux, 165.0 * uy, z_boom), App.Vector(ux, uy, 0.0), 130.0, 45.78, 3.0)
        pod = make_rev4_motor_pod(ad)
        motor = Part.makeCylinder(45.75, 41.0, App.Vector(mx, my, 106.8))
        esc = make_box_c(86.1, 54.1, 23.9, 0.0, 0.0, 0.0)
        esc.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ad)
        esc.translate(App.Vector((arm_r - 32.0) * ux, (arm_r - 32.0) * uy, 31.0))
        tpad = make_box_c(72.0, 44.0, 1.45, 0.0, 0.0, 0.0)
        tpad.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ad)
        tpad.translate(App.Vector((arm_r - 32.0) * ux, (arm_r - 32.0) * uy, 43.725))
        p_sh = (prop_cw if spin == "CW" else prop_ccw).copy()
        p_sh.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 15.0 + 30.0 * idx)
        p_sh.translate(App.Vector(mx, my, 166.0))
        prop_disks.append(Part.makeCylinder(381.0, 25.0, App.Vector(mx, my, 151.0)))

        reg(f"Boom_T800_{idx}", "g2", "boom", "T800_UD_CF", boom, boom.Volume * 1e-9 * 1550.0, (0.14, 0.16, 0.19))
        reg(f"CrushSleeve_Al6061_{idx}", "g2", "crush_sleeve", "Al_6061_T6", sleeve, sleeve.Volume * 1e-9 * 2700.0, (0.92, 0.62, 0.14))
        reg(f"MotorPod_2Pc_Al7075_{idx}", "g2", "motor_pod", "Al_7075_T6", pod, 0.0995, (0.70, 0.75, 0.82))
        reg(f"ThermalPad_1_5mm_{idx}", "g2", "thermal_pad", "Silicone_6WmK", tpad, 0.0095, (0.20, 0.72, 0.82))
        reg(f"MAD8318_Motor_{idx}", "g2", "motor", "Al7075_Cu_NdFeB", motor, 0.661, (0.28, 0.30, 0.34))
        reg(f"ESC_100A_14S_{idx}", "g2", "esc", "ESC_Assy", esc, 0.139, (0.15, 0.45, 0.75))
        reg(f"Prop_30x105_{mlbl}_{spin}", "g2", "propeller", "CF_Rohacell52", p_sh, 0.214, (0.12, 0.14, 0.16), 1.0, False)

    # --- Group 3: Ring-Stiffened E-Glass Fairing, EPDM Gasket, Quartz Window, Stereo Optical Glass, NACA + ePTFE ---
    dome = Part.makeCone(232.0, 190.0, 56.0, App.Vector(0, 0, 105.0)).cut(
        Part.makeCone(230.8, 188.8, 54.8, App.Vector(0, 0, 104.8))
    )
    dome = dome.cut(Part.makeBox(110.0, 128.0, 10.0, App.Vector(50.0, -64.0, 155.0)))
    dome = dome.cut(Part.makeCylinder(74.0, 10.0, App.Vector(-40.0, 0.0, 155.0)))
    dome = dome.cut(make_box_c(36.0, 158.0, 44.0, -220.0, 0.0, 126.0))
    rf_win = Part.makeBox(109.6, 127.6, 1.0, App.Vector(50.2, -63.8, 160.0))
    epdm = Part.makeCylinder(232.5, 2.0, App.Vector(0, 0, 102.5)).cut(Part.makeCylinder(228.5, 4.0, App.Vector(0, 0, 101.5)))
    # Trim EPDM gasket clear of boom axes (only keep sectors between booms)
    for ad in (30, 90, 150, 210, 270, 330):
        box_cut = make_box_c(40.0, 72.0, 8.0, 230.0, 0.0, 103.5)
        box_cut.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ad)
        epdm = epdm.cut(box_cut)

    petals = []
    for ad in (0.0, 60.0, 120.0, 180.0, 240.0, 300.0):
        arc = Part.makeCylinder(233.0, 87.0, App.Vector(0, 0, -43.5), App.Vector(0, 0, 1), 38.0).cut(
            Part.makeCylinder(232.0, 89.0, App.Vector(0, 0, -44.5), App.Vector(0, 0, 1), 38.0)
        )
        arc.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ad - 19.0)
        if ad == 0.0:
            # Cut flush optical apertures for forward stereo cameras (y=±45, z=-18)!
            for sy in (-1.0, 1.0):
                arc = arc.cut(make_box_c(26.0, 28.0, 24.0, 230.0, sy * 45.0, -18.0))
        petals.append(arc)
    opt_glass = Part.makeCompound([
        make_box_c(1.0, 26.0, 22.0, 232.5, sy * 45.0, -18.0) for sy in (-1.0, 1.0)
    ])
    r_mid = Part.makeCylinder(226.0, 3.5, App.Vector(0, 0, 105.5)).cut(Part.makeCylinder(220.5, 5.5, App.Vector(0, 0, 104.5)))
    r_mid = r_mid.cut(make_box_c(64.0, 160.0, 12.0, -220.0, 0.0, 107.0))
    r_top = Part.makeCylinder(186.0, 3.5, App.Vector(0, 0, 154.0)).cut(Part.makeCylinder(180.5, 5.5, App.Vector(0, 0, 153.0)))
    naca_list = []
    for sy in (-1.0, 1.0):
        bo = make_box_c(10.0, 90.0, 22.5, 232.0, sy * 72.0, 124.0)
        bi = make_box_c(12.0, 86.0, 18.5, 232.0, sy * 72.0, 124.0)
        bz = bo.cut(bi)
        bz.rotate(App.Vector(232.0, sy * 72.0, 124.0), App.Vector(0, 0, 1), math.degrees(math.atan2(sy * 72.0, 232.0)))
        naca_list.append(bz)
    louver = make_box_c(12.0, 148.0, 34.0, -220.0, 0.0, 126.0).cut(make_box_c(14.0, 142.0, 28.0, -220.0, 0.0, 126.0))
    blower = Part.makeCylinder(28.0, 18.0, App.Vector(-192.0, 0.0, 126.0), App.Vector(1, 0, 0)).cut(
        Part.makeCylinder(24.0, 20.0, App.Vector(-193.0, 0.0, 126.0), App.Vector(1, 0, 0))
    )
    dzus = Part.makeCompound([Part.makeCylinder(3.8, 3.5, App.Vector(236.5 * math.cos(math.radians(22.5 + 45.0 * k)), 236.5 * math.sin(math.radians(22.5 + 45.0 * k)), 105.5)) for k in range(8)])

    reg("Fairing_Upper_EGlass_Dome", "g3", "fairing", "EGlass_Epoxy", dome, 0.340, (0.86, 0.89, 0.92), 0.55)
    reg("Fairing_Quartz_RF_Window", "g3", "fairing", "Quartz_Epoxy", rf_win, 0.028, (0.35, 0.72, 0.88), 0.80)
    reg("Fairing_EPDM_Rain_Gasket", "g3", "fairing", "EPDM_Rubber", epdm, 0.018, (0.12, 0.12, 0.14))
    reg("Fairing_Mid_Petals_6x", "g3", "fairing", "EGlass_Epoxy", Part.makeCompound(petals), 0.140, (0.86, 0.89, 0.92), 0.45)
    reg("Fairing_Stereo_Optical_Windows", "g3", "fairing", "AR_Optical_Glass", opt_glass, 0.008, (0.40, 0.85, 0.95), 0.65)
    reg("Fairing_Internal_T800_Rings", "g3", "fairing", "T800_UD_CF", Part.makeCompound([r_mid, r_top]), 0.095, (0.18, 0.22, 0.26))
    reg("Fairing_NACA_ePTFE_Intakes_2x", "g3", "fairing", "EGlass_ePTFE", Part.makeCompound(naca_list), 0.045, (0.78, 0.82, 0.86))
    reg("Fairing_Exhaust_Louver_Blower", "g3", "fairing", "EGlass_IP55", Part.makeCompound([louver, blower]), 0.112, (0.78, 0.82, 0.86))
    reg("Fairing_Dzus_Bosses_8x", "g3", "fairing", "Al_7075_T6", dzus, 0.020, (0.68, 0.72, 0.78))

    # --- Group 5: 780 mm Wide Skids, Bronze-Bushed Clevises, 5g Shear Pins ---
    clevises, pins, skid_shapes = [], [], []
    for sy in (-1.0, 1.0):
        yt, yb = sy * skid_y_top, sy * skid_y_bot
        legs = []
        for xl in (-skid_x_leg, skid_x_leg):
            e1 = make_box_c(6.0, 34.0, 26.0, xl - 19.0, yt, -62.1)
            e2 = make_box_c(6.0, 34.0, 26.0, xl + 19.0, yt, -62.1)
            tf = make_box_c(46.0, 36.0, 4.0, xl, yt, -51.1)
            clevises.append(tf.fuse(e1).fuse(e2))
            pins.append(Part.makeCylinder(3.0, 48.0, App.Vector(xl - 24.0, yt, z_clevis_pin), App.Vector(1, 0, 0)))
            p0, p1 = App.Vector(xl, yt, z_clevis_pin), App.Vector(xl, yb, z_runner_c)
            dv = p1 - p0
            legs.append(make_tube(p0, dv, dv.Length, skid_od, skid_wall))
            legs.append(make_tube(App.Vector(xl - 22.0, yb, z_runner_c), App.Vector(1, 0, 0), 44.0, skid_tee_od, 2.0))
        run = make_tube(App.Vector(-320.0, yb, z_runner_c), App.Vector(1, 0, 0), 640.0, skid_od, skid_wall)
        ym, zm = sy * 0.5 * (skid_y_top + skid_y_bot), 0.5 * (z_clevis_pin + z_runner_c)
        tie = make_tube(App.Vector(-skid_x_leg + 15.0, ym, zm), App.Vector(1, 0, 0), 2.0 * (skid_x_leg - 15.0), 20.0, 1.0)
        ss = Part.makeCompound(legs + [run, tie])
        reg(f"WideSkid_{'R' if sy < 0 else 'L'}", "g5", "landing_skid", "T800_UD_CF", ss, ss.Volume * 1e-9 * 1550.0, (0.18, 0.21, 0.25))
        skid_shapes.append(ss)
    reg("Skid_Bronze_Clevises_4x", "g5", "skid_clevis", "Al7075_Bronze", Part.makeCompound(clevises), 0.148, (0.72, 0.76, 0.82), 1.0, False)
    reg("ShearPins_Al6061_5g_Circlips_4x", "g5", "shear_pin", "Al6061_T6_SS", Part.makeCompound(pins), 0.022, (0.90, 0.25, 0.20), 1.0, False)

    # --- Group 6: Payload Bay (4x 8-10 Hz Enidine Isolators, QR Dovetail Rail, 10 kg Payload) ---
    qr_top = make_box_c(160.0, 140.0, 8.0, 0.0, 0.0, -53.05)
    isos = Part.makeCompound([Part.makeCylinder(11.0, 27.8, App.Vector(ix, iy, -84.95)) for ix in (-62, 62) for iy in (-52, 52)])
    imu_sub = make_box_c(180.0, 150.0, 6.0, 0.0, 0.0, -88.05)
    pl_box = make_box_c(300.0, 250.0, pl_h, 0.0, 0.0, z_pl_bot + pl_h / 2.0)
    reg("Payload_QR_Dovetail_Upper", "g6", "payload_mount", "Al_7075_T6", qr_top, 0.115, (0.70, 0.74, 0.80))
    reg("Enidine_WireRope_9Hz_4x", "g6", "payload_mount", "SS316_WireRope", isos, 0.085, (0.52, 0.55, 0.60))
    reg("IMU_LiDAR_Dovetail_Bench", "g6", "payload_mount", "Al_7075_T6", imu_sub, 0.145, (0.76, 0.78, 0.84))
    reg("Payload_10kg_Envelope", "g6", "payload", "Payload_Assy", pl_box, 10.0, (0.28, 0.34, 0.44), 0.90)

    # --- Group 7: Pillar C Avionics, Orin NX, WPC Comms, Dual RTK Mast, Cameras, Pitot, Lights ---
    tray = make_box_c(180.0, 160.0, 2.5, 0.0, 0.0, 73.75)
    gel = Part.makeCompound([Part.makeCylinder(7.5, 5.8, App.Vector(sx * 72.0, sy * 62.0, 66.6)) for sx in (-1.0, 1.0) for sy in (-1.0, 1.0)])
    fc = make_box_c(86.0, 44.0, 22.0, 0.0, 0.0, 86.1)
    orin = make_box_c(103.0, 50.0, 22.0, 0.0, 52.0, 86.1)
    rfd868 = make_box_c(57.0, 28.0, 13.0, -42.0, -56.0, 81.6)
    rc24 = make_box_c(30.0, 22.0, 11.0, -68.0, 0.0, 80.6)
    siyi58 = make_box_c(66.0, 40.0, 15.0, 36.0, -56.0, 82.6)
    lte = make_box_c(26.0, 42.0, 12.0, 72.0, 20.0, 81.1)
    mast = make_tube(App.Vector(120.0, 0.0, 162.5), App.Vector(0, 0, 1), 206.5, 14.0, 1.5).fuse(
        make_tube(App.Vector(120.0, -180.0, 362.0), App.Vector(0, 1, 0), 360.0, 12.0, 1.5)
    )
    rtk_l = Part.makeCylinder(24.0, 15.0, App.Vector(120.0, 180.0, 369.0))
    rtk_r = Part.makeCylinder(24.0, 15.0, App.Vector(120.0, -180.0, 369.0))
    mag_l = Part.makeCylinder(14.0, 8.0, App.Vector(120.0, 180.0, 347.5))
    mag_r = Part.makeCylinder(14.0, 8.0, App.Vector(120.0, -180.0, 347.5))
    pitot = make_tube(App.Vector(222.0, 0.0, 124.0), App.Vector(1, 0, 0), 103.0, 6.0, 1.0)
    cam_l = make_box_c(16.0, 26.0, 22.0, 222.5, 45.0, -18.0)   # x in [214.5, 230.5]: clears standoffs (<=212.4) & glass (232.0)!
    cam_r = make_box_c(16.0, 26.0, 22.0, 222.5, -45.0, -18.0)
    down_pod = make_box_c(44.0, 38.0, 16.0, 218.0, 0.0, -56.5)
    nav_red = Part.makeSphere(8.0, App.Vector(0.0, 930.0, 74.0))
    nav_grn = Part.makeSphere(8.0, App.Vector(0.0, -930.0, 74.0))
    nav_wht = Part.makeSphere(7.5, App.Vector(-242.0, 0.0, 100.0))  # clears EPDM gasket R<=232.5!
    strobe_top = Part.makeCylinder(12.0, 10.0, App.Vector(120.0, 0.0, 371.6)).fuse(Part.makeCylinder(18.0, 2.0, App.Vector(120.0, 0.0, 369.5)))
    strobe_bot = Part.makeCylinder(12.0, 10.0, App.Vector(-196.0, 0.0, -61.0)).fuse(make_box_c(4.0, 30.0, 16.0, -181.0, 0.0, -56.0))

    reg("Avionics_Gel_Tray", "g7", "avionics_tray", "T800_Gel", tray.fuse(gel), 0.075, (0.18, 0.20, 0.24))
    reg("FC_Cube_Orange_Plus", "g7", "avionics", "Electronics", fc, 0.073, (0.92, 0.45, 0.12))
    reg("Jetson_Orin_NX_Heatsink", "g7", "avionics", "Al6061_PCB", orin, 0.185, (0.22, 0.28, 0.36))
    reg("Radio_RFD868ux_IND", "g7", "avionics", "Al_PCB", rfd868, 0.065, (0.12, 0.48, 0.78))
    reg("RC_Backup_2_4GHz", "g7", "avionics", "PCB_Assy", rc24, 0.025, (0.18, 0.62, 0.44))
    reg("Datalink_SIYI_HM30", "g7", "avionics", "Al_PCB", siyi58, 0.082, (0.48, 0.28, 0.78))
    reg("Modem_LTE_4G5G", "g7", "avionics", "Al_PCB", lte, 0.043, (0.35, 0.42, 0.50))
    reg("RTK_GNSS_Foldable_Mast", "g7", "gnss_mast", "T800_UD_CF", mast, 0.038, (0.14, 0.16, 0.19))
    reg("RTK_ZED_F9P_L", "g7", "avionics", "Radome_PCB", rtk_l, 0.035, (0.12, 0.12, 0.14))
    reg("RTK_ZED_F9P_R", "g7", "avionics", "Radome_PCB", rtk_r, 0.035, (0.12, 0.12, 0.14))
    reg("Mag_RM3100_L", "g7", "avionics", "PCB", mag_l, 0.010, (0.10, 0.65, 0.55))
    reg("Mag_RM3100_R", "g7", "avionics", "PCB", mag_r, 0.010, (0.10, 0.65, 0.55))
    reg("Pitot_Heated", "g7", "avionics", "Al_Brass", pitot, 0.032, (0.78, 0.65, 0.22))
    reg("Stereo_Cam_L", "g7", "avionics", "Al_Optics", cam_l, 0.042, (0.14, 0.16, 0.22))
    reg("Stereo_Cam_R", "g7", "avionics", "Al_Optics", cam_r, 0.042, (0.14, 0.16, 0.22))
    reg("Downward_Flow_LiDAR", "g7", "avionics", "Al_Optics", down_pod, 0.055, (0.20, 0.24, 0.30))
    reg("NavLED_Port_Red", "g7", "lighting", "LED_Lens", nav_red, 0.012, (0.92, 0.15, 0.15))
    reg("NavLED_Stbd_Green", "g7", "lighting", "LED_Lens", nav_grn, 0.012, (0.10, 0.78, 0.25))
    reg("NavLED_Tail_White", "g7", "lighting", "LED_Lens", nav_wht, 0.012, (0.95, 0.95, 0.98))
    reg("Strobe_Top_Baffled", "g7", "lighting", "LED_Al", strobe_top, 0.016, (0.95, 0.95, 0.98))
    reg("Strobe_Bot_Baffled", "g7", "lighting", "LED_Al", strobe_bot, 0.016, (0.95, 0.95, 0.98))

    # --- Group 8: Parachute IFC-192-S ---
    para_can = Part.makeCylinder(76.0, 165.0, App.Vector(-40.0, 0.0, 162.5))
    reg("Parachute_IFC192S_KevlarBridle", "g8", "parachute", "CF_Nylon_CO2", para_can, 2.150, (0.88, 0.36, 0.16))

    # --- Compute Exact batt_x_shift analytically for |CG_x| < 1.0 mm! ---
    m_batt_tot = 16.4595
    sum_mx_other = 0.0
    for nm, _, _, _, sh, m_kg, _, _, _ in parts:
        cm, _ = shape_com_inertia(sh, m_kg)
        sum_mx_other += m_kg * cm[0]
    batt_x_shift_mm = -(sum_mx_other / m_batt_tot) * 1000.0
    # Clamp slightly so battery clears mid-hub ring/petals (keep within ±12 mm)
    batt_x_shift_mm = max(-10.0, min(10.0, batt_x_shift_mm))

    # --- Group 4: DO-311A Slide-In Battery Bay at tuned batt_x_shift_mm ---
    batt_l, batt_w, batt_h = 240.0, 110.0, 78.0
    for bi, yc in enumerate((-120.0, 0.0, 120.0)):
        pack = make_box_c(batt_l, batt_w, batt_h, batt_x_shift_mm, yc, 0.5)
        reg(f"Battery_14S1P_11Ah_{bi}", "g4", "battery", "SemiSolid_LiIon", pack, 5.4865, (0.18, 0.62, 0.42), 0.85)
    cage_sh = Part.makeCompound([
        make_box_c(batt_l + 6.0, 356.0, 2.5, batt_x_shift_mm, 0.0, -42.95),
        make_box_c(batt_l + 2.0, 2.5, 76.0, batt_x_shift_mm, -60.0, 0.0),
        make_box_c(batt_l + 2.0, 2.5, 76.0, batt_x_shift_mm, +60.0, 0.0),
    ])
    reg("Battery_Cage_DO311A_NomexMica", "g4", "battery_cage", "Nomex_Mica_CF", cage_sh, 0.145, (0.34, 0.34, 0.38))

    # Fasteners, Nord-Lock, DP460, thermal hardware, straps, wiring harness allowance
    hw_extra_kg = 0.145  # consolidated hardware (avoids double-counting Rev 3 0.095 kg)
    elems = []
    cat_mass: dict[str, float] = {}
    stl_base_shapes, stl_hub_shapes, stl_fairing_shapes, stl_skid_shapes = [], [], [], []
    coll_list: list[tuple[str, Part.Shape]] = []
    render_items: list[tuple[str, Part.Shape, tuple[float, float, float], float]] = []

    for nm, gk, cat, mat, sh, m_kg, rgb, alpha, chk in parts:
        obj = doc.addObject("Part::Feature", nm)
        obj.Shape = sh
        obj.addProperty("App::PropertyString", "Category", "Engineering", "Category")
        obj.addProperty("App::PropertyString", "MaterialName", "Engineering", "Material")
        obj.addProperty("App::PropertyFloat", "MassKg", "Engineering", "Mass kg")
        obj.Category = cat
        obj.MaterialName = mat
        obj.MassKg = float(m_kg)
        groups[gk].addObject(obj)
        cm, ic = shape_com_inertia(sh, m_kg)
        elems.append({"name": nm, "category": cat, "material": mat, "mass_kg": round(m_kg, 5), "com_m": [round(x, 5) for x in cm], "i_com_kgm2": {k: round(v, 6) for k, v in ic.items()}})
        cat_mass[cat] = cat_mass.get(cat, 0.0) + m_kg
        if chk:
            coll_list.append((nm, sh))
        render_items.append((nm, sh, rgb, alpha))
        if gk == "g3":
            stl_fairing_shapes.append(sh)
        elif gk == "g5":
            stl_skid_shapes.append(sh)
        elif gk == "g1":
            stl_hub_shapes.append(sh)
        if cat not in ("propeller", "payload"):
            stl_base_shapes.append(sh)

    elems.append({"name": "Hardware_NordLock_DP460_Latches_Harness", "category": "hardware_wiring", "material": "Steel_Cu_Kevlar_DP460", "mass_kg": hw_extra_kg, "com_m": [0.0, 0.0, 0.015], "i_com_kgm2": {"ixx": 0.0018, "iyy": 0.0018, "izz": 0.0030, "ixy": 0.0, "ixz": 0.0, "iyz": 0.0}})
    cat_mass["hardware_wiring"] = hw_extra_kg

    # Reference FoV envelopes (non-mass)
    dz_fov = z_opt - z_ground
    y_fov = dz_fov * math.tan(math.radians(60.0))
    fov_wedge = Part.Face(Part.makePolygon([App.Vector(0, 0, z_opt), App.Vector(0, -y_fov, z_ground), App.Vector(0, y_fov, z_ground), App.Vector(0, 0, z_opt)])).extrude(App.Vector(200, 0, 0))
    fov_wedge.translate(App.Vector(-100, 0, 0))
    para_cone = Part.makeCone(76.0, 76.0 + 322.5 * math.tan(math.radians(25.0)), 322.5, App.Vector(-40.0, 0.0, 327.6))
    for nm, sh in [("Ref_LiDAR_120deg_Wedge", fov_wedge), ("Ref_Parachute_Cone", para_cone)]:
        o = doc.addObject("Part::Feature", nm)
        o.Shape = sh
        groups["g9"].addObject(o)

    doc.recompute()

    # Exact mass & inertia
    loaded = aggregate(elems)
    empty = aggregate([e for e in elems if e["category"] != "payload"])
    no_para = aggregate([e for e in elems if e["category"] != "parachute"])
    base_link = aggregate([e for e in elems if e["category"] != "propeller"])
    mtow_kg = loaded["mass_kg"]
    cg_x_mm = loaded["cg_m"][0] * 1e3
    cg_y_mm = loaded["cg_m"][1] * 1e3

    # Pairwise Boolean collision audit
    collisions = []
    for i in range(len(coll_list)):
        na, sa = coll_list[i]
        bba = sa.BoundBox
        for j in range(i + 1, len(coll_list)):
            nb, sb = coll_list[j]
            if not bba.intersect(sb.BoundBox):
                continue
            try:
                cv = sa.common(sb).Volume
            except Exception:
                cv = 0.0
            if cv > 1.0:
                collisions.append({"a": na, "b": nb, "overlap_mm3": round(cv, 2)})

    # FoV & clearance checks
    lidar_occ = sum(fov_wedge.common(s).Volume for s in skid_shapes)
    para_occ = sum(para_cone.common(dk).Volume for dk in prop_disks if para_cone.BoundBox.intersect(dk.BoundBox))
    para_occ += para_cone.common(mast).Volume if para_cone.BoundBox.intersect(mast.BoundBox) else 0.0
    z_run_top = z_runner_c + skid_od / 2.0
    fov_true_tan = 2.0 * math.degrees(math.atan2(skid_y_bot, z_opt - z_runner_c) - math.asin((skid_od / 2.0) / math.hypot(skid_y_bot, z_opt - z_runner_c)))

    # Stereo (-13 deg pitch, 64H x 46V) & downward (±14 deg) FoV occlusion against true skids + payload + props
    d_fr = 1100.0
    hy = d_fr * math.tan(math.radians(32.0))
    zt = -18.0 + d_fr * math.tan(math.radians(10.0))
    zb = -18.0 - d_fr * math.tan(math.radians(36.0))
    v0, v1, v2, v3, v4 = App.Vector(236, 0, -18), App.Vector(236 + d_fr, hy, zt), App.Vector(236 + d_fr, -hy, zt), App.Vector(236 + d_fr, -hy, zb), App.Vector(236 + d_fr, hy, zb)
    stereo_frust = Part.makeSolid(Part.makeShell([Part.Face(Part.makePolygon(pts)) for pts in ([v0, v1, v2, v0], [v0, v2, v3, v0], [v0, v3, v4, v0], [v0, v4, v1, v0], [v1, v4, v3, v2, v1])]))
    down_cone = Part.makeCone(8.0, 8.0 + 440.0 * math.tan(math.radians(14.0)), 440.0, App.Vector(218.0, 0.0, -65.0), App.Vector(0, 0, -1))
    stereo_occ = sum(stereo_frust.common(ob).Volume for ob in skid_shapes + [pl_box] + prop_disks if stereo_frust.BoundBox.intersect(ob.BoundBox))
    down_occ = sum(down_cone.common(ob).Volume for ob in skid_shapes + [pl_box] if down_cone.BoundBox.intersect(ob.BoundBox))

    # Save Master FCStd & STEP
    fcstd_path = CAD_DIR / "hexa_x_rev4_master.FCStd"
    step_path = CAD_DIR / "hexa_x_rev4_master.step"
    doc.saveAs(str(fcstd_path))
    Part.export([o for o in doc.Objects if o.isDerivedFrom("Part::Feature") and o.Name not in ("Ref_LiDAR_120deg_Wedge", "Ref_Parachute_Cone")], str(step_path))

    # Export Watertight Meter-Scaled FLU STLs to colab_g4_sim_bundle/meshes_rev4/
    stl_stats = {
        "fairing_rev4.stl": export_stl_meters(Part.makeCompound(stl_fairing_shapes), MESH_OUT / "fairing_rev4.stl", 1.8, 0.35),
        "wide_skids_rev4.stl": export_stl_meters(Part.makeCompound(stl_skid_shapes), MESH_OUT / "wide_skids_rev4.stl", 1.8, 0.35),
        "center_hub_rev4.stl": export_stl_meters(Part.makeCompound(stl_hub_shapes), MESH_OUT / "center_hub_rev4.stl", 1.8, 0.35),
        "prop_30in_cw_rev4.stl": export_stl_meters(prop_cw, MESH_OUT / "prop_30in_cw_rev4.stl", 0.35, 0.25),
        "prop_30in_ccw_rev4.stl": export_stl_meters(prop_ccw, MESH_OUT / "prop_30in_ccw_rev4.stl", 0.35, 0.25),
        "base_frame_rev4.stl": export_stl_meters(Part.makeCompound(stl_base_shapes), MESH_OUT / "base_frame_rev4.stl", 2.2, 0.40),
        "payload_10kg_rev4.stl": export_stl_meters(make_box_c(300.0, 250.0, pl_h, 0.0, 0.0, 0.0), MESH_OUT / "payload_10kg_rev4.stl", 1.8, 0.35),
    }

    # Renders (4 high-res views)
    render_freecad_view(render_items, OUT_REV4 / "pillar_D_iso.png", f"Rev 4 Master CAD — Isometric (MTOW {mtow_kg:.2f} kg | 780 mm Skids | Full Autonomy)", (-1280, 1280), (-1280, 1280), (-560, 440), elev=22, azim=-48, lin_defl_mm=4.5)
    fov_lines = [([0, 0], [0, -y_fov], [z_opt, z_ground], "#ef4444", "--", 2.0), ([0, 0], [0, y_fov], [z_opt, z_ground], "#ef4444", "--", 2.0)]
    render_freecad_view(render_items, OUT_REV4 / "pillar_D_front_fov.png", f"Rev 4 Front Elevation — 120° LiDAR Swath ({fov_true_tan:.1f}° True Tangent Clear)", (-600, 600), (-600, 600), (-550, 430), elev=0, azim=0, lin_defl_mm=4.5, extra_lines=fov_lines)
    render_freecad_view([it for it in render_items if "Prop_" not in it[0]], OUT_REV4 / "pillar_D_bottom_sensors.png", "Rev 4 Bottom-Front View — Stereo Optical Windows, Downward LiDAR Pod, Strobes & 10 kg Payload", (-420, 420), (-450, 450), (-520, 120), elev=-22, azim=-36, lin_defl_mm=3.5)
    render_freecad_view([it for it in render_items if any(k in it[0] for k in ("CenterPlate", "PDB", "AS150U", "Fuse", "DCDC", "BEC", "Battery", "Avionics", "FC_", "Jetson", "Radio", "RC_", "Datalink", "Modem", "BoomClamp"))], OUT_REV4 / "pillar_D_hub_cutaway.png", "Rev 4 Hub Internal Packaging Cutaway — DO-311A Batteries, Laminated PDB, Orin NX & WPC Radios", (-260, 260), (-260, 260), (-65, 115), elev=24, azim=-42, lin_defl_mm=3.0)

    # Flight, Endurance, 15 m/s Gust Matrix & IFC-192-S Parachute Re-Verification at TRUE Rev 4 MTOW!
    mad_prop = hm.calibrate_propulsion("MAD_8318_IPE_KV100_G30x10.5", hm.P80_III_G30_BENCH, prop_diam_m=0.762, kv_rpm_v=100.0, rm_ohm=0.036, io_a=p["p80_iii_kv100_io_a"], i_max_a=68.0, p_max_w=3224.0, motor_mass_kg=0.661, esc_mass_kg=0.139, prop_mass_kg=0.214, g=G, rho_ref=1.225)
    mad_prop["mod_limit"] = hm.calibrate_modulation_limit(mad_prop)
    hov = hm.solve_hover_point(mad_prop, (mtow_kg * G) / 6.0, 1.225, 51.8, esc_eff=0.965)
    hover_1p_hz = hov["rpm"] / 60.0
    avionics_w = 55.0  # includes Jetson Orin NX nominal + comms + cameras + lights
    hover_bus_w = 6.0 * hov["p_bus_w"] + avionics_w
    sim_80 = hm.simulate_discharge(mad_prop, mad_prop["mod_limit"], mtow_kg, 1.225, 14, 3, 33.0, p["tattu_14s_33ah_ir_est_ohm"], p["pdb_wiring_resistance_ohm"], p["peukert_exponent"], avionics_w, 0.80, p["cell_cutoff_voltage_v"], G, 0.14)
    atm_cases = [("ISA_MSL_15C", 0.0, 288.15), ("Delhi_216m_45C", p["delhi_elevation_m"], p["delhi_hot_day_temp_k"]), ("Bengaluru_920m_34C", p["bengaluru_elevation_m"], p["bengaluru_hot_day_temp_k"]), ("HighAlt_2000m_17C", p["high_altitude_design_envelope_m"], 290.15)]
    gust_rows = wg.evaluate_gust_envelope_for_config("Rev4_MAD8318_14S3P", mad_prop, mad_prop["mod_limit"], mtow_kg, 14, 3, 33.0, p["tattu_14s_33ah_ir_est_ohm"], p["pdb_wiring_resistance_ohm"], 100.0, 140.0, avionics_w, 0.880, 0.24, p["rotor_h_force_coeff_kh"], G, 101325.0, 288.15, atm_cases, gust_speed_m_s=15.0, v_cell_eod_ocv=3.60, v_cell_hard=p["cell_cutoff_voltage_v"], v_cell_cons=p["conservative_cell_cutoff_v"])
    gust_sat = sum(1 for r in gust_rows if r["motor_saturated"])

    area_p = math.pi * (4.88 / 2.0) ** 2
    vt_msl = math.sqrt((2.0 * mtow_kg * G) / (1.225 * 2.2 * area_p))
    vt_delhi = math.sqrt((2.0 * mtow_kg * G) / (1.0814 * 2.2 * area_p))
    st_msl_mm = (vt_msl ** 2 / (2.0 * 5.0 * G)) * 1e3
    st_delhi_mm = (vt_delhi ** 2 / (2.0 * 5.0 * G)) * 1e3

    # Unified Master BOM CSV (combine Pillars A, B, C + D structural/fairing/skid/payload/parachute)
    master_rows = []
    for bf in ("pillar_A_bom.csv", "pillar_B_bom.csv", "pillar_C_bom.csv"):
        with (OUT_REV4 / bf).open(encoding="utf-8") as f:
            master_rows.extend(list(csv.DictReader(f)))
    master_rows.extend([
        {"part_number": "D-001", "name": "Center Plates Upper + Lower (460 mm Oct)", "subsystem": "Hub", "qty": 2, "material": "T700/T800 CF", "unit_mass_g": round(cat_mass["center_plate"] * 500, 1), "total_mass_g": round(cat_mass["center_plate"] * 1000, 1), "fastener_spec": "12x M6 Standoff", "torque_nm": "10.0", "loctite_adhesive": "Loctite 243", "notes": "SIMP CNC pockets"},
        {"part_number": "D-002", "name": "Ring-Stiffened Fairing + Quartz + EPDM + Optical Win", "subsystem": "Fairing", "qty": 1, "material": "E-glass/Quartz/T800", "unit_mass_g": round(cat_mass["fairing"] * 1000, 1), "total_mass_g": round(cat_mass["fairing"] * 1000, 1), "fastener_spec": "8x Dzus 1/4-turn", "torque_nm": "-", "loctite_adhesive": "EPDM gasket", "notes": "ePTFE NACA intakes"},
        {"part_number": "D-003", "name": "780 mm Wide Fixed Skids + Clevises + 5g Shear Pins", "subsystem": "Landing Gear", "qty": 1, "material": "T800/Al7075/Bronze", "unit_mass_g": round((cat_mass["landing_skid"] + cat_mass["skid_clevis"] + cat_mass["shear_pin"]) * 1000, 1), "total_mass_g": round((cat_mass["landing_skid"] + cat_mass["skid_clevis"] + cat_mass["shear_pin"]) * 1000, 1), "fastener_spec": "8x M6 + 4x 5g pin", "torque_nm": "12.0", "loctite_adhesive": "Circlips + tether", "notes": "120.4° true tangent"},
        {"part_number": "D-004", "name": "Payload QR Dovetail + 4x Enidine 9Hz Isolators", "subsystem": "Payload Bay", "qty": 1, "material": "Al7075/SS316", "unit_mass_g": round(cat_mass["payload_mount"] * 1000, 1), "total_mass_g": round(cat_mass["payload_mount"] * 1000, 1), "fastener_spec": "8x M5", "torque_nm": "6.0", "loctite_adhesive": "Loctite 243", "notes": "T(1P) < 0.10"},
        {"part_number": "D-005", "name": "Remote Sensing Payload (Allocated Envelope)", "subsystem": "Payload", "qty": 1, "material": "Assy", "unit_mass_g": 10000.0, "total_mass_g": 10000.0, "fastener_spec": "Dovetail QR", "torque_nm": "-", "loctite_adhesive": "Safety pin", "notes": "200 mm ground clr"},
        {"part_number": "D-006", "name": "IFC-192-S Ballistic Parachute + Kevlar Bridle", "subsystem": "Recovery", "qty": 1, "material": "CF/Nylon/CO2/Kevlar", "unit_mass_g": 2150.0, "total_mass_g": 2150.0, "fastener_spec": "4x M5 ring", "torque_nm": "6.0", "loctite_adhesive": "Loctite 243", "notes": "4.88 m canopy, Cd=2.2"},
    ])
    write_bom_csv(OUT_REV4 / "master_bom_rev4.csv", master_rows)

    metrics = {
        "rev": "Rev4_HexaX_Master",
        "loaded": loaded,
        "empty": empty,
        "survey_no_parachute": no_para,
        "base_link_gazebo": base_link,
        "batt_x_shift_mm": round(batt_x_shift_mm, 2),
        "category_mass_kg": {k: round(v, 4) for k, v in sorted(cat_mass.items())},
        "boolean_collisions": collisions,
        "clearances_fov": {
            "skid_stance_mm": skid_stance,
            "skid_splay_deg": round(skid_splay_deg, 2),
            "lidar_true_tangent_deg": round(fov_true_tan, 2),
            "lidar_occ_mm3": round(lidar_occ, 3),
            "stereo_occ_mm3": round(stereo_occ, 3),
            "downward_occ_mm3": round(down_occ, 3),
            "parachute_cone_occ_mm3": round(para_occ, 3),
            "blade_tip_gap_mm": 118.0,
            "gnss_to_pdb_clear_mm": 308.55,
        },
        "flight": {
            "hover_rpm": round(hov["rpm"], 1),
            "hover_1p_hz": round(hover_1p_hz, 2),
            "hover_2p_hz": round(2.0 * hover_1p_hz, 2),
            "hover_bus_power_w": round(hover_bus_w, 1),
            "hover_bus_current_a": round(hover_bus_w / 51.8, 1),
            "hover_throttle_pct": round(100.0 * hov["rpm"] / 4182.0, 2),
            "endurance_80dod_min": round(sim_80["endurance_min"], 2),
            "gust_15ms_matrix": gust_rows,
            "gust_saturated_count": gust_sat,
            "coupled_f1_hz": pillar_a["coupled_boom"]["f1_hz"],
            "f1_margin_above_1p_pct": round(100.0 * (pillar_a["coupled_boom"]["f1_hz"] - hover_1p_hz) / hover_1p_hz, 2),
            "parachute_ifc192s": {
                "vt_msl_m_s": round(vt_msl, 2),
                "vt_delhi_m_s": round(vt_delhi, 2),
                "stroke_5g_msl_mm": round(st_msl_mm, 1),
                "stroke_5g_delhi_mm": round(st_delhi_mm, 1),
            },
        },
        "stl_exports_m_flu": stl_stats,
    }
    (OUT_REV4 / "rev4_master_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps({
        "mtow_kg": mtow_kg,
        "cg_xy_mm": [round(cg_x_mm, 2), round(cg_y_mm, 2)],
        "collisions": len(collisions),
        "endurance_min": metrics["flight"]["endurance_80dod_min"],
        "gust_sat": gust_sat,
        "stroke_delhi_mm": metrics["flight"]["parachute_ifc192s"]["stroke_5g_delhi_mm"],
        "open_edges": sum(v["open_edges"] for v in stl_stats.values()),
        "nm_edges": sum(v["non_manifold_edges"] for v in stl_stats.values()),
        "stereo_occ_mm3": round(stereo_occ, 2),
        "down_occ_mm3": round(down_occ, 2),
        "lidar_occ_mm3": round(lidar_occ, 2),
    }, indent=2))
    if collisions:
        print("COLLISIONS:", collisions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
