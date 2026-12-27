"""Size the compact winged drone for fires, roads and mapping, and compare three layouts.

    .venv/bin/python compact/sizing.py              test, search, and write compact/results/
    .venv/bin/python compact/sizing.py --self-test  hand answers and real aircraft only

Layouts: a two-motor delta that stands on its tail, four rotors that both lift and cruise, and four lift motors with a cruise motor.
The formulas for wing, tail, spar and rotors are those of winged/, given this folder's limits and parts. Nothing in winged/ is changed.
"""
import itertools
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "winged"))
import shared_rotors as sr  # noqa: E402
import sizing as sz  # noqa: E402

G, HOT, THIN, SEA = sz.G, sz.HOT, sz.THIN, 1.225
R, D = (json.loads((HERE / f"{n}.json").read_text()) for n in ("requirements", "design"))
# winged/ worked out its air densities from its own limits when it was imported; they must be the same limits.
assert all(R[k]["value"] == sz.R[k]["value"] for k in ("hover_time_condition", "altitude_max_m", "temperature_at_altitude_max_c", "temperature_max_c"))

ROTORS = {k: v for k, v in D["rotors"].items() if k != "_about"}
D["lift_motors"] = {k: {"motor_kg": v["motor_kg"], "controller_kg": v["controller_kg"], "propeller_kg": v["propeller_kg"], "propeller_m": v["inches"] * 0.0254,
                        "bench_temperature_c": v["bench_c"], "rows": [[r[0], r[3]] for r in v["rows"]]} for k, v in ROTORS.items()}
# Two old rules that sizing.evaluate still asks for. The owner replaced them with gliding and the parachute, so their verdicts are ignored below.
sz.R = {**R, "lift_after_motor_loss_min": {"value": 1.1}, "survive_losing_a_battery": {"value": False}}
sz.D = D
sr.ROTORS = {k: (v["name"], v["inches"], v["motor_kg"], v["controller_kg"], v["propeller_kg"], v["bench_c"], v["rows"], v["source"]) for k, v in ROTORS.items()}
sr.FITTED = {k: sr.Rotor(k) for k in ROTORS}
sr.LIFT_RESERVE = R["lift_reserve_min"]["value"]
given, limit = sz.given, sz.limit


def spar_tube(mass_kg, span, chord):
    """As in winged/shared_rotors.py, but with walls from 1 mm, as sold for small aircraft; that one starts at 2 mm. (outside mm, inside mm, MPa with the safety factor, kg)"""
    lift = given("load_factor") * limit("strength_safety_factor") * mass_kg * G
    moment = lift / 2 * 4 / (3 * math.pi) * span / 2
    outside = math.floor(0.8 * given("wing_thickness") * chord * 1000)
    for wall in (1, 1.5, 2, 2.5, 3, 4):
        inside = outside - 2 * wall
        stress = moment * 1000 / (math.pi / 32 * (outside ** 4 - inside ** 4) / outside)
        if stress <= given("spar_strength_mpa"):
            break
    return outside, inside, stress, math.pi / 4 * (outside ** 2 - inside ** 2) * 1.53e-3 * span


sr.spar_tube = spar_tube
sz.spar_kg = lambda mass, wing_kg, span, area, strength: spar_tube(mass, span, area / span)[3]    # a real round tube, not thin caps


def three(name):
    """An assumption as shared_rotors.py wants it: value, cautious, optimistic, source."""
    a = D["assumptions"][name]
    return (a["value"], *a["range"], a["source"])


sr.CHOICES = {"parachute_kg": three("parachute_kg"), "backup_battery_kg": three("backup_battery_kg"), "parasitic_drag": three("shared_parasitic_drag"), "body_tilt_extra_kg": three("tilt_legs_kg")}
LAYOUTS = {"delta": ("Two-motor delta", 2), "shared": ("Four shared rotors", 4), "separate": ("Four lift motors and a cruise motor", 5)}


# ---------------------------------------------------------------- one design

def survey_km(minutes, speed):
    turn = 2 * math.pi * speed / (G * math.tan(math.radians(given("bank_deg"))))
    line = given("line_length_km")
    return max(0, 60 * (minutes - given("climb_and_transit_min"))) / (1000 * line / speed + turn) * line


