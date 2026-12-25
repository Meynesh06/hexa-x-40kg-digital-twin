#!/usr/bin/env python3
"""
Phase 1 & 4: Parametric FreeCAD Assembly Builder for Rev 2 Config 2 Hexa-X (40.84 kg MTOW).

Must be executed with FreeCAD's headless Python interpreter (`freecadcmd`).
Reads baseline dimensions and component masses directly from:
  - ./outputs/rev2_trade_results.json
  - ./research/bucket_8_rev2_upgrades.json (plus buckets 3-6 for datasheet masses)

Coordinate system:
  - FreeCAD internal units: millimeters (mm), FLU (+X forward, +Y left, +Z up)
  - Hub geometric center = [0, 0, 0] mm
  - Exported Gazebo STL meshes: scaled to meters (m) in FLU frame!

Outputs:
  - cad/hexa_x_40kg_rev2.FCStd
  - cad/hexa_x_40kg_rev2.step
  - cad/dxf/center_plate_upper.dxf
  - cad/dxf/center_plate_lower.dxf
  - sim/hexa_x_10kg_india/meshes/base_frame.stl   (meters, FLU)
  - sim/hexa_x_10kg_india/meshes/prop_30in.stl    (meters, FLU, centered at rotor hub)
  - sim/hexa_x_10kg_india/meshes/payload_10kg.stl (meters, FLU, centered at payload origin)
  - cad/assembly_metadata.json
"""

from __future__ import annotations

import os
import sys

# Ensure FreeCAD is initialized safely before stdlib imports (Init.py runs in __main__)
if "/Applications/FreeCAD.app/Contents/Resources/lib" not in sys.path:
    sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
os.environ.setdefault("FREECAD_USER_HOME", "/tmp/fc_home")

import FreeCAD as App
import Part
import Mesh
import MeshPart

import json
import math
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_PATH = Path(__file__).resolve()
CAD_DIR = SCRIPT_PATH.parent
ROOT = CAD_DIR.parent
OUT_DIR = ROOT / "outputs"
RES_DIR = ROOT / "research"
DXF_DIR = CAD_DIR / "dxf"
MESH_DIR = ROOT / "sim" / "hexa_x_10kg_india" / "meshes"

DXF_DIR.mkdir(parents=True, exist_ok=True)
MESH_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Load Baseline Engineering Specs
# ---------------------------------------------------------------------------
def load_specs() -> dict:
    trade = json.loads((OUT_DIR / "rev2_trade_results.json").read_text(encoding="utf-8"))
    cfg = next(c for c in trade["configs"] if c["config_id"] == trade["winner_config_id"])
    params = {}
    for fname in ["bucket_3.json", "bucket_4.json", "bucket_5.json", "bucket_6.json", "bucket_8_rev2_upgrades.json"]:
        data = json.loads((RES_DIR / fname).read_text(encoding="utf-8"))
        for entry in data["parameters"]:
            params[entry["name"]] = float(entry["value"])
    return {"trade": trade, "winner": cfg, "params": params}


# ---------------------------------------------------------------------------
# Geometry Helpers (mm)
# ---------------------------------------------------------------------------
def make_octagon_wire(flat_to_flat_mm: float, z_mm: float = 0.0) -> Part.Wire:
    """Regular octagon centered at (0, 0, z_mm) with flats parallel to X/Y axes."""
    r_in = flat_to_flat_mm / 2.0
    r_out = r_in / math.cos(math.pi / 8.0)
    pts = []
    for k in range(8):
        ang = math.radians(22.5 + 45.0 * k)
        pts.append(App.Vector(r_out * math.cos(ang), r_out * math.sin(ang), z_mm))
    pts.append(pts[0])
    return Part.makePolygon(pts)


def make_octagonal_plate(
    flat_to_flat_mm: float,
    thickness_mm: float,
    z_bottom_mm: float,
    relief_cutouts: bool = True,
    bolt_ring_r_mm: float = 212.0,
    bolt_angles_deg: list[float] | None = None,
    plate_type: str = "upper",
    skid_x_leg_mm: float = 125.0,
    skid_y_top_mm: float = 165.0,
) -> Part.Shape:
    """Create CNC-ready 4 mm octagonal CF center plate with weight-relief slots & bolt holes."""
    outer_face = Part.Face(make_octagon_wire(flat_to_flat_mm, z_bottom_mm))
    plate = outer_face.extrude(App.Vector(0, 0, thickness_mm))

    if relief_cutouts:
        cut_shapes = []
        # Standoff M6 mounting holes (12x) common to upper & lower plates
        if bolt_angles_deg:
            for ang_deg in bolt_angles_deg:
                ang = math.radians(ang_deg)
                cx = bolt_ring_r_mm * math.cos(ang)
                cy = bolt_ring_r_mm * math.sin(ang)
                cyl = Part.makeCylinder(
                    3.2,
                    thickness_mm + 2.0,
                    App.Vector(cx, cy, z_bottom_mm - 1.0),
                    App.Vector(0, 0, 1),
                )
                cut_shapes.append(cyl)

        if plate_type == "upper":
            # Upper plate: 6 outer + 6 mid lightening pockets with >= 18 mm webs, plus 24x boom-clamp M5 holes
            for ang_deg in [0.0, 60.0, 120.0, 180.0, 240.0, 300.0]:
                ang = math.radians(ang_deg)
                cx1, cy1 = 154.0 * math.cos(ang), 154.0 * math.sin(ang)
                cut_shapes.append(Part.makeCylinder(40.0, thickness_mm + 2.0, App.Vector(cx1, cy1, z_bottom_mm - 1.0)))
            for ang_deg in [30.0, 90.0, 150.0, 210.0, 270.0, 330.0]:
                ang = math.radians(ang_deg)
                cx2, cy2 = 104.0 * math.cos(ang), 104.0 * math.sin(ang)
                cut_shapes.append(Part.makeCylinder(24.0, thickness_mm + 2.0, App.Vector(cx2, cy2, z_bottom_mm - 1.0)))
            # Central cable-routing / thermal vent bore
            cut_shapes.append(Part.makeCylinder(44.0, thickness_mm + 2.0, App.Vector(0.0, 0.0, z_bottom_mm - 1.0)))
            # 6x boom-clamp M5 anchor bolt pattern (4x bolts per arm on upper plate only)
            for ang_deg in [30.0, 90.0, 150.0, 210.0, 270.0, 330.0]:
                ang = math.radians(ang_deg)
                ux, uy = math.cos(ang), math.sin(ang)
                vx, vy = -math.sin(ang), math.cos(ang)
                for rr in (180.0, 210.0):
                    for lat in (-22.0, 22.0):
                        cx = rr * ux + lat * vx
                        cy = rr * uy + lat * vy
                        if max(abs(cx), abs(cy)) < flat_to_flat_mm / 2.0 - 8.0 and (abs(cx) + abs(cy)) / math.sqrt(2.0) < flat_to_flat_mm / 2.0 - 8.0:
                            cyl = Part.makeCylinder(
                                2.6,
                                thickness_mm + 2.0,
                                App.Vector(cx, cy, z_bottom_mm - 1.0),
                                App.Vector(0, 0, 1),
                            )
                            cut_shapes.append(cyl)
        elif plate_type == "lower":
            # Lower plate: removes boom-clamp M5 holes; adds payload quick-release + landing-skid bolt patterns
            # Central cable-routing bore
            cut_shapes.append(Part.makeCylinder(42.0, thickness_mm + 2.0, App.Vector(0.0, 0.0, z_bottom_mm - 1.0)))
            # 4 cardinal weight-relief pockets (0, 90, 180, 270 deg)
            for ang_deg in [0.0, 90.0, 180.0, 270.0]:
                ang = math.radians(ang_deg)
                cx1, cy1 = 152.0 * math.cos(ang), 152.0 * math.sin(ang)
                cut_shapes.append(Part.makeCylinder(44.0, thickness_mm + 2.0, App.Vector(cx1, cy1, z_bottom_mm - 1.0)))
            # 4 diagonal weight-relief pockets (45, 135, 225, 315 deg) clear of payload & skid brackets
            for ang_deg in [45.0, 135.0, 225.0, 315.0]:
                ang = math.radians(ang_deg)
                cx2, cy2 = 138.0 * math.cos(ang), 138.0 * math.sin(ang)
                cut_shapes.append(Part.makeCylinder(30.0, thickness_mm + 2.0, App.Vector(cx2, cy2, z_bottom_mm - 1.0)))
            # 8x payload quick-release mount M5 holes (r = 2.75 mm) matching 160x140 dovetail flange
            payload_holes = [
                (-62.0, -52.0), (-62.0, 52.0), (62.0, -52.0), (62.0, 52.0),
                (-68.0, 0.0), (68.0, 0.0), (0.0, -58.0), (0.0, 58.0),
            ]
            for px, py in payload_holes:
                cut_shapes.append(Part.makeCylinder(2.75, thickness_mm + 2.0, App.Vector(px, py, z_bottom_mm - 1.0)))
            # 8x landing-skid top-bracket M6 holes (r = 3.3 mm): 2 bolts per leg bracket (dx = +-14 mm)
            for sx in (-1.0, 1.0):
                for sy in (-1.0, 1.0):
                    for dx in (-14.0, 14.0):
                        cut_shapes.append(
                            Part.makeCylinder(
                                3.3,
                                thickness_mm + 2.0,
                                App.Vector(sx * skid_x_leg_mm + dx, sy * skid_y_top_mm, z_bottom_mm - 1.0),
                            )
                        )
        else:
            raise ValueError(f"Unknown plate_type: {plate_type}")

        if cut_shapes:
            plate = plate.cut(Part.makeCompound(cut_shapes))
    return plate


