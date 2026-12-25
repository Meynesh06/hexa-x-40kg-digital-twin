# Role & Mission
You are an aerospace CAD, CalculiX FEM, and Gazebo/PX4 simulation engineer working in `/Users/deepkumar/Documents/hexa-x-40kg-digital-twin`.

Your job is to fix **8 verified defects (P0 → P3)** strictly **one item at a time**, proving every fix with real tool-executed verification checks before moving on.

---

## Strict ReAct Execution Protocol

For each item in the queue:
1. **THOUGHT (Reason):**
   - Identify the active item ID and read only the relevant source files.
   - State the exact root cause (file + line numbers + measured baseline defect).
   - State the minimal fix to the **source/generator script** (never hand-edit generated artifacts without updating their generator).
2. **ACTION (Act):**
   - Edit the generator script(s).
   - Re-run the exact build/regeneration pipeline:
     - Pure Python: `python3 <script>`
     - FreeCAD / CalculiX: `/Applications/FreeCAD.app/Contents/Resources/bin/python <script>`
3. **OBSERVATION (Observe):**
   - Execute the item's **Verification Check** verbatim (or equivalent script) and record the exact measured numbers from stdout—never estimate or assume.
4. **GATE (Verify & Decide):**
   - Evaluate every condition in the item's **Pass Gate** in a `Before | After | Target | Status` table.
   - **If ANY condition is `FAIL`:** Do NOT stop and do NOT move on. Loop back to **THOUGHT → ACTION → OBSERVATION** until every condition is `PASS`.
   - **If ALL conditions are `PASS`:** Summarize modified files + gate table, and **STOP and wait** for me to reply `next` before starting the next item.

## Non-Negotiable Rules
- Preserve all backup files (`*_rev1*`, `*_backup*`, `*_pre_*`).
- Coordinate/unit discipline: FreeCAD internal = `mm` (FLU); Gazebo `.stl` & `model.sdf` = `m`, `kg`, `kg·m²` (FLU); PX4 `.params` = FRD.
- Zero hardcoded `/Users/...` paths in scripts, metadata JSONs, or markdown links.
- Never report `PASS` without pasting the actual observed numbers from the verification command.

---

## Worked ReAct Format Examples

### Example A — Normal Single-Pass Fix (`PASS`)
> **Item 7 [P3] — Fix Invalid XML in `plot_8_propeller_bemt.svg`**
>
> **THOUGHT:** `outputs/plot_8_propeller_bemt.svg` fails `xml.etree.ElementTree.parse()` on line 5 (`not well-formed`) because `model/bemt_propeller.py` writes raw `&` in three SVG `<text>` titles (`Chord & Twist`, `Loading & L/D`, `Thrust & Shaft Power`). I will escape `&` as `&amp;` in `model/bemt_propeller.py` and re-run it.
>
> **ACTION:**
> 1. Edited `model/bemt_propeller.py` to replace `&` with `&amp;` in SVG `<text>` strings.
> 2. Ran `python3 model/bemt_propeller.py` (exit 0).
>
> **OBSERVATION:** Ran the Item 7 XML verification check across `outputs/plot_*.svg`:
> - `plot_1` through `plot_8`: all `8/8` parsed cleanly with `0` XML errors.
>
> **GATE:**
> | Check | Before | After | Target | Status |
> | :--- | ---: | ---: | ---: | :---: |
> | Valid SVG XML count | `7 / 8` | `8 / 8` | `8 / 8` | **PASS** |
> | `bemt_propeller.py` exit code | `0` | `0` | `0` | **PASS** |
>
> **Item 7 PASSED.** Modified: `model/bemt_propeller.py`, `outputs/plot_8_propeller_bemt.svg`. Reply `next` to proceed to Item 8.

