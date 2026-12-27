# Handoff

Updated 2026-12-28, on branch `rev5`. Read this first. [PROJECT.md](PROJECT.md) and [README.md](README.md) are older and describe six-rotor aircraft.

**Slides:** [checkpoint 09 in ten slides](outputs/slides/long_range_drone_checkpoint_09.pptx). Open them in PowerPoint; Keynote leaves the charts blank.

## Where the work is heading: the long-range drone

On 2026-12-27 the owner asked for at least twice the range, with stocky landing skids and swivelling motors, and **approved a limit of 13.5 kg** for it. It lives in `swift/`. The step before it, a sleeker 12 kg drone with folding front legs, is in `sleek/`. The compact drone further down is unchanged, and is still the only one of the three that has been stress-tested and flown in simulation.

**All three went through the same airflow test (OpenFOAM), which replaces the hand figures for drag. The long-range drone flies 2.2 times as far as the compact one, but misses its 102 km goal. The compact drone misses its 50 km target.**

| | Compact | Sleeker | Long-range |
|---|---:|---:|---:|
| Weight, nominal / worst case, kg | 11.30 / 11.96 | 11.27 / 11.95 | 12.51 / 13.19 |
| Weight limit, kg | 12 | 12 | 13.5 |
| Survey line by hand, km | 51 | 71 | 108 |
| **Survey line from the airflow test, km** | **42** | **67** | **91** |
| The same at the worst-case weight, km | 40 | 64 | 87 |
| The same at drawn weight with a 40 W sensor, km | 47 | 79 | 104 |
| Power in cruise, W | 644 | 420 | 504 |
| Drawing checks | 22 of 22 | 24 of 24 | 26 of 26 |

- **The 102 km goal** was twice the compact drone's 51 km by hand. It is judged with the 100 W sensor allowance of the targets. The chosen LiDAR draws about 40 W.
- **The skids are the main reason for the miss:** 137 cm2 of drag area against 74 by hand. The covered motors come to 75. Taking about 90 cm2 off the whole aircraft would reach 102 km. That is worked out from the airflow results, not drawn.
- **Flying slower does not help:** 16 to 18 m/s all give 91 to 92 km.
- **Long-range design:** one 26.3 Ah semi-solid battery, a 2.6 m wing, front motors that swivel 25 degrees forward in cruise, rear motors fixed at 8, one broad sliding leg with a foam runner on each side, a smooth body holding battery, sensor and parachute. It hovers and stands level.
- **Swivelling itself saves about 2% of cruise power at most.** Its value is the level hover and landing. Range comes from the bigger battery and the lower drag.
- **Little is spare:** lift in reserve is 1.505 against 1.5, and a hard landing is 7.4 g by hand.

**What the airflow test does not show:** rotor wash, gaps, hinges and wires, so real drag is somewhat higher. No finer mesh was tried on the whole drones, and each mesh has a few poor cells. The tool passes three tests on two known shapes. Differences between the drones are surer than any one figure.

**Not done on the sleeker and long-range drones:** stress, shaking, flight, a jammed swivel or leg, motor cooling inside the covers, cost. The sleeker drone's leg locks are only a weight allowance.

**Patents:** FIXAR holds patents on a similar layout (US12397935B2, EP4337526B1, and US20260326933A1 pending). The drawings avoid its curved booms, rear rotors below the booms and tail joined to the booms. A patent attorney must check before anything is sold.

**Next:** 1. Cut the drag of the skids and motor covers and repeat the airflow test. 2. Stress, shaking and flight tests on that shape. 3. NVIDIA Omniverse, asking the owner first. Isaac Sim does not run on a Mac. The owner has a G4 machine on Colab with a suitable card, but whether Colab lets it draw graphics is not tested, and Isaac Sim's drone add-on Pegasus covers multirotors only, so our own flight model has to be connected.

**Where work stopped (2026-12-28, checkpoint 09):** the airflow comparison is finished and nothing is running. Waiting for the owner: reshape the skids and motor covers for the 102 km goal, or keep this shape at 91 km and go on to the stress, shaking and flight tests. Also open: a cost limit per aircraft, and the output of the Colab graphics test.

Files: [airflow results](sleek/results/airflow.md), [airflow tool](sleek/airflow.py), [its settings](sleek/airflow.json); [long-range drawing results](swift/results/cad.md), [search results](swift/results/optimise.md), [dimensions](swift/drawing.json), [targets](swift/design.json), `swift/cad/`; [sleeker drawing results](sleek/results/cad.md), [dimensions](sleek/drawing.json), `sleek/cad/`.

```bash
.venv/bin/python swift/optimise.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python swift/build.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python sleek/airflow.py --report
```

