#!/usr/bin/env python3
"""Blow air past the drawn drones with OpenFOAM and measure lift and drag, in place of the hand estimate.

    FreeCAD's python sleek/airflow.py --run wing car today sleeker swift    mesh and run these (any of the five); long
    FreeCAD's python sleek/airflow.py --report                        judge the tests and write sleek/results/airflow.{json,md}

FreeCAD's python is /Applications/FreeCAD.app/Contents/Resources/bin/python. OpenFOAM runs in Docker: colima start airflow.
The aircraft is halved down its middle. Its propellers are left out, and so is their wash. Hollow parts are filled, because the air
cannot flow through them. Raw results of every run are kept in sleek/results/airflow.json; the meshes stay in a Docker volume.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import importlib.util  # noqa: E402
import json  # noqa: E402
import math
import re
import shutil
import subprocess  # noqa: E402
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
S = json.loads((HERE / "airflow.json").read_text())
OUT = HERE / "results/airflow.json"
AIR = S["air"]
BOX = "airflow-run"                                      # the container


# ---------------------------------------------------------------- shapes: x along the wind, y left, z up, in m

FOLDER = {"today": "compact", "sleeker": "sleek", "swift": "swift"}
GROUPS = (("skids", ("skid_arm_left", "leg_cap_skid_left", "leg_guide_skid_left", "leg_skid_left", "leg_collar_skid_left", "leg_fairing_upper_skid_left", "leg_fairing_top_skid_left", "leg_fairing_lower_skid_left", "foot_skid_left", "runner_left", "runner_shoe_left")),
          ("swivels", ("cradle_front_left", "axle_front_left", "link_front_left", "servo_swivel_front_left", "bracket_front_left", "cover_servo_nose_front_left", "cover_servo_tail_front_left")), ("motors", ("cover_motor_front_left", "cover_motor_rear_left")),
          ("tail leg", ("leg_clamp_tail", "leg_guide_tail", "leg_tail", "leg_collar_tail", "leg_plate_tail", "leg_foam_tail", "foot_tail")),
          ("front legs", ("leg_clamp_front_left", "leg_guide_front_left", "leg_front_left", "leg_collar_front_left", "foot_front_left", "leg_fairing_upper_front_left", "leg_fairing_lower_front_left", "hinge_front_left", "hinge_strap_front_left", "servo_leg_left", "cover_hinge_left")),
          ("posts", ("mount_front_left", "mount_rear_left", "fairing_post_rear_left")),
          ("mounts", ("saddle_left_front", "saddle_left_rear", "saddle_middle_front", "saddle_middle_rear", "patch_saddle_left", "patch_saddle_middle", "pod_hanger", "cover_mount_left")),
          ("booms", ("boom_left", "backbone_rear")), ("tail", ("tailplane", "fin", "tail_saddle", "servo_tail")), ("motors", ("motor_front_left", "motor_rear_left")),
          ("sensor", ("payload", "sensor_nose", "sensor_tail")), ("parachute", ("parachute", "saddle_parachute")), ("body", ("pod",)))
AS_DRAWN = ("leg_clamp", "mount_", "saddle_", "patch_", "pod_hanger", "cover_mount", "hinge_", "tail_saddle", "cover_hinge", "skid_arm", "foot_skid", "cradle", "bracket")      # not to be filled


def hull(points):
    """The shape stretched over the points, as triangles facing outwards."""
    import numpy as np
    from scipy.spatial import ConvexHull
    p = np.unique(np.round(np.array(points, float), 4), axis=0)
    h = ConvexHull(p)
    out = []
    for tri, eq in zip(h.simplices, h.equations):
        a, b, c = p[tri]
        out.append((a, b, c) if np.dot(np.cross(b - a, c - a), eq[:3]) > 0 else (a, c, b))
    return out


def triangles(shape, fine=0.08):
    import numpy as np
    pts, tris = shape.tessellate(fine)
    p = np.array([tuple(q) for q in pts])
    return [tuple(p[list(t)]) for t in tris]


def drone(which):
    """{group: triangles in mm, x forward} of one half of a drawn drone, and what the report needs to know about it."""
    folder = FOLDER[which]
    spec = importlib.util.spec_from_file_location(folder, HERE.parent / folder / "build.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    places = b.balanced()[0]
    base = getattr(b, "base", b)
    seven, kit = base.seven, base.kit
    out = {"wing": triangles(seven.slab(seven.section(seven.CHORD), seven.NOSE_EDGE, -20, seven.SPAN / 2), 0.03)}
    skipped = []
    for name, part in kit.PARTS.items():
        group = next((g for g, starts in GROUPS if name.startswith(starts)), None)
        inside = which != "today" and name.startswith(("pod", "payload", "parachute", "saddle_parachute"))
        if not group or inside or name.startswith(("pod_frame", "saddle_body", "saddle_tail", "patch_saddle_body")):
            skipped.append(name)
            continue
        shape = part["shape"]
        if which == "swift" and name.startswith("motor_"):      # inside its cover, which is filled
            continue
        if group == "motors" and which != "swift":        # without its propeller
            top = base.HUBS[name[6:]]
            across, high = seven.cad("lift_motor_mm")
            shape = kit.rod(across / 2, top - base.UP * high, top)
        t = triangles(shape) if name.startswith(AS_DRAWN) or group == "motors" and which != "swift" else hull([p for tri in triangles(shape) for p in tri])
        out.setdefault(group, []).extend(t)
    if which != "today":
        smooth = b if which == "sleeker" else b.sleek
        whole = smooth.body(smooth.rings()[0][0], smooth.rings()[-1][0])
        whole.translate(kit.vec(places.get("shift", 0), 0, 0))
        out["body"] = triangles(whole)
    return out, skipped


def car():
    """The Ahmed body: 1.044 x 0.389 x 0.288 m, front edges rounded to 0.1 m, sloping back 0.222 m long. In mm, x forward, 50 mm above the road."""
    import FreeCAD  # noqa: F401
    import Part
    v = FreeCAD.Vector
    block = Part.makeBox(1044, 389, 288, v(-1044, -194.5, 50))
    front = [e for e in block.Edges if all(abs(p.Point.x) < 1e-6 for p in e.Vertexes)]
    block = block.makeFillet(100, front)
    a = math.radians(S["tests"]["car"]["slant_deg"])
    x0, z0 = -1044 + 222 * math.cos(a), 338.0
    cut = Part.Face(Part.makePolygon([v(x0, -300, z0), v(-1044, -300, z0 - 222 * math.sin(a)), v(-1200, -300, z0 - 222 * math.sin(a)), v(-1200, -300, 400), v(x0, -300, 400), v(x0, -300, z0)])).extrude(v(0, 600, 0))
    return {"car": triangles(block.cut(cut), 0.2)}


def section():
    """A slice of a NACA 0012 wing with a closed back edge, its quarter point at the origin. mm, x forward."""
    c = 1000 * S["tests"]["wing"]["chord"]
    pts = []
    for i in range(121):
        x = (1 - math.cos(math.pi * i / 120)) / 2
        pts.append((x, 0.6 * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)))
    import numpy as np
    out = []
    for (a, h), (b, k) in zip(pts, pts[1:]):
        for s in (1, -1):
            p = [np.array([c * (0.25 - u), y, s * c * w]) for u, w in ((a, h), (b, k)) for y in (-20, 120)]
            out += [(p[0], p[1], p[3]), (p[0], p[3], p[2])]
    return {"wing": out}


def write_stl(groups, path):
    with open(path, "w") as f:
        for name, tris in groups.items():
            f.write(f"solid {name.replace(' ', '_')}\n")
            for tri in tris:
                f.write(" facet normal 0 0 0\n  outer loop\n" + "".join(f"   vertex {-p[0] / 1000:.7f} {p[1] / 1000:.7f} {p[2] / 1000:.7f}\n" for p in tri) + "  endloop\n endfacet\n")
            f.write(f"endsolid {name.replace(' ', '_')}\n")


# ---------------------------------------------------------------- OpenFOAM's files

HEAD = "FoamFile {{ version 2.0; format ascii; class {}; object {}; }}\n"


def case_files(names, kind):
    """Every input file of a run. kind: drone, car or wing."""
    n = [x.replace(" ", "_") for x in names]
    base, level = S["mesh"]["coarsest"], S["mesh"]["surface_levels"]
    speed, nu = (S["tests"]["car"]["speed"], S["tests"]["car"]["viscosity_m2_s"]) if kind == "car" else (AIR["speed"], AIR["viscosity_m2_s"])
    lo, hi, shift = {"drone": ((-3.52, 0, -3.52), (6.4, 3.52, 3.52), 0), "car": ((-4.8, 0, 0), (8.0, 2.4, 2.4), 0), "wing": ((-3.52, 0, -3.52), (6.4, 0.08, 3.52), 1)}[kind]
    if shift:
        base /= 2
    cells = [max(1, round((b - a) / base)) for a, b in zip(lo, hi)]
    x = [f"({p[0]} {p[1]} {p[2]})" for p in ((lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]), (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]), (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]), (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2]))]
    side = "symmetry" if kind == "wing" else "patch"
    floor = "road { type wall; faces ((0 3 2 1)); }" if kind == "car" else "under { type patch; faces ((0 3 2 1)); }"
    block = f"""scale 1; vertices ({' '.join(x)}); blocks (hex (0 1 2 3 4 5 6 7) ({' '.join(map(str, cells))}) simpleGrading (1 1 1)); edges ();
