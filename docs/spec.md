# Candlelight Phase 1 — Mothership MVP — Requirements & Scope

Source of truth for design. Edit this file (not a chat or external doc) when design changes. Requirement IDs are stable; never renumber or reuse. Dropped IDs stay, struck through: `~~C7~~ (dropped YYYY-MM-DD: reason)`. When the phase is done, mark it complete at the top and start `docs/phase2-spec.md`, which builds on this one.

Background and reasoning: [docs/scoping.md](scoping.md). Settled calls and why: [docs/decisions.md](decisions.md).

## Purpose and success criteria

Phase 1 proves that an LLM-run table can play a published module well and cheaply: Jarrad plays Mothership's *The Haunting of Ypsilon 14* solo in the browser, from character creation to an ending, without reading the module first. Prototype-quality UI is fine; the engine, harness, data shapes and cost telemetry are keep-quality, because later systems and modules build on them.

This phase is done when:

1. Jarrad plays *The Haunting of Ypsilon 14* from character creation to an ending in the browser, solo, and the session feels like a real GM ran it (tone, fair rulings, no secrets shown by the UI before they are found). Jarrad may know *Ypsilon 14*'s content (he checks its ingestion against the book); blind play and blind (spoiler-safe) ingestion are proven on the next module. Changed 2026-12-01.
2. On the critical path a turn makes at most two Small calls (Intent Parser, continuity checker) plus one Mid (or Top) call, shown by the cost log (changed 2026-12-02 for H13); a 3-hour session stays under the spend cap.
3. Changing a tunable in `data/` (tier mapping, agent budget, dial preset, spend cap, theme) changes behaviour on the next run with no code change.
4. No `gm_only` content or `unknown` map node reaches the player-facing API, enforced by tests.
5. Any reported bug can be replayed from a named save: same seed, same recorded model responses, same result.
6. Mothership's numbers and tables come from the compiled system schema, not from engine code.
7. Modules drop in: a new module is added by writing its source manifest and running the Codex; no code names or special-cases a module (C14).

## Scope

One system, one module, one player, text-first; visuals only after the text loop and its costs are proven.

| Area | In this phase | Out (later) |
| --- | --- | --- |
| System | Mothership core rules (owned PDFs) | D&D 5e and other systems via the same schema |
| Module | *The Haunting of Ypsilon 14*; one hand-written homebrew test scenario; any module droppable in via a source manifest | *Another Bug Hunt* and other modules played end to end; multi-module campaigns |
| Players | Solo | Multiplayer |
| Combat | Theatre of mind, engine-resolved rolls | Tactical / grid mode |
| Characters | Guided creation following the compiled creation procedure | Importing existing sheets |
| Ingestion | Codex pipeline with double extraction and spoiler-safe review | Fully unattended ingestion of arbitrary books; a rules and stats checking tool for verifying a newly compiled system or module against its books (requested 2026-11-30) |
| Narration | Narrator (Mid, Top step-up), small-model agents, ledger, precedents | Voice/TTS |
| Presentation | Plain chat UI (m2), then visual-novel stage, journal, SVG map (m6) | Animations beyond the dice moment; mobile layout |
| Art | Pre-generated library and composited scenes (m7) | Live generation as the normal path |
| Cost | Cost log, spend cap, per-agent budgets, dashboard | Multi-user billing |
| Debug | Debug mode, GM view, packet inspector, fake-model mode (see D) | Player-facing cheats |

## Functional requirements

Groups: C = Codex (ingestion), E = Engine, H = Harness, N = Narrator, V = Presentation (UI), A = Assets, K = Cost, S = Saves and sessions, D = Debug.

**Codex (C)**

