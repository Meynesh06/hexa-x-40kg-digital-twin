import os, re, json, math, struct, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

REPO = Path("/Users/deepkumar/Documents/hexa-x-40kg-digital-twin")

def banner(title):
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)

# ---------------------------------------------------------------------------
# 1. Inspect .FCStd files (ZIP + Document.xml + GuiDocument.xml + BRP counts)
# ---------------------------------------------------------------------------
banner("1. FREECAD .FCStd ARCHIVE INSPECTION")
for rel in [
    "cad/hexa_x_40kg_rev2.FCStd",
    "cad/hexa_x_40kg_rev2_disks_backup.FCStd",
    "cad/prop_30x105_ccw.FCStd",
    "cad/prop_30x105_cw.FCStd",
]:
    p = REPO / rel
    with zipfile.ZipFile(p, "r") as zf:
        names = zf.namelist()
        brps = [n for n in names if n.endswith(".brp")]
        doc_xml = ET.fromstring(zf.read("Document.xml"))
        objs = doc_xml.findall(".//Objects/Object")
        obj_data = doc_xml.findall(".//ObjectData/Object")
        groups = []
        props_info = []
        for od in obj_data:
            oname = od.attrib.get("name", "")
            for prop in od.findall(".//Property"):
                pname = prop.attrib.get("name", "")
                if pname == "Group":
                    links = [l.attrib.get("value") for l in prop.findall(".//Link")]
                    groups.append((oname, links))
                if pname == "SpinDirection":
                    sv = prop.find("String")
                    props_info.append((oname, sv.attrib.get("value") if sv is not None else "?"))
        # Check empty brps
        empty_brps = [n for n in brps if zf.getinfo(n).file_size == 0]
        # Parse visibility from GuiDocument.xml if present
        hidden_objs = []
        if "GuiDocument.xml" in names:
            gui_xml = ET.fromstring(zf.read("GuiDocument.xml"))
            for vp in gui_xml.findall(".//ViewProvider"):
                vname = vp.attrib.get("name", "")
                for pr in vp.findall(".//Property"):
                    if pr.attrib.get("name") == "Visibility":
                        b = pr.find("Bool")
                        if b is not None and b.attrib.get("value") == "false":
                            hidden_objs.append(vname)
        print(f"\n[{rel}] size={p.stat().st_size/1024:.1f} KB, zip_entries={len(names)}, objects={len(objs)}, brp_shapes={len(brps)}, empty_brps={len(empty_brps)}")
        if groups:
            for g, ls in groups:
                print(f"  Group {g}: {len(ls)} items -> {ls[:6]}{'...' if len(ls)>6 else ''}")
        if props_info:
            print(f"  SpinDirection props: {props_info}")
        if hidden_objs:
            print(f"  Hidden in GuiDocument: {hidden_objs}")
        # Inspect BRP solid/shell/face counts for standalone props
        if "prop_" in rel:
            for b in brps:
                txt = zf.read(b).decode("latin1", errors="ignore")
                # In OpenCASCADE BRep format, TShapes section starts with TShapes N
                m = re.search(r"TShapes\s+(\d+)", txt)
                n_solid = len(re.findall(r"(?m)^So$", txt))
                n_shell = len(re.findall(r"(?m)^Sh$", txt))
                n_face = len(re.findall(r"(?m)^Fa$", txt))
                print(f"  BRP {b}: size={len(txt)/1024:.1f} KB, TShapes={m.group(1) if m else '?'}, Solids={n_solid}, Shells={n_shell}, Faces={n_face}")

