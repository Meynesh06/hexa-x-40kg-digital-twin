# Rev 3 Hexa-X Parametric CAD, SIMP Optimization & Safety Verification Report

**Configuration:** Rev 3 Hexa-X (`SYS_AUTOSTART = 6001` FLU) — Fixed `780 mm` Wide Skids, Ring-Stiffened E-Glass Fairing, Notched Al 6061-T6 5g Shear Pins, Bonded `45.78×3.0×130 mm` Al 6061-T6 Crush Sleeves, `MAD CO 8318 IPE KV100` (14S), `IFC-192-S` Parachute.

> **Status:** `ALL GATES PASS` | **Rev 3 MTOW:** **`42.884 kg`** (ceiling `≤ 43.0 kg`) | **Survey (no chute):** **`40.734 kg`**

---

## 1. Step 1 — Multi-Load-Case SIMP & CalculiX 2.23 `C3D8I` Summary

- **Toolchain:** CalculiX 2.23 (`ccx`) + Gmsh 4.15.2 + Python `.venv` (`numpy`/`scipy.sparse`)
- **Hyperparameters:** `p = 3.0`, `p_stress = 8.0`, `r_min = 5.0 mm`, `move = 0.15`, `tol = 1e-3`, CNC `t_min ≥ 2.5 mm`, fillet `≥ 3.0 mm`
- **SIMP Convergence:** All 3 components converged (`clamp_gusset`: 149 it, `motor_mount`: 18 it, `hub_plate_1q`: 31 it)
- **Mass Savings:** **`+1.064 kg`** vs Rev 2 baseline (`3.156 → 2.092 kg`) | **`+2.344 kg`** vs unpocketed Rev 3 solid domain

| CalculiX 2.23 `C3D8I` Check | Elements | Peak VM (MPa) | Static SF | Fatigue SF (LC4) | Key Metric | Exit |
| :--- | ---: | ---: | ---: | ---: | :--- | :---: |
| Coupled Boom+Sleeve+Clamp | 2816 | 8.28 (Al7075) / 46.72 (T800) | 60.78 | 81.68 | `k_rot = 1296.1 kN·m/rad`, **`f1 = 53.37 Hz`** | `0/0` |
| MAD CO 8318 Motor Mount | 120 | 8.12 | 61.98 | 83.35 | Defl = 0.0125 mm | `0` |
| Hub / IMU-LiDAR Sub-Plate | 180 | 8.84 | 56.88 | 137.39 | **IMU–LiDAR flex = 0.0096 mm** (`≤ 1.0 mm`) | `0` |

---

## 2. Step 2 — Rev 3 Mass, CG, Inertia & Clearance Audit

- **Loaded (with IFC-192-S parachute):** **`42.8839 kg`** | CG = `[+0.03, +0.05, -11.56] mm`
- **Principal Inertia about CG (Loaded):** `Ixx = 3.9976`, `Iyy = 3.8751`, `Izz = 6.2141 kg·m²`
- **Empty (with parachute):** `32.8839 kg` | CG = `[+0.03, +0.07, +45.16] mm`
- **Gazebo `base_link` (excl. 6 spinning props):** `41.5999 kg`
- **Boolean Collisions:** **`0`** across all structural solids in Groups `_01`–`_07`
- **LiDAR 120° FOV Clear Angle (`780 mm` CL skids, `z_opt = -282 mm`):** True circular tangent = **`120.42°`**, top-edge = **`126.02°`**, 3D Boolean occlusion = **`0.0%`** (`0.0000 mm³`)
  - *Reference check at `z_opt = -265 mm`:* top-edge = `121.97°` (`≥ 120°`), true circular tangent = `116.65°` (would require `833 mm` CL stance for full ground-level tangent clearance down to `z = -505 mm`).
- **Blade-Tip Gap:** **`118.0 mm`** (`15.49% D`) | **GNSS EMI Separation:** **`301.9 mm`** (`≥ 287 mm`)

