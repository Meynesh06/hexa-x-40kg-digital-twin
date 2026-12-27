#!/usr/bin/env python3
"""Stress test of the compact winged drone as drawn by compact/build.py.

    P=/Applications/FreeCAD.app/Contents/Resources/bin/python
    $P compact/stress.py --self-test     known answers, a second solver (CalculiX) and hand checks
    $P compact/stress.py                 every load case on a fine and a finer mesh

Writes compact/results/stress.json, stress.md and stress.svg. Loads: compact/stress.json. Strengths: winged/stress.json.

The solver and the way a model builds itself from a drawing are winged/stress.py, used unchanged. Only what differs is here:
- all three legs slide on foam, so the foam sets their push and not the springiness of the frame;
- streamlined covers and the foam have weight but carry nothing.
The legs are modelled fully out, when a sideways push has its longest lever.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import argparse  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "winged"))
import stress as base  # noqa: E402  (before the drawing, which puts its own numbers into the shared formulas)

_spec = importlib.util.spec_from_file_location("compact_build", HERE / "build.py")
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)
sb.shared_rotors = sb.sr
assert np.allclose(base.UP, np.array(sb.UP)), "another rotor lean than the 21 kg drone's"

IN = json.loads((HERE / "stress.json").read_text())
base.IN = {**base.IN, "loads": IN["loads"]}
base.use(sb)
G = 9.80665
base.SIZE = {"coarse": base.SIZE["finer"], "finer": {"fitting": 2.5, "pod": 7.0, "wing": 10.0, "seat": 4.5}}      # starts from the 21 kg drone's finer mesh
COVERS = tuple(n for side in ("front_left", "front_right") for n in (f"leg_fairing_upper_{side}", f"leg_fairing_lower_{side}", f"leg_fairing_floor_{side}", f"leg_foam_{side}")) + \
    ("leg_foam_tail", "leg_plate_tail", "fairing_post_rear_left", "fairing_post_rear_right", "pod_nose", "pod_tail", "sensor_nose", "sensor_tail", "parachute_fairing", "parachute_fairing_lid")
base.WEIGHT_ONLY = base.WEIGHT_ONLY + COVERS
base.LABELS.update({"leg_guide": "leg guides", "leg_piston": "leg pistons and collars", "leg_collar": "leg pistons and collars", "patch": "patches under the wing", "spar_sleeve": "spar sleeves"})
SHORT = {"hard pull-up in cruise": "pull-up", "full thrust": "thrust", "full thrust, one motor stopped": "motor stopped", "tailplane at full deflection": "tailplane", "fin at full deflection": "fin", "normal landing": "normal landing",
         "hard landing on all legs": "hard landing", "hard landing on one front leg": "one leg", "one front leg, drifting inwards": "one leg, in", "one front leg, drifting forwards": "one leg, forwards",
         "both front legs, drifting forwards": "both, forwards", "tail first": "tail first", "tail first, drifting backwards": "tail, backwards", "parachute opening": "parachute opens", "parachute landing": "parachute lands", "lifted by the wing tips": "lifted"}


def read_drawing():
    """The drawing, balanced by its own script, with half the usual facets on the wing."""
    usual = sb.seven.section.__defaults__
    sb.seven.section.__defaults__ = (usual[0], base.FACETS)
    try:
        places, mass = sb.balanced()
    finally:
        sb.seven.section.__defaults__ = usual
    kit = sb.kit
    missing = [n for n in COVERS if n not in kit.PARTS]
    assert not missing, f"no such covers: {missing}"
    return {"parts": dict(kit.PARTS), "joints": [(a, b, kind) for a, b, kind, _ in kit.INTENDED], "mass": mass, "ground": places["ground"], "hubs": {k: list(v) for k, v in sb.HUBS.items()}, "places": places}


def foam_peak(kg, speed, travel_mm):
    """Highest push of a leg's foam, N, if stopping this mass just uses its travel in a hard landing with the rotors stopped."""
    return kg * G * (1 + speed ** 2 / (2 * G * travel_mm / 1000)) / IN["legs"]["foam_evenness"]["value"]