def drag_n(mass, speed, span, area, parasitic, efficiency, density):
    q = 0.5 * density * speed ** 2
    cl = mass * G / (q * area)
    return q * area * (parasitic + cl ** 2 / (math.pi * efficiency * span ** 2 / area))


def delta(d, case, area=None):
    rotor, pack, n, span = sr.FITTED[d["rotor"]], D["batteries"][d["battery"]], d["battery_count"], d["span_m"]
    lift = given("delta_max_lift_coefficient", case)
    bought = {"payload": limit("payload_mass_kg"), "batteries": n * (pack["mass_kg"] + pack["mass_tolerance_kg"]), "motors, controllers, propellers": 2 * (rotor.motor_kg + rotor.controller_kg + rotor.propeller_kg),
              "equipment": given("equipment_kg", case), "parachute": given("parachute_kg", case), "backup battery": given("backup_battery_kg", case) if n == 1 else 0}
    mass = 10.0
    for _ in range(200):
        wing = area or sz.wing_area(mass, d["stall_m_s"], lift, HOT)
        frame = {"wing and fin skins": given("skin_kg_m2", case) * wing * (1 + given("delta_fin_share")), "spar": sr.spar_tube(mass, span, wing / span)[3],
                 "wing joints": given("wing_joint_kg") * sz.joints(span), "body, legs and fittings": given("body_fraction", case) * mass}
        new = sum(bought.values()) + sum(frame.values())
        if new > 40:
            return None
        if abs(new - mass) < 1e-6:
            break
        mass = new
    hover = rotor.working(mass * G / 2, 0, 0, HOT)
    drag = drag_n(mass, d["cruise_m_s"], span, wing, given("delta_parasitic_drag", case), given("delta_span_efficiency", case), HOT) + 0.5 * HOT * given("hanging_sensor_drag_area_m2", case) * d["cruise_m_s"] ** 2
    level = rotor.working(drag / 2, d["cruise_m_s"], 0, HOT)
    if not hover or not level:
        return None
    loss, extra = 1 + given("electrical_loss_pct") / 100, given("avionics_power_w") + limit("payload_power_w")
    hover_w, cruise_w = 2 * hover[2] * loss + extra, 2 * level[2] * loss + extra
    minutes = 60 * (given("usable_energy_fraction") * n * pack["energy_wh"] - hover_w * given("vertical_flight_min", case) / 60) / cruise_w
    return {"kg": mass, "wing_m2": wing, "min": minutes, "km": survey_km(minutes, d["cruise_m_s"]), "hover_w": hover_w, "cruise_w": cruise_w,
            "reserve": 2 * rotor.most_thrust(THIN) / (mass * G), "stall": math.sqrt(2 * mass * G / (HOT * wing * lift)), "weights": {**bought, **frame},
            "ground_wind": like_wingtra(mass, wing)}


def shared(d, case, area=None):
    r = sr.fly({"rotor": d["rotor"], "battery": d["battery"], "battery_count": d["battery_count"], "span_m": d["span_m"], "stall_m_s": d["stall_m_s"], "lean_deg": D["search"]["lean_deg"], "cruise_m_s": d["cruise_m_s"]}, case, area)
    return r and {"kg": r["takeoff_kg"], "wing_m2": r["wing_area_m2"], "min": r["flight_min"], "km": r["survey_km"], "hover_w": r["hover_w"], "cruise_w": r["cruise_w"], "reserve": r["lift_reserve"],
                  "stall": r["stall_now_m_s"], "weights": r["weights_kg"]}


