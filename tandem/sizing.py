"""Size a drone with two wings, one behind the other, and four motors that swivel, and compare it with today's compact drone.

    .venv/bin/python tandem/sizing.py              test, search, and write tandem/results/sizing.{json,md}
    .venv/bin/python tandem/sizing.py --self-test  hand answers only

Rotors, batteries, air and survey pattern are compact/sizing.py's, unchanged. Weights and drag start from compact/'s drawing, because its
first sizing was too kind to both. Nothing outside tandem/ is changed.
"""
import importlib.util
import itertools
import json
import math
import sys
from pathlib import Path

from scipy.optimize import brentq

HERE = Path(__file__).resolve().parent
COMPACT = HERE.parent / "compact"
_spec = importlib.util.spec_from_file_location("compact_sizing", COMPACT / "sizing.py")
one = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(one)
G, HOT, THIN, given, limit, FITTED = one.G, one.HOT, one.THIN, one.given, one.limit, one.sr.FITTED
D = json.loads((HERE / "design.json").read_text())
DRAWN = json.loads((COMPACT / "results/cad.json").read_text())
TODAY = json.loads((COMPACT / "drawing.json").read_text())["design"]
SPEED = TODAY["cruise_m_s"]
STIFF = json.loads((HERE.parent / "winged/stress.json").read_text())["materials"]["carbon_tube"]["modulus_mpa"]["value"]
AWAY = json.loads((COMPACT / "drawing.json").read_text())["targets"]["boom_away_from_rotor"]["value"]
BOOM = 35, 32           # mm, as in compact/


def value(group, name, case="expected"):
    a = D[group][name]
    return a["value"] if case == "expected" else a["range"][0 if case == "cautious" else 1]


# ---------------------------------------------------------------- flight

def wash(gap, front, rear):
    """How strongly two wings disturb each other: Prandtl's formula for equal spans, on the mean span. By Munk's rule the distance between
    them along the flight does not matter to the total."""
    x = gap / ((front + rear) / 2)
    return (1 - 0.66 * x) / (1.05 + 3.7 * x) * min(front, rear) / max(front, rear)


def lift_drag(lift, share, spans, gap, efficiency, speed, rho):
    """Drag from making lift, N. share: what the front wing carries. One wing: share 1."""
    a, b = spans
    q = 0.5 * rho * speed ** 2
    s = share * lift, (1 - share) * lift
    both = 2 * wash(gap, a, b) * s[0] * s[1] / (a * b) if share < 1 else 0
    return (s[0] ** 2 / a ** 2 + s[1] ** 2 / b ** 2 + both) / (math.pi * q * efficiency)


def cruise(rotor, kg, area, share, spans, gap, efficiency, lean, speed=SPEED, count=4):
    """All rotors leaning alike, nothing accelerating: electrical W and turns a second, or None. area: drag over air pressure, m2."""
    a, weight = math.radians(lean), kg * G
    short = lambda t: t * math.sin(a) - 0.5 * HOT * speed ** 2 * area - lift_drag(max(weight - t * math.cos(a), 0), share, spans, gap, efficiency, speed, HOT)  # noqa: E731
    top = weight / max(math.cos(a), 0.05)
    if short(top) < 0:
        return None
    total = brentq(short, 0, top)
    r = rotor.working(total / count, speed * math.sin(a), speed * math.cos(a), HOT)
    return r and {"w": count * r[2], "turns": r[1] / rotor.radius / 2 / math.pi, "carried": total * math.cos(a) / weight}


def survey(rotor, kg, battery, level, case="expected", kept=None):
    """(km, minutes, hover W, cruise W, battery amperes in hover)"""
    kept = kept or value("tandem", "hover_lift_kept", case)
    hover = rotor.working(kg * G / 4 / kept, 0, 0, HOT)
    if not hover or not level:
        return None
    pack, loss, extra = one.D["batteries"][battery], 1 + given("electrical_loss_pct") / 100, given("avionics_power_w") + limit("payload_power_w")
    up, on = 4 * hover[2] * loss + extra, level["w"] * loss + extra
    minutes = 60 * (given("usable_energy_fraction") * pack["energy_wh"] - up * given("vertical_flight_min", case) / 60) / on
    return one.survey_km(minutes, SPEED), minutes, up, on, up / (pack["cells"] * given("end_of_flight_cell_v"))