boundary (front {{ type patch; faces ((0 4 7 3)); }} back {{ type patch; faces ((1 2 6 5)); }} {floor} over {{ type patch; faces ((4 5 6 7)); }}
middle {{ type symmetry; faces ((0 1 5 4)); }} side {{ type {side}; faces ((3 7 6 2)); }});"""
    lev = lambda g: " ".join(str(v - shift) for v in level.get(g, level["default"]))  # noqa: E731
    patches = " ".join(f"{m} {{ level ({lev(g) if kind != 'car' else '5 6'}); patchInfo {{ type wall; }} }}" for g, m in zip(names, n))
    near = {"drone": "((0.012 5) (0.05 4) (0.22 3))", "car": "((0.03 5) (0.12 4) (0.4 3))", "wing": "((0.012 4) (0.05 3) (0.22 2))"}[kind]
    wake = {"drone": "min (-0.7 0 -0.35); max (2.2 1.35 0.35);", "car": "min (-0.3 0 0); max (2.6 0.45 0.6);", "wing": "min (-0.3 -1 -0.15); max (1.5 1 0.15);"}[kind]
    spot = {"drone": "(-2.013 1.517 1.533)", "car": "(-2.013 1.517 1.533)", "wing": "(-2.013 0.0413 1.533)"}[kind]
    snappy = f"""castellatedMesh true; snap true; addLayers true;