- C1: Split a PDF into page images and text, keeping the page number on every extracted item.
- C2: Classify each page (Small) as rules, table, stat block, location, NPC, art, map or index; skip pages that need no extraction.
- C3: Extract typed records per page type (Mid, Batch API), each carrying `source_page`.
- C4: Run a second, independent extraction (Small, different prompt) over stat blocks, tables and key numbers.
- C5: Diff the two passes and validate every record against the system schema's formats and plausible ranges; disagreements and failures are flagged.
- C6: Settle flagged records (Top) by re-reading the page image.
- C7: Compile a system schema: stats and saves, resolution procedure, hard mechanics with their tables (stress/panic, wounds, health, conditions), action map (intent → mechanic), creation procedure, crunch default.
- C8: Build a rules index searchable by text, returning citations (book, page).
- C9: Compile a module graph: nodes (description, exits, hazards, timers), NPCs (motives, secrets, voice notes, stat blocks, starting attitude), clues with what they point to (at least three paths to each key conclusion, added by the compiler where the module has fewer), triggers and flags, endings, set-piece flags; a visibility of `gm_only`, `discoverable` or `known` on every field. A node's description is the first glance on entering; its details stay hidden until revealed in play (a compiled `known` detail becomes `discoverable`; rule added 2026-12-01).
- C10: Produce a spoiler-safe review report: only flagged fields, names redacted, page references (e.g. "Creature #4: Hits extracted as 2 vs 3, page 14"). `codex full-review <manifest>` (free, no model calls) writes the whole compiled module with every field's visibility and page, for checking ingestion against the book when spoilers don't matter; blind ingestion never runs it. Added 2026-12-01.
- C11: Draft an asset plan (Small): a backdrop per location, an expression set per named NPC, recurring props.
- C12: Write compiled outputs to `library/compiled/` with a schema version; never commit them.
- C13: Re-verify an entity's record against its source page (Small) the first time it matters in play (combat starts, a key item is used). m3: NPC stat blocks only, on first harm or attack (attack intents listed in data, `verify_on_intents`), in the background; a confident disagreement fixes that session's NPC value and is listed for a correction (the compiled graph is never edited by code).
- C14: Each system and module is described by a source manifest in `data/sources/` listing its books by file name and role (`core_rules`, `tables`, `gm_guide`, `creation_sheet`, `module`); `codex` takes a manifest ID. Modules compile against an already-compiled system and never re-run it.
- C15: Every model step (classify, extract, compile) caches its result in `library/compiled/` under a fingerprint of page text, prompt file, output schema version and model; a run calls the API only for steps whose fingerprint changed. Splitting, local page filtering (blank or art-only pages) and the rules index cost no API calls.
- C16: `codex estimate <manifest>` writes a plan (per book and step: pages to run, pages cached, tokens, US$); `codex run <plan> --approve` runs only that plan, refuses if anything changed since the estimate, and stops when the run's spend reaches `ingest_cap_usd`. Nothing calls a live model without an approved plan.

**Engine (E)**

