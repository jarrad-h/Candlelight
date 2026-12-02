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
| `codex_second_pass_types` | Module page types (classifier labels) the numbers-only second pass re-reads (C4) | `["stat_block", "table", "npc", "location", "map"]` |
| `codex_clue_paths` | Clues each module conclusion should have; fewer is a review warning (C9) | `3` |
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
| `verify_min_confidence` | C13: a re-read NPC stat block that disagrees with the compiled one fixes the session's NPC health only at or above this confidence; below it, it is only listed | `0.8` |
| `verify_on_intents` | C13: action-map intent IDs that make the NPCs they target matter (re-verified, hit or miss). Use the compiled system's IDs (debug `schema-ids`) | `["attack", "shoot", "melee", "fight", "grapple", "ranged_attack", "melee_attack"]` |
| `packet_precedents` | Most precedents in a Narrator packet, matching ones first (N5) | `5` |
| `rules_index_hits` | Rules-index passages given to the Rules Clerk, when the system has an index (H5) | `3` |
| `continuity_check` | H13: after the Narrator's prose, a Small `continuity_checker` adds beats the prose shows but the Narrator missed (reveal, introduce, presence, moves, items), validated by the engine | `true` |
| `item_uses_fields` | E14: item stats (case-insensitive) whose leading number is an item's starting uses ("Shots: 4"); an item with uses is held one per stack | `["shots", "ammo", "rounds", "uses", "charges"]` |
| `npc_impressions` | E12: how an engaged NPC's attitude reads to the player, by attitude ID; an attitude not listed reads "seems <attitude>" | `{"hostile": "seems hostile", "wary": "seems wary", "neutral": "seems indifferent", "friendly": "seems friendly", "allied": "seems to be on your side"}` |
| `npc_stranger` | E12: how a seen NPC with no compiled descriptor is named | `"a stranger"` |
| `npc_remote_stranger` | E15: how an NPC in remote contact the character hasn't met is named | `"a voice on the comms"` |
| `currency_resource` | E14: the resource a `gain_item` cost is paid from (shown under Condition) | `"credits"` |
| `narrator_resources` | E14: resources the Narrator may change directly with `adjust_resource` (pay, bribes); everything else changes through mechanics | `["credits"]` |

## `time_costs.json` — the in-game clock (E11)

One file, like `game.json` (`mods/time_costs.json` overrides the fields it lists). Each turn costs the default minutes of its action's kind; the Narrator's `pass_time` beat names a kind and minutes, clamped to that kind's bounds. The opening scene, out-of-game questions, clarifying questions and a stop for the Roll button take no time.

| Field | Meaning | Default |
| --- | --- | --- |
| `kinds` | Kind -> `{minutes, min, max}` (default, least and most the Narrator may set) | move 5 (1-60), search 10 (1-120), talk 5 (1-60), fight 1 (1-10), rest 60 (10-720), repair 30 (5-480), other 5 (0-60) |
| `actions` | Intent action (H4 actions and action-map intent IDs) -> kind | move, look -> search, talk, attack-like intents -> fight, use/other -> other |
| `default_kind` | Kind for an action not listed (and for choice buttons, which skip the Intent Parser) | `"other"` |
| `timer_jitter` | A minute timer with a fixed number varies by up to this fraction each cycle, unless `exact` | `0.25` |
| `timer_adjust_max` | `adjust_timer` may shift a timer's firing by up to this fraction of the cycle's interval, in total | `0.5` |

