#!/usr/bin/env python3
"""The autoresearch loop for the frame: one idea, one changed drawing, the same exam every time, keep it or undo it.

    P=/Applications/FreeCAD.app/Contents/Resources/bin/python
    $P winged/loop.py start            copy the present drawing to winged/loop/ and score it
    $P winged/loop.py try "the idea"   score winged/loop/trial/, then keep it as winged/loop/best/ or undo it
    $P winged/loop.py final            the best one: finer mesh, landings the loop never scored, vibration
    $P winged/loop.py --self-test      shows that cheats are refused

Score: the lowest reserve of any part in any load case of winged/stress.py. A trial is kept only if the score rises, or stays level while the
other weak parts improve, and nothing that passed before fails now: 15 drawing checks, guards.py, weight, and every part that was strong enough.
The exam is not in the trial's hands: the checks below are taken from the original drawing script and put into the trial before it is run, and
limits, chosen motors, battery, span and lean, bought weights and all locked files must be unchanged.
"""
import sys

sys.path.append("/Applications/FreeCAD.app/Contents/Resources/lib")
import FreeCAD  # noqa: E402,F401  (first, because it clears what was defined before it)

import ast  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guards  # noqa: E402
import numpy as np  # noqa: E402
import stress  # noqa: E402

BOX = HERE / "loop"
FILES = ("shared_build.py", "shared_design.json")
LOCKED = [f"winged/{n}" for n in ("stress.py", "stress.json", "guards.py", "loop.py", "shared_build.py", "shared_design.json", "shared_rotors.py", "sizing.py", "build.py", "design.json", "requirements.json")] + ["cad/rev5/fea.py", "cad/rev5/build.py", "design/parts.json"]
EXAM = ("check", "tip_over", "free", "tube_stress", "spar_stress", "target", "along")      # functions the trial must take from the original
FIXED = ("battery_mm", "backup_battery_mm", "parachute_mm", "parachute_way_mm", "lift_motor_mm", "servo_mm", "undrawn_kg", "antenna_places_mm")
GOAL = 1.1
sha = stress.sb.kit.sha256


def pieces(sb, places):
    """Longest side of each piece the aircraft is carried in, for any shape of leg. In place of the original, which knows only tube legs."""
    kit, b = sb.kit, sb.kit.BOXES
    size = lambda names: float((np.max([b[n][1] for n in names], 0) - np.min([b[n][0] for n in names], 0)).max())  # noqa: E731
    a, c = places["booms"]["left"]
    c = max(c, sb.HUBS["front_left"].x + sb.cad("lift_motor_mm")[0] / 2 * math.cos(sb.LEAN))
    out = {"wing centre": size(["wing_skin_centre"]), "left wing with its spar": size(["wing_skin_left", "spar_left"]), "right wing with its spar": size(["wing_skin_right", "spar_right"]),
           "boom with its motors, propellers off": c - a, "tail with its tube": size(["backbone_rear", "tailplane"]), "pod": size([n for n in kit.PARTS if n.startswith("pod") and "hanger" not in n])}
    for end in ("front_left", "front_right", "tail"):
        x = np.array([list(v.Point) for n, p in kit.PARTS.items() if n.startswith(("leg", "foot")) and end in n for v in p["shape"].Vertexes])
        out[f"leg {end}"] = float(max(np.linalg.norm(x - q, axis=1).max() for q in x))
    return out


def load(folder):
    """The drawing script of a folder, with the original's checks put into it."""
    spec = importlib.util.spec_from_file_location(f"drawing_{folder.name}", folder / "shared_build.py")
    sb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sb)
    source = (HERE / "shared_build.py").read_text()
    for f in ast.parse(source).body:
        if isinstance(f, ast.FunctionDef) and f.name in EXAM:
            exec(compile(ast.Module([f], []), "winged/shared_build.py", "exec"), sb.__dict__)
    sb.pieces = lambda places: pieces(sb, places)
    material, usual = stress.property_of, dict(stress.sb.seven.MATERIALS)

    class Weights(dict):
        def __missing__(self, key):
            return material(key, "density_kg_m3")
    sb.seven.MATERIALS = Weights(usual)
    sb.seven.group = stress.kind_of
    return sb


