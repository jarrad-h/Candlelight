"""One command that says whether the build is healthy.  python tools/check.py

Stages (each skips quietly until its files exist, so this works from day one):
1. Every JSON file under DATA_DIRS parses.
2. Godot imports the project with no script errors.
3. GUT unit tests in tests/unit pass.
4. Smoke scenes: run headless and fail on any error/warning printed.
5. Scenario scenes: scripted end-to-end checks; fail on non-zero exit or a line
   starting with FAIL. Their negative checks may print expected errors, so only
   the exit code and FAIL lines count.

Exit code 0 = GREEN. Claude Code runs this before every commit.
Godot comes from GODOT_PATH (the *console* exe on Windows), else godot on PATH.
Note: Godot's --quit exits 0 even after script errors, so output is scanned.
"""
import glob
import json
import os
import shutil
import subprocess
import sys

# --- CONFIG: tailor per project -------------------------------------------
DATA_DIRS = ["data", "mods"]
UNIT_TEST_DIR = "res://tests/unit"
# (label, scene, extra args, timeout s) — must print no ERROR/WARNING lines
SMOKE_SCENES = [
    ("smoke run (600 frames)", "res://tests/smoke/smoke.tscn", ["--quit-after", "600"], 180),
]
# (label, scene, timeout s) — pass/fail by exit code and FAIL lines
SCENARIO_SCENES = [
    ("scenario test", "res://tests/smoke/scenario.tscn", 300),
]
ERROR_MARKERS = ("SCRIPT ERROR", "Parse Error", "ERROR:", "USER ERROR", "WARNING:")
# ---------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GODOT = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
failed = []


def step(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        failed.append(name)
        if detail:
            print("    " + detail.replace("\n", "\n    "))


def skip(name, why):
    print(f"[SKIP] {name}: {why}")


def res_exists(res_path):
    return os.path.exists(os.path.join(ROOT, res_path.replace("res://", "")))


def run_godot(args, timeout=300):
    try:
        out = subprocess.run([GODOT, "--headless", "--path", ROOT, *args],
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def problems(text):
    return [l for l in text.splitlines() if any(m in l for m in ERROR_MARKERS)]


# 1. JSON
bad = []
for d in DATA_DIRS:
    for f in glob.glob(os.path.join(ROOT, d, "**", "*.json"), recursive=True):
        try:
            with open(f, encoding="utf-8") as fh:
                json.load(fh)
        except Exception as e:
            bad.append(f"{os.path.relpath(f, ROOT)}: {e}")
step("data JSON parses", not bad, "\n".join(bad))

if not os.path.exists(os.path.join(ROOT, "project.godot")):
    skip("engine checks", "no project.godot yet")
    print("\nGREEN" if not failed else f"\nRED: {', '.join(failed)}")
    sys.exit(1 if failed else 0)

if not GODOT:
    step("Godot found", False, "Set GODOT_PATH to the Godot console exe (or put godot on PATH). "
         "Engine checks (import, unit tests, smoke, scenario) did not run.")
    print(f"\nRED: {', '.join(failed)}")
    sys.exit(1)

# 2. Import
code, text = run_godot(["--import"])
p = problems(text)
step("project imports cleanly", code == 0 and not p, "\n".join(p[:30]))

# 3. Unit tests
if res_exists("res://addons/gut/gut_cmdln.gd"):
    code, text = run_godot(["-s", "addons/gut/gut_cmdln.gd", f"-gdir={UNIT_TEST_DIR}",
                            "-ginclude_subdirs", "-gexit"])
    step("unit tests (GUT)", code == 0, "\n".join(text.splitlines()[-40:]))
else:
    skip("unit tests", "addons/gut not installed")

# 4. Smoke
for label, scene, extra, timeout in SMOKE_SCENES:
    if not res_exists(scene):
        skip(label, f"{scene} not created yet")
        continue
    code, text = run_godot([scene, *extra], timeout=timeout)
    p = problems(text)
    step(label, code in (0,) and not p, "\n".join(p[:30] or text.splitlines()[-20:]))

# 5. Scenarios
for label, scene, timeout in SCENARIO_SCENES:
    if not res_exists(scene):
        skip(label, f"{scene} not created yet")
        continue
    code, text = run_godot([scene], timeout=timeout)
    fails = [l for l in text.splitlines() if l.startswith("FAIL") or "SCRIPT ERROR" in l]
    step(label, code == 0 and not fails, "\n".join(fails[:30] or text.splitlines()[-20:]))

print("\nGREEN" if not failed else f"\nRED: {', '.join(failed)}")
sys.exit(1 if failed else 0)
