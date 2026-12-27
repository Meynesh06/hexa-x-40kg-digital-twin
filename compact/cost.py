"""What one compact drone costs to build in India, and each of a batch of ten.

    .venv/bin/python compact/cost.py              test, add up, and write compact/results/cost.{json,md}
    .venv/bin/python compact/cost.py --self-test  tests only

Parts and weights come from the drawing (compact/results/cad.json), prices from compact/cost.json. Rupees, without GST unless it says so.
Low and high take every price at its best or worst at once, so the truth should lie well inside them.
"""
import copy
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
C = json.loads((HERE / "cost.json").read_text())
ITEMS = json.loads((HERE / "results/cad.json").read_text())["mass"]["items"]
CASES = ("low", "expected", "high")
BUYERS = {"motor", "battery", "servo", "satellite", "small_computer", "power", "sensor_converter", "converter", "flight_controller", "video_link", "airspeed", "rangefinder", "lights", "parachute", "payload"}
KINDS = [      # what each made part is; the first match counts
    ("tubes", ("spar_centre", "spar_left", "spar_right", "boom_", "backbone", "leg_guide", "leg_front", "leg_tail")),
    ("machined", ("mount_", "saddle_left", "saddle_right", "saddle_middle", "leg_clamp", "leg_piston", "leg_collar", "spar_sleeve")),
    ("printed", ("foot_", "tail_saddle", "pod_hanger", "saddle_parachute", "leg_plate")),
    ("foam", ("leg_foam", "fairing_post", "leg_fairing_upper")),
    ("cloth", ("wing_skin", "rib_", "patch_", "tailplane", "fin", "pod", "shelf", "leg_fairing", "sensor_nose", "sensor_tail", "parachute_fairing", "payload_plate"))]


def rate(name, i, book=None):
    return (book or C)["rates"][name]["value"][i]


def sort_parts(items):
    """Every drawn part is either bought, and has a price, or made, and has a kind. Anything else stops the sum."""
    names = [k for v in [*C["bought"].values(), C["lidar"]] for k in v["parts"]]
    made, bought = {k: [] for k, _ in KINDS}, []
    for item in items:
        n = item["name"]
        if item["group"].startswith("not drawn"):
            continue
        kind = next((k for k, starts in KINDS if n.startswith(starts)), None)
        if kind:
            made[kind].append(item)
        elif any(n == p or n.startswith(p) for p in names):
            bought.append(n)
        else:
            raise ValueError(f"{n} has neither a price nor a kind")
    idle = [p for p in names if not any(n.startswith(p) for n in bought)]
    if idle:
        raise ValueError(f"priced but not in the drawing: {idle}")
    return made


def landed(part, i, discount=0.0):
    """(price in rupees, freight, duty) for all pieces of one bought part."""
    price = part["count"] * part["price"][i] * (1 - discount)
    if part["currency"] == "INR":
        return price, 0.0, 0.0
    price *= rate("USD", i)
    kind = "battery_" if part.get("battery") else ""
    freight = price * rate(kind + "freight", i)
    return price, freight, (price + freight) * rate(kind + "duty", i) * (1 + rate("surcharge", i))


