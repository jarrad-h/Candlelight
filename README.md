# Candlelight

A solo, LLM-run tabletop RPG that plays published modules as an illustrated visual novel, in the spirit of a good human GM at the table. Give it a ruleset and an adventure module you own; **The Codex** compiles them, and **The Narrator** runs the session.

Current stage: Phase 1 — Mothership MVP (*The Haunting of Ypsilon 14*). See [docs/spec.md](docs/spec.md) for scope, requirements and milestones.

## Running

First-time machine setup is in [SETUP.md](SETUP.md).

1. Backend: `uv sync`, then `uv run uvicorn candlelight.api.app:app --reload`.
2. Frontend: `npm --prefix frontend install`, then `npm --prefix frontend run dev`, and open the URL it prints.
3. To play without API spend, set `CANDLELIGHT_MODEL_BACKEND=fake`. For debug tools, set `CANDLELIGHT_DEBUG=1`.

Your own rulebook and module PDFs go in `library/sources/` (git-ignored). Compile them with the Codex (from milestone 1).

## Controls

| Input | Action |
| --- | --- |
| Click a choice | Take that action |
| Type in the text box, Enter | Do anything else |
| Click the dice | Roll when a check is called |
| Debug panel | Visible in debug mode only (`CANDLELIGHT_DEBUG=1`) |

## Data and mods

Tunable definitions are JSON files in `data/` (fields in [data/README.md](data/README.md)); prompts are in `prompts/`. Files in `mods/` with the same ID replace the originals. Compiled book content stays in `library/` and is never committed.
