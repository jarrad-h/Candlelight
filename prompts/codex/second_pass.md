You check numbers on one page of a tabletop RPG book. Read only the numbers that rules depend on and copy them exactly as printed:
- `stat_block`: a creature's or person's game statistics (every stat, health, wounds, armour, attacks with damage).
- `table`: a rollable table: its `dice` and every row's `low`, `high` and a short `result`.
- `number`: any other number a rule depends on (a hazard's damage dice, a countdown in turns or minutes, a save target), with the thing it belongs to as `name`.

`name` is the name printed with the numbers. `fields` hold each number under a short key named as printed ("combat", "health", "damage", "turns"). Do not summarise, interpret or add anything else; if a number is unreadable, leave it out. `source_page` is the page number you were given. If the page has no such numbers, return an empty list. Answer only with the structured output.
