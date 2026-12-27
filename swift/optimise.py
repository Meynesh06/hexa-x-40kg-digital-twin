"""Search for the longest survey line within 13.5 kg: battery, motors, span and swivel angles.

    .venv/bin/python swift/optimise.py              test, search, and write swift/results/optimise.{json,md}
    .venv/bin/python swift/optimise.py --self-test  hand answers only

Starts from sleek/'s drawn weight. Front motors swivel, rear ones are fixed at a small lean. The two pairs always share the lifting equally,
so that nothing tips the aircraft. Rotors, batteries and survey pattern are compact/sizing.py's.
"""
import importlib.util
import itertools
import json
import math
import sys
from pathlib import Path

from scipy.optimize import brentq

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("compact_sizing", HERE.parent / "compact/sizing.py")
one = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(one)
G, HOT, THIN, given, limit, FITTED = one.G, one.HOT, one.THIN, one.given, one.limit, one.sr.FITTED
D = json.loads((HERE / "design.json").read_text())
SLEEK = json.loads((HERE.parent / "sleek/results/cad.json").read_text())
OLD = json.loads((HERE.parent / "compact/drawing.json").read_text())["design"]
WING = one.sr.fly(OLD)["wing_area_m2"]
SPEED, KEPT = OLD["cruise_m_s"], 0.95
SPREAD = SLEEK["mass"]["worst_case_kg"] - SLEEK["mass"]["total_kg"]        # what tolerances may add to a drawn weight
TOP, GOAL = D["targets"]["takeoff_mass_max_kg"]["value"], D["targets"]["survey_line_goal_km"]["value"]


def value(group, name, case="expected"):
    a = D[group][name]
    return a["value"] if case == "expected" or "range" not in a else a["range"][0 if case == "cautious" else 1]


def pairs(rotor, kg, area, span, front, rear, speed=SPEED, efficiency=None):
    """Level flight with the front pair at one lean and the rear pair at another. (electrical W, drag N, front turns/s, rear turns/s, share of weight on the rotors) or None."""
    efficiency = efficiency or given("span_efficiency")
    q, weight = 0.5 * HOT * speed ** 2, kg * G
    a, b = math.radians(front), math.radians(rear)

    def pull_short(up):                                    # up: what each pair lifts
        lift = weight - 2 * up
        return up * (math.tan(a) + math.tan(b)) - q * area - lift ** 2 / (math.pi * q * efficiency * span ** 2)
    if math.tan(a) + math.tan(b) <= 0 or pull_short(weight / 2) < 0:
        return None
    up = brentq(pull_short, 0, weight / 2)
    out = []
    for lean in (a, b):
        try:
            r = rotor.working(up / math.cos(lean) / 2, speed * math.sin(lean), speed * math.cos(lean), HOT)
        except ValueError:                                 # asks for less thrust than the model reaches
            return None
        if not r:
            return None
        out.append(r)
    return 2 * (out[0][2] + out[1][2]), up * (math.tan(a) + math.tan(b)), out[0][1] / rotor.radius / 2 / math.pi, out[1][1] / rotor.radius / 2 / math.pi, 2 * up / weight


def survey(rotor, kg, battery, watts, payload_w=None):
    """(km, minutes, hover W, cruise W, hover A)"""
    pack, loss = one.D["batteries"][battery], 1 + given("electrical_loss_pct") / 100
    extra = given("avionics_power_w") + (limit("payload_power_w") if payload_w is None else payload_w)
    tilt = math.radians(value("swivel", "rear_lean_deg") / 2)
    hover = rotor.working(kg * G / 4 / KEPT / math.cos(tilt), 0, 0, HOT)
    if not hover:
        return None
    up, on = 4 * hover[2] * loss + extra, watts * loss + extra
    minutes = 60 * (given("usable_energy_fraction") * pack["energy_wh"] - up * given("vertical_flight_min") / 60) / on
    return one.survey_km(minutes, SPEED), minutes, up, on, up / (pack["cells"] * given("end_of_flight_cell_v"))


