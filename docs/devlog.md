# Devlog

One entry per milestone: what was built (by requirement ID), deviations from the spec and why, known issues, and the key tuning values at the end of the milestone. Newest first. Session wrap-ups and playtest notes go under the milestone they belong to.

---

## Milestone 1: Codex v0 (2026-11-30, not merged)

### Stopped at / Next step
Stopped at: m1 built and GREEN on `m1-codex-v0` in a cloud session with the fake backend; handed over for playtest.
Next step: on the Windows PC, put the three PDFs in `library/sources/`, run `codex estimate mothership`, approve the plan if the cost looks right, then hand-review `library/compiled/mothership/review.md` (stats, saves, resolution, panic).
Open questions carried forward:
- Percentile dice: data units say d100 values are 1-100 (00 = 100), but Mothership reads 00-99 with 00 low. The schema supports `zero_based` dice; confirm which reading the engine uses (m2).
- Gemini MCP server choice (m6); Google AI Pro credits for API-key usage (before m6).
- *The Haunting of Ypsilon 14* structure vs solo session length (m3).

### Built
- **Data requirements, H1, H2, D7:** DataLoader for every type (`game.json`, `tiers/`, `agents/`, `dial_presets/`, `themes/`, `style_bibles/`, `scenarios/`, new `sources/`). Unknown fields, folders and references are errors listed with file and field; `mods/` replace by ID; `mods/game.json` merges fields; `DataStore.reload` keeps old data on failure. `python -m candlelight.data.validate` lights up check stage 2.
- **C7, C5:** compiled system schema format v1 (`data/system_schema.py`): stats, saves, resources, resolutions, mechanics as flat steps, tables, conditions, skills, items, creation, action map, crunch default; dice and expression parser (`data/expr.py`); semantic validator (refs, dice, ranges, table coverage). Hand-written homebrew Salvage Rules in `data/scenarios/derelict_station.json`.
- **H9, K1, K5, D8:** one model client (`llm/`): agent -> tier -> model from data; `fake` (default), `recorded` and `live` backends; live uses structured outputs, a cached system prefix and the Batch API when the agent says so; live responses recorded to `library/recordings/`; a cost-log row per call in `var/candlelight.db`.
- **C1-C3, C8, C12, C14-C16:** `python -m candlelight.codex estimate|run|status|search`. Source manifests (`data/sources/mothership.json`, `salvage_rules.json`); local split and FTS5 rules index (all books, Warden's manual included, free); classify (Small, batch) and extract (Mid, batch) with a fingerprinted step cache; compile (Mid) with one repair call on validation failure; tables and items attached by code from extracted records; outputs and `review.md` in `library/compiled/<manifest>/`.
- **D2:** `debug_commands` (`help`, `reload`, `tier`, `tiers`, `backend`, `cost`, `codex-status`) and a console (`python -m candlelight.debug`).
- **Prompts:** `prompts/codex/page_classifier.md`, `record_extractor.md`, `schema_compiler.md` (system-agnostic).
- **Tests:** 98 pytest tests (loader rules with 20 broken fixtures, mods, reload, schema validator, client and tier switching, fake backend, cost arithmetic, record validation and diff, split, rules index, pipeline approval/staleness/cache/cap, debug commands). Smoke: full Codex run on a hand-written fixture book with the fake backend.

### Deviations and why
- C5's diff code is built and fixture-tested but has no second pass to compare until C4 (m3), as agreed.
- Equipment pages in the Player's Survival Guide are not extracted when the manifest has a `tables` book, so they are not cross-checked against the Data Tables in m1 (I said they would be flagged). Duplicate tables and items that are extracted from both books are flagged and the higher-priority book kept. A cheap cross-check can come with C4's diff in m3.
- Single commit for the build rather than one per slice: the loader, client and Codex import each other's models, and the hard rule is GREEN before every commit.
- `pillow` added (pypdfium2 needs it to save page images); `fpdf2` is a dev-only dependency for rendering the fixture book.

### Review (code-reviewer) fixes
- (pending)

### What to look at (playtest)
- See the checklist in the handover message; everything except the live ingest can be checked with the fake backend.

### Known gaps and questions
- The live backend has not been run against the API (no key in the cloud); first live run is the real test.
- Estimates before classification are upper bounds (every page assumed extracted with its image).
- K3 budget enforcement and H7 escalation are data fields only until m4 / m2.

### Key tuning values
- Tiers: small `claude-haiku-5-5`, mid `claude-sonnet-5-5`, top `claude-opus-5-5` with list prices; batch discount 0.5.
- `ingest_cap_usd` 10.00; blank page under 40 chars; image sent under 400 chars or for table/stat-block/equipment/creation pages; images 1568 px long edge; flag below confidence 0.7; one compile repair.
- Agents: classifier small/batch/effort low/2048 max tokens; extractor mid/batch/effort medium/16000; compiler mid/effort high/64000.

### Cost (from the cost log)
- No live calls this milestone (fake backend only). Fake smoke run on the 7-page fixture: 9 calls, US$0.03 at list prices (no real spend).

---

## Project kickoff (2026-11-29)

### Stopped at / Next step

Stopped at: spec, decisions, scoping snapshot and workflow files tailored for the web stack on `main`; no game code yet.

Next step: run SETUP.md on the Windows PC (Python 3.12, uv, Node 24 LTS, API keys in `.env`, PDFs into `library/sources/`), then plan Milestone 1 on `m1-codex-v0`.

Open questions carried forward:
- Gemini MCP server choice (decide at the start of m6).
- Whether Google AI Pro Cloud credits cover Gemini API-key usage (check before m6).
- *The Haunting of Ypsilon 14* structure vs solo session length (m3).

<!-- Milestone entry template:

## Milestone N: <Name> (dates, merged YYYY-MM-DD)

### Stopped at / Next step
Stopped at: …
Next step: …
Open questions carried forward:
- …

### Built
- **E1–E3:** …
- **D4:** …
- **Tests:** …

### Deviations and why
- …

### Review (code-reviewer) fixes
- …

### What to look at (playtest)
- E2: start a session, `debug force-roll 05`, expect a critical success.

### Known gaps and questions
- …

### Key tuning values
- …

### Cost (from the cost log)
- Session length, turns, total US$, cost per turn, cache-hit rate, escalations, Top step-ups.

### YYYY-MM-DD — Playtest notes (Jarrad)
- Note → bug / tuning (file: old → new) / design change (spec ID)

### YYYY-MM-DD — session wrap-up (<machine>)
Branch: …
Done: …
Stopped at: …
Next step: …
Open questions: …
Check: GREEN | RED (…)
-->