# ---------------------------------------------------------------------------
# 2. Inspect STEP files
# ---------------------------------------------------------------------------
banner("2. STEP B-REP EXCHANGE FILES")
for rel in [
    "cad/hexa_x_40kg_rev2.step",
    "cad/prop_30x105_ccw.step",
    "cad/prop_30x105_cw.step",
]:
    p = REPO / rel
    txt = p.read_text(encoding="latin1", errors="ignore")
    valid_hdr = "ISO-10303-21;" in txt[:200] and "END-ISO-10303-21;" in txt[-200:]
    n_solids = len(re.findall(r"MANIFOLD_SOLID_BREP\s*\(", txt))
    n_shells = len(re.findall(r"CLOSED_SHELL\s*\(", txt))
    n_open_shells = len(re.findall(r"OPEN_SHELL\s*\(", txt))
    n_faces = len(re.findall(r"ADVANCED_FACE\s*\(", txt))
    n_bspline_surf = len(re.findall(r"B_SPLINE_SURFACE", txt))
    # Extract solid names
    solid_names = re.findall(r"MANIFOLD_SOLID_BREP\s*\(\s*'([^']*)'", txt)
    # Extract CARTESIAN_POINTs for bounding box
    pts = re.findall(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*\)", txt)
    if pts:
        arr = np.array(pts, dtype=float)
        mn, mx = arr.min(axis=0), arr.max(axis=0)
        bb_str = f"X=[{mn[0]:.2f},{mx[0]:.2f}] Y=[{mn[1]:.2f},{mx[1]:.2f}] Z=[{mn[2]:.2f},{mx[2]:.2f}] mm"
    else:
        bb_str = "no points"
    print(f"\n[{rel}] size={p.stat().st_size/1024:.1f} KB, ISO_valid={valid_hdr}")
    print(f"  MANIFOLD_SOLID_BREP={n_solids}, CLOSED_SHELL={n_shells}, OPEN_SHELL={n_open_shells}, ADVANCED_FACE={n_faces}, B_SPLINE_SURFACE={n_bspline_surf}")
    print(f"  BBox (cartesian pts): {bb_str}")
    if len(solid_names) <= 10:
        print(f"  Solid names: {solid_names}")
    else:
        has_prop = [s for s in solid_names if "Prop" in s or "prop" in s]
        print(f"  Solid names count={len(solid_names)}, prop-named solids={has_prop}")

# ---------------------------------------------------------------------------
# 3. Inspect ALL Gazebo STL Meshes (Watertightness, Scale, Normals, Handedness)
# ---------------------------------------------------------------------------
banner("3. GAZEBO STL MESH VERIFICATION (METERS, FLU, WATERTIGHTNESS, HANDEDNESS)")
def load_stl(path: Path):
    data = path.read_bytes()
    # Check binary vs ASCII
    if len(data) >= 84:
        n_tri = struct.unpack("<I", data[80:84])[0]
        if 84 + 50 * n_tri == len(data):
            dt = np.dtype([
                ("normal", "<f4", (3,)),
                ("v", "<f4", (3, 3)),
                ("attr", "<u2"),
            ])
            arr = np.frombuffer(data, dtype=dt, offset=84)
            return arr["v"].astype(np.float64), arr["normal"].astype(np.float64), "binary"
    # fallback ASCII
    verts = []
    for m in re.finditer(r"vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", data.decode("latin1")):
        verts.append([float(m.group(1)), float(m.group(2)), float(m.group(3))])
    v = np.array(verts, dtype=np.float64).reshape(-1, 3, 3)
    return v, None, "ascii"

def analyze_stl(path: Path):
    tris, norms, fmt = load_stl(path)
    n_tri = len(tris)
    v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
    cross = np.cross(v1 - v0, v2 - v0)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    degen = int(np.sum(areas < 1e-12))
    # Signed volume = sum(v0 . (v1 x v2)) / 6
    signed_vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
    mn = tris.reshape(-1, 3).min(axis=0)
    mx = tris.reshape(-1, 3).max(axis=0)
    sz = mx - mn

    # Quantize vertices to 1e-6 m (1 micron) for topology/watertightness check
    q = np.round(tris.reshape(-1, 3) * 1e6).astype(np.int64)
    uniq, inv = np.unique(q, axis=0, return_inverse=True)
    idx = inv.reshape(-1, 3)
    # Directed half-edges
    e01 = np.stack([idx[:, 0], idx[:, 1]], axis=1)
    e12 = np.stack([idx[:, 1], idx[:, 2]], axis=1)
    e20 = np.stack([idx[:, 2], idx[:, 0]], axis=1)
    he = np.vstack([e01, e12, e20])
    # Undirected edge counts
    ue = np.sort(he, axis=1)
    _, ue_counts = np.unique(ue, axis=0, return_counts=True)
    boundary_edges = int(np.sum(ue_counts == 1))
    non_manifold_edges = int(np.sum(ue_counts > 2))
    # Check orientation consistency (directed edge appears once; opposite appears once)
    _, he_counts = np.unique(he, axis=0, return_counts=True)
    dup_dir_edges = int(np.sum(he_counts > 1))

    watertight = (boundary_edges == 0 and non_manifold_edges == 0 and dup_dir_edges == 0)
    print(f"\n[{path.name}] ({fmt}, {path.stat().st_size/1024:.1f} KB)")
    print(f"  Triangles={n_tri}, UniqueVerts={len(uniq)}, Degenerate={degen}")
    print(f"  BBox(m): X=[{mn[0]:.4f},{mx[0]:.4f}] Y=[{mn[1]:.4f},{mx[1]:.4f}] Z=[{mn[2]:.4f},{mx[2]:.4f}] | Size=({sz[0]:.4f}, {sz[1]:.4f}, {sz[2]:.4f}) m")
    print(f"  SignedVol={signed_vol:.6e} m^3 ({signed_vol*1e6:.2f} cm^3) | Watertight={watertight} (boundary={boundary_edges}, nonManifold={non_manifold_edges}, flippedDir={dup_dir_edges})")
    return tris