Future-proofing: per-node travel times (an exit's own minutes) can come later as an optional exit field that wins over the move default, with no format change here.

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
| `output_schema` | Structured-output schema ID registered in code (`page_classification`, `page_extraction`, `system_compile_core`, `system_compile_mechanics`, `system_compile_creation`, `narrator_guidance`, from m3 `module_page_extraction`, `numbers_extraction`, `settle_output`, `module_compile_map`, `module_compile_npcs`, `module_compile_clues`, `module_compile_rules`, and for game agents `intent`, `ruling`, `lore_ranking`, `scribe`, `flavour`, `narration`) | **required** |
| `task_prompt` | Prompt file under `prompts/` sent first in the user content, after the cached prefix, so several agents can share one cached system prompt (H10) | `null` |
| `skills` | Prompt files under `prompts/` appended to the system prompt after `prompt`, inside the cached prefix (H10): reusable craft, e.g. the Narrator's `game/skills/gm_craft.md` | `[]` |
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
| `kind` | `system` or `module` (m3: a module compiles against its system's compiled schema in `library/compiled/<system>/`, which must exist) | **required** |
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
- **Conditional creation steps (E4, playtest 2026-12-01):** a creation step's optional `when` expression may use `choices.<choice step>.<option>` (1 once that option was chosen) besides the sheet names; a step whose condition is false is skipped. Skill-pick options are checked against each skill's `requires_any`. A resource adjusted before it has a value starts from its `start`.
- **Loose gear (V9):** `loose_items` (names) on creation steps, options and table rows give gear that isn't in the item list; it is kept on the sheet as `loose:<slug>` with its name.
- **Starting gear (V9, m3):** `grants_items` (item IDs) on creation steps (everyone gets them), creation options (a class's kit) and table rows (a rolled loadout); the compiler writes row gear as `table_items` and code attaches it to the rows. Creation adds the items to the sheet, stacking repeats.
- **Reference tables:** look-up tables (cover, radiation levels, services) with named entries, each holding key/value `fields` and optional `effects` steps. Built by code from extracted `reference_table` records; rollable tables stay in `tables`.
- **Steps** (flat lists, optional `when`): `roll`, `check`, `table`, `adjust`, `set`, `apply_condition`, `remove_condition`, `note`. Richer rules add step ops or optional fields and bump `schema_version`.

## Module graph format v1 (C9)

Hand-written in `data/scenarios/` (m2) and written by the module Codex to `library/compiled/<module>/module_graph.json` (m3). Defined in `backend/candlelight/data/module_graph.py`; `module_graph_version` is `1`.

- **Facts:** every piece of text a player might see is `{id, text, visibility}`; `visibility` is `known` (shown once its owner is visible), `discoverable` (hidden until a `reveal` beat or trigger reveals it) or `gm_only` (never sent to the player, E9). Fact IDs are unique across the graph. Defaults to `known`.
- **Nodes:** `name`, `start_knowledge` (`unknown`, `rumoured`, `known`, `visited`, `cleared`; default `unknown`), `description` fact, `details` facts, `exits` (`to`, `name`, `visibility`, optional `requires` expression and `locked_text`), `hazards` (a fact, a system `mechanic` with `inputs` expressions, `fires`: `on_enter` or `on_failed_check`, `once` default `true`), `timers` (exactly one of `turns` or `minutes` (E11, m4: in-game minutes, a number or dice such as `"1d10+20"`, rolled each cycle), `sets_flag`, `anywhere` (count everywhere, not only while at the node; default `false`), optional `when`, `repeat` (start again each time, counting up in the flag; default `false`), `exact` (no jitter: a countdown the player is told about; default `false`)), `set_piece` (N10), `gm_notes`.
- **NPCs:** `node` (start location), `description`, `motive`, `voice` and `secrets` facts, optional `stats` (`values` by stat/save ID, `health`, `fields`), `start_attitude` (one of `attitudes`, default `hostile, wary, neutral, friendly, allied`). From m4 (all optional): `descriptor` (E12: how a stranger is seen, "a wiry miner"; default empty: the description is shown if it doesn't give the name away, else `npc_stranger`), `start_known` (`stranger` or `introduced`, default `stranger`), `start_task` (E13, GM only), `appearance` (one player-safe line, for the first glance and portraits), `carries` (E14: item IDs or names of other gear the character could take from them), `start_presence` (E15: `visible`, `obscured`, `hiding` or `remote`; absent = from the description fact: known = visible, else hiding), `disguise` (E15, reserved: `{descriptor, cover_name}`, not used yet).
- **Clues:** a discoverable `fact`, `points_to` a conclusion, found at a `node` and/or from an `npc`, `how` for the Narrator, `relocate_hint` (N6, GM only: where it could turn up if its holder is lost; default empty), `added` (m3: the compiler added it to give the conclusion `codex_clue_paths` clues; default `false`). NPC `stats.source_page` is the stat block's page (C13). **Conclusions:** `text`, default `gm_only`.
- **Flags:** `description`, `narrator_sets` (whether a `set_flag` beat may set it; default `true`), `initial` (default `false`).
- **Triggers:** `when` expression, `effects` (`set_flag`, `reveal` (a discoverable fact or a clue; `gm_only` is rejected), `move_npc`, `note`, `gain_item` / `lose_item` (m4, E14: `target` a system item ID, or no target and the gear's name in `text`; `value` the quantity)), `once` (default `true`). **Endings:** `when` expression and a `text` fact (must not be `gm_only`: the engine reveals it when the ending is reached); the first ending whose condition holds, in file order, ends the session.
- **Expressions** (`when`, `requires`, inputs): the system expression language with module names `flags.<id>`, `clues.<id>`, `visited.<node>`, `at.<node>`, `facts.<id>`, `npcs.<id>` (1 while alive and here) plus `stats`, `saves`, `resources`, `conditions`, `skills`.
- `crunch_override` (optional) replaces the system's crunch default for this module (E7).
- `clock_start` (optional, E11): time of day play starts, in minutes after midnight; the clock then shows "Day 1, 22:15", otherwise elapsed time ("T+1:35").
- `interpretations` (optional, N11): GM-only rulings where the module's wording doesn't fit the system, `{id, text, reading, reason, page, confidence}`; loaded as precedents at session start.

## Module ingestion (m3)

`codex estimate <module>` then `codex run <plan> --approve`, as for systems. Steps: classify (`codex_page_classifier`), extract module records (`codex_module_extractor`: location, npc, clue, hazard, timer, event, ending, item, table, background, other), a numbers-only second pass (`codex_second_pass`, C4) over the page types in `codex_second_pass_types`, settling of pages where the passes disagree or a record fails validation (`codex_settler`, C6, page image), then five compile sections (`codex_module_map`, `codex_module_npcs`, `codex_module_clues`, `codex_module_timers` (m4: timers, the flags they set, `clock_start` and interpretations), `codex_module_rules`, C9) converted to module graph v1 and checked against the compiled system. Errors go back to the section that owns them (`codex_compile_repairs` passes); a hazard, timer, trigger or exit lock that still fails becomes a GM note (flagged), a clue at an unknown place is dropped.

Outputs in `library/compiled/<module>/`: `module_graph.json` (after corrections), `module_graph.compiled.json` (as compiled), `records.json`, `flags.json` (open), `settled.json` (fixed by C6), `run.json`, `page_summary.json`, and `review.md`, which is **spoiler-safe** (C10): only problems and page references, every name and ID replaced by a label such as "NPC #3". `codex full-review <module>` writes `full_review.md` with everything, spoilers included (free; skip it for blind ingestion). `corrections.json` works as for systems, with targets such as `npcs.<id>.start_attitude` or `nodes.<id>.description`; `codex correct <module>` re-applies it for free.

## Game agents (m2)

`narrator` (mid; `story` dial steps up to top), `intent_parser`, `rules_clerk`, `lorekeeper`, `scribe`, `creation_guide`, `continuity_checker` (m4, H13) (small). Prompts in `prompts/game/`. The Narrator's cached prefix is its prompt plus the rules summary, any `guidance.md` from the Codex, and the module overview without secrets (H10); the per-turn packet (JSON) comes last.
