# {{GAME_NAME}} — guide for Claude Code

{{GAME_NAME}} is {{ONE_LINE_PITCH}}, in the spirit of {{GENRE_REFERENCE}}, built in Godot 4 with GDScript. The current goal is **{{CURRENT_PHASE}}, described in `docs/spec.md`**. Read it and `docs/decisions.md` before starting any milestone; requirement IDs ({{REQ_GROUPS}}) come from them.

## How we work (read every session)

- **Source of truth:** `docs/spec.md` (what), `docs/decisions.md` (why), `docs/devlog.md` (what happened). Nothing lives only in chat. If a conversation changes the design, the spec changes in the same session.
- **Skills:** `kickoff` to set the project up from a pitch, `design` for design talk (no code), `milestone` to build requirement IDs (plan → approve → build → test → playtest handover), `playtest` for {{OWNER}}'s feedback (bug / tuning / design change). Use them even if {{OWNER}} doesn't name them.
- **Sessions:** run the `start` skill at the beginning of every session and `wrap-up` at the end, even if {{OWNER}} doesn't name them. Session history doesn't travel between machines; the devlog "Stopped at / Next step" note does.
- **Pinned engine version:** Godot {{ENGINE_VERSION}} — every machine must match. A different version rewrites project and scene files.
- **Commit** Godot `.uid` files; never commit `.godot/`.
- **Requirement IDs** are stable references. Cite them in commits, tests and devlog entries.
- **Verify, don't guess:** after code changes, run `python tools/check.py` and run the game (via the `godot` MCP server where available) to read real runtime errors. "It should work" is not done; GREEN plus a clean run is.
- **Tuning is data:** feel/balance feedback changes JSON in `data/`, not code.
- **Branches:** one per milestone (`{{MS_PREFIX}}<N>-<slug>`). Merge to `main` only after {{OWNER}} confirms the playtest.
- **Milestones in order:** one at a time, in the order the spec lists. At the end of each, stop and hand over for playtest; don't start the next until {{OWNER}} says so.
- **Commits:** small steps, message `{{MS_PREFIX}}<N>: <IDs> <summary>` (e.g. `{{MS_PREFIX}}3: C5 shields absorb damage before armour`). Spec-only commits: `spec: <summary>`. Mid-slice: `wip: <summary>`.
- **Ask, don't guess:** if the spec is ambiguous or a requirement seems wrong, ask. Don't expand scope beyond the current milestone.
- **Explicit answers only:** never build an option {{OWNER}} hasn't explicitly picked. "I'll go with X unless you say otherwise" is not confirmation.
- **Check in when a fix stops being straightforward** (see the `start` skill): 30–45 min over plan, a second failed approach, or a design constraint rather than a bug.
- **Debug tools** ship with the milestone that needs them (see the spec's Milestones section).
- **Devlog:** at the end of each milestone, add an entry to `docs/devlog.md` in the same format.
- **Review:** run the `code-reviewer` agent before every playtest handover.
- **Godot 4 only:** `@export`, `@onready`, `await`, typed GDScript. Physics in `_physics_process`.
- **Windows:** use the Godot *console* executable via `GODOT_PATH` for headless runs so output is captured.

## Hard rules

- **Everything tunable comes from data.** {{DATA_TYPES}} values live in JSON under `data/`. No gameplay numbers hard-coded in scripts; if a value is needed, add a field to the definition, loader validation and a documented default in `data/README.md`.
- **Simulation logic in plain classes** (`scripts/sim/`) that take state in and return state out, so it can be unit-tested without a running scene.
- **Debug code stays out of release builds:** guard with `OS.is_debug_build()`; all debug actions go through the `DebugCommands` autoload, so the panel, console and tests share them.
- **Future-proof data shapes:** when {{OWNER}} picks a simple rule for now, structure the data so a richer rule can replace it later without a format change, and say how.
{{CORE_ARCH_RULES}}
<!-- e.g. "One Unit scene for player and AI; behaviour lives in the controller."  "Kinematic movement, not RigidBody2D." -->

## Layout

```
data/         JSON definitions, one folder per type (fields in data/README.md)
mods/         Same structure; files here override data/ by ID
scenes/       .tscn files
scripts/
  autoload/   DataRegistry, GameState, DebugCommands
  data/       Typed definition classes and the DataLoader (validation, mod override)
  sim/        Pure logic — unit-testable
  ui/         HUD, menus
  debug/      DebugPanel, Console, overlays
  world/      Scene/world management, camera
assets/       sprites/, audio/, shaders/ (placeholder art is fine until the art phase)
art_src/      Art generator scripts (ignored by Godot); art work happens on art/* branches
addons/gut/   GUT unit-test framework (vendored)
tests/
  unit/       GUT tests (test_*.gd) for scripts/sim and the data loader
  fixtures/   Data folders the loader tests read (good, broken, mod)
  smoke/      smoke.tscn (boot + spawn everything, must print no errors), scenario.tscn (scripted end-to-end checks)
tools/        check.py (one health check), hooks/post_edit.py (edit hook)
docs/         spec.md, decisions.md, devlog.md, art/, briefs/
```

## Conventions

- GDScript with static typing everywhere (`var speed: float`, typed signatures, typed arrays).
- snake_case for files, functions and variables; PascalCase for classes (`class_name`) and nodes.
- Data units: {{UNITS}}.
- Data IDs are lowercase snake_case strings and match the file name.
- Prefer signals over polling for events.
- Keep scenes small and composed; avoid deep inheritance.

## Checking work

- `python tools/check.py` is the one health check: JSON parses, the project imports cleanly, GUT unit tests pass, the smoke scene prints no errors or warnings, the scenario test passes. GREEN before every commit.
- Godot comes from `GODOT_PATH` (the console exe on Windows), else `godot` on PATH. A fresh clone imports on the first check run.
- Single pieces: unit tests `"$GODOT_PATH" --headless --path . -s addons/gut/gut_cmdln.gd -gdir=res://tests/unit -ginclude_subdirs -gexit`; smoke `"$GODOT_PATH" --headless --path . res://tests/smoke/smoke.tscn --quit-after 600`.
- `--quit` exits 0 even after script errors, so read output for `SCRIPT ERROR`/`ERROR` lines (check.py does). Invalid data should make the game exit 1 headless.
- Add or update tests in `tests/unit/` for anything in `scripts/sim/` and for the data loader's validation rules.
