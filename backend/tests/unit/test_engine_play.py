"""E4, E6, E7, E8 and E5 play: creation, beats, triggers, timers, hazards, endings, dial."""

from __future__ import annotations

import pytest
from candlelight.data.models import DialPreset
from candlelight.engine.beats import apply_beats
from candlelight.engine.creation import CreationAction, CreationError, creation_act, start_creation
from candlelight.engine.dial import clerk_needed, narrator_tier, needs_roll, resolve_dial
from candlelight.engine.game import end_turn, new_game, player_check
from candlelight.engine.view import player_view
from engine_helpers import created, make_world


@pytest.fixture
def world():
    return make_world()


# --- E4 creation ---


def test_creation_runs_the_procedure(world):
    state = created(world)
    c = state.character
    assert state.creation is None and c.name == "Rook"
    assert all(22 <= c.stats[s] <= 40 for s in ("wits", "reflex")) and 27 <= c.stats["grit"] <= 45  # +5 salvager
    assert all(12 <= c.saves[s] <= 30 for s in ("nerve", "body"))
    assert c.skills == ["scavenging"] and c.choices["choose_role"] == ["salvager"]
    assert c.resources["health"] == 10 + c.stats["grit"] // 10 and c.resources["strain"] == 2
    assert state.node == "docking_ring" and state.knowledge["hab_corridor"] == "known"


def test_creation_is_deterministic_per_seed(world):
    assert created(world, 5).character == created(world, 5).character
    assert created(world, 5).character != created(world, 6).character


def test_creation_rejects_wrong_actions(world):
    state, _ = start_creation(world, new_game(world, 1, "balanced"))
    with pytest.raises(CreationError, match="needs a roll"):
        creation_act(world, state, CreationAction(action="choose", options=["salvager"]))
    for _ in range(5):
        state, _ = creation_act(world, state, CreationAction(action="roll"))
    with pytest.raises(CreationError, match="choose 1"):
        creation_act(world, state, CreationAction(action="choose", options=["salvager", "rigger"]))
    with pytest.raises(CreationError, match="1-60"):
        creation_act(world, state, CreationAction(action="name", name="  "))


# --- E6 beats ---


def test_valid_beats_apply_and_invalid_are_dropped(world):
    state = created(world)
    state, events, outcomes = apply_beats(
        world,
        state,
        [
            {"type": "reveal", "target": "docking_ring_scratches"},
            {"type": "reveal", "target": "clue_medical_log"},  # clue is in the med bay
            {"type": "reveal", "target": "varga_motive"},  # gm_only
            {"type": "move_to", "node": "reactor_deck"},  # not an exit from here
            {"type": "set_flag", "flag": "pattern_seen"},  # engine-only flag
            {"type": "teleport", "node": "x"},  # malformed
            {"type": "move_to", "node": "hab_corridor"},
            {"type": "offer_choices", "choices": ["Try the med bay", "Climb to comms", "Go back", "Wait", "Sing"]},
        ],
    )
    ok = [o.ok for o in outcomes]
    assert ok == [True, False, False, False, False, False, True, True]
    assert "gm_only" in outcomes[2].reason and "not available here" in outcomes[1].reason
    assert state.node == "hab_corridor" and "docking_ring_scratches" in state.revealed
    assert len(state.choices) == 4  # capped
    assert sum(e.kind == "error" for e in events) == 5
    assert any(e.kind == "reveal" for e in state.ledger)


def test_locked_exit_until_flag(world):
    state = created(world)
    state, _, _ = apply_beats(world, state, [{"type": "move_to", "node": "hab_corridor"}])
    state, _, out = apply_beats(world, state, [{"type": "move_to", "node": "reactor_deck"}])
    assert not out[0].ok and "sealed" in out[0].reason
    state, events, out = apply_beats(
        world, state, [{"type": "set_flag", "flag": "bulkhead_open"}, {"type": "move_to", "node": "reactor_deck"}]
    )
    assert all(o.ok for o in out) and state.node == "reactor_deck"
    assert any(e.kind == "hazard" for e in events)  # on-enter strain check fired
    assert "reactor_dread" in state.hazards_fired


def test_npc_mood_clue_from_npc_and_trigger(world):
    state = created(world)
    state, _, _ = apply_beats(
        world, state, [{"type": "move_to", "node": "hab_corridor"}, {"type": "move_to", "node": "med_bay"}]
    )
    state, _, out = apply_beats(
        world,
        state,
        [
            {"type": "npc_mood", "npc": "ilse_varga", "attitude": "friendly"},
            {"type": "npc_mood", "npc": "tender", "attitude": "friendly"},  # not here
            {"type": "reveal", "target": "medical_log"},
        ],
    )
    assert [o.ok for o in out] == [True, False, True]
    assert state.npcs["ilse_varga"].attitude == "friendly" and state.clues_found == ["medical_log"]
    assert not state.flags["pattern_seen"]
    state, _, _ = apply_beats(
        world,
        state,
        [
            {"type": "move_to", "node": "hab_corridor"},
            {"type": "move_to", "node": "comms_room"},
            {"type": "reveal", "target": "final_transmission"},
        ],
    )
    assert state.flags["pattern_seen"] is True and "pattern" in state.triggers_fired