mesh_dir = REPO / "sim/hexa_x_10kg_india/meshes"
stl_data = {}
for fname in sorted(os.listdir(mesh_dir)):
    if fname.endswith(".stl"):
        stl_data[fname] = analyze_stl(mesh_dir / fname)

# Detailed propeller STL geometric verification (pitch handedness, chord, twist, Z-envelope)
print("\n--- Detailed Propeller STL Blade-Section Audit (vs BEMT stations) ---")
bemt = json.loads((REPO / "outputs/prop_30x105_stations.json").read_text())
stations = bemt["stations"]
for side in ["ccw", "cw"]:
    tris = stl_data[f"prop_30in_{side}.stl"]
    pts = tris.reshape(-1, 3)
    print(f"\nPropeller {side.upper()} (prop_30in_{side}.stl):")
    # Check span stations on +X blade and -X blade
    for r_m in [0.075, 0.15, 0.22, 0.30, 0.36]:
        mask = np.abs(pts[:, 0] - r_m) < 0.004
        sub = pts[mask]
        if len(sub) < 10:
            continue
        i_ymin = np.argmin(sub[:, 1])
        i_ymax = np.argmax(sub[:, 1])
        p_ymin, p_ymax = sub[i_ymin], sub[i_ymax]
        dy = p_ymax[1] - p_ymin[1]
        dz = p_ymax[2] - p_ymin[2]
        chord_est = math.hypot(dy, dz)
        # Pitch angle magnitude
        # For CCW (+Z spin): at +X blade, motion is +Y, so LE is at +Y (higher Z), TE is at -Y (lower Z) -> p_ymax.z > p_ymin.z
        # For CW (-Z spin): at +X blade, motion is -Y, so LE is at -Y (higher Z), TE is at +Y (lower Z) -> p_ymin.z > p_ymax.z
        if side == "ccw":
            lifts_up = p_ymax[2] > p_ymin[2]
            beta_deg = math.degrees(math.atan2(p_ymax[2] - p_ymin[2], p_ymax[1] - p_ymin[1]))
        else:
            lifts_up = p_ymin[2] > p_ymax[2]
            beta_deg = math.degrees(math.atan2(p_ymin[2] - p_ymax[2], p_ymax[1] - p_ymin[1]))
        # Find nearest BEMT station
        st = min(stations, key=lambda s: abs(s["r_m"] - r_m))
        print(f"  r={r_m*1000:5.1f}mm: chord_stl={chord_est*1000:5.1f}mm (BEMT {st['chord_m']*1000:5.1f}mm) | beta_stl={beta_deg:5.1f}deg (BEMT {st['twist_deg']:5.1f}deg) | z=[{sub[:,2].min()*1000:6.2f},{sub[:,2].max()*1000:6.2f}]mm | lifts_+Z={lifts_up}")
    # Where does z_max occur?
    imax_z = np.argmax(pts[:, 2])
    imin_z = np.argmin(pts[:, 2])
    print(f"  Global Z_max={pts[imax_z,2]*1000:.2f} mm at (x={pts[imax_z,0]*1000:.1f}, y={pts[imax_z,1]*1000:.1f}) mm")
    print(f"  Global Z_min={pts[imin_z,2]*1000:.2f} mm at (x={pts[imin_z,0]*1000:.1f}, y={pts[imin_z,1]*1000:.1f}) mm")

