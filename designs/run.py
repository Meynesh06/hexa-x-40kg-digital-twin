"""Run one design through the whole chain, in its own copy of the last commit.

    .venv/bin/python designs/run.py NAME          loads, sizing, CAD, loads from the CAD, stress, checks
    .venv/bin/python designs/run.py --self-test

A design is a folder designs/NAME/ holding only what differs from Rev 5, at the same paths as in the project:
design/parts.json, design/airframe.json, cad/rev5/build.py. Anything else is refused, so every design meets the same
limits, tests and checks. "rev5" is the design already in the project and has no folder.

Results go to designs/NAME/results/, or for rev5 to outputs/rev5/, cad/ and colab_rev5/. Nothing is saved unless every step ran.
For Colab flights, upload the zip this makes: NAME.zip in the results folder, or colab_rev5/flight_sim_inputs.zip for rev5.
Put the flight_sim.json that comes back in the results folder and run the design again.
The working copy stays in designs/.work/NAME until the next run of that design.
"""
import copy
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "designs" / ".work"
PYTHON = str(ROOT / ".venv" / "bin" / "python")
FREECAD = "/Applications/FreeCAD.app/Contents/Resources/bin/python"
MAY_DIFFER = {"design/parts.json", "design/airframe.json", "cad/rev5/build.py"}
SHARED = ["design", "model", "checks", "cad/rev5"]  # must be committed, because the copy is cut from the last commit
OUT, CAD, FLIGHTS = "outputs/rev5", ("cad/hexa_x_rev5.FCStd", "cad/hexa_x_rev5.step"), "flight_sim.json"
UPLOAD = "flight_sim_inputs.zip"  # for the Colab notebook
# Steps in one row do not need each other and run together.
STEPS = [[[PYTHON, "model/search.py"], [PYTHON, "model/loads.py"], [PYTHON, "model/flight_sim.py", "--pack", f"{OUT}/{UPLOAD}"]],
         [[PYTHON, "model/structure.py"]],
         [[FREECAD, "cad/rev5/build.py"]],
         [[PYTHON, "model/loads.py", "--cad"]],
         [[FREECAD, "cad/rev5/fea.py", "--work", "FEA"]]]


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout


def differing_files(folder):
    """The design's own files, as project paths. Stops if it tries to change anything shared."""
    files = [str(p.relative_to(folder)) for p in sorted(folder.rglob("*")) if p.is_file() and p.name != ".DS_Store"]
    files = [f for f in files if not f.startswith("results/")]
    if refused := sorted(set(files) - MAY_DIFFER):
        sys.exit(f"{folder.name} may not change {', '.join(refused)}; only {', '.join(sorted(MAY_DIFFER))}")
    if not files:
        sys.exit(f"{folder} holds no design files")
    return files


def working_copy(name, files, results):
    """A git worktree of the last commit with the design's files on top and no results left from another design."""
    tree = WORK / name
    if tree.exists():
        git("worktree", "remove", "--force", str(tree))
    git("worktree", "prune")
    git("worktree", "add", "--detach", str(tree), "HEAD")
    for f in files:
        shutil.copyfile(ROOT / "designs" / name / f, tree / f)
    shutil.rmtree(tree / OUT)
    (tree / OUT).mkdir()
    for f in CAD:
        (tree / f).unlink()
    if (results / FLIGHTS).exists():
        shutil.copyfile(results / FLIGHTS, tree / OUT / FLIGHTS)
    return tree


def run_step(tree, command):
    command = [str(tree / "fea_work") if c == "FEA" else c for c in command]
    start = time.time()
    done = subprocess.run(command, cwd=tree, capture_output=True, text=True)
    title = " ".join(Path(c).name for c in command[1:])
    print(f"{title}: {time.time() - start:.0f} s", flush=True)
    return title, done


def stress_table(text):
    """{kind of part: lowest reserve factor} from the first table of stress.md."""
    table = text.split("## Worst stress in each kind of part")[1].split("\n## ")[0]
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in table.splitlines() if line.startswith("| ")]
    column = rows[0].index("Reserve factor")
    # A bar inside a cell would shift the columns, so every row must be as long as the heading.
    assert len(rows) > 1 and all(len(r) == len(rows[0]) for r in rows), "stress.md table has changed"
    return {r[0]: float(re.sub(r"[^\d.]", "", r[column])) for r in rows[1:]}


def hover_min(tree, mass_kg):
    sys.path.insert(0, str(ROOT / "model"))
    import rev5
    o, r, p = (json.loads((tree / f"design/{n}.json").read_text()) for n in ("options", "requirements", "parts"))
    motor, pack = p["motor"], p["battery_pack"]
    keys = motor["option"], motor["count"], pack["option"], pack["count"], p["arm_tube"]["option"]
    return rev5.evaluate(copy.deepcopy(o), r, mass_kg, keys)["hover_min"]