`sleek/airflow.py --run swift` repeats one airflow run and takes about an hour and a half. The report refuses a drone whose drawing changed after its run. Both need the Colima machine `airflow`, which is stopped with the runs kept. Start it first, on mains power, then the container inside it:

```bash
colima start airflow --activate=false
```

```bash
docker --context colima-airflow start airflow-run
```

---

## The compact winged drone

On 2026-12-27 the owner chose **forest fires, roads and mapping** as the first job, when asked directly. Nothing hangs on a cable for these, and a LiDAR with a camera weighs about 1.4 kg. Certified drones of about 5 to 10 kg already do this work in India, so the 21 kg drone below is the wrong size for it.

| Need | Location |
|---|---|
| Targets, set by the owner | [compact/requirements.json](compact/requirements.json) |
| Parts, guesses and real aircraft to test against | [compact/design.json](compact/design.json) |
| Sizing tool and results | [compact/sizing.py](compact/sizing.py), [compact/results/sizing.md](compact/results/sizing.md) |
| Drawing dimensions | [compact/drawing.json](compact/drawing.json) |
| CAD script, drawing and results | [compact/build.py](compact/build.py), `compact/cad/`, [compact/results/cad.md](compact/results/cad.md) |
| Stress test, its loads and results | [compact/stress.py](compact/stress.py), [compact/stress.json](compact/stress.json), [compact/results/stress.md](compact/results/stress.md) |
| Cost of one aircraft, its prices and results | [compact/cost.py](compact/cost.py), [compact/cost.json](compact/cost.json), [compact/results/cost.md](compact/results/cost.md) |
| Flight simulation, its inputs and results | [compact/flight.py](compact/flight.py), [compact/flight.json](compact/flight.json), [compact/results/flight.md](compact/results/flight.md) |

**Targets:** 1.5 kg payload, at most 12 kg at takeoff in the worst case, 50 km of survey line, wind of 12 m/s at flying height and 8 m/s on the ground.

**Design:** four shared rotors leaning 20 degrees, as on the 21 kg drone, with 22 inch propellers, a 2.4 m wing in three pieces and one 17 Ah battery. In the sizing the four shared rotors are the lightest and fly furthest. With the real parts a two-motor delta also meets every limit as expected, at 11.8 kg.

**State:** drawn, streamlined, fitted with real onboard parts, stress-tested, repaired and flown in simulation. **It meets all 22 drawing checks, which use hand figures for drag, and every part passes the stress test, with almost nothing to spare. In simulation it never went out of control, but two of six flight cases miss the 99% mark.**

| | Result | Needed |
|---|---:|---:|
| Weight, nominal / worst case | 11.30 / 11.96 kg | at most 12 worst case |
| Survey line, nominal / worst-case weight | **42 / 40 km from the airflow test, misses**; 51 / 49 by hand | at least 50 |
| Stall speed, nominal / worst-case weight | 14.4 / 14.8 m/s | at most 14.5 |
| Lowest reserve in the stress test | 1.01, pod shell under the parachute | at least 1 |

**Stress test, finer mesh.** Reserve is strength over 1.5 x stress. The first version failed in 14 of 25 kinds of part, down to 0.04. Now:

| Load | Weakest part | Reserve |
|---|---|---:|
| Five flight loads | wing centre skin, pull-up | 2.1 |
| Normal landing, 1 m/s | wing centre skin | 1.9 |
| Hard landing, 3 m/s, all legs, 7.4 g | wing centre skin | 1.12 |
| Hard landings on one or both front legs, drifting | wing centre ribs | 1.05 |
| Tail first, also drifting backwards | leg clamps | 1.57 |
| Parachute opening and landing | pod shell | 1.01 |
| Lifted by the wing tips | wing centre skin | 1.02 |

**What the repairs were:** the tail leg now slides, with foam round it that is also its fairing, and stands 220 mm further forward; leg clamps and mounts under the wing are aluminium; booms are 35/32 mm; the wing centre has more cloth, glued patches under every mount, a third rib in the middle and heavier ribs; pod frames, hangers and parachute seat are stronger. They cost 0.67 kg. The outer wing and tail got the lightest cloth allowed to help pay for it.

