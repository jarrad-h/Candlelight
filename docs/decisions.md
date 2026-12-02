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

## 2026-11-29 — First system Mothership, first module *Another Bug Hunt*; theatre of mind; solo — module superseded by 2026-11-30 / first module Ypsilon 14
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

## 2026-11-30 — First module is *The Haunting of Ypsilon 14*, not *Another Bug Hunt*; modules drop in via manifests (success criterion 7, C14)
Ypsilon 14 replaces Another Bug Hunt across Phase 1 (m3 ingestion, m6 assets, m7 playthrough). The MVP must not be scoped around one module: a module is added by writing a source manifest and running the Codex, with no module-specific code.
Why: Ypsilon 14 is much smaller, which suits a solo MVP session and a cheaper first ingestion; a drop-in design keeps later modules free.
Rejected: Ypsilon 14 for m3 testing with Another Bug Hunt kept as the m7 playthrough (two modules to ingest and tune in one phase).

## 2026-11-30 — Mothership is ingested from a manifest of four books with roles (C14) — equipment rule superseded by 2026-11-30 / equipment from whichever book holds it
`data/sources/mothership.json` lists `player_survival_guide.pdf` (`core_rules`: stats, saves, resolution, stress/panic, wounds, conditions, action map, creation), `data_table.pdf` (`tables`: main source for item, cost and equipment stats; the guide's equipment pages are not re-extracted; a rules table found in both books keeps the guide's version and the duplicate is flagged), `warden_operations_manual.pdf` (`gm_guide`: rules index only in m1, distilled into Narrator guidance when the Narrator is built in m2) and `mothership_character_sheet.pdf` (`creation_sheet`, listed but unused while the guide covers creation). The manifest holds file names and roles only, never book content.
Why: one name to type; roles tell the Codex what each book is for, so the same pipeline takes any system or module.
Rejected: PDF paths on the command line (easy to get wrong, nothing records which books built a schema).