def separate(d, case, area=None):
    held = D["assumptions"]["equipment_kg"]
    more = given("parachute_kg", case) + (given("backup_battery_kg", case) if d["battery_count"] == 1 else 0)
    pack, n = D["batteries"][d["battery"]], d["battery_count"]
    # sizing.py knows no parachute, so it rides along with the equipment. It also divides by the batteries left after losing one,
    # so the whole battery is given to it as two halves; judge() checks the current of the real packs.
    D["batteries"]["_half"] = {**pack, **{k: pack[k] * n / 2 for k in ("energy_wh", "mass_kg", "mass_tolerance_kg", "constant_current_a")}}
    equipment = given("equipment_kg", case) + more
    try:
        D["assumptions"]["equipment_kg"] = {"value": equipment}
        r = sz.evaluate({"span_m": d["span_m"], "stall_m_s": d["stall_m_s"], "cruise_m_s": d["cruise_m_s"], "motor": d["rotor"], "layout": "four", "battery": "_half", "battery_count": 2}, case, area)
    finally:
        D["assumptions"]["equipment_kg"] = held
        del D["batteries"]["_half"]
    if not r:
        return None
    motor = D["lift_motors"][d["rotor"]]
    kept = sum(sz.lift_kept(D["lift_layouts"]["four"], motor, r["wing_area_m2"] / d["span_m"], case))
    return {"kg": r["takeoff_kg"], "wing_m2": r["wing_area_m2"], "min": r["flight_min"], "km": r["survey_km"], "hover_w": r["lift_w"] + given("avionics_power_w") + limit("payload_power_w"), "cruise_w": r["cruise_w"],
            "reserve": kept * sr.FITTED[d["rotor"]].most_thrust(THIN) / (r["takeoff_kg"] * G), "stall": r["stall_now_m_s"], "weights": r["weights_kg"]}


def judge(d, case="expected", area=None):
    """One design with one set of guesses, and every limit it breaks. None if it cannot fly."""
    r = {"delta": delta, "shared": shared, "separate": separate}[d["layout"]](d, case, area)
    if not r:
        return None
    pack = D["batteries"][d["battery"]]
    r["amps"] = r["hover_w"] / (pack["cells"] * given("end_of_flight_cell_v")) / d["battery_count"]
    r["amps_max"] = pack["constant_current_a"]
    tube = sr.spar_tube(r["kg"], d["span_m"], r["wing_m2"] / d["span_m"])
    r["spar_mpa"] = tube[2]
    r["breaks"] = [why for why, bad in [
        ("weight", r["kg"] > limit("takeoff_mass_max_kg")), ("survey line", r["km"] < limit("survey_line_min_km")), ("lift reserve", r["reserve"] < limit("lift_reserve_min")),
        ("stall speed", r["stall"] > limit("stall_speed_max_m_s") + 1e-6), ("battery current", r["amps"] > r["amps_max"]), ("spar strength", r["spar_mpa"] > given("spar_strength_mpa")),
        ("ground wind", r.get("ground_wind", 99) < limit("steady_wind_ground_max_m_s"))] if bad]
    return {**d, **r}


def search():
    s = D["search"]
    found = []
    for layout, rotor, battery, n, span, stall, speed in itertools.product(LAYOUTS, ROTORS, list(D["batteries"]), (1, 2), s["span_m"], s["stall_m_s"], s["cruise_m_s"]):
        if n * D["batteries"][battery]["mass_kg"] > 6:       # over half the weight limit
            continue
        d = {"layout": layout, "rotor": rotor, "battery": battery, "battery_count": n, "span_m": span, "stall_m_s": stall, "cruise_m_s": speed}
        r = judge(d)
        if r:
            found.append((d, r, judge(d, "cautious", r["wing_m2"])))
    return found


def shortfall(r):
    """How far a design is outside its limits, added up as fractions. 0 when it meets them all."""
    over = [r["kg"] / limit("takeoff_mass_max_kg"), limit("survey_line_min_km") / max(r["km"], 1e-9), limit("lift_reserve_min") / r["reserve"], r["stall"] / limit("stall_speed_max_m_s"),
            r["amps"] / r["amps_max"], r["spar_mpa"] / given("spar_strength_mpa"), limit("steady_wind_ground_max_m_s") / r.get("ground_wind", 99)]
    return sum(max(0, x - 1 - 1e-6) for x in over)


def rank(row):
    """Smallest shortfall as expected (0 for every design that passes), then fewest limits broken when cautious, then the lightest worst case.
    The first version counted broken limits instead, which put a delta 28 km short ahead of one 6% too heavy. Designs that pass rank the same either way."""
    _, e, c = row
    return shortfall(e), len(c["breaks"]) if c else 9, c["kg"] if c else 99


# ---------------------------------------------------------------- real aircraft

def simple_flight(mass, span, area, speed, density, parasitic, efficiency, energy, t, sensor_w=0):
    """Minutes for a real aircraft whose propellers are not published: drag from our formula, usual efficiencies."""
    cruise_w = drag_n(mass, speed, span, area, parasitic, efficiency, density) * speed / given("cruise_efficiency") + t["avionics_w"]["value"] + sensor_w
    hover_wh = mass * t["hover_w_per_kg"]["value"] * math.sqrt(SEA / density) * t["hover_min"]["value"] / 60
    return 60 * (t["usable"]["value"] * energy - hover_wh) / cruise_w + t["hover_min"]["value"]


