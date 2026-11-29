---
name: start
description: Use at the beginning of a work session on {{GAME_NAME}}, or when {{OWNER}} says "start", "pick up where I left off", "I'm on the other PC", or similar.
---

# Start a session

{{OWNER}} may work across several machines (project at `{{PROJECT_PATH}}`) and also starts cloud sessions from the Claude app (e.g. from a phone). This machine may be behind the others. Get in sync before touching anything.

## Standing behaviours (apply every session)

- **Read before acting.** CLAUDE.md, `docs/spec.md`, `docs/decisions.md` and the tail of `docs/devlog.md`.
- **Ask first.** Before starting a milestone or any non-trivial change, ask clarifying questions in one batch, each with a proposed default, so {{OWNER}} can answer "defaults are fine" from a phone. Don't write code until he says go, and never build an option he hasn't explicitly picked. "I'll go ahead with X unless you say otherwise" is not confirmation: if any question is still open (even one he asked you to explain), present the options with a recommendation and wait.
- **Design talk lands in the repo the same session.** Anything agreed in chat (behaviour, keys, costs, data shape) goes into the spec and `docs/decisions.md` before or with the code.
- **Playtest method.** {{OWNER}} plays in the editor and reports feel. Follow the `playtest` skill: tuning changes JSON in `data/`; code changes only for bugs, or to add a data field when the value isn't in data yet (with loader validation and a `data/README.md` default).
- **Keep commands portable.** Checks use `GODOT_PATH` and `--path .`, so they work on every PC and in the cloud; never hard-code one machine's path in CLAUDE.md or tools.
- **Check in when a fix stops being straightforward.** Stop and report, then let {{OWNER}} choose fix now, polish pass or a different approach, if:
  - a fix or slice runs about 30–45 minutes beyond the plan;
  - a second approach has failed;
  - the real cause is a design constraint rather than a bug.

  The report covers what's known, the trade-off and a recommendation.
  - **Think before tuning:** work out the constraint and intended behaviour before sweeping numbers.
  - **Test fast:** measure with a fast, deterministic test (unit test or small fixed setup), not repeated random full runs.
  - **Ship the easy part first:** when notes are mixed, commit the easy ones before digging into the hard one.
- **Future-proof data shapes.** When a simple rule is picked for now, structure the data so a richer rule can replace it later without a format change, and say how.

## Steps

1. **Check for local leftovers.** `git status`. If there are uncommitted changes, stop and show them; ask whether to commit, stash or discard. Never discard without a clear yes.
2. **Sync.** `git fetch --all --prune`, then `git switch` to the branch named in the latest devlog "Stopped at" note (fall back to the newest `{{MS_PREFIX}}<N>-*` branch, then `main`). `git pull --ff-only`. If fast-forward fails, stop and explain the divergence instead of merging or rebasing on your own.
   - **Cloud sessions** are often assigned a `ccr-*` branch. Milestone work still follows CLAUDE.md's branch rule; confirm the branch name in the plan before pushing a new one.
3. **Check the machine.** Work out what this is (Windows PC, or a Linux cloud container: `uname`, no `C:` drive).
   - **Windows PC:** `& $env:GODOT_PATH --version` matches the pinned version in CLAUDE.md; if not, warn before opening the editor. `claude mcp list` shows `godot` connected; if not, point at SETUP.md.
   - **Cloud container:** Godot isn't installed and there's no godot MCP. Install the pinned version headless (approve the download):
     ```
     mkdir -p /opt/godot && cd /opt/godot
     curl -sSL -o godot.zip https://github.com/godotengine/godot/releases/download/{{ENGINE_VERSION}}/Godot_v{{ENGINE_VERSION}}_linux.x86_64.zip
     unzip -oq godot.zip && rm godot.zip
     export GODOT_PATH=/opt/godot/Godot_v{{ENGINE_VERSION}}_linux.x86_64   # every shell that runs checks
     "$GODOT_PATH" --headless --version
     ```
     Without the MCP, "run the game" means the headless smoke and scenario runs in `tools/check.py`; say in the handover that {{OWNER}}'s windowed run is the first visual check.
   - `python --version` works (the hook and checks need it).
4. **Health check.** `python tools/check.py`. RED on a fresh pull means a leftover from last session or a machine difference; say which check failed before doing anything else.
5. **Brief {{OWNER}}** in a few lines: branch and last commit; the latest devlog "Stopped at / Next step"; check result; machine warnings. Then ask what to do, suggesting the devlog's next step as the default.