def test_request_check_adds_roll_choice_and_ruling_is_precedent(world):
    state = created(world)
    state, _, out = apply_beats(
        world,
        state,
        [
            {"type": "request_check", "target": "stats.wits", "skill": "rigging", "reason": "Hotwire the hatch"},
            {"type": "offer_choices", "choices": ["Pry it", "Leave"]},
            {"type": "ruling", "topic": "Docking fees", "text": "Docking here is free while the station is silent."},
            {"type": "request_check", "target": "stats.luck", "reason": "x"},
        ],
    )
    assert [o.ok for o in out] == [True, True, True, False]
    wits = state.character.stats["wits"]
    assert state.choices[0].kind == "roll" and state.choices[0].label == f"Roll Wits {wits} + Rigging 0 (untrained)"
    assert state.ledger[-1].kind == "precedent" and state.ledger[-1].topic == "docking fees"


def test_failed_check_fires_hazard_and_ending_on_down(world):
    state = created(world)
    state, _, _ = apply_beats(
        world, state, [{"type": "move_to", "node": "hab_corridor"}, {"type": "move_to", "node": "comms_room"}]
    )
    state.forced_rolls = [98]
    before = state.character.resources["health"]
    state, result, events = player_check(world, state, "stats.wits")
    assert not result.success and result.forced
    assert state.character.resources["health"] == before - 3
    assert "comms_room_sparks" in state.revealed
    state.character.resources["health"] = 1
    state.hazards_fired.clear()
    state.forced_rolls = [98]
    state, _, events = player_check(world, state, "stats.wits")
    assert state.ending == "lost" and any(e.kind == "ending" for e in events)
    assert "ending_lost" in state.revealed
    _, _, out = apply_beats(world, state, [{"type": "move_to", "node": "hab_corridor"}])
    assert not out[0].ok and "ended" in out[0].reason


def test_endings_in_order_and_timer(world):
    state = created(world)
    state.clues_found = ["medical_log", "final_transmission"]
    state, _, _ = apply_beats(world, state, [{"type": "set_flag", "flag": "leave_station"}])
    assert state.ending == "escaped_with_truth"
    state = created(world)
    for _ in range(29):
        state, _ = end_turn(world, state)
    assert not state.flags["air_failing"]
    state, events = end_turn(world, state)
    assert state.flags["air_failing"] is True and state.turn == 30
    assert any(e.kind == "timer" for e in events) and "air_warning" in state.triggers_fired


def test_ledger_is_append_only_sequence(world):
    state = created(world)
    state, _, _ = apply_beats(
        world,
        state,
        [{"type": "move_to", "node": "hab_corridor"}, {"type": "reveal", "target": "hab_corridor_bedding"}],
    )
    assert [e.seq for e in state.ledger] == list(range(1, len(state.ledger) + 1))


# --- E7 dial ---


def test_dial_policy():
    crunchy = DialPreset(name="C", roll_at_risk="low", rules_clerk="unmapped_and_edge", narrator_tier="mid")
    story = DialPreset(name="S", roll_at_risk="high", rules_clerk="never", narrator_tier="top")
    assert needs_roll(crunchy, "low") and not needs_roll(crunchy, "none")
    assert not needs_roll(story, "medium") and needs_roll(story, "high")
    assert clerk_needed(crunchy, mapped=True, edge_case=True) and not clerk_needed(story, False, True)
    assert narrator_tier(story, warned=False, warn_tier="mid") == "top"
    assert narrator_tier(story, warned=True, warn_tier="mid") == "mid"
    assert resolve_dial("balanced", "crunchy", "story", {"balanced", "crunchy", "story"}) == "story"
    assert resolve_dial("balanced", "crunchy", None, {"balanced", "crunchy"}) == "crunchy"
    assert resolve_dial("balanced", None, "nope", {"balanced"}) == "balanced"


def test_check_text_shows_bonus_target_and_both_advantage_rolls(world):
    from candlelight.engine.game import player_check

    state = created(world)  # salvager: Scavenging +10
    grit = state.character.stats["grit"]
    state, result, events = player_check(world, state, "stats.grit", skill="scavenging", advantage=1)
    text = events[0].text
    assert text.startswith(f"Grit {grit} + Scavenging 10 = {grit + 10}, with advantage: rolled ")
    assert " and " in text and f"kept {result.roll}" in text and len(result.rolls) == 2
    assert result.base == grit and result.bonus == 10


