# Hexa-X Survey Drone: Project Brief

Start here. This file says what the project is for, what has been decided, where the design stands and what comes next. Last updated 2026-12-25.

## 1. Goal

Design and test a survey drone entirely in simulation, to the point where it is ready for real-world production. It flies remote-sensing surveys autonomously and changes jobs by swapping payload modules.

| Mission | What it needs | Payload direction |
|---|---|---|
| Construction monitoring | Site geometry and progress over time | LiDAR and/or camera |
| Crop monitoring | Crop health across fields | Multispectral and/or thermal camera |
| Mineral exploration | **Buried** deposits, not just surface minerals | Magnetometer hanging on a cable below the drone |

## 2. Decisions

**Decided by the project owner**

- **Parts:** the frame may be custom-made (CNC and carbon fibre). Everything else is bought, including the propellers.
- **Payloads:** modular and swappable.
- **Autonomy:** the drone flies planned surveys. Given an area and a payload, it plans the path, takes off, follows terrain, avoids obstacles, collects data, returns and lands. It also handles low battery, lost signal and motor failure. Changing the plan mid-flight based on sensor data comes later.
- **Limits:** 10 kg payload, takeoff weight at most 47 kg including supplier tolerances, and at least 44 min hover at 80% battery use in Delhi at 45 °C with 100 W of payload power. All limits are in [design/requirements.json](design/requirements.json).
- **Motor failure:** the drone may turn slowly, and must land promptly.
- **Vibration:** limited by the level reaching the flight controller and payload, not by keeping arm frequencies away from the rotors.
- **Strength:** safety factor 1.5 on every part.
- **Operating conditions:** India, including 45 °C heat, high-altitude sites, 15 m/s gusts, DGCA drone rules and WPC radio rules (no 915 MHz).

**Working rules**

- Fix the generator script, never just its output.
- Keep older revisions untouched.
- Prove each step with measured numbers. Never report a pass without them.
- Work on one item at a time.
- Capture repeatable processes as reusable skills.

## 3. Current state

Rev 5 is being designed from load cases. Rev 4 stays frozen as a reference; its structural results should not be relied on, because its stress models did not use its CAD geometry and several of its parts were not joined to anything.

### Rev 5 so far

| Item | Choice | Still to confirm |
|---|---|---|
| Motor units | 6 × Hobbywing X9 G2L with 36 in propellers | Dust protection |
| Batteries | 3 × Tattu 14S 36 Ah | Continuous current above 36 A |
| Arm tubes | Rock West 46708, 40/37 mm | Bend test, shipping to India |
| Calculated hover, Delhi 45 °C | 45.0 min | |
| Weight left for everything else | 9.2 kg, against 9.3 kg needed: 5.2 kg of equipment and 4.1 kg of structure | A lighter parachute, about 2.0 kg, and the carbon plate's strength at bolt holes |

The design search and its results are in [outputs/rev5/search.svg](outputs/rev5/search.svg). `python3 checks/run.py` shows which problems are solved.

### Rev 4 reference

A flat six-motor airframe, 1.760 m motor to motor, with a 14S3P battery (5,128 Wh). Everything below is calculated. The repo contains no physical test data.

| Measure | Rev 4 | Limit |
|---|---:|---:|
| Takeoff weight with 10 kg payload | 43.71 kg | ≤ 44.0 kg |
| Hover time (80% battery use, sea level) | 44.5 min | ≥ 44 min |
| Hover power | 5,321 W | n/a |
| Boom first bending mode (clamp model / full-frame model) | 53.1 / 56.7 Hz | > 50 Hz |
| Parachute landing stroke, Delhi 45 °C | 196.5 mm | ≤ 200 mm |
| Automated checks | 83 of 83 pass | all |

### Rev 4 known problems