# ---------------------------------------------------------------------------
# 4. Inspect DXF Center Plates
# ---------------------------------------------------------------------------
banner("4. CNC DXF CENTER PLATE VERIFICATION")
for fname in ["center_plate_upper.dxf", "center_plate_lower.dxf"]:
    lines = (REPO / "cad/dxf" / fname).read_text().splitlines()
    lines = [l.strip() for l in lines]
    circles = []
    segs = []
    i = 0
    while i < len(lines) - 1:
        if lines[i] == "0" and lines[i+1] == "CIRCLE":
            cx = cy = r = None
            j = i + 2
            while j < len(lines) - 1 and lines[j] != "0":
                if lines[j] == "10": cx = float(lines[j+1])
                elif lines[j] == "20": cy = float(lines[j+1])
                elif lines[j] == "40": r = float(lines[j+1])
                j += 2
            circles.append((cx, cy, r))
            i = j
        elif lines[i] == "0" and lines[i+1] == "LINE":
            x0 = y0 = x1 = y1 = None
            j = i + 2
            while j < len(lines) - 1 and lines[j] != "0":
                if lines[j] == "10": x0 = float(lines[j+1])
                elif lines[j] == "20": y0 = float(lines[j+1])
                elif lines[j] == "11": x1 = float(lines[j+1])
                elif lines[j] == "21": y1 = float(lines[j+1])
                j += 2
            segs.append((x0, y0, x1, y1))
            i = j
        else:
            i += 1
    xs = [s[0] for s in segs] + [s[2] for s in segs]
    ys = [s[1] for s in segs] + [s[3] for s in segs]
    radii_counts = {}
    for _, _, r in circles:
        rk = round(r, 2)
        radii_counts[rk] = radii_counts.get(rk, 0) + 1
    # Check if any circles overlap each other!
    overlaps = []
    for a in range(len(circles)):
        for b in range(a+1, len(circles)):
            d = math.hypot(circles[a][0]-circles[b][0], circles[a][1]-circles[b][1])
            gap = d - (circles[a][2] + circles[b][2])
            if gap < 2.0:
                overlaps.append((a, b, round(gap, 2), circles[a], circles[b]))
    print(f"\n[{fname}] lines_entities={len(segs)}, circles={len(circles)}")
    if xs:
        print(f"  Outer polygon bbox: X=[{min(xs):.2f},{max(xs):.2f}] ({max(xs)-min(xs):.2f} mm), Y=[{min(ys):.2f},{max(ys):.2f}] ({max(ys)-min(ys):.2f} mm)")
    print(f"  Circle radii breakdown (r_mm: count): {dict(sorted(radii_counts.items()))}")
    print(f"  Circle-to-circle gaps < 2.0 mm: {len(overlaps)}")
    for ov in overlaps[:10]:
        print(f"    GAP={ov[2]} mm between c1={tuple(round(v,1) for v in ov[3])} and c2={tuple(round(v,1) for v in ov[4])}")

# Check if upper and lower DXFs are identical
u_txt = (REPO / "cad/dxf/center_plate_upper.dxf").read_text()
l_txt = (REPO / "cad/dxf/center_plate_lower.dxf").read_text()
print(f"\n  center_plate_upper.dxf == center_plate_lower.dxf ? {u_txt == l_txt}")

# ---------------------------------------------------------------------------
# 5. CalculiX FEM Deck Independent Mass/Volume & Analytical Audit
# ---------------------------------------------------------------------------
banner("5. CALCULIX FEM DECK INDEPENDENT PHYSICS & MESH AUDIT")
nodes = {}
elems = []
mass_elems = []
section = None
for line in (REPO / "cad/fem/arm_modal.inp").read_text().splitlines():
    ls = line.strip()
    if ls.startswith("*NODE"):
        section = "NODE"; continue
    elif ls.startswith("*ELEMENT") and "C3D8" in ls:
        section = "C3D8"; continue
    elif ls.startswith("*ELEMENT") and "MASS" in ls:
        section = "MASS"; continue
    elif ls.startswith("*"):
        section = None; continue
    if section == "NODE":
        p = [x.strip() for x in ls.split(",")]
        nodes[int(p[0])] = np.array([float(p[1]), float(p[2]), float(p[3])])
    elif section == "C3D8":
        p = [int(x.strip()) for x in ls.split(",")]
        elems.append(p[1:])
    elif section == "MASS":
        p = [int(x.strip()) for x in ls.split(",")]
        mass_elems.append(p[1])

