# Engineering Report — Rev 2: Wind, Gust & Turbulence Loads + Structural/Propulsion Upgrades

> **Status:** `bucket_8_rev2_upgrades.json` → `wind_gust_loads.py` → `rev2_trade_study.py` → `export_rev2_sim_and_plots.py` — **all exit code `0`, all JSON/SDF/World/SVG XML validated PASS.**
> **Rev 1 preservation:** All Rev 1 research, scripts, outputs, and backups (`sim/hexa_x_10kg_india/model_rev1.sdf`, `sim/hexa_x_10kg_india_rev1.params`) remain intact.

---

## 1. Executive Summary & Rev 2 Winner

Rev 2 resolves all three Rev 1 flags (**unmodeled wind/gusts**, **hot/high EOD TWR collapse**, and **27.8 Hz arm resonance**).

**Selected Winner — Config 2 (`14S3P 33 Ah` Semi-Solid + KV100-class + `FLAME 100A 14S` + `50×2.0 mm T800 UD` booms):**
- **MTOW:** **40.84 kg** (`5,128.2 Wh` pack energy, `10.0 kg` payload, India **DGCA Medium** category)
- **ISA MSL Hover Endurance (80% DoD, 3.30 V floor):** **50.5 min** (**+3.1 min** vs Rev 1; `38.2 min` at ultra-conservative `3.50 V/cell` cutoff)
- **Hover Power / Throttle (ISA MSL):** **4,728.7 W** @ `2,625 RPM` · **`MPC_THR_HOVER = 0.4071`** (down from `0.5093` in Rev 1!)
- **Hot/High EOD TWR (15 m/s Gust):** **1.86:1** (Delhi 45 °C), **1.78:1** (Bengaluru 920 m, 34 °C), **1.66:1** (2,000 m)
- **Symmetric 4-Motor OMO TWR (EOD):** **1.39:1** (MSL), **1.24:1** (Delhi), **1.19:1** (Bengaluru), **1.11:1** (2,000 m)
- **Upwind Motor Throttle (15 m/s Monsoon Gust):** **70.8%–88.2%** across all 5 Indian cases — **ZERO saturation**
- **Arm Structural & Modal (`50×2.0 mm T800 UD`):** $f_n = \mathbf{53.7\text{ Hz}}$ (`> 50 Hz` target, safely above hover 1P ~43.8 Hz), Von Mises **SF = 17.1**, tip deflection **< 0.3%**

> [!WARNING]
> **Two Actionable Caveats for Prototype Build:**
> 1. **Motor 14S Voltage Rating:** T-Motor's published datasheet rates the `P80 III KV100` for **6–12S LiPo** (`≤ 50.4 V`), even though it is commonly catalog-paired with the `FLAME 100A 14S`. Before ordering hardware, **either obtain written T-Motor sign-off for 14S (`58.8 V` peak) winding insulation & core saturation, or swap to a factory 14S-rated `KV85–KV95` heavy-lift stator**.
> 2. **Conservative `3.50 V/cell` Transient Gust Floor:** At `3.60 V/cell` EOD OCV, a full 15 m/s gust spike drops loaded cell voltage to `3.37–3.40 V/cell` (**PASS** vs `3.30 V/cell` hard cutoff, **FAIL** vs `3.50 V/cell` floor). Setting PX4 **`BAT_LOW_THR = 0.28`** (`~3.72 V/cell` OCV) ensures 15 m/s return/landing gusts stay **≥ 3.50 V/cell**.

---

## 2. Config 0–3 Upgrade Trade Study Comparison (10 kg PL, 15 m/s Gust)

| Configuration | MTOW (kg) | End 80% DoD (3.30 V) | End 80% DoD (3.50 V) | BLR EOD TWR | Delhi EOD TWR | MSL OMO-4 | BLR OMO-4 | BLR 15 m/s Thr% | Arm $f_n$ (Hz) | VM SF | All Gates? |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **Config 0** (Rev 1: 12S KV100, 40×2 T700) | 38.23 | 47.4 min | 34.1 min | 1.42 | 1.48 | 1.10 | **0.94** | **105.9%** (SAT) | **27.8** | 10.7 | **NO** |
| **Config 1** (12S KV120 + G29×9.5, 50×2 T800) | 38.70 | **43.9 min** | 30.4 min | 2.33 | 2.33 | 1.55 | 1.55 | 64.4% | 54.9 | 19.1 | **NO** |
| **Config 2 ★** (14S KV100\*, 50×2 T800) | **40.84** | **50.5 min** | **38.2 min** | **1.78** | **1.86** | **1.39** | **1.19** | **82.5%** | **53.7** | **17.1** | **YES** |
| **Config 3** (12S KV100 + 7.5 kg Derate, 50×2) | 38.80 | 46.3 min | 33.0 min | 1.49 | 1.56 | 1.09 | **0.99** | **102.4%** (SAT) | 54.5 | 22.9 | **NO** |