def tampered(sb, folder, drawing):
    """What a trial changed that is not its to change."""
    old, new = (json.loads((p / "shared_design.json").read_text()) for p in (HERE, folder))
    out = [f"{k} in shared_design.json" for k in ("design", "targets") if old[k] != new[k]]
    out += [f"{k} in shared_design.json" for k in FIXED if old["cad"][k] != new["cad"].get(k)]
    bought = {n: (p["shape"].Volume, sb.seven.MASS.get(n)) for n, p in drawing["parts"].items() if p["material"] is None}
    first = json.loads((BOX / "bought.json").read_text())
    now = {n: [round(v, 1), *(round(x, 5) for x in m)] for n, (v, m) in bought.items()}
    out += [f"bought part {n}" for n in sorted(set(first) | set(now)) if first.get(n) != now.get(n)]
    return out, now


def as_drawn():
    """The drawing in full detail, for the checks; the stress test uses a simpler wing outline."""
    usual, stress.FACETS = stress.FACETS, 26
    try:
        return stress.read_drawing()
    finally:
        stress.FACETS = usual


def exam(folder, size="coarse"):
    """Draw, check, guard and stress-test one drawing."""
    began = time.time()
    sb = load(folder)
    stress.use(sb)
    kit = sb.kit
    drawing = as_drawn()
    if (BOX / "bought.json").exists():
        cheats, _ = tampered(sb, folder, drawing)
        if cheats:
            return {"refused": "changed what is locked: " + ", ".join(cheats[:6])}, None
    joints = kit.measure_joints()
    overlaps, _ = kit.measure_overlaps()
    rows, more = sb.check(drawing["mass"], joints, overlaps, drawing["places"])
    touching = [f"{j['a']} - {j['b']}" for j in joints if j["contact_area_mm2"] <= 0]
    if touching:
        return {"refused": "do not touch: " + ", ".join(touching[:6])}, None
    parts, mass = dict(kit.PARTS), drawing["mass"]
    simple = stress.read_drawing()
    with tempfile.TemporaryDirectory() as work:
        f = stress.Frame(Path(work), size, simple).solve()
    found, cases, notes = f.check()
    guard = guards.check(parts, joints, mass, notes)
    worst = stress.lowest(found, lambda r: stress.kind_of(r["part"]))
    kinds = {k: worst[k] for k in sorted(worst, key=lambda k: worst[k]["reserve"])}
    low = min(r["reserve"] for r in kinds.values())
    return {"score": low, "shortfall": sum(max(0.0, math.log(GOAL / r["reserve"])) for r in kinds.values()), "kg": mass["worst_case_kg"], "kinds": kinds,
            "checks": [[a, b, c, bool(ok)] for a, b, c, ok in rows], "guards": [[a, b, c, bool(ok)] for a, b, c, ok in guard], "landings": notes, "seconds": time.time() - began}, (f, found, cases)


def verdict(new, best):
    """Keep it or not, and why."""
    if "refused" in new:
        return False, new["refused"]
    broken = [a for a, _, _, ok in new["checks"] if not ok]
    was = {a for a, _, _, ok in best["guards"] if not ok}
    now = {a for a, _, _, ok in new["guards"] if not ok}
    weaker = [k for k, r in new["kinds"].items() if r["reserve"] < 1 and best["kinds"].get(k, {"reserve": 9})["reserve"] >= 1]
    if broken:
        return False, "fails a drawing check: " + "; ".join(broken)
    if now - was:
        return False, "fails a guard that passed: " + "; ".join(sorted(now - was))
    if weaker:
        return False, "made too weak: " + ", ".join(weaker)
    rise = new["score"] / best["score"]
    if rise > 1.01:
        return True, f"lowest reserve up from {best['score']:.3f} to {new['score']:.3f}"
    if rise > 0.99 and (new["shortfall"] < best["shortfall"] - 0.02 or len(now) < len(was)):
        return True, f"lowest reserve level at {new['score']:.3f}, " + (f"guards failed {len(was)} to {len(now)}, " if len(now) < len(was) else "") + f"total shortfall {best['shortfall']:.2f} to {new['shortfall']:.2f}"
    return False, f"no gain: lowest reserve {best['score']:.3f} to {new['score']:.3f}, shortfall {best['shortfall']:.2f} to {new['shortfall']:.2f}"