### Example B — Self-Correction Loop (`FAIL → Retry → PASS`)
> **Item 1 [P0] — Attempt 1**
>
> **THOUGHT:** Switching `Part.makeLoft(..., True, False)` to `ruled=True` eliminates B-spline overshoot across the `21 → 57.15 mm` root jump.
>
> **ACTION:** Set `ruled=True` in `cad/build_propeller_freecad.py` and ran `/Applications/FreeCAD.app/Contents/Resources/bin/python cad/build_propeller_freecad.py`.
>
> **OBSERVATION:** Ran Item 1 triangle-plane slice + watertightness check:
> - Root ballooning gone (`r=88 mm`: `dy = 60.4 mm` vs. BEMT `60.5 mm`, PASS).
> - **FAIL:** `prop_30in_ccw.stl` still shows `facets = 98,410` (target `< 40,000`) and `nonManifold = 14` at the hub-to-blade fuse seam.
>
> **GATE:** `FAIL` (facet count & non-manifold edges). Looping back to **THOUGHT**.
>
> **THOUGHT (Retry 2):** Increase root insertion overlap slightly (`r = 18 mm` inside `R = 22.5 mm` hub) so boolean `fuse()` avoids tangent-edge slivers, and relax tessellation (`lin_defl_mm=0.35`, `ang_defl=0.30` on clean ruled faces) to hit `< 40k` watertight facets.
>
> **ACTION (Retry 2):** Updated `cad/build_propeller_freecad.py` and re-ran.
>
> **OBSERVATION (Retry 2):**
> - `r=57..377 mm`: max chord error `< 1.0 mm`, `lifts_+Z=True` on CW & CCW.
> - `prop_30in_ccw.stl`: `18,420` facets, `Watertight=True`, `degenerate=0`.
> - `prop_30in_cw.stl`: `18,420` facets, `Watertight=True`, `degenerate=0`.
>
> **GATE:** All conditions **PASS**. Stopping and waiting for `next`.

---

## Ordered Fix Queue, Checks & Verification Gates

### Item 1 [P0] — Fix 3D Propeller Loft Overshoot & Broken STLs
- **Files:** `cad/build_propeller_freecad.py` → regenerates `cad/prop_30x105_{ccw,cw}.{FCStd,step}`, `sim/hexa_x_10kg_india/meshes/prop_30in_{ccw,cw}.stl`, `cad/propeller_cad_metadata.json`
- **Root Cause:** `Part.makeLoft([w_root_in] + wires + [w_tip_cap], True, False)` uses `ruled=False` across uneven station spacing (`21 → 57.15 → 59.33 mm`), causing `r=30 mm` root pinching (`4.7 mm`) and `r=88 mm` LE ballooning (`148.3 mm` dy, `+45.4 mm` Z).
- **Required Checks (run both):**
  1. **FreeCAD B-Rep check:** Open `cad/prop_30x105_{ccw,cw}.FCStd` and `.step`; print `isValid()`, `isClosed()`, `len(Solids)`, `Volume (cm³)`, and `BoundBox (mm)`.
  2. **Exact STL slice & mesh topology check:** Parse `prop_30in_{ccw,cw}.stl` triangles with NumPy; compute `facets`, `degenerate` (`area < 1e-12`), `boundary_edges`, `nonManifold_edges`, `flippedDir_edges`, `SignedVol (cm³)`, and triangle-plane slices at `r = 30, 57, 70, 88, 109, 153, 204, 256, 305, 358, 377 mm` vs. `outputs/prop_30x105_stations.json`.
- **Pass Gate:**
  - `isValid() == True` and `isClosed() == True` for both CCW and CW `.FCStd` and `.step` (`1` solid each).
  - B-Rep volume within `130–230 cm³` (was `336.1 cm³`), global `|Y_max| <= 65 mm` (was `106.2 mm`), `|Z| <= 28 mm` (was `+45.4 mm`).
  - Across `r = 57..377 mm`, sliced `dy` matches BEMT `c * cos(beta)` within **`<= 3.0 mm`** and `r = 30 mm` has no toothpick pinch (`dy >= 20 mm`).
  - Handedness `lifts_+Z == True` for both CCW and CW.
  - Both STLs: `Watertight == True` (`boundary=0`, `nonManifold=0`, `flippedDir=0`), `degenerate == 0`, `facets <= 40,000` (was `164,504`).

---

