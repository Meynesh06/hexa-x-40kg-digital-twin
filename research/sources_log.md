# ReAct Research & Source Log — Heavy-Lift Hexacopter (India)

> **Scope note:** The user prompt ended after the Phase 1 JSON schema definition (`bucket_1.json` – `bucket_7.json`). To execute the complete autonomous **Research → Validate → Model → Report** pipeline without pausing, the 7 canonical Aerospace Systems Engineering buckets were defined and populated using live web searches and strict grounding rules (`VERIFIED_DATASHEET`, `VERIFIED_REGULATION`, `ENGINEERING_ESTIMATE`).

## Bucket 1: Regulatory Compliance (`bucket_1.json`)
- **Thought:** Verify India DGCA Drone Rules 2021 (and 2022/2023 amendments) weight brackets, Type Certificate, UIN, RPC, Green Zone height limit, and WPC (DoT) license-exempt bands (explicitly prohibiting 915 MHz).
- **Action:** Searched DGCA Drone Rules 2021 Medium category (25–150 kg) and WPC G.S.R. 45(E), G.S.R. 564(E), G.S.R. 853(E), G.S.R. 1048(E).
- **Observation:** Confirmed >25 kg to ≤150 kg = **Medium Category** requiring mandatory TC (Rule 23), UIN (Rule 14), RPC (2022/2023 amendments, passport requirement removed in 2023), Green Zone ceiling = 120 m (400 ft) AGL. WPC license-exempt bands: 865–867 MHz (GSR 564(E), 1 W conducted / 4 W ERP), 2400–2483.5 MHz (GSR 45(E)), 5725–5875 MHz (GSR 1048(E), outdoor & indoor RLAN, up to 1 W conducted / 4 W EIRP). Flagged 2.4 GHz WLAN vs SRD classification as an open gap for WPC ETA verification.

## Bucket 2: India Environment & Mission (`bucket_2.json`)
- **Thought:** Ground realistic Indian hot-day and high-plateau operational design points (Delhi, Hyderabad, Bengaluru, plus 2000 m MSL hill/Ghats envelope) and standard ISA constants.
- **Action:** Searched IMD summer maximums and city elevations MSL.
- **Observation:** New Delhi ~216 m MSL (45 °C heatwave benchmark), Hyderabad ~536 m MSL (42 °C summer), Bengaluru ~920 m MSL (34 °C summer). Mission envelope targets 10 kg payload, 45+ min endurance (2700 s), 10 m/s steady wind, 15 m/s gust.

## Bucket 3: Propulsion (`bucket_3.json`)
- **Thought:** Find real industrial heavy-lift motors, propellers, and ESCs capable of ~14–24 kgf max thrust/rotor on 12S with published multi-point thrust tables.
- **Action:** Searched T-Motor P80 III KV100/KV120, U11 II, U12 II KV120, U13 II KV130, G30x10.5, G32x11, G34x11.5, and FLAME 80A 12S V2.0 ESC.
- **Observation:** Retrieved full 14-point bench thrust table for **T-Motor P80 III KV100 + G30x10.5 @ ~48 V** (6.65 kgf @ 742 W → 8.96 g/W; 14.01 kgf max @ 2,215 W / 46.99 A) and 7-point bench table for **U13 II KV130 + G32x11 @ 48 V** (24.3 kgf max @ 5,659 W / 117.9 A), plus specs for **U12 II KV120 + G30x10.5** (20.4 kgf max @ 48 V). **FLAME 80A 12S V2.0** weighs 104–109 g, IP56/IP57, 80 A cont / 120 A peak.

## Bucket 4: Energy Storage (`bucket_4.json`)
- **Thought:** Achieve 45+ min endurance with 10 kg payload without excessive battery mass spiral; compare cylindrical Li-ion (Molicel P50B/P45B) against commercial semi-solid-state 12S drone packs.
- **Action:** Searched Molicel INR-21700-P50B / P45B official datasheets and Tattu/Grepow/Foxtech 12S semi-solid-state 25/30/33/40 Ah packs.
- **Observation:** **Tattu 12S 33 Ah semi-solid-state** delivers 1,465.2 Wh in 4.866 kg (**301.1 Wh/kg pack-level**), rated 1C–3C continuous (99 A/pack), 10C peak. Compare against Molicel P50B (~253.5 Wh/kg cell, ~215 Wh/kg pack-level). Baseline **12S3P = 3× Tattu 12S 33 Ah** (4,395.6 Wh, 14.598 kg).

## Bucket 5: Airframe & Structure (`bucket_5.json`)
- **Thought:** Ground flat Hexa-X geometry, tip-to-tip clearance, T700 CF boom material properties, and industrial heavy-lift frame mass benchmarks.
- **Action:** Searched Tarot X6, Aurelia X6, Foxtech Kraken 130, EFT G620 specs, and Toray T700 30/40 mm × 2 mm CF tube mass/properties.
- **Observation:** Regular hexagon geometry implies adjacent hub distance = arm radius $R$. With G30x10.5 ($D = 0.762\text{ m}$), choosing $R = 0.880\text{ m}$ yields 0.118 m (15.5%) tip-to-tip clearance. EFT G620 (2.028 m wheelbase, 51.2 kg MTOW) bare frame weighs 9.66 kg; custom 1.760 m wheelbase T700 Hexa-X bottom-up frame estimate = 5.80 kg + 0.45 kg payload mount.

## Bucket 6: Avionics, Nav & Comms (`bucket_6.json`)
- **Thought:** Select India-compliant, ROS 2-ready avionics stack with zero 915 MHz hardware.
- **Action:** Searched Cube Orange+, Here4 RTK, NVIDIA Jetson Orin NX, RFD868ux-IND (865–867 MHz), and SIYI HM30 (5.8 GHz) / Herelink (2.4 GHz).
- **Observation:** Total avionics + wiring + sensors mass = 1.550 kg; continuous bus power = 43.0 W. RF links strictly locked to 866 MHz (WPC GSR 564(E)), 2.44 GHz backup RC (GSR 45(E)), and 5.8 GHz video/C2 (GSR 1048(E)).

## Bucket 7: PX4 / Gazebo Harmonic / ROS 2 (`bucket_7.json`)
- **Thought:** Ground exact PX4 airframe ID, Gazebo Harmonic `gz-sim-multicopter-motor-model-system` parameters, and ROS 2 uXRCE-DDS interface defaults.
- **Action:** Searched PX4 docs (`SYS_AUTOSTART=6001`, Control Allocation, Gazebo Harmonic multicopter motor plugin, uXRCE-DDS).
- **Observation:** Confirmed `SYS_AUTOSTART=6001`, alternating CW/CCW on 60° arms, physics step 250 Hz (4 ms), uXRCE-DDS over Ethernet. Dynamic motor constants (`motorConstant`, `momentConstant`, `maxRotVelocity`) and inertia tensor derived from datasheet regression inside Python model.
