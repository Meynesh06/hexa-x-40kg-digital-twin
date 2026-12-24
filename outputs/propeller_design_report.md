# 30×10.5 in Propeller Design Report — BEMT, Structural, Inertia & 3D CW/CCW Loft

> **Target Rotor:** 2-blade **30×10.5 in** (`D = 0.762 m`, `R = 0.381 m`) prepreg T700/T800 carbon + foam core
> **Backups Preserved:** [`hexa_x_40kg_rev2_disks_backup.FCStd`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/hexa_x_40kg_rev2_disks_backup.FCStd) · [`model_pre_prop.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model_pre_prop.sdf)

---

## 1. 20-Station BEMT Performance vs. Rev 2 Bench Target

Airfoil stack blended smoothly from **NACA 0018** (`r/R = 0.15–0.25`) to **Clark Y 11.7%** (`r/R = 0.50–0.99`) with Prandtl tip-loss & hub-loss corrections. Plot: [`plot_8_propeller_bemt.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_8_propeller_bemt.svg).

| Metric | BEMT Predicted | Rev 2 Target / Gate | Delta / Margin | Status |
| :--- | ---: | ---: | ---: | :---: |
| Solidity $\sigma$ | **`0.0770`** | `0.065 – 0.085` | in band | **PASS** |
| Hover Thrust (`2,625 RPM`, ISA MSL) | **`66.751 N`** | `66.75 ± 0.50 N` | `+0.001 N` | **PASS** |
| Hover Shaft Power / Torque | `667.2 W` / `2.427 N·m` | ref `~686 W` | — | INFO |
| Hover Figure of Merit (`FM`) | **`0.7733`** | `≥ 0.740` | `+0.0333` | **PASS** |
| $k_F$ (`N/(rad/s)²`) | **`8.8300e-04`** | `8.8350e-04` | `-0.02%` | PASS |
| $k_Q$ (`N·m/(rad/s)²`) | **`3.2000e-05`** | `3.3050e-05` | `-2.81%` | PASS |
| $C_T$ / $C_Q$ | `0.08444` / `0.004029` | — | — | INFO |
| Working Station AoA (`0.30 ≤ r/R ≤ 0.95`) | `4.66° – 7.08°` | peak $L/D$ band | — | INFO |
| Hover Tip Mach (`2,625 RPM`) | `0.308` (`104.7 m/s`) | — | — | INFO |
| Max Gust Thrust (`4,182 RPM`) | **`169.48 N`** (`2679.5 W`) | — | — | INFO |
| Max Gust Tip Mach (`4,182 RPM`) | **`0.490`** | `< 0.65` | `-0.160` | **PASS** |

---

## 2. Structural Strength, Rotor Inertia ($J_r$) & Motor-Prop Lag ($	au_m$)

### 2.1 Mass, Rotational Inertia & Spin-Up Dynamics (Closes Rev 1/2 Open Gap)
- **Single Blade Mass:** `97.0 g` (skin `1.80 → 0.64 mm` prepreg CF + Rohacell `52 kg/m³` core + root cuff)
- **2-Blade Assembly Mass (incl. 20 g hub clamp):** **`214.0 g`**
- **2-Blade Prop Inertia $J_{\text{prop}}$:** `0.006255 kg·m²`
- **P80-class Rotor Bell Inertia $J_{\text{bell}}$:** `0.000515 kg·m²`
- **Total Rotor Inertia $J_r$ (Gazebo `<izz>`):** **`0.006770 kg·m²`**
- **First-Principles Lag @ Hover:** $\tau_{\text{em}} = 0.0326\text{ s}$ · unbraked coast-down $= 0.3848\text{ s}$
- **Updated Gazebo `MulticopterMotorModel`:** `timeConstantUp = 0.0476 s`, `timeConstantDown = 0.1154 s`

### 2.2 Peak Structural Loads at $\Omega_{\max} = 4{,}182\text{ RPM}$ (`1.5×` Gust Factor)

| Structural Check | Computed Value | Gate | Status |
| :--- | ---: | ---: | :---: |
| Centrifugal Root Pull (per blade) | **`2928.6 N`** (`298.6 kgf`) | info | INFO |
| Flapwise Root Moment (`1.5×` / relieved) | `27.06` / `22.31 N·m` | info | INFO |
| Combined Root Stress (cent + flap + lag) | `83.7 MPa` (allow `600 MPa`) | `SF ≥ 4.0` | **PASS** |
| **Blade Root Safety Factor** | **`7.16`** | **`≥ 4.00`** | **PASS** |
| M4 Class 12.9 Double-Shear Hub Bolt | shear SF `6.18` / brg SF `5.97` | `≥ 3.00` | **PASS** |
| **M5 Class 12.9 Double-Shear Hub Bolt** | shear SF **`9.65`** / brg SF **`7.46`** | **`≥ 3.00`** | **PASS** |

---

## 3. PX4 Hexa-X (`SYS_AUTOSTART=6001`) FLU Spin Direction Alignment

> [!NOTE]
> `model.sdf` rotor spin directions & STL handedness were aligned to **true FLU** (`+X` forward, **`+Y` left**, `+Z` up) matching the PX4 6001 specification (`M1 Right=CW, M2 Left=CCW, M3 Front-Left=CW, M4 Back-Right=CCW, M5 Front-Right=CCW, M6 Back-Left=CW`). In `model_pre_prop.sdf`, the FLU `+Y=left` labels were inverted relative to FRD.

---

## 4. Generated Propeller & Simulation Artifacts

| Artifact | Path | Details |
| :--- | :--- | :--- |
| BEMT Station Data | [`prop_30x105_stations.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/prop_30x105_stations.json) | 20 cosine stations, coords, polars |
| BEMT Plot | [`plot_8_propeller_bemt.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_8_propeller_bemt.svg) | Chord/twist, loading, RPM vs bench |
| Structural & $J_r$ Data | [`prop_structural_results.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/prop_structural_results.json) | Centrifugal, flap, bolts, $J_r$, $\tau_m$ |
| FreeCAD CCW / CW | [`prop_30x105_ccw.FCStd`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/prop_30x105_ccw.FCStd) · [`prop_30x105_cw.FCStd`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/prop_30x105_cw.FCStd) | `336.1 cm³`, valid=True/True |
| STEP CCW / CW | [`prop_30x105_ccw.step`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/prop_30x105_ccw.step) · [`prop_30x105_cw.step`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/prop_30x105_cw.step) | Watertight B-Rep exchange |
| Gazebo STLs (m, FLU) | [`prop_30in_ccw.stl`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/meshes/prop_30in_ccw.stl) (`164504` facets) · [`prop_30in_cw.stl`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/meshes/prop_30in_cw.stl) (`164298` facets) | Scaled meters, FLU |
| Updated Full Assembly | [`hexa_x_40kg_rev2.FCStd`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/cad/hexa_x_40kg_rev2.FCStd) | 3 CW + 3 CCW 3D lofted props |
| Updated Gazebo SDF | [`model.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model.sdf) | XML-validated, exact $J_r$ & $\tau_m$ |
