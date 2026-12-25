# 40.84 kg Heavy-Lift Hexa-X Digital Twin (Rev 2)

End-to-end physics, wind/gust loads, parametric **FreeCAD 26.3** CAD assembly, **CalculiX 2.23** 3D FEM, **20-station BEMT** propeller design (`30×10.5 in` CW/CCW lofts), and **Gazebo Harmonic + PX4** simulation handoff for a **10 kg payload heavy-lift Hexa-X UAV** tailored to India hot/high & DGCA/WPC operating requirements.

> **Locked Baseline:** **Rev 2 — Config 2** (`SYS_AUTOSTART=6001`, Flat Hexa-X, `1.760 m` wheelbase, `14S3P 33 Ah` semi-solid battery bank, KV100-class motors, `FLAME 100A 14S` ESCs, `G30×10.5` props, `50.0×2.0 mm T800 UD` carbon booms, `RFD868ux-IND` 866 MHz telemetry).

---

## Key Performance & Verification Summary

| Subsystem | Metric | Value | Gate / Status |
| :--- | :--- | ---: | :---: |
| **Airframe / Mass** | MTOW (loaded / empty) | `40.84 kg` / `30.84 kg` (`10.0 kg` payload) | Locked |
| **Energy / Endurance** | 14S3P 33 Ah semi-solid (`5,128 Wh`) | `50.5 min` (80% DoD, `3.30 V/cell`) · `38.2 min` (`3.50 V/cell`) | **PASS** (`≥ 45 min`) |
| **Hover Point (ISA MSL)** | Power / RPM / `MPC_THR_HOVER` | `4,728.7 W` / `2,625 RPM` / `0.4071` | **PASS** |
| **Hot/High 15 m/s Gust** | EOD TWR (Delhi 45 °C / Bengaluru 920 m) | `1.86:1` / `1.78:1` · Upwind throttle `79.0%` / `82.5%` | **PASS** (no sat) |
| **OMO-4 Redundancy** | 4-motor EOD TWR (MSL / BLR) | `1.39:1` / `1.19:1` | **PASS** (`≥ 1.15` / `1.00`) |
| **CAD Clearances** | Blade-tip gap / GNSS-to-bus EMI / Ground | `118.0 mm` (`15.5% D`) / `287.0 mm` / `456 mm` hub (`200 mm` PL) | **PASS** |
| **CAD 3D Inertia (Loaded)** | `CG` / `Ixx, Iyy, Izz` (FLU, about CG) | `[+0.0001, +0.0001, -0.0314] m` · `4.084, 3.970, 6.631 kg·m²` | Updated in SDF |
| **CalculiX 2.23 FEM** | Boom 1.5× gust VM / Tsai-Hill SF / Defl | `37.5 MPa` CCX (`41.1` analyt.) / `SF = 18.41` / `0.23%` | **PASS** |
| **Boom Modal Analysis** | 1st bending `f1` (CCX `C3D8I` / Timoshenko) | `58.29 Hz` / `51.26 Hz` (rigid root) | **PASS** (`> 50 Hz`)* |
| **Landing Skid 4g Impact** | `1,602 N` + 15° lateral (`30×1.5 mm` CF) | `10.87 MPa` · Stress SF `36.81` · Buckling SF `436.52` | **PASS** (`≥ 2.0`) |
| **BEMT 30×10.5 Propeller** | `T_hover` / `FM` / `k_F` / `k_Q` | `66.751 N` / `0.7733` / `8.834e-4` (`-0.02%`) / `3.212e-5` (`-2.81%`) | **PASS** |
| **Prop Structural & Lag** | `F_c` @ 4,182 RPM / Blade SF / `J_r` / `τ` | `2,928.6 N` / `SF = 7.16` / `0.006770 kg·m²` / `0.0476 s` up | **PASS** |

*\*Note: Compliant bolted single-plate clamps (`35–180 kN·m/rad`) lower `f1` toward the `43.8 Hz` hover 1P band — use gusseted dual-plate shear-clamps and verify with hammer-tap modal testing.*

---

## Visual Results

### Rev 2 Upgrade Trade Study (Config 0–3)
![Rev 2 Upgrade Trade Study](outputs/plot_7_rev2_upgrade_trade.svg)

### Wind, 1-Cosine Gust & MIL-HDBK-1797 Dryden Turbulence Loads
![Wind and Gust Loads](outputs/plot_6_wind_gust_loads.svg)

### 20-Station BEMT 30×10.5 in Propeller Design
![Propeller BEMT Optimization](outputs/plot_8_propeller_bemt.svg)

---

## Repository Structure