geometry {{ shape.stl {{ type triSurfaceMesh; name shape; regions {{ {' '.join(f'{m} {{ name {m}; }}' for m in n)} }} }} wake {{ type box; {wake} }} }}
castellatedMeshControls {{ maxLocalCells 4000000; maxGlobalCells 9000000; minRefinementCells 10; maxLoadUnbalance 0.1; nCellsBetweenLevels 3; resolveFeatureAngle 25; allowFreeStandingZoneFaces true; locationInMesh {spot};
 features ({{ file "shape.eMesh"; level {6 - shift}; }}); refinementSurfaces {{ shape {{ level ({5 - shift} {6 - shift}); regions {{ {patches} }} }} }}
 refinementRegions {{ shape {{ mode distance; levels {near}; }} wake {{ mode inside; levels ((1e15 {3 - shift})); }} }} }}
snapControls {{ nSmoothPatch 3; tolerance 2.0; nSolveIter 60; nRelaxIter 5; nFeatureSnapIter 10; implicitFeatureSnap false; explicitFeatureSnap true; multiRegionFeatureSnap false; }}
addLayersControls {{ relativeSizes true; layers {{ "({'|'.join(n)}{'|road' if kind == 'car' else ''})" {{ nSurfaceLayers {S['mesh']['layers']}; }} }} expansionRatio 1.25; finalLayerThickness 0.4; minThickness 0.08; nGrow 0; featureAngle 150; slipFeatureAngle 30; nRelaxIter 5;
 nSmoothSurfaceNormals 1; nSmoothNormals 3; nSmoothThickness 10; maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 40; nRelaxedIter 20; }}