# Compute exact volume of each C3D8 hex (split into 6 tets or Gauss 2x2x2)
gp = [-1.0/math.sqrt(3.0), 1.0/math.sqrt(3.0)]
total_vol = 0.0
neg_jac = 0
for enodes in elems:
    X = np.array([nodes[n] for n in enodes]) # (8, 3)
    # C3D8 local coords: (-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),(-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)
    xi_c = np.array([-1, 1, 1, -1, -1, 1, 1, -1], dtype=float)
    et_c = np.array([-1, -1, 1, 1, -1, -1, 1, 1], dtype=float)
    ze_c = np.array([-1, -1, -1, -1, 1, 1, 1, 1], dtype=float)
    ev = 0.0
    for xi in gp:
        for et in gp:
            for ze in gp:
                dN_dxi = 0.125 * xi_c * (1 + et_c * et) * (1 + ze_c * ze)
                dN_det = 0.125 * (1 + xi_c * xi) * et_c * (1 + ze_c * ze)
                dN_dze = 0.125 * (1 + xi_c * xi) * (1 + et_c * et) * ze_c
                J = np.vstack([dN_dxi, dN_det, dN_dze]) @ X
                detJ = np.linalg.det(J)
                if detJ <= 0:
                    neg_jac += 1
                ev += detJ
    total_vol += ev

rho = 1.58e-9 # tonne / mm^3
boom_mass_kg = total_vol * rho * 1000.0
tip_mass_kg = len(mass_elems) * 1.142708e-05 * 1000.0
analyt_vol = math.pi * (25.0**2 - 23.0**2) * 605.0
print(f"C3D8I Mesh: {len(nodes)} nodes, {len(elems)} hex elems, negative Gauss Jacobians={neg_jac}")
print(f"Mesh Volume={total_vol:.1f} mm^3 vs Analytical={analyt_vol:.1f} mm^3 (delta={(total_vol-analyt_vol)/analyt_vol*100:.2f}%)")
print(f"Boom Mass={boom_mass_kg:.4f} kg, Tip *MASS={tip_mass_kg:.4f} kg, Sum={boom_mass_kg+tip_mass_kg:.4f} kg")
# Analytical Euler-Bernoulli 1st bending frequency of cantilever with tip mass M
E = 135e9 # Pa
I = math.pi / 64.0 * (0.050**4 - 0.046**4)
L = 0.605
m_beam = boom_mass_kg
M_tip = tip_mass_kg
k_eb = 3.0 * E * I / (L**3)
f1_rayleigh = (1.0 / (2 * math.pi)) * math.sqrt(k_eb / (M_tip + 0.2357 * m_beam))
print(f"Analytical Euler-Bernoulli f1 (L=605mm, E=135GPa, M_tip={M_tip:.3f}kg) = {f1_rayleigh:.2f} Hz (CCX reported 58.29 Hz)")
# Check why arm_modal.dat had TOTAL EFFECTIVE MASS = 0.3649532E-02 -> Wait! 3.65 kg?!
# Check if C3D8I mass in CCX or tip mass: wait, 0.288 + 1.097 = 1.385 kg! Why did arm_modal.dat say 0.3649532E-02 (3.65 kg)?!
print(f"NOTE: arm_modal.dat reports TOTAL EFFECTIVE MASS = 3.6495 kg vs physical sum {boom_mass_kg+tip_mass_kg:.4f} kg (ratio = {3.649532/(boom_mass_kg+tip_mass_kg):.3f}x!)")

# Check static loads in arm_static.inp!
fx_sum = fy_sum = fz_sum = tx_sum = 0.0
in_cload = False
for line in (REPO / "cad/fem/arm_static.inp").read_text().splitlines():
    ls = line.strip()
    if ls.startswith("*CLOAD"):
        in_cload = True; continue
    elif ls.startswith("*"):
        in_cload = False; continue
    if in_cload and ls:
        p = [x.strip() for x in ls.split(",")]
        nid, dof, val = int(p[0]), int(p[1]), float(p[2])
        x, y, z = nodes[nid]
        if dof == 1: fx_sum += val
        elif dof == 2:
            fy_sum += val
            tx_sum += -z * val
        elif dof == 3:
            fz_sum += val
            tx_sum += y * val
print(f"arm_static.inp applied resultant: Fx={fx_sum:.2f} N, Fy={fy_sum:.2f} N, Fz={fz_sum:.2f} N, Tx={tx_sum/1000.0:.3f} N*m")
M_root_nm = math.hypot(fz_sum, fy_sum) * (L)
sigma_eb_mpa = (M_root_nm * 0.025 / I) / 1e6
defl_eb_mm = (math.hypot(fz_sum, fy_sum) * L**3 / (3 * E * I)) * 1000.0
print(f"Analytical at L=605mm: M_root={M_root_nm:.2f} N*m (vs 142.8 N*m @ L_ref=660mm), sigma_bend={sigma_eb_mpa:.2f} MPa, defl_EB={defl_eb_mm:.2f} mm (CCX: 37.54 MPa, 1.40 mm)")

