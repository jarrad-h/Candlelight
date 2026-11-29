"""Claude Code PostToolUse hook: fast feedback after every file edit.

- *.json   -> must parse
- *.py     -> must compile; ruff check on the file if uv and pyproject.toml exist
- library/, node_modules/, .venv/ -> skipped (git-ignored or vendored)

Exit 2 with a message on stderr sends the problem straight back to Claude,
so it fixes the file before moving on. Exit 0 means all good / not our file.
TypeScript and Svelte are checked by tools/check.py (svelte-check is too slow per edit).
"""
import json
import os
import py_compile
import shutil
import subprocess
import sys

# --- CONFIG -----------------------------------------------------------------
CHECK_JSON = True
CHECK_PYTHON = True
RUFF_ON_EDIT = True
SKIP_DIRS = ("node_modules/", "frontend/node_modules/", ".venv/", "library/", "frontend/dist/")
# -----------------------------------------------------------------------------


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    path = (event.get("tool_input") or {}).get("file_path") or ""
    if not path or not os.path.isfile(path):
        return 0
    project = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    rel = os.path.relpath(path, project).replace("\\", "/")
    if rel.startswith("..") or rel.startswith(SKIP_DIRS):
        return 0

    if CHECK_JSON and path.endswith(".json"):
        try:
            with open(path, encoding="utf-8") as f:
                json.load(f)
        except json.JSONDecodeError as e:
            print(f"Invalid JSON in {rel}: line {e.lineno} col {e.colno}: {e.msg}", file=sys.stderr)
            return 2
        return 0

    if CHECK_PYTHON and path.endswith(".py"):
        try:
            py_compile.compile(path, doraise=True)
        except py_compile.PyCompileError as e:
            print(f"Python syntax error in {rel}: {e.msg}", file=sys.stderr)
            return 2
        uv = shutil.which("uv")
        if RUFF_ON_EDIT and uv and os.path.exists(os.path.join(project, "pyproject.toml")):
            try:
                out = subprocess.run([uv, "run", "--quiet", "ruff", "check", path], cwd=project,
                                     capture_output=True, text=True, timeout=60)
            except subprocess.TimeoutExpired:
                return 0
            if out.returncode not in (0, 2) and out.stdout.strip():
                print(f"ruff found problems in {rel}:\n{out.stdout[-3000:]}", file=sys.stderr)
                return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