meshQualityControls {{ maxNonOrtho 65; maxBoundarySkewness 20; maxInternalSkewness 4; maxConcave 80; minVol 1e-14; minTetQuality 1e-16; minArea -1; minTwist 0.02; minDeterminant 0.001; minFaceWeight 0.05; minVolRatio 0.01; minTriangleTwist -1; nSmoothScale 4; errorReduction 0.75; relaxed {{ maxNonOrtho 75; }} }}
mergeTolerance 1e-6;"""
    T = S["turbulence"]
    k = 1.5 * (T["intensity"] * speed) ** 2
    w = k / (T["viscosity_ratio"] * nu)
    walls = f"\"({'|'.join(n)})\""
    ground = {q: "" for q in ("U", "p", "k", "omega", "nut")}
    if kind == "car":
        ground = {"U": f"road {{ type fixedValue; value uniform ({speed} 0 0); }}", "p": "road { type zeroGradient; }", "k": f"road {{ type kqRWallFunction; value uniform {k}; }}", "omega": f"road {{ type omegaWallFunction; value uniform {w}; }}", "nut": "road { type nutUSpaldingWallFunction; value uniform 0; }"}
    far = "\"(front|back|under|over" + ("" if kind == "wing" else "|side") + ")\""
    mirror = "middle { type symmetry; }" + (" side { type symmetry; }" if kind == "wing" else "")
    field = lambda cls, name, dim, inside, away, wall: HEAD.format(cls, name) + f"dimensions {dim}; internalField uniform {inside}; boundaryField {{ #includeEtc \"caseDicts/setConstraintTypes\"\n {far} {{ {away} }} {walls} {{ {wall} }} {ground[name]} {mirror} }}"  # noqa: E731
    wind = "(#calc \"$speed*cos($angle*0.017453292519943295)\" 0 #calc \"$speed*sin($angle*0.017453292519943295)\")"
    fields = {
        "0.orig/U": HEAD.format("volVectorField", "U") + f"#include \"wind\"\ndimensions [0 1 -1 0 0]; internalField uniform $wind; boundaryField {{ #includeEtc \"caseDicts/setConstraintTypes\"\n {far} {{ type freestreamVelocity; freestreamValue uniform $wind; }} {walls} {{ type noSlip; }} {ground['U']} {mirror} }}",
        "0.orig/p": field("volScalarField", "p", "[0 2 -2 0 0]", 0, "type freestreamPressure; freestreamValue uniform 0;", "type zeroGradient;"),
        "0.orig/k": field("volScalarField", "k", "[0 2 -2 0 0]", k, f"type inletOutlet; inletValue uniform {k}; value uniform {k};", f"type kqRWallFunction; value uniform {k};"),
        "0.orig/omega": field("volScalarField", "omega", "[0 0 -1 0 0]", w, f"type inletOutlet; inletValue uniform {w}; value uniform {w};", f"type omegaWallFunction; value uniform {w};"),
        "0.orig/nut": field("volScalarField", "nut", "[0 2 -1 0 0]", k / w, "type calculated; value uniform 0;", "type nutUSpaldingWallFunction; value uniform 0;")}
    del wind
    forces = " ".join(f"f_{m} {{ type forces; libs (forces); patches ({m}); rho rhoInf; rhoInf 1; CofR (0 0 0); writeControl timeStep; writeInterval 1; log false; }}" for m in n)
    control = HEAD.format("dictionary", "controlDict") + f"application simpleFoam; startFrom latestTime; startTime 0; stopAt endTime; endTime END; deltaT 1; writeControl timeStep; writeInterval END; purgeWrite 1; writeFormat binary; writePrecision 8; timeFormat general; timePrecision 6; runTimeModifiable false; functions {{ {forces} yPlus1 {{ type yPlus; libs (fieldFunctionObjects); writeControl writeTime; }} }}"
    return {**fields, "system/controlDict.in": control, "system/blockMeshDict": HEAD.format("dictionary", "blockMeshDict") + block, "system/snappyHexMeshDict": HEAD.format("dictionary", "snappyHexMeshDict") + snappy,
            "system/surfaceFeatureExtractDict": HEAD.format("dictionary", "surfaceFeatureExtractDict") + "shape.stl { extractionMethod extractFromSurface; includedAngle 150; subsetFeatures { nonManifoldEdges no; openEdges yes; } writeObj no; }",
            "system/decomposeParDict": HEAD.format("dictionary", "decomposeParDict") + f"numberOfSubdomains {S['tool']['cores']}; method scotch;",
            "system/fvSchemes": HEAD.format("dictionary", "fvSchemes") + "ddtSchemes { default steadyState; } gradSchemes { default cellLimited Gauss linear 1; } divSchemes { default none; div(phi,U) bounded Gauss linearUpwindV grad(U); div(phi,k) bounded Gauss limitedLinear 1; div(phi,omega) bounded Gauss limitedLinear 1; div((nuEff*dev2(T(grad(U))))) Gauss linear; } laplacianSchemes { default Gauss linear limited corrected 0.5; } interpolationSchemes { default linear; } snGradSchemes { default limited corrected 0.5; } wallDist { method meshWave; }",
            "system/fvSolution": HEAD.format("dictionary", "fvSolution") + "solvers { \"(p|Phi)\" { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.05; } \"(U|k|omega)\" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-8; relTol 0.1; } } SIMPLE { nNonOrthogonalCorrectors 0; consistent yes; } potentialFlow { nNonOrthogonalCorrectors 5; } relaxationFactors { fields { p 0.7; } equations { U 0.8; k 0.6; omega 0.6; } }",
            "constant/transportProperties": HEAD.format("dictionary", "transportProperties") + f"transportModel Newtonian; nu {nu};",
            "constant/turbulenceProperties": HEAD.format("dictionary", "turbulenceProperties") + f"simulationType RAS; RAS {{ RASModel {T['model']}; turbulence on; printCoeffs off; }}"}, speed


# ---------------------------------------------------------------- running it

def docker(*args, **kw):
    return subprocess.run(["docker", "--context", S["tool"]["docker_context"], *args], capture_output=True, text=True, **kw)


def inside(command, folder, log):
    """Run a command in the case's folder; stop with the end of its log if it fails."""
    r = docker("exec", BOX, "bash", "-c", f"source /usr/lib/openfoam/openfoam2512/etc/bashrc; cd /runs/{folder} && ({command}) > log.{log} 2>&1; code=$?; tail -c 1500 log.{log}; exit $code")
    if r.returncode:
        sys.exit(f"{folder}: {log} failed\n{r.stdout[-1500:]}{r.stderr[-500:]}")
    return r.stdout


