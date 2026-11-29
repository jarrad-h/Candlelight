---
name: milestone
description: Use when {{OWNER}} asks to build, start, continue or finish a milestone or a set of requirement IDs for {{GAME_NAME}} (e.g. "/milestone 3", "do C1-C4", "build the radar").
---

# Build a milestone

Argument: a milestone number or a list of requirement IDs.

## 1. Plan (stop for approval)
- Read the current spec, `docs/decisions.md`, the tail of `docs/devlog.md`, and the code the work touches.
- Create branch `{{MS_PREFIX}}<N>-<slug>` from `main` (or continue it if it exists).
- Present a plan: requirement IDs covered, files to add/change, data schema changes, debug tools this milestone ships, tests to add, and anything ambiguous. Ask the ambiguous questions now, in one batch, each with a proposed default.
- Wait for the go-ahead before writing code. Every open question needs an explicit answer; a default you announced is not an answer.

## 2. Build in vertical slices
For each slice (one or a few requirement IDs):
- Write or extend tests first where the logic is pure (`scripts/sim/`, data validation) — `tests/unit/`.
- Implement. Data-driven: anything tunable goes in JSON with loader validation and a `data/README.md` default.
- Add the debug commands the spec assigns to this milestone (through the `DebugCommands` autoload), and extend the smoke/scenario tests so they exercise the new behaviour.
- `python tools/check.py` until GREEN.
- Run the game (godot MCP where available) for at least a few seconds; fix any runtime errors or warnings you introduced.
- Commit: `{{MS_PREFIX}}<N>: <IDs> <summary>`.
- If a slice runs well past plan (30–45 min over), a second approach fails, or a requirement hits a design constraint, stop and check in (the `start` skill's rule) rather than grinding on.

## 3. Hand over for playtest
- Run the `code-reviewer` agent on the branch and fix anything it marks `fix first`.
- Append to `docs/devlog.md`: date, IDs built, deviations from the spec and why, what to look at, known gaps, key tuning values, and a Stopped at / Next step block.
- Give {{OWNER}} a short playtest checklist: each requirement ID with the exact keys/debug commands to verify it.
- Don't merge to `main` until the playtest is confirmed (see the `playtest` skill).
