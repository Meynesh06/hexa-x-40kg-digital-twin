#!/usr/bin/env python3
"""Fly the compact winged drone through hover, the change to cruise, cruise and failures, many times with spread inputs.

    .venv/bin/python compact/flight.py [--self-test] [--flights N] [--workers N]

Writes compact/results/flight.json, flight.md and flight.svg. Inputs and pass marks: compact/flight.json. Weights and places: compact/results/cad.json.

The physics, the autopilot and the cases are winged/flight.py, used unchanged, with this aircraft's numbers put in their place. New here:
- drag comes from the drawn shapes;
- the streamlined covers on legs, rear rotor posts and parachute, and the pod, are surfaces that catch sideways air, as fins do;
- landing is flown in the wind that goes with 8 m/s at the ground; nothing hangs on a cable.
"""
import argparse
import importlib.util
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "winged"))
import flight as base  # noqa: E402  (before this drone's sizing, which puts its own numbers into the shared formulas)

_spec = importlib.util.spec_from_file_location("compact_sizing", HERE / "sizing.py")
size = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(size)
sr, G, HOT = size.sr, base.G, base.HOT

IN = json.loads((HERE / "flight.json").read_text())
CAD = json.loads((HERE / "results/cad.json").read_text())
DRAWING = json.loads((HERE / "drawing.json").read_text())
DESIGN = DRAWING["design"]
FLOWN = sr.fly(DESIGN)
SPAN, AREA = DESIGN["span_m"], FLOWN["wing_area_m2"]
CHORD = AREA / SPAN
ITEMS = {i["name"]: i for i in CAD["mass"]["items"]}
PAYLOADS = ("none", "fixed")
STATES = (0, 1)
at = lambda name: np.array(ITEMS[name]["at_mm"]) / 1000  # noqa: E731


def put(**names):
    for k, v in names.items():
        assert hasattr(base, k), k
        setattr(base, k, v)


half = DRAWING["cad"]["centre_section_half_mm"]["value"] / 1000
outer = SPAN / 2 - half
tailspan = DRAWING["cad"]["tailplane_span_mm"]["value"] / 1000
fin_high = math.sqrt(1.5 * FLOWN["fin_m2"])
put(IN=IN, CAD=CAD, DESIGN=DESIGN, FLOWN=FLOWN, ROTOR=sr.FITTED[DESIGN["rotor"]], LEAN=math.radians(DESIGN["lean_deg"]), SPAN=SPAN, AREA=AREA, CHORD=CHORD, ASPECT=SPAN ** 2 / AREA, ITEMS=ITEMS,
    LONG={"wing_skin_centre": (1, 2 * half), "wing_skin_left": (1, outer), "wing_skin_right": (1, outer), "spar_centre": (1, 2 * half), "spar_left": (1, outer), "spar_right": (1, outer), "tailplane": (1, tailspan), "fin": (2, fin_high),
          "boom_left": (0, CAD["pieces_mm"]["boom with its motors, propellers off"] / 1000), "boom_right": (0, CAD["pieces_mm"]["boom with its motors, propellers off"] / 1000), "backbone_rear": (0, 1.095)},
    HUBS=np.array([CAD["hubs_mm"][k] for k in ("front_left", "front_right", "rear_left", "rear_right")]) / 1000, FEET=np.array([at(f"foot_{n}") for n in ("front_left", "front_right", "tail")]),
    HOOK=np.array([0, 0, at("payload_plate")[2]]), CHUTE=at("parachute"))
put(CENTRE=base.body(1)[1])


