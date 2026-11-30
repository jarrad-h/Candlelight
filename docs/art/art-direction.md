# Candlelight — art direction

The art bible: what things should look like, the one scale rule, and how art gets from source to the game. Art work happens on `art/*` branches.

## Style
<!-- Mood and references in a few lines. What it is, and what it is not. -->
Not chosen yet: A1 renders one *The Haunting of Ypsilon 14* test scene in three or four styles (candidates: lo-fi grainy photo, illustrated, terminal/blueprint) and Jarrad picks one. The pick becomes `data/style_bibles/<id>.json` (A2).
- Look:
- Palette: <hex values per faction/material/UI>
- Light: <direction, flat or lit, light maps?>
- Readability: <silhouette rules at play zoom>

## Scale and camera rule (one rule for everything)
- Backdrops: one fixed aspect and resolution (decide in A1; proposed 16:9, 1920×1080). Every layout-spec position and anchor zone is in backdrop pixels, so the stage scales them by one factor.
- Camera convention: eye level, facing forward, for every backdrop, so props and sprites drop into anchor zones without perspective clashes (A6).
- Sprites: NPCs at a fixed height relative to the backdrop's floor line; props tagged with their anchor type (`floor-anchor`, `wall-slot`, `doorway`).

## Families (per module / setting)
### <Family name, e.g. ship interiors, marines, creatures>
- Shape language:
- Colours:
- Naming / designations:

## Pipeline
- Generation: Gemini image models via MCP in the background queue (A3): Nano Banana 2 by default, Nano Banana Pro for hero portraits and key backdrops. Every prompt includes the style bible; character prompts include the reference portrait (A4).
- Post-process (A5): background removal for props and sprites, resize, tag.
- Output: generated assets for owned modules go to git-ignored `library/assets/<module>/` with the manifest (A6). Assets for `data/scenarios/` may be committed under `assets/`.
- Generated images are never hand-edited; regenerate instead.
- Review sheets: a montage of every asset for a module at stage scale, for a spoiler-safe skim (names hidden).

## Handoff to the game
- Per asset: ID, path, tags, anchor type; per backdrop: anchor zones in backdrop pixels; per NPC: expression set IDs.
- The Scene Composer (A7) only sees manifest entries, never images.

## Gaps / open questions
-