def aircraft(d, case="expected", wing=None):
    """d: rotor, battery, span, front, rear."""
    rotor, was = FITTED[d["rotor"]], FITTED[OLD["rotor"]]
    pack, old = one.D["batteries"][d["battery"]], one.D["batteries"][OLD["battery"]]
    g = SLEEK["mass"]["groups_kg"]
    fixed = SLEEK["mass"]["total_kg"] - g["landing legs"] - g["not drawn: leg locks and springs"] - g["motor mounts"] + sum(value("weights", k, case) for k in ("skids", "front_swivels", "rear_mounts", "motor_covers"))
    fixed += pack["mass_kg"] - old["mass_kg"] + 4 * sum(getattr(rotor, k) - getattr(was, k) for k in ("motor_kg", "controller_kg", "propeller_kg"))
    spread = SLEEK["mass"]["worst_case_kg"] - SLEEK["mass"]["total_kg"] if case == "cautious" else 0
    area, most = wing or WING, given("max_lift_coefficient", "expected")
    for _ in range(100):
        spar = one.spar_tube(fixed + 1, d["span"], area / d["span"])
        kg = fixed + value("weights", "wing_kg_m2", case) * (area - WING) + (spar[3] - one.spar_tube(SLEEK["mass"]["total_kg"], OLD["span_m"], WING / OLD["span_m"])[3]) + spread
        new = wing or max(WING, 2 * kg * G / (HOT * D["search"]["stall_m_s"] ** 2 * most))
        if abs(new - area) < 1e-9:
            break
        area = new
    drag = 1e-4 * (sum(value("drag_cm2", k, case) for k in ("sleek", "legs_swapped", "motors_covered", "swivels", "rear_posts")) + 1.1 * 1e4 * 0.012 * (area - WING))
    level = pairs(rotor, kg, drag, d["span"], d["front"], d["rear"])
    out = level and survey(rotor, kg, d["battery"], level[0])
    if not out:
        return None
    return {**d, "kg": kg, "wing_m2": area, "drag_cm2": 1e4 * drag, "km": out[0], "min": out[1], "hover_w": out[2], "cruise_w": out[3], "amps": out[4], "drag_n": level[1], "turns": level[2:4], "carried_by_rotors": level[4],
            "reserve": 4 * rotor.most_thrust(THIN) * KEPT / (kg * G), "stall_m_s": math.sqrt(2 * kg * G / (HOT * area * most)), "spar_mpa": spar[2], "km_40_w_sensor": survey(rotor, kg, d["battery"], level[0], 40)[0]}


def breaks(r):
    return [n for n, bad in (("weight", r["kg"] + SPREAD > TOP), ("lift reserve", r["reserve"] < limit("lift_reserve_min")), ("stall speed", r["stall_m_s"] > limit("stall_speed_max_m_s") + 1e-6),
                             ("battery current", r["amps"] > one.D["batteries"][r["battery"]]["constant_current_a"]), ("spar strength", r["spar_mpa"] > given("spar_strength_mpa"))) if bad]


def search():
    s, found = D["search"], []
    for rotor, battery, span in itertools.product(FITTED, [k for k, v in one.D["batteries"].items() if isinstance(v, dict)], s["span_m"]):
        tries = [aircraft({"rotor": rotor, "battery": battery, "span": span, "front": f, "rear": value("swivel", "rear_lean_deg")}) for f in s["front_deg"]]
        tries = [t for t in tries if t]
        if tries:
            found.append(max(tries, key=lambda r: r["km"]))
    return found


def miss(r):
    """How far a design is outside its limits, added up as shares of them."""
    pack = one.D["batteries"][r["battery"]]
    over = ((r["kg"] + SPREAD) / TOP, limit("lift_reserve_min") / r["reserve"], r["stall_m_s"] / limit("stall_speed_max_m_s"), r["amps"] / pack["constant_current_a"], r["spar_mpa"] / given("spar_strength_mpa"))
    return sum(max(0, x - 1) for x in over)


def self_test():
    r = FITTED[OLD["rotor"]]
    # With both pairs at 20 degrees this must agree with compact/'s own solution for four alike.
    a = pairs(r, 11.3, 0.05, 2.4, 20, 20)
    b = one.sr.cruise(r, 4, 11.3, SPEED, 20, 2.4, WING, 0.05 / WING, HOT)
    assert math.isclose(a[0], b["electrical_w"], rel_tol=1e-3), (a[0], b["electrical_w"])
    # The forward pull equals the drag: by hand at q = 175.1 Pa, 0.05 m2 is 8.76 N, and lift adds the rest.
    lift = 11.3 * G * (1 - a[4])
    assert math.isclose(a[1], 8.756 + lift ** 2 / (math.pi * 175.12 * 0.8 * 5.76), rel_tol=2e-3), a[1]
    old = survey(r, 11.3, OLD["battery"], a[0])
    assert math.isclose(old[3], 1.1 * a[0] + 130)
    print("self-test passed")