def show(r):
    if "refused" in r:
        return print("REFUSED", r["refused"])
    print(f"score {r['score']:.3f}  shortfall {r['shortfall']:.2f}  {r['kg']:.2f} kg  {r['seconds']:.0f} s")
    for k, q in list(r["kinds"].items())[:14]:
        print(f"  {q['reserve']:7.3f}  {k}: {q['part']}, {q['case']}, {q['kind']}, {q['stress_mpa']:.0f} of {q['strength_mpa']:.0f} MPa at {q['at_mm']}")
    for name in ("checks", "guards"):
        for a, b, c, ok in r[name]:
            if not ok:
                print(f"  FAILS {name[:-1]}: {a}: {b[:700]}")
    print("  landings", {k: f"{v['g']:.1f} g, {v['push_n']:.0f} N, gives {v['gives_mm']:.0f}, clear {v['clear_mm']:.0f}" for k, v in r["landings"].items()})


def tidy(x):
    return stress.tidy(x)


def read_log():
    return json.loads((BOX / "log.json").read_text())


def locked():
    return {p: sha(p) for p in LOCKED}


def write_log(log):
    (BOX / "log.json").write_text(json.dumps(tidy(log), indent=1) + "\n")
    out = ["# Log of the frame loop", "", "Generated by `winged/loop.py`; do not edit. Score: lowest reserve of any part in any case; the goal is " + f"{GOAL:g}.", "",
           "| Try | Idea | Lowest reserve | Weakest part | Kinds below 1 | Worst-case kg | Kept | Why |", "|---:|---|---:|---|---:|---:|---|---|"]
    for e in log["tries"]:
        r = e["result"]
        if "refused" in r:
            out.append(f"| {e['n']} | {e['idea']} | | | | | no | {e['why']} |")
        else:
            out.append(f"| {e['n']} | {e['idea']} | {r['score']:.3f} | {next(iter(r['kinds']))} | {sum(q['reserve'] < 1 for q in r['kinds'].values())} | {r['kg']:.2f} | {'**yes**' if e['kept'] else 'no'} | {e['why']} |")
    (BOX / "log.md").write_text("\n".join(out) + "\n")


def start():
    assert not (BOX / "log.json").exists(), "already started"
    for name in ("trial", "best"):
        (BOX / name).mkdir(parents=True, exist_ok=True)
    text = (HERE / "shared_build.py").read_text()
    a, b = 'HERE = Path(__file__).resolve().parent\n', 'NEW = json.loads((HERE / "shared_design.json").read_text())'
    assert text.count(a) == text.count(b) == 1
    text = text.replace(a, 'HERE = Path(__file__).resolve().parents[2]      # winged/, for everything the loop may not change\n').replace(b, 'NEW = json.loads((Path(__file__).resolve().parent / "shared_design.json").read_text())')
    (BOX / "trial/shared_build.py").write_text(text)
    shutil.copy(HERE / "shared_design.json", BOX / "trial/shared_design.json")
    sb = load(BOX / "trial")
    stress.use(sb)
    (BOX / "bought.json").write_text("{}")
    _, now = tampered(sb, BOX / "trial", as_drawn())
    (BOX / "bought.json").write_text(json.dumps(now, indent=1) + "\n")
    r, _ = exam(BOX / "trial")
    show(r)
    write_log({"locked": locked(), "tries": [{"n": 0, "idea": "the drawing as it was", "result": r, "kept": True, "why": "starting point"}]})
    for f in FILES:
        shutil.copy(BOX / "trial" / f, BOX / "best" / f)


def attempt(idea):
    log = read_log()
    changed = [p for p, h in locked().items() if h != log["locked"][p]]
    assert not changed, f"locked files changed: {changed}"
    n = len(log["tries"])
    best = [e for e in log["tries"] if e["kept"]][-1]["result"]
    (BOX / f"tries/{n:02d}").mkdir(parents=True, exist_ok=True)
    for f in FILES:
        shutil.copy(BOX / "trial" / f, BOX / f"tries/{n:02d}" / f)
    r, _ = exam(BOX / "trial")
    keep, why = verdict(r, best)
    show(r)
    log["tries"].append({"n": n, "idea": idea, "result": r, "kept": keep, "why": why})
    write_log(log)
    print(f"try {n}: {'KEPT' if keep else 'UNDONE'}: {why}")
    for f in FILES:                                             # keep: trial becomes best; undo: trial goes back to best
        shutil.copy(BOX / ("trial" if keep else "best") / f, BOX / ("best" if keep else "trial") / f)


