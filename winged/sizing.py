"""Size the winged drone: weight, lift, drag, spar, motor loss, battery current and survey distance.

    .venv/bin/python winged/sizing.py              try every combination and write winged/results/
    .venv/bin/python winged/sizing.py --self-test  hand answers and real aircraft first

A first sizing with simple formulas, for choosing dimensions and parts. SI units unless the name says otherwise.
"""
import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "model"))
import rev5  # noqa: E402  (air density, shared with the six-rotor design)

G = rev5.G_M_S2
R, D = (json.loads((HERE / f"{n}.json").read_text()) for n in ("requirements", "design"))
CASES = ("cautious", "expected", "optimistic")
CHOICES = ("span_m", "stall_m_s", "cruise_m_s", "motor", "layout", "battery", "battery_count")


def limit(name):
    return R[name]["value"]


ONLY = None  # the one assumption that takes its cautious or optimistic value; None lets all of them do so


def given(name, case="expected"):
    entry = D["assumptions"][name]
    if ONLY and name != ONLY:
        case = "expected"
    return entry["value"] if case == "expected" or "range" not in entry else entry["range"][case == "optimistic"]


HOT = rev5.density_kg_m3(*rev5.hover_air(R))
THIN = rev5.density_kg_m3(limit("altitude_max_m"), limit("temperature_at_altitude_max_c"))


# ---------------------------------------------------------------- formulas

def wing_area(mass_kg, stall, lift_coefficient, density):
    return 2 * mass_kg * G / (density * stall ** 2 * lift_coefficient)


def drag_n(mass_kg, speed, span, area, parasitic, density):
    q = 0.5 * density * speed ** 2
    cl = mass_kg * G / (q * area)
    return q * area * (parasitic + cl ** 2 / (math.pi * given("span_efficiency") * span ** 2 / area))


def spar_kg(mass_kg, wing_kg, span, area, strength_mpa):
    """Two carbon caps sized for the bending moment at the middle, thinning out to the tips."""
    # Elliptical lift: each half acts at 4 / (3 pi) of the half span. The wing's own weight relieves it.
    lift = given("load_factor") * limit("strength_safety_factor") * (mass_kg - wing_kg) * G
    moment = lift / 2 * 4 / (3 * math.pi) * span / 2
    depth = 0.8 * given("wing_thickness") * area / span
    cap_m2 = moment / (strength_mpa * 1e6 * depth)
    return 2 * cap_m2 * 0.5 * span * given("spar_density_kg_m3") * given("spar_extra")


def positions(layout, motor, chord):
    """(x, y) of every lift motor, m, forward and left of the balance point. Opposite motors follow each other."""
    gap, radius = given("propeller_gap_m"), motor["propeller_m"] / 2
    y = given("body_width_m") / 2 + gap + radius
    x = (1 - given("balance_point")) * chord + gap + radius      # clear of the back edge; the front has more room
    apart = given("propeller_spacing") * motor["propeller_m"]
    if layout["extra"] == "middle":
        x = max(x, apart)
    corners = [(x, y), (-x, -y), (x, -y), (-x, y)]
    if layout["extra"] == "middle":
        return corners + [(0, y), (0, -y)]
    if layout["extra"] == "nose_and_tail":
        end = x + math.sqrt(max(0, apart ** 2 - y ** 2))
        return corners + [(end, 0), (-end, 0)]
    return corners * 2 if layout["stacked"] else corners


def covered(width, diameter):
    """Share of a propeller's circle that lies over a strip through its middle."""
    r, h = diameter / 2, min(width, diameter) / 2
    return 2 * (h * math.sqrt(r * r - h * h) + r * r * math.asin(h / r)) / (math.pi * r * r)


def lift_kept(layout, motor, chord, case):
    """Share of each motor's thrust left after the drag of whatever its downwash hits. Same order as positions()."""
    d, wake = motor["propeller_m"], given("wake_speed", case)

    def kept(width, drag):       # drag / thrust = Cd x covered share x (wake speed / inflow)^2 / 4, from momentum theory
        return 1 - drag * covered(width, d) * wake ** 2 / 4
    boom = kept(given("boom_diameter_m"), given("round_drag", case))
    corners = [boom] * 4
    if layout["extra"] == "middle":
        return corners + [kept(chord, given("flat_drag"))] * 2
    if layout["extra"] == "nose_and_tail":
        return corners + [kept(given("backbone_diameter_m"), given("round_drag", case))] * 2
    return corners * 2 if layout["stacked"] else corners


