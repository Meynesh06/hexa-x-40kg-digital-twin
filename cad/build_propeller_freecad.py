#!/usr/bin/env python3
"""
Phase 3: Parametric FreeCAD 3D CW/CCW Propeller Loft Builder & Assembly Updater.

Reads 20 stations from outputs/prop_30x105_stations.json, lofts smooth closed
B-spline airfoil sections with quarter-chord pitch twist into a watertight 2-blade
CCW propeller solid, mirrors across the XZ plane for CW, verifies validity, exports:
  - cad/prop_30x105_ccw.FCStd & cad/prop_30x105_cw.FCStd
  - cad/prop_30x105_ccw.step  & cad/prop_30x105_cw.step
  - sim/hexa_x_10kg_india/meshes/prop_30in_ccw.stl (meters, FLU)
  - sim/hexa_x_10kg_india/meshes/prop_30in_cw.stl  (meters, FLU)
And updates cad/hexa_x_40kg_rev2.FCStd:
  - Places 3 CW + 3 CCW 3D lofted props matching PX4 Hexa-X (SYS_AUTOSTART=6001) in FLU:
      Motor 1 (Right,       270 deg): CW
      Motor 2 (Left,         90 deg): CCW
      Motor 3 (Front-Left,   30 deg): CW
      Motor 4 (Back-Right,  210 deg): CCW
      Motor 5 (Front-Right, 330 deg): CCW
      Motor 6 (Back-Left,   150 deg): CW
  - Hides old flat PropEnvelope_G30x105_* reference disks (kept for clearance audit)
  - Saves cad/hexa_x_40kg_rev2.FCStd
"""

from __future__ import annotations

import os
import sys

if "/Applications/FreeCAD.app/Contents/Resources/lib" not in sys.path:
    sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("FREECAD_USER_HOME", "/tmp/fc_home")

import FreeCAD as App
import Part
import MeshPart

import json
import math
from pathlib import Path

CAD_DIR = Path(__file__).resolve().parent
ROOT = CAD_DIR.parent
OUT_DIR = ROOT / "outputs"
MESH_DIR = ROOT / "sim" / "hexa_x_10kg_india" / "meshes"
MESH_DIR.mkdir(parents=True, exist_ok=True)


def make_station_wire_ccw(
    st: dict,
    *,
    r_override_mm: float | None = None,
    chord_scale: float = 1.0,
    twist_override_deg: float | None = None,
    tc_scale: float = 1.0,
    x_pivot: float = 0.25,
) -> Part.Wire:
    """
    Build closed smooth BSplineCurve airfoil wire at station radius r (mm) along +X.
    Handedness check for **CCW** rotor viewed from above (+Z up):
      - Blade extends along +X
      - CCW motion moves leading edge in **+Y** direction!
      - Positive pitch twist beta tilts LE UP (+Z) and TE DOWN (-Z)!
    Coordinate mapping from normalized airfoil (x_c in [0..1], y_c up):
      - Pitch axis at x_c = x_pivot (default 0.25 quarter-chord) -> local_y = (x_pivot - x_c) * c_mm
        (so LE x_c=0 is at +0.25*c in +Y; TE x_c=1 is at -0.75*c in -Y!)
      - local_z = y_c * c_mm * tc_scale (camber/suction side UP +Z!)
      - Pitch twist by +beta around +X? Check right-hand rule:
        Rotating (+Y -> +Z) is +angle around +X! So rotation around +X by +beta
        lifts LE (+Y) UP (+Z) and lowers TE (-Y) DOWN (-Z)! Exact CCW pitch!
    """
    r_mm = float(st["r_m"]) * 1000.0 if r_override_mm is None else r_override_mm
    c_mm = float(st["chord_m"]) * 1000.0 * chord_scale
    beta = math.radians(float(st["twist_deg"]) if twist_override_deg is None else twist_override_deg)
    cb, sb = math.cos(beta), math.sin(beta)

    pts = []
    coords = st["airfoil_coords_xy_norm"]
    for xc, yc in coords:
        ly = (x_pivot - float(xc)) * c_mm
        lz = float(yc) * c_mm * tc_scale
        # Rotate around +X by +beta (lifts +Y LE up toward +Z)
        py = ly * cb - lz * sb
        pz = ly * sb + lz * cb
        pts.append(App.Vector(r_mm, py, pz))

    bs = Part.BSplineCurve()
    bs.interpolate(pts, PeriodicFlag=False)
    e_airfoil = bs.toShape()
    if pts[0].distanceToPoint(pts[-1]) > 1e-4:
        e_te = Part.makeLine(pts[-1], pts[0])
        return Part.Wire([e_airfoil, e_te])
    return Part.Wire([e_airfoil])