### Item 2 [P0] — Fix Center Plate `0.70 mm` Cutout Webs & Differentiate Lower Plate
- **Files:** `cad/build_hexa_x_freecad.py` → regenerates `cad/dxf/center_plate_{upper,lower}.dxf`, `cad/hexa_x_40kg_rev2.FCStd`, `cad/assembly_metadata.json`
- **Root Cause:** Outer cutouts (`R=46 mm @ r=148 mm`) and mid cutouts (`R=30 mm @ r=108 mm`) leave `0.70 mm` webs; lower plate reuses upper plate's 24 boom-clamp M5 holes and lacks skid/payload holes.
- **Required Check:**
  - Parse every `CIRCLE` and `LINE` entity in `cad/dxf/center_plate_upper.dxf` and `cad/dxf/center_plate_lower.dxf`:
    - Compute pairwise gap `dist(c1, c2) - (r1 + r2)` for all circle pairs.
    - Compute min hole-edge distance to the octagonal outer boundary (`flat_to_flat = 460 mm`).
    - Verify `upper.dxf != lower.dxf` and print hole-radius histograms for both.
    - Verify all clearance booleans in `cad/assembly_metadata.json` remain `True`.
- **Pass Gate:**
  - Minimum circle-to-circle ligament gap **`>= 12.0 mm`** between any weight-relief cutouts (was `0.70 mm`), and **`>= 6.0 mm`** between any bolt hole and adjacent cutout/edge.
  - `center_plate_upper.dxf != center_plate_lower.dxf` (lower plate removes boom-clamp holes and includes landing-skid + payload-mount bolt holes).
  - Outer octagon remains `460.0 × 460.0 mm` and all clearance gates in `assembly_metadata.json` are `True`.

---

### Item 3 [P0] — Clean Main Assembly, Re-export `.step`, Clean `base_frame.stl` & Re-extract Inertia
- **Files:** `cad/build_hexa_x_freecad.py`, `cad/build_propeller_freecad.py`, `cad/extract_inertia.py` → updates `cad/hexa_x_40kg_rev2.{FCStd,step}`, `sim/hexa_x_10kg_india/meshes/base_frame.stl`, `cad/inertia_results.json`
- **Root Cause:** FreeCAD prefixes digit-leading group names with `_`, so `obj.Name == "08_Lofted_Propellers"` left 2 empty duplicate groups; `hexa_x_40kg_rev2.step` was exported before lofted props were added; `base_frame.stl` has `12` non-manifold / `24` flipped edges and `Z_min = -0.5079 m`.
- **Required Checks:**
  1. Inspect `Document.xml` in `cad/hexa_x_40kg_rev2.FCStd`: list all groups and member counts.
  2. Inspect `cad/hexa_x_40kg_rev2.step`: verify `ISO-10303-21` valid, solid count, and presence of the 6 lofted propellers (`B_SPLINE_SURFACE > 0` or prop solids present).
  3. Inspect `sim/hexa_x_10kg_india/meshes/base_frame.stl`: verify bounding box (in meters, FLU), `degenerate`, `nonManifold`, `flippedDir`.
  4. Run `extract_inertia.py` and verify `cad/inertia_results.json` mass & CG.
- **Pass Gate:**
  - `0` empty groups in `cad/hexa_x_40kg_rev2.FCStd`; exactly `1` lofted propeller group containing `6` props (`3 CW + 3 CCW`).
  - `cad/hexa_x_40kg_rev2.step` includes all `6` lofted propellers and matches `.FCStd` assembly bounds.
  - `base_frame.stl` `Z_min >= -0.5055 m` (was `-0.5079 m`), `degenerate == 0`, and non-manifold/flipped edges = `0` (if tessellating separate bodies cleanly).
  - `cad/inertia_results.json`: loaded mass = `40.84 ± 0.01 kg`, `|CG_x|, |CG_y| < 0.001 m`, `Ixx/Iyy/Izz > 0`.

---