def balanced_pairs(kept):
    """Lift of each opposite pair at full thrust, in units of one motor. Both sides must lift alike to stay level."""
    return [2 * min(kept[i], kept[i + 1]) for i in range(0, len(kept), 2)]


def boom_m(motor, layout, chord):
    """Length of a boom, with room for a motor mount at each end."""
    return 2 * positions(layout, motor, chord)[0][0] + 2 * given("boom_end_m")


def lift_power_w(motor, layout, chord, mass_kg, case, density=None):
    """Electrical power of all lift motors holding the aircraft still. None beyond the maker's table."""
    density = density or HOT
    kept = lift_kept(layout, motor, chord, case)
    ratio = density / rev5.density_kg_m3(0, motor["bench_temperature_c"])
    grams = 1000 * mass_kg / sum(kept) / ratio       # every motor alike
    rows = motor["rows"]
    if grams > rows[-1][0]:
        return None
    power = np.interp(grams, [r[0] for r in rows], [r[1] for r in rows]) if grams >= rows[0][0] else rows[0][1] * (grams / rows[0][0]) ** 1.5
    factor = given("stacked_power_factor", case) if layout["stacked"] else 1
    return float(len(kept) * power * ratio * factor * (1 + given("electrical_loss_pct") / 100))


def lift_margin(motor, layout, chord, mass_kg, case):
    """Lift over weight in thin air with the worst motor lost and the one opposite it stopped."""
    ratio = THIN / rev5.density_kg_m3(0, motor["bench_temperature_c"])
    factor = given("stacked_power_factor", case) ** (-2 / 3) if layout["stacked"] else 1
    pairs = balanced_pairs(lift_kept(layout, motor, chord, case))
    return (sum(pairs) - max(pairs)) * motor["rows"][-1][0] / 1000 * ratio * factor / mass_kg


def tail(layout, motor, chord, span, area):
    """Arm of the tail behind the balance point, m, then the areas of the tailplane and the fin, m2. The tail stands clear of the last propeller."""
    last = max(x for x, _ in positions(layout, motor, chord))
    arm = last + motor["propeller_m"] / 2 + given("propeller_gap_m") + 0.1
    return arm, given("tail_volume") * area * chord / arm, given("fin_volume") * area * span / arm


def joints(length):
    """Joints needed so that no piece is longer than the limit."""
    return max(0, math.ceil(length / limit("longest_carried_piece_m") - 1e-9) - 1)


def frame_kg(mass_kg, span, area, case, tail_m2, boom=0.0, backbone=0.0):
    skins = given("skin_kg_m2", case) * (area + tail_m2)
    wing = given("skin_kg_m2", case) * area
    return {"wing and tail skins": skins, "spar": spar_kg(mass_kg, wing, span, area, given("spar_strength_mpa", case)),
            "wing, boom and fuselage joints": given("wing_joint_kg") * (joints(span) + 2 * joints(boom) + joints(backbone)), "fuselage, booms and gear": given("body_fraction", case) * mass_kg}


# ---------------------------------------------------------------- one design

