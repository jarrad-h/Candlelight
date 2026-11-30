# Data files

Every tunable definition is a JSON file named after its ID (`data/<type>/<id>.json`). An `"id"` field is optional; if present it must match the file name. IDs are lowercase snake_case.

Compiled book content (system schemas, rules indexes, module graphs, asset manifests) is **not** here: it lives in git-ignored `library/compiled/` because it comes from Jarrad's own books (see `docs/decisions.md`). Hand-written test content goes in `data/scenarios/`.

**Load order and mods.** Files load from `data/`, then `mods/` (same folder layout). A file in `mods/` with the same ID replaces the `data/` one completely; fields are not merged. `game.json` is the exception: `mods/game.json` overrides only the fields it lists.

**Validation.** On start (and on debug reload, D7), every file is validated by its pydantic model: types, ranges, and every reference to another ID must exist. Unknown fields are errors, which catches typos. If anything is wrong the backend does not start and lists each error with its file and field (exit 1 headless). A failed debug reload keeps the old data. Each rule has a broken fixture in `backend/tests/fixtures/loader/broken/`.

**Units.** Token budgets in tokens; costs in US dollars; d100 values 0–99 (00 = 0; rolls that start at 0 are marked `zero_based`); cadences in turns; timeouts in seconds. Ranges are `[min, max]` (a single number means min = max). Colours are `"#rrggbb"`.

**Adding a field.** Add it to the pydantic model, a fixture test, and the table below with its default, in the same commit. Cite the requirement ID in the Meaning column.

Fields marked **required** have no default. Tables are filled in by the milestone that adds the type.

## `game.json` — global settings

| Field | Meaning | Default |
| --- | --- | --- |
| `spend_cap_usd` | Per-session hard cap (K2, enforced from m2) | `5.00` |
| `spend_warn_usd` | Warning threshold; must be below the cap (K2) | `3.50` |
| `ingest_cap_usd` | Most one approved Codex run may spend; the run stops before a step that would pass it (C16) | `10.00` |
| `codex_blank_page_chars` | Pages with fewer readable characters are skipped locally as blank or art-only, no API call (C15) | `40` |
| `codex_image_below_chars` | Pages with fewer characters also send the page image (tables, stat blocks, equipment and creation pages always do) | `400` |
| `codex_image_max_edge_px` | Long edge of rendered page images, in pixels (the API downscales above 1568) | `1568` |
| `codex_flag_below_confidence` | Extracted records below this confidence are flagged for review (C5) | `0.7` |
| `codex_rules_chunk_chars` | Approximate size of rules-index chunks, in characters (C8) | `1200` |
| `codex_compile_repairs` | Extra compile calls allowed when the compiled schema fails validation (C7) | `1` |
| `estimate_chars_per_token` | Characters per token for estimates and the fake backend's token counts | `4.0` |
| `batch_poll_seconds` | How often a Batch API job is polled (K5) | `30` |
| `batch_timeout_seconds` | A batch still running after this is cancelled | `86400` |
| `fake_responses_dir` | Canned responses for the fake backend (D8), relative to the repo root | `backend/tests/fixtures/fake_responses` |
| `narrator_warn_tier` | Tier the Narrator drops to once a session's live spend reaches `spend_warn_usd`: Top step-ups stop (K2, N4). Use the cheapest tier any dial preset uses | `"mid"` |
| `intent_clarify_below` | When the Intent Parser's confidence is below this and it has a question, the player is asked instead of narrating (H4) | `0.4` |
| `packet_recent_turns` | Recent turns (player line + narration) in the Narrator's packet (H6) | `4` |
| `packet_ledger_facts` | Most ledger entries considered for a packet; cut by priority when over the Narrator's input budget (H6) | `30` |
| `lorekeeper_min_candidates` | When the packet is over budget and at least this many ledger entries compete, the Lorekeeper ranks them (H6) | `8` |
| `scribe_max_facts` | Most new ledger facts the Scribe adds per turn (H8) | `5` |
| `creation_guide` | Ask the Creation Guide for a flavour line per creation step (N9) | `true` |
| `player_input_max_chars` | Longest free-text action the player may send (H4) | `500` |
| `scribe_max_journal` | Most journal entries the Scribe adds per turn (H8) | `3` |
| `scribe_max_entities` | Most entity notes the Scribe adds per turn (H8) | `5` |
| `packet_precedents` | Most precedents in a Narrator packet, matching ones first (N5) | `5` |
| `rules_index_hits` | Rules-index passages given to the Rules Clerk, when the system has an index (H5) | `3` |

## `tiers/` — model tier mapping (H1)

Tier IDs used by agents: `small`, `mid`, `top` (`image` arrives in m6). Prices are US$ per million tokens and only feed the cost log and estimates; changing a price never re-runs cached Codex steps, changing `model` does.