def shaking(reach, end_kg, tube=BOOM):
    """How fast a boom held at the wing's front or back edge shakes with a motor on its end, turns a second. reach in m."""
    stiff = STIFF * 1e6 * math.pi / 64 * (tube[0] ** 4 - tube[1] ** 4) * 1e-12
    own = value("weights", "boom_kg_m") * (tube[0] ** 2 - tube[1] ** 2) / (BOOM[0] ** 2 - BOOM[1] ** 2)
    return math.sqrt(3 * stiff / reach ** 3 / (end_kg + 0.236 * own * reach)) / (2 * math.pi)


# ---------------------------------------------------------------- the three aircraft

FIXED = ("batteries", "payload", "equipment", "lift motors", "pod and shelf", "payload plate")
GROUPS = DRAWN["mass"]["groups_kg"]
SPREAD = DRAWN["mass"]["worst_case_kg"] - DRAWN["mass"]["total_kg"]
AREA = {k: v for k, v in DRAWN["drag_area_m2"].items()}
WING = one.sr.fly(TODAY)["wing_area_m2"]
TAIL = one.sr.fly(TODAY)["tailplane_m2"] + one.sr.fly(TODAY)["fin_m2"]


def swivels_kg(case):
    return 4 * (D["swivel"]["servo"]["mass_kg"] + (D["swivel"]["servo"]["mass_tolerance_kg"] if case == "cautious" else 0) + value("swivel", "bracket_kg", case))


def rotor_kg(key):
    r = FITTED[key]
    return 4 * (r.motor_kg + r.controller_kg + r.propeller_kg)


def today(swivel, lean, case="expected"):
    """The drawn compact drone, as it is or with swivelling motors."""
    kg, area = DRAWN["mass"]["total_kg"], sum(AREA.values())
    if swivel:
        kg += swivels_kg(case) - GROUPS["motor mounts"] + value("weights", "legs_one_wing_kg", case) - GROUPS["landing legs"] + value("weights", "wires_one_wing_kg", case)
        area += 1e-4 * (value("swivel", "drag_cm2", case) - value("drag", "posts_saved_cm2", case))
    kg += SPREAD if case == "cautious" else 0
    rotor = FITTED[TODAY["rotor"]]
    level = cruise(rotor, kg, area, 1, (TODAY["span_m"],) * 2, 1, given("span_efficiency"), lean)
    out = survey(rotor, kg, TODAY["battery"], level, case)
    return out and {"kg": kg, "km": out[0], "min": out[1], "hover_w": out[2], "cruise_w": out[3], "amps": out[4], "turns": level["turns"], "drag_cm2": 1e4 * area, "lean_deg": lean}


