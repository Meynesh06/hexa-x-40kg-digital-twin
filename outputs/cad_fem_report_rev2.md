# CAD, Mass Properties & FEM Structural Report — Rev 2 Config 2 Hexa-X

> **Configuration:** Config 2 (14S KV100*, 50x2 T800) · **MTOW:** `40.84 kg` loaded / `30.84 kg` empty · **Wheelbase:** `1760 mm` (`R_arm = 0.880 m`)
> **FEM Solver Used:** CalculiX 2.23 (/Applications/FreeCAD.app/Contents/Resources/bin/ccx) Structured 3D C3D8I Brick + B32R Pipe FEA (Gmsh 4.15.2 available) cross-checked with SciPy 3D Timoshenko Frame + Bolted-Clamp Compliance
> **Backup Preserved:** [`model_rev2_pre_cad.sdf`](../sim/hexa_x_10kg_india/model_rev2_pre_cad.sdf) (plus Rev 1 intact).

---

## 1. Geometry & Clearance Verification Matrix

| Check | CAD Measured | Requirement / Gate | Status |
| :--- | ---: | ---: | :---: |
| Wheelbase (Hexa-X `30°, 90°, 150°, 210°, 270°, 330°`) | `1760.0 mm` | `1,760 mm` | PASS |
| Adjacent Blade-Tip Gap (G30×10.5, `Ø762 mm`) | **`118.0 mm` (`15.5% D`)** | `>= 115 mm (>= 15% D)` | **PASS** |
| Prop-to-GNSS Mast Radial Gap | `367.8 mm` | `> 50 mm` (zero clash) | **PASS** |
| Prop-to-Center Hub Radial Gap | `250.0 mm` | `> 50 mm` (zero clash) | **PASS** |
| Dual RTK GNSS Height Above Upper Plate | `306.0 mm` | `>= 260 mm` | **PASS** |
| GNSS-to-100A+ DC Busbar EMI Distance | **`287.0 mm`** | `>= 250 mm` | **PASS** |
| Hub Ground Clearance (`Z_lower_bot` to ground) | `456.0 mm` | `>= 450 mm` | **PASS** |
| Payload Ground Clearance (10 kg box bottom) | `200.0 mm` | `>= 150 mm` | **PASS** |

> [!NOTE]
> **Envelope Modeling Notes:**
> - Tattu 14S 33 Ah soft-pack physical envelope (`240 × 112 × 82 mm`) is an engineering estimate matching `~2.3 kg/L` NMC/Si-C pouch density (`bucket_8_rev2_upgrades.json` provides exact mass `5.4865 kg` without `L×W×H`). Verify physical pack clearances before cutting plates.
> - Center plate flat-to-flat was set to `460 mm` (`~440 mm` class) so all 3× 14S 33 Ah packs and 12× CNC standoffs fit between the plates with `>= 12 mm` perimeter margin and zero clamp interference (booms clamp cleanly onto the top face of the upper plate).

---

## 2. Exact 3D CAD Mass Properties & Inertia Comparison (FLU, SI Units)

- **Raw Modeled Structural B-Rep Mass** (`T800 CF = 1,580 kg/m³`, `7075-T6 Al = 2,810 kg/m³`): **`6.0887 kg`**
- **Unmodeled Fasteners / Wiring / Epoxy / Canopy Residual:** **`+0.0789 kg`** (reconciled symmetrically in the hub so total matches exact Rev 2 MTOW)

### 2.1 Loaded Comparison vs Rev 2 Point-Mass Estimate (`40.84 kg`)

| Parameter | Rev 2 Point-Mass | Exact 3D CAD (Loaded) | Delta | Flag `> 10%`? |
| :--- | ---: | ---: | ---: | :---: |
| Total Mass (kg) | `40.8391` | `40.8391` | `+0.00%` | OK |
| CG X (m) | `0.0000` | `0.0001` | `+0.06 mm` | OK |
| CG Y (m) | `0.0000` | `0.0001` | `+0.09 mm` | OK |
| CG Z (m) | `-0.0303` | `-0.0314` | `-1.09 mm` | OK |
| `Ixx` (kg·m²) | `3.6090` | **`4.0776`** | `+12.99%` | FLAG |
| `Iyy` (kg·m²) | `3.5678` | **`3.9627`** | `+11.07%` | FLAG |
| `Izz` (kg·m²) | `5.7810` | **`6.6215`** | `+14.54%` | FLAG |

**Full Loaded Tensor about CG (kg·m²):**
- `Ixx = 4.07763`, `Iyy = 3.96270`, `Izz = 6.62151`
- `Ixy = +0.00013`, `Ixz = -0.00035`, `Iyz = -0.00065`

**Full Loaded Tensor about Hub Origin `[0,0,0]` (kg·m²):**
- `Ixx = 4.11797`, `Iyy = 4.00305`, `Izz = 6.62151`

### 2.2 Empty (`30.84 kg`) & Gazebo `base_link` (`39.56 kg`)
- **Empty (no 10 kg payload):** `CG = [+0.0001, +0.0001, +0.0249] m` · `Ixx = 3.5933`, `Iyy = 3.4554`, `Izz = 6.4944 kg·m²`
- **Gazebo `base_link` (loaded minus 6× spinning rotors):** `mass = 39.55510 kg` · `CG = [+0.0001, +0.0001, -0.0374] m` · `Ixx = 3.48826`, `Iyy = 3.37333`, `Izz = 5.53399 kg·m²`

---

## 3. FEM Structural & Modal Verification Matrix

