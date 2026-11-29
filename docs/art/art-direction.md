# {{GAME_NAME}} — art direction

The art bible: what things should look like, the one scale rule, and how art gets from source to the game. Art work happens on `art/*` branches.

## Style
<!-- Mood and references in a few lines. What it is, and what it is not. -->
- Look:
- Palette: <hex values per faction/material/UI>
- Light: <direction, flat or lit, light maps?>
- Readability: <silhouette rules at play zoom>

## Scale rule (one rule for everything)
- 1 art px = <N> game px (`game.json` `art_scale`). Sprites, hitboxes, anchors/hardpoints are all written in art px and scaled by the same factor.
- Orientation: <e.g. nose up, +y aft>.
- Reference sizes: <small unit ≈ N px, large ≈ N px>.

## Families / factions
### <Family name>
- Shape language:
- Colours:
- Naming / designations:

## Pipeline
- Source: `art_src/<family>/` (generator scripts, part kits, sheets). Generated output in `assets/sprites/<family>/` is never hand-edited; regenerate instead.
- Regenerate: `python art_src/<family>/export.py`
- Per asset the generator writes: <albedo, normal/light map, glow, metadata JSON (anchors, hitbox)>.
- Review sheets: `art_src/<family>/sheets/` — a montage of every asset at play scale.

## Handoff to the game
- What the code session needs per asset (paths, anchor names, hitbox shape).
- Data that must follow the art (e.g. hardpoint sizes, hitbox capsules).

## Gaps / open questions
-