# ---------------------------------------------------------------------------
# 6. Gazebo SDF + PX4 Params + Cross-Document Consistency
# ---------------------------------------------------------------------------
banner("6. GAZEBO SDF, PX4 PARAMS & CROSS-DOCUMENT AUDIT")
sdf_root = ET.parse(REPO / "sim/hexa_x_10kg_india/model.sdf").getroot()
world_root = ET.parse(REPO / "sim/worlds/india_monsoon_gust.sdf").getroot()
print("XML Parse: model.sdf OK, india_monsoon_gust.sdf OK")

# Check all mesh URIs in model.sdf
for uri_el in sdf_root.findall(".//mesh/uri"):
    uri = uri_el.text.strip()
    rel_mesh = uri.replace("model://", "sim/")
    exists = (REPO / rel_mesh).exists()
    print(f"  Mesh URI: {uri} -> exists={exists}")

# Check collision box bounds vs model pose & skids
model_el = sdf_root.find("model")
mpose = [float(x) for x in model_el.find("pose").text.split()]
print(f"  Model spawn pose Z = {mpose[2]:.4f} m (ground at body Z = {-mpose[2]:.4f} m)")
for col in sdf_root.findall(".//collision"):
    cname = col.attrib.get("name")
    cpose = [float(x) for x in col.find("pose").text.split()]
    csize = [float(x) for x in col.find(".//box/size").text.split()]
    zmin = cpose[2] - csize[2]/2.0
    zmax = cpose[2] + csize[2]/2.0
    pen = (-mpose[2]) - zmin
    print(f"  Collision '{cname}': Z=[{zmin:.4f}, {zmax:.4f}] m, XY=({csize[0]:.3f} x {csize[1]:.3f}) m | ground_penetration={pen*1000:+.2f} mm")

# Check total SDF mass and rotor poses vs PX4 params
base_mass = float(sdf_root.find(".//link[@name='base_link']/inertial/mass").text)
rotor_links = [l for l in sdf_root.findall(".//link") if l.attrib.get("name", "").startswith("rotor_")]
rotor_masses = [float(l.find("inertial/mass").text) for l in rotor_links]
print(f"  SDF Total Mass = {base_mass:.5f} + {sum(rotor_masses):.5f} = {base_mass+sum(rotor_masses):.5f} kg (target 40.8391 kg)")

# Parse PX4 params
px4 = {}
for line in (REPO / "sim/hexa_x_10kg_india.params").read_text().splitlines():
    ls = line.strip()
    if not ls or ls.startswith("#"): continue
    k, v = ls.split()[:2]
    px4[k] = float(v)

print("\n  Rotor-by-Rotor SDF (FLU) vs PX4 Params (FRD) Consistency:")
plugins = {int(p.find("motorNumber").text): p for p in sdf_root.findall(".//plugin") if p.find("motorNumber") is not None}
for i in range(6):
    rl = sdf_root.find(f".//link[@name='rotor_{i}']")
    rpose = [float(x) for x in rl.find("pose").text.split()]
    mesh_uri = rl.find(".//mesh/uri").text.strip().split("/")[-1]
    tdir = plugins[i].find("turningDirection").text.strip()
    # Convert FLU (x, y, z) -> FRD (x, -y, -z)
    frd_from_sdf = (rpose[0], -rpose[1], -rpose[2])
    px_p = (px4[f"CA_ROTOR{i}_PX"], px4[f"CA_ROTOR{i}_PY"], px4[f"CA_ROTOR{i}_PZ"])
    km_p = px4[f"CA_ROTOR{i}_KM"]
    dx, dy, dz = [frd_from_sdf[k] - px_p[k] for k in range(3)]
    mesh_matches_spin = (tdir in mesh_uri)
    km_matches_spin = (km_p > 0 and tdir == "cw") or (km_p < 0 and tdir == "ccw")
    print(f"    rotor_{i}: SDF_FLU=({rpose[0]:+.4f},{rpose[1]:+.4f},{rpose[2]:+.4f}) spin={tdir:3s} mesh={mesh_uri:16s} | PX4_FRD=({px_p[0]:+.4f},{px_p[1]:+.4f},{px_p[2]:+.4f}) KM={km_p:+.5f} | dFRD=({dx:+.4f},{dy:+.4f},{dz:+.4f}) | meshOK={mesh_matches_spin} kmOK={km_matches_spin}")
