"""Try every Rev 5 combination and write outputs/rev5/search.json and search.svg."""
import collections
import hashlib
import itertools
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

import rev5

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "rev5"
INPUTS = ["design/options.json", "design/requirements.json", "model/rev5.py", "model/search.py"]


def rounded(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [rounded(v) for v in value]
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    return value


def search(o, r, takeoff_kg):
    combos = itertools.product(o["motors"], rev5.assumption(o, "motor_counts"), o["batteries"],
                               rev5.assumption(o, "pack_counts"), o["arm_tubes"])
    designs = [rounded(rev5.evaluate(o, r, takeoff_kg, keys)) for keys in combos]
    # Ties go alphabetically, so the order of entries in options.json does not matter.
    designs.sort(key=lambda d: (bool(d["rejected"]), d["hover_min"] is None, -(d["hover_min"] or 0.0),
                                d["motor"], d["motor_count"], d["battery"], d["pack_count"], d["arm_tube"]))
    return designs


def json_text(inputs, drones, runs):
    """One design per line, so the file stays readable and diffable."""
    blocks = []
    for run in runs:
        lines = ",\n".join(json.dumps(d) for d in run["designs"])
        blocks.append('{"takeoff_mass_kg": %s, "designs": [\n%s\n]}'
                      % (json.dumps(run["takeoff_mass_kg"]), lines))
    return '{"inputs": %s,\n"real_drone_test": %s,\n"runs": [\n%s\n]}\n' % (
        json.dumps(inputs, indent=1), json.dumps(drones, indent=1), ",\n".join(blocks))


def pareto(designs):
    """Designs that no other design beats on both hover time and mass left."""
    front, most_mass = [], float("-inf")
    for d in sorted(designs, key=lambda d: (-d["hover_min"], -d["other_mass_budget_kg"])):
        if d["other_mass_budget_kg"] > most_mass:
            front.append(d)
            most_mass = d["other_mass_budget_kg"]
    return front


def chart(o, r, run, path):
    takeoff_kg = run["takeoff_mass_kg"]
    passing = [d for d in run["designs"] if not d["rejected"]]
    target_min = r["hover_time_min"]["value"]
    rev4_kg = rev5.assumption(o, "rev4_other_mass_kg")
    needed_kg = rev5.assumption(o, "other_mass_min_kg")
    motors = list(o["motors"])
    batteries = list(o["batteries"])
    colours = dict(zip(motors, plt.get_cmap("tab10").colors))
    markers = dict(zip(batteries, ["o", "s", "^", "v", "D", "P", "X", "*", "<", ">", "h"]))
    assert len(markers) == len(batteries), "add more marker shapes"

    plt.rcParams.update({"svg.hashsalt": "rev5-search", "font.size": 9})
    fig = plt.figure(figsize=(13, 8))
    ax = fig.add_axes([0.06, 0.25, 0.68, 0.68])
    for d in passing:
        ax.plot(d["other_mass_budget_kg"], d["hover_min"], markers[d["battery"]],
                color=colours[d["motor"]], markersize=7, alpha=0.85, markeredgewidth=0)
    ax.axhline(target_min, color="black", linestyle="--", linewidth=1)
    ax.axvline(rev4_kg, color="dimgray", linestyle="--", linewidth=1)
    ax.axvline(needed_kg, color="black", linestyle="--", linewidth=1)
    ax.set_xlim(left=min(needed_kg, rev4_kg) - 0.8,
                right=max([rev4_kg] + [d["other_mass_budget_kg"] for d in passing]) * 1.08)
    ax.set_ylim(bottom=target_min - 3, top=max([target_min] + [d["hover_min"] for d in passing]) + 0.6)
    ax.text(0.01, target_min - 0.4, f"Hover time target {target_min:g} min", ha="left", va="top",
            transform=ax.get_yaxis_transform())
    ax.text(rev4_kg - 0.1, 0.98, f"Rev 4 needed {rev4_kg:g} kg", rotation=90, ha="right", va="top",
            transform=ax.get_xaxis_transform())
    ax.text(needed_kg - 0.05, 0.98, f"Other parts need {needed_kg:g} kg (estimate)", rotation=90,
            ha="right", va="top", transform=ax.get_xaxis_transform())
    ax.set_xlabel("Mass left for the rest of the aircraft (kg): frame, electronics, parachute and so on")
    ax.set_ylabel("Hover time (minutes)")
    ax.set_title(f"Designs that pass every check at {takeoff_kg:g} kg takeoff mass "
                 f"({len(passing)} designs; some still need data confirmed)")
    ax.grid(alpha=0.3)

    # Numbers on the chart, full names underneath, so labels cannot collide with each other.
    front = pareto(passing)
    # Up to eight, spread evenly so both ends (longest hover, most mass left) are named.
    best = front
    notes = []
    for number, d in enumerate(best, 1):
        ax.annotate(str(number), (d["other_mass_budget_kg"], d["hover_min"]), xytext=(4, 5),
                    textcoords="offset points", fontweight="bold")
        notes.append(f"{number}.  {o['motors'][d['motor']]['name'].split(',')[0]} x{d['motor_count']}, "
                     f"{d['pack_count']} x {o['batteries'][d['battery']]['name'].split(',')[0]}: "
                     f"{d['hover_min']:.1f} min, {d['other_mass_budget_kg']:.2f} kg left")
    fig.text(0.06, 0.17, "Numbered points: no other design has both more hover time and more mass left",
             fontweight="bold")
    for i, note in enumerate(notes):
        fig.text(0.06 + 0.46 * (i // 4), 0.14 - 0.028 * (i % 4), note)

    motor_keys = [Line2D([], [], marker="o", linestyle="", color=colours[m],
                         label=o["motors"][m]["name"].split(",")[0]) for m in motors
                  if any(d["motor"] == m for d in passing)]
    pack_keys = [Line2D([], [], marker=markers[b], linestyle="", color="gray",
                        label=o["batteries"][b]["name"].split(",")[0]) for b in batteries
                 if any(d["battery"] == b for d in passing)]
    if passing:
        first = fig.legend(handles=motor_keys, title="Motor (colour)", loc="upper left",
                           bbox_to_anchor=(0.755, 0.93))
        fig.legend(handles=pack_keys, title="Battery pack (shape)", loc="upper left",
                   bbox_to_anchor=(0.755, 0.65))
        fig.add_artist(first)
    fig.savefig(path, format="svg", metadata={"Date": None})
    plt.close(fig)


def main():
    o = json.loads((ROOT / "design/options.json").read_text())
    r = json.loads((ROOT / "design/requirements.json").read_text())
    inputs = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in INPUTS}
    drones = rounded(rev5.real_drone_predictions(o, r))
    masses = [r["takeoff_mass_max_kg"]["value"], rev5.assumption(o, "what_if_takeoff_mass_kg")]
    runs = [{"takeoff_mass_kg": m, "designs": search(o, r, m)} for m in masses]

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "search.json").write_text(json_text(inputs, drones, runs))
    chart(o, r, runs[0], OUT / "search.svg")

    for d in drones:
        ratio = d["predicted_min"] / d["published_min"]
        verdict = ("pass" if 0.80 <= ratio <= 1.05 else "FAIL") if d["use_in_test"] else "not in test"
        print(f"{d['name']:36} published {d['published_min']:5} predicted {d['predicted_min']:6.2f} "
              f"ratio {ratio:.3f} {verdict}")
    for run in runs:
        passing = [d for d in run["designs"] if not d["rejected"]]
        print(f"\n{run['takeoff_mass_kg']:g} kg: {len(passing)} of {len(run['designs'])} designs pass")
        for reason, count in collections.Counter(
                x for d in run["designs"] for x in d["rejected"]).most_common():
            print(f"  {count:5} {reason}")
        for d in passing[:10]:
            print(" ", json.dumps(d))


if __name__ == "__main__":
    main()
