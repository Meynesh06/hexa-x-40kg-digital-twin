# Test loop: comparing several designs fairly

Status: **planned, not built.** Approved 2026-12-26. All limits are in [design/requirements.json](../design/requirements.json).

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

1. **Each design has its own folder** for inputs and results. Limits, part data and tests are shared, so every design faces the same rules.
2. **A test proves itself before it judges a design.** It must reproduce a known answer and reject a design known to be bad.
3. **Limits are set before scoring** and never changed to suit a design.
4. **One agent builds and another writes the check,** without reading each other's code.
5. **A pass on unconfirmed data is marked provisional,** never solved.

## What each test has proved so far

| Test | Known answer | Known-bad design | Still missing |
|---|---|---|---|
| Flight time | 8 published flights of similar drones: 19% low to 1% high | n/a | Not valid for drones that drain their batteries very fast |
| Strength | Textbook cases and CalculiX | Rev 5 fails | A simple frame with a hand-calculated pass |
| Flight simulation | Textbook physics | None yet | A comparison with a real flight |
| Pass/fail checker | n/a | Catches 590 deliberately changed designs | Checks for the newer problems |
| Electrical, heat, airflow, swinging cable, autopilot, communications | None | None | Everything |

## What must change in the tools

- Every tool reads the fixed files in `design/` and writes to `outputs/rev5/`, so a second design would overwrite the first.
- `loads.py`, `structure.py`, `flight_sim.py` and `fea.py` assume six arms. Eight-arm designs can only be screened for now.
- `build.py` and `fea.py` contain Mac-only paths to FreeCAD. They will not run on Colab until those are replaced, and that has not been tried.

## Order of work

1. Let the tools handle several designs. Rev 5 is the known failure: it must still fail for the same reasons.
2. Add the simple test frame that should pass.
3. Add checks for battery and wiring, loss of one battery, and the swinging cable.
4. Compare designs: two or three battery packs, and different payload weights.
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
