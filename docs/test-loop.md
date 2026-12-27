# Test loop: comparing several designs fairly

Status: **partly built.** [designs/run.py](../designs/run.py) runs one design through stage 2 and the checks. Approved 2026-12-26. All limits are in [design/requirements.json](../design/requirements.json).

## Goal

Put any number of drone designs through the same trusted tests, then choose the best one from a single scorecard.

## How a design moves through

| Stage | How many designs | Tests | Runs on |
|---|---|---|---|
| 1. Screen | Hundreds | Weight, flight time, battery and motor current, lift after a motor failure | Mac |
| 2. Draw and stress | About ten | CAD, measured weight and balance, gaps, loads, stress | Mac, one design at a time |
| 3. Fly | Best three | 20,000 simulated flights per situation, then airflow | Colab for flights; airflow to be decided |
| 4. Score | Whatever is left | Gates first, then the eight axes side by side | Mac |

A design that fails a gate stops there. The reason is kept, so we learn from it.

**Gates:** strength, motor failure, loss of one battery, heat, electrical ratings, Indian weather, drone rules, takeoff weight.

**Axes:** endurance, payload, cost, availability, maintainability, data quality, autonomy, ease of manufacture. We aim to lead on payload, availability and maintainability.

## Rules

1. **Each design has its own folder** in `designs/`, holding only its parts list, layout or CAD script where they differ from Rev 5. It runs in its own copy of the last commit, so every design faces the same limits and tests.
2. **A test proves itself before it judges a design.** It must reproduce a known answer and reject a design known to be bad.
3. **Limits are set before scoring** and never changed to suit a design.
4. **One agent builds and another writes the check,** without reading each other's code.
5. **A pass on unconfirmed data is marked provisional,** never solved.

## What each test has proved so far

| Test | Known answer | Known-bad design | Still missing |
|---|---|---|---|
| Flight time | 8 published flights of similar drones: 19% low to 1% high | n/a | Not valid for drones that drain their batteries very fast |
| Strength | Ten known answers from textbooks and CalculiX | Rev 5 fails | A comparison with a physical test |
| Flight simulation | Textbook physics | None yet | A comparison with a real flight |
| Pass/fail checker | Passes sample designs that should pass | Catches 590 deliberately changed designs | Checks for the newer problems |
| Electrical, heat, airflow, swinging cable, autopilot, communications | None | None | Everything |

## Running a design

```bash
.venv/bin/python designs/run.py rev5
```

Use the name of a folder in `designs/` for any other design. Commit changes to the tools first: the run uses the last commit. It takes about 11 minutes. Run one design at a time, because the stress test needs several GB of memory.

For the flights, upload the zip of every design to `colab_rev5/flight_sim.ipynb` together. Rev 5's is `colab_rev5/flight_sim_inputs.zip`; the others are `designs/NAME/results/NAME.zip`. Put each `flight_sim.json` that comes back in that design's results folder, then run the design again. The notebook has been tried on the Mac with two designs, but not yet on Colab.

## Limits of the tools

- `loads.py`, `structure.py`, `flight_sim.py` and `fea.py` assume six arms. Eight-arm designs can only be screened for now.
- `build.py` and `fea.py` accept one battery pack across the front and one along each side, or any of these.
- `build.py` and `fea.py` contain Mac-only paths to FreeCAD, so CAD and stress stay on the Mac. That is fast enough for about ten designs.
- The written comments in `stress.md` were composed for Rev 5. For other designs, trust its tables.
- The 10 kg payload is a limit, not a design choice. Changing it means running every design again.

## Order of work

1. **Done.** Run each design in its own copy. Rev 5 came out the same as before.
2. **Done.** Draw a two-battery design, and let the notebook fly several designs in one run.
3. Add checks for battery and wiring, loss of one battery, and the swinging cable.
4. Compare two and three battery packs.
5. Redesign the hub and legs for the winner.
6. Add heat, airflow, autopilot and communications.

## Open questions that could change the design

| Question | Why it matters | Who can answer |
|---|---|---|
| What current can the Tattu packs supply continuously at 45 °C? | With two packs, normal hover needs an estimated 61 to 65 A each near the end of a flight. The rating we can rely on is 36 to 41 A | Grepow (Tattu) |
| How much of the AirGRAD's 10 kg is actually airborne? | It sets the payload, and so the size of the drone | GEM Systems |
| Does a customer need sensors this heavy? | It is the reason for building a large drone | A mining or exploration company |
| What is the budget per aircraft? | Cost cannot be scored without it | Owner |
| How many kilometres of survey line per flight? | The 30-minute target is hover time, not survey time | Owner, with a customer |