| Sub-Assembly / Check | Computed Value | Gate | Status |
| :--- | ---: | ---: | :---: |
| Arm 1.5× Gust CF Boom Von Mises Stress (`Mz=142.8, My=2.8, T=8.7 N·m`) | `37.68 MPa` analyt. / **`39.33 MPa`** CCX `C3D8I` (SF **`19.47`**) | `SF >= 3.0` | **PASS** |
| Arm 1.5× Gust CF Boom Tsai-Hill SF | **`18.41`** | `SF >= 3.0` | **PASS** |
| Arm 1.5× Gust 7075-T6 Clamp Collar Yield SF | `64.10` (`7.85 MPa`) | `SF >= 3.0` | **PASS** |
| Arm 1.5× Gust Tip Deflection | `1.55 mm` CCX / `1.53 mm` Timoshenko (`0.26%`) | `< 1.50%` | **PASS** |
| Arm 1.5× Gust Torsional Twist | `0.349°` | info | INFO |
| **Arm Modal 1st Bending `f1` (CalculiX `C3D8I` / Timoshenko Rigid)** | **`54.97 Hz`** / `54.76 Hz` | **`> 50.0 Hz`** | **PASS** |
| Arm Modal `f1` Bolted-Clamp Compliance Sensitivity (`35 / 180 / 300 kN·m/rad`) | `30.3` / `43.7` / `46.2 Hz` (hover 1P = `43.75 Hz`) | hardware req | INFO |
| Skid 4g (`1,602 N`) + 15° Lateral VM Stress (`30×1.5 mm` CF) | `10.08 MPa` (at `Member_2_node_1-3`) | `<= 200 MPa` | **PASS** |
| **Skid 4g Stress SF / Euler Buckling SF** | **`39.68` / `424.36`** | **`>= 2.00`** | **PASS** |
| Skid 4g Max Contact Pad Deflection | `0.20 mm` Timoshenko / `0.16 mm` CCX `B32R` | info | INFO |

> [!WARNING]
> **Critical Hardware Findings from Real 3D CAD + CalculiX FEA:**
> 1. **Bolted-Clamp Rotational Stiffness Controls `f1`:** While the rigid-root `50×2.0 mm T800 UD` boom hits **`54.97 Hz`** (CalculiX `C3D8I`) / **`54.76 Hz`** (orthotropic Timoshenko `G=5 GPa`), a compliant single-plate bolted joint (`k_rot = 35–180 kN·m/rad`) pulls `f1` down to **`30.3–43.7 Hz`**, overlapping the `43.8 Hz` hover 1P! Prototype build MUST use **gusseted dual-plate shear-clamps (`k_rot >= 500 kN·m/rad`)** and/or validate via physical hammer-tap modal test.
> 2. **Inertia Jump (`+11%` to `+15%` vs Point-Mass):** Real 3D distribution of the landing skids, `Ø762 mm` G30×10.5 props, CNC motor mounts, and 3× 14S 33 Ah battery packs raises Loaded inertia from `[3.609, 3.568, 5.781]` to **`[4.078, 3.963, 6.622] kg·m²`** (`> 10%` delta flagged). PX4 rate-controller PID/filter gains should be retuned against the updated Gazebo `model.sdf` inertia!
> 3. **Solver Details:** CalculiX 2.23 (/Applications/FreeCAD.app/Contents/Resources/bin/ccx) Structured 3D C3D8I Brick + B32R Pipe FEA (Gmsh 4.15.2 available) cross-checked with SciPy 3D Timoshenko Frame + Bolted-Clamp Compliance.

---

## 4. Generated CAD, Manufacturing & Gazebo Harmonic Artifacts

| Artifact | Path | Details |
| :--- | :--- | :--- |
| FreeCAD Assembly | [`hexa_x_40kg_rev2.FCStd`](../cad/hexa_x_40kg_rev2.FCStd) | Native parametric document |
| 3D STEP Assembly | [`hexa_x_40kg_rev2.step`](../cad/hexa_x_40kg_rev2.step) | Full B-Rep exchange assembly |
| Upper Plate CNC DXF | [`center_plate_upper.dxf`](../cad/dxf/center_plate_upper.dxf) | 2D R12 ASCII profile (mm) |
| Lower Plate CNC DXF | [`center_plate_lower.dxf`](../cad/dxf/center_plate_lower.dxf) | 2D R12 ASCII profile (mm) |
| Gazebo Base Mesh | [`base_frame.stl`](../sim/hexa_x_10kg_india/meshes/base_frame.stl) | `39548` facets, meters, FLU |
| Gazebo Rotor Mesh | [`prop_30in.stl`](../sim/hexa_x_10kg_india/meshes/prop_30in.stl) | `492` facets, meters, FLU |
| Gazebo Payload Mesh | [`payload_10kg.stl`](../sim/hexa_x_10kg_india/meshes/payload_10kg.stl) | `12` facets, meters, FLU |
| Updated Gazebo SDF | [`model.sdf`](../sim/hexa_x_10kg_india/model.sdf) | XML-validated, exact CAD inertia |
| Pre-CAD SDF Backup | [`model_rev2_pre_cad.sdf`](../sim/hexa_x_10kg_india/model_rev2_pre_cad.sdf) | Preserved Rev 2 baseline |
| Inertia JSON | [`inertia_results.json`](../cad/inertia_results.json) | Full component & tensor breakdown |
| FEM JSON | [`fem_results.json`](../cad/fem_results.json) | Complete FEM results & solver tag |