1. **Rev 4 cannot fly in Gazebo.** `model_rev4.sdf` has no plugins, so nothing drives its motors. The Rev 2 `model.sdf` has six.
2. **Battery capacity is wrong in two places.** `hexa_x_rev4.params` sets `BAT1_CAPACITY` to 33000 mAh, but three 33 Ah packs in parallel make 99000. The master parts list calls each pack 11 Ah, though its stated energy requires 33 Ah. The Colab notebook also uses 33 Ah, so check whether it means one pack or the whole bank.
3. **The propellers are custom.** They need replacing with a product that can be bought, then thrust, vibration and hover time must be recalculated.
4. **The airflow simulation has not been run.** The OpenFOAM cases are incomplete. Aerodynamic loads come from simpler formulas.
5. **The payload is a plain 10 kg block.** No real sensor module is modelled.
6. **There is no mission or autonomy software.** Only the PX4/ROS 2 message list exists.
7. **Most payload sensors are rated to 40 °C,** below the 45 °C design case, so they need cooling.
8. **The README describes Rev 2,** and some of its stress figures are out of date.

## 4. Milestones

| # | Milestone | Done when |
|---|---|---|
| 1 | Choose real parts and rebuild the structure as Rev 5, from load cases to CAD to stress analysis | Every structural and performance check passes |
| 2 | Fly Rev 5 in PX4 and Gazebo with a plain 10 kg payload | Stable hover, 15 m/s gusts and a single motor failure all handled |
| 3 | Define one payload connection, then model the construction and crop modules | Both modules fit the same mounting, power and data connection within 10 kg |
| 4 | Fly construction and crop surveys autonomously | Full surveys completed from takeoff to landing, including injected faults |
| 5 | Add the hanging magnetometer and fly the mineral survey | Stable with the swinging load, and motor interference is acceptable at the sensor |
| 6 | Produce the production package | Drawings, supplier-confirmed parts list and physical test plan complete |

**Early risk check, during milestone 2:** run a quick swinging-load study for the magnetometer. It is the riskiest payload, and may force airframe changes that should be known before milestone 3. It must cover takeoff and landing with only 200 mm of payload ground clearance, emergency release, gusts, motor failure and low terrain following.

## 5. Open questions

- Which exact sensor for each mission?
- How long must the magnetometer cable be?
- What survey accuracy, and how much area per flight?
- What is the target cost per aircraft?
- Who will use it?

## 6. What simulation cannot prove

The finish line for this project is **ready to build and test a prototype**. Before real production:

- According to the repo's research, certification in this weight class (25 to 150 kg) requires a physical, witnessed 1.5× static load test. Confirm this with the certifying body.
- Motor thrust and heat, battery size and performance, and boom stiffness need bench tests.
- Prices, availability and dimensions need supplier confirmation.

## 7. Where things are

| Need | Location |
|---|---|
| Rev 4 CAD | [cad/hexa_x_rev4_master.FCStd](cad/hexa_x_rev4_master.FCStd) |
| Rev 4 scripts and checks | [cad/rev4/](cad/rev4/) |
| Rev 4 figures | [outputs/rev4/rev4_master_metrics.json](outputs/rev4/rev4_master_metrics.json) |
| Rev 4 parts list | [outputs/rev4/master_bom_rev4.csv](outputs/rev4/master_bom_rev4.csv) |
| Rev 4 simulation files | [colab_g4_sim_bundle/](colab_g4_sim_bundle/) |
| Last Gazebo model with motor plugins (Rev 2) | [sim/hexa_x_10kg_india/model.sdf](sim/hexa_x_10kg_india/model.sdf) |
| Payload sensor research | [research/bucket_9_payloads.json](research/bucket_9_payloads.json) |
| Research summary and design conflicts | [outputs/phase2_research_report.md](outputs/phase2_research_report.md) |
| Full history of past sessions | [checkpoints/README.md](checkpoints/README.md) |

### Running things (macOS)

Physics scripts in `model/` use a local `.venv` with `numpy`, `scipy`, `matplotlib` and `lxml`:

```bash
.venv/bin/python model/rev2_trade_study.py
```

Scripts that import FreeCAD, and the stress analysis, use FreeCAD's own Python (26.3):

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python cad/run_fem_analysis.py
```

Most scripts overwrite tracked result files, so check `git status` afterwards. `pillar_G_colab_bundle.py` and the notebook can also use PyTorch, which is not in the local `.venv`. PX4, Gazebo and OpenFOAM are separate installs.
