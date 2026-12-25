import FreeCAD
import Part
import Mesh
# Keep below FreeCAD: importing it deletes json, math and struct from this namespace.
import os, sys, json, math, struct

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

def bbox_dict(bb):
    return {
        "xmin": round(bb.XMin, 3), "xmax": round(bb.XMax, 3),
        "ymin": round(bb.YMin, 3), "ymax": round(bb.YMax, 3),
        "zmin": round(bb.ZMin, 3), "zmax": round(bb.ZMax, 3),
        "dx": round(bb.XLength, 3), "dy": round(bb.YLength, 3), "dz": round(bb.ZLength, 3),
    }

print("=== 1. FREECAD MAIN ASSEMBLY: cad/hexa_x_40kg_rev2.FCStd ===")
doc = FreeCAD.openDocument(os.path.join(REPO, "cad/hexa_x_40kg_rev2.FCStd"))
groups = {}
invalid_objs = []
non_closed_solids = []
part_shapes = []

for obj in doc.Objects:
    if obj.isDerivedFrom("App::DocumentObjectGroup"):
        groups[obj.Name] = [c.Name for c in obj.Group]
    if hasattr(obj, "Shape") and not obj.Shape.isNull():
        sh = obj.Shape
        valid = sh.isValid()
        solids = sh.Solids
        n_solids = len(solids)
        closed_all = all(s.isClosed() for s in solids) if solids else False
        vol_cm3 = sh.Volume / 1000.0 if n_solids > 0 else 0.0
        if not valid:
            invalid_objs.append(obj.Name)
        if n_solids > 0 and not closed_all:
            non_closed_solids.append(obj.Name)
        part_shapes.append((obj.Name, obj.Label, sh.ShapeType, n_solids, valid, closed_all, round(vol_cm3, 3), bbox_dict(sh.BoundBox)))

print(f"Total objects: {len(doc.Objects)}, Shape objects: {len(part_shapes)}")
print(f"Groups: {json.dumps(groups, indent=2)}")
print(f"Invalid shapes ({len(invalid_objs)}): {invalid_objs}")
print(f"Non-closed solid objects ({len(non_closed_solids)}): {non_closed_solids}")

total_solids = sum(x[3] for x in part_shapes)
print(f"Total solids across shape objects: {total_solids}")
for row in part_shapes:
    print(f"  {row[0]:32s} | {row[2]:10s} | solids={row[3]:2d} | valid={str(row[4]):5s} | closed={str(row[5]):5s} | vol={row[6]:10.2f} cm3 | z=[{row[7]['zmin']:7.1f}, {row[7]['zmax']:7.1f}] dx={row[7]['dx']:.1f} dy={row[7]['dy']:.1f}")

# Check clearances and interference among key physical groups
print("\n--- Interference / Clearance Checks in Main Assembly ---")
props = [obj for obj in doc.Objects if hasattr(obj, "Shape") and ("Prop_Lofted" in obj.Name or "Lofted" in obj.Name or obj.Name.startswith("Prop_30in"))]
clearance_disks = [obj for obj in doc.Objects if hasattr(obj, "Shape") and ("Clearance" in obj.Name or "Disk" in obj.Name)]
print("Prop objects found:", [p.Name for p in props])
print("Clearance disk objects found:", [p.Name for p in clearance_disks])

# Pairwise distance between lofted propellers
lofted_props = [obj for obj in doc.Objects if hasattr(obj, "Shape") and obj.Name.startswith("Prop_") and "Disk" not in obj.Name and "Clearance" not in obj.Name]
if not lofted_props:
    # check group 08_Lofted_Propellers
    for gname, members in groups.items():
        if "Prop" in gname or "Loft" in gname:
            lofted_props = [doc.getObject(m) for m in members if hasattr(doc.getObject(m), "Shape")]

print("Checking lofted props:", [p.Name for p in lofted_props])
if len(lofted_props) >= 2:
    min_pp = 1e9
    min_pair = None
    for i in range(len(lofted_props)):
        for j in range(i+1, len(lofted_props)):
            d = lofted_props[i].Shape.distToShape(lofted_props[j].Shape)[0]
            if d < min_pp:
                min_pp = d
                min_pair = (lofted_props[i].Name, lofted_props[j].Name)
    print(f"Min lofted prop-to-prop distance: {min_pp:.2f} mm between {min_pair}")