class Frame(base.Frame):
    """The 21 kg test's frame, with this drone's landings."""

    def tail_share(self):
        """Part of the weight that the tail foot takes when nothing turns."""
        ahead = {n: (np.mean([self.model.x[k] for k in self.feet[f"foot {n}"]], 0) - self.centre) @ base.LEVEL for n in ("front_left", "tail")}
        return ahead["front_left"] / (ahead["front_left"] - ahead["tail"])

    def peak(self, foot):
        """Highest push of one leg's foam, N. The front pair and the tail each stop their share of the weight."""
        hard, tail = base.load("hard_landing_m_s"), self.tail_share()
        return foam_peak(tail * self.kg, hard, sb.cad("tail_leg_travel_mm")) if "tail" in foot else foam_peak((1 - tail) * self.kg / 2, hard, sb.cad("leg_travel_mm"))

    def felt(self, shares):
        """The mass, kg, that a push with these shares has to stop, counting how the aircraft turns."""
        ways, total, feet = {"up": base.UP, "ahead": base.LEVEL, "left": base.LEFT}, np.zeros(6), []
        for k, v in shares.items():
            foot, word = k.rsplit(" ", 1)
            for node in self.feet[foot]:
                x, push = self.model.x[node], v / len(self.feet[foot]) * ways[word]
                total += np.r_[push, np.cross(x, push)]
                feet.append((x, push))
        a = np.linalg.solve(self.model.inertia_matrix, -total)
        return 1 / sum(push @ (a[:3] + np.cross(a[3:], x / 1000)) for x, push in feet)

    def landing(self, shares, speed):
        """Each foot pushes with its foam. A sideways push goes with it in the proportion that shares gives."""
        up = {k: v for k, v in shares.items() if k.endswith(" up")}
        level = 1 if speed >= base.load("hard_landing_m_s") else IN["legs"]["foam_start"]["value"]
        case, push = np.zeros(len(base.BASIS)), {k.rsplit(" ", 1)[0]: level * self.peak(k) for k in up}
        for k, v in shares.items():
            foot = k.rsplit(" ", 1)[0]
            case[base.COLUMN[k]] = push[foot] * v / up[f"{foot} up"]
        # How far the foam goes in: the energy of the mass a foot stops, over the foam's average push.
        whole, used = len(up) == 3, {}
        felt = None if whole else self.felt({k: v / sum(up.values()) for k, v in shares.items()})
        for foot, n in push.items():
            stopped = (self.tail_share() if "tail" in foot else (1 - self.tail_share()) / 2) * self.kg if whole else felt / len(up)
            used[foot] = 1000 * 0.5 * stopped * speed ** 2 / (IN["legs"]["foam_evenness"]["value"] * n)
        total = sum(push.values())
        return case, {"push_n": total, "g": total / (self.kg * G), "front_foam_mm": max((v for k, v in used.items() if "front" in k), default=None), "tail_foam_mm": used.get("foot tail"), "gives_mm": None, "clear_mm": None}

    def cases(self):
        out, notes = super().cases()
        side, hard = base.load("side_share"), base.load("hard_landing_m_s")
        more = {"one front leg, drifting inwards": {"foot front_left up": 1.0, "foot front_left left": -side}, "one front leg, drifting forwards": {"foot front_left up": 1.0, "foot front_left ahead": -side},
                "both front legs, drifting forwards": {"foot front_left up": 0.5, "foot front_right up": 0.5, "foot front_left ahead": -side / 2, "foot front_right ahead": -side / 2},
                "tail first": {"foot tail up": 1.0}, "tail first, drifting backwards": {"foot tail up": 1.0, "foot tail ahead": side}}
        for name, shares in more.items():
            out[name], notes[name] = self.landing(shares, hard)
        return {k: out[k] for k in SHORT}, notes


base.read_drawing, base.Frame = read_drawing, Frame