def save(update):
    data = json.loads(OUT.read_text()) if OUT.exists() else {"runs": {}}
    data["runs"] = {**data.get("runs", {}), **update}
    OUT.write_text(json.dumps(data, indent=1) + "\n")


def run(which):
    began = time.time()
    if not docker("ps", "-q", "-f", f"name={BOX}").stdout.strip():
        docker("rm", "-f", BOX)
        r = docker("run", "-d", "--name", BOX, "-v", "airflow-runs:/runs", "--shm-size", "1g", "--entrypoint", "sleep", S["tool"]["image"], "infinity")
        if r.returncode:
            sys.exit(r.stderr)
    if which in ("wing", "car"):
        groups, kind, skipped = (section(), "wing", []) if which == "wing" else (car(), "car", [])
    else:
        (groups, skipped), kind = drone(which), "drone"
    angles = {"wing": S["tests"]["wing"]["angles_deg"], "car": [0]}.get(which, S["angles_deg"])
    files, speed = case_files(list(groups), kind)
    names = [g.replace(" ", "_") for g in groups]
    folder = Path(tempfile.mkdtemp())
    for path, text in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text)
    (folder / "constant/triSurface").mkdir(parents=True)
    write_stl(groups, folder / "constant/triSurface/shape.stl")
    docker("exec", BOX, "bash", "-c", f"rm -rf /runs/{which}; mkdir -p /runs/{which}")
    docker("cp", f"{folder}/.", f"{BOX}:/runs/{which}")
    shutil.rmtree(folder)
    mpi = f"mpirun --allow-run-as-root --oversubscribe -np {S['tool']['cores']}"
    inside("sed 's/END/1/g' system/controlDict.in > system/controlDict; surfaceFeatureExtract; blockMesh; decomposePar -force", which, "prepare")
    inside(f"{mpi} snappyHexMesh -overwrite -parallel", which, "mesh")
    checked = inside(f"{mpi} checkMesh -parallel; true", which, "check")
    cells = int(re.search(r"cells:\s+(\d+)", docker("exec", BOX, "cat", f"/runs/{which}/log.check").stdout).group(1))
    print(f"{which}: {cells / 1e6:.2f} million cells after {(time.time() - began) / 60:.1f} min; {'mesh OK' if 'Mesh OK' in checked else 'mesh has a few poor cells'}", flush=True)
    end, results = 0, {}
    for i, angle in enumerate(angles):
        a = math.radians(angle)
        end += S["steps"]["first" if i == 0 else "next"]
        wind = f"({speed * math.cos(a):.6f} 0 {speed * math.sin(a):.6f})"
        if i == 0:
            inside(f"for d in processor*; do rm -rf $d/0; cp -r 0.orig $d/0; echo 'wind {wind};' > $d/0/wind; done; sed 's/END/{end}/g' system/controlDict.in > system/controlDict; {mpi} potentialFoam -parallel -writephi", which, "start")
        else:
            inside(f"sed 's/END/{end}/g' system/controlDict.in > system/controlDict; echo 'FoamFile {{ version 2.0; format ascii; class dictionary; object changeDictionaryDict; }} U {{ boundaryField {{ \"(front|back|under|over{'' if kind == 'wing' else '|side'})\" {{ type freestreamVelocity; freestreamValue uniform {wind}; value uniform {wind}; }} }} }}' > system/changeDictionaryDict; {mpi} changeDictionary -parallel -latestTime -constant -enableFunctionEntries", which, f"turn{angle}")
        inside(f"{mpi} simpleFoam -parallel", which, f"solve{angle}")
        results[str(angle)] = forces(which, names, end, a, speed)
        print(f"{which} at {angle} degrees: drag area {1e4 * results[str(angle)]['drag_area_m2']:.1f} cm2, lift area {results[str(angle)]['lift_area_m2']:.4f} m2, swing {100 * results[str(angle)]['drag_swing']:.1f}%, after {(time.time() - began) / 60:.1f} min", flush=True)
        save({which: {"cells": cells, "minutes": (time.time() - began) / 60, "angles": results, "left_out": skipped, "drawing": sha(which)}})
    return results


def sha(which):
    import hashlib
    files = {"today": ["compact/build.py", "compact/drawing.json"], "sleeker": ["sleek/build.py", "sleek/drawing.json", "compact/build.py", "compact/drawing.json"], "swift": ["swift/build.py", "swift/drawing.json", "sleek/build.py", "sleek/drawing.json", "compact/build.py", "compact/drawing.json"]}.get(which, [])
    return {f: hashlib.sha256((HERE.parent / f).read_bytes()).hexdigest() for f in files}