Visual comparison: [`plot_7_rev2_upgrade_trade.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_7_rev2_upgrade_trade.svg).

**Acceptance Gates Evaluated:**
- Hover endurance ≥ 45.0 min (ISA MSL, 80% DoD)
- Hot/high EOD TWR ≥ 1.60:1 (Delhi 45 °C & Bengaluru 920 m) with **zero motor saturation** in 15 m/s gust
- Symmetric 4-motor OMO TWR ≥ 1.15:1 (MSL) & ≥ 1.00:1 (Delhi/Bengaluru)
- Arm 1st bending mode $f_n > 50\text{ Hz}$, combined gust Von Mises SF ≥ 3.0, tip deflection < 1.5%

---

## 3. Wind, Gust & Turbulence Load Results

### 3.1 Power-Law Wind Shear Profile (0–120 m AGL, $\alpha = 0.20$)

| Height AGL (m) | $V_{10} = 12\text{ m/s}$ | $V_{10} = 15\text{ m/s}$ | $V_{10} = 18\text{ m/s}$ |
| ---: | ---: | ---: | ---: |
| 10 m | 12.00 m/s | 15.00 m/s | 18.00 m/s |
| 30 m | 14.95 m/s | 18.69 m/s | 22.42 m/s |
| 60 m | 17.17 m/s | 21.46 m/s | 25.76 m/s |
| 90 m | 18.62 m/s | 23.28 m/s | 27.93 m/s |
| 120 m | 19.73 m/s | 24.66 m/s | 29.59 m/s |

### 3.2 60 s Severe Dryden Turbulence (MIL-HDBK-1797 @ 60 m AGL, 100 Hz)
- Scale lengths & RMS intensities: $L_u = L_v = 219.7\text{ m}$, $L_w = 60.0\text{ m}$, $\sigma_u = \sigma_v = 3.85\text{ m/s}$, $\sigma_w = 2.50\text{ m/s}$.
- Superimposed discrete 1-cosine gusts: `15 m/s` horizontal (`Tg = 1.5 s` & `3.0 s`) + `±5 m/s` vertical (`Tg = 1.5 s`).
- **Rev 1 (40×2 T700, Bengaluru EOD) peak:** `V_rel = 23.2 m/s`, upwind throttle **`105.9%` (SATURATED)**, `I_ESC = 37.2 A`, min `V_cell = 3.398 V`, arm root VM = `27.8 MPa` (vs `17.3 MPa` on `50×2.0 mm T800`, **−38% stress reduction**).
- Plot: [`plot_6_wind_gust_loads.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_6_wind_gust_loads.svg).

### 3.3 15 m/s Monsoon Gust Pass-Fail Matrix — Config 2 Winner (5 Indian Cities/Altitudes)

| Case | PL (kg) | Total Drag (N) | Tilt (°) | Upwind Thr% | Sat? | ESC Peak (A) | $V_{\text{cell}}$ EOD (V) | ≥ 3.30 V | ≥ 3.50 V | EOD TWR | OMO-4 TWR |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: |
| **ISA MSL (15 °C)** | 10.0 | 62.3 | 8.8° | 70.8% | OK | 40.1 A | 3.399 V | PASS | FAIL\* | 2.08 | 1.39 |
| **Delhi (216 m, 45 °C)** | 10.0 | 55.8 | 7.9° | 79.0% | OK | 40.0 A | 3.386 V | PASS | FAIL\* | 1.86 | 1.24 |
| **Hyderabad (536 m, 42 °C)** | 10.0 | 54.5 | 7.7° | 81.0% | OK | 40.0 A | 3.383 V | PASS | FAIL\* | 1.81 | 1.21 |
| **Bengaluru (920 m, 34 °C)** | 10.0 | 53.5 | 7.6° | 82.5% | OK | 40.0 A | 3.381 V | PASS | FAIL\* | 1.78 | 1.19 |
| **High-Alt (2,000 m, 17 °C)** | 10.0 | 50.1 | 7.1° | 88.2% | OK | 40.0 A | 3.373 V | PASS | FAIL\* | 1.66 | 1.11 |

*\*At `3.60 V/cell` EOD OCV. Mitigated operationally via `BAT_LOW_THR = 0.28` (`~3.72 V/cell` OCV RTL trigger).*