def build_single_blade_ccw(stations: list[dict]) -> Part.Shape:
    wires = [make_station_wire_ccw(st) for st in stations]
    # Add clean root transition section completely inside the R = 22.5 mm hub boss
    w_root_in = make_station_wire_ccw(
        stations[0],
        r_override_mm=15.0,
        chord_scale=0.65,
        twist_override_deg=10.0,
        tc_scale=0.90,
        x_pivot=0.45,
    )
    # Smooth rounded tip cap closing right at exact R = 380.9 mm (D = 761.8 mm)
    w_tip_cap = make_station_wire_ccw(
        stations[-1],
        r_override_mm=380.9,
        chord_scale=0.45,
    )
    loft = Part.makeLoft([w_root_in] + wires + [w_tip_cap], True, True)
    return loft


def build_ccw_prop_solid(stations: list[dict]) -> Part.Shape:
    blade1 = build_single_blade_ccw(stations)
    blade2 = blade1.copy()
    blade2.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 180.0)

    # Central hub boss: 45 mm diameter, 12 mm thickness, 15 mm P80 shaft center bore + 4x M3/M4 bolt circle (R=15 mm)
    hub_outer = Part.makeCylinder(22.5, 12.0, App.Vector(0, 0, -6.0), App.Vector(0, 0, 1))
    bore_center = Part.makeCylinder(7.5, 14.0, App.Vector(0, 0, -7.0), App.Vector(0, 0, 1))
    bolts = []
    for k in range(4):
        ang = math.radians(45.0 + 90.0 * k)
        bolts.append(Part.makeCylinder(2.1, 14.0, App.Vector(15.0 * math.cos(ang), 15.0 * math.sin(ang), -7.0), App.Vector(0, 0, 1)))
    cutters = Part.makeCompound([bore_center] + bolts)
    prop_ccw = hub_outer.fuse(blade1).fuse(blade2).cut(cutters)
    prop_ccw = prop_ccw.removeSplitter()
    return prop_ccw


def export_stl_m(shape: Part.Shape, out_path: Path, lin_defl_mm: float = 1.5, ang_defl: float = 0.45) -> dict:
    # Tessellate in native mm first (avoids OCC Geom_TrimmedCurve bug on scaled periodic BSplines),
    # then scale the triangulated mesh by 1e-3 to meters (FLU)!
    mesh = MeshPart.meshFromShape(
        Shape=shape,
        LinearDeflection=lin_defl_mm,
        AngularDeflection=ang_defl,
        Relative=False,
    )
    mat = App.Matrix()
    mat.scale(0.001, 0.001, 0.001)
    mesh.transform(mat)
    mesh.write(str(out_path))
    bb = mesh.BoundBox
    return {
        "file": str(out_path.relative_to(ROOT)),
        "facets": int(mesh.CountFacets),
        "points": int(mesh.CountPoints),
        "is_solid": bool(mesh.isSolid()),
        "bbox_min_m": [round(bb.XMin, 4), round(bb.YMin, 4), round(bb.ZMin, 4)],
        "bbox_max_m": [round(bb.XMax, 4), round(bb.YMax, 4), round(bb.ZMax, 4)],
        "size_bytes": out_path.stat().st_size,
    }