def aircraft(i, ten=False):
    """Every line of one aircraft without its LiDAR, rupees. ten: each of a batch of ten."""
    f, made = C["frame"], sort_parts(ITEMS)
    kg = {k: sum(x["kg"] for x in v) for k, v in made.items()}
    cut = C["batch"]["discount"]["value"][i] if ten else 0.0
    hours = lambda name: f[name]["ten" if ten else "one"][i]  # noqa: E731
    lines, freight, duty = {}, 0.0, 0.0
    for name, part in C["bought"].items():
        price, carried, taxed = landed(part, i, cut)
        lines[name] = ("bought", price)
        freight, duty = freight + carried, duty + taxed
    lines["Freight and insurance"], lines["Customs duty"] = ("import", freight), ("import", duty)
    lines["Carbon tubes"] = ("frame materials", kg["tubes"] * f["tube_inr_kg"]["value"][i] * f["tube_inr_kg"]["waste"][i])
    lines["Cloth, foam core and resin"] = ("frame materials", kg["cloth"] * f["cloth_inr_kg"]["value"][i])
    lines["Shaped foam"] = ("frame materials", kg["foam"] * f["foam_inr_kg"]["value"][i])
    lines["Printed parts"] = ("frame materials", kg["printed"] * f["print_inr_kg"]["value"][i])
    lines["Aluminium"] = ("frame materials", 8 * kg["machined"] * f["aluminium_inr_kg"]["value"][i])
    for name, value in f["allowances_inr"]["value"].items():
        lines[name] = ("frame materials", value[i])
    lines["Machining"] = ("work", len(made["machined"]) * hours("machining_h_each") * rate("machining_inr_h", i))
    for name, key in (("Laminating", "laminating_h"), ("Assembly and wiring", "assembly_h"), ("Testing and first flights", "testing_h")):
        lines[name] = ("work", hours(key) * rate("labour_inr_h", i))
    return lines


def total(lines):
    return sum(v for _, v in lines.values())


def lidar(i, ten=False):
    return sum(landed(C["lidar"], i, C["batch"]["discount"]["value"][i] if ten else 0.0))


def groups(lines):
    out = {}
    for kind, v in lines.values():
        out[kind] = out.get(kind, 0) + v
    return out


def self_test():
    # By hand: 1000 dollars at 92.9 is 92,900; 8% freight 7,432; 10% duty with 10% on top of it, on 100,332, is 11,036.5.
    got = landed({"count": 2, "price": [0, 500, 0], "currency": "USD"}, 1)
    assert all(math.isclose(a, b, rel_tol=1e-4) for a, b in zip(got, (92900, 7432, 11036.5))), got
    # By hand: a battery of 740 dollars: 68,746; 25% freight 17,186.5; 22% of 85,932.5 is 18,905.2.
    got = landed(C["bought"]["Main battery"], 1)
    assert all(math.isclose(a, b, rel_tol=1e-4) for a, b in zip(got, (68746, 17186.5, 18905.2))), got
    assert landed({"count": 1, "price": [5, 5, 5], "currency": "INR"}, 1) == (5, 0, 0)
    made = sort_parts(ITEMS)
    drawn = [x for x in ITEMS if not x["group"].startswith("not drawn")]
    assert math.isclose(sum(x["kg"] for v in made.values() for x in v) + sum(x["kg"] for x in drawn if x["group"] in ("equipment", "batteries", "lift motors", "payload")), sum(x["kg"] for x in drawn), rel_tol=1e-9)
    for i in range(3):
        assert total(aircraft(i, True)) < total(aircraft(i)), "a batch costs more than one"
        assert math.isclose(sum(groups(aircraft(i)).values()), total(aircraft(i)))
    assert total(aircraft(0)) < total(aircraft(1)) < total(aircraft(2))
    for part in [*C["bought"].values(), C["lidar"]]:
        assert part["price"] == sorted(part["price"]) and part["source"] and part["basis"] in ("sourced", "assumed"), part
    # A part without a price, and a price without a part, must both stop the sum.
    for spoil in ([*ITEMS, {"name": "mystery box", "group": "equipment", "kg": 1}], [x for x in ITEMS if x["name"] != "rangefinder"]):
        try:
            sort_parts(copy.deepcopy(spoil))
        except ValueError:
            continue
        raise AssertionError("a missing price or part was not noticed")
    print("self-test passed")


def lakh(v):
    return f"{v / 1e5:.1f}"