# Check lofted props vs all non-prop, non-clearance, non-motor-shaft parts
for p in lofted_props:
    for obj in doc.Objects:
        if obj is p or not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        if obj in lofted_props or obj in clearance_disks:
            continue
        if "Clearance" in obj.Name or "Disk" in obj.Name or "Envelope" in obj.Name:
            continue
        # Quick bbox reject with 5mm margin
        if p.Shape.BoundBox.intersect(obj.Shape.BoundBox):
            common = p.Shape.common(obj.Shape)
            if common.Volume > 1.0: # > 1 mm^3
                print(f"  [OVERLAP] {p.Name} intersects {obj.Name}: vol = {common.Volume:.2f} mm^3")
            else:
                d = p.Shape.distToShape(obj.Shape)[0]
                if d < 10.0:
                    print(f"  [CLOSE] {p.Name} to {obj.Name}: dist = {d:.2f} mm (vol overlap={common.Volume:.3f} mm^3)")

# Check GNSS mast vs props and power bus
gnss_objs = [obj for obj in doc.Objects if hasattr(obj, "Shape") and ("GNSS" in obj.Name or "RTK" in obj.Name or "Mast" in obj.Name)]
pdb_objs = [obj for obj in doc.Objects if hasattr(obj, "Shape") and ("PDB" in obj.Name or "Power" in obj.Name or "Battery" in obj.Name)]
print("GNSS objects:", [o.Name for o in gnss_objs])
for g in gnss_objs:
    for p in lofted_props:
        d = g.Shape.distToShape(p.Shape)[0]
        if d < 150:
            print(f"  GNSS {g.Name} to {p.Name}: {d:.2f} mm")
    for b in pdb_objs:
        d = g.Shape.distToShape(b.Shape)[0]
        print(f"  GNSS {g.Name} to {b.Name}: {d:.2f} mm")

# Check overall bounding box (excluding clearance envelopes)
non_env_shapes = [obj.Shape for obj in doc.Objects if hasattr(obj, "Shape") and not obj.Shape.isNull() and "Clearance" not in obj.Name and "Disk" not in obj.Name]
if non_env_shapes:
    comp = Part.makeCompound(non_env_shapes)
    print("Overall non-envelope assembly bbox (mm):", bbox_dict(comp.BoundBox))

FreeCAD.closeDocument(doc.Name)

print("\n=== 2. STEP ASSEMBLY: cad/hexa_x_40kg_rev2.step ===")
step_shape = Part.read(os.path.join(REPO, "cad/hexa_x_40kg_rev2.step"))
print(f"STEP ShapeType={step_shape.ShapeType}, Solids={len(step_shape.Solids)}, Valid={step_shape.isValid()}, Vol={step_shape.Volume/1000.0:.2f} cm3")
print("STEP bbox (mm):", bbox_dict(step_shape.BoundBox))
# Check if STEP contains lofted propellers (high face count per solid)
face_counts = sorted([len(s.Faces) for s in step_shape.Solids], reverse=True)
print("Top 10 solid face counts in hexa_x_40kg_rev2.step:", face_counts[:10])

