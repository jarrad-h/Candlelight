"""E9 / success criterion 4: no gm_only content, unknown node or unrevealed discoverable fact
reaches the player view. Walks every fact in the homebrew module through a scripted playthrough."""

from __future__ import annotations

from candlelight.engine.beats import apply_beats
from candlelight.engine.view import player_view
from engine_helpers import created, make_world


def _hidden_texts(world, state) -> dict[str, str]:
    """Every text that must not be visible right now."""
    hidden = {}
    for fid, fact in world.facts.items():
        if fact.visibility == "gm_only" or (fact.visibility == "discoverable" and fid not in state.revealed):
            hidden[fid] = fact.text
    for n in world.graph.nodes:
        if state.knowledge.get(n.id, "unknown") == "unknown":
            hidden[f"node:{n.id}"] = n.name
        if n.gm_notes:
            hidden[f"notes:{n.id}"] = n.gm_notes
        for t in n.timers:
            hidden[f"timer:{t.id}"] = t.name
    hidden["gm_overview"] = world.graph.gm_overview
    for c in world.graph.conclusions:
        hidden[f"conclusion:{c.id}"] = c.text
    for f in world.graph.flags:
        hidden[f"flag:{f.id}"] = f.description
    for npc in world.graph.npcs:  # E12: a name only once introduced; E13: tasks never
        if state.npcs[npc.id].known != "introduced":
            hidden[f"npc-name:{npc.id}"] = npc.name
            hidden[f"npc-id:{npc.id}"] = f'"{npc.id}"'
        if state.npcs[npc.id].task:
            hidden[f"npc-task:{npc.id}"] = state.npcs[npc.id].task
    return hidden


def _assert_clean(world, state, events=()):
    import json

    from candlelight.engine.view import player_events

    blob = player_view(world, state).model_dump_json() + json.dumps(player_events(list(events)))
    for key, text in _hidden_texts(world, state).items():
        assert text not in blob, f"{key} leaked into the player view"
    for secret_field in (
        "rng_state", "ledger", "flags", "hazards_fired", "triggers_fired", "gm_notes", "motive", "attitude", "task"
    ):  # fmt: skip
        assert f'"{secret_field}"' not in blob


def test_player_view_never_leaks_through_a_playthrough():
    world = make_world()
    state = created(world)
    _assert_clean(world, state)
    script = [
        [{"type": "reveal", "target": "docking_ring_scratches"}],
        [{"type": "move_to", "node": "hab_corridor"}],
        [{"type": "move_to", "node": "med_bay"}, {"type": "reveal", "target": "med_bay_tent"}],
        [{"type": "npc_mood", "npc": "ilse_varga", "attitude": "neutral"}, {"type": "reveal", "target": "medical_log"}],
        [{"type": "reveal", "target": "varga_desc"}],
        [{"type": "npc_move", "npc": "ilse_varga", "to": "follow", "task": "Watching the character for a cure"}],
        [{"type": "introduce_npc", "npc": "ilse_varga"}],
        [{"type": "reveal", "target": "varga_secret"}],
        [{"type": "move_to", "node": "hab_corridor"}, {"type": "set_flag", "flag": "bulkhead_open"}],
        [{"type": "move_to", "node": "reactor_deck"}, {"type": "npc_harm", "npc": "tender", "damage": "1"}],
        [{"type": "reveal", "target": "cracked_canister"}],
        [
            {"type": "move_to", "node": "hab_corridor"},
            {"type": "move_to", "node": "docking_ring"},
            {"type": "set_flag", "flag": "leave_station"},
        ],
    ]
    for beats in script:
        state, events, outcomes = apply_beats(world, state, beats)
        assert all(o.ok for o in outcomes), outcomes
        _assert_clean(world, state, events)
    view = player_view(world, state)
    assert view.ending is not None and view.ending.id == "escaped_with_truth" and view.ending.text


def test_unknown_nodes_absent_from_map_and_rumoured_shows_name_only():
    world = make_world()
    state = created(world)
    names = {m.id: m.knowledge for m in player_view(world, state).map}
    assert "reactor_deck" not in names and names["docking_ring"] == "visited"
    assert names["hab_corridor"] == "known"


def test_rejected_reveal_of_gm_only_stays_hidden():
    world = make_world()
    state = created(world)
    state, _, _ = apply_beats(
        world,
        state,
        [
            {"type": "move_to", "node": "hab_corridor"},
            {"type": "move_to", "node": "med_bay"},
            {"type": "reveal", "target": "varga_motive"},
        ],
    )
    assert "varga_motive" not in state.revealed
    _assert_clean(world, state)


def test_hiding_npc_is_absent_until_revealed():
    import json

    from candlelight.harness.packet import intent_packet

    world = make_world()
    state = created(world)
    state, _, _ = apply_beats(
        world, state, [{"type": "move_to", "node": "hab_corridor"}, {"type": "move_to", "node": "med_bay"}]
    )
    assert player_view(world, state).node.npcs == []
    assert "Ilse" not in player_view(world, state).model_dump_json()
    assert json.loads(intent_packet(world, state, "hello"))["scene"]["npcs_here"] == []
    state, _, out = apply_beats(world, state, [{"type": "reveal", "target": "varga_desc"}])
    assert out[0].ok and [n.id for n in player_view(world, state).node.npcs] == [
        "stranger_1"
    ]  # E12: not introduced yet
    _assert_clean(world, state)