def push_share(mass, area, wind, density):
    """Sideways push on an upright wing over the aircraft's weight."""
    return 0.5 * density * wind ** 2 * area * 1.2 / (mass * G)


def like_wingtra(mass, area):
    """The wind that pushes this delta, for its weight, as hard as WingtraRAY is pushed at its own ground limit. An estimate, not a control study."""
    w = D["tail_sitter_test"]
    return w["ground_wind_m_s"] * math.sqrt(push_share(w["max_kg"], w["area_m2"]["value"], w["ground_wind_m_s"], SEA) / push_share(mass, area, w["ground_wind_m_s"], HOT))


def real_aircraft():
    """(what, ours, published, lowest ratio, highest ratio)"""
    rows = sz.real_aircraft()
    w = D["tail_sitter_test"]
    area = w["area_m2"]["value"]
    for f in w["flights"]:
        density = SEA if f["altitude_m"] == 0 else SEA * (1 - 2.25577e-5 * f["altitude_m"]) ** 4.2559
        speed = w["speed_m_s"] * math.sqrt(SEA / density)           # the maker says it flies faster in thin air
        ours = simple_flight(w["empty_with_batteries_kg"] + f["payload_kg"], w["span_m"], area, speed, density, given("delta_parasitic_drag"), given("delta_span_efficiency"), w["energy_wh"], w, f["sensor_w"])
        rows.append((f"{w['name']}, {f['payload_kg']:g} kg payload at {f['altitude_m']} m, minutes", ours, f["minutes"], 0.75, 1.25))
    frame = given("skin_kg_m2") * area * (1 + given("delta_fin_share")) + sr.spar_tube(w["max_kg"], w["span_m"], area / w["span_m"])[3] + given("body_fraction") * w["max_kg"]
    rows.append((f"{w['name']}, empty weight with batteries, kg", frame + w["bought_kg"]["value"], w["empty_with_batteries_kg"], 0.8, 1.3))
    t = D["trinity_test"]
    for cells, low, high in zip(t["cells"]["value"], (0.7, 0.9), (1.1, 1.4)):       # the unknown voltage must bracket the published time
        ours = simple_flight(t["mass_kg"], t["span_m"], t["area_m2"]["value"], t["speed_m_s"], SEA, given("parasitic_drag_coefficient"), given("span_efficiency"), cells * 3.7 * t["battery_ah"], t)
        rows.append((f"{t['name']} if its battery has {cells} cells, minutes", ours, t["time_min"], low, high))
    return rows