def make_centered_box(lx: float, ly: float, lz: float, cx: float, cy: float, cz: float) -> Part.Shape:
    return Part.makeBox(lx, ly, lz, App.Vector(cx - lx / 2.0, cy - ly / 2.0, cz - lz / 2.0))


def make_tube_along_axis(
    p_start: App.Vector,
    direction: App.Vector,
    length_mm: float,
    od_mm: float,
    wall_mm: float,
) -> Part.Shape:
    d = App.Vector(direction)
    d.normalize()
    outer = Part.makeCylinder(od_mm / 2.0, length_mm, p_start, d)
    inner = Part.makeCylinder(od_mm / 2.0 - wall_mm, length_mm + 0.2, p_start - d * 0.1, d)
    return outer.cut(inner)


def make_solid_prop_blade_pair(diam_mm: float, chord_max_mm: float = 64.0, hub_r_mm: float = 34.0) -> Part.Shape:
    """Create realistic 2-blade tapered G30x10.5 propeller mesh centered at (0, 0, 0)."""
    r_tip = diam_mm / 2.0
    parts = []
    # Central hub spinner boss
    hub = Part.makeCylinder(hub_r_mm, 18.0, App.Vector(0, 0, -9.0), App.Vector(0, 0, 1))
    parts.append(hub)
    # 2 tapered blades along +X and -X with mild geometric pitch twist proxy
    for sign in (1.0, -1.0):
        # Root segment
        seg1 = make_centered_box(r_tip * 0.30, chord_max_mm * 0.72, 6.5, sign * (hub_r_mm + r_tip * 0.14), 0.0, 0.0)
        seg1.rotate(App.Vector(sign * (hub_r_mm + r_tip * 0.14), 0.0, 0.0), App.Vector(sign, 0, 0), 14.0)
        # Mid segment (widest chord)
        seg2 = make_centered_box(r_tip * 0.38, chord_max_mm, 5.2, sign * (hub_r_mm + r_tip * 0.44), 0.0, 0.0)
        seg2.rotate(App.Vector(sign * (hub_r_mm + r_tip * 0.44), 0.0, 0.0), App.Vector(sign, 0, 0), 9.5)
        # Outer tapered tip segment
        seg3 = make_centered_box(r_tip * 0.34, chord_max_mm * 0.62, 3.8, sign * (r_tip - r_tip * 0.17), 0.0, 0.0)
        seg3.rotate(App.Vector(sign * (r_tip - r_tip * 0.17), 0.0, 0.0), App.Vector(sign, 0, 0), 6.0)
        # Rounded tip cap
        tip_cap = Part.makeCylinder(chord_max_mm * 0.25, 3.6, App.Vector(sign * (r_tip - chord_max_mm * 0.25), 0.0, -1.8))
        parts.extend([seg1, seg2, seg3, tip_cap])
    return Part.makeCompound(parts)


def make_boom_clamp(
    angle_deg: float,
    r_inner_mm: float,
    clamp_len_mm: float,
    z_boom_mm: float,
    z_plate_top_mm: float,
    bore_d_mm: float = 50.0,
) -> Part.Shape:
    """7075-T6 dual-clamp bolted boom mount seated flush on upper center plate."""
    # Build in local X frame (boom along +X), then rotate around Z by angle_deg
    outer_od = 64.0
    saddle_h = (z_boom_mm - z_plate_top_mm) + outer_od / 2.0
    # Lower mounting flange block sitting flat on plate top (z_plate_top_mm)
    flange = Part.makeBox(
        clamp_len_mm,
        78.0,
        12.0,
        App.Vector(r_inner_mm, -39.0, z_plate_top_mm),
    )
    # Clamp housing block wrapping tube from plate top up to boom top
    body = Part.makeBox(
        clamp_len_mm,
        outer_od,
        saddle_h - 4.0,
        App.Vector(r_inner_mm, -outer_od / 2.0, z_plate_top_mm),
    )
    # Cylindrical top cap for clean aesthetics
    cap = Part.makeCylinder(
        outer_od / 2.0,
        clamp_len_mm,
        App.Vector(r_inner_mm, 0.0, z_boom_mm),
        App.Vector(1, 0, 0),
    )
    # Fuse clamp shell and drill 50.0 mm bore + clamping slit
    raw = flange.fuse(body).fuse(cap)
    bore = Part.makeCylinder(
        bore_d_mm / 2.0,
        clamp_len_mm + 4.0,
        App.Vector(r_inner_mm - 2.0, 0.0, z_boom_mm),
        App.Vector(1, 0, 0),
    )
    slit = Part.makeBox(
        clamp_len_mm + 4.0,
        2.5,
        outer_od / 2.0 + 4.0,
        App.Vector(r_inner_mm - 2.0, -1.25, z_boom_mm),
    )
    # Two transverse bolt ears (boss visual relief) along +X
    clamp = raw.cut(bore).cut(slit)
    # Rotate to Hexa-X azimuth
    clamp.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), angle_deg)
    return clamp


