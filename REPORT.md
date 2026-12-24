# Aerospace Systems Engineering Report: 10 kg-Payload Heavy-Lift Hexacopter (India)

> **Pipeline status:** `Research (PASS, 123 params, 0 errors)` → `Validate (PASS)` → `First-Principles Python Model (exit 0)` → `Plots & PX4/Gazebo Harmonic Export (XML PASS)` → `Report`
>
> **Input scope note:** The supplied prompt terminated after the Phase 1 JSON schema block (`bucket_1.json`–`bucket_7.json`). To execute the complete autonomous pipeline without pausing, the 7 canonical aerospace engineering buckets were defined, grounded via web/datasheet lookups, strictly validated in SI units, modeled from first principles, and exported for PX4 + Gazebo Harmonic + ROS 2.

---

## 1. Executive Summary

The converged baseline is an India-compliant, flat **Hexa-X** heavy-lift UAS (`SYS_AUTOSTART = 6001`) carrying a **10.0 kg payload** using **6× T-Motor P80 III KV100** motors, **G30×10.5** carbon fiber propellers, **FLAME 80A 12S V2.0** ESCs, and a **12S3P Tattu 33 Ah semi-solid-state Li-ion** battery bank (**4,395.6 Wh**, 14.60 kg).

| Key Metric | Converged Value | Target / Limit | Status |
| :--- | :--- | :--- | :--- |
| **DGCA UAS Category** | **Medium** (`>25 kg` to `≤150 kg`) | Drone Rules 2021 | **COMPLIANT** (TC, UIN, RPC req.) |
| **WPC RF Bands (India)** | `866 MHz` / `2.44 GHz` / `5.80 GHz` | **No 915 MHz** | **COMPLIANT** (ETA req.) |
| **Payload / MTOW** | **10.0 kg / 38.23 kg** (26.2% payload) | 10 kg payload | **PASS** |
| **Wheelbase / Outer Diameter** | **1.760 m / 2.522 m** | Tip gap ≥ 10% D | **PASS** (0.118 m = **15.5% D**) |
| **Hover Power (ISA MSL)** | **4,297.8 W** (8.99 gf/W @ 2,540 RPM) | High efficiency | **PASS** (FM = 0.747) |
| **Hover Endurance (ISA MSL)** | **47.4 min** (80% DoD) / **49.0 min** (85% DoD) | ≥ 45 min | **PASS** |
| **Mixed Mission Endurance (MSL)** | **50.9 min** (80% DoD) / **53.6 min** (85% DoD) | ≥ 45 min | **PASS** |
| **Static TWR (44.4 V / 50.4 V)** | **1.96:1 / 2.39:1** (EOD 80% DoD: **1.62:1**) | ≥ 2.0:1 nom / ≥ 1.6:1 EOD | **MARGINAL** (−0.04 at 44.4 V) |
| **Arm Bending SF (40×2 mm T700)** | **SF = 9.53** (63.0 MPa vs 600 MPa) | SF ≥ 3.0 | **PASS** (Defl. 0.99%) |
| **Arm 1st Bending Mode vs 1P** | **27.8 Hz** vs **42.3 Hz** hover 1P | Avoid resonance | **FLAG** (spool-up crossing @ ~1,670 RPM) |
| **Optimal Cruise / Range (MSL)** | **12 m/s** (3,417 W) / **19 m/s** (56.5 km) | — | Mapped |

**Primary Engineering Takeaways:**
1. **Semi-solid-state energy density (≥ 290–300 Wh/kg pack-level) is mandatory** for hitting 45+ min endurance with a 10 kg payload on a flat Hexa-X. A cylindrical Molicel P50B build (~215 Wh/kg pack-level) falls to **39.1 min** due to mass compounding.
2. **Hot & high India operations derate endurance by 3–6 min and EOD TWR significantly:** In Delhi (45 °C), Bengaluru (920 m, 34 °C), and 2,000 m MSL, static EOD TWR drops to **1.43:1**, **1.37:1**, and **1.27:1** respectively with P80 III KV100. For regular high-altitude/45 °C heavy-lift missions, consider **de-rating payload to 6–8 kg** or adopting a higher-KV/larger-stator propulsion option with a slightly larger battery trade.
3. **Structural resonance note:** The 40×2 mm T700 CF arm easily passes strength (SF = 9.53) and deflection (6.5 mm = 0.99%), but its estimated first bending frequency (27.8 Hz) sits below hover 1P (42.3 Hz), requiring fast spool-up through ~1,670 RPM or upgrading to a stiffer **50 mm OD / T800-M40J** layup.