def evaluate(choice, case="expected", area=None):
    """choice: the names in CHOICES. area fixes the wing instead of the stall speed."""
    motor, layout, pack = D["lift_motors"][choice["motor"]], D["lift_layouts"][choice["layout"]], D["batteries"][choice["battery"]]
    count, span, speed = choice["battery_count"], choice["span_m"], choice["cruise_m_s"]
    bought = {"payload": limit("payload_mass_kg"), "batteries": count * (pack["mass_kg"] + pack["mass_tolerance_kg"]),
              "lift motors, controllers, propellers": len(positions(layout, motor, 0.4)) * (motor["motor_kg"] + motor["controller_kg"] + motor["propeller_kg"]),
              "cruise motor, controller, propeller": given("cruise_unit_kg", case), "equipment": given("equipment_kg", case)}
    mass, wing = 20.0, area
    for _ in range(100):
        wing = area or wing_area(mass, choice["stall_m_s"], given("max_lift_coefficient", case), HOT)
        arm, tailplane, fin = tail(layout, motor, wing / span, span, wing)
        nose = max(x for x, _ in positions(layout, motor, wing / span))
        frame = frame_kg(mass, span, wing, case, tailplane + fin, boom_m(motor, layout, wing / span), nose + arm + 0.2)
        new = sum(bought.values()) + sum(frame.values())
        if new > 60:
            return None
        if abs(new - mass) < 1e-6:
            break
        mass = new
    lift_w = lift_power_w(motor, layout, wing / span, mass, case)
    if lift_w is None:
        return None
    extra_w = given("avionics_power_w") + limit("payload_power_w")
    sensor = 0.5 * HOT * given("hanging_sensor_drag_area_m2", case) * speed ** 2
    drag = drag_n(mass, speed, span, wing, given("parasitic_drag_coefficient", case), HOT)
    cruise_w = (drag + sensor) * speed / given("cruise_efficiency", case) + extra_w
    usable = given("usable_energy_fraction") * count * pack["energy_wh"]
    minutes = 60 * (usable - (lift_w + extra_w) * given("vertical_flight_min", case) / 60) / cruise_w
    turn = 2 * math.pi * speed / (G * math.tan(math.radians(given("bank_deg"))))   # one full circle
    line = given("line_length_km")
    km = max(0, 60 * (minutes - given("climb_and_transit_min"))) / (1000 * line / speed + turn) * line
    volts = pack["cells"] * given("end_of_flight_cell_v")
    stall = math.sqrt(2 * mass * G / (HOT * wing * given("max_lift_coefficient", case)))
    out = {**choice, "takeoff_kg": mass, "wing_area_m2": wing, "aspect_ratio": span ** 2 / wing, "stall_now_m_s": stall, "survey_km": km, "flight_min": minutes,
           "lift_w": lift_w, "cruise_w": cruise_w, "glide_ratio": mass * G / drag, "tail_arm_m": arm, "tailplane_m2": tailplane, "fin_m2": fin, "backbone_m": nose + arm + 0.2, "boom_m": boom_m(motor, layout, wing / span), "motors_at_m": [list(p) for p in positions(layout, motor, wing / span)],
           "lift_kept": lift_kept(layout, motor, wing / span, case), "lift_after_motor_loss": lift_margin(motor, layout, wing / span, mass, case),
           "vertical_a_per_pack": (lift_w + extra_w) / volts / count, "vertical_a_after_loss": (lift_w + extra_w) / volts / (count - 1),
           "cruise_a_after_loss": cruise_w / volts / (count - 1), "pack_constant_a": pack["constant_current_a"], "weights_kg": {**bought, **frame}}
    out["rejected"] = [why for why, bad in [
        ("too heavy", mass > limit("takeoff_mass_max_kg")), ("too short a survey", km < limit("survey_line_min_km")),
        ("falls after a motor loss", out["lift_after_motor_loss"] < limit("lift_after_motor_loss_min")),
        ("stalls too fast", stall > limit("stall_speed_max_m_s") + 1e-6),
        ("battery overloaded in vertical flight", out["vertical_a_per_pack"] > pack["constant_current_a"]),
        ("cannot land after losing a battery", limit("survive_losing_a_battery") and out["vertical_a_after_loss"] > pack["constant_current_a"])] if bad]
    return out


def search():
    s = D["search"]
    options = itertools.product(s["span_m"], s["stall_m_s"], s["cruise_m_s"], D["lift_motors"], [k for k in D["lift_layouts"] if k != "_about"], D["batteries"], s["battery_count"])
    return [r for r in (evaluate(dict(zip(CHOICES, o))) for o in options) if r]


def shortfall(r):
    """How far a design is outside the limits, added up as fractions. 0 when it passes."""
    over = [r["takeoff_kg"] / limit("takeoff_mass_max_kg"), limit("survey_line_min_km") / max(r["survey_km"], 1e-9),
            limit("lift_after_motor_loss_min") / r["lift_after_motor_loss"], r["stall_now_m_s"] / limit("stall_speed_max_m_s"),
            r["vertical_a_after_loss"] / r["pack_constant_a"]]
    return sum(max(0, x - 1) for x in over)


def with_same_aircraft(design, case):
    """The same wing and parts, judged with other inputs."""
    return evaluate({k: design[k] for k in CHOICES}, case, design["wing_area_m2"])