print("\n=== 3. STANDALONE PROPELLERS (FCStd & STEP) ===")
for side in ["ccw", "cw"]:
    fc_path = os.path.join(REPO, f"cad/prop_30x105_{side}.FCStd")
    pdoc = FreeCAD.openDocument(fc_path)
    print(f"\n--- prop_30x105_{side}.FCStd ---")
    for obj in pdoc.Objects:
        if hasattr(obj, "Shape") and not obj.Shape.isNull():
            sh = obj.Shape
            solids = sh.Solids
            print(f"  Obj={obj.Name} Type={sh.ShapeType} Solids={len(solids)} Valid={sh.isValid()} Closed={all(s.isClosed() for s in solids) if solids else False} Vol={sh.Volume/1000.0:.3f} cm3 Faces={len(sh.Faces)} BBox={bbox_dict(sh.BoundBox)}")
            # Check handedness: sample section at x=+200 mm (blade 1 along +X? or +Y?)
            bb = sh.BoundBox
            axis = "X" if bb.XLength > bb.YLength else "Y"
            print(f"    Blade span axis: {axis}, span={max(bb.XLength, bb.YLength):.3f} mm (target 762.0 mm)")
            # Section cut at r = +200 mm along span axis to check pitch orientation
            # Sample the whole outline: its vertices all sit on the trailing edge
            r_test = 200.0
            if axis == "X":
                sec = sh.slice(FreeCAD.Vector(1,0,0), r_test)
                pts = [p for w in sec for p in w.discretize(Number=400)]
                if pts:
                    y_min_p = min(pts, key=lambda p: p.y)
                    y_max_p = max(pts, key=lambda p: p.y)
                    print(f"    Slice at x=+{r_test}mm: y_min={y_min_p.y:.2f} (z={y_min_p.z:.2f}), y_max={y_max_p.y:.2f} (z={y_max_p.z:.2f})")
                    # For CCW (+Z spin): at x=+200, velocity of blade is in +Y direction, so LE is at +Y (higher z), TE is at -Y (lower z)
                    # For CW (-Z spin): at x=+200, velocity of blade is in -Y direction, so LE is at -Y (higher z), TE is at +Y (lower z)
                    if side == "ccw":
                        ok = y_max_p.z > y_min_p.z
                    else:
                        ok = y_min_p.z > y_max_p.z
                    print(f"    Handedness check ({side.upper()} lifts +Z): {'PASS' if ok else 'FAIL'}")
            else:
                sec = sh.slice(FreeCAD.Vector(0,1,0), r_test)
                pts = [p for w in sec for p in w.discretize(Number=400)]
                if pts:
                    x_min_p = min(pts, key=lambda p: p.x)
                    x_max_p = max(pts, key=lambda p: p.x)
                    print(f"    Slice at y=+{r_test}mm: x_min={x_min_p.x:.2f} (z={x_min_p.z:.2f}), x_max={x_max_p.x:.2f} (z={x_max_p.z:.2f})")
                    # For CCW (+Z spin): at y=+200, blade moves in -X, so LE is -X (higher z)
                    if side == "ccw":
                        ok = x_min_p.z > x_max_p.z
                    else:
                        ok = x_max_p.z > x_min_p.z
                    print(f"    Handedness check ({side.upper()} lifts +Z): {'PASS' if ok else 'FAIL'}")
    FreeCAD.closeDocument(pdoc.Name)

    st_path = os.path.join(REPO, f"cad/prop_30x105_{side}.step")
    ssh = Part.read(st_path)
    print(f"  STEP prop_30x105_{side}.step: Solids={len(ssh.Solids)} Valid={ssh.isValid()} Closed={all(s.isClosed() for s in ssh.Solids) if ssh.Solids else False} Vol={ssh.Volume/1000.0:.3f} cm3 BBox={bbox_dict(ssh.BoundBox)}")

print("\n=== 4. GAZEBO STL MESHES ===")
mesh_dir = os.path.join(REPO, "sim/hexa_x_10kg_india/meshes")
for fname in sorted(os.listdir(mesh_dir)):
    if not fname.endswith(".stl"):
        continue
    fpath = os.path.join(mesh_dir, fname)
    m = Mesh.Mesh(fpath)
    bb = m.BoundBox
    print(f"  {fname:20s}: facets={m.CountFacets:7d}, pts={m.CountPoints:7d}, solid={m.isSolid()}, nonManifold={m.hasNonManifolds()}, selfInt={m.hasSelfIntersections()}, vol={m.Volume:.6e} m3")
    print(f"     bbox(m): x=[{bb.XMin:.4f},{bb.XMax:.4f}] y=[{bb.YMin:.4f},{bb.YMax:.4f}] z=[{bb.ZMin:.4f},{bb.ZMax:.4f}] size=({bb.XLength:.4f}, {bb.YLength:.4f}, {bb.ZLength:.4f})")

print("\n=== 5. DXF CENTER PLATES ===")
for fname in ["center_plate_upper.dxf", "center_plate_lower.dxf"]:
    fpath = os.path.join(REPO, "cad/dxf", fname)
    with open(fpath, "r") as f:
        lines = [l.strip() for l in f]
    entities = {}
    xs, ys = [], []
    for i in range(len(lines)-1):
        if lines[i] == "0" and lines[i+1] in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "POLYLINE", "SPLINE"):
            entities[lines[i+1]] = entities.get(lines[i+1], 0) + 1
        if lines[i] in ("10", "11"):
            try: xs.append(float(lines[i+1]))
            except: pass
        if lines[i] in ("20", "21"):
            try: ys.append(float(lines[i+1]))
            except: pass
    print(f"  {fname}: lines={len(lines)}, entities={entities}, x=[{min(xs):.2f},{max(xs):.2f}], y=[{min(ys):.2f},{max(ys):.2f}] (mm)")
