"""One command that says whether the build is healthy.  python tools/check.py

Stages (each skips quietly until its files exist, so this works from day one):
1. Every JSON file under DATA_DIRS parses.
2. Data validates through the backend's loader (unknown fields, bad references).
3. ruff lint passes.
4. pytest passes (backend/tests).
5. Frontend type-checks (svelte-check), vitest passes, and the build succeeds.
6. Fake-model smoke session: scripted turns, no ERROR/Traceback lines, exit 0.

Never calls a live model API: CANDLELIGHT_MODEL_BACKEND is forced to "fake".
Exit code 0 = GREEN. Claude Code runs this before every commit.
"""
import glob
import json
import os
import shutil
import subprocess
import sys

# --- CONFIG: tailor per project -------------------------------------------
DATA_DIRS = ["data", "mods"]
BACKEND_PKG = "backend/candlelight"
BACKEND_TESTS = "backend/tests"
FRONTEND_DIR = "frontend"
# (label, python module run with `uv run python -m`, timeout s)
SMOKE_MODULES = [
    ("fake-model smoke session", "candlelight.smoke", 300),
]
DATA_VALIDATE_MODULE = "candlelight.data.validate"
ERROR_MARKERS = ("Traceback (most recent call last)", "ERROR", "CRITICAL")
# ---------------------------------------------------------------------------

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UV = shutil.which("uv")
NPM = shutil.which("npm")
ENV = {**os.environ, "CANDLELIGHT_MODEL_BACKEND": "fake", "PYTHONUNBUFFERED": "1"}
failed = []


def step(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        failed.append(name)
        if detail:
            print("    " + detail.replace("\n", "\n    "))


def skip(name, why):
    print(f"[SKIP] {name}: {why}")


def exists(rel):
    return os.path.exists(os.path.join(ROOT, rel))


def run(cmd, timeout=600, cwd=ROOT):
    try:
        out = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True,
                             timeout=timeout, shell=(os.name == "nt" and cmd[0] == NPM))
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def tail(text, n=40):
    return "\n".join(text.splitlines()[-n:])


def finish():
    print("\nGREEN" if not failed else f"\nRED: {', '.join(failed)}")
    sys.exit(1 if failed else 0)


# 1. JSON parses
bad = []
for d in DATA_DIRS:
    for f in glob.glob(os.path.join(ROOT, d, "**", "*.json"), recursive=True):
        try:
            with open(f, encoding="utf-8") as fh:
                json.load(fh)
        except Exception as e:
            bad.append(f"{os.path.relpath(f, ROOT)}: {e}")
step("data JSON parses", not bad, "\n".join(bad))

# Backend stages
if not exists("pyproject.toml") or not exists(BACKEND_PKG):
    skip("backend checks", "no pyproject.toml / backend package yet")
elif not UV:
    step("uv found", False, "Install uv (see SETUP.md); backend checks did not run.")
else:
    code, text = run([UV, "sync", "--frozen"] if exists("uv.lock") else [UV, "sync"])
    step("uv sync", code == 0, tail(text))

    # 2. Data validation through the loader
    if exists(BACKEND_PKG + "/data/validate.py"):
        code, text = run([UV, "run", "python", "-m", DATA_VALIDATE_MODULE])
        step("data validates", code == 0, tail(text))
    else:
        skip("data validates", "loader not built yet")

    # 3. Lint
    code, text = run([UV, "run", "ruff", "check", "."])
    step("ruff", code == 0, tail(text))

    # 4. Tests
    if glob.glob(os.path.join(ROOT, BACKEND_TESTS, "**", "test_*.py"), recursive=True):
        code, text = run([UV, "run", "pytest", "-q", BACKEND_TESTS])
        step("pytest", code == 0, tail(text))
    else:
        skip("pytest", "no tests yet")

    # 6. Smoke (after unit tests so failures there are read first)
    for label, module, timeout in SMOKE_MODULES:
        if not exists(BACKEND_PKG + "/" + module.split(".", 1)[1].replace(".", "/") + ".py") and \
           not exists(BACKEND_PKG + "/" + module.split(".", 1)[1].replace(".", "/") + "/__main__.py"):
            skip(label, f"{module} not created yet")
            continue
        code, text = run([UV, "run", "python", "-m", module], timeout=timeout)
        p = [line for line in text.splitlines() if any(m in line for m in ERROR_MARKERS)]
        # A traceback's marker line says nothing on its own: show the end of the output too.
        detail = p[:10] + ["--- last lines ---"] + text.splitlines()[-30:] if p else text.splitlines()[-20:]
        step(label, code == 0 and not p, "\n".join(detail))

# 5. Frontend stages
if not exists(FRONTEND_DIR + "/package.json"):
    skip("frontend checks", "no frontend/package.json yet")
elif not NPM:
    step("npm found", False, "Install Node 24 LTS (see SETUP.md); frontend checks did not run.")
else:
    fe = os.path.join(ROOT, FRONTEND_DIR)
    if not exists(FRONTEND_DIR + "/node_modules"):
        code, text = run([NPM, "ci"], cwd=fe)
        step("npm ci", code == 0, tail(text))
    with open(os.path.join(fe, "package.json"), encoding="utf-8") as fh:
        scripts = json.load(fh).get("scripts", {})
    for label, script in (("frontend type-check", "check"), ("vitest", "test"), ("frontend build", "build")):
        if script not in scripts:
            skip(label, f"no '{script}' script in package.json")
            continue
        code, text = run([NPM, "run", script], cwd=fe)
        step(label, code == 0, tail(text))

finish()