def saved_as(name, file, results):
    """Where a result file is kept. Each design's Colab zip has its own name, so several can be uploaded together."""
    if file != UPLOAD:
        return results / file
    return ROOT / "colab_rev5" / UPLOAD if name == "rev5" else results / f"{name}.zip"


def summary(name, tree, checks):
    mass = json.loads((tree / OUT / "mass.json").read_text())
    limits = json.loads((tree / "design/requirements.json").read_text())
    payload, light = limits["payload_mass_max_kg"]["value"], limits["benchmark_payload_kg"]["value"]
    factors = stress_table((tree / OUT / "stress.md").read_text())
    weakest = min(factors, key=factors.get)
    return {"design": name, "commit": git("rev-parse", "HEAD").strip(),
            "mass_kg": round(mass["total_kg"], 2), "worst_case_mass_kg": round(mass["worst_case_kg"], 2),
            f"hover_min_with_{payload:g}_kg": round(hover_min(tree, mass["worst_case_kg"]), 1),
            f"hover_min_with_{light:g}_kg": round(hover_min(tree, mass["worst_case_kg"] - payload + light), 1),
            "kinds_of_part": len(factors), "kinds_too_weak": sum(f < 1 for f in factors.values()),
            "weakest": weakest, "weakest_reserve_factor": factors[weakest],
            "problems": {s.lower(): int(n) for s, n in re.findall(r"^([A-Z]+) \((\d+)\)$", checks, re.M)}}


def main(name):
    if not re.fullmatch(r"[a-z0-9_]+", name):
        sys.exit("a design name uses only a-z, 0-9 and _")
    if git("status", "--porcelain", "--", *SHARED):
        sys.exit(f"commit your changes in {', '.join(SHARED)} first, so the result belongs to a known version")
    base = name == "rev5"
    files = [] if base else differing_files(ROOT / "designs" / name)
    results = ROOT / OUT if base else ROOT / "designs" / name / "results"
    tree = working_copy(name, files, results)
    for row in STEPS:
        with ThreadPoolExecutor(len(row)) as pool:
            finished = list(pool.map(lambda c: run_step(tree, c), row))
        for title, done in finished:
            if done.returncode:
                sys.exit(f"{title} FAILED, nothing saved. Working copy: {tree}\n{(done.stdout + done.stderr)[-3000:]}")
    _, done = run_step(tree, [PYTHON, "checks/run.py", "--measure-cad"])
    if done.returncode not in (0, 1):  # 1 is "work remains", a real answer; 2 and 3 mean the run cannot be trusted
        sys.exit(f"the checker could not judge this design, nothing saved. Working copy: {tree}\n{(done.stdout + done.stderr)[-3000:]}")
    found = summary(name, tree, done.stdout)
    (tree / OUT / "summary.json").write_text(json.dumps(found, indent=1) + "\n")
    (tree / OUT / "checks.txt").write_text(done.stdout)

    results.mkdir(parents=True, exist_ok=True)
    for f in (tree / OUT).iterdir():
        shutil.copyfile(f, saved_as(name, f.name, results))
    for f in CAD:
        shutil.copyfile(tree / f, ROOT / f if base else results / Path(f).name)
    print(json.dumps(found, indent=1))


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        design = Path(folder) / "x"
        for f in ("design/parts.json", "results/mass.json"):
            (design / f).parent.mkdir(parents=True, exist_ok=True)
            (design / f).write_text("{}")
        assert differing_files(design) == ["design/parts.json"]
        for shared in ("design/requirements.json", "design/options.json", "checks/run.py", "cad/rev5/fea.py", "model/loads.py"):
            (design / shared).parent.mkdir(parents=True, exist_ok=True)
            (design / shared).write_text("")
            try:
                differing_files(design)
            except SystemExit as e:
                assert shared in str(e)
            else:
                raise AssertionError(f"{shared} was accepted")
            (design / shared).unlink()
    page = ("## Worst stress in each kind of part, worst first\n\n| Part | Reserve factor | Worst in flight |\n|---|---|---|\n"
            "| plate | **0.11** | **0.48** |\n| tube | 1.27 | over 10 |\n\n## Next\n\n| other | 9 | 9 |\n")
    assert stress_table(page) == {"plate": 0.11, "tube": 1.27}
    here = Path("results")
    assert saved_as("x", UPLOAD, here) == here / "x.zip" and saved_as("x", "mass.json", here) == here / "mass.json"
    assert saved_as("rev5", UPLOAD, here) == ROOT / "colab_rev5" / UPLOAD
    print("self-test passed")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    self_test() if sys.argv[1] == "--self-test" else main(sys.argv[1])