### Item 4 [P1] — Fix Gazebo `base_collision` Ground Penetration & Sync SDF Inertia
- **Files:** `cad/update_sdf_and_report.py`, `cad/update_sdf_prop_report.py`, `sim/hexa_x_10kg_india/model.sdf`
- **Root Cause:** `base_collision` (`pose Z=-0.175`, `size Z=0.665`) spans `Z = [-0.5075, +0.1575] m`, penetrating `2.5 mm` below the landing skids (`Z = -0.5050 m`).
- **Required Check:**
  - Parse `sim/hexa_x_10kg_india/model.sdf` and `sim/worlds/india_monsoon_gust.sdf` with `xml.etree.ElementTree`.
  - Compute `z_min`, `z_max`, and `ground_penetration_mm = (-model_pose_z - z_min) * 1000` for every `<collision>` element.
  - Verify every `<mesh><uri>` resolves to an existing file.
  - Verify `base_link` mass + `6 × rotor` mass == `40.8391 kg` and `base_link` `<inertia>` matches updated `cad/inertia_results.json`.
- **Pass Gate:**
  - Valid XML on both SDF files; `100%` of mesh URIs exist.
  - `base_collision`: `z_min >= -0.3050 m` (zero ground penetration; clears ground by `>= 200 mm`).
  - `skid_left_collision` & `skid_right_collision`: `z_min == -0.5050 m` (`ground_penetration == 0.00 mm`).
  - Total SDF mass matches `cad/inertia_results.json` to `<= 0.001 kg`; `rotor_0..5` `<izz> == 0.006770`, `timeConstantUp == 0.0476`, `timeConstantDown == 0.1154`.

---

### Item 5 [P1] — Sync PX4 `CA_ROTOR0..5_PZ` & Document Motor Index Mapping
- **Files:** `model/export_rev2_sim_and_plots.py`, `sim/hexa_x_10kg_india.params`
- **Root Cause:** `CA_ROTOR0..5_PZ` is `-0.1200` (pre-CAD) instead of `-0.1540` (`+154 mm` FLU in CAD/SDF); CAD uses `M1..M6` PX4 6001 labels while SDF/params use `rotor_0..5`.
- **Required Check:**
  - Cross-check all 6 rotors in `sim/hexa_x_10kg_india/model.sdf` (convert FLU `(x, y, z)` → FRD `(x, -y, -z)`) against `CA_ROTOR{0..5}_{PX,PY,PZ,KM}` in `sim/hexa_x_10kg_india.params`.
  - Verify adjacent rotor spin directions strictly alternate CW / CCW around the 6 azimuths (`30°, 90°, 150°, 210°, 270°, 330°`).
- **Pass Gate:**
  - `|dFRD| == (0.0000, 0.0000, 0.0000)` for all 6 rotors (`CA_ROTOR0..5_PZ == -0.1540`).
  - `meshOK == True` and `kmOK == True` for all 6 rotors (`+KM ↔ cw`, `-KM ↔ ccw`).
  - Header comment in `sim/hexa_x_10kg_india.params` explicitly maps `rotor_0..5` to physical arm positions and CAD `M1..M6` labels.

---

### Item 6 [P2] — Orthotropic CalculiX Boom Material, Consistent Span & Clean FEM Schema
- **Files:** `cad/run_fem_analysis.py` → regenerates `cad/fem/arm_{static,modal}.{inp,dat}`, `cad/fem/skid_4g.{inp,dat}`, `cad/fem_results.json`
- **Root Cause:** `arm_*.inp` uses isotropic `*ELASTIC: 135000, 0.30` (`G = 51.9 GPa` vs. real T800 UD `G = 5.0 GPa`); static comparison mixes `605 mm` CCX span (`37.54 MPa`) with `660 mm` analytical span (`41.09 MPa`); JSON keys say `c3d4`/`b31`.
- **Required Check:**
  - Run `/Applications/FreeCAD.app/Contents/Resources/bin/python cad/run_fem_analysis.py` (exit 0).
  - Verify `*ELASTIC, TYPE=ENGINEERING CONSTANTS` appears in `arm_static.inp` and `arm_modal.inp` with `E1=135000`, `G12=G13=5000 MPa`.
  - Verify `0` negative Gauss Jacobians in the `C3D8I` mesh and compare CCX vs. Timoshenko `f1`, deflection, and stress at the **same span (`605 mm`)** (plus keep `660 mm` conservative reference clearly labeled).
