# Data files

Every definition is a JSON file named after its ID (`data/<type>/<id>.json`). An `"id"` field is optional; if present it must match the file name. IDs are lowercase snake_case.

**Load order and mods.** Files load from `data/`, then `mods/` (same folder layout). A file in `mods/` with the same ID replaces the `data/` one completely; fields are not merged. `game.json` is the exception: `mods/game.json` overrides only the fields it lists.

**Validation.** On start (and on debug reload), every field is type-checked, and every reference to another ID must exist. Unknown fields are errors, which catches typos. If anything is wrong the game does not start and lists each error with its file and field. A failed debug reload keeps the old data. Each rule has a broken fixture in `tests/fixtures/loader/broken/`.

**Units.** {{UNITS}}. Positions are `[x, y]`; ranges are `[min, max]` (a single number means min = max). Colours are `"#rrggbb"`.

**Adding a field.** Add it to the definition class, the loader's validation, a fixture test, and the table below with its default, in the same commit. Cite the requirement ID in the Field column's meaning.

Fields marked **required** have no default.

## `game.json` — global settings

| Field | Meaning | Default |
| --- | --- | --- |
| | | |

## `<type>/` — <what this type is>

| Field | Meaning | Default |
| --- | --- | --- |
| `name` | Display name | **required** |
| | | |