## 2026-11-30 — Ingestion is paid for once: step cache, estimate → approve → run, ingest cap (C15, C16)
Each model step's result is cached under a fingerprint of page text, prompt file, output schema version and model; reruns only call the API for changed steps, and modules reuse the compiled system. Splitting, the blank/art-page filter and the rules index are local and free. Pages go as text, plus the page image only for tables, stat blocks or pages with too little readable text. Classify and extract use the Batch API with a cached shared prefix; compile is a normal call. `codex estimate` writes a plan; `codex run <plan> --approve` runs only that plan, refuses if anything changed, and stops at `ingest_cap_usd` (US$10 per run). A model change in `tiers/` counts as a change and re-runs at full price, shown in the estimate first.
Why: Jarrad wants an initial build that informs the Codex and the Narrator and is never re-parsed through the API; no surprise spend.
Rejected: keeping old results after a model change until a manual refresh (you couldn't tell which model built what); per-run ingestion with no cache (US$3–8 each time).

## 2026-11-30 — Codex m1 choices: Mid compiles the schema into a declarative format; Codex agents only; recordings git-ignored (C5, C7, H2, D7)
The system schema is filled by a Mid call into a small versioned declarative vocabulary (dice expressions, roll-under/over, advantage, criticals, table lookups) that the m2 engine runs; pydantic validates it. m1 defines only the Codex agents it uses; game agents arrive with the milestone that runs them. Recorded live responses go to git-ignored `library/recordings/` because they contain book text; test fixtures are hand-written. In m1, data reload is the `reload` debug command only (no file watcher). The schema review is a Markdown sheet in `library/compiled/<system>/review.md` with page references.
Why: keeps Mothership's numbers in data (success criterion 6) and owned text out of the repo.
Rejected: hand-coding Mothership mechanics with extraction only filling tables (breaks criterion 6).

## 2026-11-30 — The compiler fills a flat, all-required "wire" shape, converted to the schema in code (C7)
Anthropic structured outputs allow at most 24 optional and 16 union-typed properties per request; the system schema has far more. Agent output schemas therefore have every field required and no unions (empty string, page 0 or an empty list means "not set"; every step is one model whatever its `op`), and `codex/wire.py` converts them to `SystemSchema`, where pydantic and the validator catch malformed output and feed the repair call. A unit test keeps every output schema at zero optional and zero union properties.
Why: found in code review before the first live run; the original schema would have returned 400 on every compile call.
Rejected: compiling in several sections (more calls, cross-section references harder to validate); relaxing the schema to free-form JSON (loses the API's shape guarantee).

## 2026-11-30 — Percentile dice read 0-99: 00 counts as zero (E2, data units)
d100 values in data and the engine run 0-99, with 00 the lowest roll. Compiled rolls carry `zero_based`, so a system that reads 1-100 can still say so per roll without a format change.
Why: matches how Mothership reads percentile dice; Jarrad's call.
Rejected: 1-100 with 00 = 100 (the kickoff unit note; would invert Mothership's lowest roll).

## 2026-11-30 — Compile the system schema in three sections (C7)
The first live Mothership run failed at compile with API 400 "compiled grammar is too large": the whole-schema output was within the documented optional/union limits but over an undocumented grammar-size limit. Compile now runs as three calls with their own small output schemas: core (stats, saves, resources, resolutions, skills, crunch default), mechanics (mechanics, conditions) and creation (creation, action map). All three share one cached system prompt holding the records; each gets its task prompt and the earlier sections in the user content. Each section is cached on its own; validation errors are traced to the section that owns them, and only that section is repaired (later sections re-run if an earlier one changed).
Why: keeps the API's shape guarantee while staying under the grammar limit; a failure in one section doesn't cost the others. Jarrad picked this option.
Rejected: one call without structured outputs (more repair calls, no shape guarantee); steps as parsed text lines (larger rewrite, weaker typing).

## 2026-11-30 — Reference (look-up) tables in the system schema; extraction skips worked examples (C3, C7)
The schema gains `reference_tables`: named entries with key/value fields and optional effect steps, for tables you look things up in rather than roll on (cover and armour, radiation levels, services and prices). The extractor gets a `reference_table` record kind with `entries`, and is told not to extract records from worked examples of play or sample dialogue. Backward compatible: `schema_version` stays 1.
Why: the first Mothership compile dropped cover, radiation and medical treatments as "no dice / no rows", and picked up prices from play examples. Jarrad approved both changes in one re-extraction (classify stays cached).
Rejected: hand-entering those tables in a corrections file (doesn't help the next system or module).

## 2026-11-30 — Invalid compiled steps become flagged GM notes; repairs no longer cascade (C5, C7)
When the compiled schema has a rule step the validator rejects (an `adjust` with no amount, an unknown ID in a `when`), the step is replaced by a `note` step that keeps what it said, and a review flag is raised, instead of failing the schema or paying for a repair. Other errors still go to the repair call. Compile sections are now keyed on the records the compiler reads (item records excluded: code attaches them) and on the IDs of earlier sections rather than their full text, so repairing a value in an earlier section doesn't re-run later ones; results under the old keys are found and migrated. Resources may have no `max` (no upper limit, e.g. credits).
Why: the third Mothership run cost US$1.72, mostly a core repair cascading into mechanics and creation, and ended on one bad step. Jarrad picked this (option 1) to avoid another paid run.
Rejected: a paid repair of the mechanics section (US$0.60-0.90, with creation re-running).

## 2026-11-30 — Equipment is extracted from whichever book holds it; compile ignores new data records (C3, C7, C15, C16)
The rule "skip the core book's equipment pages when a `tables` book exists" is dropped: the Mothership Data Tables are the Warden's quick-reference sheets and hold no weapon, armour or gear lists, so no items were extracted at all. Compile sections are now keyed on the rule records only: items, tables and reference tables are attached by code, so pages that add only those don't re-run compile (older keys are migrated before new pages are extracted). If a plan expected compile to be fully cached and a run finds otherwise, the run stops before compile and asks for a new estimate.
Why: found with the `codex-pages` summary on the first full Mothership compile; Jarrad approved extracting the 7 skipped guide pages and keeping compile cached.
Rejected: keeping compile keyed on every record (a new table would re-run compile, about US$0.60-1.00).

## 2026-11-30 — `codex run --keep-compile`: attach new tables and items without recompiling (C7, C16)
A run can reuse the last schema's compiled rules (stats, saves, resolution, mechanics, conditions, skills, creation, action map) and attach the current tables, reference tables and items, with no compile calls. `review.md` lists the rule records the kept compile has not seen; a normal run compiles them.
Why: the 7 newly extracted equipment pages added rule records, which would re-run all three compile sections (about US$0.60-1.00). The m1 done criterion was already met, and m2 will change compile inputs anyway (corrections file, Narrator guidance), so one paid compile in m2 covers both. Jarrad picked this (option B).
Rejected: recompiling now (pays twice once m2 changes the inputs).

## 2026-11-30 — m2 plan defaults: corrections overlay, Codex guidance step, module graph v1, streamed Narrator with tool-call beats (C7, C9, E7, H3, H8, K2, N1, N2, N4, N9, S1–S3, D8)
Jarrad accepted all eleven proposed defaults for m2 (listed under milestone 2 in the spec). The main ones: corrections are an overlay applied after every compile, so a recompile never loses them and applying them is free; the Warden's manual becomes paraphrased GM guidance in `library/` via one Mid call in the same paid run as the recompile; the module graph format is defined now so the hand-written scenario and m3's compiler share it; narration streams as text with beats as tool calls; the engine rolls before narration; the spend cap counts live spend only; every turn auto-saves and each session keeps its model responses for replay; a rule-driven fake Narrator makes the loop playable without spend.
Why: one paid Codex run covers both the corrections' companion recompile and guidance; streaming prose with structured beats keeps latency low while the engine keeps authority; free fake play keeps iteration cheap.
Rejected: corrections applied as input to the compiler (lost or re-paid on every recompile); a structured `{prose, beats}` JSON Narrator output (cannot stream prose cleanly); skipping the Warden's manual for m2 (the Narrator would run on a generic persona only); counting fake costs towards the cap (smoke runs would trip it).

## 2026-11-30 — Saves carry their lineage; loading a save abandons the later line of play (S1-S3)
Each save records which turn-log and model-response rows led to it. Loading a named save marks exactly those rows active; turns played after it on the old line stay in the file but drop out of the Narrator's recent turns, the resumed story and replays. Replays start from a named save, compare state after every row, and re-apply debug edits, which are logged as turns. A turn that fails part-way sets its logged responses aside.
Why: found in the m2 code review: after a load, the Narrator was told about turns that never happened and replays diverged.
Rejected: cutting the turn log on load (loses the abandoned line for debugging); a "load marker" row (breaks when loading a save taken on an abandoned line).

## 2026-11-30 — Intent Parser and Rules Clerk never step up to Mid; guidance per system is fine for now (H7, H3, N3)
Both agents retry schema failures on Small and do not escalate on low confidence; a low-confidence intent becomes a clarifying question to the player (H4). `escalation.to_tier` is removed from their data files, so the escalation code stays available for other agents and mods.
Why: keeps the critical path at one Small plus one Mid call (success criterion 2); a clarifying question is cheaper and fairer than a guess at Mid. Jarrad's answers to the review questions: retry on Small (Q1), lower the retry threshold so clarifying questions don't escalate first (Q2: moot once there is no step-up), and Narrator guidance looked up by system ID is fine for now (Q3).
Rejected: stepping up to Mid on low confidence (a second Mid call on some turns).

## 2026-11-30 — Playtest additions: out-of-game questions, NPC harm and mechanic beats, inventory list, mediscan, cache reorder in m4 (H11, E10, E6, V9, V8, H10)
After the first live session Jarrad accepted these recommendations. Out-of-game questions (H11) and NPC harm with an `apply_mechanic` beat (E10) are built in m2, because play hit them at once and combat is in Phase 1 scope (the m3 clue relocation needs NPC deaths). The Narrator should not always pre-clarify; sometimes the player acts without knowing the outcome. Inventory is a plain list now, with starting gear in m3 and the full panel in m5 (V9). The mediscan body readout and heartbeat join the Mothership theme in m5 (V8). Reordering the prompt so recent turns cache is an m4 design item (append-only block plus rolling summary), measured before and after.
Why: in the live playtest an attack on an NPC could only be described, not recorded (she would still be alive next turn); a rules question confused the Narrator; costs are fine but caching more of the prompt is the lever that doesn't touch prose.
Rejected: trimming recent turns or ledger entries in the packet (risks a forgetful Narrator); a sliding window of recent turns before the packet (changes every turn, so it would not cache).

## 2026-12-01 — m3 plan defaults: modules compile against the compiled system; full review on demand; criterion 1 relaxed for Ypsilon 14 (C4, C6, C9, C10, C13, N6, V9)
Jarrad accepted all eight proposed defaults. A module compiles against its system's compiled schema (on the PC, the full Mothership schema with corrections; the homebrew rules only in tests). Spoiler-safe `review.md` stays the default; `codex full-review` writes the whole compiled module for checking ingestion against the book, because for this first module Jarrad wants to see exactly what made it into the library. Success criterion 1 no longer requires playing Ypsilon 14 unread; blind ingestion and play are proven on the next module. Module compile runs at Top in sections; second pass and settle run for modules only; C13 re-verifies NPC stat blocks only, in the background, fixing the session value and listing a correction; N6 uses engine detection plus a Narrator `relocate_clue` beat with optional compiler hints; starting gear via `grants_items`, filled for Mothership by one approved recompile. m3 is built on `m3-module-ingestion`.
Why: troubleshooting the first module compile needs the real content side by side with the book; keeping the spoiler-safe path as the default keeps later modules blind. Top for the module compile because visibility and clue paths are the judgement-heavy part and Top is only about twice Mid.
Rejected: a per-manifest `review: full` setting (easy to leave on for a module meant to be blind); automatic clue moves to precomputed fallbacks (a fixed list can't follow how play actually broke the plan); second pass for Mothership now (its schema is already hand-reviewed).

## 2026-12-01 — Clues fail forward; GM craft is a Narrator skill; C13 attack intents in data (N6, C13, H2)
Jarrad's answers to the m3 review questions. N6: critical clues fail forward. A stranded clue (holder dead, place out of reach) is moved into reach; a missed clue may be moved into the player's path when their course makes coming back unlikely; nothing the player knows the whereabouts of moves without a shown in-world cause; off-stage NPCs may receive a clue when that moves the story on. The engine checks the destination (reachable node or living NPC); the judgement lives in a new "game-mastering craft" skill (`prompts/game/skills/gm_craft.md`) that agent definitions can list under `skills`, appended inside the cached prefix. C13: the intents that make an NPC matter are a data list (`verify_on_intents`), not the hard-coded `attack`.
Why: a GM's job is to keep the story moving; teleporting known items breaks trust; the craft is reusable and belongs in data, not code.
Rejected: relocating only stranded clues (missed clues would dead-end the story); an engine rule for "the player knows where it is" (state can't tell reliably; left to the Narrator).

## 2026-12-01 — Fake-backend results are cached apart; failing compiles never replace good output (C12, C15, C16)
A fake Codex run on the real Mothership books cached a canned answer under the live key and overwrote the valid schema. Fake results now go to `cache_fake/`; a schema or module graph that fails validation goes to `*.rejected.json` beside the last good file (`codex correct` starts from it); `codex run` refuses the fake backend on real books.
Why: a test convenience must never be able to corrupt paid, hand-reviewed output.
Rejected: putting the backend in every step fingerprint (would have re-priced every cached live step).

## 2026-12-01 — Module errata are ruled once and kept; time runs on an in-game clock; both in m4 (N11, E11)
Errata (option C of three): the module compiler writes GM-only interpretations where the module's wording doesn't fit the system (Ypsilon 14 says "Hits" where Mothership means Wounds), loaded as precedents; play-time interpretation rulings persist per module in the library; silent unless critical and unclear. Time (option B): an in-game clock in minutes, default action costs from data, Narrator adjustment within engine-clamped bounds, timers on clock thresholds, real-time module rules read as in-game minutes 1:1. Both are built in m4 with cost telemetry.
Why: published modules have human errors and real-time mechanics; a good GM infers intent, rules once and stays consistent, and solo text play has no shared wall clock.
Rejected: compile-time only or play-time only interpretations (each misses cases); converting times to turns at a fixed ratio (a glance and a long search would cost the same); wall-clock time (doesn't suit a pausable text game).

## 2026-12-01 — Compiled room details are hidden until revealed (C9, E9)
A code rule, not compiler judgement: every detail of a compiled node is `discoverable` (gm_only stays gm_only); the node description carries the first glance. The map prompt change that asked the compiler for this was reverted, so the cached Ypsilon 14 map stays valid and nothing is re-paid.
Why: the compiler marked "Mike's old bunk has been cleaned out" as visible on entering; a structural rule fixes every module for free, and the Narrator still sees all details and reveals them as the player notices them. Jarrad picked this (option B).
Rejected: re-running the map section with a stricter prompt (US$0.35-1.45, and still a judgement call per module).

## 2026-12-02 — Playtest-driven play quality becomes m4; cost telemetry moves to m5 (E12, E13, E14, H12, V10, E11, N11)
From the first Ypsilon 14 playtests Jarrad picked: editable choices (sent unedited they stay a choice, no Intent Parser call; edited they are free text) (A1); NPCs seen, then introduced by name, then read by impression, with a compiled descriptor (B1); NPC whereabouts in engine state with a move/follow beat and a GM-only task note (C1); gear with quantities and uses, spent and gained by validated beats (D1); every roll waits for an explicit Roll button, no extra model call (E1). These, with the in-game clock and the rulings book, form a new m4 "Play quality"; cost telemetry becomes m5 and the later milestones shift by one (VN UI m6, assets m7, polish m8). m3 merged.
Why: each note came from real play and changes what a session feels like; telemetry is better tuned on sessions that already have them.
Rejected: folding them into m4 with telemetry (too large a milestone); NPC tracking in the ledger only (what failed in play); keeping automatic rolls (players should know when they are rolling).

## 2026-12-02 — m4 plan: committed rolls, fuzzy timers, one targeted Ypsilon 14 recompile (H12, E11, E12, E13, E14, N11, C9)
Rolls from the action map wait for the Roll button with no Narrator call; backing out is allowed unless the roll is marked `committed` for a narrative reason (Jarrad). Timers are fuzzy: dice intervals, jitter on fixed intervals unless `exact`, and an `adjust_timer` beat for narrative reasons within data bounds (Jarrad: the player must not learn "every 10 minutes the monster comes out"). Ypsilon 14 re-runs only its NPC and rules sections, loaded with every field foreseeable for them (descriptor, start_known, start_task, appearance, carries; minute timers, clock_start, interpretations, item trigger effects); the rules section splits in two because its output schema is at the API grammar limit. The module cache key is narrowed to what each section uses, read through the legacy key once. Module rules extensions stay for later (Jarrad): they will be a new downstream section. m4 works on branch `m4-play-quality`.
Why: only already-compiled books pay for format changes, so batching the foreseeable fields for the sections being re-run, and keeping later needs in new sections, keeps paid re-runs to one.
Rejected: a full four-section recompile now (about US$0.6 more for no new data); fixed-interval timers (predictable); forcing every roll once shown (a player can reconsider an action that hasn't happened yet).

## 2026-12-02 — NPC presence is its own state; a continuity checker runs before beats apply (E15, H13)
Presence (visible, obscured, hiding, remote; disguised and heard_of reserved) is separate from what the character knows (E12) and from fact visibility: Dana's "[discoverable]" description is right for its text (her bunk's contents) but had been read as "can't be seen". Visible NPCs are seen automatically. The module compiler writes `start_presence`; Ypsilon 14 re-runs its NPC section to test that ingestion gets it right without Jarrad checking the module (Jarrad: ingestion must work blind). C2 (Jarrad): a Small continuity checker after the prose streams and before beats apply proposes only beats the prose shows but the Narrator missed; validated by the engine; a leaked name is flagged and introduced. Success criterion 2 allows two Small calls on the critical path.
Why: the Narrator missed reveals, an introduction and an item in play; firm engine rules (presence) plus a cheap second look (checker) beat relying on one model remembering.
Rejected: holding prose back for a check (loses streaming, slower); folding the check into the post-turn Scribe (fixes a turn late); free hand corrections for Ypsilon 14 presence (Jarrad would have to know the module).

<!-- Template:
## YYYY-MM-DD — <Decision in one line> (IDs)
<What was decided, in a sentence or two.>
Why: <reason>.
Rejected: <alternative> (<why not>).
-->