def self_test():
    # By hand: 1.2 x 0.5 x 1.225 x 64 x 0.5 = 23.52 N on 49.03 N.
    assert math.isclose(push_share(5, 0.5, 8, 1.225), 0.4797, rel_tol=0.001)
    w = D["tail_sitter_test"]
    assert math.isclose(like_wingtra(w["max_kg"], w["area_m2"]["value"]) ** 2 * HOT, w["ground_wind_m_s"] ** 2 * SEA)      # Wingtra itself in our air
    # By hand at 18 m/s and 25 degrees: a turn takes 24.72 s, a 3 km line 166.67 s; 55 min of survey gives 51.7 km.
    assert math.isclose(survey_km(60, 18), 51.7, rel_tol=0.002)
    for name, rotor in sr.FITTED.items():
        assert rotor.fit_error < 0.15, (name, rotor.fit_error)
        assert max(q * n * math.pi / 30 / p for _, n, q, p in rotor.rows) < 0.92, f"{name}: its table implies an unbelievable motor"
        for grams, _, _, watts in rotor.rows[1:-1]:
            assert math.isclose(rotor.working(grams / 1000 * G, 0, 0, rotor.bench)[2], watts, rel_tol=0.15), (name, grams)
    # By hand: q = 50 Pa on 2 m2 carrying 100 N is a lift coefficient of 1; aspect ratio 4.
    assert math.isclose(drag_n(100 / G, 10, math.sqrt(8), 2, 0.05, 0.6, 1), 100 * (0.05 + 1 / (math.pi * 0.6 * 4)))
    # By hand: 5.7 x 98.07 N, half of it at 0.509 m, is 142.4 N m; a 28/26 mm tube has 552.7 mm3.
    outside, inside, stress, _ = spar_tube(10, 2.4, 0.3)
    assert (outside, inside) == (28, 26) and math.isclose(stress, 257.6, rel_tol=0.01), (outside, inside, stress)
    good = {"kg": 10, "km": 60, "reserve": 1.6, "stall": 14.5, "amps": 40, "amps_max": 50, "spar_mpa": 300}
    assert shortfall(good) == 0 and math.isclose(shortfall({**good, "kg": 13.2, "km": 40}), 0.35, rel_tol=1e-4)
    # Every limit must be able to reject: make each one impossible in turn.
    d = {"layout": "delta", "rotor": "v602_22", "battery": "tattu_300_17", "battery_count": 1, "span_m": 2.4, "stall_m_s": 14.5, "cruise_m_s": 18.0}
    for name, value, why in (("takeoff_mass_max_kg", 1, "weight"), ("survey_line_min_km", 999, "survey line"), ("lift_reserve_min", 99, "lift reserve"), ("stall_speed_max_m_s", 1, "stall speed"), ("steady_wind_ground_max_m_s", 50, "ground wind")):
        held, sz.R[name] = sz.R[name], {"value": value}
        assert why in judge(d)["breaks"], why
        sz.R[name] = held
    rows, bad = real_aircraft(), 0
    for what, ours, published, low, high in rows:
        ok = low <= ours / published <= high
        bad += not ok
        print(f"{'pass' if ok else 'FAIL'}  {what}: {ours:.1f} against {published:g}, ratio {ours / published:.2f} ({low:g} to {high:g})")
    if bad:
        sys.exit(f"self-test failed: {bad} real aircraft outside their band, nothing written")
    print("self-test passed")
    return rows


# ---------------------------------------------------------------- output

def with_change(d, wing, change):
    """The cautious-free result with one limit or assumption changed: what would help or hurt most."""
    kind, name, value = change
    store = sz.R if kind == "limit" else D["assumptions"]
    held = store[name]
    store[name] = {**held, "value": value}
    try:
        return judge(d)
    finally:
        store[name] = held


CHANGES = [("Sensor draws 60 W instead of 100 W", ("limit", "payload_power_w", 60.0)), ("Equipment weighs 3.2 kg, as on the 21 kg drone", ("guess", "equipment_kg", 3.2)),
           ("Payload of 1.0 kg", ("limit", "payload_mass_kg", 1.0)), ("Payload of 2.0 kg", ("limit", "payload_mass_kg", 2.0))]