def sensitivity(design):
    """The chosen aircraft with one assumption at a time at its cautious value."""
    global ONLY
    rows = []
    for name, entry in D["assumptions"].items():
        if "range" in entry:
            ONLY = name
            rows.append((name, entry["value"], entry["range"][0], with_same_aircraft(design, "cautious") or {**design, "rejected": ["no answer"]}))
    ONLY = None
    return sorted(rows, key=lambda r: (-len(r[3]["rejected"]), r[3]["survey_km"]))


# ---------------------------------------------------------------- tests

def real_aircraft():
    rows = []
    for a in D["real_aircraft"].values():
        area = a.get("area_m2") or wing_area(a["mass_kg"], a["stall_m_s"], given("max_lift_coefficient"), 1.225)
        drag = drag_n(a["mass_kg"], a["speed_m_s"], a["span_m"], area, given("parasitic_drag_coefficient"), 1.225)
        watts = drag * a["speed_m_s"] / given("cruise_efficiency") + 20     # a small autopilot and radio
        rows.append((f"{a['name']}, flight minutes", 60 * a["energy_wh"] / watts, a["time_min"], 0.75, 1.05))
        if "frame_kg" in a:
            rows.append((f"{a['name']}, frame kg", sum(frame_kg(a["mass_kg"], a["span_m"], area, "expected", 0.2 * area, 0, a["span_m"] / 2).values()), a["frame_kg"], 0.75, 1.3))
    return rows


def self_test():
    assert math.isclose(wing_area(1 / G, 1, 2, 1), 1)
    # Weight 100 N at q = 50 Pa on 2 m2: lift coefficient 1, aspect ratio 8 / 2 = 4... drag = 100 (0.05 + 1 / (0.8 pi 4))
    assert math.isclose(drag_n(100 / G, 10, math.sqrt(8), 2, 0.05, 1), 100 * (0.05 + 1 / (math.pi * 0.8 * 4)))
    # Motor loss, against a general solver that knows nothing of pairs: most lift with no roll or pitch.
    from scipy.optimize import linprog
    m = D["lift_motors"]["v605"]
    for name, layout in D["lift_layouts"].items():
        if name == "_about":
            continue
        at, kept = np.array(positions(layout, m, 0.4)), np.array(lift_kept(layout, m, 0.4, "expected"))
        worst = min(-linprog(-kept, A_eq=at.T * kept, b_eq=[0, 0], bounds=[(0, 0 if i == lost else 1) for i in range(len(at))]).fun for lost in range(len(at)))
        pairs = balanced_pairs(kept)
        assert sum(pairs) - max(pairs) <= worst + 1e-9 and math.isclose(sum(pairs) - max(pairs), worst, rel_tol=0.03), (name, pairs, worst)
        near = min(math.dist(p, q) for i, p in enumerate(at) for q in at[i + 1:] if math.dist(p, q) > 0)
        assert near >= given("propeller_spacing") * m["propeller_m"] - 1e-9, name
    assert covered(1, 1) == 1 and math.isclose(covered(0.5, 1), 0.609, rel_tol=0.001)
    # Half the thrust is lost when a flat plate of drag coefficient 2 covers everything at the inflow speed.
    assert math.isclose(2 * covered(1, 1) * 1 / 4, 0.5)
    four = D["lift_layouts"]["four"]
    sea, share = rev5.density_kg_m3(0, m["bench_temperature_c"]), sum(lift_kept(four, m, 0.4, "expected"))
    assert math.isclose(lift_power_w(m, four, 0.4, share * m["rows"][3][0] / 1000, "expected", sea), 4 * m["rows"][3][1] * 1.1)
    assert joints(0) == joints(1.0) == 0 and joints(1.6) == 1 and joints(3.0) == 1 and joints(3.1) == 2
    # By hand: 5.7 x 18 kg = 1006 N on a 4 m wing gives 427 N m at the middle; 38.4 mm deep at 400 MPa needs 27.8 mm2 a cap, 0.267 kg.
    assert math.isclose(spar_kg(20, 2, 4, 1.6, 400), 0.267, rel_tol=0.01)
    bad = 0
    for what, ours, published, low, high in real_aircraft():
        ok = low <= ours / published <= high
        bad += not ok
        print(f"{'pass' if ok else 'FAIL'}  {what}: {ours:.1f} against {published:g}, ratio {ours / published:.2f} ({low:g} to {high:g})")
    if bad:
        sys.exit(f"self-test failed: {bad} real aircraft outside their band, nothing written")
    print("self-test passed")


