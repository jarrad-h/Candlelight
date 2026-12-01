"""N6 (m3): stranded clues are found by the engine and moved by a validated relocate_clue beat."""

from __future__ import annotations

import json
import json as _json

from candlelight.data.module_graph import ModuleGraph
from candlelight.data.system_schema import SystemSchema
from candlelight.engine.beats import apply_beats
from candlelight.engine.game import clue_available, stranded_clues
from candlelight.engine.view import player_events
from candlelight.engine.world import World
from candlelight.harness.packet import scene_packet
from conftest import REPO
from engine_helpers import created

GRAPH = REPO / "backend/tests/fixtures/codex/lantern_wreck_graph.json"


def world() -> World:
    system = SystemSchema.model_validate(
        json.loads((REPO / "data/scenarios/derelict_station.json").read_text())["system"]
    )
    return World(system, ModuleGraph.model_validate_json(GRAPH.read_text()))


def kill_oda(state):
    state.npcs["oda_renn"].alive = False
    state.npcs["oda_renn"].status = "dead"
    return state


def beat(**kw):
    return {"type": "relocate_clue", "node": "", "npc": "", "reason": "her log survives her", **kw}


def test_a_dead_holders_clue_is_stranded_and_can_be_moved_to_a_place():
    w = world()
    state = kill_oda(created(w))
    assert stranded_clues(w, state) == ["oda_confession"]
    state, events, out = apply_beats(w, state, [beat(clue="oda_confession", node="airlock")])
    assert out[0].ok, out
    assert stranded_clues(w, state) == []
    assert state.node == "airlock" and clue_available(w, state, "oda_confession")
    (entry,) = [e for e in state.ledger if e.kind == "relocation"]
    assert "oda_confession" in entry.refs and "Airlock" in entry.text
    assert player_events(events) == []  # the player never hears that a clue moved


def test_relocated_clue_can_be_revealed_at_its_new_place_only():
    w = world()
    state = kill_oda(created(w))
    state, _, _ = apply_beats(w, state, [beat(clue="oda_confession", node="airlock")])
    state, _, out = apply_beats(w, state, [{"type": "reveal", "target": "oda_confession"}])
    assert out[0].ok and "oda_confession" in state.clues_found


def test_invalid_relocations_are_rejected():
    w = world()
    state = kill_oda(created(w))
    cases = {
        "unknown clue": beat(clue="nope", node="airlock"),
        "exactly one": beat(clue="oda_confession", node="airlock", npc="loader_drone"),
        "unknown node": beat(clue="oda_confession", node="nowhere"),
        "is dead": beat(clue="oda_confession", npc="oda_renn"),
        "say why": beat(clue="oda_confession", node="bridge", reason=" "),
        "already there": beat(clue="manifest_mismatch", node="cargo_hold"),
    }
    for why, b in cases.items():
        _, _, out = apply_beats(w, state, [b])
        assert not out[0].ok and why in out[0].reason, (why, out[0].reason)
    state.clues_found.append("burn_marks")
    _, _, out = apply_beats(w, state, [beat(clue="burn_marks", node="airlock")])
    assert "already found" in out[0].reason


def test_packet_lists_stranded_clues_with_the_modules_hint():
    w = world()
    state = kill_oda(created(w))
    (c,) = packet(w, state)["stranded_clues"]
    assert c["id"] == "oda_confession" and c["points_to"].startswith("The captain")
    assert c["relocate_hint"] == ""  # the compiler gave none for this clue; the field is still there
    state.clues_found.append("oda_confession")
    assert packet(w, state)["stranded_clues"] == []


def packet(w, state) -> dict:
    p = scene_packet(
        w,
        state,
        player_input="look around",
        intent=None,
        mechanics=[],
        recent=[],
        dial_weight="balanced",
        budget_tokens=100000,
        chars_per_token=4.0,
        max_ledger=30,
    )
    return _json.loads(p.text)


def cut_off_bridge() -> World:
    """The Lantern Wreck with the ladder to the bridge made gm_only: the bridge can't be reached."""
    w = world()
    g = w.graph.model_dump()
    for n in g["nodes"]:
        for x in n["exits"]:
            if x["to"] == "bridge":
                x["visibility"] = "gm_only"
    return World(w.system, ModuleGraph.model_validate(g))


def test_a_clue_at_a_place_that_cant_be_reached_is_stranded_and_cant_be_moved_there():
    w = cut_off_bridge()
    state = created(w)
    assert "captains_log" in stranded_clues(w, state)
    _, _, out = apply_beats(w, state, [beat(clue="manifest_mismatch", node="bridge")])
    assert not out[0].ok and "can't be reached" in out[0].reason
    _, _, out = apply_beats(w, state, [beat(clue="captains_log", node="cargo_hold")])
    assert out[0].ok


def test_clues_left_behind_are_listed_as_missed_for_the_narrator():
    from candlelight.engine.game import enter_node, missed_clues

    w = world()
    state = created(w)
    state, _ = enter_node(w, state, "cargo_hold")
    assert missed_clues(w, state) == []  # still here: not missed
    state, _ = enter_node(w, state, "airlock")
    assert missed_clues(w, state) == ["manifest_mismatch"]
    (m,) = packet(w, state)["missed_clues"]
    assert m["at"] == "Cargo hold" and m["relocate_hint"].startswith("Oda keeps")


def test_narrator_system_prompt_carries_the_gm_craft_skill():
    from candlelight.data.loader import load_repo_definitions
    from candlelight.llm.client import make_client

    defs = load_repo_definitions()
    client = make_client(lambda: defs, REPO, REPO / "library", REPO / "var" / "unused.db", backend="fake")
    text = client.system_text("narrator", "PREFIX")
    assert "# Game-mastering craft" in text and "Things don't teleport" in text
    assert text.index("Game-mastering craft") < text.index("PREFIX")  # stable part first (H10)