```text
.
├── REPORT.md                           # Rev 1 baseline engineering report
├── research/                           # Validated component & environment JSONs (buckets 1–8)
├── model/                              # Physics, wind/gust, trade study, BEMT & prop structural scripts
│   ├── hexacopter_model.py             # Rev 1 first-principles propulsion/mission/inertia model
│   ├── wind_gust_loads.py              # Wind shear, Dryden turbulence & combined arm load model
│   ├── rev2_trade_study.py             # Config 0–3 upgrade trade study
│   ├── bemt_propeller.py               # 20-station BEMT optimizer (NACA 0018 -> Clark Y 11.7%)
│   └── prop_structural_inertia.py      # Centrifugal pull, flap bending, Jr & motor lag tau_m
├── cad/                                # Parametric FreeCAD 26.3 assembly, STEP, DXF & CalculiX FEM
│   ├── hexa_x_40kg_rev2.FCStd          # Full 3D assembly with lofted 3 CW + 3 CCW props
│   ├── hexa_x_40kg_rev2.step           # Full B-Rep exchange assembly (50 solids)
│   ├── prop_30x105_{cw,ccw}.{FCStd,step} # Standalone watertight 3D lofted propellers
│   ├── dxf/                            # 2D CNC profiles (center_plate_upper/lower.dxf)
│   ├── fem/                            # CalculiX C3D8I / B32R input decks & modal/skid outputs
│   ├── build_hexa_x_freecad.py         # Parametric Hexa-X airframe builder + STL/DXF/STEP export
│   ├── build_propeller_freecad.py      # 20-station BSpline CW/CCW loft builder
│   ├── extract_inertia.py              # Exact 3D B-Rep mass & inertia extractor
│   └── run_fem_analysis.py             # CalculiX 2.23 + SciPy 3D Timoshenko FEM runner
├── sim/                                # Gazebo Harmonic & PX4 handoff
│   ├── hexa_x_10kg_india/
│   │   ├── model.sdf                   # Updated SDF (CAD inertia, CW/CCW STLs, Jr, tau_m)
│   │   ├── model_pre_prop.sdf          # Pre-propeller SDF backup
│   │   ├── model_rev2_pre_cad.sdf      # Pre-CAD Rev 2 SDF backup
│   │   ├── model_rev1.sdf              # Rev 1 SDF backup
│   │   └── meshes/                     # Meters-scaled FLU STLs (base_frame, payload_10kg, prop_30in_{cw,ccw})
│   ├── worlds/india_monsoon_gust.sdf   # 12 m/s base + 15 m/s gust world
│   └── hexa_x_10kg_india.params        # PX4 parameters (Rev 1 backup preserved)
├── outputs/                            # Reports, JSON/CSV datasets & SVGs
│   ├── engineering_report_rev2.md      # Rev 2 trade study & monsoon gust report
│   ├── cad_fem_report_rev2.md          # CAD clearances, inertia comparison & CalculiX FEM report
│   └── propeller_design_report.md      # BEMT, structural, Jr & CW/CCW loft report
└── checkpoints/                        # Collected session checkpoints, audit scripts & ReAct prompt
    ├── README.md                       # Checkpoint index & reusable skill blueprints
    ├── checkpoint_01_cad_fem_prop_log.md
    ├── checkpoint_02_repo_review_and_react_log.md
    ├── react_fix_prompt_v2.md
    └── scripts/                        # Reusable CAD/STL/DXF/FEM/SDF verification scripts
```

---

## Quick Start

### 1. Inspect the 3D Assembly in FreeCAD GUI
Install FreeCAD (`brew install --cask freecad` on macOS) and open:
```bash
open -a FreeCAD cad/hexa_x_40kg_rev2.FCStd
```
Press `V` then `F` to fit the full aircraft. Toggle `07_Clearance_Envelopes` (`Spacebar`) to inspect the placeholder rotor clearance disks alongside the lofted 3D CW/CCW propellers (`08_Lofted_Propellers`).

### 2. Re-run the Engineering Pipelines
Pure Python stdlib (no extra packages needed for Rev 1/2 physics):
```bash
python3 model/rev2_trade_study.py
```

FreeCAD bundled Python (`NumPy`, `SciPy`, `FreeCAD`, `ccx`, `gmsh`):
```bash
FC_PY=/Applications/FreeCAD.app/Contents/Resources/bin/python
$FC_PY model/bemt_propeller.py
$FC_PY model/prop_structural_inertia.py
$FC_PY cad/build_hexa_x_freecad.py
$FC_PY cad/extract_inertia.py
$FC_PY cad/run_fem_analysis.py
$FC_PY cad/build_propeller_freecad.py
python3 cad/update_sdf_prop_report.py
```

---

## Prototype Action Items & Open Caveats
1. **Motor 14S Voltage Rating:** Confirm written T-Motor approval for `P80 III KV100` on **14S (`58.8 V` peak)**, or swap to a factory 14S-rated `KV85–KV95` heavy-lift stator (datasheet lists 6–12S).
2. **Bolted Boom-Clamp Stiffness:** Use **gusseted dual-plate shear-clamps** and run a physical hammer-tap modal test on the `50×2.0 mm T800 UD` arm assembly to confirm `f1 > 50 Hz`.
3. **Battery Pack Envelope:** Verify exact physical `L×W×H` of the Tattu 14S 33 Ah semi-solid soft-pack (modeled here as `240 × 112 × 82 mm` matching mass `5.4865 kg`) before CNC cutting the `460 mm` center plates.
4. **Conservative `3.50 V/cell` Gust Cutoff:** At `3.60 V/cell` EOD OCV, a full 15 m/s gust dips to `3.37–3.40 V/cell`. Set PX4 `BAT_LOW_THR = 0.28` (`~3.72 V/cell` OCV RTL trigger) to preserve `≥ 3.50 V/cell` during landing gusts.
5. **Controller Retuning:** Retune PX4 rate PID/filter gains against the exact CAD inertia (`+11%` to `+15%` higher than the initial Rev 2 point-mass estimate).

---

## Reports Index
- [Rev 1 Baseline Report](REPORT.md)
- [Rev 2 Wind/Gust & Trade Study Report](outputs/engineering_report_rev2.md)
- [CAD, Mass Properties & CalculiX FEM Report](outputs/cad_fem_report_rev2.md)
- [30×10.5 in Propeller BEMT & Structural Report](outputs/propeller_design_report.md)
- [Checkpoints & Skill Extraction Archive](checkpoints/README.md) ([CAD/FEM/Propeller Log](checkpoints/checkpoint_01_cad_fem_prop_log.md) · [Repo Review & ReAct Log](checkpoints/checkpoint_02_repo_review_and_react_log.md))