# ---------------------------------------------------------------- output

LAYOUTS = {"four": "four motors", "three_in_a_row": "six, two of them over the wing", "nose_and_tail": "six, with nose and tail motors", "eight_stacked": "eight in stacked pairs"}


def main():
    self_test()
    found = search()
    passing = [r for r in found if not r["rejected"]]
    print(f"\n{len(found)} designs, {len(passing)} pass with expected inputs")
    reasons = {}
    for r in found:
        for why in r["rejected"]:
            reasons[why] = reasons.get(why, 0) + 1
    # The design that survives the most single wrong guesses, then the one that flies furthest with every guess cautious.
    def strength(r):
        cautious = with_same_aircraft(r, "cautious")
        return sum(not x["rejected"] for *_, x in sensitivity(r)), cautious["survey_km"] if cautious else 0
    best = max(passing, key=strength) if passing else min(found, key=shortfall)
    longest = max(passing, key=lambda r: r["survey_km"], default=None)
    report = {"tests": [{"what": w, "ours": round(a, 2), "published": b} for w, a, b, _, _ in real_aircraft()], "designs": len(found), "passing": len(passing),
              "rejections": reasons, "chosen": {c: with_same_aircraft(best, c) for c in CASES}, "longest": longest}
    out = HERE / "results"
    out.mkdir(exist_ok=True)

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, list) else round(x, 3) if isinstance(x, float) else x
    (out / "sizing.json").write_text(json.dumps(rounded(report), indent=1) + "\n")
    page = markdown(report, passing)
    (out / "sizing.md").write_text(page)
    chart(found, passing, best, out / "sizing.svg")
    print("\n" + page)


