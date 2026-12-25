# Phase 2 Master ReAct Research Report
**Hexa-X 40.84 kg India Digital Twin — Structural Hardening, Aero Fairing, CFD/FSI, Reliability & Remote Sensing Payloads**

> **Status:** All 5 research buckets (`bucket_9`–`bucket_13`), **112 strict-SI parameters**, quantitative verification script, and machine-readable Phase 2 Gate Spec complete. Zero existing Rev 1 or Rev 2 CAD/SDF/research files were modified.
> **Verification Script:** [phase2_research_checks.py](file:///Users/deepkumar/Documents/hexa-x-40kg-digital-twin/model/phase2_research_checks.py) (`ALL CHECKS PASS`, exit `0`)
> **Machine-Readable Spec:** [phase2_design_spec.json](file:///Users/deepkumar/Documents/hexa-x-40kg-digital-twin/outputs/phase2_design_spec.json)

---

## 1. Executive Summary & Closed Rev 2 Risks

Phase 2 research evaluated our locked **Rev 2 Config 2** baseline (`40.84 kg` MTOW, `10.0 kg` payload, `14S3P` `5,128.2 Wh`, `50×2.0 mm` T800 UD booms, `30×10.5 in` Rohacell 52/CF blades, `43.75 Hz` hover 1P) against commercial remote sensing payloads, high-cycle fatigue/SIMP tooling, RF-transparent fairing design, 3D rotor CFD/FSI/crashworthiness, and DGCA/QCI Medium UAS certification.

- **Rev 2 Open Risk #1 Closed (Boom Clamp Stiffness):** Dual-plate gusseted CNC Al 7075-T6 split-saddle clamp (`110 mm` engagement, `4× M6 Class 12.9` bolts, bonded internal **Al 6061-T6 crush sleeve** `45.95 OD × 3.0 mm wall × 130 mm`) targets $k_{\text{rot}} \ge 500\text{ kN}\cdot\text{m/rad}$ to hold $f_1 > 50\text{ Hz}$ (`>14.3%` margin above `43.75 Hz` hover 1P).
- **Rev 2 Open Risk #2 Closed (14S Motor Rating):** Identified **MAD CO 8318 IPE KV100** (`12–14S`, `36 mΩ`, `17.5 kgf` peak) as primary factory-14S drop-in replacement for the `12S`-rated P80 III KV100, with **Hobbywing X8 Plus KV100** (IPX7 integrated) and **KDE8218XF-120** as backups.
- **10 Newly Discovered Rev 2 Conflicts Logged:** Detailed in Section 3 below—most critically `106.3°` skid FOV occlusion, `+40 °C` sensor ceilings, `58 V` fuse under-rating vs `58.8 V` 14S, `254.9 mm` `5 m/s` stopping stroke vs `200 mm` clearance, and parachute canopy sizing (`IFC-192-S` required for `3.99 m/s` MSL vs `IFC-120/144` too fast).

---

## 2. Consolidated Research Summary by Bucket

### 2.1 Bucket 9 — Remote Sensing Payloads (`bucket_9_payloads.json`)
| Payload | Class | Mass (kg) | Power (W) | FOV / Swath | Op Temp (°C) | Rev 2 Fit (`z_opt=-265 mm`) | Source |
| :--- | :--- | ---: | ---: | :--- | :---: | :--- | :--- |
| RIEGL miniVUX-3UAV | LiDAR | 1.60 | 18 | 360° (120–140° swath) | −10 to +40 | Needs `≥780 mm` skids + cooling | [riegl.com](https://www.riegl.com/) |
| RIEGL VUX-1UAV-22 | LiDAR | 3.50 | 60 | 360° | −20 to +40 | Rigid tray + retract skids + cooling | [riegl.com](https://www.riegl.com/) |
| YellowScan Voyager | LiDAR | 3.50 | 98 | 100° × 20° | −10 to +40 | Tight (`+6.3°` margin) + cooling | [yellowscan.com](https://www.yellowscan.com/) |
| YellowScan Surveyor Ultra (XT32) | LiDAR | 1.32 | 23 | 360° × 40.3° | −10 to +40 | Needs wide/retract skids + cooling | [yellowscan.com](https://www.yellowscan.com/) |
| Headwall HP VNIR-SWIR | HSI | 4.00 | 30 | lens-matched | 0 to +40 | No Gremsy T7; heavy mount + cooling | [headwallphotonics.com](https://www.headwallphotonics.com/) |
| Specim AFX10 / AFX17 | HSI | 2.50 | 17 / 24 | 38° | +5 to +40 | PASS (`+68.3°` margin) + cooling | [specim.com](https://www.specim.com/) |
| Resonon Pika L / IR-L | HSI | 0.64 / 1.01 | 3.4 | 4–47° (IR-L 77°) | +5 to +40 | PASS (`+29.3°` margin) + ext IMU | [resonon.com](https://resonon.com/) |
| Phase One iXM-100 (P3) | RGB | 0.63 (2.4 P3) | 16 | up to 63° | −10 to +40 | PASS (`+43.3°` margin) + cooling | [phaseone.com](https://www.phaseone.com/) |
| MicaSense Altum-PT | MS/Th | 0.577 | 12 | 50° × 38° | up to +40 | PASS (`+56.3°` margin), co-mountable | [ageagle.com](https://ageagle.com/) |
| Workswell WIRIS Pro | Th/RGB | 0.45 | 12 | 50° × 36° | **−15 to +50** | **PASS (only +50 °C sensor)** | [workswell.eu](https://workswell.eu/) |
| IMSAR NSP-3 / NSP-5 | SAR | 3.04 / 7.30 | 81 / 150 | side-looking | tactical pod | NSP-3 YES; NSP-5 marginal | [imsar.com](https://www.imsar.com/) |
| Meteksan MILSAR | SAR | 28.0 | 600 | turret | MALE UAV | **EXCLUDED** (`2.8×` over cap) | [meteksan.com](https://www.meteksan.com/) |

**Interface Lock:** Isolated `14S (36–72 V) → 24 V DC / 200 W` (`1,500 V DC` galvanic isolation + EMI choke); Enidine-class wire-rope isolators tuned to **`fn = 8.0–10.0 Hz`** (`ζ = 0.15`, `T(43.75 Hz) = 0.0664–0.0907 < 0.10`); IMU–LiDAR lever-arm rigidity `≤ 1 mm` below isolator plane; `1PPS` jitter `< 1 µs` ([sbg-systems.com](https://www.sbg-systems.com/), [applanix.com](https://www.applanix.com/), [enidine.com](https://www.enidine.com/), [gremsy.com](https://gremsy.com/)).

### 2.2 Bucket 10 — SIMP, Fatigue & 14S Motor Closure (`bucket_10_simp_fatigue.json`)
- **Fatigue Database ([asm.matweb.com](https://asm.matweb.com/), [toraycma.com](https://www.toraycma.com/)):**
  - `Al 7075-T6`: $E=71.7\text{ GPa}$, $\sigma_y=503\text{ MPa}$, $\sigma_u=572\text{ MPa}$, $R=-1$ fatigue `159 MPa` (`10⁷`) / `150 MPa` (`10⁸`), `R=0.1` alt `118 MPa`.
  - `Al 6061-T6`: $\sigma_y=276\text{ MPa}$, $\tau_u=207\text{ MPa}$, $R=-1$ fatigue `100 MPa` (`10⁷`).
  - `Ti-6Al-4V`: $\sigma_y=880\text{ MPa}$, $R=-1$ fatigue `500 MPa` (`10⁷`).
  - `T800/Epoxy`: transverse crush `150 MPa` (range `100–250 MPa`), orthotropic bolt-hole $K_t = 4.5$ (`4.0–6.5` via Lekhnitskii), fatigue knockdown `0.60` (`R=0.1`) / `0.40` (`R=-1`).
- **macOS SIMP Stack:** Local `.venv` (`numpy`/`scipy`) + `CalculiX 2.23` (`ccx`) + `Gmsh 4.15.2` (no external OpenFOAM/pyoptsparse build required). Parameters: `p = 3.0`, `p_stress = 8.0`, `r_min = 5 mm`, `move = 0.15`, CNC `t_min = 2.5 mm`, min fillet `3.0 mm`.
- **14S Motor Closure:** Primary **`MAD CO 8318 IPE KV100`** (`12–14S`, `36 mΩ`, `17.5 kgf`, `~0.65 kg`, [mad-motor.com](https://mad-motor.com/)); backups `Hobbywing X8 Plus KV100` (`16.1 kgf`, IPX7, [hobbywing.com](https://www.hobbywing.com/)) and `KDE8218XF-120` (`>18.3 kgf`, `0.76 kg`, [kdedirect.com](https://www.kdedirect.com/)).

### 2.3 Bucket 11 — Ring-Stiffened Fairing, RF & India Thermal (`bucket_11_fairing_aero_thermal.json`)
- **Materials ([toraytac.com](https://www.toraytac.com/)):** Primary `1.0 mm` **E-glass/epoxy** ($\varepsilon_r=4.5$, $\tan\delta=0.015$, `<0.1 dB` at 866 MHz/GNSS, `0.5–1.0 dB` at 5.8 GHz) + localized **Quartz/epoxy** radome window ($\varepsilon_r=3.35$, $\tan\delta=0.006$, `<0.3 dB` at 5.8 GHz). **Kevlar-49 excluded** (monsoon moisture degrades `>2 GHz`). **T800 CF** restricted to internal structural rings (`≤ 0.18 m` spacing).
- **Aero & Mass:** Target mass `≤ 1.0 kg` (`2.45%` MTOW), `6–8×` Dzus quarter-turn fasteners, $q_{\max}=750.3\text{ Pa}$ (`35 m/s` combined), `CdA`: `0.336 → 0.14 m²` (`+15–25%` cruise endurance gain).
- **Thermal (Delhi 45 °C, $\rho=1.0814\text{ kg/m}^3$, $c_p=1007\text{ J/(kg}\cdot\text{K)}$):** Hover waste heat `491.9 W` total (`165.5 W` external boom ESCs + `326.4 W` enclosed hub+payload). At $\Delta T = 15\text{ K}$ (`60 °C` out): enclosed bay needs `0.0216 kg/s` (`20.0 L/s`, `31.2 cm²` @ `8 m/s`, `PR=0.80`). Dual forward NACA flush intakes (`2 × 90×22.5 mm = 40.5 cm²`, `7°` ramp, `W/h=4.0`, `+30%` margin; [simscale.com](https://www.simscale.com/)) + `53 cm²` rear louvers + `35 L/s` IP55 hover blower + drainable water trap & ePTFE dust mesh.

### 2.4 Bucket 12 — 3D Rotor CFD, One-Way FSI & 5g Crash (`bucket_12_cfd_fsi_crash.json`)
- **OpenFOAM CFD ([openfoam.com](https://www.openfoam.com/)):** Not installed locally — run via Docker arm64 or cloud HPC. Domain `≥ 10D` (`7.62 m`), $k\text{-}\omega$ SST, $y^+ \le 1.0$ (`18` prism layers), Stage 1 steady MRF (`3–5M` cells) → Stage 2 `cyclicAMI` transient (`1.5°/step`, `dt = 5.98×10⁻⁵ s` at `4,182 RPM`, `Co < 0.5`, `6–10M` cells).
- **One-Way Blade FSI:** Map peak advancing-azimuth CFD pressure + `*CENTRIF` (`2,928.6 N`/blade) to **CalculiX `C3D8I`** solid mesh (**Rohacell 52**: $\rho=52\text{ kg/m}^3$, $\tau_{\text{ult}}=0.90\text{ MPa}$, $G=20\text{ MPa}$; [rohacell.com](https://www.rohacell.com/)). Gates: tip defl `< 15 mm`, twist `< 1.0°`, core shear `SF ≥ 2.0`, skin fatigue `SF ≥ 2.5`.
- **Crash & Battery Standards:** `5g` shear pins (`2,002.5 N` total, `500.6 N/leg` vert, `523.4 N/leg` axial at `17.0°` splay) → `3.21 mm` single-shear Delrin/POM per leg (raw Al double-shear `1.24 mm` too small; use notched pin). **UN 38.3** (`9.1 kg` T.6; [unece.org](https://unece.org/)) is shipping-only; design containment to **RTCA DO-311A** ([rtca.org](https://www.rtca.org/), $10^{-9}\text{ h}^{-1}$ thermal runaway barrier).

### 2.5 Bucket 13 — Reliability, FMECA & DGCA/QCI (`bucket_13_reliability_fmeca.json`)
- **Top 5 FMECA Risks (by RPN):** (1) IMU vibration aliasing (`270`), (2) BLDC bearing seizure (`252`), (3) 14S ESC MOSFET short (`240`), (4) Compliant boom clamp into `43.75 Hz` 1P (`216`), (5) 14S3P single-pack internal short (`160`).
- **3P String Fusing:** **`3× Littelfuse MIDI 70V (SF36) or MEGA 70V (SF51)`**, **`2,500 A AIC`** ([littelfuse.com](https://www.littelfuse.com/)).
- **Fastening:** Nord-Lock washers over hardened steel washer (never bare CF) + Loctite 243 (removable) / 271 (studs) + dual-shear clevises ([nord-lock.com](https://www.nord-lock.com/)).
- **DGCA / QCI CSUAS ([qci.org.in](https://qci.org.in/)):** Medium UAS (`>25–150 kg`) mandates Form D-1, **physical witnessed `1.5×` static load test** (FEA alone rejected for composite airframes), NPNT, independent FTS, and logged MTOW (`40.84 kg`) Flight Test Schedule.

---

## 3. ReAct Findings & Conflicts Log (All 10 Rev 2 Conflicts Discovered)

| # | Conflict Discovered | Rev 2 Value | Required / Limit | Resolution (Hard Design Constraint) |
| :-: | :--- | :--- | :--- | :--- |
| 1 | **Skid FOV Occlusion** | `590 mm` CL (`106.3°` clear @ `z=-265 mm`) | `120°–360°` LiDAR swath | Widen fixed skids to **`≥ 780 mm`** (`120°`, exact `757.5 mm`) or retractable gear (`~0.75 kg`) |
| 2 | **Isolator Frequency** | Prompt band `12–15 Hz` | `T < 0.10` @ `43.75 Hz` 1P | Tune Enidine isolators to **`8.0–10.0 Hz`** (`ζ=0.15`, `T=0.0664–0.0907`; `12–15 Hz` fails) |
| 3 | **Sensor Temp Ceiling** | Delhi `45–48 °C` (`318–321 K`) | `+40 °C` (10/11 sensors) | Reflective white shroud + NACA ducts + `35 L/s` blower (WIRIS Pro `+50 °C` exempt) |
| 4 | **Motor Voltage Cap** | `14S` (`58.8 V` max) | P80 III rated `12S` (`50.4 V`) | Switch BOM to **`MAD CO 8318 IPE KV100`** (`12–14S`) or get T-Motor sign-off |
| 5 | **Gimbal / Payload Bus** | `14S` (`58.8 V` max) | Gremsy T7 `52 V`, sensors `12–36 V` | Mandatory isolated `14S → 24 V / 200 W` DC-DC (`1,500 V` isolation) |
| 6 | **3P String Fuse Rating** | `58.8 V` 14S full charge | Standard automotive `58 V` MIDI | **Under-rated by 0.8 V** — mandate **`Littelfuse MIDI/MEGA 70V (2,500 A AIC)`** |
| 7 | **5 m/s Crash Stroke** | `200.0 mm` payload clearance | `5 m/s @ 5g` = **`254.9 mm`** | Cap drop spec at `4.0 m/s` (`163.2 mm`) OR raise clearance `≥ 270 mm` + honeycomb |
| 8 | **Parachute Sizing** | `IFC-120` / `IFC-144` assumed | `40.84 kg` MTOW, `≤ 4.0 m/s` stroke | `IFC-120` = **`6.38 m/s`**, `IFC-144` = **`5.32 m/s`** (too fast); select **`IFC-192-S`** (`3.99 m/s` MSL, `4.24 m/s` Delhi) |
| 9 | **Fairing RF & Heat** | Exposed bare hub (`0.336 m²`) | WPC 5.8 GHz + `326.4 W` heat | E-glass shell + Quartz RF window (no CF/Kevlar over antennas), `40.5 cm²` NACA ducts |
| 10 | **DGCA Static Test** | Rev 2 CalculiX FEA only | QCI CSUAS Medium composite | Mandatory **physical witnessed `1.5×` static load test** rig before Type Certification |

---

## 4. Quantitative Verification Results (Exact Match to `phase2_research_checks.py`)

- **Audit:** `5` files, **`112` strict-SI parameters** (`65` verified datasheet `58.0%`, `10` verified standard `8.9%`, `1` verified regulation `0.9%`, `36` engineering estimate `32.1%`), `15` open gaps, **`0` errors**.
- **Skid FOV (`z_opt = -265.0 mm`, `dz = 210.0 mm`):** Rev 2 clear = **`106.3°`**; required stance = **`757.5 mm`** (`120°`) / **`1183.9 mm`** (`140°`).
- **Isolator Transmissibility (`ζ = 0.15`):** `fn = 9.0 Hz` → `T(43.75) = 0.0780`, `T(69.70) = 0.0429`, `T(87.50) = 0.0330` (**PASS**); `fn = 12.0 Hz` → `T(43.75) = 0.1201` (**FAIL**); `fn = 15.0 Hz` → `T(43.75) = 0.1758` (**FAIL**).
- **Thermal (Delhi 45 °C, `ΔT = 15 K`):** Enclosed Hub+Payload (`326.4 W`) → `0.0216 kg/s` (`20.0 L/s`), `A_PR0.8@8 m/s = 31.2 cm²` (**`40.5 cm²` dual NACA passes with +30% margin**); Total (`491.9 W`, if ESCs enclosed) → `0.0326 kg/s` (`30.1 L/s`), `A_PR0.8@8 m/s = 47.1 cm²`.
- **5g Shear Pins & Stroke (`40.84 kg`, `17.0°` splay):** `5.0g`: `F_tot = 2002.5 N`, `F_leg_vert = 500.6 N`, `F_leg_axial = 523.4 N`; `Delrin/POM` `d_single = 3.21 mm` (`d_double = 2.27 mm`); `Al 6061-T6` `d_single = 1.75 mm` (`d_double = 1.24 mm`). Stroke: `3.0 m/s = 91.8 mm` (PASS), `4.0 m/s = 163.2 mm` (PASS), `5.0 m/s = 254.9 mm` (**FAIL +54.9 mm**).
- **Parachute Descent (`Cd = 2.2`):** `IFC-120 (3.05 m)`: `6.38 m/s` MSL (`830.7 J`) / `6.79 m/s` Delhi; `IFC-144 (3.66 m)`: `5.32 m/s` (`576.9 J`) / `5.66 m/s`; `IFC-168-S (4.27 m)`: `4.56 m/s` (`423.8 J`) / `4.85 m/s`; **`IFC-192-S (4.88 m)`**: **`3.99 m/s`** (`324.5 J`) / **`4.24 m/s`**.

---

## 5. Recommended Phase 2 Implementation Script Sequence

1. **`model/simp_clamp_hub_opt.py`** — Local Python + CalculiX 2.23 SIMP optimizer (`p=3`, `p_stress=8`, `r_min=5 mm`, `t_min=2.5 mm`) for dual-plate gusseted boom clamps (`k_rot ≥ 500 kN·m/rad`) and MAD CO 8318 motor mounts.
2. **`cad/cad_rev3_fairing_skids.py`** — FreeCAD Rev 3 builder adding internal Al crush sleeves, `≥ 780 mm` wide (or retractable) skids with `3.21 mm` Delrin shear-pin clevises, E-glass ring-stiffened fairing (`≤ 1.0 kg`), Quartz RF window, and dual `90×22.5 mm` NACA flush ducts.
3. **`sim/cfd_prop_openfoam_setup.py`** — Automated OpenFOAM case generator (`10D`, `k-ω SST`, `y+≤1`, MRF → `cyclicAMI`) for Docker/cloud execution.
4. **`cad/fsi_prop_calculix.py`** — One-way FSI mapper (CFD pressure + `*CENTRIF` `2,928.6 N`) onto CalculiX `C3D8I` mesh of `prop_30x105_ccw.step` checking Rohacell 52 core shear `SF ≥ 2.0`.
5. **`cad/crash_skid_dynamic_ccx.py`** — CalculiX `*DYNAMIC` nonlinear drop simulation at `4.0 m/s` verifying `5g` shear-pin breakaway and zero intrusion into DO-311A battery cage.
6. **`model/update_gazebo_px4_rev3.py`** — Sync updated Rev 3 inertia, faired `CdA = 0.14 m²`, `MAD CO 8318` motor parameters, and `8–10 Hz` payload mount into Gazebo Harmonic & PX4.