### 3.4 10 kg Payload Mount Check (15 m/s Lateral Gust + 30° Bank)
- Lateral gust force: **19.3 N** · Combined shear at 30° bank: **68.3 N** · Axial tension: **84.9 N** · Pendulum torque: **15.7 N·m**
- Against `1,200 N` allowable latch rating: **Shear SF = 17.56** (**PASS**, target ≥ 4.0)

---

## 4. Combined Arm Structural & Modal Analysis (1.5× Peak Gust Load)

Loads: $M_z = 142.8\text{ N}\cdot\text{m}$ (vertical), $M_y = 2.8\text{ N}\cdot\text{m}$ (in-plane H-force + drag), $T_{\text{arm}} = 8.7\text{ N}\cdot\text{m}$ (reaction + flapping).

| Carbon Boom Option | $\Delta m$ (6×) | $E$ / $G$ (GPa) | $\sigma_{\text{VM}}$ (MPa) | VM SF | Tsai-Hill SF | Defl (%) | Twist (°) | $f_n$ (Hz) | Pass `>50 Hz`? |
| :--- | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `40×2.0 mm T700` (Rev 1) | +0.00 kg | 70 / 4.5 | 66.2 | 9.06 | 8.69 | 1.04% | 0.84° | 27.8 | **NO** |
| `50×2.0 mm T700` | +0.39 kg | 70 / 4.5 | 41.1 | 14.60 | 13.99 | 0.52% | 0.42° | 39.3 | **NO** |
| **`50×2.0 mm T800 UD` ★** | **+0.39 kg** | **135 / 5.0** | **41.1** | **19.46** | **18.42** | **0.27%** | **0.38°** | **54.5**\* | **YES** |
| `50×2.5 mm T800 UD` | +0.90 kg | 135 / 5.0 | 33.9 | 23.60 | 22.33 | 0.22% | 0.31° | 59.5 | **YES** |

*\*Drops slightly from `54.5 Hz` to **`53.7 Hz`** in Config 2 with the +30 g heavier `FLAME 100A 14S` ESC pod.*

---

## 5. Updated Simulation Handoff (Gazebo Harmonic + PX4)

All XML files parsed cleanly (`ElementTree` exit `0`):
- **Model SDF (Rev 2):** [`sim/hexa_x_10kg_india/model.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model.sdf) (Rev 1 saved at [`model_rev1.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model_rev1.sdf))
  - Mass: `40.84 kg` total · CG: `[0.000, 0.000, -0.0303] m` · Inertia: `Ixx = 3.609`, `Iyy = 3.568`, `Izz = 5.781 kg·m²`
  - `maxRotVelocity = 437.98 rad/s`, `motorConstant = 8.835e-4`, `momentConstant = 0.03741 m`, `rotorDragCoefficient = 1.8e-4`, `rollingMomentCoefficient = 1.0e-5`, `<enable_wind>true</enable_wind>` on `base_link` and all 6 rotors
- **Wind Test World:** [`sim/worlds/india_monsoon_gust.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/worlds/india_monsoon_gust.sdf) (`gz-sim-wind-effects-system`, `12 m/s` base, `±25%` sinusoidal gust to `15 m/s`, Gaussian vertical turbulence `σ = 2.5 m/s`)
- **PX4 Params (Rev 2):** [`sim/hexa_x_10kg_india.params`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india.params) (Rev 1 saved at [`hexa_x_10kg_india_rev1.params`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india_rev1.params))
  - `MPC_THR_HOVER = 0.4071`, `MPC_TILTMAX_AIR = 30.0`, `BAT1_N_CELLS = 14`, `BAT1_V_EMPTY = 3.50`, `BAT_LOW_THR = 0.28`
  - EKF2 drag/wind fusion enabled: `EKF2_DRAG_CTRL = 1`, `EKF2_BCOEF_X/Y = 97.2`, `EKF2_MCOEF = 0.15`

---

## 6. Rev 2 Artifact Index
- Research: [`bucket_8_rev2_upgrades.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/bucket_8_rev2_upgrades.json)
- Models: [`wind_gust_loads.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/wind_gust_loads.py), [`rev2_trade_study.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/rev2_trade_study.py), [`export_rev2_sim_and_plots.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/export_rev2_sim_and_plots.py)
- Data: [`wind_gust_results.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/wind_gust_results.json), [`rev2_trade_results.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/rev2_trade_results.json), [`rev2_config_comparison.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/rev2_config_comparison.csv), [`rev2_wind_gust_matrix.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/rev2_wind_gust_matrix.csv), [`wind_gust_timeseries.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/wind_gust_timeseries.csv)
- Plots: [`plot_6_wind_gust_loads.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_6_wind_gust_loads.svg), [`plot_7_rev2_upgrade_trade.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_7_rev2_upgrade_trade.svg)
