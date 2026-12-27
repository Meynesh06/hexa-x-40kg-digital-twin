# Handoff

Updated 2026-12-27, on branch `rev5`. Read this first. [PROJECT.md](PROJECT.md) and [README.md](README.md) are older and describe six-rotor aircraft.

## The project is now a winged drone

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
| How we got here | [Checkpoint 06](checkpoints/checkpoint_06_rev5_real_parts_loads_checks_t4_sim_log.md), [checkpoint 07](checkpoints/checkpoint_07_rev5_loaded_cad_stress_test_log.md), [checkpoint 08](checkpoints/checkpoint_08_winged_four_rotor_flight_stress_loop_log.md) (the move to the winged drone) |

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