def self_test():
    with tempfile.TemporaryDirectory() as folder:
        assert all(r["pass"] for r in base.fea.validate(Path(folder)))        # known answers and a second solver
        f = Frame(Path(folder), "coarse").solve()
    kg = -f.model.inertia_matrix[2, 2]
    cases, _ = f.cases()
    left = np.abs(f.model.reactions @ np.array(list(cases.values())).T).max(1)
    print(f"weight in the model {kg:.3f} kg, drawing {f.kg:.3f} kg; left over on the support {left[:3].max():.2g} N, {left[3:].max():.2g} N mm")
    assert math.isclose(kg, f.kg, rel_tol=1e-3) and left[:3].max() < 0.5 and left[3:].max() < 100

    def ends(tube):
        """Moment, place and direction inwards of every beam end of a tube."""
        first, count, _ = f.tubes[tube]
        return [(f.model.beam_forces(b)[e], f.model.x[f.model.beams[b][e]]) for b in range(first, first + count) for e in (0, 1)]
    # Rear of the boom at full thrust, by hand: thrust less what motor, mount, sleeve and tube need to speed up, times the arm to the saddle.
    c = cases["full thrust"]
    a, x0 = 4 * c[0] * base.UP / kg, f.items["saddle_left_rear"]["at_mm"][0]
    root = min((x for _, x in ends("boom_left")), key=lambda x: abs(x[0] - x0))
    hand = np.cross(np.array(f.draw["hubs"]["rear_left"]) - root, c[0] * base.UP)
    for n in ("motor_rear_left", "mount_rear_left", "fairing_post_rear_left"):
        hand -= np.cross(np.array(f.items[n]["at_mm"]) - root, f.items[n]["kg"] * f.scale * a)
    outside = min(x[0] for _, x in ends("boom_left"))                     # the bare tube behind the saddle
    bare = f.items["boom_left"]["kg"] * f.scale * (root[0] - outside) / f.axis["boom_left"][2]
    hand -= np.cross(np.array([(outside - root[0]) / 2, 0, 0]), bare * a)
    got = min((np.linalg.norm(m[4:] @ c) for m, x in ends("boom_left") if np.allclose(x, root)), key=lambda v: abs(v - abs(hand[1])))
    print(f"boom at the rear saddle, full thrust: {got / 1000:.1f} N m here, {abs(hand[1]) / 1000:.1f} by hand")
    assert math.isclose(got, abs(hand[1]), rel_tol=0.08)
    # Wing in the pull-up: lift beyond a place on the outer spar less the weight it carries there. The two spar tubes meet end to end over a
    # sleeve, so the hand figure is taken where the tube itself is loaded most, just outside the joint, and not at the joint.
    c, g = cases["hard pull-up in cruise"], base.load("pull_up_g") * G
    got, y0 = max(((np.linalg.norm(m[4:] @ c), x[1]) for m, x in ends("spar_left")), key=lambda q: q[0])
    lift = c[base.COLUMN["lift"]]
    hand = sum(lift * share * (y - y0) for _, share, y in f.lift_at if y > y0) - sum(m * g * (p[1] - y0) for _, m, p in f.points if p[1] > y0)
    print(f"wing at {y0:.0f} mm out in the pull-up: {got / 1000:.2f} N m here, {hand / 1000:.2f} by hand")
    assert math.isclose(got, hand, rel_tol=0.08)
    # One leg by hand: 3 kg stopped from 3 m/s in 150 mm with 65% evenness. 29.42 N x (1 + 9 / 2.942) = 119.4 N; / 0.65 = 183.7.
    assert math.isclose(foam_peak(3, 3, 150), 183.7, rel_tol=0.002), foam_peak(3, 3, 150)
    # A push straight through the balance point has to stop the whole aircraft; one to the side less.
    whole = f.felt({"foot front_left up": (1 - f.tail_share()) / 2, "foot front_right up": (1 - f.tail_share()) / 2, "foot tail up": f.tail_share()})
    one = f.felt({"foot front_left up": 1.0})
    print(f"mass felt: level landing {whole:.2f} kg of {f.kg:.2f}, one front leg {one:.2f}")
    assert math.isclose(whole, f.kg, rel_tol=0.02) and one < 0.8 * f.kg
    # The leg's sideways bending at the clamp, by hand: the push times its lever down to the foot.
    c = cases["hard landing on one front leg"]
    side = abs(c[base.COLUMN["foot front_left left"]])
    foot = f.model.x[f.feet["foot front_left"][0]]
    got, at = max(((np.linalg.norm(m[4:] @ c), x) for m, x in ends("leg_guide_front_left")), key=lambda q: q[0])
    lever = (at - foot) @ base.UP
    print(f"front leg, one-leg landing: {got / 1000:.1f} N m in the guide here, {side * lever / 1000:.1f} by hand")
    assert math.isclose(got, side * lever, rel_tol=0.12)
    print("self-test passed")
    return f