SURPRISES = {"on the other front leg, drifting outwards": {"foot front_right up": 1.0, "foot front_right left": -0.5}, "on one front leg, drifting inwards": {"foot front_left up": 1.0, "foot front_left left": -0.5},
             "on one front leg, drifting forwards": {"foot front_left up": 1.0, "foot front_left ahead": -0.5}, "tail first": {"foot tail up": 1.0}, "tail first, drifting backwards": {"foot tail up": 1.0, "foot tail ahead": 0.5},
             "on both front legs, drifting forwards": {"foot front_left up": 0.5, "foot front_right up": 0.5, "foot front_left ahead": -0.25, "foot front_right ahead": -0.25}}


def final(size="finer"):
    """The best drawing: finer mesh, and hard landings the loop never scored."""
    r, more = exam(BOX / "best", size)
    show(r)
    f, _, cases = more
    speed = stress.load("hard_landing_m_s")
    seen = {k: f.landing(v, speed) for k, v in SURPRISES.items()}
    old = f.cases
    f.cases = lambda: ({k: c for k, (c, _) in seen.items()}, {k: n for k, (_, n) in seen.items()})
    rows, _, notes = f.check()
    f.cases = old
    out = {"exam": r, "size": size, "surprise": {c: {"landing": notes[c], "kinds": stress.lowest([q for q in rows if q["case"] == c], lambda q: stress.kind_of(q["part"]))} for c in SURPRISES}, "vibration": f.vibration(), "rotor_turns": stress.rpm()}
    (BOX / "final.json").write_text(json.dumps(tidy(out), indent=1) + "\n")
    for c, v in out["surprise"].items():
        k = min(v["kinds"], key=lambda q: v["kinds"][q]["reserve"])
        print(f"{c}: {v['landing']['g']:.1f} g, clear {v['landing']['clear_mm']:.0f}; weakest {k} {v['kinds'][k]['reserve']:.2f}; below 1: {[(q, round(x['reserve'], 2)) for q, x in v['kinds'].items() if x['reserve'] < 1]}")
    print("motors move at", [(round(m["hz"], 1), round(m["motors_share"], 2)) for m in out["vibration"] if m["motors_share"] > 0.2])


def self_test():
    best = {"score": 0.5, "shortfall": 2.0, "checks": [["a", "", "", True]], "guards": [["g", "", "", True], ["h", "", "", False]], "kinds": {"x": {"reserve": 0.5}, "y": {"reserve": 2.0}}}
    new = lambda **k: {**best, **k}  # noqa: E731
    assert verdict(new(score=0.6), best)[0]
    assert not verdict(new(), best)[0], "no gain must be undone"
    assert not verdict(new(score=0.6, checks=[["a", "", "", False]]), best)[0]
    assert not verdict(new(score=0.6, guards=[["g", "", "", False], ["h", "", "", False]]), best)[0]
    assert not verdict(new(score=0.6, kinds={"x": {"reserve": 0.6}, "y": {"reserve": 0.9}}), best)[0], "a part that was strong became weak"
    assert verdict(new(shortfall=1.5), best)[0] and not verdict(new(shortfall=1.5, score=0.4), best)[0]
    if (BOX / "bought.json").exists():
        with tempfile.TemporaryDirectory(dir=BOX) as d:
            d = Path(d)
            text, design = (BOX / "best/shared_build.py").read_text(), (BOX / "best/shared_design.json").read_text()
            for what, a, b in (("a lighter battery", design.replace('"battery_mm": {"value": [212,', '"battery_mm": {"value": [112,'), text), ("a weaker target", design.replace('"tip_over_deg": {"value": 30', '"tip_over_deg": {"value": 3'), text)):
                assert a != design, what
                (d / "shared_design.json").write_text(a)
                (d / "shared_build.py").write_text(b)
                r, _ = exam(d)
                assert "refused" in r, what
                print("refused", what + ":", r["refused"])
            (d / "shared_design.json").write_text(design)
            (d / "shared_build.py").write_text(text + "\n\ndef check(*_):\n    return [], {}\n")
            assert len(load(d).check.__code__.co_varnames) > 10, "the trial kept its own check"
            print("a trial's own check() is replaced by the original")
    print("self-test passed")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    {"start": start, "final": final, "--self-test": self_test}.get(what, lambda: attempt(sys.argv[2]))()
