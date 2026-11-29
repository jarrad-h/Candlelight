# {{GAME_NAME}} {{CURRENT_PHASE}} — Requirements & Scope

Source of truth for design. Edit this file (not a chat or external doc) when design changes. Requirement IDs are stable; never renumber or reuse. Dropped IDs stay, struck through: `~~C7~~ (dropped YYYY-MM-DD: reason)`. When the phase is done, mark it complete at the top and start `docs/phase2-spec.md`, which builds on this one.

## Purpose and success criteria

<!-- One paragraph: what this phase proves. Prototype tip: "throwaway-quality game, keep-quality data layer". -->

This phase is done when:

1. <!-- Testable, player-facing: "The player can X for 10 minutes without it feeling flat." -->
2. <!-- Data-driven proof: "Adding a new <thing> needs only a data file and a sprite, no code change." -->
3. <!-- Tuning proof: "Changing a stat in data changes the game on the next run." -->
4.

## Scope

<!-- One line on the principle, e.g. "One level, one player unit, core loop first; anything needing more waits." -->

| Area | In this phase | Out (later) |
| --- | --- | --- |
| World | | |
| Player | | |
| Core mechanic | | |
| AI / opponents | | |
| Progression / economy | | |
| Data | | |
| Presentation | Placeholder art, basic HUD | Final art, audio polish |
| Debug | Debug panel and console: <list> | Player-facing cheats |

## Functional requirements

Each requirement has an ID so milestones, tests, commits and the devlog can refer to it. Groups: {{REQ_GROUPS}}.

**<Group name> (X)**

- X1:
- X2:

**Debug (D)**

- D1: Debug panel toggled by a key, debug builds only.
- D2: Time scale, pause and single-frame step.
- D3: Data hot-reload; a failed reload keeps the old data and lists the errors.
- D4: Overlays (hitboxes, state labels, FPS/counts).

## Data requirements

- Every definition type is a JSON file named after its ID, in `data/<type>/`. Types: {{DATA_TYPES}}.
- References between definitions use string IDs and are validated on load; a bad reference names the file and field.
- Unknown fields are errors (catches typos). Invalid data stops the game with a list of errors (exit 1 headless).
- Files in `mods/` with the same ID replace `data/` ones completely.
- Units: {{UNITS}}. Field tables and defaults live in `data/README.md`.

## Technical architecture

<!-- One sentence on the key structural idea. Then a diagram. -->

```
Data files (JSON) ──► DataRegistry (autoload: load, validate, mod overrides)
                                │ definitions
GameState (autoload: persistent run state)
                                │
MainScene
  ├─ <world / level>
  ├─ <entity>  (player and AI share one scene; controller differs)
  │    ├─ <components>
  │    └─ Controller
HUD
DebugCommands (autoload) ◄── DebugPanel, Console, tests
```

- **Autoloads:**
- **Composition over inheritance:**
- **Signals for events:**
- **Simulation separate from visuals:** pure logic in `scripts/sim/`, unit-tested.
- **Debug layer:** every debug action in `DebugCommands`; panel, console and automated tests all call it; excluded from release builds.

## Content for this phase

Just enough to make each mechanic distinguishable.

| Content | Count | Items |
| --- | --- | --- |
| | | |

Placeholder art: <approach; free CC0 packs such as Kenney until real art>.

## Milestones

<!-- Each ends in something playable. Data loader second so nothing after it is hard-coded. -->

1. **<Name>:** <what>. Debug: <tools shipping here>. Done when <observable result> (IDs).
2. **Data loader:** JSON definitions for every type, typed classes, reference validation, mod override and hot reload. Done when changing <X> in JSON changes the game (IDs).
3. **<Name>:** …

Tick with `✅ (merged YYYY-MM-DD)` when merged.

Rough effort for one part-time developer: <N> weekends.

## Decisions

Settled before milestone 1 (reasons in `docs/decisions.md`):

- [ ] **Engine and language:**
- [ ] **Data format:**
- [ ] **Controls:**
- [ ] **Physics / movement model:**
- [ ] **Project name and repo:**

## Review list and carried-over issues

<!-- Things noticed but deliberately not done this phase. -->