def surfaces(fin=1.0, covers=True):
    """Everything that catches the air like a wing: place of its quarter chord, area, chord, aspect ratio, camber, direction of its lift (2 up, 1 sideways)."""
    arm, tail, back = FLOWN["tail_arm_m"], FLOWN["tailplane_m2"], FLOWN["fin_m2"]
    out = [((0.17 * CHORD, y * SPAN / 12, 0.0), AREA / 6, CHORD, SPAN ** 2 / AREA, 1, 2) for y in (5, 3, 1, -1, -3, -5)]
    out += [((-arm, 0.0, at("tailplane")[2]), tail, tail / tailspan, tailspan ** 2 / tail, 0, 2), ((-arm, 0.0, at("fin")[2]), fin * back, back / fin_high, 2.0, 0, 1)]
    if covers:
        c = IN["aircraft"]["cover_surfaces"]["value"]
        for side in ("left", "right"):
            middle = (at(f"leg_fairing_upper_front_{side}") + at(f"leg_fairing_lower_front_{side}")) / 2
            out.append((tuple(middle), c["front leg"][0] * c["front leg"][1], c["front leg"][1], c["front leg"][2], 0, 1))
            out.append((tuple(at(f"fairing_post_rear_{side}")), c["rear post"][0] * c["rear post"][1], c["rear post"][1], c["rear post"][2], 0, 1))
        out.append((tuple(at("parachute_fairing") + np.array([0.05, 0, 0])), c["parachute"][0] * c["parachute"][1], c["parachute"][1], c["parachute"][2], 0, 1))
        push = IN["aircraft"]["pod_side_push_m2"]["value"]
        out.append(((0.25, 0.0, at("pod")[2]), push, 0.1, 2.0, 0, 1))
    return out


def equip(fin=1.0, covers=True):
    """Give the shared program a set of surfaces, and the body the drag that is left of the drawing's total."""
    strips = surfaces(fin, covers)
    where, area, chord, aspect, camber, way = (np.array(x, float) for x in zip(*strips))
    flat = IN["aircraft"]["flat_plate_drag"]["value"]
    flaps = np.zeros((4, len(strips)))
    flaps[0, [0, 1]], flaps[0, [4, 5]] = 1, -1
    flaps[1, 6], flaps[2, 7] = 1, 1
    flaps[3, [0, 1, 4, 5]] = 1
    put(STRIPS=strips, S_AT=where, S_AREA=area, S_CHORD=chord, S_AR=aspect, S_CAMBER=camber, S_DIR=way.astype(int), S_SLOPE=base.slope(aspect), S_FLAT=flat[0] + flat[1] * np.minimum(aspect, 50), FLAPS=flaps)
    skin = IN["aircraft"]["wing_drag"]["value"]
    base.BODY_DRAG = sum(CAD["drag_area_m2"].values()) - skin * area.sum()
    # winged/flight.py gives the body (0.040 - wing_drag) x wing area forwards; every flight's drag_scale carries the difference.
    base.DRAG_RATIO = base.BODY_DRAG / ((0.040 - skin) * AREA)


SIDE = IN["aircraft"]["body_side_area_m2"]["value"]
equip()
IN["aircraft"]["body_side_area_m2"] = {**IN["aircraft"]["body_side_area_m2"], "value": SIDE / base.DRAG_RATIO}     # its sideways area must not grow with it


class Batch(base.Batch):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.drag_scale = self.drag_scale * base.DRAG_RATIO


base.Batch = Batch
TOTAL_DRAG = sum(CAD["drag_area_m2"].values()) / AREA                  # as a coefficient on the wing's area


def level_flight():
    """As in winged/flight.py, with the drawn drag."""
    weight, table = base.body(1)[0] * G, []
    nose = np.radians(np.arange(-3, 30, 0.02))
    lift, drag, _ = base.coefficients(nose, 0, base.slope(base.ASPECT), math.radians(base.craft("zero_lift_deg")), 1.4, base.S_FLAT[0], TOTAL_DRAG, base.ASPECT)
    for v in np.arange(0, 23, 1.0):
        push = 0.5 * HOT * v * v * AREA / weight
        ahead, up, lean = push * drag, 1 - push * lift, base.LEAN - nose
        thrust, across = up * np.cos(lean) + ahead * np.sin(lean), up * np.sin(lean) - ahead * np.cos(lean)
        here = np.nonzero(np.diff(np.sign(across)))[0]
        best = min(here, key=lambda i: thrust[i])
        table.append((v, nose[best], thrust[best]))
    return np.array(table)