---

## 2. Research Validation Summary

Validated by [`validate_research.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/validate_research.py) across [`bucket_1.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/bucket_1.json) – [`bucket_7.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/bucket_7.json):

- **Total parameters:** `123` (strict SI units, snake_case keys, numeric values, zero duplicates)
- **Confidence breakdown:** `VERIFIED_DATASHEET`: **49 (39.8%)**, `VERIFIED_REGULATION`: **22 (17.9%)**, `ENGINEERING_ESTIMATE`: **52 (42.3%)**
- **Open gaps logged:** `26` items tracked for lab testing / vendor quotes / legal sign-off
- **India compliance assertions:** `0 errors` (no 915 MHz anywhere; Green Zone ≤ 120 m; tip gap ≥ 10% D)

Full query/observation audit trail: [`sources_log.md`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/sources_log.md).

---

## 3. India Regulatory & RF Compliance Matrix

| Domain | Requirement / Rule | Design Implementation | Status |
| :--- | :--- | :--- | :--- |
| **Weight Class** | DGCA Drone Rules 2021 (Rule 5): `>25 kg` to `≤150 kg` = **Medium** | Converged MTOW = **38.23 kg** | **COMPLIANT** |
| **Certification & ID** | Rule 23 Type Certificate (QCI/ATE) & Rule 14 UIN (Digital Sky / eGCA) | Tracked in program certification checklist | **REQUIRED BEFORE OPS** |
| **Pilot Credential** | Drone (Amendment) Rules 2022/2023: RPTO Remote Pilot Certificate (RPC) | Non-passport ID accepted (2023 amendment) | **REQUIRED BEFORE OPS** |
| **Airspace / Ceiling** | Green Zone ≤ **120 m (400 ft) AGL** without prior ATC clearance | PX4 `GF_MAX_VER_DIST = 120.0 m`, `GF_ACTION = 2` (RTL) | **COMPLIANT** |
| **Sub-GHz Telemetry** | WPC G.S.R. 564(E) / 853(E): **865–867 MHz** (1 W cond. / 4 W ERP) | **RFD868ux-IND @ 866.0 MHz** (+30 dBm cond., ≤3 dBi dipole) | **COMPLIANT** |
| **915 MHz Ban** | 902–928 MHz NOT license-exempt in India | Enforced by automated validator (`uses_915_mhz = false`) | **COMPLIANT** |
| **Backup RC / C2** | WPC G.S.R. 45(E): **2400–2483.5 MHz** | 2.44 GHz RC RX (confirm WLAN vs SRD 14 dBm ETA class) | **VERIFY ETA** |
| **HD Video / Datalink** | WPC G.S.R. 1048(E): **5725–5875 MHz** (outdoor/indoor RLAN, 1 W cond. / 4 W EIRP) | **SIYI HM30 @ 5.8 GHz** | **COMPLIANT** (ETA req.) |

---

## 4. Converged Architecture & Mass Budget

| Subsystem | Component / Spec | Mass (kg) | % MTOW | Continuous Power (W) | Confidence |
| :--- | :--- | ---: | ---: | ---: | :--- |
| **Payload** | Mission cargo / sensor pod | 10.000 | 26.2% | 0.0* | Requirement |
| **Battery Bank** | 3× Tattu 12S 33 Ah semi-solid (12S3P, 4,395.6 Wh) | 14.598 | 38.2% | — (I²R in model) | `VERIFIED_DATASHEET` |
| **Motors (×6)** | T-Motor P80 III KV100 (36N42P, Rm = 48 mΩ) | 3.894 | 10.2% | 4,254.8 (prop bus) | `VERIFIED_DATASHEET` |
| **ESCs (×6)** | T-Motor FLAME 80A 12S V2.0 (IP56/57) | 0.654 | 1.7% | (incl. in bench) | `VERIFIED_DATASHEET` |
| **Propellers (×6)** | T-Motor G30×10.5 CF (2-blade + hub est.) | 1.284 | 3.4% | — | `ENGINEERING_ESTIMATE` |
| **Bare Airframe** | Custom T700 CF Hexa-X (1.76 m WB, 40×2 mm arms, skids) | 5.800 | 15.2% | — | `ENGINEERING_ESTIMATE` |
| **Payload Mount** | Quick-release vibration-isolated cradle | 0.450 | 1.2% | — | `ENGINEERING_ESTIMATE` |
| **Avionics & Wiring** | Cube Orange+, 2× Here4 RTK, Orin NX, RFD868ux-IND, HM30, PDB, sensors | 1.550 | 4.1% | 43.0 | Mixed |
| **TOTAL (MTOW)** | **Flat Hexa-X (Loaded)** | **38.230** | **100.0%** | **4,297.8** | — |

*\*Payload power budgeted separately if active sensor payload draws >10 W (note: +50 W reduces endurance by ~0.5 min).*

Visual breakdown: [`plot_2_mass_power_breakdown.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_2_mass_power_breakdown.svg).

