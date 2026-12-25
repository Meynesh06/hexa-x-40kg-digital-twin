#!/usr/bin/env python3
"""Decide which design problems are solved. Standard library only.

    python3 checks/run.py              run every check
    python3 checks/run.py --self-test  prove the checks can both fail and pass

SOLVED       check passes on confirmed data, and everything it needs is solved
PROVISIONAL  check passes, but on unconfirmed data or unsolved prerequisites
FAILING      check fails
READY        no check written yet; prerequisites are solved, so work can start
BLOCKED      no check written yet; waiting on other problems

Exit code: 0 all solved, 1 work remains, 2 a check or input file is broken.
"""
import graphlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAD = "cad/rev4/pillar_D_master_assembly.py"
BATTERY_CAD = "cad/rev4/pillar_B_power_battery.py"


def load(path):
    return json.loads((ROOT / path).read_text())


def find(path, pattern):
    """All matches of pattern in a repo file. No match means the check is broken, not passed."""
    hits = re.findall(pattern, (ROOT / path).read_text())
    if not hits:
        raise LookupError(f"pattern not found in {path}: {pattern}")
    return hits


# --- Rules: plain values in, list of faults out. Empty list means pass. ---

def motor_data_faults(used, expected, bench_v, battery_v):
    if not expected:
        return [f"no test table for the chosen motor; Rev 4 uses {used}"]
    faults = [] if used == expected else [f"design uses {used}, not {expected}"]
    if bench_v is None or abs(bench_v - battery_v) > 0.05 * battery_v:
        faults.append(f"tested at {bench_v} V, battery is {battery_v} V")
    return faults


def battery_size_faults(space_mm, real_mm):
    # Sorted sides: a box fits inside another in some square-on orientation only if each side fits.
    if all(s >= r for s, r in zip(sorted(space_mm), sorted(real_mm))):
        return []
    return [f"space {sorted(space_mm)} mm, real pack {sorted(real_mm)} mm"]


def battery_capacity_faults(autopilot_mah, listed_ah, pack_ah, count):
    faults = []
    if autopilot_mah != pack_ah * count * 1000:
        faults.append(f"autopilot {autopilot_mah:.0f} mAh, should be {pack_ah * count * 1000:.0f}")
    if listed_ah != pack_ah:
        faults.append(f"parts list {listed_ah:g} Ah per pack, should be {pack_ah:g}")
    return faults


def arm_stiffness_faults(assumed_mpa, real_mpa):
    if assumed_mpa <= real_mpa:
        return []
    return [f"design assumes {assumed_mpa / 1000:.0f} GPa, real tube is {real_mpa / 1000:.0f} GPa"]


def hot_hover_minutes(base_min, base_w, density, base_density, extra_w):
    # Momentum theory: at fixed weight and efficiency, hover power scales with 1/sqrt(air density).
    return base_min * base_w / (base_w * math.sqrt(base_density / density) + extra_w)


def hover_time_faults(minutes, target):
    return [] if minutes >= target else [f"{minutes:.1f} min, target {target:g} min"]


# --- Checks: read the real design files, then apply a rule. ---

def motor_data(req, part):
    used = find(CAD, r"calibrate_propulsion\([^,]+,\s*hm\.(\w+)")[0]
    m = part("motor")
    return motor_data_faults(used, m["bench_constant"], m["bench_voltage_v"], part("battery_pack")["nominal_voltage_v"])


def battery_size(req, part):
    faults = []
    for path in (CAD, BATTERY_CAD):
        space = [float(x) for x in find(path, r"batt_l, batt_w, batt_h = ([\d.]+), ([\d.]+), ([\d.]+)")[0]]
        faults += [f"{Path(path).name}: {f}" for f in battery_size_faults(space, part("battery_pack")["size_mm"])]
    return faults


def battery_capacity(req, part):
    mah = float(find("colab_g4_sim_bundle/hexa_x_rev4.params", r"BAT1_CAPACITY\s+([\d.]+)")[0])
    listed = float(find("outputs/rev4/master_bom_rev4.csv", r"14S1P ([\d.]+) Ah")[0])
    b = part("battery_pack")
    return battery_capacity_faults(mah, listed, b["capacity_ah"], b["count"])


def arm_stiffness(req, part):
    used = find("cad/rev4/pillar_A_fea.py", r"E_boom = ([\d.]+)")
    used += find("cad/rev4/pillar_A_fea.py", r'"(\d+\.), \d+\., \d+\., 0\.\d+, 0\.\d+, 0\.\d+, \d+\., \d+\.')
    used += find("cad/rev4/pillar_F_modal_crash.py", r'NAME=T800_EQ", "\*ELASTIC", "([\d.]+)')
    return arm_stiffness_faults(max(map(float, used)), part("arm_tube")["axial_modulus_mpa"])


def hot_hover_time(req, part):
    flight = load("outputs/rev4/rev4_master_metrics.json")["flight"]
    air = {a["name"]: a["rho_kg_m3"] for a in load("colab_g4_sim_bundle/rev4_digital_twin_params.json")["atmospheres"]}
    minutes = hot_hover_minutes(flight["endurance_80dod_min"], flight["hover_bus_power_w"],
                                air[req("hover_time_condition")], air["ISA_MSL_15C"],
                                req("payload_power_in_hover_time_w") or 0.0)
    return hover_time_faults(minutes, req("hover_time_min"))