def add_part_object(
    doc: App.Document,
    name: str,
    shape: Part.Shape,
    group: App.DocumentObject,
    category: str,
    material: str,
    mass_mode: str,
    mass_kg_override: float = -1.0,
    density_kg_m3: float = 0.0,
    export_to_base_stl: bool = True,
    color: tuple[float, float, float] = (0.2, 0.22, 0.25),
) -> App.DocumentObject:
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = shape
    obj.addProperty("App::PropertyString", "Category", "Engineering", "Subsystem category")
    obj.addProperty("App::PropertyString", "MaterialName", "Engineering", "Assigned material")
    obj.addProperty("App::PropertyString", "MassMode", "Engineering", "density or lumped")
    obj.addProperty("App::PropertyFloat", "MassKgOverride", "Engineering", "Exact datasheet mass (kg)")
    obj.addProperty("App::PropertyFloat", "DensityKgM3", "Engineering", "Material density (kg/m3)")
    obj.addProperty("App::PropertyBool", "ExportBaseSTL", "Engineering", "Include in Gazebo base_frame.stl")
    obj.Category = category
    obj.MaterialName = material
    obj.MassMode = mass_mode
    obj.MassKgOverride = float(mass_kg_override)
    obj.DensityKgM3 = float(density_kg_m3)
    obj.ExportBaseSTL = bool(export_to_base_stl)
    group.addObject(obj)
    return obj


def export_plate_dxf(plate_shape: Part.Shape, z_face_mm: float, out_path: Path) -> None:
    """Export 2D CNC cutting profile (outer + all holes) as DXF using pure ASCII DXF R12 writer."""
    # Extract all edges lying on the flat horizontal face at z_face_mm
    edges_2d = []
    for edge in plate_shape.Edges:
        bb = edge.BoundBox
        if abs(bb.ZMin - z_face_mm) < 0.05 and abs(bb.ZMax - z_face_mm) < 0.05:
            edges_2d.append(edge)

    lines = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$INSUNITS",
        "70", "4",  # millimeters
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
    ]
    n_entities = 0
    for edge in edges_2d:
        curve_type = edge.Curve.__class__.__name__
        if curve_type == "Line" or curve_type == "LineSegment":
            v0 = edge.Vertexes[0].Point
            v1 = edge.Vertexes[1].Point
            lines.extend([
                "0", "LINE",
                "8", "CUT_PROFILE",
                "10", f"{v0.x:.4f}", "20", f"{v0.y:.4f}", "30", "0.0",
                "11", f"{v1.x:.4f}", "21", f"{v1.y:.4f}", "31", "0.0",
            ])
            n_entities += 1
        elif curve_type == "Circle" and edge.isClosed():
            c = edge.Curve.Location
            r = edge.Curve.Radius
            lines.extend([
                "0", "CIRCLE",
                "8", "CUT_HOLES",
                "10", f"{c.x:.4f}", "20", f"{c.y:.4f}", "30", "0.0",
                "40", f"{r:.4f}",
            ])
            n_entities += 1
        else:
            # Discretize any arc/curve cleanly
            pts = edge.discretize(Number=24)
            for i in range(len(pts) - 1):
                lines.extend([
                    "0", "LINE",
                    "8", "CUT_PROFILE",
                    "10", f"{pts[i].x:.4f}", "20", f"{pts[i].y:.4f}", "30", "0.0",
                    "11", f"{pts[i+1].x:.4f}", "21", f"{pts[i+1].y:.4f}", "31", "0.0",
                ])
                n_entities += 1
    lines.extend(["0", "ENDSEC", "0", "EOF", ""])
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"[DXF] Wrote {out_path.name}: {n_entities} entities (mm, R12 ASCII)")


def export_stl_meters(shape: Part.Shape, out_path: Path, linear_deflection_mm: float = 1.5, angular_deflection: float = 0.35) -> dict:
    """Tessellate each B-Rep solid in native mm, scale mesh by 1e-3 to meters (FLU), and write binary STL."""
    mat = App.Matrix()
    mat.scale(0.001, 0.001, 0.001)
    combined = Mesh.Mesh()
    solids = shape.Solids if shape.Solids else [shape]
    for sol in solids:
        m = MeshPart.meshFromShape(
            Shape=sol,
            LinearDeflection=linear_deflection_mm,
            AngularDeflection=angular_deflection,
            Relative=False,
        )
        m.transform(mat)
        combined.addMesh(m)
    combined.write(str(out_path))
    bb = combined.BoundBox
    return {
        "file": str(out_path.relative_to(ROOT)),
        "facets": int(combined.CountFacets),
        "points": int(combined.CountPoints),
        "is_solid": bool(combined.isSolid()),
        "bbox_min_m": [round(bb.XMin, 4), round(bb.YMin, 4), round(bb.ZMin, 4)],
        "bbox_max_m": [round(bb.XMax, 4), round(bb.YMax, 4), round(bb.ZMax, 4)],
        "size_bytes": out_path.stat().st_size,
    }


