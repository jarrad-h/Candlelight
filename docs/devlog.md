# Devlog

One entry per milestone: what was built (by requirement ID), deviations from the spec and why, known issues, and the key tuning values at the end of the milestone. Newest first. Session wrap-ups and playtest notes go under the milestone they belong to.

---

## Milestone 4: Play quality (2026-12-02, not merged)

### Stopped at / Next step
Stopped at: m4 built on `m4-play-quality` (GREEN, pushed) in a cloud session: all seven IDs on the fake backend, code-reviewer run. Nothing live has run.
Next step: on the PC, pull `m4-play-quality`, run the one approved Ypsilon 14 recompile (NPC section plus the new timers and rules sections, about US$0.90-1.40; see the checklist), then playtest Ypsilon 14 on the live backend against the checklist below.
Open questions carried forward:
- Does compiled Mothership have a "Shots"-style stat on its weapons (E14 uses)? If not, a free correction adds it.
- Module rules extensions and companions: design later (Jarrad 2026-12-02: a new downstream section when needed).

### Built
- **V10:** clicking a choice fills the input box; sent unedited it is that choice (no Intent Parser call), edited it is free text (`frontend/src/lib/choices.ts`, vitest).
- **H12:** a roll from the action map (a check, or a mechanic that rolls) stops the turn after the Intent Parser: a `pending` turn-log row, a Roll button, no Narrator call, no turn, time or timers. Roll rolls and narrates the original action in one Narrator call. Typing something else cancels the roll (the Narrator sees `hesitated_over_roll`) unless it is `committed` (Intent Parser output field; `request_check.committed`), then it is refused. A clarifying question keeps the pending roll. World rolls stay automatic.
- **E14:** item uses from the first item stat named in `item_uses_fields` ("Shots: 3"); an item with uses is one per stack. Beats `use_item` (negative reloads, capped at full), `gain_item` (system ID or loose by name; `cost` paid from `currency_resource`, refused if unaffordable), `lose_item`, `adjust_resource` (only `narrator_resources`, i.e. credits). Trigger effects `gain_item`/`lose_item`. The sheet shows "Flare pistol (2/3 shots, damage 1d10)"; credits stay under Condition and change through these beats. The Narrator's cached prefix lists the system's items with prices.
- **E12:** NPC state `known` (unseen, seen, introduced) and `engaged`. Seen NPCs show by `descriptor` (or `appearance`, or the description if it doesn't give the name away, or "a stranger") under an opaque `stranger_<n>` ID; `introduce_npc` shows the name and description; once engaged (npc_mood, npc_harm, or the target of an action other than move/look) the attitude shows as an impression from `npc_impressions`, never the exact value (npc_mood events are GM-only now).
- **E13:** `npc_move` (node, offstage, follow, stay) with a GM-only task; followers move with the character (not when down or dead); trigger `move_npc` stops following; the packet's `npcs_elsewhere` roster (first to be cut when over budget); the player sees "with you".
- **E11:** `data/time_costs.json` (kinds with default and bounds, intent -> kind, `timer_jitter`, `timer_adjust_max`). Each turn costs its kind's minutes; `pass_time` sets them within the kind's bounds; the opening, questions, clarifications and roll stops cost none. Timers in `minutes` (number or dice, rolled each cycle from the seeded RNG; fixed numbers vary by the jitter unless `exact`), `repeat` timers count up in their flag, `adjust_timer` shifts the next firing for a story reason within bounds (ledger, GM-only). The Narrator sees the clock and each timer's next firing; the player sees the clock ("Day 1, 22:15" with a module `clock_start`, else "T+1:35").
- **N11:** graph `interpretations` and play rulings marked `interpretation` (saved to `library/compiled/<module>/rulings.json`, once per topic) load as precedents at session start; a replay never writes the library; `codex promote-ruling <module> <id>` makes a play ruling a correction (an interpretation in the graph); low-confidence interpretations are flagged in `review.md` by label; `full_review.md` lists them. Narrator prompt: rule silently, a short GM aside only when critical and unclear.
- **C9 compile (for the one Ypsilon 14 re-run):** NPC wire fields `descriptor`, `start_known`, `start_task`, `appearance`, `carries`; the rules section split into `timers` (timers with minutes/repeat/exact, the flags they set, `clock_start`, interpretations) then `rules` (flags, hazards, triggers with item effects, endings). Schema sizes: npcs 3.4k, timers 2.9k, rules 4.0k characters (limit checked 4.7k). The module section cache key now sees the system by IDs and mechanic inputs only (a reworded trigger or a new dial preset re-runs nothing); m3 keys are still read and migrated, so Ypsilon 14's map and clue sections stay cached. The shared `module_compiler.md` is untouched on purpose (it still says "four sections").
- **Debug:** `npcs <session>`, `clock <session> [+min]`, `give <session> <item> [uses]`, `rulings <module>`.
- **Tests:** test_gear, test_npcs, test_clock, test_rulings, H12 harness tests (stop, back out, committed, replay), secrets test extended (unintroduced names and IDs, attitudes, tasks), cache-key tests (reworded mechanic, new preset, m3 key migrated), wire round trip with the new sections. Smoke: torch uses count down, the doctor introduced and following, a 60-minute rest, a repeating minute timer firing, station time, an action waiting for Roll, a module ruling carried into a second session.

### Deviations and why
- The rules section split puts timers *before* rules (the timers section declares the flags its timers set, so rules triggers can react to them).
- An NPC whose description fact is hidden (discoverable) is still not noticed until revealed, as in m3; `seen` starts when they are noticed.
- Old m3 saves load: NPCs met before show as strangers again until introduced (no migration); guns already carried have no shots count; logged m3 Intent Parser responses lack `committed`, so replays of m3 sessions diverge (they would anyway: rolls now stop the turn).

### 2026-12-02 — Playtest notes (Jarrad, Ypsilon 14 on the live backend)
- A radio Rosa handed over never reached the item list (the Narrator called it "borrowed") → tuning: `prompts/game/narrator.md` now ends each turn with a checklist (anyone noticed is revealed, names learned are introduced, anything in the character's hands or pack, borrowed included, is gain_item, shots are use_item, payments are cost or adjust_resource, NPCs moving are npc_move).
- The Narrator called a woman "Dana" before anyone named her → bug (E12, packet): the scene packet gave every NPC's real name as `name`. A stranger's entry now has `call_them` (descriptor) and `secret_name_unknown_to_character`; `name` appears only once introduced. Prompt updated to match. Plus a code check (option D): prose that uses any part of an unintroduced NPC's name is flagged (GM-only `continuity:` event, turn marked for the Auditor; `debug beats`/turn log). Test in `test_npcs.py`.
- People described in prose never became "seen" (no reveal of their description) → covered by the checklist for now. Design next (Jarrad): B, NPCs in plain sight seen on arrival unless marked hiding (a firm engine rule); C, a reconciler that catches beats the Narrator missed.
- Ypsilon 14 recompile cost US$0.83.
- Design (Jarrad): E15 NPC presence (visible, obscured, hiding, remote; disguised and heard_of reserved), apart from what the character knows and which facts show (Dana's discoverable description was right for its text but had been read as "can't be seen"); H13 continuity checker after the prose, before beats apply (option C2). Built: visible NPCs are seen on arrival; `npc_presence` beat; `npc_move` to remote; the compiler writes `start_presence` (old graphs keep the m3 rule); remote NPCs show "on the comms". The checker (`continuity_checker`, Small, `continuity_check` in game.json) proposes only reveal, introduce_npc, npc_presence, npc_move, gain/lose/use_item; its beats are validated, marked `source: checker` in `debug beats`, and mark the turn for the Auditor. Success criterion 2 now allows two Small calls on the critical path. Smoke: a handed-over battery with no gain_item is added by the checker.
- Code-reviewer on E15/H13, fix first, fixed: the checker saw people never met and could introduce or show them anywhere → its list leaves out unseen NPCs and its NPC beats only apply to people here or in contact; it could repeat a gear change the Narrator made (double shots or items) → its item beats are dropped when the Narrator changed gear the same way; a leaked name was flagged but not introduced (spec says both) → introduced in the same turn when the person is here. Later, done: a remote stranger shows no appearance. Later, not done: the checker judges the room before the Narrator's beats (a move turn sees the old room); its input budget isn't enforced; replays of sessions from before H13 diverge (no logged checker response); obscured NPCs aren't revealed by a search on their own (the Narrator or checker shows them); no broken fixtures for `start_presence`/`disguise`; the name-leak titles list is English and in code.
- Playtest (new session after the NPC re-run): the opening had Sonya speaking over the comms; the panel showed "a voice on the comms", then later Mike (off-stage, only named in dialogue) as the contact while Sonya wasn't → bug (E15): recording where a caller is (`npc_move` to her node) took her off the channel; only arriving where the character is ends remote contact now (test). Bug (H13): the checker couldn't put an unmet speaker on the comms (it only touched people met and here) → it may propose `npc_presence remote` / `npc_move remote` for anyone alive, but still introduces only people here or in contact (test). Prompts: the speaker over the comms is the one marked remote, set back when the call ends, naming someone doesn't put them on the comms (`narrator.md`, `continuity_checker.md`). Debug `npcs` and the full review now show presence. Cause found from `debug npcs` and the ledger: no beat touched Mike; the compiler gave the missing Mike `start_presence: remote` (read as "absent") and Sonya, who greets the crew over the comms, `visible` at the workspace. So the "voice on the comms" at the start was Mike, and naming him showed his name. → tuning (C9): `prompts/codex/module_compile_npcs.md` remote now means "talking with the characters over comms when play starts", never "absent"; off-stage people are visible with no node. Needs one more NPC-section re-run (about US$0.29) to test it blind. Good news from the same ledger: the timers section's interpretations (N11) loaded as precedents and read well (Hits as Wounds, the 10-real-minute monster rule as a 1d60+60-minute repeating timer, a missing insert ruled around).
- Ypsilon 14 needs one more NPC-section re-run (about US$0.25-0.35) to compile `start_presence`, as the test that ingestion judges presence without Jarrad checking the module.

### Review (code-reviewer) fixes
- Fix first, fixed: `npc_harm` and follow/stay events carried the real NPC ID to the player (SSE and the resume log) before the NPC was introduced → events use the player-view ID (`stranger_<n>`); the secrets test now checks player events too (fails without the fix).
- Fix first, fixed: fake-backend play wrote interpretation rulings into the real `rulings.json` that live sessions load → fake play keeps its own `rulings_fake.json` (as `cache_fake/` for the Codex).
- Fix first, fixed: a committed roll blocked out-of-game questions too → only an in-world action or a choice is refused; a meta question keeps the pending roll. The player view shows "committed".
- Fix first, fixed: no broken-fixture tests for `time_costs.json` or the new `game.json` fields → four broken fixtures (unknown kind, bounds out of order, jitter out of range, bad `item_uses_fields`).
- Later, done now: `gain_item` names capped at 80 characters; trigger item quantities 1-20; the resume log shows an action that stopped for Roll once; spec section name matches the code (`timers`).
- Later, not done: a revealed secret of a stranger keeps its fact ID (compiled IDs like `<npc>_secret` hint at the name); blocking file write when a ruling is saved (small, on the critical path); positive `adjust_resource` doesn't check a resource maximum (credits have none); sanity bounds `MAX_ITEMS_PER_BEAT`, `MAX_MONEY_PER_BEAT`, `MAX_TIMER_FIRES`, the 200-character task cap and the non-engaging actions (move, look) are in code; no save migration (see Deviations).
- Risk to check on the PC: the clue section stays cached only if the NPC re-run keeps every NPC ID; run the estimate first and expect `module_map` and `module_clues` at 0 pages (clues is marked as an upper bound until the run shows the IDs held).

### What to look at (playtest)
Before playing, on the PC (live, about US$0.90-1.40):
1. `git pull` on `m4-play-quality`, `uv sync`, `npm --prefix frontend ci`.
2. `$env:CANDLELIGHT_MODEL_BACKEND="live"; uv run python -m candlelight.codex estimate ypsilon_14`: expect `module_map` cached, `module_npcs`, `module_timers`, `module_rules` to run, `module_clues` shown as an upper bound. If map shows a cost, stop and tell me (the m3 key didn't hit).
3. Run the plan it prints (`... run <plan_id> --approve`), then `codex full-review ypsilon_14` and check the NPCs' descriptors, the timers (minutes, repeat, exact) and the interpretations against the book.
4. Mothership weapons: `uv run python -m candlelight.debug schema-ids mothership pistol` then `schema-entry mothership items.<id>`; if there is no Shots-style stat, add one with a correction (free).

Checklist (Ypsilon 14, live, debug on):
- V10: click a suggested choice: its text fills the box. Send it unchanged (counts as the choice), then click another, edit it and send (treated as typed text).
- H12: try something risky by typing ("shoot the ..."): the turn stops with "Roll needed" and a Roll button, no narration yet; click Roll and the outcome is narrated. Next time, type something else instead of rolling: the action doesn't happen. `debug packet` shows `hesitated_over_roll`.
- E11: the clock in the location panel moves with each turn (station time if the module gives one, else T+h:mm); ask the GM a question: no time passes. `debug clock <sid>` lists timers and when they fire next; `clock <sid> +30` moves time on. The module's timed events should come at varying times, and the Narrator may shift them for noise or hiding.
- E12: a crew member you meet shows as a descriptor ("a wiry miner"), not a name; after they tell you their name it changes; after you deal with them, "(seems wary)" shows, never the exact value. `debug npcs <sid>`.
- E13: ask someone to come with you: "with you" shows and they arrive with you in the next room; send someone away: they stay gone (`debug npcs <sid>` shows where and their task).
- E14: fire a weapon: its shots count down on the sheet; buy something: credits under Condition go down, and a purchase you can't afford is refused. `debug give <sid> <item> [uses]` to test.
- N11: hit a wording problem (Ypsilon 14's "Hits" vs Wounds): `debug rulings ypsilon_14` lists the compiled interpretation; a new interpretation ruling from play appears there and holds in a second session (`debug packet` precedents). `codex promote-ruling ypsilon_14 <id>` turns one into a correction.

### Known gaps and questions
- Nothing live has run in m4: the new prompts (Narrator beats, NPC and timers sections) are untested against a real model.
- Credits change only through beats the Narrator proposes; whether it does so reliably is a playtest question (prompt tuning if not).

### Key tuning values
- `time_costs.json`: move 5, search 10, talk 5, fight 1, rest 60, repair 30, other 5 minutes; `timer_jitter` 0.25; `timer_adjust_max` 0.5.
- `game.json`: `item_uses_fields` shots/ammo/rounds/uses/charges; `currency_resource` credits; `narrator_resources` [credits]; `npc_impressions` (hostile..allied); `npc_stranger` "a stranger".

### Cost (from the cost log)
- No live calls in the cloud build session (fake backend only).
- 2026-12-02 Ypsilon 14 recompile on the PC (NPC, timers and rules sections): US$0.83, within the US$0.90-1.40 quote. Graph valid; full review checked. Mothership pistol has a Shots stat (E14 needs no correction).

## Milestone 3: Module ingestion (2026-12-01 to 2026-12-02, merged 2026-12-02)

### Stopped at / Next step
Stopped at: m3 merged to `main` (GREEN). The Haunting of Ypsilon 14 compiled live (US$1.57 plus free rebuilds), Mothership recompiled with conditional creation, gear and action sections (US$0.91), and Ypsilon 14 played in the browser on the live backend; Jarrad confirmed m3.
Next step: say "start", then plan m4 "Play quality" (E11 clock, N11 rulings book, E12 knowing NPCs, E13 NPC whereabouts, E14 gear in use, H12 explicit rolls, V10 editable choices) on a new branch `m4-play-quality`. Ypsilon 14's NPC descriptors (E12) and timer minutes (E11) need compile changes: batch them into one module re-run.
Open questions carried forward:
- Credits: do they show under Condition? (Jarrad to check.)
- Module rules extensions and companions (pets, drones as NPC-like): design first (spec review list).
- Gemini MCP choice (m7); subscription-plan backend (after m5 telemetry).

### Built
- **C9 module compile:** module manifests compile against their system's compiled schema (`library/compiled/<system>/system_schema.json`, Mothership with corrections on the PC). Four Top sections (map; NPCs; clues and conclusions; flags, hazards, timers, triggers, endings), each a flat all-required wire shape (`codex/module_wire.py`) converted to module graph v1 and checked against the system. Errors go back to the owning section (`codex_compile_repairs`), then what still fails is downgraded: a hazard, timer or trigger becomes a GM note, an exit lock becomes a GM note, a clue at an unknown place is dropped, each flagged. Clues gained `relocate_hint` (GM only) and `added`; conclusions with fewer than `codex_clue_paths` clues are a review warning. Hand corrections work for modules (`corrections.py` is generic now; `codex correct <module>`).
- **C3 for modules:** `codex_module_extractor` (Mid, batch) with module record kinds (location, npc, clue, hazard, timer, event, ending, item, table, background, other), paraphrased details and a `secret` hint.
- **C4:** `codex_second_pass` (Small, batch, different prompt) reads only numbers on the page types in `codex_second_pass_types`; `diff_numbers` flags numbers read differently, missed or found by one pass only.
- **C6:** `codex_settler` (Top) re-reads the page image for pages with disagreements or failed records; resolved records replace the first pass (`settled.json`), unresolved ones stay flagged with the settler's note. Cached; estimated exactly once both passes are cached, otherwise as an upper bound.
- **C10:** `review.md` is spoiler-safe: problems and page references only, every name and ID replaced by a label ("NPC #2: health extracted as 10 vs 12, lantern_wreck_book p.3"). `codex full-review <module>` (free) writes `full_review.md` with everything and each field's visibility, for checking against the book (Jarrad's request for Ypsilon 14).
- **Play from the library:** valid compiled modules with their compiled system are offered next to `data/scenarios/` (`data/library_modules.py`); an invalid or system-less one is not offered and says why. No code names a module (C14).
- **V9 starting gear:** `grants_items` on creation options, steps and table rows; the creation compile writes row gear as `table_items` (Mothership loadout tables), attached by code; creation adds the items. The homebrew scenario's roles now give a cutting torch / hand lamp.
- **N6:** the engine lists stranded clues (holder dead, no place); the packet shows them with the module's hint; a `relocate_clue` beat moves an unfound clue to a living NPC or a node, validated, recorded as a ledger `relocation`, never shown to the player. Clue location reads go through `clue_place` everywhere.
- **C13:** the first time an NPC matters (an attack on them, hit or miss, harm, or the character hit while they are present) the `stat_verifier` (Small) re-reads their stat block against the source page's text, in the post-turn step (off the critical path; replays run it at the same row). Cached per module in `library/compiled/<module>/verify/`; a disagreement at or above `verify_min_confidence` shifts the session's NPC health by the difference; every disagreement is listed in `play_flags.json` and shown in the review for a correction. Hand-written scenarios are never re-verified.
- **Debug:** `clues <session>` (each conclusion's clues, where they are now, found, stranded, relocated).
- **Tests:** module wire round trip; module pipeline end to end (settle fixes a planted misread, review names nothing, full review shows everything, corrections, cached re-estimate, changed prompt refuses the plan); library modules (listed, play to an ending, invalid or system-less not offered); V9 gear from options, steps and rows; N6 stranded/relocate/validation/packet; C13 once per NPC, fix applied, flag listed, replay identical; tool list. Smoke: system compile, module compile, module play to an ending with gear and C13, the m2 game.

### Deviations and why
- C13 triggers on an attack attempt as well as harm (a missed attack still means the stat block matters).
- C13 reads the source page's text (from the Codex split cache), not the image, to keep it a cheap Small call; a module whose pages aren't on the machine skips re-verification.
- The module compile is keyed on the full records prompt, so re-extracting any module page re-runs all four sections (modules are small; system-style partial keys can come later if it costs).
- The Lantern Wreck (original, hand-written) is the module test fixture; its fake compile responses are generated from its target graph by `backend/tests/fixtures/codex/make_module_fakes.py`.
- Adding `grants_items`/`table_items` to the system creation wire shape means the next Mothership run re-runs the creation section only (about US$0.23 at the m2 rate); core and mechanics stay cached.

### 2026-12-01 — Playtest notes (Jarrad)
- Mothership creation recompile "NOT VALID", every error naming the homebrew test rules (`salvage_rules_book`, `stats.grit`, `cutting_torch`) → bug: the run used the fake backend (the CLI default; the handover steps didn't say to set `CANDLELIGHT_MODEL_BACKEND=live`). Three fixes: (1) the fake backend's step cache is `cache_fake/`, so a fake answer can never be reused by a live run (it had been cached under the live key); (2) a schema or module graph that fails validation never replaces the last good `system_schema.json` / `module_graph.json`: it goes to `*.rejected.json`, and `codex correct` starts from the rejected compile and promotes it once valid; (3) `codex run` refuses the fake backend on real books (no `--sources-dir`) and `codex estimate` warns. One-off cleanup on the PC: delete the poisoned `library/compiled/mothership/cache/compile_creation/*`, then a live estimate and run (creation section only).

- Ypsilon 14 estimate: 2 PDF pages (pamphlet sheets), US$1.63 upper bound → before the run: every module page with text is extracted unless classified pure art (a map sheet carries the room key; the classifier's `needs_extraction` and the map skip no longer apply to module books); `map` added to `codex_second_pass_types`; a module run with no records stops before compile (no Top calls on nothing).

- Answers to the review questions → built: C13 attack intents are data (`verify_on_intents`); N6 fails forward (stranded now also means out of reach; `missed_clues` in the packet; destinations must be reachable or a living NPC, off-stage allowed); a reusable Narrator skill `prompts/game/skills/gm_craft.md` via a new agent field `skills` (cached prefix). Design for later: modules adding their own items, conditions and mechanics (spec review list).

- First live Ypsilon 14 compile (US$1.57, 2 PDF pages, 17 disagreements settled): NOT VALID, eight "timers: unknown node ''" → bug in the converter: `anywhere` timers needn't name a node (the compiler left it empty, as the field description allowed); they are now filed under the start node. The error had also been routed to the map section, so the one repair pass re-ran the map for nothing (about US$0.35) → timer and hazard errors go to the rules section; wire errors are reported one per problem. Also: a plan with every compile section cached makes no paid repair calls (straight to the free downgrade); `full-review` shows the latest compile even when it was rejected. Re-run: estimate should be US$0 (all cached).

### 2026-12-01 — Playtest notes (Jarrad, first Ypsilon 14 session on the live backend)
- Max health shown beside health ("Max health 15/20", "Health 15/15") → bug (V1 sheet): a resource that only holds another's maximum is folded into it (sheet and Narrator).
- Android's extra wound missing (max wounds 2 of 3) → bug (E3/E4): a class bonus adjusted `max_wounds` before it had its start value, so it started from 0 and the low clamp ate the +1; a resource adjusted before it is set now starts from its `start`.
- Four loadouts for one Android, skill guidance with no skills to pick → bug (E4): creation steps couldn't depend on earlier choices. Creation steps gained `when` (`choices.<step>.<option>`), skipped when false; skill picks are choice steps checked against `requires_any`; the creation compile prompt now asks for per-class steps, follow-up stat choices and real skill picks, and the compiler sees each table row's result.
- Loadout gear not on the sheet; the Narrator said "no items, no pet" → bugs (V9): the Narrator's sheet lacked the rolled notes (now sent, with item names); loadout rows can give items via `table_items` and, decided by Jarrad (option A), loose gear by name (`loose_items`, kept as `loose:<slug>`). Pets and drones as companions (NPC-like) → spec review list.
- A suggested choice named the goo before it appeared → bug (E9, prompt): `prompts/game/narrator.md` now puts choices and GM answers under the secrets rule and says to build choices only from what the character has met.
- "Mike's old bunk has been cleaned out" shown on entering the quarters → compile judgement (C9): the detail was `known`. Holistic fix, no spot correction (Jarrad): first a map prompt change (reverted, see below), then a converter rule: compiled room details are always hidden until revealed.
- Credits: Jarrad to check whether they show under Condition (compiled as a resource).
- Paid re-runs needed: Mothership creation section (about US$0.25-0.40), then Ypsilon 14 map section.
- Ypsilon 14 map re-run estimate showed all four sections (US$1.43): sections after a re-run were counted without saying they are reused when IDs stay the same → the estimate now marks them "upper bound: reused if the sections before it keep their IDs". Jarrad picked option B over paying: the map prompt change is reverted (the cached map is valid again) and a converter rule hides every compiled room detail until the Narrator reveals it (`hide_details`; the description is the first glance). Re-run cost: US$0.
- Mothership creation, gear and actions recompile: schema VALID, creation section right (Jarrad), US$0.91 against a US$0.35-0.55 quote ("expensive; minimise rebuilds"). Why: each section sends the full records prefix (now with every table row) and runs at high effort (thinking billed as output). Done now: a health-check test keeps every Codex output schema under the largest size the API has accepted (4,700 characters), so a grammar refusal is caught before a paid run. Practice: free corrections before recompiles; batch format changes into one recompile; new schema fields optional. m4: calibrate Codex `estimate_output_tokens` from the cost log; lower effort for the small gear and actions sections when they next re-run.
- Mothership creation recompile: API 400 "compiled grammar is too large" (nothing spent) → the creation section's output schema grew past the API's grammar limit with step conditions and loose gear. Split as in m1 (decision 2026-11-30, compile in sections): `creation` (steps), `gear` (loadout `table_items`), `actions` (action map); schema sizes 4.5k / 1.0k / 1.3k characters against 6.1k that failed (Ypsilon 14's accepted rules section is 4.7k). Core and mechanics stay cached (their shared prompt is untouched; it still says "three sections", to fix with the next full recompile).

### 2026-12-02 — Playtest notes (Jarrad, Ypsilon 14 on the live backend)
- A suggested choice "Say plainly: I think something is hunting the crew, and noise matters" gave the mystery away → tuning: `prompts/game/narrator.md` (offer_choices: choices are actions, not conclusions; never put a theory or deduction in the player's mouth) and `prompts/game/skills/gm_craft.md` (never make the deduction for them).
- Advantage granted but only one die shown → bug (E2): the engine rolled the compiled `advantage_dice` (evidently 1 for Mothership); advantage and disadvantage now always roll at least two dice. Regression test.
- Shooting sometimes resolved with no roll → tuning: `prompts/game/intent_parser.md` risk: attacking, shooting at or fighting someone is always at least medium (the balanced dial rolls from medium). An explicit "Roll" step for every roll → design (below).
- Design changes → Jarrad picked A1 (editable choices, V10), B1 (seen / introduced / impression, E12), C1 (NPC whereabouts with a move/follow beat, E13), D1 (gear quantities and uses with beats, E14), E1 (every roll waits for a Roll button, H12); all in a new m4 "Play quality" with E11 and N11; cost telemetry moves to m5, later milestones shift by one. m3 merged.

### Review (code-reviewer) fixes
- Fix first, fixed: the creation compiler was never shown item IDs or table row ranges (the live Mothership recompile would have guessed gear IDs) → `compile_prompt` lists items by ID and each table's row ranges (prefix text only: no extra recompile).
- Fix first, fixed: a table row's unknown gear sent the repair to the core section → routed to creation.
- Fix first, fixed: C13 changed state outside a logged row (a spend-cap or error after it broke replay) and replay read and wrote the library cache → verification works on the copied state; verdicts are logged in the post-turn row (also when the Scribe is skipped at the cap) and replay applies them as logged, touching nothing in `library/`; an NPC is only marked verified once checked; the cache key includes the verifier's prompt and model.
- Fix first, fixed: a re-read could leave a dead NPC with health or knock a living one to 0 → down or dead NPCs are left alone, living ones stay at 1 or more (engine test).
- Fix first, fixed: free text from the settler and verifier reached `review.md`, and the redactor missed a second ID for an already-labelled thing → notes go to `settle_notes.json` and `full_review.md` only; every term is registered under its label.
- Fix first, fixed: settling could make Top calls the plan didn't count (pages outside the second-pass types, or not extracted yet) → every page whose records aren't known yet counts in the settle upper bound, and a run refuses more settle calls than its plan listed.
- Later, done now: the Scribe sees player-visible events only (no relocation or verify notes in future journal entries); `codex_second_pass_types` is checked against the classifier's page types (broken fixture).
- Later, not done: the clue prompt and `WClue.added` say "three" while `codex_clue_paths` is data; the module compile base includes dial preset IDs and mechanic trigger text, so editing either re-runs all four Top sections; the settle fingerprint leaves out the image edge size; a repair pass can re-call a later section whose earlier IDs changed (cap still applies); blocking file reads in `_verify_npcs` and `LibraryModules.scan`; the smoke run doesn't exercise a relocation or a C13 fix that changes health (unit tests do).
- Questions for Jarrad (answered 2026-12-01, see playtest notes): (1) C13 fires on the intent ID `attack` (from the compiled action map); if Mothership names it differently, C13 only fires on harm. Make the trigger intents a data list? (2) N6 is broader than the spec text: `relocate_clue` doesn't require the clue to be stranded or the node reachable, and accepts an off-stage NPC; stranded detection covers dead holders only. Tighten now or keep for m3?

### What to look at (playtest)
- See the checklist in the handover message.

### Known gaps and questions
- Nothing live has run in m3: module prompts, visibility judgement and settle volume are untested against a real book.
- Item records found in a module (C3 `item`) are not yet placed in the graph (no item format in module graph v1); C13 covers NPC stat blocks only.
- Stranded-clue detection covers dead holders only; a skipped place is left to the Narrator's judgement (the beat allows it).

### Key tuning values
- `codex_second_pass_types`: stat_block, table, npc, location. `codex_clue_paths`: 3. `verify_min_confidence`: 0.8.
- Agents: module extractor mid (batch), second pass small (batch), settler top, module compile sections top (effort high, 48000 out), stat verifier small.

### Cost (from the cost log)
- No live calls in m3. Fake-backend list prices: Lantern Wreck (5 pages) estimate US$1.98 upper bound, actual run US$0.12 at list prices on estimated tokens.

---

## Milestone 2: Engine + harness, text only (2026-11-30 to 2026-12-01, merged 2026-12-01)

### Stopped at / Next step
Stopped at: m2 merged to `main` (GREEN: 243 pytest tests, 6 vitest tests; smoke plays 12 turns to an ending with an out-of-game question and replays identically). Live homebrew session played; Mothership recompiled live with guidance, two corrections applied, schema VALID; Jarrad reviewed `review.md` and confirmed m2.
Next step: say "start", then plan m3 (module ingestion: *The Haunting of Ypsilon 14*) on a new branch `m3-module-ingestion`.
Open questions carried forward:
- First live Narrator run: prose quality, beat discipline, latency (nothing live has run yet).
- Corrections file contents for Mothership (`credits`, `toxic_atmosphere`), written by Jarrad on the PC.
- Rules and stats checking tool, ship/economy rules (after the MVP); Gemini MCP choice (m6); Ypsilon 14 structure vs session length (m3).

### Built
- **C7 corrections (m1 carry-over):** `library/compiled/<manifest>/corrections.json` with `remove` / `replace` / `merge` by ID path, applied by code after every compile and by `codex correct <manifest>` (free); the schema as compiled is kept in `system_schema.compiled.json`; applied corrections and failures in `review.md`.
- **Narrator guidance:** Codex `guidance` step (`codex_guidance`, Mid, batch) distils the `gm_guide` book into paraphrased guidance (`guidance.md` in `library/`), in the plan and estimate, cached, read into the Narrator's prefix. A guidance failure never invalidates the schema.
- **Module graph format v1 (C9 shape):** `data/module_graph.py`: facts with `known` / `discoverable` / `gm_only`, nodes, exits (with `requires`), hazards (system mechanics, on enter or on failed check), timers, NPCs (motive, voice, secrets, stats, attitude), clues to conclusions, flags, triggers, endings; validated against the system. The homebrew scenario now has *The Silent Relay*: 5 nodes, 2 NPCs, a 3-clue chain, 3 endings (original content).
- **E1:** splitmix64 dice RNG whose state is one integer in the game state; forced rolls queue (D3).
- **E2:** resolution from the schema: roll-under/over (with or without equal), advantage/disadvantage (best/worst by outcome), auto success/failure, doubles and natural criticals, skill bonus as `input.bonus`.
- **E3:** mechanics runner for every step op, clamped to stat ranges and resource `low`..`max`, table-row and condition effects, bounded depth.
- **E4:** creation runner (roll, table roll, choice with effects and skills, derived, text) then resource start values and entry into the start node.
- **E5, E8:** `GameState` (node, knowledge states, revealed facts, clues, flags, NPC states, hazards, timers, triggers, choices, pending check, append-only ledger, journal, ending); triggers settle in bounded passes; endings in file order.
- **E6:** seven beats as pydantic models (also the Narrator's tool schemas), validated against the state after each earlier beat; invalid ones dropped, logged, and the turn flagged (`audit`).
- **E7:** dial presets gained `roll_at_risk`, `rules_clerk`, `narrator_tier`, `narrative_weight`; system default → module override → player choice.
- **E9:** `player_view` built field by field from visible content; `player_events` filters GM events (triggers, flags, timers, rejected beats, rulings, gm-only hazards). Secrets tests walk every fact through a scripted playthrough, and the API test checks every HTTP and SSE body.
- **H3-H8, H10, N1-N5, N9:** `harness/turn.py` pipeline; six game agents in data with prompts in `prompts/game/`; Intent Parser with clarifying questions; action map → engine roll before narration; Rules Clerk only when the dial says (with rules-index passages when the system has an index); packet builder cutting ledger, then precedents, then older turns to the Narrator's budget, Lorekeeper ranking when many compete; Narrator streams prose and proposes beats as tool calls; Scribe after the turn (ledger facts, journal); Creation Guide flavour per step, non-blocking. H7 escalation: schema failures retry, then one step up; low confidence one step up; logged as escalated.
- **K2:** session spend cap on live spend only; from the warning the Narrator drops to `narrator_warn_tier`; at the cap live calls stop with a message.
- **S1-S3:** SQLite sessions, named and `auto` saves (after every turn), turn log and per-session model-response log; `replay` re-runs a save's later turns against the logged responses in a scratch store and reports identical or the first divergence.
- **Model client:** tier override per request, `escalated` on cost rows, `stream()` with text deltas, tool definitions from the beat models (cached), tool calls parsed into `{text, beats}`; fake backend streams in chunks and takes code handlers (the rule-driven fake Intent Parser and Narrator, D8).
- **API:** FastAPI with SSE turns (`narration`, `event`, `state`, `done`, `error`), creation, flavour, saves, resume log, per-session lock; serves `frontend/dist` when built. **D1:** debug routes only with `CANDLELIGHT_DEBUG=1`.
- **D2-D6:** debug commands `sessions`, `seed`, `force-roll`, `packet`, `prompt`, `beats`, `agent-output`, `gm-view`, `jump`, `flag`, `save`, `load`, `saves`, `replay`, `ledger`, `journal`, shared by the console, the debug panel and tests; a running server picks up console edits from the auto save.
- **V1, V2:** Svelte 5 (runes) + Vite + TypeScript: home (new or resume), creation wizard, chat with streamed narration, roll and event lines, choice buttons and free text, location, clues and sheet panels, save box, ending panel, debug panel.
- **Tests:** engine core and play, secrets, session store, harness end to end (play to an ending, replay identical, escalation, spend cap, dial step-down, clarify, choices skip the parser), API leak test, debug commands, corrections, guidance, live-backend stub for tool calls, 4 new broken loader fixtures; vitest for the SSE parser and chat log. Smoke: the Codex run plus a scripted 12-turn game.

### Deviations and why
- `move_to` is a beat, not an engine move on intent: the Narrator decides whether the move happens (a risky move gets a `request_check`). The engine still validates exits and locks.
- Endings' texts are `discoverable` facts the engine reveals when the ending is reached (so `gm_only` stays never-shown); timers got an `anywhere` field (life support counts on every turn).
- Clarifying questions don't advance the turn counter and skip the Narrator.
- Spend-cap tests fake a live backend by renaming the fake backend; no live call is made.
- New dependencies: `fastapi`, `uvicorn`, `httpx` (dev); frontend `svelte` 5, `vite` 8, `typescript` 6 (svelte-check doesn't take TypeScript 7 without extra setup), `svelte-check`, `vitest`. The lockfile was made on Node 22 in the cloud (the project pins Node 24); `npm ci` on the PC should accept it.

### Review (code-reviewer) fixes
- Fix first, fixed: loading a save left the abandoned turns in the Narrator's recent turns, the resumed story and replays → each save records its lineage (turn and response rows); loading marks exactly those rows active (decision 2026-11-30).
- Fix first, fixed: replay defaulted to the auto save (replayed nothing) and only compared state for creation → replay needs a named save (the debug command picks the newest), compares the state hash after every row, runs the Scribe where it ran (now its own row), re-applies debug edits (now logged as turns), and a turn that fails part-way sets its logged responses aside.
- Fix first, fixed: secret paths → the module check rejects trigger reveals of `gm_only` facts and `gm_only` ending texts (broken fixture), `reveal()` refuses `gm_only` as a second guard, the Intent Parser's scene (whose clarifying question reaches the player) and the fake Narrator's choices leave out undiscovered exits; the API test now checks `/log` and unrevealed discoverable text too.
- Later, done now: the turn route takes the session under the lock; post-turn failures are logged; unknown `/api/*` paths are 404 (not the SPA page); a save-format version check on load; N4 step-ups carry a cost-log note; packet size estimated on the text as sent; input length, Scribe and precedent limits moved to `game.json`; the opening scene also starts after a reload before it ran; the smoke session clicks a choice button.
- Later, not done: blocking SQLite on the event loop (fine for one local player; move to a thread or one connection before multiplayer or slow disks); cost reads scan the session's rows per call; the packet never cuts location or NPCs and the budget can go negative with a very long `guidance.md`; a live stream that fails part-way logs zero usage; no `AbortController` on a turn stream; no unit tests for packet cut order and Rules Clerk routing; the smoke session doesn't touch the Clerk, the Lorekeeper, `request_check` or SSE.
- Design questions answered by Jarrad: Intent Parser and Rules Clerk retry on Small only, no Mid step-up (data change); clarifying questions therefore no longer escalate; guidance by system ID is fine for now (decision 2026-11-30). The questions were: H7 escalation can add Mid calls to the critical path (Intent Parser or Clerk stepping up), against "at most one Small plus one Mid"; every clarifying question escalates first because `intent_clarify_below` 0.4 < `min_confidence` 0.5; guidance is looked up by system ID, so the homebrew scenario never uses the Mothership guidance.

### What to look at (playtest)
- See the checklist in the handover message.

### Known gaps and questions
- No live model call has run in m2: Narrator prompt quality, beat discipline and streaming against the real API are untested.
- The player journal UI is m5 (V6); journal entries show in the debug panel only.
- Compiled modules from `library/` arrive with m3; m2 plays `data/scenarios/` only.

### Key tuning values
- Agents: narrator mid (story preset: top), budget 24000 in / 2000 out; intent parser, rules clerk small, 2 tries on schema failure, no step-up; lorekeeper, scribe, creation guide small.
- Dial presets: crunchy roll at low risk, Clerk on unmapped and edge cases; balanced roll at medium, Clerk on unmapped; story roll at high only, no Clerk, Narrator at top.
- `game.json`: warn tier mid, clarify below 0.4, 4 recent turns, 30 ledger entries, Lorekeeper from 8 candidates, Scribe 5 facts per turn, Creation Guide on, 3 rules-index hits.

### Cost (from the cost log)
- Live homebrew session (balanced): 30 turns, 73 calls, US$0.57, about US$0.019 a turn; Narrator US$0.563 (30 calls), Scribe US$0.009, Intent Parser 5 calls, Creation Guide 7; cache hit rate 37%; 0 escalations; 0 Top step-ups. Critical path held at one Mid call per turn.
- Mothership recompile (one paid run): US$0.83: compile sections about US$0.75 (core 0.18, creation 0.23, mechanics 0.34), guidance US$0.08; classify and extract cached.
- Fake smoke game: 12 turns at list prices on estimated tokens (no real spend).

---

### 2026-11-30 — Playtest notes (Jarrad)
- Live session, first turn: browser "TypeError"; server: Anthropic client "Could not resolve authentication method" → bug: the live backend started without `ANTHROPIC_API_KEY` (no usable `.env` on the second PC, or a BOM / empty variable hiding it). Fixed: `.env` loader tolerates a BOM, CRLF and `export`, fills an empty existing variable; live mode refuses to start without a key and says where to put it; client errors reach the player as a message.
- Live 30-turn homebrew session (balanced dial), cost US$0.57: Narrator 30 calls US$0.563 (about 5.2k uncached input and 790 output tokens a call; the cached prefix works), Scribe US$0.009, Intent Parser 5 calls, 0 escalations. About US$0.019 a turn; a 3-hour session would be about US$2-3.
- Cost, no prose impact → done: the Narrator's packet is sent as compact JSON (was indented; the debug `packet` command still shows it readable). Trimming recent turns or ledger entries was not done (risk of a forgetful Narrator). Prompt reorder for more caching → design change (H10, m4).
- Narration felt good (tone, atmosphere). NPC dialogue a bit "Claude-coded" → tuning: `prompts/game/narrator.md` gains a "How people talk" section (people under pressure, short and specific, no assistant or counsellor phrasing).
- Off the rails (leaving at once, attacking the doctor) → question answered in chat; NPC harm/death and combat beats → design change.
- Out-of-game questions to the GM ("would the crowbar give advantage?") → design change.
- Dice detail → bug against V1 roll results: checks and the roll button now show the numbers ("Grit 45 + Scavenging 10 = 55, with advantage: rolled 67 and 12 with advantage, kept 12, success"; an untrained skill shows +0). New `check_label`, `CheckResult.base/bonus/roll_text`.
- The doctor's name and attitude showed on entering the med bay before she was seen → bug (E9): NPCs are listed only once noticed (description fact known or revealed); Dr Varga's description is now discoverable, and the Narrator reveals it when she is seen. Hidden from the Intent Parser's scene too. Regression test.
- "Back to the hallway" line top right → bug (unclear UI): it was the exit list; the location panel now has a room summary (description, found details), "Here" and "Ways out" headings.
- Found while checking: after a move the choice buttons still offered the old room's exits → bug: exits in the Narrator's packet carry the destination's name, description and exits, and the prompt asks for arrival narration and choices that fit the new place. Regression test.
- Inventory and equipment panel, a mediscan / heartbeat readout, a map, room summary → map is V7 (m5); room summary done now; inventory/equipment and mediscan → design change.
- Jarrad accepted the recommendations (spec and decisions 2026-11-30): built now in m2:
  - **H11 out-of-game questions:** the Intent Parser's new `meta` field; the Narrator answers as "GM:", only `offer_choices` / `ruling` beats apply, no turn or timer advance, choices and pending rolls stay, no Scribe; logged as `meta` rows (replay covers them). The Narrator prompt also says not to pre-clarify or ask for a roll when the outcome isn't in doubt.
  - **E10:** `npc_harm` (damage as dice or a number against stat-block health; hurt, down or dead; dead NPCs can't be targeted or change mood, and their body stays listed) and `apply_mechanic` (a system mechanic on the character with engine-rolled inputs, e.g. damage from an NPC's attack). The homebrew system gained an `attack` action (Reflex check). NPC state gained `health` and `status` (save format compatible).
  - **V9 (plain list):** the sheet's gear list shows item stats; starting gear arrives with creation in m3.
  - Mediscan readout → V8 in m5; prompt-cache reorder → m4 review list.

### 2026-12-01 — Playtest notes (Jarrad)
- Jarrad accepted the playtest additions without another live session, to save cost.
- Subscription-plan backend (Agent SDK on his Claude plan, API as fallback) → spec review list, revisit after m4.
- Step D: the m1 `credits` stat had already become a resource (nothing to remove). The m1 `toxic_atmosphere` condition had an empty failed-save amount. New debug commands `schema-ids` and `schema-entry` to look up IDs for corrections.
- The paid recompile (US$0.83) renamed IDs the first corrections file used (`save_check` → `save`, `body_save` → `body`) → bug in usability, fixed: a correction naming a missing ID now lists the IDs in the compile. The corrections file may start with a BOM.
- The new compile got `toxic_atmosphere` right and trimmed stats and saves to Mothership's four and three. Final corrections (git-ignored, on the PC): add `mechanics.toxic_atmosphere_exposure` (per-round damage the Narrator can apply) and remove the credits upper limit. Schema VALID. Jarrad reviewed `review.md`: looks right. m2 confirmed.

---

## Milestone 1: Codex v0 (2026-11-30, merged 2026-11-30)

### Stopped at / Next step
Stopped at: m1 merged to `main` (GREEN, 156 tests). Mothership compiled live and validated, with equipment items attached via `--keep-compile`; Jarrad reviewed stats, saves, resolution and panic and confirmed m1.
Next step: m2 (engine + harness, text only), starting with the git-ignored corrections file (drop the `credits` stat; the `toxic_atmosphere` damage step), then a single paid recompile that also picks up the uncompiled equipment rules listed in `review.md`.
Open questions carried forward:
- Corrections file format and the first paid recompile (m2 start).
- Rules and stats checking tool (after the MVP); ship and economy rules (after the MVP).
- Gemini MCP server choice (m6); Google AI Pro credits for API-key usage (before m6).
- *The Haunting of Ypsilon 14* structure vs solo session length (m3).

### Built
- **Data requirements, H1, H2, D7:** DataLoader for every type (`game.json`, `tiers/`, `agents/`, `dial_presets/`, `themes/`, `style_bibles/`, `scenarios/`, new `sources/`). Unknown fields, folders and references are errors listed with file and field; `mods/` replace by ID; `mods/game.json` merges fields; `DataStore.reload` keeps old data on failure. `python -m candlelight.data.validate` lights up check stage 2.
- **C7, C5:** compiled system schema format v1 (`data/system_schema.py`): stats, saves, resources, resolutions, mechanics as flat steps, tables, conditions, skills, items, creation, action map, crunch default; dice and expression parser (`data/expr.py`); semantic validator (refs, dice, ranges, table coverage). Hand-written homebrew Salvage Rules in `data/scenarios/derelict_station.json`.
- **H9, K1, K5, D8:** one model client (`llm/`): agent -> tier -> model from data; `fake` (default), `recorded` and `live` backends; live uses structured outputs, a cached system prefix and the Batch API when the agent says so; live responses recorded to `library/recordings/`; a cost-log row per call in `var/candlelight.db`.
- **C1-C3, C8, C12, C14-C16:** `python -m candlelight.codex estimate|run|status|search`. Source manifests (`data/sources/mothership.json`, `salvage_rules.json`); local split and FTS5 rules index (all books, Warden's manual included, free); classify (Small, batch) and extract (Mid, batch) with a fingerprinted step cache; compile (Mid) with one repair call on validation failure; tables and items attached by code from extracted records; outputs and `review.md` in `library/compiled/<manifest>/`.
- **D2:** `debug_commands` (`help`, `reload`, `tier`, `tiers`, `backend`, `cost`, `codex-status`) and a console (`python -m candlelight.debug`).
- **Prompts:** `prompts/codex/page_classifier.md`, `record_extractor.md`, `schema_compiler.md` (system-agnostic).
- **Tests:** 156 pytest tests (loader rules with 20 broken fixtures, mods, reload, schema validator, wire round trip and API schema limits, client and tier switching, fake backend, cost arithmetic, live backend batch handling against a stub client, record validation and diff, split, rules index, pipeline approval/staleness/cache/cap/failure/repair, debug commands). Smoke: full Codex run on a hand-written fixture book with the fake backend.

### Deviations and why
- C5's diff code is built and fixture-tested but has no second pass to compare until C4 (m3), as agreed.
- Equipment pages in the Player's Survival Guide are not extracted when the manifest has a `tables` book, so they are not cross-checked against the Data Tables in m1 (I said they would be flagged). Rules tables found in both books keep the guide's version and items keep the Data Tables' version; the duplicate is flagged. A cheap cross-check can come with C4's diff in m3.
- The compiler's structured output is a flat "wire" shape converted in code (`codex/wire.py`), because the API caps optional and union properties (decisions 2026-11-30).
- Single commit for the build rather than one per slice: the loader, client and Codex import each other's models, and the hard rule is GREEN before every commit.
- `pillow` added (pypdfium2 needs it to save page images); `fpdf2` is a dev-only dependency for rendering the fixture book.

### Review (code-reviewer) fixes
- Fix first: compile output that breaks the schema (bad IDs, page 0, `crunch_default` casing) now goes to the repair call instead of being lost and re-paid; schema build errors are caught.
- Fix first: compile is skipped (and says why) when any classify or extract call failed; failed pages retry on the next run, finished pages stay cached.
- Fix first: output schemas were over the structured-output limits (48 optional, 29 union properties on compile; limit 24 and 16) and would have 400'd; now zero and zero, with a test.
- Fix first: batches are resumable. The batch ID is saved under `library/batches/` until results are collected, so a timeout or Ctrl-C resumes the paid batch instead of resubmitting; a timed-out batch is cancelled and its finished results kept and logged.
- Later, done now: fingerprints hash the output schema as sent and the PDF for image pages, and ignore budgets/escalation/batching; compile fingerprint includes the schema version; non-plain item costs (`1.5kcr`) kept as text and flagged; skipped blank/art pages listed in the plan and review; `vars.<x>.<field>` checked against the step type; duplicate action-map intents flagged; absolute prompt paths rejected; a live call on a non-Anthropic tier is refused; batch error details readable; cost summary split by backend; repair instruction moved to `prompts/codex/schema_compiler_repair.md`.
- Second review (changes since cafd6fc), fix first, all fixed: an invalid cached compile deadlocked (estimate said cached, run needed a repair) → estimates now validate the merged cached schema and plan the repair with its cost; the plan guard now checks each compile section (repair passes stay allowed, as the plan note says); `parse_cost` read ranges and alternatives (`2-5kcr`, `2 or 3kcr`) as one wrong number → now not a number, flagged. Later items done: downgrade notes kept when the schema stays invalid; downgrade repeats until stable and never drops an unmapped error; broken loader fixture for `task_prompt`.
- Left for later (second review): `--keep-compile` baseline seeding when no valid compile ran last; a renamed or dropped table only shows as a downgraded step (add table IDs to the compile key); spend guard checks typical rather than maximum output for compile; newer schemas read by older code fail without a version hint (note for m2).
- Left for later: batch chunking (one batch per step; fine under the 256 MB limit for these books), the spend guard uses typical output sizes so one batch can overshoot the cap a little, minor type-hint and connection-closing clean-ups.

### What to look at (playtest)
- See the checklist in the handover message; everything except the live ingest can be checked with the fake backend.

### Known gaps and questions
- The live backend has not been run against the API (no key in the cloud); first live run is the real test. Steps run cheapest first (classify, then extract, then compile) and each is cached, so a rejected request on the first run costs little and loses nothing.
- Estimates before classification are upper bounds (every page assumed extracted with its image).
- K3 budget enforcement and H7 escalation are data fields only until m4 / m2.

### Key tuning values
- Tiers: small `claude-haiku-5-5`, mid `claude-sonnet-5-5`, top `claude-opus-5-5` with list prices; batch discount 0.5.
- `ingest_cap_usd` 10.00; blank page under 40 chars; image sent under 400 chars or for table/stat-block/equipment/creation pages; images 1568 px long edge; flag below confidence 0.7; one compile repair.
- Agents: classifier small/batch/effort low/2048 max tokens; extractor mid/batch/effort medium/16000; compiler mid/effort high/64000.

### Cost (from the cost log)
- No live calls this milestone (fake backend only). Fake smoke run on the 7-page fixture: 9 calls, US$0.03 at list prices (no real spend).


### 2026-11-30 — Playtest notes (Jarrad)
- First live run on the Mothership manifest: estimate US$1.14 (upper bound), spent US$0.39 (cost log US$0.3935). Classify and extract succeeded and are cached.
- Compile failed: API 400 "compiled grammar is too large" → bug against the m1 done criterion; not quick (the schema is within the documented optional/union limits but over an undocumented grammar-size limit). Jarrad picked option A: compile now runs in three sections (core, mechanics, creation), each with its own small output schema (3.4-4.5k chars, was 9k), sharing one cached system prompt; per-section cache and targeted repairs. New agent field `task_prompt`; agents `codex_compile_core|mechanics|creation` replace `codex_schema_compiler`. Classify and extract stay cached; the next run pays only for compile.
- Estimate after the sectioned compile showed classify and extract uncached again → bug: the new `task_prompt` key was added to every agent's fingerprint. Fixed: optional keys join only when set; fingerprints verified identical to the live run's code (63ee2a5) on the fixture book; regression test on the key shape.
- Live compile run: core succeeded (cached), mechanics stopped at max_tokens, creation not reached; spent US$0.61; 41 flags → tuning: `data/agents/codex_compile_mechanics.json` output_budget_tokens 32000 → 64000, estimate_output_tokens 8000 → 32000; `codex_compile_creation.json` output_budget_tokens 32000 → 64000, estimate_output_tokens 6000 → 16000 (thinking counts towards max_tokens). Core left at 32000 so its cached result stays valid.
- Second compile run: all sections ran, one repair pass (core, which re-ran mechanics and creation), spent US$1.20; one error left: creation `roll_credits` dice `2d10x10` → bug: dice notation had no multiplier. Fixed: `NdMxK` (also `*`, `×`) applied before the modifier; backward compatible, so schema_version stays 1 and every cached section stays valid (keys verified identical to 007cd45). Each run's repair passes are now listed in `review.md`.
- Jarrad asked where to give corrections for the 41 flags → he picked option A (corrections in chat; a git-ignored corrections file only if value corrections remain).
- Flag review (41 flags; corrections given in chat, book text not copied here):
  - Costs with `k`/`m` suffixes (`24kcr`, `100k credits`) flagged as not numbers → bug, fixed: `parse_cost` reads k = thousand, m = million; trailing words keep the text alongside.
  - Ship class, megadamage, space travel, fuel, bankruptcy, shore leave tables → deferred past the MVP (spec review list).
  - Reference tables with no dice (medical treatments, cover, radiation) dropped as "no rows/no dice" → schema format gap: only rollable tables exist. Proposal put to Jarrad.
  - Records extracted from worked play examples (two treatments, a run-away example) → extraction prompt gap. Proposal put to Jarrad (bundle with the re-extraction).
  - Low-confidence rules (wounds, range bands) look right per Jarrad; `starting_credits` cited on a page that doesn't mention it; skill-training page is a diagram → value corrections, after the re-extraction.
  - Prices are guidelines the Narrator may vary with in-fiction justification → design note for m2 (spec review list).
- Jarrad approved reference tables plus the skip-examples prompt rule in one re-extraction; the schema was VALID after the dice fix. Built: `reference_tables` in the schema, `reference_table` records with `entries`, assembly by code, review section; extractor prompt updated (also `dice` empty-string wording and the multiplier). Cache keys checked against b58fad8: only the extractor changed, so classify stays cached.
- Third live run (reference tables): spent US$1.72; one core repair (resources without max) cascaded into mechanics and creation; ended NOT VALID on one empty `adjust` step in a condition; 25 tables, 24 reference tables, 0 items → Jarrad picked option 1 (free): invalid steps become flagged GM notes, resources may have no max, compile keys use compiler-visible records and earlier-section IDs (legacy keys migrated); keys verified identical to 9d0e228, so the next run is free.
- No weapons, armour or gear came out as items (only Loadouts and Price tiers tables) → under investigation: new `codex-pages` debug command lists per page how it was classified, whether it was extracted (and why not), and the record kinds and IDs found.
- Fourth run: schema VALID, US$0.00 (all cached). `codex-pages` showed the Data Tables hold no equipment lists and the guide's equipment pages (p.2, p.10-15) were skipped by the tables-book rule → bug in my assumption: rule removed; compile keyed on rule records only (items/tables/reference tables excluded, older keys migrated); a plan that expected cached compile stops before any unplanned compile call. Keys verified identical to 00e7885 for classify and extract.
- Fifth run: the 7 equipment pages extracted (cached); the run stopped before compile as designed (the pages added rule records; the plan expected compile cached). Page summary now written before compile. Jarrad picked option B → `--keep-compile` attaches new tables and items without compile calls and lists the uncompiled rule records; the paid recompile moves to the start of m2.
- Corrections file → m2 (Jarrad).
- Sixth run (`--keep-compile`): schema VALID with items, US$0.00. Jarrad: "m1 is good" → merged to `main`.

### 2026-11-30 — session wrap-up (cloud session)
Branch: `main` (m1 merged from `m1-codex-v0`, merge commit dff1ef0)
Done: m1 Codex v0 (C1-C3, C5, C7, C8, C12, C14-C16, H1, H2, H9, K1, K5, D2, D7, D8); spec: Ypsilon 14 replaces Another Bug Hunt, drop-in modules, d100 reads 0-99; live Mothership compile VALID with items (total live spend about US$4.10 across six runs: 0.39, 0.61, 1.20, 1.72, about 0.15 for the equipment pages, and 0.00 twice); two code reviews, all fix-first items fixed.
Stopped at: nothing mid-change. Compiled Mothership output lives in `library/compiled/mothership/` on the Windows PC only.
Next step: say "start", then plan m2 (`/milestone 2`) on a new branch `m2-engine-harness`; first slice: the git-ignored corrections file (drop the `credits` stat, fix the `toxic_atmosphere` damage step), then one paid recompile that also compiles the equipment rules listed under "Compile kept" in `review.md`.
Open questions: corrections file format (m2 plan); Narrator guidance from the Warden's manual (m2); m2 engine reads d100 as 0-99 (`zero_based`); later: rules-check tool, ship/economy rules, Gemini MCP choice (m6).
Check: GREEN
- Remaining record notes from Jarrad (no book text here): `credits` stat on p.17 has no ruling behind it (drop); `range_bands_extreme` parsed correctly; `toxic_atmosphere` damage step: Jarrad supplied the rule (damage per round, Body Save for half) → value correction, pending the corrections-file proposal.
- `pages/*.json` single-line, hard to read → fixed: page and step caches now written indented (existing files rewrite on the next split; deleting `library/compiled/mothership/pages/` is free).
- Control characters in `rules_index.sqlite` in Notepad++ → not a bug: it is a binary SQLite file; read it with `codex search`.
- Rules look okay on a first look; deeper check later → design note: a rules and stats checking tool after the MVP, added to the spec's later list and review list.
- Windows smoke failure (unclosed SQLite handles blocking temp-folder cleanup) → fixed in 63ee2a5; `check.py` now prints the traceback tail.
---

## Project kickoff (2026-11-29)

### Stopped at / Next step

Stopped at: spec, decisions, scoping snapshot and workflow files tailored for the web stack on `main`; no game code yet.

Next step: run SETUP.md on the Windows PC (Python 3.12, uv, Node 24 LTS, API keys in `.env`, PDFs into `library/sources/`), then plan Milestone 1 on `m1-codex-v0`.

Open questions carried forward:
- Gemini MCP server choice (decide at the start of m6).
- Whether Google AI Pro Cloud credits cover Gemini API-key usage (check before m6).
- *The Haunting of Ypsilon 14* structure vs solo session length (m3).

<!-- Milestone entry template:

## Milestone N: <Name> (dates, merged YYYY-MM-DD)

### Stopped at / Next step
Stopped at: …
Next step: …
Open questions carried forward:
- …

### Built
- **E1–E3:** …
- **D4:** …
- **Tests:** …

### Deviations and why
- …

### Review (code-reviewer) fixes
- …

### What to look at (playtest)
- E2: start a session, `debug force-roll 05`, expect a critical success.

### Known gaps and questions
- …

### Key tuning values
- …

### Cost (from the cost log)
- Session length, turns, total US$, cost per turn, cache-hit rate, escalations, Top step-ups.

### YYYY-MM-DD — Playtest notes (Jarrad)
- Note → bug / tuning (file: old → new) / design change (spec ID)

### YYYY-MM-DD — session wrap-up (<machine>)
Branch: …
Done: …
Stopped at: …
Next step: …
Open questions: …
Check: GREEN | RED (…)
-->
