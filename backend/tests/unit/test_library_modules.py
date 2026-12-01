"""m3: compiled modules in library/compiled/ are playable next to data/scenarios/ (C14: no code
names a module). Uses the Lantern Wreck test graph and the homebrew system as 'compiled' files."""

from __future__ import annotations

import asyncio
import json
import shutil

import pytest
from candlelight.harness.turn import HarnessError, PlayerInput
from conftest import REPO
from harness_helpers import make_harness
from test_harness import create_character, text

GRAPH = REPO / "backend/tests/fixtures/codex/lantern_wreck_graph.json"


def install(tmp_path, graph_text: str | None = None) -> None:
    compiled = tmp_path / "library/compiled"
    (compiled / "lantern_wreck").mkdir(parents=True)
    (compiled / "salvage_rules").mkdir(parents=True)
    system = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())["system"]
    (compiled / "salvage_rules/system_schema.json").write_text(json.dumps(system))
    (compiled / "lantern_wreck/module_graph.json").write_text(graph_text or GRAPH.read_text())
    # The split cache the Codex leaves behind: page text for C13 re-verification.
    pages = json.loads((REPO / "backend/tests/fixtures/codex/lantern_wreck_books.json").read_text())[
        "lantern_wreck_book"
    ]
    (compiled / "lantern_wreck/pages").mkdir()
    (compiled / "lantern_wreck/pages/lantern_wreck_book.json").write_text(
        json.dumps({"file_hash": "x", "pages": [{"page": i + 1, "text": t} for i, t in enumerate(pages)]})
    )


def run(coro):
    return asyncio.run(coro)


def test_compiled_module_is_listed_and_plays_to_an_ending(tmp_path):
    install(tmp_path)
    h = make_harness(tmp_path)
    assert {"derelict_station", "lantern_wreck"} <= set(h.scenarios())
    gs = h.new_session("lantern_wreck", seed=5)
    assert gs.world.system.id == "salvage_rules"
    create_character(h, gs)
    script = [
        "",
        "go to the cargo hold",
        "search the crates",
        "go up the ladder to the bridge",
        "search the console",
        "search the log terminal",
        "go down the ladder to the cargo hold",
        "go back to the airlock",
        "undock, we have left wreck behind",
    ]
    for line in script:
        r = run(h.take_turn(gs, PlayerInput(kind="start") if not line else text(line)))
        run(h.post_turn(gs, r))
    assert gs.state.ending == "proof", (gs.state.node, gs.state.clues_found, gs.state.flags)


def test_invalid_compiled_module_is_not_offered_and_says_why(tmp_path):
    graph = json.loads(GRAPH.read_text())
    graph["start_node"] = "nowhere"
    install(tmp_path, json.dumps(graph))
    h = make_harness(tmp_path)
    assert "lantern_wreck" not in h.scenarios()
    with pytest.raises(HarnessError, match="can't be played: .*start_node"):
        h.new_session("lantern_wreck")


def test_module_without_its_compiled_system_is_not_offered(tmp_path):
    install(tmp_path)
    shutil.rmtree(tmp_path / "library/compiled/salvage_rules")
    h = make_harness(tmp_path)
    assert "lantern_wreck" not in h.scenarios()
    with pytest.raises(HarnessError, match="not compiled on this machine"):
        h.new_session("lantern_wreck")


def test_first_harm_re_verifies_the_npc_once_and_fixes_the_session(tmp_path):
    """C13: attacking the drone re-reads its stat block (fake: health 12, compiled 8); the session's
    health shifts by +4, the finding is listed for a correction, and the check runs once."""
    from candlelight.harness.turn import replay

    install(tmp_path)
    h = make_harness(tmp_path)
    gs = h.new_session("lantern_wreck", seed=3)
    create_character(h, gs)
    h.save(gs, "start")
    for line in ["", "go to the cargo hold", "attack the drone"]:
        r = run(h.take_turn(gs, PlayerInput(kind="start") if not line else text(line)))
        run(h.post_turn(gs, r))
    assert gs.state.verified_npcs == ["loader_drone"]
    verifier_calls = [c for c in h.client.cost_log.rows() if c["agent"] == "stat_verifier"]
    assert len(verifier_calls) == 1
    drone = gs.state.npcs["loader_drone"]
    harmed = [e for e in gs.state.ledger if "loader_drone" in e.refs and "harm" in e.text]
    assert harmed and any("health is 12 by the book" in e.text for e in gs.state.ledger)
    assert drone.status == "dead" or (drone.health or 0) > 0  # the arithmetic: test_engine_core
    flags = json.loads((tmp_path / "library/compiled/lantern_wreck/play_flags.json").read_text())
    assert flags[0]["record"] == "loader_drone" and "applied to the session" in flags[0]["message"]
    assert (tmp_path / "library/compiled/lantern_wreck/verify/loader_drone.json").is_file()

    run(h.post_turn(gs, run(h.take_turn(gs, text("attack the drone again")))))
    assert len([c for c in h.client.cost_log.rows() if c["agent"] == "stat_verifier"]) == 1
    # Replay uses the verdicts in the turn log: it neither needs nor writes the library's verify cache.
    shutil.rmtree(tmp_path / "library/compiled/lantern_wreck/verify")
    (tmp_path / "library/compiled/lantern_wreck/play_flags.json").unlink()
    report = run(replay(h, gs.id, "start"))
    assert report.identical, report
    assert not (tmp_path / "library/compiled/lantern_wreck/verify").exists()
    assert not (tmp_path / "library/compiled/lantern_wreck/play_flags.json").exists()


def test_hand_written_scenarios_are_never_re_verified(tmp_path):
    h = make_harness(tmp_path)
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    for line in ["", "attack"]:
        run(h.post_turn(gs, run(h.take_turn(gs, PlayerInput(kind="start") if not line else text(line)))))
    assert not [c for c in h.client.cost_log.rows() if c["agent"] == "stat_verifier"]


def test_re_verify_intents_come_from_data(tmp_path):
    """C13: which intents count as an attack is data (game.verify_on_intents), not code."""
    install(tmp_path)
    h = make_harness(tmp_path, copy_repo=True)
    game = tmp_path / "repo/data/game.json"
    data = json.loads(game.read_text())
    data["verify_on_intents"] = ["shoot"]
    game.write_text(json.dumps(data))
    h.data.reload()
    gs = h.new_session("lantern_wreck", seed=3)
    create_character(h, gs)
    for line in ["", "go to the cargo hold", "attack the drone"]:
        r = run(h.take_turn(gs, PlayerInput(kind="start") if not line else text(line)))
    assert r.attacked == []  # "attack" is no longer a verify intent