CHECKS = {f.__name__: f for f in (motor_data, battery_size, battery_capacity, arm_stiffness, hot_hover_time)}


# --- Runner ---

def evaluate(problems, requirements, parts, checks=CHECKS):
    """Return {id: (state, detail)}. States are always computed, never stored."""
    by_id = {p["id"]: p for p in problems}
    if len(by_id) != len(problems):
        raise ValueError("duplicate problem id")
    for p in problems:
        if missing := [n for n in p["needs"] if n not in by_id]:
            raise ValueError(f"problem {p['id']} needs unknown problems {missing}")

    out = {}
    for i in graphlib.TopologicalSorter({p["id"]: p["needs"] for p in problems}).static_order():
        p = by_id[i]
        waiting = sorted(n for n in p["needs"] if out[n][0] != "SOLVED")
        note = f"waiting on {', '.join(map(str, waiting))}" if waiting else ""
        unconfirmed = set()

        def req(key):
            if requirements[key]["status"] != "decided":
                unconfirmed.add(key)
            return requirements[key]["value"]

        def part(key):
            if parts[key]["confirmed"] is not True:
                unconfirmed.add(key)
            return parts[key]

        if "decide" in p:
            open_ = [k for k in p["decide"] if requirements[k]["status"] != "decided" or requirements[k]["value"] is None]
            out[i] = ("FAILING", "needs your decision: " + ", ".join(open_)) if open_ else ("SOLVED", "")
        elif "check" in p:
            try:
                faults = checks[p["check"]](req, part)
            except Exception as e:
                out[i] = ("ERROR", f"{type(e).__name__}: {e}")
                continue
            if faults:
                out[i] = ("FAILING", "; ".join(faults))
            elif unconfirmed or waiting:
                why = [f"unconfirmed: {', '.join(sorted(unconfirmed))}"] if unconfirmed else []
                out[i] = ("PROVISIONAL", "; ".join(why + ([note] if note else [])))
            else:
                out[i] = ("SOLVED", "")
        else:
            out[i] = ("BLOCKED", note) if waiting else ("READY", "write its check first")
    return out


def self_test():
    assert motor_data_faults("P80", None, None, 51.8)
    assert motor_data_faults("P80", "MAD", 51.8, 51.8)
    assert motor_data_faults("MAD", "MAD", 44.4, 51.8)
    assert not motor_data_faults("MAD", "MAD", 51.0, 51.8)
    assert battery_size_faults([240, 110, 78], [213, 91, 141])
    assert not battery_size_faults([145, 215, 95], [213, 91, 141])
    assert len(battery_capacity_faults(33000, 11, 33, 3)) == 2
    assert not battery_capacity_faults(99000, 33, 33, 3)
    assert arm_stiffness_faults(135000, 90000) and not arm_stiffness_faults(90000, 90000)
    assert math.isclose(hot_hover_minutes(40, 5000, 1.2, 1.2, 0), 40)
    assert math.isclose(hot_hover_minutes(40, 5000, 0.3, 1.2, 0), 20)
    assert math.isclose(hot_hover_minutes(40, 5000, 1.2, 1.2, 5000), 20)
    assert hover_time_faults(43.9, 44) and not hover_time_faults(44, 44)

    problems = [{"id": 1, "needs": [], "decide": ["r"]}, {"id": 2, "needs": [1], "check": "c"}, {"id": 3, "needs": [2]}]

    def states(status, confirmed, check, value=1):
        got = evaluate(problems, {"r": {"value": value, "status": status}}, {"x": {"confirmed": confirmed}}, {"c": check})
        return [got[i][0] for i in (1, 2, 3)]

    def passes(req, part):
        part("x")
        return []

    def crashes(req, part):
        raise LookupError("gone")

    assert states("decided", True, passes) == ["SOLVED", "SOLVED", "READY"]
    assert states("decided", False, passes) == ["SOLVED", "PROVISIONAL", "BLOCKED"]
    assert states("proposed", True, passes) == ["FAILING", "PROVISIONAL", "BLOCKED"]
    assert states("decided", True, passes, value=None)[0] == "FAILING"
    assert states("decided", True, lambda r, p: ["bad"]) == ["SOLVED", "FAILING", "BLOCKED"]
    assert states("decided", True, crashes) == ["SOLVED", "ERROR", "BLOCKED"]
    print("self-test passed")


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    if sys.argv[1:]:
        sys.exit(__doc__)
    problems = load("checks/problems.json")
    results = evaluate(problems, load("design/requirements.json"), load("design/parts.json"))
    titles = {p["id"]: p["title"] for p in problems}
    for state in ("ERROR", "FAILING", "PROVISIONAL", "READY", "BLOCKED", "SOLVED"):
        rows = sorted((i, d) for i, (s, d) in results.items() if s == state)
        print(f"\n{state} ({len(rows)})")
        for i, detail in rows:
            print(f"  {i:>2}  {titles[i]}" + (f"\n        {detail}" if detail else ""))
    frozen = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "design/requirements.json"],
                            capture_output=True).returncode == 0 and \
        subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", "HEAD", "--", "design/requirements.json"]).returncode == 0
    print(f"\nLimits: {'unchanged since last commit' if frozen else 'NOT COMMITTED, so changes to them cannot be detected'}")
    states = {s for s, _ in results.values()}
    sys.exit(2 if "ERROR" in states else 0 if states == {"SOLVED"} else 1)


if __name__ == "__main__":
    main()
