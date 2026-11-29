# Data files

Every tunable definition is a JSON file named after its ID (`data/<type>/<id>.json`). An `"id"` field is optional; if present it must match the file name. IDs are lowercase snake_case.

Compiled book content (system schemas, rules indexes, module graphs, asset manifests) is **not** here: it lives in git-ignored `library/compiled/` because it comes from Jarrad's own books (see `docs/decisions.md`). Hand-written test content goes in `data/scenarios/`.

**Load order and mods.** Files load from `data/`, then `mods/` (same folder layout). A file in `mods/` with the same ID replaces the `data/` one completely; fields are not merged. `game.json` is the exception: `mods/game.json` overrides only the fields it lists.

**Validation.** On start (and on debug reload, D7), every file is validated by its pydantic model: types, ranges, and every reference to another ID must exist. Unknown fields are errors, which catches typos. If anything is wrong the backend does not start and lists each error with its file and field (exit 1 headless). A failed debug reload keeps the old data. Each rule has a broken fixture in `backend/tests/fixtures/loader/broken/`.

**Units.** Token budgets in tokens; costs in US dollars; d100 values 1–100 (00 = 100); cadences in turns; timeouts in seconds. Ranges are `[min, max]` (a single number means min = max). Colours are `"#rrggbb"`.

**Adding a field.** Add it to the pydantic model, a fixture test, and the table below with its default, in the same commit. Cite the requirement ID in the Meaning column.

Fields marked **required** have no default. Tables are filled in by the milestone that adds the type.

## `game.json` — global settings

| Field | Meaning | Default |
| --- | --- | --- |
| `spend_cap_usd` | Per-session hard cap (K2) | `5.00` |
| `spend_warn_usd` | Warning threshold (K2) | `3.50` |
| | | |

## `tiers/` — model tier mapping (H1)

| Field | Meaning | Default |
| --- | --- | --- |
| `provider` | `anthropic` or `gemini` | **required** |
| `model` | Model ID sent to the provider | **required** |
| | | |

## `agents/` — agent definitions (H2)

| Field | Meaning | Default |
| --- | --- | --- |
| `tier` | Tier ID from `tiers/` | **required** |
| `prompt` | Path under `prompts/` | **required** |
| `input_budget_tokens` | Hard input budget (K3) | **required** |
| | | |

## `dial_presets/` — crunch dial settings (E7)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| | | |

## `themes/` — UI theme skins (V8)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| | | |

## `style_bibles/` — image style guides (A2)

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| | | |

## `scenarios/` — hand-written test content in module-graph format

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| | | |
