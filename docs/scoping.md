# Candlelight — Scoping Doc (background)

Nov 29, 2026 · Jarrad

> Snapshot of the Claude Doc "Candlelight — Scoping Doc" (https://claude.ai/artifact/LJARQHRxAg9DU8ZV6hchWQ), taken at kickoff. It explains the reasoning behind the design. **`docs/spec.md` is the source of truth for requirements** and `docs/decisions.md` for settled calls; if this file and the spec disagree, the spec wins. Don't edit this file to change the design; change the spec.

## Overview

Candlelight is a solo, LLM-run tabletop RPG: you give it a ruleset and an adventure module, and it runs the campaign as an illustrated, visual-novel-style session. Two named parts do the work: **The Codex** compiles the books into structured data ahead of time, and **The Narrator** runs the table at play time.

### Goals

- Run a published module faithfully, while handling players going off-script gracefully.
- Work across systems, from crunchy (D&D) to freeform (Mothership), via a compiled system schema and a crunch dial.
- Feel like a game: visual-novel presentation, dice moments, a map that fills in, and a journal.
- Keep per-turn cost low enough to play long campaigns without wincing.

### Non-goals (for now)

- Grid or tactical combat. Theatre of mind only.
- Multiplayer.
- Distribution. Personal use, with Jarrad's own books only.

### Design principles

1. **The LLM narrates and adjudicates; code keeps the books.** Dice, stats, inventory, flags and map state live in a deterministic engine. Models change state only through tool calls.
2. **Code before model.** If a step can be done deterministically (a lookup, a roll, a tag match), no model is called.
3. **One expensive call per turn.** The Narrator is the only mid/top-tier call on the critical path. Everything else is a small model doing a narrow, structured job, or code.
4. **Secrets are partitioned.** Module content carries a visibility flag, and neither the UI nor the Narrator's default context ever holds what the player hasn't earned.
5. **Pre-compute, cache, reuse.** Ingestion, asset generation and prefetching happen off the critical path, and every result is cached by entity ID.

## MVP scope

The MVP plays one Mothership module end to end, solo, in a web browser, with a guided character creator, theatre-of-mind combat and pre-generated art.

| Area | In the MVP | Later |
| --- | --- | --- |
| System | Mothership core rules (owned PDFs) | D&D 5e and others, via the same schema |
| Module | Another Bug Hunt | Any module; longer campaigns |
| Players | Solo | Multiplayer |
| Combat | Theatre of mind, engine-resolved rolls | Optional tactical mode |
| Characters | Guided creation following the system's procedure | Importing existing sheets |
| Visuals | Pre-generated library, composited scenes, SVG map | Live generation for improvised content; TTS voices |
| Platform | Web: Python backend, TypeScript frontend | Desktop wrapper, if ever needed |

Mothership is a good first system because its core mechanics are small enough for the engine to enforce completely: d100 roll-under stats and saves, advantage and disadvantage, stress and panic, wounds. The hard parts are then tone and dread, which is where the Narrator is strongest. Its lo-fi industrial art style also hides the seams in composited images.

## Architecture

Three layers: an offline Codex that compiles the books, a short per-turn path that ends in the Narrator, and background workers that update visuals and records after the narration streams.

```
OFFLINE, ONCE PER BOOK — The Codex
  [Your PDFs] --> [The Codex: Small classify / Mid extract (batch) / Top settle+compile] --> [Compiled store: system schema, module graph, rules index, asset manifest]
                                                                                              |            |                 |
                                                                                    action map|   scene slice|    cached prefix|
                                                                                              v            v                 v
EVERY TURN, CRITICAL PATH
  [Player UI] --> [Intent Parser (Small)] --> [Engine (Code)] --> [Packet builder (Code, ~4k tokens)] --> [NARRATOR (Mid)]
       ^  ^                                                                                                 |        |
       |  +------------------------ streamed narration and choices ---------------------------------------+        | beats
       |                                                                                                           v
OFF THE CRITICAL PATH — Small models and Gemini update the stage, map and journal
       +---- [Scribe: ledger, journal] [Composer: scene layout] [Recap + Audit] [Art Director: image prompts] --> [Gemini: asset library]
```

The compiled store feeds the engine (action map, mechanics), the packet builder (the scene's slice of the module) and the Narrator's cached prefix. Narration streams straight back to the player; beats go to the background workers, which update the stage, map and journal.

## The harness

An orchestrator, written in code, runs each turn as a fixed pipeline: code does what it can, small models handle narrow structured jobs, and exactly one mid-tier Narrator call writes the prose. Everything not needed to show the player the next line runs after the narration streams, or in the background.

### Model tiers

| Tier | Model (names at kickoff) | Used for | Rule of thumb |
| --- | --- | --- | --- |
| Code | none | Dice, state changes, crunch-dial policy, map reveal, asset lookup by tag, context assembly | Always tried first |
| Small | Claude Haiku 5.5 | Classifying, extracting, selecting, short structured writing | Input under ~4k tokens, output is JSON against a schema |
| Mid | Claude Sonnet 5.5 | The Narrator; ingestion extraction; escalations from Small | Anything the player reads as the game's voice |
| Top | Claude Opus 5.5 | One-off compiles; settling extraction conflicts; optional set pieces | Rare, high-value, never per turn by default |
| Image | Gemini image models (Nano Banana 2 by default) via MCP | Backdrops, props, portraits, expression sets | Background queue only, never inline in a turn |

Model names will change. The harness refers to tiers (`small`, `mid`, `top`) in config, never to model IDs in code.

### Agent roster: play time

| Agent | Tier | Runs when | Gets | Returns |
| --- | --- | --- | --- | --- |
| Narrator | Mid (Top optional) | Every turn, on the critical path | Cached prefix + scene packet + roll result | Streamed prose + structured beats (tool calls) |
| Intent Parser | Small | Free-text input only; choice buttons arrive pre-tagged | Player text, present entities, available actions | `{action, targets, approach, risk}` |
| Rules Clerk | Small + rules-index search | Only when code can't map an intent to a mechanic, or for an edge case | The intent, top rules-index hits, matching precedents | `{mechanic, stat_or_save, modifiers, citation}` |
| Lorekeeper | Small | When candidate facts exceed the packet budget | Candidate ledger facts, NPC notes, secrets | A ranked shortlist that fits the budget |
| Scribe | Small | After each turn, off the critical path | Narration + beats | New ledger facts, journal entries, entity updates |
| Scene Composer | Small | When location, cast, mood or lighting changes | Scene node, beats, asset manifest subset | Layout spec JSON |
| Art Director | Small | Background queue (prefetch, cache misses) | Style bible, entity record, reference asset IDs | Gemini prompt + tags + anchor metadata |
| Recapper | Small | Every ~10 turns, and at session end | Turn log since the last summary | Rolling summary, "previously on…" |
| Continuity Auditor | Small | Sampled turns, plus any turn whose beats failed validation | Narration, state snapshot, ledger | Contradiction flags (never edits) |
| Creation Guide | Small | Character creation only | Creation step + roll results | Flavour text for the wizard |

### The turn loop

1. **Input.** The player picks a choice (already tagged with its action) or types free text.
2. **Parse (Small, free text only).** The Intent Parser turns text into a structured intent. Ambiguous intents become a clarifying question, not a guess.
3. **Resolve mechanics (code first).** The system schema maps intent to mechanic. The crunch dial decides whether a roll is called at all. Only unmapped or edge cases go to the Rules Clerk.
4. **Roll (code).** The engine rolls, applies the result and updates state. The dice moment plays in the UI while the next step runs.
5. **Build context (code, plus Small if over budget).** The context builder assembles the scene packet; the Lorekeeper trims it only when it's too large.
6. **Narrate (Mid).** The Narrator streams prose and emits beats: `reveal`, `move_to`, `npc_mood`, `set_flag`, `offer_choices`, `request_check`, `ruling`.
7. **Validate beats (code).** Each beat is checked against the engine. Invalid beats are dropped and the turn is flagged for the Auditor.
8. **After the turn, in parallel (Small):** Scribe updates ledger and journal; Scene Composer updates the layout if needed; the prefetcher queues neighbouring assets.
9. **Background:** Recapper on its cadence; Auditor on samples; Art Director and Gemini on the asset queue.

A typical turn costs one Small call (none for a choice click) plus one Mid call on the critical path.

### Routing rules

- **Code first, always.** A choice button skips the Intent Parser, a known action-to-mechanic mapping skips the Rules Clerk, an exact tag match skips the Scene Composer.
- **Small models never write the game's voice.** They output JSON, or short flavour text in tightly bounded spots.
- **Small models get a schema and a short input** (~4k tokens), never the whole module.
- **Escalate on doubt, once.** Low `confidence`, or output failing schema validation twice, means one retry at Mid. Escalation rates are logged.
- **Top tier is opt-in:** one-off compiles, conflict resolution, flagged set pieces. For the MVP the Narrator may also step up to Top when the dial is set towards story.
- **Nothing mutates state except the engine.** Models propose beats; code validates and applies them.
- **Secrets need a reason.** GM-only content enters the packet only if tied to the current node or present NPCs, or requested by a beat. The player UI never receives it until a `reveal` beat passes validation.

### Implementation notes

- Every agent is a function with a typed input, typed output, tier, token budget and prompt template.
- Every model call is logged: agent, tier, tokens in/out/cached, latency, escalated, cost.
- Any Small agent can be replaced by code once its behaviour is understood.

## The Codex: ingestion

PDFs become three compiled outputs (system schema, module graph, rules index), offline through the Batch API, with automatic stat verification so the player never reads the module.

1. **Split (code):** page images and text (PyMuPDF), page numbers on everything.
2. **Classify pages (Small):** rules, table, stat block, location, NPC, art, map, index.
3. **Extract (Mid, Batch API):** typed records per page type, each with `source_page`.
4. **Second extraction (Small, different prompt):** stat blocks, tables, key numbers only.
5. **Diff and validate (code):** compare passes; check formats and plausible ranges.
6. **Settle conflicts (Top):** only disagreeing or failing records, re-read from the page image.
7. **Compile (Top, once per system or module).**
8. **Plan assets (Small):** the pre-generation list.
9. **Review (human, spoiler-safe):** only flagged items, redacted.

**System schema:** stats and saves; resolution; hard mechanics (stress/panic, wounds, health, conditions, ammo/oxygen); action map (intent → mechanic); creation procedure; crunch default.

**Module graph:** nodes (locations/scenes, exits, hazards, timers); NPCs (motives, secrets, voice notes, stat blocks, attitude); clues (three paths to each key conclusion); triggers and flags; visibility on every field (`gm_only`, `discoverable`, `known`); set-piece flags.

**Verifying stats without spoilers:** schema and range checks; independent double extraction; lazy re-verification the first time an entity matters; spoiler-safe flags ("Creature #4: Hits extracted as 2 vs 3, page 14").

## The Narrator and the engine

| Crunch-dial layer | Controls | Owner | Moves with the dial? |
| --- | --- | --- | --- |
| Hard mechanics | Procedures the system defines | Engine (code) | No: always enforced |
| Adjudication policy | When a roll is called; how strictly rules are looked up | Engine policy + Narrator | Yes |
| Narrative weight | How far fiction shapes outcomes beyond the numbers | Narrator persona | Yes |

Dial setting comes from the system default, then a module override, then the player's preference. Adjudication is a code policy: the Narrator receives the roll decision.

**Precedents:** a `ruling` beat (situation, mechanic, reason) is stored in the ledger and retrieved for similar later situations.

**Scene packet, in prompt order:** (1) cached prefix: persona, beat definitions, schema summary, module overview without secrets; (2) scene packet (~4k tokens): node and exits, present NPCs, GM-only secrets tied to them, relevant ledger facts and precedents, character sheet, dial setting; (3) rolling summary plus last ~6 turns verbatim; (4) parsed intent and roll result.

**Canon ledger:** append-only facts, precedents, reveals. **Module drift:** clues move onto other NPCs/locations following the module's intent, recorded in the ledger.

**Player notes:** hidden from the Narrator by default; shared per note by opt-in; visible to the Recapper.

## Presentation

- **Visual-novel layout:** stage (backdrop, props, sprites with expressions, lighting/fog/flicker), dialogue box, 2–4 choices plus free text, player-clicked dice moment that hides Narrator latency, side panels (map, journal, sheet), theme skin per system (Mothership: CRT scanlines, monospace, amber/green).
- **Asset library and compositing:** Gemini pre-generates to a style bible with reference portraits; code removes backgrounds and tags; a manifest holds tags, anchor zones and one camera convention; the Scene Composer (Small) writes a layout spec; the frontend renders layers; fallback is a fresh generation using the composite as reference.
- **Prefetch:** neighbours one hop away, two when idle, capped queue; blueprint placeholder while loading.
- **Map:** SVG from the module graph, theme skin; knowledge states unknown → rumoured → known → visited → cleared; unknown nodes never reach the frontend.
- **Journal:** engine facts, player notes, suspicions, per-note share toggle.
- **Character creation:** wizard from the system's creation procedure, engine runs each step, Creation Guide adds flavour.

## Cost and context controls

| Lever | How |
| --- | --- |
| Tiering | One Mid call per turn; Small for structured jobs; code first |
| Prompt caching | Stable prefix first, changing packet last |
| Small packets | ~4k scene packet; last ~6 turns verbatim; rolling summary |
| Batching | Ingestion and asset-prompt drafting through the Batch API |
| Image reuse | Library + compositing; capped prefetch; cache by entity ID |
| Skip calls | Choice clicks, known mappings, unchanged scenes skip their agents |

Every call writes a cost-log row; a dashboard shows cost per turn and agent, cache-hit and escalation rates. Budget guards: a per-session spend cap (pause images first, then top-tier set pieces) and per-agent token budgets with priority truncation.

## Decisions taken during scoping

| Question | Decision |
| --- | --- |
| First module | Another Bug Hunt |
| Image model | Nano Banana 2 (`gemini-3.1-flash-image`) default; Nano Banana Pro (`gemini-3-pro-image`) for hero assets; Nano Banana 2 Lite for simple props only. Gemini 4 Hydrogen is a text model, not an image model. |
| Gemini billing | Google AI Pro includes monthly Google Cloud credits usable for the Gemini API once activated via the Google Developer Program; app use is separate from API-key use. |
| Spend cap | US$5 per session hard cap, warning at US$3.50; revisit after cost telemetry. Claude API calls are billed per token, separately from a claude.ai plan. |
| Narrator tier | Mid by default; for the MVP may step up to Top when the dial is towards story, plus flagged set pieces; every step-up logged. |
| Saves | Named saves in the MVP; each snapshots engine state, ledger, turn log and dice RNG seed. |
| Style bible | Render one Another Bug Hunt test scene in three or four styles via Gemini, then pick. |

Sources: [Gemini API image generation docs](https://ai.google.dev/gemini-api/docs/image-generation), [Google AI plans in the Gemini API docs](https://ai.google.dev/gemini-api/docs/google-ai-plans), [Google: Cloud credits in AI Studio](https://blog.google/innovation-and-ai/technology/developers-tools/google-cloud-credits-gdp-ai-studio/), [Gemini 4 Hydrogen model card](https://deepmind.google/models/model-cards/gemini-4-hydrogen/).
