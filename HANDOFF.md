# Handoff: Hexa-X Rev 5

Written 2026-12-26, on branch `rev5`. Read this first, then [PROJECT.md](PROJECT.md) for the goal and background. Where the two disagree, this file is newer.

## Where things stand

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
| How we got here | [Checkpoint 06](checkpoints/checkpoint_06_rev5_real_parts_loads_checks_t4_sim_log.md), [checkpoint 07](checkpoints/checkpoint_07_rev5_loaded_cad_stress_test_log.md) |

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