def main():
    tests = self_test()
    found = search()
    best = {}
    for layout in LAYOUTS:
        rows = [r for r in found if r[0]["layout"] == layout]
        best[layout] = min(rows, key=rank) if rows else None
    counts = {k: (sum(r[0]["layout"] == k for r in found), sum(r[0]["layout"] == k and not r[1]["breaks"] for r in found), sum(r[0]["layout"] == k and not r[1]["breaks"] and bool(r[2]) and not r[2]["breaks"] for r in found)) for k in LAYOUTS}
    out = ["# Compact winged drone: first sizing", "", "Generated by `compact/sizing.py`; do not edit. Simple formulas for choosing a layout: nothing here is drawn, stress-tested or flown.", "",
           "Each layout's best design is the one closest to meeting every limit as expected, then the one that breaks the fewest with every guess at its worst (*cautious*), then the lightest.", "",
           "| Layout | Designs that fly | Meet every limit as expected | Also when cautious |", "|---|---:|---:|---:|"]
    out += [f"| {LAYOUTS[k][0]} | {a} | {b} | {c} |" for k, (a, b, c) in counts.items()]
    out += ["", "## Best of each layout", "", "| | " + " | ".join(LAYOUTS[k][0] for k in best) + " | Limit |", "|---|" + "---:|" * (len(best) + 1)]

    def row(name, key, form, bound):
        cells = [f"{format(b[1][key], form)} ({format(b[2][key], form) if b and b[2] else '-'})" if b and key in b[1] else "not worked out" for b in best.values()]
        out.append(f"| {name} | " + " | ".join(cells) + f" | {bound} |")
    out.append("| Motors | " + " | ".join(str(LAYOUTS[k][1]) for k in best) + " | |")
    for name, key, form, bound in (("Takeoff weight, kg", "kg", ".1f", f"at most {limit('takeoff_mass_max_kg'):g}, cautious"), ("Survey line, km", "km", ".0f", f"at least {limit('survey_line_min_km'):g}"),
                                   ("Flight time, minutes", "min", ".0f", ""), ("Lift in reserve at 2000 m", "reserve", ".2f", f"at least {limit('lift_reserve_min'):g} (proposed)"),
                                   ("Stall speed, m/s", "stall", ".1f", f"at most {limit('stall_speed_max_m_s'):g}"), ("Current per battery in hover, A", "amps", ".0f", "see battery"),
                                   ("Ground wind it should stand, by comparison with WingtraRAY, m/s", "ground_wind", ".1f", f"at least {limit('steady_wind_ground_max_m_s'):g}"),
                                   ("Power in cruise, W", "cruise_w", ".0f", ""), ("Wing area, m2", "wing_m2", ".2f", "")):
        row(name, key, form, bound)
    out.append("| Limits broken as expected | " + " | ".join(", ".join(b[1]["breaks"]) or "none" for b in best.values()) + " | none |")
    out.append("| Limits broken when cautious | " + " | ".join((", ".join(b[2]["breaks"]) or "none") if b[2] else "cannot fly" for b in best.values()) + " | |")
    out += ["", "Expected first, cautious in brackets.", ""]
    for k, b in best.items():
        d = b[0]
        out.append(f"- **{LAYOUTS[k][0]}:** {ROTORS[d['rotor']]['name']}; {d['battery_count']} x {D['batteries'][d['battery']]['name']} (constant {b[1]['amps_max']:g} A); span {d['span_m']:g} m; cruise {d['cruise_m_s']:g} m/s.")
    out += ["", "## Weights, kg, expected", ""]
    for k, b in best.items():
        out.append(f"- **{LAYOUTS[k][0]}:** " + ", ".join(f"{n} {v:.2f}" for n, v in b[1]["weights"].items()) + ".")
    changed = {}
    out += ["", "## What one change does to each design", "", "| Change | " + " | ".join(LAYOUTS[k][0] for k in best) + " |", "|---|" + "---|" * len(best)]
    for name, change in CHANGES:
        cells = []
        for k, b in best.items():
            r = with_change(b[0], b[1]["wing_m2"], change)
            changed[f"{name} / {k}"] = r and {x: r[x] for x in ("kg", "km", "breaks")}
            cells.append(f"{r['kg']:.1f} kg, {r['km']:.0f} km" + (f", breaks {', '.join(r['breaks'])}" if r["breaks"] else "") if r else "cannot fly")
        out.append(f"| {name} | " + " | ".join(cells) + " |")
    out += ["", "## Reproducing real aircraft", "", "| Test | Ours | Published | Ratio | Accepted |", "|---|---:|---:|---:|---:|"]
    out += [f"| {w} | {o:.1f} | {p:g} | {o / p:.2f} | {lo:g} to {hi:g} |" for w, o, p, lo, hi in tests]
    out += ["", "WingtraRAY's wing area, hover power and part weights, and Trinity's battery voltage and wing area, are not published. Those tests use marked guesses, so they show the method is reasonable, not exact.", "",
            "## Not covered", "", "Gusts, control, the change between hover and cruise, balance, stress beyond the wing spar, heat, cost, and ground wind for the two four-rotor layouts. The delta's ground wind is a comparison of sideways push with WingtraRAY's, not a control study. "
            "Some controller and propeller weights are assumed."]
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 3) if isinstance(x, float) else x
    report = {"counts": {k: {"fly": a, "meet_limits": b, "meet_limits_cautious": c} for k, (a, b, c) in counts.items()}, "best": {k: {"expected": b[1], "cautious": b[2]} for k, b in best.items()},
              "one_change": changed, "tests": [{"what": w, "ours": o, "published": p} for w, o, p, _, _ in tests]}
    (folder / "sizing.json").write_text(json.dumps(rounded(report), indent=1) + "\n")
    page = "\n".join(out) + "\n"
    (folder / "sizing.md").write_text(page)
    print("\n" + page)


if __name__ == "__main__":
    self_test() if "--self-test" in sys.argv else main()