put(LEVEL=level_flight())
GAINS = ("HOLD", "TURN_TO", "SPIN", "SUM", "LEAD", "LIMITS", "SPOIL")
put(**{k: IN["autopilot"][k]["value"] for k in GAINS if k in IN.get("autopilot", {})})
LANDING = IN["wind"]["landing_wind_m_s"]["value"]
WINDS = {"hover and land": LANDING, "wind from any side": LANDING, "motor fails low": LANDING}       # near the ground; the other cases fly in the full wind


def run(case, n, blowing=None, **more):
    more.setdefault("payloads", STATES)
    return base.run(case, n, blowing=blowing or WINDS.get(case), **more)


def weathercock():
    """How strongly the aircraft turns its nose back into the air, N m per degree of sideslip at cruising speed, by each surface."""
    v, b = DESIGN["cruise_m_s"], math.radians(1)
    q, out = 0.5 * HOT * v * v, {}
    for i, (where, area, _, aspect, _, way) in enumerate(base.STRIPS):
        if way == 1:
            name = "fin" if i == 7 else ["front legs", "rear posts", "front legs", "rear posts", "parachute cover", "pod"][i - 8]
            out[name] = out.get(name, 0) - q * area * base.slope(aspect) * b * (where[0] - base.CENTRE[0])
    return out


# ---------------------------------------------------------------- tests

def self_test():
    zero = np.zeros((1, 3))
    b = base.Batch([1], 1, 0, (1,), True)                               # in a vacuum it falls as a stone does and keeps its spin
    b.rho = np.full(1, 1e-9)
    b.start(zero, zero, np.zeros(1), np.full(1, base.LEAN), np.ones(1))
    b.tip[:] = 0
    b.w = np.array([[1.0, 2.0, 0.5]])
    spin = base.turn(b.q) @ b.inertia @ b.w[..., None]
    for _ in range(200):
        b.step(np.zeros((1, 4)), np.zeros((1, 4)))
    assert math.isclose(b.p[0, 2], -G / 2, rel_tol=0.01), b.p
    assert np.allclose(base.turn(b.q) @ b.inertia @ b.w[..., None], spin, rtol=0.03, atol=0.05)
    assert math.isclose(b.mass[0], CAD["mass"]["total_kg"], rel_tol=1e-3)
    b = base.Batch([1], 1, 0, (1,), True)                               # at rest the rotors carry the weight at the power of the sizing
    b.start(zero, zero, np.zeros(1), np.full(1, base.LEAN), np.ones(1))
    force, _ = b.forces()
    assert abs(force[0, 2] / b.mass[0] / G - 1) < 0.005 and np.abs(force[0, :2]).max() < 0.5, force
    hover = 4 * base.ROTOR.working(b.mass[0] * G / 4, 0, 0, HOT)[2]
    print(f"hover power: {b.watts[0]:.0f} W here, {hover:.0f} W in the sizing")
    assert math.isclose(b.watts[0], hover, rel_tol=0.03)
    # Drag straight ahead at 18 m/s: what is left when lift and rotors are taken away must be the drawing's drag area.
    b = base.Batch([1], 1, 0, (1,), True)
    b.start(zero, np.array([[18.0, 0, 0]]), np.zeros(1), np.zeros(1), np.zeros(1))
    b.broken[:] = True
    force, _ = b.forces()
    lift = force[0, 2]
    want = 0.5 * HOT * 324 * sum(CAD["drag_area_m2"].values()) + lift ** 2 / (0.5 * HOT * 324 * math.pi * 0.8 * SPAN ** 2)
    print(f"drag at 18 m/s: {-force[0, 0]:.1f} N here, {want:.1f} by hand")
    assert math.isclose(-force[0, 0], want, rel_tol=0.08)
    # One degree of sideslip: the turning moment of the program against the sum by hand.
    b = base.Batch([1], 1, 0, (1,), True)
    b.start(zero, 18 * np.array([[math.cos(math.radians(1)), math.sin(math.radians(1)), 0]]), np.zeros(1), np.zeros(1), np.zeros(1))
    b.broken[:] = True
    _, moment = b.forces()
    hand = sum(weathercock().values())
    print(f"turning back from 1 degree of sideslip: {moment[0, 2]:.2f} N m here, {hand:.2f} by hand")
    assert math.isclose(moment[0, 2], hand, rel_tol=0.15), "sideslip"
    b, _, seen = run("cruise and turns", 1, payloads=(1,), nominal=True, trace=True, gusts=(), turns=(), seconds=25)
    ours, theirs = np.mean([x[5][0] for x in seen[-200:]]), sr.cruise(base.ROTOR, 4, b.mass[0], DESIGN["cruise_m_s"], DESIGN["lean_deg"], SPAN, AREA, TOTAL_DRAG, HOT)["electrical_w"]
    print(f"cruise power: {ours:.0f} W here, {theirs:.0f} W in the sizing's formula")
    assert math.isclose(ours, theirs, rel_tol=0.15)
    b, out, _ = run("battery fails in cruise", 1, payloads=(1,), nominal=True, gusts=(), seconds=60)
    v = out["end_speed"][0]
    ratio = b.mass[0] * G / sr.sizing.drag_n(b.mass[0], v, SPAN, AREA, TOTAL_DRAG, HOT)
    print(f"glide: {out['glide_ratio'][0]:.1f} m forwards per metre down here, {ratio:.1f} by hand at {v:.1f} m/s")
    assert math.isclose(out["glide_ratio"][0], ratio, rel_tol=0.2)
    ends = []
    for base.DT in (0.005, 0.0025):
        _, out, _ = run("to cruise and back", 1, nominal=True, seconds=40, change_at=(5, 22))
        ends.append((out["height_loss_m"], out["amps"]))
    base.DT = 0.005
    print("half the time step: height loss", *(np.round(e[0], 2) for e in ends), "m, current", *(np.round(e[1], 1) for e in ends), "A")
    assert np.abs(ends[0][0] - ends[1][0]).max() < 0.3 and np.abs(ends[0][1] / ends[1][1] - 1).max() < 0.05
    print("self-test passed")