- E1: All randomness goes through one seeded dice RNG; the seed is recorded in the session.
- E2: Resolve checks and saves from the compiled schema's resolution procedure (Mothership: d100 roll-under, advantage/disadvantage, criticals).
- E3: Enforce the schema's hard mechanics: stress and panic, wounds, health, conditions.
- E4: Run character creation from the schema's creation procedure (each step a roll, choice or derived value) and produce a character sheet.
- E5: Hold game state: current node, flags, inventory, NPC attitudes, per-node knowledge state (unknown → rumoured → known → visited → cleared), clue discovery.
- E6: Validate and apply beats (`reveal`, `move_to`, `npc_mood`, `set_flag`, `offer_choices`, `request_check`, `ruling`, `apply_mechanic`, `npc_harm`, `relocate_clue` from m3); invalid beats are dropped, logged and flag the turn for the Auditor.
- E7: Apply the crunch dial's adjudication policy in code (whether a roll is called, how strictly rules are looked up); the dial setting comes from system default, then module override, then player preference.
- E8: Keep an append-only canon ledger of established facts, precedents, reveals and clue relocations.
- E10: NPC harm: `npc_harm` rolls damage (dice or a number) against an NPC's health from their stat block; at 0 they are down or dead (dead NPCs stay dead and can't act or talk). `apply_mechanic` runs a system mechanic on the character (damage, a stress check) with inputs the engine rolls. Added 2026-11-30 (playtest).
- E11: In-game clock: the game state keeps time in minutes. Each action costs a default time by kind (move, search, rest, repair, ...) from data; the Narrator may adjust it within bounds the engine clamps. Timers may fire at clock thresholds (`minutes`, "every 10 minutes", "after 90 minutes") as well as turn counts. A module's real-time rules become in-game minutes 1:1. The clock shows in the UI. Added 2026-12-01, built in m4.
- E12: Knowing NPCs: an NPC is seen before they are known. Seen: shown by a short descriptor ("a wiry miner") with attitude unknown. Introduced: the name shows once the character learns it (the Narrator marks it). Engaged: after dealing with them, attitude shows as an impression ("seems wary"), never the exact value. The module compiler writes each NPC's descriptor. Added 2026-12-02 (playtest), built in m4.
- E13: NPC whereabouts: a Narrator beat moves an NPC to a node, off-stage, or to follow the character, with a GM-only note of their task; followers move with the character; the Narrator sees every NPC's last known place and task each turn; the player sees who is with them. Added 2026-12-02 (playtest), built in m4.
- E14: Gear in use: items carry quantities and uses (starting uses from an item stat named in data, e.g. "shots"); Narrator beats spend uses, gain items and lose items, validated by the engine; the sheet updates and the Narrator reads gear from it. Added 2026-12-02 (playtest), built in m4.
- E15: NPC presence: whether the character can perceive an NPC right now is its own state, apart from what they know (E12) and which facts about them are shown (fact visibility). `visible` (in plain sight: seen automatically wherever the character is with them), `obscured` (there but not obvious: asleep, in the dark; seen on a search or when shown), `hiding` (avoiding notice; only a reveal, usually after a check), `remote` (in contact by radio, intercom or feed: can talk and change mood, can't be harmed). Reserved for later without a format change: `disguised` (seen under a false descriptor and cover name) and the knowledge state `heard_of` (the name is known, the person not yet connected to it). The module compiler writes each NPC's `start_presence`; a graph without it falls back to its description fact (known = visible, else hiding). An `npc_presence` beat changes it; `npc_move` can put someone in remote contact. Added 2026-12-02 (playtest), built in m4.
- E9: Partition secrets: the player-facing API never returns `gm_only` fields or `unknown` nodes; reveals only after a validated `reveal` beat.

**Harness (H)**

- H1: Map tiers (`small`, `mid`, `top`, `image`) to model IDs in data; code refers to tiers only.
- H2: Define each agent in data: tier, input token budget, output schema, prompt template, escalation policy, and skills (reusable prompt files in the cached prefix, e.g. the Narrator's game-mastering craft; added 2026-12-01).
- H3: Run the turn pipeline in order: input → parse → resolve mechanics → roll → build packet → narrate → validate beats → post-turn agents → background jobs.
- H4: Intent Parser (Small) turns free text into `{action, targets, approach, risk, confidence}`; choice buttons skip it; an ambiguous intent becomes a clarifying question to the player.
- H5: Rules Clerk (Small + rules index) runs only when the action map has no mapping or the case is an edge case; returns a mechanic with a citation.
- H6: Packet builder assembles the scene packet within its budget, truncating by priority (secrets for this node, present NPCs, precedents, older ledger facts); Lorekeeper (Small) ranks candidates only when over budget.
- H7: Small outputs carry `confidence`; low confidence or two schema failures means one retry at Mid; every escalation is logged.
- H8: Scribe (Small) runs after each turn, off the critical path: new ledger facts, journal entries, entity updates.
- H9: All model calls go through one client interface with a live backend and a fake/recorded backend; tests, smoke runs and `tools/check.py` never call a live API.
- H11: Out-of-game questions: the Intent Parser marks a question to the GM about rules, odds or what the character would know (`meta`); the Narrator answers it out of character, nothing in the world changes (only `offer_choices` and `ruling` beats apply), the turn and timers don't advance, and the choices and any pending roll stay. The Narrator doesn't pre-clarify every action: sometimes the player acts without knowing the outcome. Added 2026-11-30 (playtest).
- H12: Every roll is the player's: when an action calls for a roll, the turn stops at an explicit "Roll <stat/save> <target>" button; clicking it rolls and the Narrator narrates the outcome (no extra model call). The dice animation stays with V5. Added 2026-12-02 (playtest), built in m4.
- H13: Continuity checker (Small) runs after the Narrator's prose has streamed and before its beats are applied: it compares the prose with the state and the proposed beats and proposes only beats the prose already shows but the Narrator missed (reveal, introduce_npc, npc_presence, npc_move, gain_item, lose_item, use_item; never harm, mechanics, flags, money or time). The engine validates them as usual, so the turn ends with the panel matching the prose. A name used before the character was introduced is flagged (it can't be unsaid) and introduced, so the panel matches the prose. The checker may only touch NPCs at the character's place or in contact, and never repeats an item change the Narrator already made. Skipped for out-of-game answers and failed narration; switched by `continuity_check` in `game.json`. Added 2026-12-02 (playtest), built in m4.
- H10: Prompts put the stable prefix first (persona, beat definitions, schema summary, module overview without secrets) so it is prompt-cached; the changing packet comes last.

**Narrator (N)**

- N1: Stream narration to the client as it is generated (SSE).
- N2: Emit beats as structured tool calls alongside the prose.
- N3: Persona and tone come from data; the dial setting shapes narrative weight.
- N4: For the MVP, step up from Mid to Top when the dial is set towards story; every step-up is logged with its cost.
- N5: Use retrieved precedents for situations like earlier rulings.
- N6: When the plan breaks (an NPC dies, an area is skipped), relocate clues following the module's intent and record each move in the ledger. Fail forward (2026-12-01): critical clues never disappear unless the player did something overt to cause it; a clue that is stranded (holder dead, place out of reach) is moved into the player's reach; a clue that was missed may be moved into the player's path when their course makes coming back unlikely; something the player already knows the whereabouts of never moves without a shown in-world cause. A clue may go to an off-stage NPC when that moves the story forward. The engine checks the destination is reachable or a living NPC; the judgement comes from the Narrator's game-mastering craft skill.
- N7: Recapper (Small) keeps a rolling summary every ~10 turns and writes a "previously on…" at session start.
- N8: Continuity Auditor (Small) checks sampled turns and beat-failure turns against state and ledger; it only flags, never edits.
- N9: Creation Guide (Small) adds short in-world flavour to each creation step.
- N10: Step up to Top for scenes the module graph flags as set pieces.
- N11: Module rulings book: where a module's wording doesn't fit the system (a wrong term such as "Hits" for Wounds, an impossible number, a contradiction), intent is inferred and ruled once, then kept. At compile time the module compiler writes GM-only interpretations (text, reading, reason, page, confidence) into the graph, loaded as precedents at session start; low-confidence ones are flagged in `review.md` (spoiler-safe). In play, a Narrator ruling marked as an interpretation is saved per module in the library, so every later session rules the same way. Rulings are silent unless critical and unclear (then a brief GM aside, as H11). Any ruling can be promoted to a correction. Added 2026-12-01, built in m4.

**Presentation (V)**

- V1: Plain web chat UI: streamed narration, 2–4 choice buttons plus an always-available free-text box, roll results, character sheet panel.
- V2: Character creation wizard driven by the creation procedure.
- V3: Visual-novel stage rendered as layers from a layout spec (backdrop, props, NPC sprites with expressions, lighting/fog/flicker overlays).
- V4: Dialogue box with speaker name and portrait.
- V5: Dice moment: the player clicks to roll and the animation plays while the Narrator call runs.
- V6: Journal: engine facts (people, places, items, clues), player notes (loose or attached to an entity), suspicions shown apart from facts, per-note share-with-Narrator toggle (off by default; the Recapper always sees notes).
- V7: SVG map drawn from the module graph with knowledge states (rumoured = dotted outline, known, visited, cleared).
- V8: Theme skin per system from data (Mothership: CRT scanlines, monospace terminal type, amber/green accents; a mediscan body silhouette that changes colour with injury and a heartbeat monitor, added 2026-11-30).
- V10: Editable choices: clicking a suggested choice puts its text in the input box; sent unedited it counts as the choice (no Intent Parser call), edited it is sent as free text. Added 2026-12-02 (playtest), built in m4.
- V9: Inventory: what the character carries, wears and wields, with item stats (a plain list in the sheet from m2; starting gear from creation with the first compiled system in m3, via `grants_items` on creation options and steps; the full panel with the VN UI in m6). Added 2026-11-30.

**Assets (A)**

- A1: Style exploration: render one test scene from *The Haunting of Ypsilon 14* in three or four styles; Jarrad picks one.
- A2: Style bible in data, used by every image prompt.
- A3: Pre-generate the asset plan through Gemini in a background queue (Nano Banana 2 by default; Nano Banana Pro for hero portraits and key backdrops).
- A4: Each character keeps a reference portrait passed into later generations for consistency.
- A5: Post-process: background removal for props and sprites, resizing, tagging.
- A6: Asset manifest: tags per asset, named anchor zones per backdrop, one camera convention.
- A7: Scene Composer (Small) picks assets by tag and writes the layout spec; exact tag matches skip it.
- A8: Prefetch neighbours one hop away (two when idle) with a capped queue; show a themed blueprint placeholder while an asset loads.
- A9: On a cache miss with no acceptable composite, queue a fresh generation (optionally using the composite as reference) and show the composite until it arrives.

**Cost (K)**

- K1: Every model call writes a cost-log row: session, turn, agent, tier, model, tokens in/out/cached, latency, escalated, cost in US$.
- K2: Per-session spend cap from data (starting hard cap US$5, warning at US$3.50); near the cap, image generation pauses first, then Top step-ups stop; at the cap, live calls stop with a clear message.
- K3: Per-agent token budgets from data, enforced before the call.
- K4: Cost dashboard over the log: cost per turn, per agent, cache-hit rate, escalation rate, Top step-ups.
- K5: Ingestion and asset-prompt drafting use the Batch API.

**Saves and sessions (S)**

- S1: Named saves snapshot engine state, ledger, turn log, dice RNG state and model-response log.
- S2: Loading a save restores the exact state; replaying from a save with recorded responses reproduces the same turns.
- S3: A session can be closed and resumed from its latest save.

**Debug (D)**

- D1: Debug mode only when `CANDLELIGHT_DEBUG=1`; debug routes and UI are absent otherwise.
- D2: Every debug action lives in one `debug_commands` module, used by the debug panel, a CLI console and tests.
- D3: Set the dice seed; force the next roll's result.
- D4: Inspect the last scene packet, full prompt, beats and each agent's raw output.
- D5: GM view: show `gm_only` content and the whole map (debug only).
- D6: Jump to a node; set or clear a flag.
- D7: Hot-reload data; a failed reload keeps the old data and lists the errors.
- D8: Fake-model mode: play the full loop with the fake backend, no API spend.

## Data requirements

- Tunable definitions are JSON files named after their ID, in `data/<type>/`. Types: `game.json` (global settings), `sources/` (source manifests: book file names and roles, never book content), `tiers/`, `agents/`, `dial_presets/`, `themes/`, `style_bibles/`, `scenarios/` (hand-written test content, no published text). Prompt templates live in `prompts/`, referenced by agent definitions.
- Compiled book content (system schemas, rules indexes, module graphs, asset manifests) and source PDFs live in `library/`, which is git-ignored: the books are Jarrad's own and are never committed. Cloud sessions without `library/` use `data/scenarios/` and test fixtures.
- References between definitions use string IDs and are validated on load; a bad reference names the file and field.
- Unknown fields are errors. Invalid data stops the backend with a list of errors (exit 1 headless).
- Files in `mods/` with the same ID replace `data/` ones completely; `mods/game.json` overrides only the fields it lists.
- Compiled outputs carry a `schema_version`; a version mismatch is an error asking for a re-compile.
- Units: token budgets in tokens; costs in US dollars; d100 values 0–99 (00 = 0; compiled rolls that start at 0 are marked `zero_based`); cadences in turns; timeouts in seconds. Field tables and defaults live in `data/README.md`.

## Technical architecture

The engine owns all state; models only propose. Everything else is a pipeline around that rule.

```
PDFs (library/sources) ──► Codex (backend/candlelight/codex) ──► library/compiled/
                                                                   system schema · rules index · module graph · asset manifest
data/ + mods/ ──► DataLoader (validate, mod override, hot reload)        │
                                │ definitions                            │
                                ▼                                        ▼
Browser (frontend, Svelte) ◄─SSE/HTTP─► API (FastAPI) ──► Harness: turn pipeline
                                                            ├─ agents (Intent Parser, Rules Clerk, Narrator, Scribe, …)
                                                            ├─ packet builder ──► secrets filter
                                                            └─ model client (tiers → live | fake/recorded) ──► cost log
                                                          Engine (pure): dice, rules, state, beats, ledger
                                                          Store (SQLite): sessions, saves, ledger, turn log, cost log
                                                          debug_commands ◄── debug panel, CLI console, tests
```

- **Engine is pure:** `backend/candlelight/engine/` takes state and events in and returns new state; no I/O, no model calls; fully unit-tested.
- **One model client:** every call passes through `backend/candlelight/llm/`, which resolves tiers, enforces budgets and the spend cap, logs cost and can swap to the fake/recorded backend.
- **Agents are data plus a function:** definition in `data/agents/`, prompt in `prompts/`, typed input/output in code.
- **Secrets filter at the boundary:** the API serialises only player-visible state; tests assert no `gm_only` field crosses it.
- **Streaming:** narration over SSE; beats and state diffs follow as structured events.
- **Debug layer:** every debug action in `debug_commands`; panel, console and tests call it; off unless `CANDLELIGHT_DEBUG=1`.

## Content for this phase

| Content | Count | Items |
| --- | --- | --- |
| System | 1 | Mothership, from a source manifest of owned PDFs: Player's Survival Guide (`core_rules`), Data Tables (`tables`: the Warden's quick-reference tables; equipment comes from the Player's Survival Guide), Warden's Operations Manual (`gm_guide`: rules index in m1, Narrator guidance later), character sheet (`creation_sheet`, listed but unused while the guide covers creation) |
| Module | 1 | *The Haunting of Ypsilon 14* (compiled from owned PDF) |
| Test scenario | 1 | Homebrew: a short derelict-station scenario, 4–6 nodes, 2 NPCs, one clue chain, one ending; hand-written in `data/scenarios/` so cloud sessions and tests have content |
| Dial presets | 3 | `crunchy`, `balanced`, `story` |
| Themes | 1 | `mothership_crt` |
| Agents | 10 (+ Codex agents) | Narrator, Intent Parser, Rules Clerk, Lorekeeper, Scribe, Scene Composer, Art Director, Recapper, Continuity Auditor, Creation Guide |

Placeholder art: none until m6; m6 uses flat themed placeholders (blueprint outlines) until the m7 asset pipeline.

## Milestones

Each ends in something Jarrad can run and check. The data loader and model client come first so nothing after them is hard-coded or calls a model directly.

1. ✅ (merged 2026-11-30) **Codex v0:** data loader (all types above, validation, mod override, hot reload), tier mapping and agent definitions, model client with live and fake backends, minimal cost log, then ingestion of the Mothership source manifest into a system schema and rules index, with estimate → approve → run and a step cache. Debug: D2, D7, D8. Done when an approved `codex run` on the Mothership manifest produces a schema and rules index that pass validation, Jarrad's hand review finds stats, saves, resolution and panic correct, and changing a tier mapping in data changes which model is called (C1–C3, C5, C7, C8, C12, C14–C16, H1, H2, H9, K1, K5). In m1, C5 validates every record and the diff code is built and fixture-tested; the second pass that feeds it arrives with C4 in m3.
2. ✅ (merged 2026-12-01) **Engine + harness, text only:** dice, rules, state, beats, ledger, secrets filter; the turn pipeline with Intent Parser, Rules Clerk, packet builder, Narrator, Scribe; character creation; named saves; spend cap; plain chat UI. Debug: D1, D3–D6. Done when Jarrad creates a character and plays the homebrew scenario to its ending in the browser, a fake-model smoke run completes a scripted 10-turn session, and the secrets test passes (E1–E10, H3–H8, H10, H11, N1–N5, N9, V1, V2, S1–S3, K2; plain-list V9).
   m2 design (settled 2026-11-30, reasons in `docs/decisions.md`):
   - **Corrections (C7):** hand corrections for a compiled system live in git-ignored `library/compiled/<manifest>/corrections.json` as `{target, op: remove|replace|merge, value, reason, page}` entries, applied by code after every compile (no API cost) and listed in `review.md`.
   - **Narrator guidance:** a Codex `guidance` step (one Mid call) distils the `gm_guide` book into short paraphrased GM guidance in `library/compiled/<manifest>/guidance.md`, added to the Narrator's cached prefix when present.
   - **Module graph format v1 (C9):** defined in m2; the homebrew scenario's graph is hand-written in it and m3's compiler writes the same format. Every player-facing field carries `known`, `discoverable` or `gm_only`.
   - **Narrator output (N1, N2):** one streamed call; prose streams as text, beats arrive as tool calls and are validated by the engine after the stream ends.
   - **When rolls happen (H3, E7):** free-text actions go through the Intent Parser and action map before narration; the engine rolls and the Narrator narrates the given outcome. A `request_check` beat becomes a "Roll" choice on the next turn.
   - **Crunch dial fields (E7, N4):** per preset `roll_at_risk` (lowest risk that calls for a roll), `rules_clerk` (`unmapped_and_edge`, `unmapped`, `never`), `narrator_tier`, `narrative_weight`. Setting: system default → module override → player choice at session start.
   - **Spend cap (K2):** counts live spend only; fake-backend list-price costs are shown but never trip it. From the warning, Top step-ups stop; at the cap, live calls stop with a message.
   - **Saves (S1–S3):** an `auto` save after every turn plus named saves; each session keeps its model responses in SQLite for replay.
   - **Fake Narrator (D8):** a rule-driven stub (narrates node text, follows named exits, reveals clues on success), so the homebrew scenario is playable to its ending for free.
   - **Scribe (H8):** journal entries stored in m2 and shown in the debug panel; the player journal is m5 (V6).
   - **Creation Guide (N9):** one flavour line per creation step, requested non-blocking; the wizard works without it.
   - **Playtest additions (2026-11-30):** H11 out-of-game questions and E10 NPC harm / `apply_mechanic` are built in m2; V9 inventory is a plain list in m2; the mediscan readout joins V8 in m5; the map stays V7 in m5.
3. ✅ (merged 2026-12-02) **Module ingestion:** module graph for *The Haunting of Ypsilon 14* with double extraction, conflict settling, spoiler-safe report, lazy re-verification and clue relocation. Done when the module compiles with a review report Jarrad can clear without spoilers, and the first scene plays in the chat UI (C4, C6, C9, C10, C13, N6).
   m3 design (settled 2026-12-01, reasons in `docs/decisions.md`):
   - **Pipeline:** a module manifest names its system manifest and compiles against that compiled schema (Mothership on the PC; the homebrew Salvage Rules in tests and cloud sessions). Split, classify and extract are shared with systems; extraction adds module record kinds (location, npc, clue, hazard, timer, event, ending).
   - **C4, C6 scope:** second pass and settling run for modules only in m3; a system opts in on a later recompile.
   - **C9 compile:** Top tier, in sections (map; NPCs; clues and conclusions; flags, triggers, timers, hazards, endings), each a flat wire shape converted to module graph v1 in code and checked against the system; the compiler adds clue paths until every key conclusion has three. Each clue may carry a `gm_only` relocation hint.
   - **C10 review:** `review.md` spoiler-safe; `codex full-review` writes `full_review.md` on demand.
   - **Play:** valid compiled modules in `library/compiled/` are offered next to `data/scenarios/`, with their compiled system.
   - **N6:** the engine lists stranded clues (holder dead or gone) in the Narrator's packet; a `relocate_clue` beat moves one to a live NPC or a reachable node; the engine validates it and writes a ledger relocation.
   - **V9 starting gear:** `grants_items` on creation options and steps; filling it for Mothership needs one approved recompile (about US$0.75).
4. **Play quality:** the in-game clock (E11), the module rulings book (N11), knowing NPCs (E12), NPC whereabouts (E13), gear in use (E14), NPC presence (E15), explicit rolls (H12), the continuity checker (H13) and editable choices (V10), from the first Ypsilon 14 playtests. Done when Ypsilon 14's timed events run on the clock, a module interpretation holds across two sessions, an NPC met in play goes from seen to introduced, an NPC sent away or following stays where the story put them, ammunition counts down on the sheet, every roll waits for the Roll button, an edited choice is sent as free text, people in plain sight are seen on arrival while hiding ones aren't, and a person or item the prose shows but the Narrator didn't record is caught in the same turn (E11–E15, H12, H13, N11, V10).
   Data shapes for m4 (fields go in `data/README.md` with the build): module graph `Timer.minutes` (alternative to `turns`) and `interpretations` (`{id, text, reading, reason, page, confidence}`); `data/time_costs.json` (default minutes per action kind and the Narrator's adjustment bounds); a per-module `library/compiled/<module>/rulings.json`.
   m4 design (settled 2026-12-02, reasons in `docs/decisions.md`):
   - **H12:** a roll from the action map (a check, or a mechanic that rolls) stops the turn after the Intent Parser with a Roll button and no Narrator call; the turn, clock and timers move only when the roll completes. World rolls (hazards, `apply_mechanic` harm, NPC damage) stay automatic. A pending roll may be `committed` (marked by the Intent Parser or the Narrator's `request_check` when there is a narrative reason the character can't back out); otherwise typing another action cancels it and the Narrator is told the character hesitated.
   - **E11 timers:** `minutes` is a number or dice, rolled each cycle from the seeded RNG; a fixed number varies by `timer_jitter` (data) unless the timer is `exact` (a countdown the player is told about); `repeat` timers count up in their flag; an `adjust_timer` beat shifts the next firing for a narrative reason within bounds from data, logged GM-only. The Narrator sees roughly when each timer fires next; the player never sees timers. A module's optional `clock_start` shows the clock as station time, otherwise as elapsed time.
   - **E12, E13, E14:** NPC graph fields `descriptor`, `start_known`, `start_task` (GM only), `appearance`, `carries`; beats `introduce_npc`, `npc_move`, `use_item`, `gain_item` (optional cost from a currency resource), `lose_item`, `adjust_resource` (only resources listed in data, e.g. credits); trigger effects `gain_item` and `lose_item`. Credits stay under Condition and change through these beats.
   - **Playtest additions (2026-12-02):** E15 NPC presence and H13 continuity checker; NPC graph field `start_presence` (visible, obscured, hiding, remote; reserved `disguise`), state `presence`, beat `npc_presence`, `game.json` `continuity_check`, agent `continuity_checker`. Ypsilon 14 re-runs its NPC section once more (about US$0.25-0.35) to test that the compiler judges presence right on its own.
   - **Recompile policy:** new graph fields are optional; a section's output schema changes only when that section runs anyway; new needs become new downstream sections, never edits to upstream ones; the module section cache key covers only what a section uses (old entries are read under the legacy key once); free corrections before paid runs. Ypsilon 14 re-runs only the NPC section and the rules section, which splits into `timers` (timers, their flags, clock start, interpretations) and `rules` (one live run, about US$0.90-1.40).
5. **Cost telemetry:** per-agent budgets and the cost dashboard; tune budgets and tiers on real sessions. Done when the dashboard shows a real session's cost per turn and agent, and a 3-hour session stays under the cap (K3, K4).
6. **Visual-novel UI:** stage from layout specs (placeholders), dialogue box, dice moment, journal with notes and suspicions, SVG map with knowledge states, Mothership theme. Done when a full session of the homebrew scenario plays in the VN UI with the map filling in and notes saving (V3–V8).
7. **Asset pipeline:** style exploration and style bible, Gemini pre-generation with reference portraits, background removal, manifest, Scene Composer, prefetch and placeholders, fallback generation. Decide the Gemini MCP server at the start. Done when *The Haunting of Ypsilon 14*'s locations and NPCs render as composited scenes with no visible loading gaps on the critical path (A1–A9, C11).
8. **Polish:** Recapper, Continuity Auditor, set-piece step-ups; then a full playthrough of *The Haunting of Ypsilon 14*. Done when success criterion 1 is met (N7, N8, N10).

Tick with `✅ (merged YYYY-MM-DD)` when merged.

Rough effort for one part-time developer: 14–20 weekends.

## Decisions

Settled before milestone 1 (reasons in `docs/decisions.md`):

- [x] **Stack:** Python 3.12 + FastAPI + uv backend; Svelte 5 + Vite + TypeScript frontend; pytest and vitest.
- [x] **Data format:** JSON definitions with string IDs, validated with pydantic; compiled book content in git-ignored `library/`.
- [x] **Controls:** mouse/keyboard in the browser; choice buttons plus free text.
- [x] **Rules model:** deterministic engine owns state; models propose beats; crunch dial in code.
- [x] **Project name and repo:** Candlelight, `jarrad-h/Candlelight`.

## Review list and carried-over issues

- Which Gemini MCP server (community vs a thin custom client in the backend): decide at the start of m7.
- Confirm Google AI Pro Cloud credits apply to Gemini API-key usage before m7 (some users report needing prepaid credits first).
- Map *The Haunting of Ypsilon 14*'s structure into the module graph and check it fits a solo MVP session length (m3: check with `codex full-review` after the PC compile).
- Spend cap of US$5 is a starting guess; revisit with m5 telemetry.
- m5: calibrate Codex agents' `estimate_output_tokens` from the cost log (the 2026-12-01 creation recompile cost US$0.91 against a US$0.35-0.55 quote) and lower `effort` for small compile sections (gear, actions) when they next re-run. Prefer free corrections and batched format changes over paid recompiles (Jarrad 2026-12-01).
- After m5 telemetry: consider a subscription-plan backend (Claude Agent SDK signed in with Jarrad's Claude plan) with the API kept as a fallback and a toggle. It would be a new backend behind the one model client (H9); check first that the plan's terms allow it for this use, and how cost logging and the spend cap would work. Jarrad, 2026-12-01.
- m5 (H10 change, design first): more of the Narrator's prompt cached by placing an append-only block of recent turns right after the cached prefix and before the per-turn packet, reset every ~10 turns into a rolling summary (pairs with N7's Recapper). Measure with the cost command before and after. Jarrad's idea, 2026-11-30.
- After the MVP: compile and enforce the ship and economy rules flagged in the first Mothership compile (ship classes, megadamage, space travel and fuel costs, shore leave, bankruptcy). Deferred by Jarrad 2026-11-30; not needed for *The Haunting of Ypsilon 14*.
- m2 (Narrator, N3/N5): listed item and service costs are guidelines, not fixed prices. The Narrator may vary a price when there is an in-universe reason (location, scarcity, who is selling); the varied price becomes a precedent in the ledger. Jarrad 2026-11-30.
- Module rules extensions (design first; Jarrad 2026-12-01): modules often add items, conditions, tables and whole mechanics (psychic powers, mutations) the base system doesn't have, especially in looser systems like Mothership. Today the module compiler may only use the system's IDs, and anything else becomes a GM note. Options to brainstorm: a module `rules` layer in the system-schema format merged over the system at play time and validated together; namespaced IDs; which compile section writes it. Not before Ypsilon 14's first compile shows what it needs.
- Companions (Jarrad 2026-12-01): pets, drones and other independent gear from loadouts may need to act like NPCs (attitude, harm, a voice) rather than sit in the inventory as loose gear. Design with the module rules extensions.
- After the MVP: design a rules and stats checking tool, so verifying a new system or module against its books is quick (hand review of `review.md` is slow for large books).