def markdown(report, passing):
    out = ["# First sizing of the winged drone", "", "Generated by `winged/sizing.py`; do not edit. A first sizing with simple formulas: nothing here is drawn, stress-tested or flown.", "",
           f"{report['designs']} combinations tried, {report['passing']} meet every limit with the expected inputs. Reasons for rejection (a design can have several): "
           + ", ".join(f"{k} {v}" for k, v in sorted(report["rejections"].items(), key=lambda x: -x[1])) + "."]
    r = report["chosen"]
    e = r["expected"]
    why = ("## Chosen design", "Chosen because it survives the most single wrong guesses.") if report["passing"] else (
        "## Closest design", f"**No design passes.** This one comes closest, and breaks: {', '.join(e['rejected'])}.")
    out += ["", why[0], "", f"{why[1]} {D['lift_motors'][e['motor']]['name']}, {LAYOUTS[e['layout']]}; "
            f"{e['battery_count']} batteries of {D['batteries'][e['battery']]['capacity_ah']:g} Ah, 12 cells; span {e['span_m']:g} m, wing {e['wing_area_m2']:.2f} m2, cruise {e['cruise_m_s']} m/s.", "",
            "| | Cautious | Expected | Optimistic | Limit |", "|---|---:|---:|---:|---:|"]

    def row(name, key, form, bound):
        out.append(f"| {name} | " + " | ".join(form.format(r[c][key]) if r[c] else "no answer" for c in CASES) + f" | {bound} |")
    row("Takeoff weight, kg", "takeoff_kg", "{:.1f}", f"at most {limit('takeoff_mass_max_kg'):g}")
    row("Survey line per flight, km", "survey_km", "{:.0f}", f"at least {limit('survey_line_min_km'):g}")
    row("Flight time, minutes", "flight_min", "{:.0f}", "")
    row("Stall speed, m/s", "stall_now_m_s", "{:.1f}", f"at most {limit('stall_speed_max_m_s'):g}")
    row("Backbone tube, m", "backbone_m", "{:.2f}", "in pieces up to 1.5")
    row("Boom length, m", "boom_m", "{:.2f}", f"in two pieces if over {limit('longest_carried_piece_m'):g}")
    out.append("| Thrust kept by the lift motors, % | " + " | ".join("no answer" if not r[c] else ", ".join(f"{100 * k:.0f}" for k in dict.fromkeys(round(k, 3) for k in r[c]["lift_kept"])) for c in CASES) + " | |")
    row("Lift after losing a motor, over weight", "lift_after_motor_loss", "{:.2f}", f"at least {limit('lift_after_motor_loss_min'):g}")
    pack = e["pack_constant_a"]
    row("Current per battery, vertical flight, A", "vertical_a_per_pack", "{:.0f}", f"at most {pack:g}")
    row("Same after losing one battery, A", "vertical_a_after_loss", "{:.0f}", f"at most {pack:g}")
    row("Current per battery in cruise after losing one, A", "cruise_a_after_loss", "{:.0f}", f"at most {pack:g}")
    row("Power in vertical flight, W", "lift_w", "{:.0f}", "")
    row("Power in cruise, W", "cruise_w", "{:.0f}", "")
    for c in CASES:
        out += ["", f"{c.capitalize()} inputs: " + ("no answer." if not r[c] else "meets every limit." if not r[c]["rejected"] else "**fails**: " + ", ".join(r[c]["rejected"]) + ".")]
    out += ["", "## Expected weights", "", "| Item | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in e["weights_kg"].items()] + [f"| **Total** | **{e['takeoff_kg']:.2f}** |"]
    out += ["", "## Which guesses matter most", "", "One input at a time at its cautious value, the rest as expected.", "",
            "| Input | Expected | Cautious | Takeoff kg | Survey km | Limits broken |", "|---|---:|---:|---:|---:|---|"]
    out += [f"| {n.replace('_', ' ')} | {a:g} | {b:g} | {x['takeoff_kg']:.1f} | {x['survey_km']:.0f} | {', '.join(x['rejected']) or 'none'} |" for n, a, b, x in sensitivity(e)]
    out += ["", "## Other layouts, best passing design of each", "", "| Lift motors | Takeoff kg | Span m | Batteries | Survey km |", "|---|---:|---:|---|---:|"]
    for layout, name in LAYOUTS.items():
        best = max((p for p in passing if p["layout"] == layout), key=lambda p: p["survey_km"], default=None)
        out.append(f"| {name} | {best['takeoff_kg']:.1f} | {best['span_m']:g} | {best['battery_count']} x {D['batteries'][best['battery']]['capacity_ah']:g} Ah | {best['survey_km']:.0f} |" if best else f"| {name} | none passes | | | |")
    out += ["", "## Not covered", "", "Gusts, flutter, control, balance, the change between vertical and winged flight, the hanging sensor behind the cruise propeller, heat, wind, landing loads and stress. "
            "Many weights and drag figures are assumptions, marked in `design.json`.", "", "## Reproducing real aircraft", "", "| Test | Ours | Published |", "|---|---:|---:|"]
    out += [f"| {x['what']} | {x['ours']:.1f} | {x['published']:g} |" for x in report["tests"]]
    return "\n".join(out) + "\n"


def chart(found, passing, best, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"svg.hashsalt": "winged", "font.size": 11})
    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.scatter([r["takeoff_kg"] for r in found if r["rejected"]], [r["survey_km"] for r in found if r["rejected"]], s=8, color="#d1d5db", label="fails a limit", rasterized=True)
    for layout, colour in (("nose_and_tail", "#2563eb"), ("three_in_a_row", "#7c3aed"), ("eight_stacked", "#ea580c"), ("four", "#16a34a")):
        rows = [r for r in passing if r["layout"] == layout]
        if rows:
            ax.scatter([r["takeoff_kg"] for r in rows], [r["survey_km"] for r in rows], s=14, color=colour, label=f"passes, {LAYOUTS[layout]}", rasterized=True)
    ax.plot(best["takeoff_kg"], best["survey_km"], "*", color="black", markersize=16, label="chosen" if passing else "closest")
    ax.axvline(limit("takeoff_mass_max_kg"), color="black", linestyle="--", linewidth=1)
    ax.axhline(limit("survey_line_min_km"), color="black", linestyle="--", linewidth=1)
    ax.set(xlabel="Takeoff weight, kg (expected inputs)", ylabel="Survey line per flight, km", title="Winged designs tried; dashed lines are the limits", xlim=(16, 34))
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, metadata={"Date": None}, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
    elif sys.argv[1:]:
        sys.exit(__doc__)
    else:
        main()