def report(fine, coarse, f, notes, cases, modes):
    kind, lowest = base.kind_of, base.lowest
    worst, before = lowest(fine, lambda r: kind(r["part"])), lowest(coarse, lambda r: kind(r["part"]))
    flying = lowest([r for r in fine if r["case"] in base.FLIGHT], lambda r: kind(r["part"]))
    by_case, table = lowest(fine, lambda r: r["case"]), lowest(fine, lambda r: (kind(r["part"]), r["case"]))
    order = sorted(worst, key=lambda k: worst[k]["reserve"])
    weak = [k for k in order if worst[k]["reserve"] < 1]
    unsettled = [k for k in order if not 0.75 < worst[k]["reserve"] / before[k]["reserve"] < 1.33]
    turns = base.rpm()
    shake = [m for m in modes if m["motors_share"] > 0.2 and any(lo / 1.15 <= m["hz"] <= hi * 1.15 for lo, hi in turns.values())]
    joints = f.joints(cases)
    used = ("compact/stress.json", "compact/stress.py", "compact/build.py", "compact/drawing.json", "compact/design.json", "compact/requirements.json", "compact/sizing.py", "winged/stress.py", "winged/stress.json", "winged/build.py", "cad/rev5/fea.py")
    data = {"inputs": {p: sb.kit.sha256(p) for p in used}, "weight_kg": f.kg, "score": worst[order[0]]["reserve"], "weak_kinds": len(weak), "kinds": len(order), "worst_by_kind": worst, "worst_by_kind_first_mesh": {k: v["reserve"] for k, v in before.items()},
            "reserve_by_kind_and_case": {k: {c: table[k, c]["reserve"] for c in cases if (k, c) in table} for k in order}, "not_settled_between_meshes": unsettled, "worst_in_flight": flying, "worst_by_case": by_case,
            "landings": notes, "natural_frequencies": modes, "rotor_turns_a_second": turns, "close_to_rotor_speed": shake, "joints": joints, "unknowns": f.model.unknowns}
    folder = HERE / "results"
    (folder / "stress.json").write_text(json.dumps(base.tidy(data), indent=1) + "\n")
    out = ["# Stress test of the compact winged drone as drawn", "", "Generated by `compact/stress.py`; do not edit. Calculated only; nothing has been tested by hand or in the air.", "",
           f"**Reserve = strength / ({base.FACTOR:g} x stress). Below 1 fails.** {len(weak)} of {len(order)} kinds of part fall below 1 somewhere. The lowest is the {order[0]}, at {worst[order[0]]['reserve']:.2f}. Weight {f.kg:.2f} kg, the worst case.", "",
           "| Part | Lowest reserve | In | Stress and strength, MPa | Lowest in flight | First mesh |", "|---|---:|---|---:|---:|---:|"]
    for k in order:
        r, b = worst[k], "**" if worst[k]["reserve"] < 1 else ""
        air = flying[k]["reserve"]
        out.append(f"| {k} | {b}{r['reserve']:.2f}{b} | {r['case']}, {r['kind']} | {r['stress_mpa']:.0f} of {r['strength_mpa']:.0f} | {'over 10' if air > 10 else format(air, '.2f')} | {before[k]['reserve']:.2f} |")
    out += ["", "## By load case", "", "| Case | Weakest part | Reserve | Kinds of part below 1 |", "|---|---|---:|---:|"]
    for c in cases:
        r = by_case[c]
        out.append(f"| {c} | {kind(r['part'])} | {r['reserve']:.2f} | {len({kind(q['part']) for q in fine if q['case'] == c and q['reserve'] < 1})} |")
    out += ["", "## Every part in every case", "", "| Part | " + " | ".join(SHORT[c] for c in cases) + " |", "|---|" + "---:|" * len(cases)]
    for k in order:
        cells = [table[k, c]["reserve"] if (k, c) in table else None for c in cases]
        out.append(f"| {k} | " + " | ".join("" if v is None else f"**{v:.2f}**" if v < 1 else "over 10" if v > 10 else f"{v:.1f}" for v in cells) + " |")
    if unsettled:
        out += ["", f"Not settled: the figure for {' and '.join(unsettled)} changes by more than a third between the two meshes, so take it as a sign, not as a number."]
    area = {"foot front_left": math.pi / 4 * sb.cad("leg_guide_tube_mm")[1] ** 2, "foot tail": sb.kit.PARTS["leg_foam_tail"]["shape"].Volume / (sb.kit.PARTS["leg_foam_tail"]["shape"].BoundBox.ZLength / math.cos(sb.LEAN))}
    room = {"front": sb.cad("leg_travel_mm"), "tail": sb.cad("tail_leg_travel_mm")}
    foam = lambda v, end: "-" if v[f"{end}_foam_mm"] is None else f"{v[f'{end}_foam_mm']:.0f}" + (" **too far**" if v[f"{end}_foam_mm"] > room[end] + 0.5 else "")  # noqa: E731
    out += ["", "In the parachute landing only the pod, its hangers and the tube and saddles that hold them are judged; the legs may break.", "", "## Landing", "",
            f"The foam must be chosen for these pushes: {f.peak('foot front_left'):.0f} N in each front leg, about {f.peak('foot front_left') / area['foot front_left']:.2f} MPa, and {f.peak('foot tail'):.0f} N at the tail, about {f.peak('foot tail') / area['foot tail']:.2f} MPa. "
            f"There is room for {room['front']:g} mm in front and {room['tail']:g} at the tail.", "",
            "| Landing | Push on the legs, N | Deceleration, g | Front foam used, mm | Tail foam used, mm |", "|---|---:|---:|---:|---:|"]
    out += [f"| {k} | {v['push_n']:.0f} | {v['g']:.1f} | {foam(v, 'front')} | {foam(v, 'tail')} |" for k, v in notes.items()]
    out += ["", "## Vibration", "", f"Rotors turn {turns['cruise'][0]:.0f} to {turns['cruise'][1]:.0f} times a second in cruise and {turns['hover'][0]:.0f} to {turns['hover'][1]:.0f} in hover. Natural frequencies within 15% of that in which the motors move:", ""]
    out += [f"- {m['hz']:.1f} Hz: {m['moves_most']} moves most, the motors {100 * m['motors_share']:.0f}% as much" for m in shake] or ["- none"]
    out += ["", "All of them below 60 Hz, with how far the motors move against the place that moves most: " + ", ".join(f"{m['hz']:.1f} ({100 * m['motors_share']:.0f}%)" for m in modes) + ".",
            "", "## What the joints must carry", "", "Largest force and moment, with the safety factor, leaving out the parachute landing. No bolts are drawn yet.", "", "| Joint | Force, N | In | Moment, N m | In |", "|---|---:|---|---:|---|"]
    best = {}
    for j in joints:
        q = best.setdefault((kind(j["a"]), kind(j["b"])), dict(j))
        for w, case in (("force_n", "force_case"), ("moment_nm", "moment_case")):
            if j[w] > q[w]:
                q[w], q[case] = j[w], j[case]
    out += [f"| {a} to {b} | {q['force_n']:.0f} | {q['force_case']} | {q['moment_nm']:.0f} | {q['moment_case']} |" for (a, b), q in sorted(best.items(), key=lambda x: -x[1]["force_n"]) if q["force_n"] > 100 or q["moment_nm"] > 10]
    out += ["", "![Reserves](stress.svg)", "", "## What this rests on", "",
            "- **Printed parts, skins, ribs and glue use assumed strengths,** marked in `winged/stress.json`. A real figure could move these reserves by a third or more.",
            "- Skins and ribs are cloth over foam, treated as an even material. That is pessimistic for bending across the wall: by hand, up to about 3 times. A cloth part between 0.3 and 1 may therefore hold; one below 0.3 would not.",
            "- The outer wing's skin, the tail's skin and all streamlined covers are counted as weight only, so **the lighter cloth of the outer wing and tail is not tested here.**",
            "- The legs are modelled fully out and locked. Jamming of the slide under a sideways push is not modelled.",
            "- The foam's push is what the landing needs, not a measured curve.",
            "- Linear: a reserve of 0.1 means redesign, not how it breaks. Stresses within 2 mm of sharp inside corners are left out.",
            "- Not checked: crushing of tube walls under clamps, bolts, buckling of skins, fatigue, propellers."]
    page = "\n".join(out) + "\n"
    (folder / "stress.md").write_text(page)
    print(page)
    base.chart(order, worst, flying, folder / "stress.svg")


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("--self-test", action="store_true")
    say, began = ask.parse_args(), time.time()
    f = self_test()
    first, _, _ = f.check()
    print(f"first mesh done, {time.time() - began:.0f} s", flush=True)
    if say.self_test:
        return
    drawing = f.draw
    del f
    with tempfile.TemporaryDirectory() as folder:
        f = Frame(Path(folder), "finer", drawing).solve()
    fine, cases, notes = f.check()
    report(fine, first, f, notes, cases, f.vibration())
    print(f"{time.time() - began:.0f} s")


if __name__ == "__main__":
    main()