# --- E10 NPC harm and apply_mechanic ---


def _to_med_bay(world):
    state = created(world)
    state, _, _ = apply_beats(
        world, state, [{"type": "move_to", "node": "hab_corridor"}, {"type": "move_to", "node": "med_bay"}]
    )
    return state


def test_npc_harm_needs_a_noticed_living_npc_and_kills_at_zero(world):
    state = _to_med_bay(world)
    _, _, out = apply_beats(world, state, [{"type": "npc_harm", "npc": "ilse_varga", "damage": "3"}])
    assert not out[0].ok and "not here" in out[0].reason  # still hidden in the tent
    state, events, out = apply_beats(
        world,
        state,
        [
            {"type": "reveal", "target": "varga_desc"},
            {"type": "npc_harm", "npc": "ilse_varga", "damage": "1d4", "lethal": False},
            {"type": "npc_harm", "npc": "ilse_varga", "damage": "banana"},
        ],
    )
    assert [o.ok for o in out] == [True, True, False]
    npc = state.npcs["ilse_varga"]
    assert npc.status == "down" and npc.alive and npc.health == 0  # no stat block: any harm drops her
    state, _, out = apply_beats(world, state, [{"type": "npc_harm", "npc": "ilse_varga", "damage": "2"}])
    assert state.npcs["ilse_varga"].status == "dead" and not state.npcs["ilse_varga"].alive
    _, _, out = apply_beats(world, state, [{"type": "npc_mood", "npc": "ilse_varga", "attitude": "friendly"}])
    assert not out[0].ok  # the dead don't change their minds
    view = player_view(world, state)
    assert [(n.id, n.status) for n in view.node.npcs] == [("stranger_1", "dead")]  # the body is still there


def test_npc_harm_uses_stat_block_health(world):
    state = created(world)
    state = state.model_copy(update={"node": "reactor_deck"})
    assert state.npcs["tender"].health == 8
    state, events, out = apply_beats(world, state, [{"type": "npc_harm", "npc": "tender", "damage": "5"}])
    assert out[0].ok and state.npcs["tender"].status == "hurt" and state.npcs["tender"].health == 3
    assert any(e.kind == "npc" and "hurt" in e.text for e in events)


def test_apply_mechanic_rolls_inputs_and_can_end_the_game(world):
    state = created(world)
    hp = state.character.resources["health"]
    state, events, out = apply_beats(
        world,
        state,
        [
            {"type": "apply_mechanic", "mechanic": "take_damage", "inputs": {"damage": "2"}},
            {"type": "apply_mechanic", "mechanic": "take_damage", "inputs": {}},
            {"type": "apply_mechanic", "mechanic": "nope", "inputs": {}},
            {"type": "apply_mechanic", "mechanic": "take_damage", "inputs": {"damage": "9999"}},
        ],
    )
    assert [o.ok for o in out] == [True, False, False, False]
    assert state.character.resources["health"] == hp - 2
    state, events, _ = apply_beats(
        world, state, [{"type": "apply_mechanic", "mechanic": "take_damage", "inputs": {"damage": "10d10"}}]
    )
    assert state.ending == "lost" and any(e.kind == "roll" for e in events)


def test_gear_list_shows_item_stats(world):
    from candlelight.engine.state import ItemStack

    state = created(world)
    state.character.items = [ItemStack(id="cutting_torch", uses=6, max_uses=6), ItemStack(id="hand_lamp", qty=2)]
    assert player_view(world, state).sheet.items == ["Cutting torch (6/6 uses, damage 1d10)", "Hand lamp x2"]


def test_creation_grants_starting_gear_from_options_steps_and_table_rows():
    """V9 (m3): grants_items on a chosen option, on the step itself, and on a rolled table row."""
    from candlelight.codex.wire import attach_table_items
    from candlelight.engine.creation import CreationAction, creation_act, start_creation

    world = make_world()
    table = world.system.tables[0]
    tables, errors = attach_table_items(
        world.system.tables, [{"table": table.id, "low": r.low, "items": ["hand_lamp"]} for r in table.rows]
    )
    assert errors == []
    step = next(s for s in world.system.creation if s.kind == "choice")
    roll_step = step.model_copy(
        update={"id": "roll_kit", "kind": "roll", "table": table.id, "options": [], "grants_items": []}
    )
    system = world.system.model_copy(update={"tables": tables, "creation": [step, roll_step]})
    world = type(world)(system, world.graph)
    state, _ = start_creation(world, new_game(world, 1, "balanced"))
    state, events = creation_act(world, state, CreationAction(action="choose", options=["salvager"]))
    assert {i.id: i.qty for i in state.character.items} == {"cutting_torch": 1, "hand_lamp": 1}
    assert any("Cutting torch" in e.text for e in events)
    state, _ = creation_act(world, state, CreationAction(action="roll"))
    assert {i.id: i.qty for i in state.character.items} == {"cutting_torch": 1, "hand_lamp": 2}


