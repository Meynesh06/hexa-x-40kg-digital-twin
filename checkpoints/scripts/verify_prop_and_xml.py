import json, re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

repo = Path("/Users/deepkumar/Documents/hexa-x-40kg-digital-twin")

bemt = json.loads((repo / "outputs/prop_30x105_stations.json").read_text())
print("=== BEMT STATIONS (20) ===")
for i, s in enumerate(bemt["stations"]):
    c = s["airfoil_coords_xy_norm"]
    r_mm = s["r_m"] * 1000
    ch_mm = s["chord_m"] * 1000
    tw = s["twist_deg"]
    print(f"st {i:2d}: r={r_mm:6.2f}mm c={ch_mm:5.2f}mm twist={tw:5.2f}deg npts={len(c)} p0=({c[0][0]:.3f},{c[0][1]:.4f}) p_mid=({c[len(c)//2][0]:.3f},{c[len(c)//2][1]:.4f}) p_end=({c[-1][0]:.3f},{c[-1][1]:.4f})")

data = (repo / "sim/hexa_x_10kg_india/meshes/prop_30in_ccw.stl").read_bytes()
dt = np.dtype([("n","<f4",(3,)),("v","<f4",(3,3)),("a","<u2")])
tris = np.frombuffer(data, dtype=dt, offset=84)["v"].astype(np.float64)
pts = tris.reshape(-1, 3) * 1000.0

print("\n=== CCW STL SPANWISE ENVELOPE (+X blade, every 20mm) ===")
print("  r_mm |   y_min   y_max      dy |   z_min   z_max      dz |  BEMT_c")
for r in range(20, 385, 20):
    m = np.abs(pts[:,0] - r) < 3.0
    sub = pts[m]
    if len(sub) == 0:
        continue
    st = min(bemt["stations"], key=lambda s: abs(s["r_m"]*1000 - r))
    print(f"{r:6.1f} | {sub[:,1].min():7.2f} {sub[:,1].max():7.2f} {sub[:,1].max()-sub[:,1].min():7.2f} | {sub[:,2].min():7.2f} {sub[:,2].max():7.2f} {sub[:,2].max()-sub[:,2].min():7.2f} | {st['chord_m']*1000:7.2f}")

print("\n=== XML / SVG / SDF / JSON / DOC LINK AUDIT ===")
for p in sorted(repo.glob("outputs/*.svg")):
    try:
        ET.parse(p)
        print(f"  SVG OK   : {p.name}")
    except Exception as e:
        print(f"  SVG FAIL : {p.name} -> {e}")

for p in sorted(repo.glob("sim/**/*.sdf")):
    try:
        ET.parse(p)
        print(f"  SDF OK   : {p.relative_to(repo)}")
    except Exception as e:
        print(f"  SDF FAIL : {p.relative_to(repo)} -> {e}")

broken = {}
for md in [repo/"README.md", repo/"REPORT.md", repo/"outputs/engineering_report_rev2.md", repo/"outputs/cad_fem_report_rev2.md", repo/"outputs/propeller_design_report.md"]:
    txt = md.read_text()
    cnt = 0
    for m in re.finditer(r"\]\(([^)]+)\)", txt):
        tgt = m.group(1)
        if tgt.startswith("http"):
            continue
        if tgt.startswith("file://"):
            fp = Path(tgt.replace("file://", "").split("#")[0])
            if not fp.exists():
                cnt += 1
        else:
            fp = (md.parent / tgt.split("#")[0]).resolve()
            if not fp.exists():
                cnt += 1
    broken[str(md.relative_to(repo))] = cnt
print("Broken markdown links by file:", broken)