def forces(which, names, end, a, speed):
    """Drag and lift over air pressure, m2, for the whole aircraft (both halves), averaged over the last steps, and each group's share."""
    keep, parts, series = S["steps"]["averaged"], {}, None
    q = 0.5 * speed ** 2
    for m in names:
        text = docker("exec", BOX, "bash", "-c", f"cat /runs/{which}/postProcessing/f_{m}/*/force*.dat").stdout
        rows = {}
        for line in text.splitlines():
            if line and not line.startswith("#"):
                v = [float(x) for x in re.sub(r"[()]", " ", line).split()]
                rows[int(v[0])] = (v[1], v[3])
        last = [rows[t] for t in sorted(rows) if end - keep < t <= end]
        drag = [2 * (fx * math.cos(a) + fz * math.sin(a)) / q for fx, fz in last]
        lift = [2 * (fz * math.cos(a) - fx * math.sin(a)) / q for fx, fz in last]
        parts[m.replace("_", " ")] = {"drag_area_m2": sum(drag) / len(drag), "lift_area_m2": sum(lift) / len(lift)}
        series = drag if series is None else [x + y for x, y in zip(series, drag)]
    total = sum(p["drag_area_m2"] for p in parts.values())
    half = len(series) // 2
    return {"drag_area_m2": total, "lift_area_m2": sum(p["lift_area_m2"] for p in parts.values()), "drag_swing": (max(series) - min(series)) / total, "drag_drift": (sum(series[half:]) / (len(series) - half) - sum(series[:half]) / half) / total, "parts": parts}


# ---------------------------------------------------------------- what it means for the flight

NAMES = {"today": "Today's drone", "sleeker": "Sleeker drone", "swift": "Long-range drone"}


def judge(runs):
    """(test, result, accepted, passes) for the known shapes."""
    w, c, out = S["tests"]["wing"], S["tests"]["car"], []
    if "wing" in runs:
        area = 2 * w["chord"] * 0.08                       # the slice, doubled like everything else
        flat, up = (runs["wing"]["angles"][k] for k in ("0", "4"))
        for what, got, (lo, hi) in (("wing section, drag coefficient at 0 degrees", flat["drag_area_m2"] / area, w["drag_coefficient"]), ("wing section, lift coefficient at 4 degrees", up["lift_area_m2"] / area, w["lift_coefficient_at_4"])):
            out.append((what, got, (lo, hi), lo <= got <= hi))
    if "car" in runs:
        got, (lo, hi) = runs["car"]["angles"]["0"]["drag_area_m2"] / (0.389 * 0.288), c["drag_coefficient"]
        out.append(("car-shaped body, drag coefficient", got, (lo, hi), lo <= got <= hi))
    return out


def curve(points, x):
    """A parabola through three (x, y) points."""
    (a, p), (b, q), (c, r) = points
    return p * (x - b) * (x - c) / ((a - b) * (a - c)) + q * (x - a) * (x - c) / ((b - a) * (b - c)) + r * (x - a) * (x - b) / ((c - a) * (c - b))


def cruise(sizing, angles, kg, speed, which="today"):
    """Steady level flight: the nose angle at which wing and rotors together carry the weight and the rotors' forward pull equals the drag.
    Front and rear rotors lift equally, so that they do not tip the aircraft."""
    from scipy.optimize import brentq
    q, weight = 0.5 * AIR["density"] * speed ** 2, kg * sizing.G
    old = json.loads((HERE.parent / "compact/drawing.json").read_text())["design"]
    new = json.loads((HERE.parent / "swift/drawing.json").read_text())["design"]
    design = {**old, **({k: new[k] for k in ("rotor", "battery", "battery_count", "span_m")} if which == "swift" else {})}
    leans = (new["cruise_deg"], new["rear_lean_deg"]) if which == "swift" else (old["lean_deg"],) * 2
    rotor = sizing.sr.FITTED[design["rotor"]]
    area = lambda key, a: curve([(float(k), v[key]) for k, v in angles.items()], a)  # noqa: E731

    def state(a):
        tan = [math.tan(math.radians(x - a)) for x in leans]   # the nose going up leans the rotors back
        up = q * area("drag_area_m2", a) / sum(tan)            # what each pair lifts
        return up, 2 * up + q * area("lift_area_m2", a) - weight
    lo, hi = min(map(float, angles)) - 1.0, max(map(float, angles)) + 1.0
    if state(lo)[1] > 0 or state(hi)[1] < 0:
        return None
    a = brentq(lambda x: state(x)[1], lo, hi)
    up, pairs = state(a)[0], []
    for x in leans:
        lean = math.radians(x - a)
        r = rotor.working(up / 2 / math.cos(lean), speed * math.sin(lean), speed * math.cos(lean), AIR["density"])
        if not r:
            return None
        pairs.append(r)
    given, pack = sizing.given, sizing.D["batteries"][design["battery"]]
    loss, fixed = 1 + given("electrical_loss_pct") / 100, given("avionics_power_w")
    out = {"angle_deg": a, "drag_area_m2": area("drag_area_m2", a), "drag_n": q * area("drag_area_m2", a), "weight_over_drag": weight / (q * area("drag_area_m2", a)), "carried_by_rotors": 2 * up / weight, "rotor_turns_a_second": [r[1] / rotor.radius / 2 / math.pi for r in pairs]}
    tilt = math.cos(math.radians(new["rear_lean_deg"] / 2)) if which == "swift" else 1.0
    for name, sensor in (("", sizing.limit("payload_power_w")), ("_40_w_sensor", 40.0)):
        hover = 4 * rotor.working(weight / 4 / 0.95 / tilt, 0, 0, sizing.HOT)[2] * loss + fixed + sensor
        watts = 2 * sum(r[2] for r in pairs) * loss + fixed + sensor
        minutes = 60 * (given("usable_energy_fraction") * pack["energy_wh"] - hover * given("vertical_flight_min", "expected") / 60) / watts
        out |= {f"cruise_w{name}": watts, f"flight_min{name}": minutes, f"survey_km{name}": sizing.survey_km(minutes, speed)}
    return out