def page(rep):
    one, ten, eye = rep["one"], rep["ten"], rep["lidar"]
    row = lambda what, a: f"| {what} | " + " | ".join(lakh(x) for x in a) + " |"  # noqa: E731
    out = ["# What one compact drone costs", "", "Generated by `compact/cost.py` from `compact/cost.json`; do not edit. Cost to build in India, in lakh rupees (1 lakh = 100,000), without GST. Prices read on 2026-12-27, none confirmed by a supplier.", "",
           "| | Low | Expected | High |", "|---|---:|---:|---:|", row("**One aircraft, without its LiDAR**", [total(x) for x in one]), row("Each of a batch of ten, without LiDAR", [total(x) for x in ten]), row("The LiDAR with its camera, landed", eye),
           row("**One aircraft with its LiDAR**", [total(x) + y for x, y in zip(one, eye)]), row("Second battery, charger and case, to operate it", rep["to_operate"]), "",
           "Low and high take every price at its best or worst at once.", "", "## Where the money goes, one aircraft without LiDAR", "", "| | Low | Expected | High | Share |", "|---|---:|---:|---:|---:|"]
    g = [groups(x) for x in one]
    out += [f"| {k} | " + " | ".join(lakh(x[k]) for x in g) + f" | {g[1][k] / total(one[1]):.0%} |" for k in sorted(g[1], key=lambda k: -g[1][k])]
    out += ["", "## Every line, biggest first", "", "| Item | Low | Expected | High | Batch of ten, expected | Price is |", "|---|---:|---:|---:|---:|---|"]
    for k in sorted(one[1], key=lambda k: -one[1][k][1]):
        basis = C["bought"][k]["basis"] if k in C["bought"] else "sourced" if k == "Carbon tubes" else "assumed"
        out.append(f"| {k} | " + " | ".join(f"{x[k][1]:,.0f}" for x in one) + f" | {ten[1][k][1]:,.0f} | {basis} |")
    out += ["", "In rupees.", "", "## GST", "", f"About {lakh(rep['gst_in'])} lakh of GST is paid on the way for the aircraft without LiDAR, and {lakh(rep['gst_in_lidar'])} on the LiDAR. A registered maker normally claims it back. A finished drone sells with {rate('gst_out', 1):.0%} GST. A tax adviser should confirm both.", "",
            "## Rivals", "", "| | Asking price, lakh | Against our expected cost without LiDAR |", "|---|---:|---:|"]
    for k, v in rep["rivals"].items():
        a, b = v
        out.append(f"| {k} | {lakh(a) if a == b else lakh(a) + ' to ' + lakh(b)} | {a / total(one[1]):.1f}" + ("" if a == b else f" to {b / total(one[1]):.1f}") + " times |")
    out += ["", "**These are selling prices abroad or unconfirmed, and ours is only the cost of building one.** Finished foreign drones may not be imported into India, so these are not what they cost there.", "",
            "## Not included", "", "Type certificate, moulds and other tooling, development, failed parts, profit, warranty, training and software. In late 2026 India's aviation regulator had stopped registering drones without a type certificate, so that one cannot be skipped."]
    return "\n".join(out) + "\n"


def main():
    self_test()
    if "--self-test" in sys.argv:
        return
    one, ten = [aircraft(i) for i in range(3)], [aircraft(i, True) for i in range(3)]
    extra = [sum(landed(C["bought"]["Main battery"], i)) + sum(sum(landed({"count": 1, "currency": "USD", "price": C["to_operate"][k]}, i)) for k in ("Charger", "Transport case")) for i in range(3)]
    rep = {"one": one, "ten": ten, "lidar": [lidar(i) for i in range(3)], "to_operate": extra, "gst_in": rate("gst_in", 1) * (total(one[1]) - sum(one[1][k][1] for k in ("Laminating", "Assembly and wiring", "Testing and first flights"))), "gst_in_lidar": rate("gst_in", 1) * lidar(1),
           "rivals": {k: [x * (rate("USD", 1) if v["currency"] == "USD" else 1) for x in v["price"]] for k, v in C["rivals"].items()}}
    rounded = lambda x: {k: rounded(v) for k, v in x.items()} if isinstance(x, dict) else [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(x) if isinstance(x, float) else x  # noqa: E731
    named = {**rep, **{k: dict(zip(CASES, rep[k])) for k in ("one", "ten", "lidar", "to_operate")}}
    (HERE / "results/cost.json").write_text(json.dumps(rounded(named), indent=1, ensure_ascii=False) + "\n")
    (HERE / "results/cost.md").write_text(page(rep))
    print(page(rep))


if __name__ == "__main__":
    main()