**What this does not prove:**
- Reserves of 1.01 to 1.1 rest on assumed strengths for cloth, glue and printed parts. A real figure could move them by a third either way.
- The wing skin and the leg pistons still changed by 15 to 30% between the two meshes, so a still finer mesh may bring them under 1.
- **The outer wing's and tail's cloth is not in the test at all,** and it was made lighter twice.
- **The motors shake near rotor speed.** The whole aircraft has such motions at 36, 40, 42, 43, 44 and 46 times a second; the rotors turn 33 to 40 in cruise. Thicker booms did not cure it. Propeller balance and soft mounts are the likely answer.
- The foam does not exist yet: 0.57 MPa in the front legs and 0.29 at the tail are what it must deliver, over 65% squash.
- The drawing's results page quotes 5.7 g for a landing from the front legs' travel alone. The stress test's 7.4 g, with the shorter tail leg, is the one to use.

**Flight simulation, 1,000 flights a case, 23,000 in all, none out of control in the six cases judged:**

| Case | Flights that pass | |
|---|---:|---|
| Hover and land, 8 m/s at the ground (9.4 at 10 m) | 95.9% within 2 m | misses 99% |
| Hover to cruise and back | 99.8% | passes |
| Cruise and turns in 12 m/s wind, gusts to 15 | 99.9% | passes |
| A motor fails in cruise | 100% | passes |
| The battery fails in cruise: glides, sinks 2.4 m/s | 97.7%, the rest stall briefly | misses 99% |
| A motor fails in hover or change-over: parachute | 99.6% within 30 m, worst 1 in 100: 18 m | passes |

- **The fin is large enough.** The leg covers cancel about 40% of it, the covers on the rear posts give some back, and a fin half as large again changed nothing.
- **Drifting in hover is the nose rocking,** an autopilot matter. Two searches did not get this simple autopilot past about 97%. PX4 needs its own tuning.
- Cruising at 20 m/s is not needed and would cut the survey line, from 51 to 45 km by hand.
- It does nearly as well without an angle-of-attack sensor, which the drawing does not have.
- Touchdown is at most 2.2 m/s in the worst 1 in 100, and 2.8 in 12 m/s wind; the stress test allows 3.
- Battery current reaches 47 A of 51 in the worst 1 in 100. That is tight.
- Loads in normal flight reached 2.3 g, against the 3.8 g of the stress test. The parachute pulled at most 341 N when opened from hover or the change-over, against 1,150; opening at cruising speed was not flown.
- If a motor fails below 30 m it comes down 28 m away typically, 90 m in the worst 1 in 100, at about 10 m/s.
- The airframe is taken as stiff. It really has motions from about 14 times a second, which a fast autopilot could excite; the roll and pitch settings were held down for that reason.
- **Do not tune on the judging flights:** they use seed 7.

**Real parts, chosen 2026-12-27:** listed with sources in the `boxes` section of [compact/drawing.json](compact/drawing.json). Pixhawk 6X, two UM982 satellite receivers, SIYI HM30 radio (2.4 GHz), Raspberry Pi CM5, LightWare height sensor, KST servos, DRS-15R V2 parachute, T-Motor V40A motor controllers. Equipment comes to 1.15 kg with wiring and cases, against the 1.6 kg assumed before; motor controllers and propellers are 0.11 kg heavier than assumed. The parachute maker states opening within 25 to 30 m, which fits the 30 m rule.

**Why it is streamlined:** the first drawing had 1,040 cm2 of drag area by hand, where the sizing assumed 380, and flew only 33 km. Aerofoil sleeves on legs and rear rotor posts, a rounded pod, covers ahead of and behind the sensor, a fairing round the parachute and antennas inside the wing bring it to 580 cm2. They weigh 0.31 kg. To pay for them, the outer wing, tail and pod cloth and three metal saddles were made lighter; the stress test then showed that the pod and saddles had to be strengthened again.

**Known soft spots:**
- No weight is spare any more: 0.04 kg.
- Still allowances, not parts: cases and cooling for bare boards 0.10 kg, the sensor's quick-release 0.09, bolts 0.15, glue and hinges 0.15. Wires, 0.32, are worked out by run.
- No heat limit was found for the satellite receivers and antennas, power parts, small computer and lights. The radio, height sensor and LiDAR stop at 50 C, and the pod gets warmer than the 45 C air.
- Several weights come from search summaries, not the maker's page; they are marked in the file.
- The motor controllers give 20 A constant and 40 A for 10 s. Hover takes about 10 A each, full throttle about 24.
- Drag coefficients in the drawing are handbook guesses, and the airflow test found more: 764 cm2 at 3 degrees nose up, against 606 by hand. Part of the gap is drag from making lift, which the hand figure leaves out. The parachute, front legs and sensor cause about 30% of it.
- The wing skin above each antenna must be glass cloth, because carbon blocks satellite signals. The antennas must be tuned to the wing.
- The motor outline is a placeholder.
- No bolts yet. The stress test does not cover tube walls under clamps, buckling, or a leg jamming under a sideways push.
- The parachute's opening force, 1,150 N, is scaled from the 21 kg drone's and looks high. The maker's figure is needed.
- Both ailerons must be able to go up 20 degrees together, and the motors must report their speed.
- The edge over rivals is not settled. DeltaQuad Evo carries 3 kg at 10 kg takeoff weight.