def tandem(d, case="expected", fixed=None):
    """One tandem. d: front_span, rear_span, ratio, between, lean, rotor. fixed: wing areas to keep, for the cautious case."""
    rotor, v = FITTED[d["rotor"]], D["search"]["stall_m_s"]
    k, r, s = value("tandem", "rear_wing_effect", case), d["ratio"], d["between"]
    kg = 11.5
    for _ in range(200):
        for _ in range(3):                        # balance point, front share and wing areas depend on each other
            chord = sum(fixed) / (d["front_span"] + d["rear_span"]) if fixed else 0.19 if kg == 11.5 else chord  # noqa: F821
            steady = s * r * k / (1 + r * k)
            place = steady - value("tandem", "margin_chords", case) * chord
            share = 1 - place / s
            front = share * kg * G / (0.5 * HOT * v ** 2 * value("tandem", "front_max_lift", case))
            areas = fixed or (front, r * front)
            chord = sum(areas) / (d["front_span"] + d["rear_span"])
        c1, c2 = areas[0] / d["front_span"], areas[1] / d["rear_span"]
        reach = rotor.radius + 0.04
        ahead, behind = 0.25 * c1 + reach, 0.75 * c2 + reach            # nearest the hubs can sit to the wings' lift points
        off = (s + behind - ahead) / 2 - place                          # rotors' centre behind the balance point
        ahead, behind = (ahead + 2 * off, behind) if off > 0 else (ahead, behind - 2 * off)
        spars = [one.spar_tube(kg * part, span, c) for part, span, c in ((share, d["front_span"], c1), (1 - share, d["rear_span"], c2))]
        fin = max(0.0, value("tandem", "fin_volume", case) * sum(areas) * max(d["front_span"], d["rear_span"]) / (s - place))
        w = {"bought and pod": sum(GROUPS[g] for g in FIXED) - rotor_kg(TODAY["rotor"]) + rotor_kg(d["rotor"]) + sum(x for g, x in GROUPS.items() if g.startswith("not drawn")) + value("weights", "servos_extra_kg") + value("weights", "wires_extra_kg", case),
             "wing skins and ribs": sum(areas) * (value("weights", "skin_kg_m2", case) + value("weights", "ribs_kg_m2", case)), "spars": spars[0][3] + spars[1][3],
             "booms and backbone": value("weights", "boom_kg_m") * (2 * (ahead + behind + 0.1) + s + 0.2), "fins": fin * value("weights", "fin_kg_m2", case),
             "swivels": swivels_kg(case), "legs": value("weights", "legs_kg", case), "saddles, patches, post, covers": value("weights", "other_kg", case)}
        new = sum(w.values()) + (SPREAD if case == "cautious" else 0)
        if new > 25:
            return None
        if abs(new - kg) < 1e-6:
            break
        kg = new
    # By hand: the drag of compact/, with its wing and tail swapped for these.
    other = sum(a for g, a in AREA.items() if g not in ("wing and tail", "where parts meet")) + 1e-4 * (value("swivel", "drag_cm2", case) + value("drag", "tandem_frame_cm2", case) - value("drag", "posts_saved_cm2", case))
    area = 1.1 * (other + AREA["wing and tail"] / (WING + TAIL) * (sum(areas) + fin) * value("drag", "thin_wing_share", case))
    level = cruise(rotor, kg, area, share, (d["front_span"], d["rear_span"]), value("tandem", "wing_gap_m"), value("tandem", "span_efficiency", case), d["lean"])
    out = survey(rotor, kg, TODAY["battery"], level, case)
    if not out:
        return None
    pull = 0.5 * HOT * v ** 2
    stall = math.sqrt(kg * G / (0.5 * HOT * min(areas[0] * value("tandem", "front_max_lift", case) / share, areas[1] * value("tandem", "rear_max_lift", case) / (1 - share))))
    return {**d, "kg": kg, "km": out[0], "min": out[1], "hover_w": out[2], "cruise_w": out[3], "amps": out[4], "turns": level["turns"], "drag_cm2": 1e4 * area, "lean_deg": d["lean"], "areas_m2": areas,
            "chords_m": (c1, c2), "front_share": share, "balance_behind_front_m": place, "steady_behind_front_m": steady, "ahead_m": ahead, "behind_m": behind, "fin_m2": fin, "stall_m_s": stall,
            "rear_lift_at_stall": (1 - share) * kg * G / (pull * areas[1]), "spars": [list(x) for x in spars], "weights_kg": w, "length_m": s + ahead + behind + 2 * rotor.radius,
            "shaking": shaking(max(ahead - 0.25 * c1, behind - 0.75 * c2), (rotor_kg(d["rotor"]) + swivels_kg(case)) / 4),
            "reserve": 4 * rotor.most_thrust(THIN) * value("tandem", "hover_lift_kept", case) / (kg * G)}


def breaks(r):
    pack = one.D["batteries"][TODAY["battery"]]
    return [why for why, bad in (("weight", r["kg"] > limit("takeoff_mass_max_kg")), ("survey line", r["km"] < limit("survey_line_min_km")), ("lift reserve", r.get("reserve", 9) < limit("lift_reserve_min")),
                                 ("stall speed", r.get("stall_m_s", 0) > limit("stall_speed_max_m_s") + 1e-6), ("boom shaking", r.get("shaking", 1e9) < (1 + AWAY) * r["turns"]), ("battery current", r["amps"] > pack["constant_current_a"]),
                                 ("spar strength", any(x[2] > given("spar_strength_mpa") for x in r.get("spars", [])))) if bad]


def search():
    s = D["search"]
    found = []
    for a, b, ratio, between, rotor in itertools.product(s["front_span_m"], s["rear_span_m"], s["rear_over_front_area"], s["between_wings_m"], FITTED):
        best = None
        for lean in s["swivel_deg"]:
            r = tandem({"front_span": a, "rear_span": b, "ratio": ratio, "between": between, "lean": lean, "rotor": rotor})
            if r and (not best or r["km"] > best["km"]):
                best = r
        if best:
            found.append(best)
    return found


