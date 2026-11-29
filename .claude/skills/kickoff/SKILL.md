---
name: kickoff
description: Use once at the very start of a new game project, or when {{OWNER}} says "kickoff", "new game", "set up the project", or pastes a game pitch into a repo that still has {{placeholders}}.
---

# Kick off a new game project

Goal: turn a pitch into a repo that the other skills can run against: a filled-in CLAUDE.md, a first `docs/spec.md` with stable requirement IDs and milestones, seeded `docs/decisions.md`, and an empty-but-shaped `docs/devlog.md` and `data/README.md`. No game code in this skill.

## 1. Read
- `KIT_README.md`, `CLAUDE.md`, every file under `.claude/`, and the templates in `docs/` and `data/README.md`.
- Anything {{OWNER}} pasted or attached (pitch, notes, reference games, sketches).
- List every `{{placeholder}}` left in the repo (`grep -rn "{{" .`).

## 2. Interview (one batch, defaults proposed)
Ask in a single message, grouped, each with a proposed default so the answer can be "defaults are fine". Cover:
- **Pitch:** one line; the reference game(s) and what to take and *not* take from them.
- **Prototype question:** the one thing the first phase must prove is fun (e.g. "combat in one system is fun"). This becomes the success criteria.
- **Scope:** what's in the first phase vs explicitly out (the scope table).
- **Core loop and controls:** input scheme, camera, turn-based or real-time.
- **Tech:** engine and exact version to pin, language, physics approach, data format, test framework. Default: Godot 4 stable, GDScript, GUT, JSON.
- **Data types:** which definition types exist from day one, units, ID style, mod override yes/no.
- **Architecture rules:** the 2–5 hard rules that would be expensive to change later (e.g. one scene for player and AI, sim separate from visuals, kinematic vs physics bodies).
- **Art:** placeholder until when; generated vs hand-made; one scale rule.
- **Workflow:** machines (how many PCs, cloud sessions from phone), branch/commit prefix, project path.
Then wait. Only explicit answers count; don't fill a gap with an announced default.

## 3. Write the docs
- **CLAUDE.md:** fill every placeholder; put the agreed architecture rules under Hard rules; adjust Layout to the data types; delete rules that don't apply to this game.
- **docs/spec.md:** purpose and success criteria (numbered, testable), scope table, functional requirements grouped by letter with stable IDs (`F1`, `C1`…), data requirements, architecture diagram, first content list, milestones. Each milestone ends in something playable, lists its IDs and a "Done when", and says which debug tools ship with it. The data loader comes early so nothing after it is hard-coded. Add a rough effort line.
- **docs/decisions.md:** one entry per settled tech/design call from the interview (date, decision, why, rejected).
- **data/README.md:** units, ID rules, load order and mods, validation behaviour, and an empty field table per data type.
- **README.md, SETUP.md:** fill placeholders; trim setup steps that don't apply.
- **docs/devlog.md:** first entry "Project kickoff (date)" with a Stopped at / Next step block pointing at Milestone 1.
- Tailor `.claude/agents/code-reviewer.md` (spec-drift checks and the pitfalls list) and the `CONFIG` blocks in `tools/check.py` and `tools/hooks/post_edit.py`.
- Delete `KIT_README.md` when no placeholders remain.

## 4. Review and commit
- Show {{OWNER}} a short summary: success criteria, requirement groups and counts, milestone list, any open questions parked in the spec.
- Once approved: `git add -A`, commit `spec: project kickoff`, push.
- Suggest next: run `SETUP.md` on each machine, then "/milestone 1".