**Cost to build in India, first estimate, without GST** (1 lakh = 100,000 rupees):

| | Low | Expected | High |
|---|---:|---:|---:|
| One aircraft without its LiDAR | 6.5 lakh | 10.1 lakh | 20.0 lakh |
| Each of a batch of ten, without LiDAR | 5.3 lakh | 8.6 lakh | 17.0 lakh |
| The LiDAR with its camera, landed | 30 lakh | 42 lakh | 74 lakh |

No supplier has confirmed a price. The LiDAR, parachute and 12-cell battery have no published price and are the biggest guesses. Type certificate, moulds, development and profit are left out. Published prices abroad for rival aircraft without sensors run from about 11 to 23 lakh, but those are selling prices. **Waiting for the owner:** a cost limit per aircraft (`unit_cost_max_inr` in `compact/requirements.json` is still empty).

**Type certificate:** in late 2026 the DGCA had stopped registering drones without one ([GIS Resources, 30 November 2026](https://gisresources.com/indian-made-survey-drones-in-2026-what-the-import-ban-dgca-type-certificate-and-gst-rules-mean-for-survey-buyers/)). Its cost and the tests it asks for have not been looked at.

**The 21 kg drone's range was never checked against its drawn drag either,** so its 64 km may be too high as well.

**Next:** 1. Suppliers' quotes and data: LiDAR price, parachute price and opening force, battery price and constant current, leg foam. 2. A cost limit from the owner, the edge over rivals, and what a type certificate asks for. 3. The outer wing's cloth, boom shaking and heat inside the pod. 4. PX4 with this aircraft, before any hardware.

```bash
.venv/bin/python compact/sizing.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python compact/build.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python compact/build.py --self-test
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python compact/stress.py
```

```bash
.venv/bin/python compact/flight.py
```

```bash
.venv/bin/python compact/cost.py
```

The stress test takes about 12 minutes and reads the drawing itself. The flight simulation takes about 10 and reads weights from `compact/results/cad.json`, so draw first. `build.py --self-test` spoils the drawing in 18 ways and takes over two minutes; add `1/4`, `2/4`, `3/4` and `4/4` to run shares side by side. The compact scripts reuse formulas and drawing code from `winged/`, so changes there can change them.

---

## Experiment: tandem wings and swivelling motors

Asked for by the owner on 2026-12-27 and kept apart in `tandem/`; the compact drone above is unchanged. Ranges here are by hand and probably too high for both. **It fits together, but drawn it is 1.7 kg heavier and flies 12 km less than the compact drone.**

| As drawn | Compact drone | Tandem |
|---|---:|---:|
| Weight, nominal / worst case | 11.30 / 11.96 kg | 13.02 / 13.75 kg |
| Drag area, by hand | 606 cm2 | 807 cm2 |
| Survey line | 51 km | 38 km |
| Drawing checks | 22 of 22 | 23 of 27 |

It misses weight, survey line, lift in reserve (1.45 against 1.5) and battery current in hover (52 A against 51). Not stress-tested or flown.

- **What it does well:** it hovers, lands and stands level, so nothing tips back 20 degrees.
- **Where the weight goes:** two sets of wing skins, spars and mounts, the swivels (0.49 kg), and a beam for the main legs, because the front wing is too thin to carry a landing.
- **Swivel angle:** 25 to 30 degrees forward is best in cruise. At 90 degrees these lifting propellers waste power.
- **Swivels on today's single wing** come to about 11.7 kg (12.6 at worst) and 48 km in the corrected sizing. The first estimate of 53 km counted too little drag for the swivels and wrongly made the legs shorter. This version has not been drawn.

Files: [sizing](tandem/results/sizing.md), [drawing results](tandem/results/cad.md), [dimensions](tandem/drawing.json), [figures and guesses](tandem/design.json), `tandem/cad/`. Run `.venv/bin/python tandem/sizing.py`, and `tandem/build.py` with FreeCAD's Python. Its `--self-test 1/3`, `2/3` and `3/3` can run side by side, in about 3 minutes.

# The 21 kg winged drone (paused)

Made for magnetic surveys, before the first job was settled. Round 2 of its frame loop is on hold. "Current design" below means the current one of this size.

## How it came about

On 2026-12-27 the owner chose a **winged drone with vertical takeoff, under 25 kg, carrying 3 kg**, for magnetic surveys first. It should survey several times further per flight than any rotor layout: see [outputs/concepts/concepts.md](outputs/concepts/concepts.md).

Later that day the owner replaced the separate lift and cruise motors with **four rotors that do both jobs, one main battery and a parachute**. The aircraft tips back 20 degrees to hover and stand, and levels out to cruise.

| Need | Location |
|---|---|
| Targets and failure rules, set by the owner | [winged/requirements.json](winged/requirements.json) |
| **Current design:** choice and dimensions | [winged/shared_design.json](winged/shared_design.json) |
| Rotor and sizing tool, results | [winged/shared_rotors.py](winged/shared_rotors.py), [winged/results/shared_rotors.md](winged/results/shared_rotors.md) |
| CAD script, drawing and results | [winged/shared_build.py](winged/shared_build.py), `winged/cad/shared*`, [winged/results/shared_cad.md](winged/results/shared_cad.md) |
| Flight simulation, its pass marks and results | [winged/flight.py](winged/flight.py), [winged/flight.json](winged/flight.json), [winged/results/flight.md](winged/results/flight.md) |
| Stress test, its loads, strengths and results | [winged/stress.py](winged/stress.py), [winged/stress.json](winged/stress.json), [winged/results/stress.md](winged/results/stress.md) |
| The frame loop: runner, extra limits, log and best design | [winged/loop.py](winged/loop.py), [winged/guards.py](winged/guards.py), [winged/loop/log.md](winged/loop/log.md), `winged/loop/best/` |
| Parts and assumptions, used by both winged designs | [winged/design.json](winged/design.json) |
| Earlier seven-motor design, for comparison | [winged/sizing.py](winged/sizing.py), [winged/build.py](winged/build.py), [winged/results/sizing.md](winged/results/sizing.md), [winged/results/cad.md](winged/results/cad.md) |

**State:** drawn, and all 15 drawing checks pass: 20.1 kg nominal, 21.4 kg worst case, against a 23 kg target and the 25 kg limit. The wing spans 3.75 m in three pieces. The sizing gives about 64 km of survey line at 21.8 kg. **It fails its stress test, and it has flown only in simulation.**

**With every guess at its worst, the sizing misses three limits:** 38 km against 40, stall 15.9 m/s against 14.5, and lift reserve 1.46 against a proposed 1.5. The drawn weight is lower than the sizing assumed, which helps all three; the sizing has not been rerun with it.

**Motor choice:** the search ranks the MN8014 first for its larger lift reserve. The drawing uses the MN8012, which is 0.75 kg lighter; the reason is in `shared_design.json`.

**Failure rules, decided 2026-12-27:** in cruise, a failed motor or battery means flying on or gliding. In vertical flight above 30 m it means the parachute. Below 30 m the aircraft may fall, over an area kept clear of people.

**Flight simulation, 25,500 flights:** no flight went out of control in normal flying or after a failure in cruise. The change between hover and cruise passes, as do a motor failing in cruise (it flies on with three) and the parachute (it has slowed the fall within 18 m in 99 of 100 flights, with guessed opening times). Three cases miss the 99% mark:

| Case | Flights that pass | What would help |
|---|---:|---|
| Hold within 2 m in 12 m/s wind | 95.4% (88.0% at 10 m/s, 93.2% at 8) | Better autopilot tuning across all winds: it was tuned at 12 m/s only |
| No stall in gusty turns | 96.7% | Fly 19 to 20 m/s in rough air: 99.2% and 100% in a side test of 390 flights each |
| Glide after losing the battery | 98.9% | The same |

- **Both ailerons must be able to go up 16 degrees together.** Without that, only half the flights hold within 2 m. The drawing has the servos; the limits of travel are not checked.
- Leaning the motors sideways does not help, so the drawing stays as it is.
- Leaned rotors twist the nose when they roll the aircraft. The autopilot must roll about the level direction, not the body's own axis, or it runs out of motor power. PX4's set-up has to allow for this.
- The nose bobs for a few seconds when starting and braking: the autopilot needs better damping.
- A motor failure below 30 m can put the aircraft 90 m away in 12 m/s wind (worst 1 in 100).

**Do not tune the autopilot on the flights that judge it:** the final batch uses seed 7, tuning used seeds 98 and 99.

**Stress test.** It builds itself from any drawing: every part and every contact goes in. Reserve is strength over 1.5 x stress; below 1 fails. Figures on the finer mesh:

| | Main drawing | Best design of the loop, round 1 |
|---|---:|---:|
| Worst-case weight | 21.4 kg | 22.99 kg (target 23) |
| Lowest reserve in flight | 0.24 | 0.94, pod shell in a 3.8 g pull-up; next lowest 1.5 |
| Normal landing, 1 m/s | 0.23 | 1.07, passes |
| Hard landing, 3 m/s, all legs | 0.08 | 0.36, skin of the wing centre |
| Lowest anywhere | 0.06 | 0.36 |
| Kinds of part below 1 | 10 of 19 | 5 of 19 |

**The loop, round 1: 15 tries, 2 kept.** It stopped before its goal because its exam turned out to be too easy. On the coarse mesh that scores each try, the best design reached 1.009 with nothing below 1. The final test then showed two gaps in that exam:

1. **The coarse mesh misses sharp local stresses** in the wing skin, pod frames and hangers.
2. **Drifting landings were not in it.** Forwards or inwards on a front leg, reserves fall to 0.49 to 0.59 in the leg strips, clamps and ribs; tail first and backwards, 0.49.

The best design is **not** in the main drawing. Copying it there needs the owner's yes. What it does: each leg stands on the middle of a flat glass-fibre strip that bends as a spring (hard landing 5.7 g instead of 11), frames inside the pod, two ribs under each saddle, two aluminium saddles, tube sizes that are sold (35/32, 40/37, 22/20), a hollow parachute seat. All 15 drawing checks and 11 guards pass; the main drawing fails 4 guards.

**It costs range.** Its six round foot posts drag: about 53 km of survey line by hand, against 65 km for the main drawing worked out the same way. Oval posts should bring it to about 61 km. The loop's score does not see drag.

**It still flies** (100 flights per payload, with that drag added): no loss of control. Passing: hover 96.7%, turns 94.3%, battery failure 97.0% (all miss 99%, as before); change-over, motor failures and parachute pass.

Notes for the next round: tries were often built on the one before even when that one was undone, and drawings that failed the quick preview were not counted as tries. A saddle over 60 mm is joined to the wing in two patches instead of one, which lowers its reserve. The strips come within about 15 mm of the ground in a hard landing, by hand; no check covers that.

**Where work stopped (2026-12-27, checkpoint 08):** round 2 was being planned; nothing of it is written or approved. Known so far:

- A test of three ways to read local stress on both meshes (highest value, average over 5 mm, all but the highest 1 in 1000) was cut off after the coarse mesh. It must be rerun: it decides whether the sharp stresses in wing skin and pod are real or come from the mesh.
- The drifting failures look real: a sideways or forward push on a 17 cm foot post levers the leg strip and its clamp.
- Open question for the owner: stay at 23 kg, or allow more, up to the 25 kg limit.

**Next:**
1. A second round with a tougher exam: finer mesh around the joints, drifting landings, drag, and ground clearance of the strips. At 23 kg there is no weight left, so it may need the owner to allow more, up to the 25 kg limit.
2. Bolts, clamps on thin tubes, and real material data.
3. Better autopilot tuning, or PX4 itself, before any hardware.

**Known soft spots:** rotor theory in forward flight is checked against one real aircraft only; motor outlines, parachute, servos and backup battery are placeholders; spar and boom tubes are not matched to stock sizes; wires, bolts, hinges and glue are a 1 kg allowance; the tail and boom pieces are only 3-4 mm under the 1.5 m carrying limit.

**Waiting for the owner:** a parachute datasheet (opening height), possible patents on fixed leaning rotors, a cost limit, and the maker's confirmation of the battery's constant current.

```bash
.venv/bin/python winged/shared_rotors.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python winged/shared_build.py
```

```bash
.venv/bin/python winged/flight.py --self-test
```

Without `--self-test` the last one flies every case, about 6 minutes. It reads weights from `winged/results/shared_cad.json`, so draw first.

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python winged/stress.py
```

This takes about 7 minutes. `winged/loop.py` has its own instructions at the top.

The drawing recalculates its sizing from `shared_design.json`, so either can be run alone.

The working rules at the end of this file still apply.

---

# The six-rotor design (kept as a fallback)

Written 2026-12-26, before the switch. Its targets changed later that day: see [design/requirements.json](design/requirements.json) and [docs/test-loop.md](docs/test-loop.md), which are newer than the tables below. A two-battery version is in `designs/two_pack/`.

## Where things stood

**Rev 5 has its first complete CAD with every component loaded, and it fails its stress test.** The design has not been changed since. The next job is to redesign how the arms and legs join the hub.

| Measure | Result | Limit | |
|---|---:|---:|---|
| Takeoff weight, nominal / worst case, 10 kg payload | 48.94 / 50.95 kg | 47 kg | Fails |
| Hover with 5 kg payload, Delhi 45 °C | 46.5 min | 49 min | Fails |
| Kinds of part strong enough | 15 of 31 | 31 | Fails |
| Parachute landing, leg travel needed | 271 mm | 243 mm available | Fails |
| Parachute landing without payload | 10.85 g | 8 g | Fails |
| Battery change | 4.3 min | 2 min | Fails |
| Arm change | 3.3 min, one hex key | 10 min, two keys | Passes on assumed times |
| All parts joined, no overlaps | 202 parts, 308 joints | all | Passes on unconfirmed data |

`checks/run.py` tracks 79 problems: 4 solved, 11 provisional, 13 failing, 16 ready to start, 35 blocked. *Provisional* means it passes, but on data nobody has confirmed yet.

**Nothing here has been physically tested.** Every figure is calculated.

## Why the structure fails

Full results: [outputs/rev5/stress.md](outputs/rev5/stress.md). Reserve factor = allowable / (1.5 × stress), so below 1 fails.

| Part | Worst in flight | Worst overall |
|---|---:|---:|
| Lower hub plate | 0.48 | 0.11 |
| Arm side plates | 0.63 | 0.19 |
| Upper hub plate | 0.48 | 0.26 |
| Lower leg rings | 1.48 | 0.29 |
| Leg feet | 6.45 | 0.32 |
| Arm tubes | 2.77 | 1.27 |
| Sliding leg tubes | over 10 | 1.31 |

1. **The hub does not act as a box beam.** The side plates are screwed to the clamp blocks but not to the hub plates. Only 24–50% of the expected plate force develops, and the 3 mm plates carry the rest in bending.
2. **Each leg pushes on the lower plate alone,** through one glued ring and four small bolts.
3. **Front-to-back leg bracing is missing.** It is needed, but would not save the hub: the lower plate fails a level landing at 0.17, with no drag at all.
4. **The lightening holes are not the cause.** Filling them moves the lower plate only from 0.11 to 0.12.

The verdicts hold under four alternative joint assumptions. A factor of 0.11 means "redesign this", not "nine times overloaded": the model is linear, and real parts would yield and shed load.

## Next steps

1. **Owner decides which aircraft to redesign:** the lighter 5 kg-payload concept (recommended) or the current 47 kg one. See the decisions below.
2. **Fix the load paths, not yet analysed:** flanges on the side plates bolted to both hub plates; one solid block per leg bolted through both plates; front-to-back bracing. Then resize the plates.
3. **Fix the landing gear.** One crushable core cannot suit both full and empty weight. Options: a two-stage core, a core matched to the payload, or a smaller payload.
4. **Rebuild the CAD and repeat the loads and stress test** until check 68 passes.
5. **Then fly it:** give `model/flight_sim.py` the CAD's own mass, balance and inertia and run 100 flights. This was planned but not done, because flights cannot rescue a hub that fails at full throttle.
6. **Then compare options in a decision matrix** (5, 7.5 and 10 kg; six or eight motors; both motor types) and run 20,000 flights on Colab for the finalist only.

## Decisions waiting for the owner

| Decision | Proposal so far |
|---|---|
| Which aircraft to redesign | Six 12-cell T-Motor MN8017 with 5 kg payload, estimated 32.6 kg. The estimate predates the CAD, which came out heavier than estimated, and the motor has no published continuous-power or weather rating |
| Success criteria and score weights | Work 30%, cost 20%, weight 20%, margin 15%, easy to build 15%. The owner asked to change something and has not said what |
| Survey limits (problem 1) | 100 ha per flight at 100 m and 8 m/s, about 34 min; 5 cm accuracy on hard ground |
| Distance from the survey line in wind (79) | Within 5 m for 99% of flights, 10 m always |
| Vibration limits (27) | 30 m/s² at the flight controller, from ArduPilot; payload unknown |
| Cost, service life, quantity (4) | None |
| Battery straps and the 10 mm gap rule (77) | Exempt straps; they are soft and touch the battery anyway |

## Already decided

- Construction monitoring comes first, then crops, then buried minerals. One flight should cover 100 ha or more.
- The benchmark is the DJI Matrice 400: carry 5 kg for twice as long, 49 minutes. Its 25-minute figure is our own estimate from DJI's published data.
- The frame may be custom; everything else is bought. It must be easy to build and maintain: batteries changed without tools in 2 minutes, an arm in 10 minutes with two hex keys, one cover to reach the electronics.
- Takeoff weight at most 47 kg, safety factor 1.5, and at most 8 g in an emergency parachute landing.
- After a motor failure the drone may turn slowly, and must land promptly.

All limits are in [design/requirements.json](design/requirements.json).

## Questions for suppliers

No replies have been recorded.

- **Grepow (Tattu):** continuous current at 45 °C for the 14S 36 Ah and 41 Ah packs. Their page gives conflicting figures; our simulated flights peak at 65 A per pack.
- **Hobbywing:** can the X9 G2L take 45 A for 45 seconds, with brief peaks near 60 A? Dust rating?
- **T-Motor:** continuous power and weather rating of the MN8017.
- **Galaxy GBS 10/650:** installed weight, opening force, price and shipping to India.
- **Carbon plate supplier:** a sample for a bolt-hole test at 80 °C.
- **CHCNAV:** vibration limit of the AA15 LiDAR.

## Where things are

| Need | Location |
|---|---|
| Limits, chosen parts, options, dimensions | [design/](design/) |
| Calculations: search, loads, structure, flights | [model/](model/), files `rev5.py`, `search.py`, `loads.py`, `structure.py`, `flight_sim.py` |
| CAD generator and stress test | [cad/rev5/build.py](cad/rev5/build.py), [cad/rev5/fea.py](cad/rev5/fea.py) |
| The CAD | [cad/hexa_x_rev5.FCStd](cad/hexa_x_rev5.FCStd) |
| Results and pictures | [outputs/rev5/](outputs/rev5/) |
| Problem list and checker | [checks/problems.json](checks/problems.json), [checks/run.py](checks/run.py) |
| Colab flight simulation | [colab_rev5/](colab_rev5/) |
| Agent roles | [.claude/agents/](.claude/agents/) |
| How we got here | [Checkpoint 06](checkpoints/checkpoint_06_rev5_real_parts_loads_checks_t4_sim_log.md), [checkpoint 07](checkpoints/checkpoint_07_rev5_loaded_cad_stress_test_log.md), [checkpoint 08](checkpoints/checkpoint_08_winged_four_rotor_flight_stress_loop_log.md) (the move to the winged drone), [checkpoint 09](checkpoints/checkpoint_09_compact_to_long_range_drone_log.md) (the compact, tandem, sleeker and long-range drones) |

## Running it (macOS)

See what is solved, and prove the checker still catches bad designs:

```bash
python3 checks/run.py
```

```bash
python3 checks/run.py --self-test
```

Regenerate in this order. Each step reads the one before, and overwrites tracked files:

```bash
.venv/bin/python model/search.py
```

```bash
.venv/bin/python model/loads.py
```

```bash
.venv/bin/python model/structure.py
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python cad/rev5/build.py
```

```bash
.venv/bin/python model/loads.py --cad
```

```bash
/Applications/FreeCAD.app/Contents/Resources/bin/python cad/rev5/fea.py --work /tmp/hexa_fea
```

The stress test takes about 10 minutes and writes about 1.2 GB to its work folder. Running `structure.py` again needs plain `loads.py` first, because it compares its loads with the 47 kg sizing version, not the CAD version.

## Traps

- **The arm moments listed in `loads.json` are slightly low.** They leave out the arm tube's own inertia: 312 N·m listed, about 331 N·m actual in the forward landing. `structure.py` has the same gap. The stress test uses the full loads.
- **Check 65 fails partly because of its own rule.** It wants each stress read beside the part's single peak, but the model reports the highest stress clear of every bolt hole. It should judge each hole separately. Some stresses also really do change by more than 5% on a finer mesh. Fix the rule; do not loosen it.
- **The flight results are out of date.** `flight_sim.json` is the 20,000-flight T4 run of the 47 kg estimate, made before the parts and limits last changed. Rebuild the Colab zip before running it again.
- **The motor-failure load is slightly low.** Flights reached 2.72 times hover thrust; the loads assume 2.6.
- **Not modelled:** crushing of the leg guide tube wall at the lower ring (a rough estimate says it may fail), buckling, bolt loosening, glue, fatigue. Wires are not drawn.
- **Ten of the 15 onboard components use placeholder sizes or weights,** marked in `design/parts.json`.
- **Rev 4 is frozen.** Do not rely on its stress results: they did not use its CAD geometry.
- **PROJECT.md and README.md lag behind.** PROJECT.md predates the CAD; README.md describes Rev 2.

## Working rules

- The owner approves the list of files before each batch of edits. Finished work is committed locally; ask before pushing. **The GitHub repo is public,** so check for personal details first.
- Fix the generator script, never its output.
- One agent builds and another writes the check, without reading each other's code. Never adjust a check to make a design pass.
- Use sourced numbers or mark them as placeholders. Test ranges rather than guesses.
- The owner is a civil engineer: explain in terms of loads, stresses and load paths, in plain English.