# ---------------------------------------------------------------------------
# Main Parametric Assembly Construction
# ---------------------------------------------------------------------------
def build_assembly() -> None:
    specs = load_specs()
    p = specs["params"]
    winner = specs["winner"]

    print("=" * 76)
    print(f"Building Parametric FreeCAD Assembly: {winner['label']}")
    print("=" * 76)

    # Key parametric dimensions (mm) from Rev 2 specs
    arm_r_mm = p["arm_radius_m"] * 1000.0             # 880.0 mm (1,760 mm wheelbase)
    prop_d_mm = p["g30x105_diameter_m"] * 1000.0      # 762.0 mm (G30x10.5)
    prop_r_mm = prop_d_mm / 2.0                       # 381.0 mm
    boom_od_mm = 50.0                                 # 50.0 mm OD T800 UD
    boom_wall_mm = 2.0                                # 2.0 mm wall

    plate_flat_mm = 460.0                             # ~440 mm class octagon (accommodates 3x 14S 33Ah packs + 12 standoffs)
    plate_thick_mm = 4.0                              # 4.0 mm T700/T800 CF plates
    plate_gap_mm = 90.0                               # 90.0 mm vertical spacing between inner faces
    z_lower_top = -plate_gap_mm / 2.0                 # -45.0 mm
    z_lower_bot = z_lower_top - plate_thick_mm        # -49.0 mm
    z_upper_bot = plate_gap_mm / 2.0                  # +45.0 mm
    z_upper_top = z_upper_bot + plate_thick_mm        # +49.0 mm

    clamp_r_in_mm = 165.0                             # Inner end of clamp block
    clamp_len_mm = 110.0                              # 110 mm clamp engagement length (to R=275 mm)
    z_boom_mm = 74.0                                  # Boom centerline (bottom = +49 mm flush on top plate!)
    boom_r_start_mm = 175.0                           # Boom starts 100 mm deep inside clamp

    motor_od_mm = 91.6                                # P80 III stator OD
    motor_h_mm = 43.0                                 # P80 III stator height
    motor_mount_t_mm = 6.0                            # CNC 7075-T6 motor plate thickness
    z_motor_bot_mm = z_boom_mm + boom_od_mm / 2.0 + 4.0  # +103.0 mm
    z_prop_mm = z_motor_bot_mm + motor_h_mm + 8.0     # +154.0 mm (prop hub plane)

    esc_l_mm, esc_w_mm, esc_h_mm = 86.1, 54.1, 24.0   # FLAME 100A 14S datasheet dims
    z_esc_center_mm = z_boom_mm - boom_od_mm / 2.0 - esc_h_mm / 2.0 - 3.0  # +34.0 mm (directly under boom/motor in downwash)

    # 3x Tattu 14S 33Ah semi-solid soft-packs (envelope est.: ~2.32 kg/L high-density pouch)
    batt_l_mm, batt_w_mm, batt_h_mm = 240.0, 112.0, 82.0
    batt_pitch_y_mm = 120.0                           # Y = -120, 0, +120 mm (8 mm thermal rib gap)
    z_batt_bot_mm = z_lower_top + 3.0                 # -42.0 mm (on 3 mm CF/foam tray)
    z_batt_center_mm = z_batt_bot_mm + batt_h_mm / 2.0  # -1.0 mm (5 mm air gap to upper plate!)

    # Payload & quick-release dovetail cradle
    pl_l_mm, pl_w_mm, pl_h_mm = 300.0, 250.0, 200.0   # 10 kg payload box (specified)
    z_pl_top_mm = -105.0                              # Dovetail mount spans -49 to -105 mm (56 mm)
    z_pl_center_mm = z_pl_top_mm - pl_h_mm / 2.0      # -205.0 mm (matches tuned Z_cg ≈ -30 mm!)
    z_pl_bot_mm = z_pl_top_mm - pl_h_mm               # -305.0 mm

    # Landing skids (Twin T-style 30 mm OD CF tubes)
    skid_od_mm = 30.0
    skid_tee_od_mm = 36.0
    skid_wall_mm = 2.0
    z_ground_mm = -505.0                              # Hub bottom (-49) -> ground (-505) = 456 mm >= 450 mm!
    skid_x_leg_mm = 125.0                             # Front & rear leg X stations (seated on 460 mm octagon)
    skid_y_top_mm = 165.0                             # Upper leg mount Y (24.9 mm inside octagon edge)
    skid_y_bot_mm = 295.0                             # Flared skid stance (590 mm wide track!)
    skid_runner_len_mm = 640.0                        # Horizontal runner length along X
    z_runner_center_mm = z_ground_mm + skid_tee_od_mm / 2.0  # -487.0 mm (tee collar bottom rests at exact z_ground_mm = -505.0 mm)

    # Avionics & GNSS Mast
    z_pdb_bot_mm = z_upper_top                        # +49.0 mm
    z_pdb_h_mm = 19.0                                 # Top of PDB/busbar = +68.0 mm (center = +58.5 mm)
    z_avio_tray_bot_mm = 112.0                        # Isolated tray above PDB on 4x wire-rope isolators
    z_avio_tray_top_mm = 115.0
    gnss_mast_top_mm = 355.0                          # 306 mm above top plate (+49 mm) >= 260 mm!
    gnss_crossbar_span_mm = 210.0                     # Dual Here4 RTK antenna spacing

    # PX4 Hexa-X angles (matches model.sdf motor 0..5 ordering: 30, 210, 90, 270, 150, 330 deg)
    # Prompt lists azimuths: 30, 90, 150, 210, 270, 330 (same set of 6 arms!)
    motor_azimuths_deg = [30.0, 210.0, 90.0, 270.0, 150.0, 330.0]

    # 12x Standoff angles avoiding battery corners (which sit near +/-55 deg, +/-125 deg)
    standoff_angles_deg = [15.0, 40.0, 75.0, 105.0, 140.0, 165.0, 195.0, 220.0, 255.0, 285.0, 320.0, 345.0]
    standoff_r_mm = 212.0

    # Create FreeCAD document
    doc = App.newDocument("hexa_x_40kg_rev2")
    grp_hub = doc.addObject("App::DocumentObjectGroup", "01_Center_Hub")
    grp_arms = doc.addObject("App::DocumentObjectGroup", "02_Booms_And_Propulsion")
    grp_batt = doc.addObject("App::DocumentObjectGroup", "03_Battery_Bay_14S3P")
    grp_avio = doc.addObject("App::DocumentObjectGroup", "04_Avionics_And_RTK_Mast")
    grp_pl = doc.addObject("App::DocumentObjectGroup", "05_Payload_And_Mount")
    grp_skids = doc.addObject("App::DocumentObjectGroup", "06_Landing_Skids")
    grp_ref = doc.addObject("App::DocumentObjectGroup", "07_Clearance_Envelopes")

    # ------------------------------------------------------------------
    # 1. Center Hub Structure
    # ------------------------------------------------------------------
    plate_upper = make_octagonal_plate(
        plate_flat_mm, plate_thick_mm, z_upper_bot, True, standoff_r_mm, standoff_angles_deg,
        plate_type="upper",
    )
    plate_lower = make_octagonal_plate(
        plate_flat_mm, plate_thick_mm, z_lower_bot, True, standoff_r_mm, standoff_angles_deg,
        plate_type="lower",
        skid_x_leg_mm=skid_x_leg_mm,
        skid_y_top_mm=skid_y_top_mm,
    )
    add_part_object(doc, "CenterPlate_Upper", plate_upper, grp_hub, "structure", "T700_T800_CF", "density", density_kg_m3=1580.0)
    add_part_object(doc, "CenterPlate_Lower", plate_lower, grp_hub, "structure", "T700_T800_CF", "density", density_kg_m3=1580.0)

    # 12x CNC 7075-T6 hollow aluminum standoffs (OD 14 mm, ID 8.4 mm for M6/M8 through-bolt)
    standoff_shapes = []
    for k, ang_d in enumerate(standoff_angles_deg):
        ang = math.radians(ang_d)
        cx, cy = standoff_r_mm * math.cos(ang), standoff_r_mm * math.sin(ang)
        st = make_tube_along_axis(App.Vector(cx, cy, z_lower_top), App.Vector(0, 0, 1), plate_gap_mm, 14.0, 2.8)
        standoff_shapes.append(st)
    add_part_object(
        doc, "Hub_Standoffs_12x", Part.makeCompound(standoff_shapes), grp_hub,
        "structure", "Al_7075_T6", "density", density_kg_m3=2810.0,
    )

    # ------------------------------------------------------------------
    # 2. 6x Dual-Clamp Boom Mounts, Booms, Motors, ESCs, Props
    # ------------------------------------------------------------------
    base_frame_shapes = [plate_upper, plate_lower, Part.makeCompound(standoff_shapes)]

    clamp_shapes = []
    boom_shapes = []
    motor_mount_shapes = []
    motor_shapes = []
    esc_shapes = []
    prop_env_shapes = []

    motor_mass_each = p["p80_iii_kv100_mass"]           # 0.649 kg
    esc_mass_each = p["flame_100a_14s_mass_kg"]         # 0.139 kg
    prop_mass_each = p["g30x105_assembly_mass_kg"]      # 0.214 kg

    for idx, ang_d in enumerate(motor_azimuths_deg):
        ang = math.radians(ang_d)
        ux, uy = math.cos(ang), math.sin(ang)
        dir_vec = App.Vector(ux, uy, 0.0)

        # Dual-clamp mount (pocketed 7075-T6 CNC, 125 g each)
        clamp = make_boom_clamp(ang_d, clamp_r_in_mm, clamp_len_mm, z_boom_mm, z_upper_top, boom_od_mm)
        clamp_shapes.append(clamp)
        add_part_object(
            doc, f"BoomClamp_{idx}", clamp, grp_arms,
            "clamp", "Al_7075_T6", "lumped", mass_kg_override=0.125, density_kg_m3=2810.0,
        )

        # 50x2.0 mm T800 UD boom tube (from R=175 to R=880 mm -> length 705 mm; plus end cap to 905 mm)
        boom_len = arm_r_mm - boom_r_start_mm + 25.0
        boom = make_tube_along_axis(
            App.Vector(boom_r_start_mm * ux, boom_r_start_mm * uy, z_boom_mm),
            dir_vec, boom_len, boom_od_mm, boom_wall_mm,
        )
        boom_shapes.append(boom)
        # Real T800 CF density 1,580 kg/m3 on exact hollow tube volume
        add_part_object(
            doc, f"Boom_T800_{idx}", boom, grp_arms,
            "boom", "T800_UD_CF", "density", density_kg_m3=1580.0,
        )

        # Lightweight pocketed CNC 7075-T6 Motor Mount Collar + Plate at R=880 mm (~0.095 kg realistic!)
        mx, my = arm_r_mm * ux, arm_r_mm * uy
        collar = make_tube_along_axis(
            App.Vector((arm_r_mm - 22.0) * ux, (arm_r_mm - 22.0) * uy, z_boom_mm),
            dir_vec, 44.0, 56.0, 3.0,
        )
        mm_plate_outer = Part.makeCylinder(
            50.0, 5.0,
            App.Vector(mx, my, z_motor_bot_mm - 5.0),
            App.Vector(0, 0, 1),
        )
        mm_bore_c = Part.makeCylinder(
            18.0, 7.0,
            App.Vector(mx, my, z_motor_bot_mm - 6.0),
            App.Vector(0, 0, 1),
        )
        mm_pockets = [mm_bore_c]
        for pk in range(6):
            pa = math.radians(pk * 60.0 + ang_d)
            mm_pockets.append(Part.makeCylinder(9.5, 7.0, App.Vector(mx + 34.0 * math.cos(pa), my + 34.0 * math.sin(pa), z_motor_bot_mm - 6.0)))
        mm_plate = mm_plate_outer.cut(Part.makeCompound(mm_pockets))
        motor_mount = collar.fuse(mm_plate)
        motor_mount_shapes.append(motor_mount)
        add_part_object(
            doc, f"MotorMount_{idx}", motor_mount, grp_arms,
            "motor_mount", "Al_7075_T6", "density", density_kg_m3=2810.0,
        )

        # P80 III KV100-class Stator Cylinder (lumped datasheet mass 0.649 kg)
        stator = Part.makeCylinder(
            motor_od_mm / 2.0, motor_h_mm,
            App.Vector(mx, my, z_motor_bot_mm),
            App.Vector(0, 0, 1),
        )
        motor_shapes.append(stator)
        add_part_object(
            doc, f"Motor_P80_{idx}", stator, grp_arms,
            "motor", "Motor_Assy", "lumped", mass_kg_override=motor_mass_each,
        )

        # FLAME 100A 14S ESC pod directly beneath motor mount (in downwash for 45C cooling)
        esc = make_centered_box(esc_l_mm, esc_w_mm, esc_h_mm, 0.0, 0.0, 0.0)
        esc.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ang_d)
        esc.translate(App.Vector((arm_r_mm - 18.0) * ux, (arm_r_mm - 18.0) * uy, z_esc_center_mm))
        esc_shapes.append(esc)
        add_part_object(
            doc, f"ESC_FLAME100A_{idx}", esc, grp_arms,
            "esc", "ESC_Assy", "lumped", mass_kg_override=esc_mass_each,
        )

        # G30x10.5 propeller clearance envelope disc (reference, NOT exported to base_frame.stl)
        disc = Part.makeCylinder(
            prop_r_mm, 16.0,
            App.Vector(mx, my, z_prop_mm - 8.0),
            App.Vector(0, 0, 1),
        )
        prop_env_shapes.append(disc)
        add_part_object(
            doc, f"PropEnvelope_G30x105_{idx}", disc, grp_ref,
            "reference_envelope", "Air_Clearance", "lumped", mass_kg_override=prop_mass_each,
            export_to_base_stl=False,
        )

        base_frame_shapes.extend([clamp, boom, motor_mount, stator, esc])

    # ------------------------------------------------------------------
    # 3. 14S3P Battery Bay (3x 33 Ah Semi-Solid Packs)
    # ------------------------------------------------------------------
    pack_mass_each = p["tattu_14s_33ah_pack_mass_kg"]  # 5.4865 kg
    tray_shapes = []
    # Lightweight 2.0 mm CF battery rail strips + anti-slip pads & carbon strap bars
    for y_off in (-batt_pitch_y_mm, 0.0, batt_pitch_y_mm):
        for y_rail in (-36.0, 36.0):
            rail = make_centered_box(batt_l_mm + 12.0, 18.0, 2.5, 0.0, y_off + y_rail, z_lower_top + 1.25)
            tray_shapes.append(rail)
    # 2x transverse retention strap bars across top of battery bank
    for x_strap in (-70.0, 70.0):
        strap_top = make_centered_box(16.0, 3.0 * batt_w_mm + 24.0, 2.0, x_strap, 0.0, z_batt_center_mm + batt_h_mm / 2.0 + 1.0)
        tray_shapes.append(strap_top)
    tray_compound = Part.makeCompound(tray_shapes)
    add_part_object(
        doc, "Battery_Trays_And_Straps", tray_compound, grp_batt,
        "battery_tray", "T700_T800_CF", "density", density_kg_m3=1580.0,
    )
    base_frame_shapes.append(tray_compound)

    for b_idx, y_off in enumerate((-batt_pitch_y_mm, 0.0, batt_pitch_y_mm)):
        pack = make_centered_box(batt_l_mm, batt_w_mm, batt_h_mm, 0.0, y_off, z_batt_center_mm)
        add_part_object(
            doc, f"Battery_14S_33Ah_{b_idx}", pack, grp_batt,
            "battery", "SemiSolid_LiIon", "lumped", mass_kg_override=pack_mass_each,
        )
        base_frame_shapes.append(pack)

    # ------------------------------------------------------------------
    # 4. Avionics Deck, PDB/DC Bus & Dual RTK GNSS Mast
    # ------------------------------------------------------------------
    pdb = make_centered_box(160.0, 140.0, z_pdb_h_mm, 0.0, 0.0, z_pdb_bot_mm + z_pdb_h_mm / 2.0)
    add_part_object(
        doc, "PDB_100A_DC_Bus", pdb, grp_avio,
        "pdb", "Copper_FR4_Assy", "lumped", mass_kg_override=0.380,
    )
    base_frame_shapes.append(pdb)

    # 4x hollow wire-rope isolator standoffs supporting lightweight 2.0 mm isolated avionics tray
    iso_shapes = []
    for ix in (-80.0, 80.0):
        for iy in (-80.0, 80.0):
            iso_shapes.append(
                make_tube_along_axis(App.Vector(ix, iy, z_upper_top), App.Vector(0, 0, 1), z_avio_tray_bot_mm - z_upper_top, 12.0, 2.0)
            )
    avio_tray = make_centered_box(190.0, 190.0, 2.0, 0.0, 0.0, z_avio_tray_bot_mm + 1.0)
    avio_struct = avio_tray.fuse(Part.makeCompound(iso_shapes))
    add_part_object(
        doc, "Avionics_Isolated_Tray", avio_struct, grp_avio,
        "avionics_tray", "T700_T800_CF", "density", density_kg_m3=1580.0,
    )
    base_frame_shapes.append(avio_struct)

    # Cube Orange+ centered over hub
    cube = make_centered_box(95.0, 44.0, 24.0, 0.0, 0.0, z_avio_tray_top_mm + 12.0)
    add_part_object(doc, "FC_Cube_Orange_Plus", cube, grp_avio, "avionics", "Electronics", "lumped", mass_kg_override=p["fc_cube_orange_plus_mass_kg"])

    # Jetson Orin NX (+Y balanced with RF links on -Y to keep Y_cg near 0!)
    orin = make_centered_box(103.0, 72.0, 30.0, 0.0, 56.0, z_avio_tray_top_mm + 15.0)
    add_part_object(doc, "Companion_Jetson_Orin_NX", orin, grp_avio, "avionics", "Electronics", "lumped", mass_kg_override=p["companion_orin_nx_mass_kg"])

    # RFD868ux-IND (866 MHz) and SIYI HM30 (5.8 GHz) placed opposite Orin NX for lateral balance
    rfd = make_centered_box(57.0, 30.0, 13.0, -35.0, -56.0, z_avio_tray_top_mm + 6.5)
    siyi = make_centered_box(70.0, 55.0, 16.0, 35.0, -56.0, z_avio_tray_top_mm + 8.0)
    add_part_object(doc, "Telemetry_RFD868ux_IND", rfd, grp_avio, "avionics", "Electronics", "lumped", mass_kg_override=p["telemetry_rfd868x_ind_mass_kg"])
    add_part_object(doc, "Datalink_SIYI_HM30", siyi, grp_avio, "avionics", "Electronics", "lumped", mass_kg_override=p["datalink_siyi_hm30_mass_kg"])
    base_frame_shapes.extend([cube, orin, rfd, siyi])

    # Dual RTK GNSS + Compass Mast (>= 260 mm above top plate, >= 250 mm from DC bus)
    mast_post = make_tube_along_axis(
        App.Vector(0.0, 0.0, z_avio_tray_top_mm),
        App.Vector(0, 0, 1),
        gnss_mast_top_mm - z_avio_tray_top_mm,
        14.0, 1.5,
    )
    mast_cross = make_tube_along_axis(
        App.Vector(0.0, -gnss_crossbar_span_mm / 2.0, gnss_mast_top_mm - 6.0),
        App.Vector(0, 1, 0),
        gnss_crossbar_span_mm,
        12.0, 1.5,
    )
    mast_assy = mast_post.fuse(mast_cross)
    add_part_object(doc, "GNSS_Dual_RTK_Mast", mast_assy, grp_avio, "gnss_mast", "T800_UD_CF", "density", density_kg_m3=1580.0)
    base_frame_shapes.append(mast_assy)

    gnss_puck_mass = p["gnss_dual_here4_mass_kg"] / 2.0
    for g_idx, gy in enumerate((-gnss_crossbar_span_mm / 2.0, gnss_crossbar_span_mm / 2.0)):
        puck = Part.makeCylinder(24.0, 16.0, App.Vector(0.0, gy, gnss_mast_top_mm), App.Vector(0, 0, 1))
        add_part_object(doc, f"GNSS_Here4_{g_idx}", puck, grp_avio, "avionics", "Electronics", "lumped", mass_kg_override=gnss_puck_mass)
        base_frame_shapes.append(puck)

    # ------------------------------------------------------------------
    # 5. 10 kg Quick-Release Payload Cradle & Box
    # ------------------------------------------------------------------
    dovetail_upper = make_centered_box(160.0, 140.0, 14.0, 0.0, 0.0, z_lower_bot - 7.0)
    iso_pl = []
    for ix in (-62.0, 62.0):
        for iy in (-52.0, 52.0):
            iso_pl.append(Part.makeCylinder(10.0, 28.0, App.Vector(ix, iy, z_lower_bot - 42.0), App.Vector(0, 0, 1)))
    dovetail_lower = make_centered_box(180.0, 150.0, 14.0, 0.0, 0.0, z_pl_top_mm + 7.0)
    pl_mount = dovetail_upper.fuse(Part.makeCompound(iso_pl)).fuse(dovetail_lower)
    add_part_object(
        doc, "Payload_QuickRelease_Mount", pl_mount, grp_pl,
        "payload_mount", "Al_7075_T6", "lumped", mass_kg_override=p["payload_mount_mass_kg"],
    )
    base_frame_shapes.append(pl_mount)

    payload_box = make_centered_box(pl_l_mm, pl_w_mm, pl_h_mm, 0.0, 0.0, z_pl_center_mm)
    add_part_object(
        doc, "Payload_10kg_Box", payload_box, grp_pl,
        "payload", "Payload_Assy", "lumped", mass_kg_override=10.0,
        export_to_base_stl=False,  # Exported separately as payload_10kg.stl!
    )

    # ------------------------------------------------------------------
    # 6. Twin T-Style 30 mm OD Carbon Landing Skids (30x1.5 mm CF + hollow clamps)
    # ------------------------------------------------------------------
    skid_wall_mm = 1.5
    skid_parts = []
    for s_idx, side_y in enumerate((-1.0, 1.0)):
        y_top = side_y * skid_y_top_mm
        y_bot = side_y * skid_y_bot_mm
        # 2x angled leg struts from lower plate mount brackets to bottom runner
        leg_shapes = []
        for x_leg in (-skid_x_leg_mm, skid_x_leg_mm):
            p0 = App.Vector(x_leg, y_top, z_lower_bot)
            p1 = App.Vector(x_leg, y_bot, z_runner_center_mm)
            dv = p1 - p0
            leg_len = dv.Length
            leg = make_tube_along_axis(p0, dv, leg_len, skid_od_mm, skid_wall_mm)
            # Lightweight hollow top CNC bracket collar
            brk = make_tube_along_axis(App.Vector(x_leg - 22.0, y_top, z_lower_bot - 14.0), App.Vector(1, 0, 0), 44.0, 36.0, 3.0)
            # Hollow bottom T-tee clamp collar (ID 30 mm)
            tee = make_tube_along_axis(App.Vector(x_leg - 24.0, y_bot, z_runner_center_mm), App.Vector(1, 0, 0), 48.0, skid_tee_od_mm, 3.0)
            leg_shapes.extend([leg, brk, tee])
        # Horizontal runner tube + lightweight rubber end-caps
        runner = make_tube_along_axis(
            App.Vector(-skid_runner_len_mm / 2.0, y_bot, z_runner_center_mm),
            App.Vector(1, 0, 0),
            skid_runner_len_mm,
            skid_od_mm,
            skid_wall_mm,
        )
        cap_f = make_tube_along_axis(App.Vector(skid_runner_len_mm / 2.0 - 12.0, y_bot, z_runner_center_mm), App.Vector(1, 0, 0), 22.0, 34.0, 2.5)
        cap_r = make_tube_along_axis(App.Vector(-skid_runner_len_mm / 2.0 - 10.0, y_bot, z_runner_center_mm), App.Vector(1, 0, 0), 22.0, 34.0, 2.5)
        # Lateral cross-tie strut between front & rear legs midway for rigidity
        mid_y = side_y * (0.5 * (skid_y_top_mm + skid_y_bot_mm))
        mid_z = 0.5 * (z_lower_bot + z_runner_center_mm)
        tie = make_tube_along_axis(
            App.Vector(-skid_x_leg_mm, mid_y, mid_z),
            App.Vector(1, 0, 0),
            2.0 * skid_x_leg_mm,
            20.0, 1.5,
        )
        skid_side = Part.makeCompound(leg_shapes + [runner, cap_f, cap_r, tie])
        add_part_object(
            doc, f"LandingSkid_{'Right' if side_y < 0 else 'Left'}", skid_side, grp_skids,
            "landing_skid", "T800_UD_CF", "density", density_kg_m3=1580.0,
        )
        skid_parts.append(skid_side)
        base_frame_shapes.append(skid_side)

    # Recompute document
    doc.recompute()

    # ------------------------------------------------------------------
    # Programmatic Clearance & Interference Verification
    # ------------------------------------------------------------------
    # 1. Adjacent rotor blade-tip gap
    min_center_dist = float("inf")
    for i in range(6):
        ai = math.radians(motor_azimuths_deg[i])
        for j in range(i + 1, 6):
            aj = math.radians(motor_azimuths_deg[j])
            d = math.hypot(arm_r_mm * (math.cos(ai) - math.cos(aj)), arm_r_mm * (math.sin(ai) - math.sin(aj)))
            min_center_dist = min(min_center_dist, d)
    blade_tip_gap_mm = min_center_dist - prop_d_mm
    blade_tip_gap_pct = 100.0 * blade_tip_gap_mm / prop_d_mm

    # 2. Prop-to-GNSS mast clearance (horizontal & 3D)
    gnss_max_r_mm = math.hypot(24.0, gnss_crossbar_span_mm / 2.0 + 24.0)
    prop_inner_tip_r_mm = arm_r_mm - prop_r_mm  # 499 mm
    prop_to_mast_gap_mm = prop_inner_tip_r_mm - gnss_max_r_mm

    # 3. Prop-to-hub outer plate clearance
    hub_circum_r_mm = (plate_flat_mm / 2.0) / math.cos(math.pi / 8.0)
    prop_to_hub_horiz_mm = prop_inner_tip_r_mm - hub_circum_r_mm

    # 4. GNSS antenna distance to main 100A+ DC busbar
    gnss_height_above_top_plate_mm = gnss_mast_top_mm - z_upper_top
    gnss_to_pdb_dist_mm = gnss_mast_top_mm - (z_pdb_bot_mm + z_pdb_h_mm)

    # 5. Ground clearance
    hub_ground_clearance_mm = z_lower_bot - z_ground_mm
    payload_ground_clearance_mm = z_pl_bot_mm - z_ground_mm

    clearances = {
        "wheelbase_mm": round(2.0 * arm_r_mm, 1),
        "arm_radius_mm": round(arm_r_mm, 1),
        "prop_diameter_mm": round(prop_d_mm, 1),
        "min_rotor_center_spacing_mm": round(min_center_dist, 1),
        "blade_tip_gap_mm": round(blade_tip_gap_mm, 1),
        "blade_tip_gap_pct_d": round(blade_tip_gap_pct, 2),
        "pass_blade_tip_gap_ge_115mm": blade_tip_gap_mm >= 115.0 and blade_tip_gap_pct >= 15.0,
        "prop_to_mast_radial_gap_mm": round(prop_to_mast_gap_mm, 1),
        "prop_to_hub_radial_gap_mm": round(prop_to_hub_horiz_mm, 1),
        "pass_prop_no_interference": prop_to_mast_gap_mm > 50.0 and prop_to_hub_horiz_mm > 50.0,
        "gnss_height_above_top_plate_mm": round(gnss_height_above_top_plate_mm, 1),
        "pass_gnss_height_ge_260mm": gnss_height_above_top_plate_mm >= 260.0,
        "gnss_to_dc_bus_dist_mm": round(gnss_to_pdb_dist_mm, 1),
        "pass_gnss_emi_ge_250mm": gnss_to_pdb_dist_mm >= 250.0,
        "hub_ground_clearance_mm": round(hub_ground_clearance_mm, 1),
        "pass_hub_clearance_ge_450mm": hub_ground_clearance_mm >= 450.0,
        "payload_ground_clearance_mm": round(payload_ground_clearance_mm, 1),
        "pass_payload_clearance_ge_150mm": payload_ground_clearance_mm >= 150.0,
    }

    print("\n--- CLEARANCE & INTERFERENCE VERIFICATION ---")
    for k, v in clearances.items():
        print(f"  {k:<36}: {v}")

    # ------------------------------------------------------------------
    # Save .FCStd, .STEP, .DXF, and Meter-Scaled FLU .STL Meshes
    # ------------------------------------------------------------------
    fcstd_path = CAD_DIR / "hexa_x_40kg_rev2.FCStd"
    step_path = CAD_DIR / "hexa_x_40kg_rev2.step"
    doc.saveAs(str(fcstd_path))
    print(f"\n[CAD] Saved FreeCAD document: {fcstd_path}")

    # Export all structural & component shapes (excluding air clearance disc envelopes) to STEP
    step_objs = [o for o in doc.Objects if o.isDerivedFrom("Part::Feature") and o.Category != "reference_envelope"]
    Part.export(step_objs, str(step_path))
    print(f"[CAD] Exported STEP assembly ({len(step_objs)} solids): {step_path}")

    # Export 2D CNC DXFs
    export_plate_dxf(plate_upper, z_upper_bot, DXF_DIR / "center_plate_upper.dxf")
    export_plate_dxf(plate_lower, z_lower_bot, DXF_DIR / "center_plate_lower.dxf")

    # Export Gazebo Harmonic STL meshes in meters (FLU)
    base_compound = Part.makeCompound(base_frame_shapes)
    base_stl_info = export_stl_meters(base_compound, MESH_DIR / "base_frame.stl", linear_deflection_mm=1.5, angular_deflection=0.35)

    prop_shape = make_solid_prop_blade_pair(prop_d_mm)
    prop_stl_info = export_stl_meters(prop_shape, MESH_DIR / "prop_30in.stl", linear_deflection_mm=1.0, angular_deflection=0.35)

    # Export payload_10kg.stl centered at its own origin (0,0,0) so SDF pose positions it cleanly
    pl_local = make_centered_box(pl_l_mm, pl_w_mm, pl_h_mm, 0.0, 0.0, 0.0)
    pl_stl_info = export_stl_meters(pl_local, MESH_DIR / "payload_10kg.stl", linear_deflection_mm=1.5, angular_deflection=0.35)

    print(f"[STL] base_frame.stl   : {base_stl_info['facets']} facets, {base_stl_info['size_bytes']/1024:.1f} KB, bbox_z={base_stl_info['bbox_min_m'][2]}..{base_stl_info['bbox_max_m'][2]} m")
    print(f"[STL] prop_30in.stl    : {prop_stl_info['facets']} facets, {prop_stl_info['size_bytes']/1024:.1f} KB")
    print(f"[STL] payload_10kg.stl : {pl_stl_info['facets']} facets, {pl_stl_info['size_bytes']/1024:.1f} KB")

    # Save metadata JSON for downstream inertia / FEM / SDF / report scripts
    meta = {
        "config_id": winner["config_id"],
        "config_label": winner["label"],
        "geometry_mm": {
            "arm_radius_mm": arm_r_mm,
            "wheelbase_mm": 2.0 * arm_r_mm,
            "prop_diameter_mm": prop_d_mm,
            "boom_od_mm": boom_od_mm,
            "boom_wall_mm": boom_wall_mm,
            "plate_flat_to_flat_mm": plate_flat_mm,
            "plate_thickness_mm": plate_thick_mm,
            "plate_inner_gap_mm": plate_gap_mm,
            "z_lower_bot_mm": z_lower_bot,
            "z_upper_top_mm": z_upper_top,
            "clamp_r_in_mm": clamp_r_in_mm,
            "clamp_length_mm": clamp_len_mm,
            "z_boom_mm": z_boom_mm,
            "z_motor_bot_mm": z_motor_bot_mm,
            "z_prop_mm": z_prop_mm,
            "z_esc_center_mm": z_esc_center_mm,
            "battery_pack_dims_mm_est": [batt_l_mm, batt_w_mm, batt_h_mm],
            "battery_pitch_y_mm": batt_pitch_y_mm,
            "z_batt_center_mm": z_batt_center_mm,
            "payload_dims_mm": [pl_l_mm, pl_w_mm, pl_h_mm],
            "z_payload_center_mm": z_pl_center_mm,
            "z_ground_mm": z_ground_mm,
            "skid_od_mm": skid_od_mm,
            "skid_wall_mm": skid_wall_mm,
            "skid_x_leg_mm": skid_x_leg_mm,
            "skid_y_top_mm": skid_y_top_mm,
            "skid_y_bot_mm": skid_y_bot_mm,
            "skid_runner_len_mm": skid_runner_len_mm,
            "gnss_mast_top_mm": gnss_mast_top_mm,
            "gnss_crossbar_span_mm": gnss_crossbar_span_mm,
            "motor_azimuths_deg": motor_azimuths_deg,
        },
        "clearances": clearances,
        "exports": {
            "fcstd": str(fcstd_path.relative_to(ROOT)),
            "step": str(step_path.relative_to(ROOT)),
            "dxf_upper": str((DXF_DIR / "center_plate_upper.dxf").relative_to(ROOT)),
            "dxf_lower": str((DXF_DIR / "center_plate_lower.dxf").relative_to(ROOT)),
            "stl_base": base_stl_info,
            "stl_prop": prop_stl_info,
            "stl_payload": pl_stl_info,
        },
        "notes": [
            "Tattu 14S 33 Ah soft-pack physical envelope (240 x 112 x 82 mm) is an engineering estimate matching 2.2-2.5 kg/L NMC/Si-C pouch density; bucket_8_rev2_upgrades.json lists exact mass (5.4865 kg) without LxWxH.",
            "Center plate flat-to-flat set to 460 mm (~440 mm class) to cleanly house 3x 14S 33 Ah packs plus 12x CNC perimeter standoffs with >= 12 mm clearance.",
        ],
    }
    meta_path = CAD_DIR / "assembly_metadata.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"[META] Wrote {meta_path}")
    print("=" * 76)


if __name__ == "__main__":
    build_assembly()