def order(r):
    """Booms that keep clear of the rotors' speed first, then the smallest total miss, as a share of each limit, then the longest range less 15 km for every kg.
    Two earlier versions counted broken limits. One picked booms that shake in step with the rotors; the other a 14.5 kg aircraft with large motors, because
    missing two limits by a lot counted as better than missing four by a little."""
    pack = one.D["batteries"][TODAY["battery"]]
    miss = (r["kg"] / limit("takeoff_mass_max_kg"), limit("survey_line_min_km") / r["km"], limit("lift_reserve_min") / r["reserve"], r["stall_m_s"] / limit("stall_speed_max_m_s"),
            r["amps"] / pack["constant_current_a"], max(x[2] for x in r["spars"]) / given("spar_strength_mpa"))
    return "boom shaking" in breaks(r), sum(max(0, x - 1) for x in miss), 15 * r["kg"] - r["km"]


# ---------------------------------------------------------------- tests

def self_test():
    # Prandtl's own table: gap over span 0.2 gives 0.485. Two equal wings on top of each other act as one.
    assert math.isclose(wash(0.2, 1, 1), 0.485, abs_tol=0.01) and 0.9 < wash(0, 1, 1) < 1
    # By hand: q = 50 Pa, 100 N on one 2 m wing: 10000 / 4 / (3.1416 x 50 x 0.8) = 19.89 N.
    assert math.isclose(lift_drag(100, 1, (2, 2), 1, 0.8, 10, 1), 19.89, rel_tol=0.001)
    # Two equal wings so far apart that they do not disturb each other share the load and halve that drag.
    far = lift_drag(100, 0.5, (2, 2), 1e9, 0.8, 10, 1)
    assert 0.3 < far / 19.89 < 0.5, far
    # Today's drone must come out as its own drawing says.
    t = today(False, TODAY["lean_deg"])
    assert math.isclose(t["km"], DRAWN["as_drawn"]["nominal"]["survey_km"], rel_tol=0.03), (t["km"], DRAWN["as_drawn"]["nominal"])
    # A tandem's forces balance about its balance point, and its rotors sit evenly round it.
    r = tandem({"front_span": 2.0, "rear_span": 2.2, "ratio": 1.5, "between": 1.05, "lean": 25, "rotor": TODAY["rotor"]})
    assert math.isclose(r["front_share"] * r["balance_behind_front_m"], (1 - r["front_share"]) * (r["between"] - r["balance_behind_front_m"]), rel_tol=1e-6)
    assert math.isclose(r["ahead_m"] + r["balance_behind_front_m"], r["between"] - r["balance_behind_front_m"] + r["behind_m"], rel_tol=1e-6)
    assert math.isclose(r["stall_m_s"], D["search"]["stall_m_s"], rel_tol=1e-3) and r["balance_behind_front_m"] < r["steady_behind_front_m"]
    assert math.isclose(sum(r["weights_kg"].values()), r["kg"], rel_tol=1e-5)
    # By hand: 35/32 tube, 2441 N m2 at 110 GPa, 0.5 m, 0.43 kg at its end: 58.7 turns a second.
    assert math.isclose(shaking(0.5, 0.43 - 0.0279) * math.sqrt(110000 / STIFF), 58.7, rel_tol=0.01)
    print("self-test passed")


# ---------------------------------------------------------------- output

