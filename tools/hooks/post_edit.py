"""Claude Code PostToolUse hook: fast feedback after every file edit.

- *.json   -> must parse
- *.gd     -> Godot parse check (--check-only), if Godot is found
- *.py     -> must compile (tools and art scripts)

Exit 2 with a message on stderr sends the problem straight back to Claude,
so it fixes the file before moving on. Exit 0 means all good / not our file.
"""
import json
import os
import py_compile
import shutil
import subprocess
import sys

# --- CONFIG -----------------------------------------------------------------
CHECK_JSON = True
CHECK_GDSCRIPT = True
CHECK_PYTHON = True
SKIP_DIRS = ("addons/", ".godot/")   # vendored or generated; don't check
# -----------------------------------------------------------------------------


def autoload_names(project):
    """Autoload singletons from project.godot. --script mode can't see them, so
    "Identifier not found: <autoload>" is a false alarm, not a real error."""
    names, in_section = [], False
    try:
        with open(os.path.join(project, "project.godot"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    in_section = line == "[autoload]"
                elif in_section and "=" in line:
                    names.append(line.split("=", 1)[0].strip())
    except OSError:
        pass
    return names


def real_errors(text, autoloads):
    """Error lines, unless every compile/parse error is only an unknown autoload."""
    lines = text.splitlines()
    bad = [l for l in lines if "Parse Error" in l or "SCRIPT ERROR" in l or l.startswith("ERROR")]
    causes = [l for l in bad if "Parse Error" in l or "Compile Error" in l]
    benign = [l for l in causes if any(l.rstrip().endswith("Identifier not found: " + n) for n in autoloads)
              or "Failed to compile depended scripts" in l]
    if causes and len(benign) == len(causes):
        return []
    return bad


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
        return 0

    if CHECK_GDSCRIPT and path.endswith(".gd"):
        exe = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
        if not exe or not os.path.exists(os.path.join(project, "project.godot")):
            return 0  # no Godot here (e.g. cloud session) or no project yet; skip quietly
        try:
            out = subprocess.run(
                [exe, "--headless", "--path", project, "--check-only", "--script", f"res://{rel}"],
                capture_output=True, text=True, timeout=90,
            )
        except subprocess.TimeoutExpired:
            return 0
        text = (out.stdout or "") + (out.stderr or "")
        bad = real_errors(text, autoload_names(project))
        if bad:
            print(f"Godot parse check failed for {rel}:\n" + "\n".join(bad[:30]), file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