def test_table_items_for_a_missing_row_is_an_error():
    from candlelight.codex.wire import attach_table_items

    world = make_world()
    t = world.system.tables[0]
    _, errors = attach_table_items(
        world.system.tables, [{"table": t.id, "low": 999, "items": []}, {"table": "x", "low": 1, "items": []}]
    )
    assert "has no row starting at 999" in errors[0] and "unknown table 'x'" in errors[1]


def _mothership_like_world():
    """The homebrew system reshaped like the playtest's Mothership creation (2026-12-01): a class
    bonus to a resource not set yet, per-class loadout steps, a bonus-skill pick with a
    prerequisite, and loose gear."""
    from candlelight.data.system_schema import CreationOption, CreationStep, ResourceDef, SkillDef
    from candlelight.engine.world import World

    w = make_world()
    sys = w.system
    role = next(s for s in sys.creation if s.id == "choose_role")
    salvager = next(o for o in role.options if o.id == "salvager")
    bonus = salvager.model_copy(
        update={"effects": [*salvager.effects, _adjust("resources.max_wounds", "1")], "loose_items": ["Pet cat"]}
    )
    role = role.model_copy(update={"options": [bonus if o.id == "salvager" else o for o in role.options]})
    table = sys.tables[0]
    kit = [
        CreationStep(id=f"kit_{o}", name=f"Kit ({o})", kind="roll", table=table.id, when=f"choices.choose_role.{o}")
        for o in ("salvager", "rigger")
    ]
    expert = SkillDef(id="deep_salvage", name="Deep salvage", bonus=15, requires_any=["scavenging"])
    pick = CreationStep(
        id="bonus_skill",
        name="Bonus skill",
        kind="choice",
        options=[CreationOption(id="deep", name="Deep salvage", grants_skills=["deep_salvage"])],
    )
    creation = [s if s.id != "choose_role" else role for s in sys.creation] + kit + [pick]
    wounds = ResourceDef(id="max_wounds", name="Max wounds", low=2, max="5", start="2")
    system = sys.model_copy(
        update={"creation": creation, "resources": [*sys.resources, wounds], "skills": [*sys.skills, expert]}
    )
    return World(system, w.graph)


def _adjust(target: str, by: str):
    from candlelight.data.system_schema import AdjustStep

    return AdjustStep(op="adjust", target=target, by=by)


def _create(world, role: str):
    state, _ = start_creation(world, new_game(world, 3, "balanced"))
    rolled = []
    while state.creation is not None:
        step = world.system.creation[state.creation.step]
        if step.kind == "choice":
            opts = [role] if step.id == "choose_role" else [step.options[0].id]
            state, _ = creation_act(world, state, CreationAction(action="choose", options=opts))
        elif step.kind == "roll":
            rolled.append(step.id)
            state, _ = creation_act(world, state, CreationAction(action="roll"))
        else:
            state, _ = creation_act(world, state, CreationAction(action="continue"))
    return state, rolled


def test_class_steps_run_only_for_their_class_and_bonuses_land_on_unset_resources():
    from candlelight.data.system_schema import check_system_schema

    w = _mothership_like_world()
    assert check_system_schema(w.system) == []
    state, rolled = _create(w, "salvager")
    assert "kit_salvager" in rolled and "kit_rigger" not in rolled  # one loadout, not one per class
    assert state.character.resources["max_wounds"] == 3  # start 2 + class bonus 1 (was lost to the clamp)
    assert any(i.name == "Pet cat" and i.id == "loose:pet_cat" for i in state.character.items)


def test_a_skill_pick_needs_its_prerequisite():
    w = _mothership_like_world()
    with pytest.raises(CreationError, match="needs one of: Scavenging"):
        _create(w, "rigger")  # riggers learn Rigging, not Scavenging


def test_a_step_condition_naming_an_unknown_choice_is_invalid():
    from candlelight.data.system_schema import check_system_schema

    w = _mothership_like_world()
    bad = [
        s.model_copy(update={"when": "choices.choose_role.pilot"}) if s.id == "kit_rigger" else s
        for s in w.system.creation
    ]
    errors = check_system_schema(w.system.model_copy(update={"creation": bad}))
    assert any("choices.choose_role.pilot" in e for e in errors)