def page(rep):
    n, s, t = rep["today"], rep["swivel only"], rep["tandem"]
    row = lambda what, f: f"| {what} | " + " | ".join(f(x) for x in (n, s, t)) + " |"  # noqa: E731
    e = lambda k, d=1: lambda x: f"{x['expected'][k]:.{d}f}"  # noqa: E731
    c = lambda k, d=1: lambda x: f"{x['cautious'][k]:.{d}f}"  # noqa: E731
    b = t["expected"]
    out = ["# Tandem wings and swivelling motors: a first sizing", "", "Generated by `tandem/sizing.py`; do not edit. The first run, before anything was drawn, gave the tandem 49 km at 12.4 kg and today's wing with swivels 53 km at 11.6 kg. This one uses the swivel, leg and mount figures that the drawing then showed. No real tandem aircraft was found with enough published figures to test it against.", "",
           "| | Today's drone | Today's wing, swivelling motors | Tandem, swivelling motors | Limit |", "|---|---:|---:|---:|---:|"]
    out += [x + f" {lim} |" for x, lim in ((row("Weight expected, kg", e("kg", 2)), ""), (row("Weight at worst, kg", c("kg", 2)), "12"), (row("Survey line expected, km", e("km")), "50"), (row("Survey line, every guess at its worst, km", c("km")), ""),
                                            (row("Power in cruise, W", e("cruise_w", 0)), ""), (row("Power in hover, W", e("hover_w", 0)), ""), (row("Drag area, cm2", e("drag_cm2", 0)), ""), (row("Swivel in cruise, degrees from straight up", e("lean_deg", 0)), ""),
                                            (row("Limits broken as expected", lambda x: ", ".join(breaks(x["expected"])) or "none"), ""))]
    out += ["", "## The tandem", "", f"Front wing {b['front_span']:.1f} m by {1000 * b['chords_m'][0]:.0f} mm, rear wing {b['rear_span']:.1f} m by {1000 * b['chords_m'][1]:.0f} mm, {1000 * b['between']:.0f} mm between their lift points, {b['length_m']:.2f} m long over the rotors. "
            f"The front rotors sit {1000 * b['ahead_m']:.0f} mm ahead of the front wing's lift point, the rear ones {1000 * b['behind_m']:.0f} mm behind the rear wing's; the booms shake {b['shaking']:.0f} times a second against {b['turns']:.0f} turns of the rotors. The front wing carries {b['front_share']:.0%}. Stall {b['stall_m_s']:.1f} m/s. Rotors: {FITTED[b['rotor']].name}.", "", "| Item | kg |", "|---|---:|"] + [f"| {k} | {v:.2f} |" for k, v in b["weights_kg"].items()]
    out += ["", "## Swivel angle in cruise", "", "| Degrees forward | " + " | ".join(str(x["lean"]) for x in rep["angles"]) + " |", "|---|" + "---:|" * len(rep["angles"]), "| Tandem, km | " + " | ".join(f"{x['km']:.0f}" if x["km"] else "cannot" for x in rep["angles"]) + " |", "",
            "These propellers are made for lifting: swivelled right forwards they waste power.", "", "## Shorter wings", "", "| Longest wing, m | Weight, kg | Survey line, km |", "|---|---:|---:|"] + [f"| {x['span']:.1f} | {x['kg']:.2f} | {x['km']:.1f} |" for x in rep["spans"]]
    out += ["", f"{rep['tried']} tandems tried; {rep['passing']} meet every limit with the expected figures and {rep['passing_cautious']} with every guess at its worst.", "", "## Not covered", "", "Stress, gusts, a jammed swivel, the front rotors' wash on the rear wing, and how the wing sections behave at this small size."]
    return "\n".join(out) + "\n"


def chosen():
    """The best tandem and everything reported with it."""
    found = search()
    best = min(found, key=order)
    keep = {k: best[k] for k in ("front_span", "rear_span", "ratio", "between", "lean", "rotor")}
    turned = max((today(True, a) for a in D["search"]["swivel_deg"]), key=lambda r: r["km"])
    n = TODAY["lean_deg"]
    spans = []
    for x in D["search"]["rear_span_m"]:
        group = [r for r in found if max(r["front_span"], r["rear_span"]) == x]
        g = min(group, key=order)
        spans.append({"span": x, "kg": g["kg"], "km": g["km"]})
    angles = [{"lean": a, "km": (tandem({**keep, "lean": a}) or {"km": 0})["km"]} for a in (10, 20, 25, 30, 40, 50, 60, 75, 90)]
    worst = [tandem({k: r[k] for k in keep}, "cautious", r["areas_m2"]) for r in found if not breaks(r)]
    return {"tried": len(found), "passing": sum(not breaks(r) for r in found), "passing_cautious": sum(bool(r) and not breaks(r) for r in worst), "today": {c: today(False, n, c) for c in ("expected", "cautious")},
            "swivel only": {c: today(True, turned["lean_deg"], c) for c in ("expected", "cautious")}, "tandem": {"expected": best, "cautious": tandem(keep, "cautious", best["areas_m2"])}, "angles": angles, "spans": spans}


def main():
    self_test()
    if "--self-test" in sys.argv:
        return
    rep = chosen()

    def rounded(x):
        if isinstance(x, dict):
            return {k: rounded(v) for k, v in x.items()}
        return [rounded(v) for v in x] if isinstance(x, (list, tuple)) else round(float(x), 4) if hasattr(x, "__float__") and not isinstance(x, (int, bool)) else x
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results/sizing.json").write_text(json.dumps(rounded(rep), indent=1) + "\n")
    (HERE / "results/sizing.md").write_text(page(rep))
    print(page(rep))


if __name__ == "__main__":
    main()
