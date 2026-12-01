Write section 3 of 3: `creation` (character creation steps in order) and `action_map` (common player intents mapped to a resolution and target, or to a mechanic).

Use the IDs from sections 1 and 2 (given below) and the attached tables. Classes and similar choices are `choice` steps whose options carry their stat and save adjustments as steps and the skills they grant.

Starting gear (V9): give every item a character starts with by its attached item ID. Gear tied to a choice (a class's kit) goes in that option's `grants_items`; gear everyone gets goes in the step's `grants_items`; gear from a rolled table (a loadout table) goes in `table_items`, one entry per row (the table ID, the row's `low` roll and the item IDs it gives). Use only attached item IDs; leave gear the items list does not have out of `grants_items` and mention it in the step's `text`.
