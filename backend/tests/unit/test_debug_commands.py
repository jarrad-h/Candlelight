"""D2 debug commands (shared by console, panel and tests); D7 reload; D8 backend."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from candlelight.data.loader import DataStore
from candlelight.debug.commands import COMMANDS, DebugCommandError, DebugContext, run_command
from candlelight.store.cost_log import CostLog, CostRow


@pytest.fixture
def dctx(good_tree: Path, tmp_path: Path) -> DebugContext:
    store = DataStore(good_tree / "data", good_tree / "mods", good_tree / "prompts", good_tree)
    return DebugContext(store, CostLog(tmp_path / "cost.db"), tmp_path / "library")


def test_help_lists_every_command(dctx):
    out = run_command(dctx, "help")
    assert all(name in out for name in COMMANDS)


def test_tier_follows_reload(dctx, good_tree):
    assert run_command(dctx, "tier", "test_agent") == "test_agent -> tier small -> anthropic model-small-a (batch)"
    f = good_tree / "data" / "agents" / "test_agent.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "tier": "mid"}))
    assert run_command(dctx, "reload").startswith("Reloaded")
    assert "model-mid-a" in run_command(dctx, "tier", "test_agent")


def test_failed_reload_reports_and_keeps_data(dctx, good_tree):
    (good_tree / "data" / "tiers" / "small.json").write_text("{broken")
    out = run_command(dctx, "reload")
    assert out.startswith("Reload failed; old data kept") and "invalid JSON" in out
    assert "model-small-a" in run_command(dctx, "tier", "test_agent")


def test_cost_and_status(dctx):
    dctx.cost_log.write(CostRow("s", None, "test_agent", "small", "m", "fake", True, 100, 10, 50, 0, 0.0, False, 0.01))
    out = run_command(dctx, "cost", "s")
    assert out.startswith("1 calls, US$0.0100") and "test_agent" in out
    assert "No Codex runs yet" in run_command(dctx, "codex-status", "nothing")


def test_backend_and_errors(dctx):
    assert run_command(dctx, "backend").startswith("fake")
    with pytest.raises(DebugCommandError, match="unknown command"):
        run_command(dctx, "nope")
    with pytest.raises(DebugCommandError, match="usage: tier <agent_id>"):
        run_command(dctx, "tier")
    with pytest.raises(DebugCommandError, match="unknown agent"):
        run_command(dctx, "tier", "ghost")


def test_session_debug_commands(tmp_path):
    import asyncio

    from candlelight.debug.commands import run_command_async
    from candlelight.harness.turn import PlayerInput
    from harness_helpers import make_harness
    from test_harness import create_character

    h = make_harness(tmp_path)
    ctx = DebugContext(h.data, h.client.cost_log, tmp_path / "library", h)

    def cmd(*args):
        return asyncio.run(run_command_async(ctx, *args))

    gs = h.new_session("derelict_station", seed=4)
    assert gs.id in cmd("sessions")
    create_character(h, gs)
    cmd("save", gs.id, "made")
    assert cmd("force-roll", gs.id, "05", "97") == "Next rolls: [5, 97]"
    assert cmd("seed", gs.id, "123") == "Seed set to 123."
    asyncio.run(h.take_turn(gs, PlayerInput(kind="start")))
    assert '"location"' in cmd("packet", gs.id) and "[tier mid]" in cmd("prompt", gs.id)
    assert "offer_choices" in cmd("beats", gs.id) and "## narrator" in cmd("agent-output", gs.id)
    assert "Now at reactor_deck" in cmd("jump", gs.id, "reactor_deck")
    assert h.get(gs.id).state.node == "reactor_deck"  # persisted and picked up
    assert "bulkhead_open = True" in cmd("flag", gs.id, "bulkhead_open")
    assert "= False" in cmd("flag", gs.id, "bulkhead_open", "clear")
    with pytest.raises(DebugCommandError, match="unknown flag"):
        cmd("flag", gs.id, "nope")
    assert "gm_overview" in cmd("gm-view", gs.id) and "Entered" in cmd("ledger", gs.id)
    assert "made" in cmd("saves", gs.id)
    assert cmd("load", gs.id, "made").startswith("Loaded 'made'")
    assert cmd("replay", gs.id, "made").startswith("Replayed")  # identical replays: test_harness