def save_standalone_prop(name: str, shape: Part.Shape, fcstd_path: Path, step_path: Path) -> None:
    doc = App.newDocument(name)
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    doc.recompute()
    doc.saveAs(str(fcstd_path))
    Part.export([obj], str(step_path))
    App.closeDocument(doc.Name)


def main() -> None:
    data = json.loads((OUT_DIR / "prop_30x105_stations.json").read_text(encoding="utf-8"))
    stations = data["stations"]
    meta = json.loads((CAD_DIR / "assembly_metadata.json").read_text(encoding="utf-8"))

    print("=" * 80)
    print("PHASE 3: FREECAD 3D CW/CCW PROPELLER LOFT & ASSEMBLY INTEGRATION")
    print("=" * 80)

    prop_ccw = build_ccw_prop_solid(stations)
    # Mirror cleanly across the XZ plane (flip Y) to produce exact matching CW propeller!
    prop_cw = prop_ccw.mirror(App.Vector(0, 0, 0), App.Vector(0, 1, 0))

    # Validate solids
    ccw_valid = bool(prop_ccw.isValid() and prop_ccw.Volume > 0)
    cw_valid = bool(prop_cw.isValid() and prop_cw.Volume > 0)
    print(f"CCW Solid: valid={ccw_valid}, volume={prop_ccw.Volume/1e3:.2f} cm^3, bbox_x={prop_ccw.BoundBox.XMin:.1f}..{prop_ccw.BoundBox.XMax:.1f} mm")
    print(f"CW  Solid: valid={cw_valid}, volume={prop_cw.Volume/1e3:.2f} cm^3, bbox_x={prop_cw.BoundBox.XMin:.1f}..{prop_cw.BoundBox.XMax:.1f} mm")
    if not (ccw_valid and cw_valid):
        raise RuntimeError("One or both lofted propeller solids failed validity check!")

    # Export standalone FCStd & STEP
    ccw_fcstd = CAD_DIR / "prop_30x105_ccw.FCStd"
    cw_fcstd = CAD_DIR / "prop_30x105_cw.FCStd"
    ccw_step = CAD_DIR / "prop_30x105_ccw.step"
    cw_step = CAD_DIR / "prop_30x105_cw.step"
    save_standalone_prop("Prop_30x105_CCW", prop_ccw, ccw_fcstd, ccw_step)
    save_standalone_prop("Prop_30x105_CW", prop_cw, cw_fcstd, cw_step)

    # Export watertight Gazebo Harmonic STL meshes (meters, FLU)
    ccw_stl_info = export_stl_m(prop_ccw, MESH_DIR / "prop_30in_ccw.stl", lin_defl_mm=0.25, ang_defl=0.25)
    cw_stl_info = export_stl_m(prop_cw, MESH_DIR / "prop_30in_cw.stl", lin_defl_mm=0.25, ang_defl=0.25)
    print(f"[STL] prop_30in_ccw.stl: {ccw_stl_info['facets']} facets, solid={ccw_stl_info['is_solid']}, {ccw_stl_info['size_bytes']/1024:.1f} KB")
    print(f"[STL] prop_30in_cw.stl : {cw_stl_info['facets']} facets, solid={cw_stl_info['is_solid']}, {cw_stl_info['size_bytes']/1024:.1f} KB")

    # ------------------------------------------------------------------
    # Update Full Assembly hexa_x_40kg_rev2.FCStd with 3 CW + 3 CCW Props
    # ------------------------------------------------------------------
    assy_path = CAD_DIR / "hexa_x_40kg_rev2.FCStd"
    doc = App.openDocument(str(assy_path))

    # Remove previously inserted lofted props & group(s) if re-running (FreeCAD prefixes digit-leading names with '_')
    for obj in list(doc.Objects):
        if (
            obj.Name.startswith("Prop_30x105_")
            or "Lofted_Propellers" in obj.Name
            or "Lofted_Propellers" in getattr(obj, "Label", "")
        ):
            doc.removeObject(obj.Name)

    # Hide old flat placeholder disks inside 07_Clearance_Envelopes (keep intact for audit)
    for obj in doc.Objects:
        if obj.Name.startswith("PropEnvelope_G30x105_"):
            if hasattr(obj, "ViewObject") and obj.ViewObject is not None:
                obj.ViewObject.Visibility = False

    grp_props = doc.addObject("App::DocumentObjectGroup", "08_Lofted_Propellers")
    gm = meta["geometry_mm"]
    arm_r_mm = gm["arm_radius_mm"]   # 880.0 mm
    z_prop_mm = gm["z_prop_mm"]      # 154.0 mm

    # Exact PX4 Hexa-X (SYS_AUTOSTART=6001) mapping in true FLU (+X fwd, +Y left, +Z up):
    px4_motors = [
        ("M1_Right",       270.0, "CW"),
        ("M2_Left",         90.0, "CCW"),
        ("M3_FrontLeft",    30.0, "CW"),
        ("M4_BackRight",   210.0, "CCW"),
        ("M5_FrontRight",  330.0, "CCW"),
        ("M6_BackLeft",    150.0, "CW"),
    ]
    for k, (label, ang_deg, spin) in enumerate(px4_motors):
        ang = math.radians(ang_deg)
        mx = arm_r_mm * math.cos(ang)
        my = arm_r_mm * math.sin(ang)
        base_shape = prop_cw if spin == "CW" else prop_ccw
        s = base_shape.copy()
        # Slight visual phase offset so blades look dynamic & clear
        s.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 15.0 + 30.0 * k)
        s.translate(App.Vector(mx, my, z_prop_mm))
        obj = doc.addObject("Part::Feature", f"Prop_30x105_{label}_{spin}")
        obj.Shape = s
        obj.addProperty("App::PropertyString", "SpinDirection", "Propeller", "CW or CCW")
        obj.addProperty("App::PropertyString", "Category", "Engineering", "Subsystem category")
        obj.addProperty("App::PropertyString", "MassMode", "Engineering", "density or lumped")
        obj.addProperty("App::PropertyFloat", "MassKgOverride", "Engineering", "Exact datasheet mass (kg)")
        obj.SpinDirection = spin
        obj.Category = "lofted_propeller"
        obj.MassMode = "lumped"
        obj.MassKgOverride = 0.0
        grp_props.addObject(obj)

    doc.recompute()
    doc.saveAs(str(assy_path))
    print(f"[CAD] Updated {assy_path} with 3 CW + 3 CCW lofted 3D propellers (PX4 6001 FLU).")

    # Re-export full STEP assembly including the 6 lofted propellers (excluding reference envelopes)
    step_path = CAD_DIR / "hexa_x_40kg_rev2.step"
    step_objs = [
        o for o in doc.Objects
        if o.isDerivedFrom("Part::Feature") and getattr(o, "Category", "") != "reference_envelope"
    ]
    Part.export(step_objs, str(step_path))
    print(f"[CAD] Re-exported STEP assembly ({len(step_objs)} objects incl. 6 lofted props): {step_path}")
    App.closeDocument(doc.Name)

    # Save export summary JSON
    prop_meta = {
        "ccw_fcstd": str(ccw_fcstd.relative_to(ROOT)),
        "cw_fcstd": str(cw_fcstd.relative_to(ROOT)),
        "ccw_step": str(ccw_step.relative_to(ROOT)),
        "cw_step": str(cw_step.relative_to(ROOT)),
        "ccw_stl": ccw_stl_info,
        "cw_stl": cw_stl_info,
        "ccw_volume_cm3": round(prop_ccw.Volume / 1e3, 2),
        "cw_volume_cm3": round(prop_cw.Volume / 1e3, 2),
        "ccw_valid": ccw_valid,
        "cw_valid": cw_valid,
        "px4_flu_mapping": [
            {"motor": m[0], "azimuth_deg": m[1], "spin": m[2]} for m in px4_motors
        ],
    }
    (CAD_DIR / "propeller_cad_metadata.json").write_text(json.dumps(prop_meta, indent=2), encoding="utf-8")
    print("=" * 80)


if __name__ == "__main__":
    main()
