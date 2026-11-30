# Candlelight — guide for Claude Code

Candlelight is a solo, LLM-run tabletop RPG that plays published modules as an illustrated visual novel, in the spirit of a good human GM at the table. It's a web app: a Python backend (FastAPI) and a Svelte frontend. **The Codex** compiles rulebooks and modules into structured data; **The Narrator** runs the session. The current goal is **Phase 1 — Mothership MVP, described in `docs/spec.md`**. Read it and `docs/decisions.md` before starting any milestone; requirement IDs (C, E, H, N, V, A, K, S, D) come from them. `docs/scoping.md` explains the reasoning behind the design.

## How we work (read every session)

- **Source of truth:** `docs/spec.md` (what), `docs/decisions.md` (why), `docs/devlog.md` (what happened). Nothing lives only in chat. If a conversation changes the design, the spec changes in the same session.
- **Skills:** `kickoff` to set the project up from a pitch, `design` for design talk (no code), `milestone` to build requirement IDs (plan → approve → build → test → playtest handover), `playtest` for Jarrad's feedback (bug / tuning / design change). Use them even if Jarrad doesn't name them.
- **Sessions:** run the `start` skill at the beginning of every session and `wrap-up` at the end, even if Jarrad doesn't name them. Session history doesn't travel between machines; the devlog "Stopped at / Next step" note does.
- **Pinned toolchain:** Python 3.12 (via uv, `uv.lock` committed), Node 24 LTS (`package-lock.json` committed). Every machine uses the lockfiles; don't upgrade a dependency without saying so in the plan.
- **Requirement IDs** are stable references. Cite them in commits, tests and devlog entries.
- **Verify, don't guess:** after code changes, run `python tools/check.py` and, where the change touches play, run the app (or the fake-model smoke session) and read real errors. "It should work" is not done; GREEN plus a clean run is.
- **Tuning is data:** feel, balance, budgets, tiers and prompts change files in `data/` or `prompts/`, not code.
- **Branches:** one per milestone (`m<N>-<slug>`). Merge to `main` only after Jarrad confirms the playtest.
- **Milestones in order:** one at a time, in the order the spec lists. At the end of each, stop and hand over for playtest; don't start the next until Jarrad says so.
- **Commits:** small steps, message `m<N>: <IDs> <summary>` (e.g. `m2: E2 resolve d100 roll-under saves from the schema`). Spec-only commits: `spec: <summary>`. Mid-slice: `wip: <summary>`.
- **Ask, don't guess:** if the spec is ambiguous or a requirement seems wrong, ask. Don't expand scope beyond the current milestone.
- **Explicit answers only:** never build an option Jarrad hasn't explicitly picked. "I'll go with X unless you say otherwise" is not confirmation.
- **Check in when a fix stops being straightforward** (see the `start` skill): 30–45 min over plan, a second failed approach, or a design constraint rather than a bug.
- **Debug tools** ship with the milestone that needs them (see the spec's Milestones section).
- **Devlog:** at the end of each milestone, add an entry to `docs/devlog.md` in the same format, including the cost summary from the cost log.
- **Review:** run the `code-reviewer` agent before every playtest handover.
- **Live model calls cost money:** only run the live backend when the task needs it and Jarrad has said so; say roughly what it will cost. Default to the fake backend.

## Hard rules

- **Everything tunable comes from data.** Tier mappings, agent budgets, dial presets, spend caps, themes and style bibles live in JSON under `data/`; prompts live in `prompts/`. No tunable numbers or model IDs hard-coded in code; if a value is needed, add a field to the pydantic model, a fixture test and a documented default in `data/README.md`.
- **The engine owns all state.** `backend/candlelight/engine/` is pure (state and events in, new state out; no I/O, no model calls) and fully unit-tested. Models only propose beats; the engine validates and applies them.
- **One model client.** Every model call goes through `backend/candlelight/llm/`, which resolves tiers, enforces budgets and the spend cap, and writes the cost log. No direct SDK calls anywhere else.
- **No live API calls in tests or checks.** Tests, smoke runs and `tools/check.py` use the fake/recorded backend only.
- **Secrets stay partitioned.** The player-facing API serialises only player-visible state; `gm_only` fields and `unknown` nodes never cross it outside debug mode. Tests enforce this.
- **Owned books never enter the repo.** PDFs, compiled schemas, module graphs and generated assets for owned modules live in git-ignored `library/`. Never commit them, quote long passages from them in code or docs, or put them in test fixtures; use `data/scenarios/` and hand-written fixtures instead.
- **Prompt cache order:** stable prefix first (persona, beat definitions, schema summary, module overview), changing content last. Don't put per-turn content ahead of the cached prefix.
- **Debug code stays out of normal runs:** everything debug sits behind `CANDLELIGHT_DEBUG=1`; all debug actions go through `debug_commands`, so the panel, console and tests share them.
- **Future-proof data shapes:** when Jarrad picks a simple rule for now, structure the data so a richer rule can replace it later without a format change, and say how.

## Layout

```
backend/
  candlelight/
    api/        FastAPI routes, SSE streaming, secrets filter at the boundary
    codex/      Ingestion pipeline: split, classify, extract, diff, validate, compile
    engine/     Pure rules and state: dice, resolution, mechanics, beats, ledger
    harness/    Turn pipeline, agents, packet builder, routing and escalation
    llm/        Model client: tiers, live + fake/recorded backends, budgets, cost log
    data/       Pydantic models, DataLoader (validation, mod override, hot reload)
    store/      SQLite: sessions, saves, ledger, turn log, cost log
    debug/      debug_commands, CLI console
  tests/
    unit/       pytest for engine, harness, loader, codex
    fixtures/   loader (good, broken, mod), recorded model responses, small hand-written PDFs/graphs
    smoke/      fake-model session scripts (boot, scripted turns, must log no errors)
frontend/       Svelte 5 + Vite + TypeScript (src/, tests with vitest)
data/           JSON definitions, one folder per type (fields in data/README.md)
mods/           Same structure; files here override data/ by ID
prompts/        Prompt templates referenced by agent definitions
library/        GIT-IGNORED: sources/ (PDFs), compiled/, assets/ — owned books only
assets/         Committed assets for data/scenarios/ and UI only
tools/          check.py (one health check), hooks/post_edit.py (edit hook)
docs/           spec.md, decisions.md, devlog.md, scoping.md, art/, briefs/
```

## Conventions

- Python: type hints everywhere, pydantic models for data and agent I/O, `async` for I/O paths, ruff for lint and format.
- TypeScript: `strict` mode; Svelte 5 runes (`$state`, `$derived`, `$effect`), not legacy stores, for new components.
- snake_case for Python files, functions and variables; PascalCase for classes and Svelte components; camelCase in TypeScript.
- Data units: token budgets in tokens; costs in US dollars; d100 values 0–99 (00 = 0); cadences in turns; timeouts in seconds.
- Data IDs are lowercase snake_case strings and match the file name.
- Prefer events (SSE, typed messages) over polling.

## Checking work

- `python tools/check.py` is the one health check: data JSON parses and validates, ruff passes, pytest passes, the frontend type-checks, vitest passes and the frontend builds, and the fake-model smoke session logs no errors. GREEN before every commit. Each stage skips quietly until its files exist.
- Single pieces: backend tests `uv run pytest backend/tests`; lint `uv run ruff check .`; frontend `npm --prefix frontend run check` and `npm --prefix frontend test`; smoke `uv run python -m candlelight.smoke`.
- Run the app locally: `uv run uvicorn candlelight.api.app:app --reload` and `npm --prefix frontend run dev`. Add `CANDLELIGHT_DEBUG=1` for debug tools and `CANDLELIGHT_MODEL_BACKEND=fake` to play without API spend.
- Add or update tests in `backend/tests/unit/` for anything in `engine/`, the loader's validation rules, the harness routing, and the secrets filter.