| Field | Meaning | Default |
| --- | --- | --- |
| `provider` | `anthropic` or `gemini` | **required** |
| `model` | Model ID sent to the provider | **required** |
| `input_usd_per_mtok` | Uncached input price (K1) | **required** |
| `output_usd_per_mtok` | Output price, thinking included (K1) | **required** |
| `cache_read_usd_per_mtok` | Prompt-cache read price (K1) | **required** |
| `cache_write_usd_per_mtok` | Prompt-cache write price, 5-minute TTL (K1) | **required** |
| `batch_discount` | Multiplier on all prices for Batch API calls (K5) | `0.5` |

## `agents/` — agent definitions (H2)

| Field | Meaning | Default |
| --- | --- | --- |
| `tier` | Tier ID from `tiers/` | **required** |
| `prompt` | System prompt file under `prompts/` (the cached stable prefix, H10) | **required** |
| `input_budget_tokens` | Input budget; the Narrator's packet is cut to fit it (H6); hard enforcement before every call is K3 (m4) | **required** |
| `output_budget_tokens` | `max_tokens` sent with each call; thinking counts towards it | **required** |
| `estimate_output_tokens` | Typical output size, used by cost estimates; not above `output_budget_tokens` | **required** |
| `output_schema` | Structured-output schema ID registered in code (`page_classification`, `page_extraction`, `system_compile_core`, `system_compile_mechanics`, `system_compile_creation`, `narrator_guidance`, and for game agents `intent`, `ruling`, `lore_ranking`, `scribe`, `flavour`, `narration`) | **required** |
| `task_prompt` | Prompt file under `prompts/` sent first in the user content, after the cached prefix, so several agents can share one cached system prompt (H10) | `null` |
| `tools` | Tool set ID (`beats`): the agent streams prose and proposes beats as tool calls instead of a structured output (N1, N2) | `null` |
| `effort` | `low`, `medium`, `high`, `xhigh` or `max`; omitted = the model's default | `null` |
| `batch` | Send through the Batch API (K5) | `false` |
| `escalation.to_tier` | Tier to retry at, once, after `max_schema_failures` failed outputs or a `confidence` below `min_confidence`; logged as escalated (H7) | `null` |
| `escalation.min_confidence` | Below this, escalate (H7) | `0.0` |
| `escalation.max_schema_failures` | Schema failures before escalating (H7) | `2` |

## `sources/` — source manifests (C14)

Which owned books make up a system or module. File names and roles only, never book content. `codex estimate <id>` takes a manifest ID.

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| `kind` | `system` or `module` (module compilation arrives in m3) | **required** |
| `system` | For modules: the system manifest ID they compile against | `null` |
| `sources_dir` | Folder holding the PDFs, relative to the repo root | `library/sources` |
| `books[].id` | Book ID used in citations | **required** |
| `books[].title` | Display title | **required** |
| `books[].file` | PDF file name in `sources_dir` | **required** |
| `books[].role` | `core_rules` (rules, stats, mechanics, creation), `tables` (a book of tables; equipment is extracted from whichever book holds it, and a table or item found in two books keeps one copy, flagged), `gm_guide` (rules index only in m1; Narrator guidance later), `creation_sheet`, `module` | **required** |
| `books[].use` | `false` lists a book without ingesting it | `true` |

## `dial_presets/` — crunch dial settings (E7)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| `description` | What the setting does | `""` |
| `roll_at_risk` | Lowest risk the Intent Parser reports (`low`, `medium`, `high`) that calls for a roll; lower risks just happen (E7) | `"medium"` |
| `rules_clerk` | When the Rules Clerk runs (H5): `unmapped_and_edge`, `unmapped` (no action-map entry) or `never` (the Narrator rules and the ruling is logged as a precedent) | `"unmapped"` |
| `narrator_tier` | Tier the Narrator runs at with this setting; `top` is the N4 step-up, dropped once the spend warning is reached (K2) | `"mid"` |
| `narrative_weight` | One line added to the Narrator's packet about story vs rules weight (N3) | `""` |

The setting in play comes from the system's `crunch_default`, then the module's `crunch_override`, then the player's choice at session start (E7).

## `themes/` — UI theme skins (V8)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| `description` | Notes (visual fields arrive in m5) | `""` |

## `style_bibles/` — image style guides (A2)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| `description` | Notes (fields arrive in m6) | `""` |

## `scenarios/` — hand-written test content

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| `description` | Notes | `""` |
| `system` | A full system schema in the compiled format (C7, below), validated on load | **required** |
| `module` | A module graph in format v1 (C9, below), validated against `system` on load | **required** |

## Compiled system schema format (C7)

Written by the Codex to `library/compiled/<system>/system_schema.json`, and hand-written in `data/scenarios/`. Defined in `backend/candlelight/data/system_schema.py` (field-level docs there); `schema_version` is `1`, and a mismatch asks for a re-compile.