# ---------------------------------------------------------------- output

VARIANTS = {"": {}, "cruise at 20 m/s": {"cruise": 20.0}, "fin half as large again": {"fin": 1.5}, "no covers": {"covers": False}, "angle of attack only estimated": {"attack": 3.0}}


def become(variant):
    """Change one thing about the aircraft, or put everything back."""
    v = VARIANTS[variant]
    equip(v.get("fin", 1.0), v.get("covers", True))
    speed = v.get("cruise", DRAWING["design"]["cruise_m_s"])
    put(DESIGN={**DRAWING["design"], "cruise_m_s": speed}, TURN=G * math.tan(math.radians(sr.given("bank_deg"))) / speed)
    wide = v.get("attack")
    IN["spread"]["attack_sensor_deg"] = {**IN["spread"]["attack_sensor_deg"], "value": [-wide, wide] if wide else VANE}


VANE = list(IN["spread"]["attack_sensor_deg"]["value"])


def job(x):
    np.seterr(all="ignore")
    case, variant, blowing, part, n = x
    become(variant)
    b, o, _ = run(case, n, part=part, blowing=blowing)
    o["payload"], o["good"] = b.payload, base.judge(case, o)
    become("")
    return (case, variant, blowing), {k: np.asarray(v, float) for k, v in o.items() if k != "took"}


