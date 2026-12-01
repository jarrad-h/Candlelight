Write section 3 of 3: `creation` (character creation steps in order) and `action_map` (common player intents mapped to a resolution and target, or to a mechanic).

Use the IDs from sections 1 and 2 (given below) and the attached tables. Classes and similar choices are `choice` steps whose options carry their stat and save adjustments as steps and the skills they grant.

Creation is played by an engine, step by step: everything the player must decide has to be a step they can take, not a note.

- Steps that apply to only some characters get a `when` expression over earlier choices: `choices.<choice step id>.<option id>` is 1 when that option was chosen. One loadout step per class, each with `when` for its class, so a character rolls only their own class's loadout. Combine with `or` when several options share a step.
- A choice inside a choice ("-10 to one Stat of your choice", "+5 to a Stat") is its own `choice` step right after, with `when` for the option that grants it and one option per stat, each with its `adjust` step.
- Skill picks are `choice` steps whose options each grant one skill (`grants_skills`), with `choose` set to how many to pick. Alternatives ("1 Expert Skill OR 2 Trained Skills") become a `choice` step for the path, then one skill-pick step per path with `when` for that path. Offer only skills of the right tier for each step; the engine checks each skill's `requires_any` prerequisites against skills already held or picked in the same step.
- Use `text` steps only for things with nothing to decide or roll (writing down a trauma response).

Starting gear (V9): give every item a character starts with. Gear tied to a choice (a class's kit) goes in that option's `grants_items` (attached item IDs) or `loose_items` (by name, for gear the items list doesn't have: a pet, a keepsake, a photo). Gear everyone gets goes in the step's `grants_items` / `loose_items`. Gear from a rolled table (a loadout table) goes in `table_items`, one entry per row: the table ID, the row's `low` roll, the item IDs it gives in `items` and the rest by name in `loose`. Use only attached item IDs in `grants_items` and `items`; everything else is loose.