- **Dice:** `NdM`, `NdM+K`, `NdM-K`, and a multiplier `NdMxK` (also `*` or `×`) applied before the modifier, e.g. `2d10x10` (`d100` = `1d100`). Faces run 1..M; `zero_based: true` reads 0..M-1 (e.g. percentile dice read 00-99).
- **Expressions:** numbers, `+ - * /`, comparisons, `and or not`, parentheses, `min max floor ceil abs`. Names: `stats.<id>`, `saves.<id>`, `resources.<id>`, `skills.<id>`, `conditions.<id>`, `input.<name>`, `vars.<store_as>.roll|success|critical`.
- **Resources:** `max` may be omitted (no upper limit).
- **Corrections (m2):** `library/compiled/<manifest>/corrections.json` (git-ignored) is a list of `{target, op, value, reason, page}`. `target` is `<field>.<id>` (one entry of a list, e.g. `stats.credits`), `<field>.<id>.<field>` (one field of it, e.g. `mechanics.toxic_atmosphere.steps`) or a bare top-level field (`crunch_default`). `op` is `remove`, `replace` (replacing a missing entry adds it) or `merge` (shallow object merge). Applied by code after every compile and by `codex correct <manifest>` (free); the schema as compiled is kept in `system_schema.compiled.json`; applied corrections and failures are listed in `review.md`.
- **Narrator guidance (m2):** when a manifest has a `gm_guide` book, the `codex_guidance` agent distils it (one call, cached) into `library/compiled/<manifest>/guidance.md`, read by the Narrator.
- **Invalid steps:** a compiled step the validator rejects is kept as a `note` step (the GM rules it) and flagged in `review.md`.
- **Reference tables:** look-up tables (cover, radiation levels, services) with named entries, each holding key/value `fields` and optional `effects` steps. Built by code from extracted `reference_table` records; rollable tables stay in `tables`.
- **Steps** (flat lists, optional `when`): `roll`, `check`, `table`, `adjust`, `set`, `apply_condition`, `remove_condition`, `note`. Richer rules add step ops or optional fields and bump `schema_version`.

## Module graph format v1 (C9)

Hand-written in `data/scenarios/` (m2) and written by the module Codex to `library/compiled/<module>/module_graph.json` (m3). Defined in `backend/candlelight/data/module_graph.py`; `module_graph_version` is `1`.

- **Facts:** every piece of text a player might see is `{id, text, visibility}`; `visibility` is `known` (shown once its owner is visible), `discoverable` (hidden until a `reveal` beat or trigger reveals it) or `gm_only` (never sent to the player, E9). Fact IDs are unique across the graph. Defaults to `known`.
- **Nodes:** `name`, `start_knowledge` (`unknown`, `rumoured`, `known`, `visited`, `cleared`; default `unknown`), `description` fact, `details` facts, `exits` (`to`, `name`, `visibility`, optional `requires` expression and `locked_text`), `hazards` (a fact, a system `mechanic` with `inputs` expressions, `fires`: `on_enter` or `on_failed_check`, `once` default `true`), `timers` (`turns`, `sets_flag`, `anywhere` (count on every turn, not only while at the node; default `false`), optional `when`), `set_piece` (N10), `gm_notes`.
- **NPCs:** `node` (start location), `description`, `motive`, `voice` and `secrets` facts, optional `stats` (`values` by stat/save ID, `health`, `fields`), `start_attitude` (one of `attitudes`, default `hostile, wary, neutral, friendly, allied`).
- **Clues:** a discoverable `fact`, `points_to` a conclusion, found at a `node` and/or from an `npc`, `how` for the Narrator. **Conclusions:** `text`, default `gm_only`.
- **Flags:** `description`, `narrator_sets` (whether a `set_flag` beat may set it; default `true`), `initial` (default `false`).
- **Triggers:** `when` expression, `effects` (`set_flag`, `reveal` (a discoverable fact or a clue; `gm_only` is rejected), `move_npc`, `note`), `once` (default `true`). **Endings:** `when` expression and a `text` fact (must not be `gm_only`: the engine reveals it when the ending is reached); the first ending whose condition holds, in file order, ends the session.
- **Expressions** (`when`, `requires`, inputs): the system expression language with module names `flags.<id>`, `clues.<id>`, `visited.<node>`, `at.<node>`, `facts.<id>`, `npcs.<id>` (1 while alive and here) plus `stats`, `saves`, `resources`, `conditions`, `skills`.
- `crunch_override` (optional) replaces the system's crunch default for this module (E7).

## Game agents (m2)

`narrator` (mid; `story` dial steps up to top), `intent_parser`, `rules_clerk`, `lorekeeper`, `scribe`, `creation_guide` (small). Prompts in `prompts/game/`. The Narrator's cached prefix is its prompt plus the rules summary, any `guidance.md` from the Codex, and the module overview without secrets (H10); the per-turn packet (JSON) comes last.