def main():
    self_test()
    if "--self-test" in sys.argv:
        return
    found = search()
    good = [r for r in found if not breaks(r)]
    near = [r for r in found if miss(r) <= 0.01]            # within 1%: for the drawing to trim, or to report
    best = max(near, key=lambda r: r["km"])
    keep = {k: best[k] for k in ("rotor", "battery", "span", "front", "rear")}
    worst = aircraft(keep, "cautious", best["wing_m2"])
    angles = [[(aircraft({**keep, "front": f, "rear": b}) or {"km": 0})["km"] for f in D["search"]["front_deg"]] for b in D["search"]["rear_deg"]]
    packs = [max((r for r in found if r["battery"] == b and r["rotor"] == best["rotor"]), key=lambda r: r["km"], default=None) for b in sorted({r["battery"] for r in found})]
    spans = [max((r for r in found if r["span"] == b and r["rotor"] == best["rotor"] and r["battery"] == best["battery"]), key=lambda r: r["km"]) for b in D["search"]["span_m"]]
    rep = {"tried": len(found), "passing": len(good), "best": best, "cautious": worst, "angles": {"front_deg": D["search"]["front_deg"], "rear_deg": D["search"]["rear_deg"], "km": angles}, "batteries": packs, "spans": spans, "runners_up": sorted(near, key=lambda r: -r["km"])[1:6]}
    name = lambda b: one.D["batteries"][b]["name"]  # noqa: E731
    out = ["# Search for twice the range", "", "Generated by `swift/optimise.py`; do not edit. An estimate from `sleek/`'s drawing. The drawing and the airflow test come after it.", "",
           f"Best within 1% of every limit: {name(best['battery'])}, {FITTED[best['rotor']].name}, a {best['span']:g} m wing of {best['wing_m2']:.2f} m2, front motors swivelled {best['front']:g} degrees forward, rear ones fixed at {best['rear']:g}.", "",
           "| | Expected | Every guess at its worst | Needed |", "|---|---:|---:|---:|"]
    for what, k, f, lim in (("Weight, kg", "kg", ".2f", f"at most {TOP:g} at worst"), ("Survey line, km", "km", ".0f", f"goal {GOAL:g}"), ("The same if the sensor takes 40 W, as the chosen LiDAR does", "km_40_w_sensor", ".0f", ""), ("Power in cruise, W", "cruise_w", ".0f", ""), ("Power in hover, W", "hover_w", ".0f", ""),
                            ("Drag area, cm2", "drag_cm2", ".0f", ""), ("Thrust over weight at 2000 m", "reserve", ".2f", f"at least {limit('lift_reserve_min'):g}"), ("Stall speed, m/s", "stall_m_s", ".1f", f"at most {limit('stall_speed_max_m_s'):g}")):
        out.append(f"| {what} | {best[k]:{f}} | {worst[k]:{f}} | {lim} |")
    out += ["", "## Swivel angles, survey line in km", "", "| Rear motors, degrees | " + " | ".join(f"front {f}" for f in D["search"]["front_deg"]) + " |", "|---|" + "---:|" * len(D["search"]["front_deg"])]
    out += [f"| {b} | " + " | ".join(f"{x:.0f}" if x else "cannot" for x in row) + " |" for b, row in zip(D["search"]["rear_deg"], angles)]
    out += ["", "The range hardly depends on the angles near the best: swivelling saves almost nothing in cruise. It lets the drone hover and land level, on skids.", "", "## Batteries, with these motors", "", "| Battery | Weight, kg | Survey line, km | Limits broken |", "|---|---:|---:|---|"]
    out += [f"| {name(r['battery'])} | {r['kg']:.2f} | {r['km']:.0f} | {', '.join(breaks(r)) or 'none'} |" for r in sorted((p for p in packs if p), key=lambda r: r["km"])]
    out += ["", "## Span", "", "| Span, m | Weight, kg | Survey line, km | Limits broken |", "|---|---:|---:|---|"] + [f"| {r['span']:g} | {r['kg']:.2f} | {r['km']:.0f} | {', '.join(breaks(r)) or 'none'} |" for r in spans]
    out += ["", f"{len(found)} combinations; {len(good)} keep every limit as expected, {len(near)} miss by 1% at most. The best one misses: {', '.join(breaks(best)) or 'none'}. To keep 1.5 times its weight in lift it may weigh at most {4 * FITTED[best['rotor']].most_thrust(THIN) * KEPT / limit('lift_reserve_min') / G:.2f} kg.", "", f"Weight is judged with the {SPREAD:.2f} kg that the drawing's tolerances may add."]
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/optimise.json").write_text(json.dumps(rep, indent=1, default=float) + "\n")
    (HERE / "results/optimise.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