### Mass Breakdown by Category
| Category | Mass (kg) |
| :--- | ---: |
| `avionics` | 0.6200 |
| `avionics_tray` | 0.0750 |
| `battery` | 16.4595 |
| `battery_cage` | 0.1450 |
| `boom` | 2.0054 |
| `center_plate` | 0.8966 |
| `clamp` | 0.7017 |
| `crush_sleeve` | 0.8491 |
| `electrical_safety` | 0.1500 |
| `esc` | 0.8340 |
| `fairing` | 0.7800 |
| `fasteners_wiring_epoxy` | 0.0950 |
| `gnss_mast` | 0.0346 |
| `landing_skid` | 0.6310 |
| `motor` | 3.9000 |
| `motor_mount` | 0.3594 |
| `parachute` | 2.1500 |
| `payload` | 10.0000 |
| `payload_mount` | 0.3450 |
| `pdb` | 0.3100 |
| `propeller` | 1.2840 |
| `shear_pin` | 0.0180 |
| `skid_clevis` | 0.1400 |
| `standoff` | 0.1006 |

---

## 3. Rev 3 Flight, Thermal, Parachute & Shear-Pin Re-Verification (`42.88 kg`)

- **Hover Performance (MSL, 51.8 V):** RPM = **`2689.6`** | Power = **`5163.2 W`** (`99.7 A`) | 1P / 2P = **`44.83 / 89.65 Hz`** | Coupled `f1` margin above 1P = **`+19.06%`**
- **80% DoD Hover Endurance (14S3P 5,128.2 Wh):** **`46.03 min`**
- **Ballistic Parachute (`IFC-192-S`, D = `4.88 m`, Cd = `2.2`):** `vt_MSL = 4.08 m/s` (5g stroke = **`170.2 mm`** ≤ `200.0 mm` **PASS**) | `vt_Delhi_45C = 4.35 m/s` (5g stroke = **`192.7 mm`** ≤ `200.0 mm` **PASS**)
- **Notched Al 6061-T6 5.0g Sacrificial Shear Pin (`τu = 207 MPa`, splay = `26.89°`):**
  - `F_5g_total = 2102.7 N` | `F_leg_vert = 525.7 N` | **`F_leg_axial = 589.4 N`**
  - **Machined Neck Diameter (double-shear clevis):** **`1.35 mm`** (`Ø6.0 mm` pin body; single-shear eq = `1.90 mm`; verified breakaway = `5.00g`)

### 15 m/s Monsoon Gust Matrix (True Rev 3 MTOW, `MAD CO 8318`, Faired `CdA_side = 0.24 m²`)
| Atmosphere Case | Density (kg/m³) | EOD TWR | OMO-4 TWR | Upwind Thr | Status | EOD V_cell |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: |
| ISA_MSL_15C | 1.2250 | 1.98 | 1.32 | 72.7% | PASS | 3.389 V |
| Delhi_216m_45C | 1.0814 | 1.77 | 1.18 | 81.4% | PASS | 3.375 V |
| Bengaluru_920m_34C | 1.0293 | 1.69 | 1.12 | 85.1% | PASS | 3.369 V |
| HighAlt_2000m_17C | 0.9545 | 1.57 | 1.05 | 91.2% | PASS | 3.360 V |

---

## 4. Watertight STL Mesh Audit (`sim/hexa_x_10kg_india/meshes_rev3/`)

| Mesh File | Facets | Open Edges | Non-Manifold Edges | Is Solid |
| :--- | ---: | ---: | ---: | :---: |
| `fairing_rev3.stl` | 2,960 | 0 | 0 | True |
| `wide_skids_rev3.stl` | 3,696 | 0 | 0 | True |
| `center_hub_rev3.stl` | 29,176 | 0 | 0 | True |
| `prop_30in_cw_rev3.stl` | 7,248 | 0 | 0 | True |
| `prop_30in_ccw_rev3.stl` | 7,258 | 0 | 0 | True |
| `base_frame_rev3.stl` | 43,898 | 0 | 0 | True |
| `payload_10kg_rev3.stl` | 12 | 0 | 0 | True |

---

## 5. Automated Gate Scorecard

| Gate | Status |
| :--- | :---: |
| `mtow_le_43_0kg` | PASS |
| `cg_xy_lt_5mm` | PASS |
| `fairing_le_1_0kg` | PASS |
| `zero_boolean_collisions` | PASS |
| `fov_clear_ge_120deg` | PASS |
| `prop_disk_no_collision` | PASS |
| `parachute_cone_clear` | PASS |
| `gnss_emi_ge_287mm` | PASS |
| `blade_tip_gap_ge_115mm` | PASS |
| `stl_zero_non_manifold` | PASS |
| `gust_zero_saturation` | PASS |
| `parachute_stroke_pass` | PASS |
