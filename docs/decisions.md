# Decisions

Append-only. Newest at the bottom. Each entry: date, decision, why, alternatives rejected. Cite requirement IDs in the heading where they apply.
The spec says *what*; this file says *why*, so nobody (human or Claude) re-litigates a settled call. When a decision is replaced, add a new entry and mark the old heading "— superseded by <date/title>"; don't delete it.

Entries dated 2026-11-29 were settled during scoping (see `docs/scoping.md`) and kickoff.

## 2026-11-29 — Workflow: repo is the single source of truth; Claude Code is the primary surface
Why: design, build, test and playtest notes all land against the repo, so any machine or session can resume from it. Chat-only agreements get lost. The Claude Doc scoping doc is a snapshot in `docs/scoping.md`; the spec supersedes it.

## 2026-11-29 — Platform: web app, Python backend + Svelte frontend (not Godot)
Python 3.12 with FastAPI, managed by uv; Svelte 5 + Vite + TypeScript frontend; pytest and vitest.
Why: the core work is HTTP/JSON model calls, PDF ingestion and text-heavy UI. Python has the best PDF and agent tooling; HTML/CSS handles typography, streaming text, CRT effects, SVG maps and layered sprites well. Svelte keeps the UI code small.
Rejected: Godot (the template's default; better for animation and grids, worse for text UI and HTTP-heavy work, and theatre-of-mind needs neither); React (heavier for a solo project); TypeScript backend (weaker PDF and ML tooling).

## 2026-11-29 — Data format: JSON definitions with string IDs, validated by pydantic models
Why: hand-editable, diffable, hot-reloadable; explicit references; pydantic gives typed models and clear errors. `mods/` files with the same ID override `data/` ones from day one.

## 2026-11-29 — Owned books never enter the repo; compiled content lives in git-ignored `library/` (C12)
Why: the PDFs are Jarrad's own purchased books, for personal use only; committing them or their compiled text would distribute them. Hand-written test content in `data/scenarios/` gives tests and cloud sessions something to run.
Rejected: committing compiled schemas (still a derivative of the books).

## 2026-11-29 — The engine owns all state; models only propose beats (E5, E6, H3)
Why: LLMs drift, fudge numbers and forget. A deterministic engine with validated beats keeps rules fair, makes saves exact and lets tests check behaviour without a model.
Rejected: letting the Narrator track state in prose or free-form JSON.

## 2026-11-29 — Model tiers in data, never model IDs in code (H1)
Small = Claude Haiku 5.5, Mid = Claude Sonnet 5.5, Top = Claude Opus 5.5 at kickoff.
Why: model names change; tiering is the main cost lever and should be tunable without code.

## 2026-11-29 — One Mid call per turn on the critical path; Small models for narrow structured jobs; code first (H3–H8)
Why: keeps per-turn cost flat and latency low; small models are reliable when given a schema and a short input; players only read the Narrator's voice.
Rejected: one big model doing everything per turn (cost, latency, drift); many mid-tier agents per turn (cost).

## 2026-11-29 — Tests and checks never call a live model; one client with a fake/recorded backend (H9, D8)
Why: `tools/check.py` must be free, fast and deterministic, and cloud sessions have no API keys. Recorded responses also make saves replayable (S2).

## 2026-11-29 — First system Mothership, first module *Another Bug Hunt*; theatre of mind; solo
Why: Mothership's core mechanics are small enough to enforce fully in the engine, so the hard parts are tone and dread, where the Narrator is strongest. Jarrad owns the PDFs. Its lo-fi look also hides compositing seams.
Rejected: D&D 5e first (much larger rules surface; grid combat pressure).

## 2026-11-29 — Crunch dial in three layers; adjudication policy is code (E7)
Hard mechanics always enforced; adjudication policy and narrative weight move with the dial; setting from system default, then module override, then player. Rulings become precedents in the ledger (N5).
Why: lets one engine serve crunchy and freeform systems, and keeps freeform rulings consistent.

## 2026-11-29 — Narrator may step up to Top in the MVP when the dial is towards story (N4)
Why: Jarrad wants the best prose available while the MVP is evaluated; every step-up is logged so its cost shows on the dashboard (K4). Revisit after m4.

## 2026-11-29 — Spend cap: US$5 per session hard cap, warning at US$3.50 (K2)
Why: a starting guess to keep a few-hour session well inside Jarrad's budget. Claude API calls are billed per token, separately from a claude.ai plan, so the cap is in dollars. Revisit with m4 telemetry.

## 2026-11-29 — Named saves with RNG state and model-response log (S1, S2)
Why: makes bugs reproducible exactly, which matters more than convenience autosaves during the MVP.

## 2026-11-29 — Image models: Nano Banana 2 default, Nano Banana Pro for hero assets (A3)
Why: Nano Banana 2 (`gemini-3.1-flash-image`) is Google's all-round image model with good multi-reference consistency; Pro (`gemini-3-pro-image`) for the assets seen most. Nano Banana 2 Lite only for simple props, as it isn't built for multiple reference images.
Rejected: Gemini 4 Hydrogen (a text model, not an image model). Which MCP server is still open (spec review list).

## 2026-11-29 — Player notes hidden from the Narrator by default (V6)
Why: a GM that reads the player's theories steers towards or away from them. Sharing is per note, opt-in; the Recapper always sees notes.

## 2026-11-29 — Milestones follow the scoping doc's seven phases, one branch each (`m<N>-<slug>`)
Why: each phase already ends in something checkable; text loop and cost telemetry come before visuals so the harness is proven before art adds spend.

## 2026-11-29 — Machines: Windows PC(s) plus Claude Code cloud sessions from the phone; repo at `C:\Dev\Candlelight`
Why: same workflow as Terminal Velocity. Cloud sessions have no `library/` and no API keys, so they work against `data/scenarios/` and the fake backend.

<!-- Template:
## YYYY-MM-DD — <Decision in one line> (IDs)
<What was decided, in a sentence or two.>
Why: <reason>.
Rejected: <alternative> (<why not>).
-->