def survey_km(speed):
    """Survey line at another cruising speed, with the drawn weight and drag, as compact/build.py works it out."""
    held, sensor = sr.CHOICES["parasitic_drag"], size.D["assumptions"]["hanging_sensor_drag_area_m2"]
    sr.CHOICES["parasitic_drag"], size.D["assumptions"]["hanging_sensor_drag_area_m2"] = (TOTAL_DRAG,) * 3 + ("drawn",), {"value": 0.0}
    d = {**DRAWING["design"], "cruise_m_s": speed}
    try:
        return sr.fly(d, body={**sr.aircraft(d["rotor"], d["battery"], d["battery_count"], d["span_m"], d["stall_m_s"]), "mass": CAD["mass"]["total_kg"]})["survey_km"]
    finally:
        sr.CHOICES["parasitic_drag"], size.D["assumptions"]["hanging_sensor_drag_area_m2"] = held, sensor


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--self-test", action="store_true")
    ask.add_argument("--flights", type=int, default=IN["flights"]["value"])
    ask.add_argument("--workers", type=int, default=6)
    say = ask.parse_args()
    self_test()
    if say.self_test:
        return
    began, lot = time.time(), 50
    side = ("cruise and turns", "motor fails in cruise", "battery fails in cruise")
    want = [(c, "", None) for c in base.CASES] + [("hover and land", "", w) for w in (4.0, 8.0, 12.0)] + [(c, "cruise at 20 m/s", None) for c in side]
    want += [(c, v, None) for v in ("fin half as large again", "no covers") for c in ("cruise and turns", "motor fails in cruise", "hover and land")] + [(c, "angle of attack only estimated", None) for c in ("hover and land", "to cruise and back", "cruise and turns")]
    parts, pieces = range(max(1, say.flights // lot)), {}
    with Pool(say.workers) as pool:
        for key, o in pool.imap(job, [(*w, p, min(lot, say.flights)) for w in want for p in parts]):
            pieces.setdefault(key, []).append(o)
    flown = {k: {name: np.concatenate([o[name] for o in v]) for name in v[0]} for k, v in pieces.items()}
    print(f"{sum(len(o['lost']) for o in flown.values())} flights in {time.time() - began:.0f} s")
    report(flown)


def report(flown):
    mark = base.mark
    need = mark("share_of_flights")
    q = lambda o, k, share: float(np.nanquantile(o[k], share)) if np.isfinite(o[k]).any() else float("nan")  # noqa: E731
    row = lambda c, v="", w=None: flown[(c, v, w)]  # noqa: E731
    share = lambda o: float(o["good"].mean())  # noqa: E731
    top = size.D["batteries"][DESIGN["battery"]]["constant_current_a"]
    cock = weathercock()
    lengths = {v: survey_km(v) for v in (18.0, 19.0, 20.0)}
    used = ("compact/flight.py", "compact/flight.json", "compact/drawing.json", "compact/results/cad.json", "compact/design.json", "compact/requirements.json", "winged/flight.py")
    import hashlib
    data = {"inputs": {f: hashlib.sha256((HERE.parent / f).read_bytes()).hexdigest() for f in used}, "flights_each": int(len(row("hover and land")["lost"]) / len(STATES)), "autopilot": {k: getattr(base, k) for k in GAINS}, "weathercock_nm_per_deg": {k: float(v) for k, v in cock.items()}, "survey_km_by_speed": lengths, "cases": []}
    for (case, variant, blowing), o in flown.items():
        data["cases"].append({"case": case, "changed": variant or None, "wind_m_s": blowing or WINDS.get(case), "pass_share": share(o), "pass_share_by_payload": {PAYLOADS[k]: float(o["good"][o["payload"] == k].mean()) for k in STATES}, "out_of_control": int(o["lost"].sum()), "flights": len(o["good"]),
                              "typical_and_worst_1_in_100": {k: [round(q(o, k, 0.5), 3), round(q(o, k, 0.01 if k == "slowest" else 0.99), 3)] for k in o if k not in ("payload", "lost", "landed", "good") and np.isfinite(o[k]).any()}})
    text = {"hover and land": (f"Hover and land, {base.sr.sizing.R['steady_wind_ground_max_m_s']['value']:g} m/s wind at the ground", lambda o: f"drifts {q(o, 'off_m', .5):.1f} m, worst 1 in 100: {q(o, 'off_m', .99):.1f} m", f"within {mark('hold_m'):g} m"),
            "to cruise and back": ("Hover to cruise and back", lambda o: f"loses {q(o, 'height_loss_m', .5):.1f} m of height, worst 1 in 100: {q(o, 'height_loss_m', .99):.1f} m", f"less than {mark('height_loss_m'):g} m"),
            "cruise and turns": ("Cruise and turns in 12 m/s wind, gusts to 15", lambda o: f"longest stall {q(o, 'stall_s', .5):.1f} s typically, worst 1 in 100: {q(o, 'stall_s', .99):.1f} s", f"no stall over {mark('stall_s'):g} s"),
            "motor fails in cruise": ("A motor fails in cruise", lambda o: f"flies on; loses {q(o, 'height_loss_m', .5):.1f} m of height, worst 1 in 100: {q(o, 'height_loss_m', .99):.1f} m", "in control"),
            "battery fails in cruise": ("The battery fails in cruise", lambda o: f"glides; sinks {q(o, 'end_sink', .5):.1f} m/s", "in control"),
            "motor fails in hover or change-over": ("A motor fails in hover or change-over", lambda o: f"parachute has slowed it after falling {q(o, 'opened_after_m', .5):.0f} m, worst 1 in 100: {q(o, 'opened_after_m', .99):.0f} m", f"within {mark('parachute_height_m'):g} m")}
    out = ["# Flight simulation of the compact winged drone", "", "Generated by `compact/flight.py`; do not edit. Every figure is simulated. No real aircraft of this kind has been compared with it.", "",
           f"{data['flights_each']} flights with each of two payload states: {', '.join(PAYLOADS)}. A case passes if at least {need:.0%} of flights do.", "", "| Case | Typical and worst | Needed | Flights that pass | Out of control | |", "|---|---|---|---:|---:|---|"]
    for case, (name, words, needed) in text.items():
        o = row(case)
        out.append(f"| {name} | {words(o)} | {needed} | {100 * share(o):.1f}% | {int(o['lost'].sum())} of {len(o['lost'])} | {'passes' if share(o) >= need else '**FAILS**'} |")
    amps, stuck = max(q(row(c), "amps", 0.99) for c in base.NORMAL), max(q(row(c), "stuck_s", 0.99) for c in base.NORMAL)
    out += ["", f"Battery current in normal flight, highest one-second average, worst 1 in 100: {amps:.0f} A of {top:g} A. Longest time a motor sat at full power: {stuck:.1f} s. Wind from any side in hover: {int(row('wind from any side')['lost'].sum())} of {len(row('wind from any side')['lost'])} out of control.", "",
            "## Faster cruise", "", "| Case | At 18 m/s | At 20 m/s |", "|---|---:|---:|"] + [f"| {text[c][0]} | {100 * share(row(c)):.1f}% | {100 * share(row(c, 'cruise at 20 m/s')):.1f}% |" for c in ("cruise and turns", "motor fails in cruise", "battery fails in cruise")]
    out += [f"| Survey line, km | {lengths[18.0]:.0f} | {lengths[20.0]:.0f} |", "", "## Holding still in different winds", "", "| Wind at 10 m, m/s | Gusts to, m/s | Typical drift, m | Worst 1 in 100, m | Flights within 2 m | Touchdown, worst 1 in 100, m/s |", "|---:|---:|---:|---:|---:|---:|"]
    for w in (4.0, 8.0, None, 12.0):
        o = row("hover and land", "", w)
        out.append(f"| {w or LANDING:g} | {(w or LANDING) * 1.25:.1f} | {q(o, 'off_m', .5):.1f} | {q(o, 'off_m', .99):.1f} | {100 * share(o):.1f}% | {q(o, 'touch_speed', .99):.1f} |")
    out += ["", f"The stress test allows a touchdown at 3 m/s. {LANDING:g} m/s at 10 m goes with the limit of {base.sr.sizing.R['steady_wind_ground_max_m_s']['value']:g} m/s at the ground.", "", "## Is the fin large enough?", "", "How strongly each surface turns the nose back into the air at 18 m/s, N m per degree of sideslip. Below zero works against it.", "", "| Surface | N m per degree |", "|---|---:|"]
    out += [f"| {k} | {v:+.2f} |" for k, v in cock.items()] + [f"| **All together** | **{sum(cock.values()):+.2f}** |", "", "| Flights that pass | As drawn | Fin half as large again | Without covers |", "|---|---:|---:|---:|"]
    for c in ("cruise and turns", "motor fails in cruise", "hover and land"):
        out.append(f"| {text[c][0]} | " + " | ".join(f"{100 * share(row(c, v)):.1f}%" for v in ("", "fin half as large again", "no covers")) + " |")
    out += ["", "## Without an angle-of-attack sensor", "", "The autopilot here reads the angle at which the air meets the wing, within 1 degree. The drawing has no such sensor. If the angle is only estimated, within 3 degrees:", "", "| Flights that pass | With the sensor | Estimated |", "|---|---:|---:|"]
    out += [f"| {text[c][0]} | {100 * share(row(c)):.1f}% | {100 * share(row(c, 'angle of attack only estimated')):.1f}% |" for c in ("hover and land", "to cruise and back", "cruise and turns")]
    low = row("motor fails low")
    out += ["", "## If a motor fails below 30 m", "", f"The parachute is fired all the same. The aircraft lands {q(low, 'thrown_m', .5):.0f} m away typically, {q(low, 'thrown_m', .99):.0f} m in the worst 1 in 100, at {q(low, 'touch_speed', .5):.0f} m/s, most of it sideways with the wind.", "", "![Results](flight.svg)", "", "## What this rests on", "",
            "- The autopilot is a simple one written for this test, tuned on other random flights than these. PX4 would need its own tuning.",
            f"- Both ailerons must be able to go up {base.SPOIL[0]:.0f} degrees together, to spoil lift between hover and cruise, and motors must report their speed.",
            "- The drag of the body is the drawing's hand estimate. The covers and pod are treated as small wings for sideways air; no wind tunnel has seen them.", "- Left out: rotor wash on wing, tail and covers, sensor noise beyond airspeed, angle of attack and wind, blade flapping, bending of the airframe.",
            "- The wing beyond its stall follows a published formula, checked against measurements only at 90 degrees.", "- The parachute's opening time is a guess; the maker says only that it opens within 25 to 30 m."]
    folder = HERE / "results"
    (folder / "flight.json").write_text(json.dumps(data, indent=1).replace("NaN", "null") + "\n")
    page = "\n".join(out) + "\n"
    (folder / "flight.md").write_text(page)
    print(page)
    chart(flown, folder / "flight.svg")


def chart(flown, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams["svg.hashsalt"] = "flight"
    blue = "#2563eb"
    fig, (a, b, c) = plt.subplots(1, 3, figsize=(15, 4.4))
    _, _, seen = run("to cruise and back", 1, payloads=(1,), nominal=True, trace=True)
    t = [x[0] for x in seen]
    for k, scale, shade, word in ((4, 1, blue, "airspeed, m/s"), (3, 1, "#0f172a", "nose-up angle, deg"), (5, 0.01, "#ea580c", "motor power, 100 W")):
        a.plot(t, [x[k][0] * scale for x in seen], color=shade, label=word)
    a.set(title="Hover to cruise and back, calm air", xlabel="seconds", ylim=(0, 40))
    a.legend(frameon=False, loc="upper center")
    for w, shade in ((4.0, "#cbd5e1"), (8.0, "#94a3b8"), (None, blue), (12.0, "#0f172a")):
        off = np.sort(flown[("hover and land", "", w)]["off_m"])
        b.plot(off, 100 * np.arange(1, len(off) + 1) / len(off), color=shade, label=f"{w or LANDING:g} m/s wind")
    b.axvline(base.mark("hold_m"), color="black", ls="--", lw=1)
    b.set(title="Hover: how far it drifts", xlabel="furthest drift in a flight, m", ylabel="% of flights", xlim=(0, 6), ylim=(0, 101))
    b.legend(frameon=False)
    low = flown[("motor fails low", "", None)]
    c.scatter(low["fell_from_m"], low["thrown_m"], s=5, color=blue, alpha=0.5, lw=0)
    c.set(title="Motor fails low: where it comes down", xlabel="height when it failed, m", ylabel="distance from there, m", ylim=(0, None))
    for x in (a, b, c):
        x.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, metadata={"Date": None})


if __name__ == "__main__":
    main()