---

## 5. Propulsion Calibration & Trade Study

### 5.1 T-Motor P80 III KV100 + G30×10.5 First-Principles Fit (14 Bench Points)
Regressing the published 14-point 12S bench table (`tmotor.jp`, [`propulsion_calibration.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/propulsion_calibration.csv)) with coupled motor electrical balance ($P_{\text{elec}} = P_{\text{shaft}} + I_m^2 R_m + K_e I_0 \omega$):
- **$k_F$ (`motorConstant`)** = `8.83536e-4 N/(rad/s)²` (**$R^2 = 0.99961$**)
- **$k_Q$** = `3.30546e-5 N·m/(rad/s)²` (**$R^2 = 0.99930$**)
- **`momentConstant` ($k_M/k_F$)** = `0.03741 m`
- **Non-dimensional coefficients:** $C_T = 0.0845$, $C_Q = 0.00415$
- **Hover Figure of Merit:** `FM = 0.747` ($\kappa_{\text{eff}} = 1.338$)
- **Plot:** [`plot_1_propulsion_calibration.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_1_propulsion_calibration.svg)

### 5.2 Propulsion Candidate Comparison (12S3P 33 Ah, 10 kg Payload, ISA MSL)

| Candidate | Prop Mass (kg) | MTOW (kg) | Hover FM | Hover Power (W) | Eff (gf/W) | TWR (44.4 V) | Endurance (80% / 85% DoD) | Tip Gap (% D) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **P80 III KV100 + G30×10.5 (SELECTED)** | **5.83** | **38.23** | **0.747** | **4,298** | **8.99** | **1.96:1** | **47.4 / 49.0 min** | **15.5%** |
| U12 II KV120 + G30×10.5 | 6.82 | 39.22 | 0.639 | 5,111 | 7.74 | 2.75:1 | 37.5 / 37.5 min\* | 15.5% |
| U13 II KV130 + G32×11 | 8.39 | 40.79 | 0.633 | 5,078 | 8.10 | 2.88:1 | 37.7 / 37.7 min\* | 8.3% |

*\*Stops early on `3.30 V/cell` under-load voltage cutoff due to higher current draw (~120–125 A) causing larger $I \cdot R$ sag.*

---

## 6. Battery Configuration Trade Study (P80 III KV100, 10 kg Payload, ISA MSL)

| Battery Configuration | Pack Wh/kg | Batt Mass (kg) | Energy (Wh) | MTOW (kg) | TWR (44.4 V) | Endurance (80% / 85% DoD) | Max C-Rate |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 12S2P Tattu 33 Ah | 301.1 | 9.73 | 2,930 | 33.36 | 2.25:1 | 38.4 / 39.3 min | 1.36 C |
| 12S3P Tattu 30 Ah | 271.8 | 14.70 | 3,996 | 38.33 | 1.96:1 | 42.7 / 43.6 min | 1.23 C |
| **12S3P Tattu 33 Ah (BASELINE)** | **301.1** | **14.60** | **4,396** | **38.23** | **1.96:1** | **47.4 / 49.0 min** | **1.10 C** |
| 12S4P Tattu 25 Ah | 293.0 | 15.15 | 4,440 | 38.78 | 1.94:1 | 46.9 / 48.7 min | 1.12 C |
| 12S4P Tattu 33 Ah | 301.1 | 19.46 | 5,861 | 43.10 | 1.74:1 | 52.9 / 54.6 min | 0.99 C |
| 12S20P Molicel P50B (est. pack) | 214.9 | 20.10 | 4,320 | 43.73 | 1.63:1 | 39.1 / 40.7 min | 1.33 C |

Notice the `12S3P` bank operates at **~0.98–1.10 C**, well below the semi-solid pack's **3 C continuous rating**, giving strong thermal safety margin in Indian summers.

---

## 7. Performance Polar, Mission Discharge & India Hot/High Envelope

### 7.1 India Atmospheric Envelope (10 kg Payload, Pure Hover)

| Operating Case | Alt (m) | Temp (°C) | $\rho$ (kg/m³) | Hover Power (W) | Hover RPM | TWR (44.4 V) | EOD TWR (80% DoD) | Endurance (80% / 85% DoD) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **ISA MSL** | 0 | 15.0 | 1.2250 | 4,298 | 2,540 | 1.96:1 | **1.62:1** | **47.4 / 49.0 min** |
| **New Delhi Hot Day** | 216 | 45.0 | 1.0814 | 4,559 | 2,703 | 1.76:1 | 1.43:1 | 44.4 / 45.4 min |
| **Hyderabad Hot Day** | 536 | 42.0 | 1.0507 | 4,621 | 2,742 | 1.71:1 | 1.39:1 | 43.7 / 44.6 min |
| **Bengaluru Summer** | 920 | 34.0 | 1.0293 | 4,667 | 2,770 | 1.68:1 | 1.37:1 | 43.2 / 44.0 min |
| **High-Alt (2,000 m)** | 2,000 | 17.0 | 0.9545 | 4,837 | 2,877 | 1.57:1 | 1.27:1 | 41.5 / 42.0 min |

Plots: [`plot_3_speed_power_polar.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_3_speed_power_polar.svg) · [`plot_4_mission_discharge.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_4_mission_discharge.svg) · [`plot_5_sweeps_envelope.svg`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/plot_5_sweeps_envelope.svg).

### 7.2 Mixed Mission Simulation (ISA MSL)
Profile: Climb 100 m @ 3 m/s (34 s) → Outbound cruise 12 m/s (300 s) → Hover station-keep → Return cruise 12 m/s → Controlled descent @ 2 m/s:
- **80% DoD (20% reserve):** **50.9 min**, 3,473 Wh delivered, 150 Wh $I^2R$ loss, min cell **3.39 V**, EOD TWR **1.66:1**.
- **85% DoD (15% reserve):** **53.6 min**, 3,669 Wh delivered, 161 Wh $I^2R$ loss, min cell **3.33 V**, EOD TWR **1.60:1**.

### 7.3 One-Motor-Out (OMO) Assessment
- Remaining 5 healthy motors at 44.4 V produce **1.64:1** total thrust-to-weight (can arrest descent).
- Symmetric yaw-balanced 4-motor hover produces **1.31:1** thrust-to-weight (**margin exists** for emergency controlled descent/landing at ISA MSL, degraded in hot/high conditions).

---

## 8. Structural Check & Rigid-Body Inertia

### 8.1 Cantilever Carbon-Fiber Arm Check (40 mm OD × 2 mm Wall T700, $L_{\text{free}} = 0.660\text{ m}$)
At **1.5× peak bench thrust** (`206.1 N` limit load):
- Root bending moment: **136.0 N·m**
- Root bending stress: **63.0 MPa** vs 600 MPa allowable → **Safety Factor = 9.53** (PASS)
- Tip deflection: **6.53 mm** (**0.99%** of free length, PASS < 2%)
- **Modal flag:** First cantilever bending frequency $f_n \approx \mathbf{27.8\text{ Hz}}$ vs hover 1P = **42.3 Hz** ($f_n/f_{1P} = 0.66$). Mitigate via rapid idle-to-hover spool-up past ~1,670 RPM **or** step up to a 50 mm OD / higher-modulus tube during detailed CAD/FEA.

### 8.2 CG & Principal Moments of Inertia (Hub Origin, FLU Body Frame)

| Configuration | Mass (kg) | CG `[x, y, z]` (m) | $I_{xx}$ (kg·m²) | $I_{yy}$ (kg·m²) | $I_{zz}$ (kg·m²) |
| :--- | ---: | :--- | ---: | ---: | ---: |
| **Loaded (10 kg payload)** | 38.230 | `[0.000, 0.000, -0.034]` | **3.453** | **3.417** | **5.501** |
| **Empty (0 kg payload)** | 28.230 | `[0.000, 0.000, +0.035]` | 2.807 | 2.770 | 5.351 |

---

## 9. PX4 + Gazebo Harmonic + ROS 2 Simulation Handoff

All generated files are XML-verified and ready for SITL import:
- Gazebo Harmonic SDF: [`sim/hexa_x_10kg_india/model.sdf`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model.sdf) & [`model.config`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/model.config)
- PX4 Parameters (`SYS_AUTOSTART=6001`): [`sim/hexa_x_10kg_india.params`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india.params)
- ROS 2 uXRCE-DDS Manifest: [`sim/ros2_uxrce_interface.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/ros2_uxrce_interface.json)

---

## 10. Top Open Gaps & Risk Register (Pre-Prototype Action List)

| Priority | Item | Source Bucket | Mitigation / Test |
| :--- | :--- | :--- | :--- |
| **HIGH** | Static thrust-stand torque ($Q$) & `momentConstant` measurement at 40/44.4/50.4 V | `bucket_3` | Instrument 1× P80 III + G30×10.5 + FLAME 80A V2.0 on load-cell + torque-cell rig |
| **HIGH** | Semi-solid 12S 33 Ah pulse DC IR & thermal fade at 45 °C ambient | `bucket_4` | Pulse discharge test (30/60/90 A) at 25 °C and 45 °C across 0–90% DoD |
| **HIGH** | DGCA Type Certificate (Medium >25 kg) & WPC ETA classification (2.4 GHz GSR 45(E) vs 1047(E)) | `bucket_1` | Engage QCI-authorized testing entity + WPC Saral Sanchar consultant |
| **MEDIUM** | Hot/high EOD TWR margin (1.37:1 Bengaluru, 1.27:1 at 2,000 m) | `bucket_2`/`3` | Enforce payload cap (6–8 kg) above 1,000 m or 40 °C, or test KV110–120/14S upgrade |
| **MEDIUM** | Arm 1st bending frequency (27.8 Hz) crossing during spool-up (~1,670 RPM) | `bucket_5` | Modal hammer test + CAD/FEA; consider 50 mm OD / higher-modulus boom |
| **MEDIUM** | Verify G30×10.5 mass (`97 g` single-blade vs complete 2-blade assembly) | `bucket_3` | Weigh physical flight propeller set + hub clamp |
| **LOW** | ESC step-response lag (`timeConstantUp/Down`) & NavIC L5/L1 GNSS option | `bucket_6`/`7` | Bench tachometer step response; evaluate NavIC-capable RTK receiver |

---

## 11. Workspace Artifact Index

- **Research JSONs:** [`bucket_1.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/bucket_1.json) – [`bucket_7.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/bucket_7.json), [`sources_log.md`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/research/sources_log.md)
- **Python Pipeline:** [`validate_research.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/validate_research.py), [`hexacopter_model.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/hexacopter_model.py), [`export_sim_configs.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/export_sim_configs.py), [`generate_plots.py`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/model/generate_plots.py)
- **Data Outputs:** [`model_results.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/model_results.json), [`propulsion_calibration.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/propulsion_calibration.csv), [`sweep_speed_polar.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/sweep_speed_polar.csv), [`sweep_payload.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/sweep_payload.csv), [`sweep_altitude.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/sweep_altitude.csv), [`mission_discharge.csv`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/mission_discharge.csv)
- **Plots (SVG):** `plot_1` through `plot_5` in [`outputs/`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/outputs/)
- **Simulation Package:** [`sim/hexa_x_10kg_india/`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india/), [`hexa_x_10kg_india.params`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/hexa_x_10kg_india.params), [`ros2_uxrce_interface.json`](file:///Users/meynesh/Documents/Drone/drone_digital_twin/sim/ros2_uxrce_interface.json)