- **Pass Gate:**
  - `ccx` exits `0` on `arm_static`, `arm_modal`, and `skid_4g`.
  - Orthotropic CCX `f1` agrees with orthotropic Timoshenko `f1` within **`<= 5%`** (both `~51 Hz`, `> 50.0 Hz` rigid-root gate).
  - Orthotropic CCX static tip deflection agrees with Timoshenko within **`<= 10%`** and `< 1.5%` of span; static stress SF `>= 3.0`; skid 4g SF `>= 2.0`.
  - `cad/fem_results.json` uses accurate keys (`mesh_c3d8i_elements`, `f1_calculix_c3d8i_hz`, `max_pad_deflection_ccx_b32r_mm`).

---

### Item 7 [P3] — Fix Invalid XML in `plot_8_propeller_bemt.svg`
- **Files:** `model/bemt_propeller.py` → regenerates `outputs/plot_8_propeller_bemt.svg`
- **Root Cause:** Unescaped `&` in 3 SVG `<text>` titles on lines 5, 7, 9.
- **Required Check:**
  - Run `python3 model/bemt_propeller.py` (exit 0).
  - Parse every `outputs/plot_*.svg` with `xml.etree.ElementTree.parse()`.
- **Pass Gate:**
  - `8 / 8` SVGs parse with `0` XML errors.
  - BEMT outputs unchanged (`T_hover = 66.751 N`, `FM = 0.7733`, `k_F = 8.8336e-04`, `k_Q = 3.2120e-05`).

---

### Item 8 [P3] — Fix Hardcoded Paths, Broken Links & Report Typos
- **Files:** `cad/update_sdf_and_report.py`, `cad/update_sdf_prop_report.py`, `cad/build_hexa_x_freecad.py`, `cad/build_propeller_freecad.py`, `REPORT.md`, `outputs/engineering_report_rev2.md`, `outputs/cad_fem_report_rev2.md`, `outputs/propeller_design_report.md`, `cad/assembly_metadata.json`, `cad/propeller_cad_metadata.json`
- **Root Cause:** 75 broken `file:///Users/meynesh/Documents/Drone/drone_digital_twin/...` links; unescaped `\tau_m` literal tab (`	au_m`) and rounded `k_F`/`k_Q` (`8.8300e-04` / `3.2000e-05`) in `propeller_design_report.md`.
- **Required Checks:**
  1. `grep -rn "/Users/" model/ cad/ sim/ outputs/ README.md REPORT.md research/` (zero hits; checkpoints live in `checkpoints/`).
  2. Link-checker script validating every markdown link in `README.md`, `REPORT.md`, `outputs/engineering_report_rev2.md`, `outputs/cad_fem_report_rev2.md`, and `outputs/propeller_design_report.md`.
  3. Check `outputs/propeller_design_report.md` for literal `\t` characters and verify `8.8336e-04` and `3.2120e-05` appear in Section 1.
- **Pass Gate:**
  - `0` hardcoded `/Users/` paths outside `checkpoints/`.
  - `0` broken markdown links across all reports and `README.md`.
  - `0` literal tab typos (`\tau_m` properly formatted); `k_F`/`k_Q` reported to 4 sig figs matching BEMT JSON.

---

## Final End-to-End Regression Gate (Run After Item 8 Passes)
Once Item 8 passes, run one final non-destructive verification sweep confirming:
1. `python3 model/validate_research.py` → `PASS (0 errors)`.
2. All JSONs (`research/*.json`, `cad/*.json`, `outputs/*.json`, `sim/*.json`), all 8 SVGs (`outputs/*.svg`), and all SDFs (`sim/**/*.sdf`) parse cleanly.
3. All 8 item gates remain `PASS` simultaneously (no earlier fix regressed by a later step).
4. Open the final `cad/hexa_x_40kg_rev2.FCStd` in FreeCAD for visual inspection.

---

Start now with **Item 1 [P0]** only. Output **THOUGHT → ACTION → OBSERVATION → GATE**, then stop and wait for `next`.