def report():
    spec = importlib.util.spec_from_file_location("compact_sizing", HERE.parent / "compact/sizing.py")
    sizing = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sizing)
    # By hand: a parabola through (0, 1), (1, 2), (2, 5) is x2 + 1.
    assert math.isclose(curve([(0, 1), (1, 2), (2, 5)], 3), 10)
    data = json.loads(OUT.read_text())
    runs, tests = data["runs"], judge(data["runs"])
    if len(tests) < 3 or not all(x[3] for x in tests):
        sys.exit("the tool has not passed its tests, so nothing is reported: " + "; ".join(f"{a} {b:.4f}" for a, b, _, ok in tests if not ok))
    stale = [w for w in NAMES if runs[w]["drawing"] != sha(w)]
    if stale:
        sys.exit(f"drawn again since its airflow run: {', '.join(stale)}")
    drawn = {w: json.loads((HERE.parent / FOLDER[w] / "results/cad.json").read_text()) for w in NAMES}
    flights = {w: {k: cruise(sizing, runs[w]["angles"], drawn[w]["mass"][m], AIR["speed"], w) for k, m in (("nominal", "total_kg"), ("worst case", "worst_case_kg"))} for w in NAMES}
    data["tests"] = [{"what": a, "result": b, "accepted": list(c), "passes": d} for a, b, c, d in tests]
    data["cruise"] = flights
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    n, need = {w: flights[w]["nominal"] for w in NAMES}, sizing.limit("survey_line_min_km")
    row = lambda what, f: f"| {what} | " + " | ".join(f(w) for w in NAMES) + " |"  # noqa: E731
    out = ["# Airflow test of the three drones", "", "Generated by `sleek/airflow.py` with OpenFOAM; do not edit. Cruise at 18 m/s in Delhi's air at 45 C. Rotors, their wash and the propellers' hubs are left out.", "",
           "| | " + " | ".join(NAMES.values()) + " |", "|---|" + "---:|" * len(NAMES), row("Weight as drawn, kg", lambda w: f"{drawn[w]['mass']['total_kg']:.2f}"), row("Drag in cruise, N", lambda w: f"{n[w]['drag_n']:.1f}"), row("Weight over drag", lambda w: f"{n[w]['weight_over_drag']:.1f}"), row("Power in cruise, W", lambda w: f"{n[w]['cruise_w']:.0f}"),
           row(f"**Survey line, km (needs {need:g})**", lambda w: f"**{n[w]['survey_km']:.0f}**"), row("Survey line at the worst-case weight, km", lambda w: f"{flights[w]['worst case']['survey_km']:.0f}"),
           row("Survey line with a 40 W sensor, as the chosen LiDAR, km", lambda w: f"{n[w]['survey_km_40_w_sensor']:.0f}"),
           row("The first of these by hand, in the drawing's results, km", lambda w: f"{drawn[w]['as_drawn']['nominal']['survey_km']:.0f}"), row("Nose up in cruise, degrees", lambda w: f"{n[w]['angle_deg']:.1f}"), row("Weight carried by the rotors", lambda w: f"{n[w]['carried_by_rotors']:.0%}"), "",
           "## Does the tool get known shapes right?", "", "| Test | Result | Accepted | |", "|---|---:|---:|---|"] + [f"| {a} | {b:.4f} | {lo:g} to {hi:g} | passes |" for a, b, (lo, hi), _ in tests]
    out += ["", "The wing test first missed, at 0.0180 against 0.0179 at most, with cells of 5 mm on the wing. They are now 2.5 mm; the accepted range was left alone.", "", "## Where the drag comes from, at 3 degrees nose up", "", "Drag area in cm2, both sides. The wing's includes most of the drag from making lift.", "", "| Part | " + " | ".join(NAMES.values()) + " |", "|---|" + "---:|" * len(NAMES)]
    parts = {w: runs[w]["angles"]["3"]["parts"] for w in NAMES}
    for g in sorted(set().union(*parts.values()), key=lambda g: -max(parts[w].get(g, {"drag_area_m2": 0})["drag_area_m2"] for w in NAMES)):
        out.append(row(g, lambda w: f"{1e4 * parts[w][g]['drag_area_m2']:.0f}" if g in parts[w] else "none, or inside the body"))
    out.append(row("**Total**", lambda w: f"**{1e4 * runs[w]['angles']['3']['drag_area_m2']:.0f}**"))
    out += ["", "## Every run", "", "| Drone | Nose up, degrees | Drag area, cm2 | Lift area, m2 | Drag still swings by |", "|---|---:|---:|---:|---:|"]
    for w in NAMES:
        out += [f"| {NAMES[w]} | {a} | {1e4 * v['drag_area_m2']:.0f} | {v['lift_area_m2']:.3f} | {v['drag_swing']:.1%} |" for a, v in runs[w]["angles"].items()]
    out += ["", f"Cells: {', '.join(f'{NAMES[w]} {runs[w]["cells"] / 1e6:.1f} million' for w in NAMES)}, for one half of the aircraft.", "", "## Limits", "",
            "- The whole skin's flow is taken as turbulent. That is a little unkind to clean wings.", "- The rotors blow over the booms, posts and tail and add drag that is not here.", "- Gaps, hinges, wires and screws are missing. Hollow parts are filled.", "- The elevator is straight. Holding the nose at its angle costs a little more.", "- No finer mesh has been tried on the whole drones, so the differences between them are surer than either figure.", "", "![Air speed on the middle plane](../cad/airflow.png)"]
    (HERE / "results/airflow.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


def picture():
    """Air speed on the middle plane of the drones, at 3 degrees nose up or the last angle run."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkIOXML import vtkXMLPolyDataReader
    fig, axes = plt.subplots(3, 1, figsize=(12, 11.5), sharex=True, constrained_layout=True)
    for ax, which in zip(axes, NAMES):
        inside("printf 'FoamFile { version 2.0; format ascii; class dictionary; object cut; }\\ntype surfaces; libs (sampling); writeControl writeTime; surfaceFormat vtp; formatOptions { vtp { format ascii; } } fields (U); interpolationScheme cellPoint; surfaces { middle { type cuttingPlane; planeType pointAndNormal; pointAndNormalDict { point (0 0.004 0); normal (0 1 0); } interpolate true; bounds (-0.9 -1 -0.5) (1.6 1 0.5); } }' > system/cut; "
               f"mpirun --allow-run-as-root --oversubscribe -np {S['tool']['cores']} postProcess -parallel -latestTime -func cut", which, "cut")
        found = docker("exec", BOX, "bash", "-c", f"ls -t $(find /runs/{which}/postProcessing/cut -name '*.vtp') | head -1").stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            docker("cp", f"{BOX}:{found}", f"{d}/a.vtp")
            r = vtkXMLPolyDataReader()
            r.SetFileName(f"{d}/a.vtp")
            r.Update()
            from vtkmodules.vtkFiltersCore import vtkTriangleFilter
            f = vtkTriangleFilter()
            f.SetInputData(r.GetOutput())
            f.Update()
            o = f.GetOutput()
            p, u = vtk_to_numpy(o.GetPoints().GetData()), vtk_to_numpy(o.GetPointData().GetArray("U"))
            tri = vtk_to_numpy(o.GetPolys().GetData()).reshape(-1, 4)[:, 1:]
        s = np.linalg.norm(u, axis=1)
        m = ax.tripcolor(-p[:, 0], p[:, 2], tri, s, cmap="viridis", vmin=0, vmax=24, shading="gouraud", rasterized=True)
        ax.set(aspect="equal", xlim=(-1.6, 0.9), ylim=(-0.42, 0.42), ylabel="height, m")
        ax.set_title(f"{NAMES[which]}: air speed down the middle. Dark is slow air dragged along behind it. Front is to the right", loc="left", fontsize=11)
    axes[-1].set_xlabel("m ahead of the balance point")
    fig.colorbar(m, ax=axes, label="air speed, m/s", shrink=0.7)
    fig.savefig(HERE / "cad/airflow.png", dpi=110, facecolor="white", metadata={"Software": None})


if __name__ == "__main__":
    if "--run" in sys.argv:
        for each in sys.argv[sys.argv.index("--run") + 1:]:
            run(each)
    elif "--report" in sys.argv:
        picture()
        report()
    else:
        sys.exit(__doc__)
