"""H3-H8, H10, N1-N5, N9, K2, S2: the turn pipeline end to end with the fake backend."""

from __future__ import annotations

import asyncio
import json

import pytest
from candlelight.engine.creation import CreationAction
from candlelight.harness.turn import HarnessError, PlayerInput, replay
from candlelight.llm.types import Usage
from candlelight.store.cost_log import CostRow
from harness_helpers import act, make_harness


def run(coro):
    return asyncio.run(coro)


def create_character(h, gs):
    h.create(gs, CreationAction(action="name", name="Rook"))
    while gs.state.creation is not None:
        step = gs.world.system.creation[gs.state.creation.step]
        if step.kind == "choice":
            h.create(gs, CreationAction(action="choose", options=[step.options[0].id]))
        else:
            h.create(gs, CreationAction(action="roll" if step.kind == "roll" else "continue"))


def text(t: str) -> PlayerInput:
    return PlayerInput(kind="text", text=t)


@pytest.fixture
def h(tmp_path):
    return make_harness(tmp_path)


def test_turn_needs_a_character_first(h):
    gs = h.new_session("derelict_station", seed=3)
    with pytest.raises(HarnessError, match="character"):
        run(h.take_turn(gs, text("look around")))


def test_streamed_turn_with_beats_and_events(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    sent: list[tuple[str, dict]] = []

    async def emit(kind, data):
        sent.append((kind, data))

    r = run(h.take_turn(gs, PlayerInput(kind="start"), emit))
    assert r.view.node.id == "docking_ring" and r.view.choices
    narration = "".join(d["text"] for k, d in sent if k == "narration")
    assert narration.strip() == r.narration and sum(k == "narration" for k, _ in sent) >= 2  # N1: chunks
    assert [k for k, _ in sent][-2:] == ["state", "done"]

    r = run(h.take_turn(gs, text("Go through the inner hatch to the habitation corridor")))
    assert gs.state.node == "hab_corridor" and not r.audit
    agents = [c.agent for c in gs.last.agents]
    assert agents == ["intent_parser", "narrator", "continuity_checker"]  # criterion 2: two Small + one Mid
    assert '"location"' in gs.last.packet and "Rules: Salvage Rules" in gs.last.prompt


def test_choice_skips_intent_parser(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    go = next(c for c in gs.state.choices if "habitation" in c.label.lower())
    run(h.take_turn(gs, PlayerInput(kind="choice", choice=go.id)))
    assert gs.state.node == "hab_corridor"
    assert [c.agent for c in gs.last.agents] == ["narrator", "continuity_checker"]


def test_mapped_risky_action_waits_for_the_roll_button(h):
    """H12: the action stops after the Intent Parser (no Narrator call, no time passes); Roll
    rolls and narrates in one Narrator call."""
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("go to the habitation corridor")))
    turn = gs.state.turn
    gs.state.forced_rolls = [5]
    r = run(h.take_turn(gs, text("force the bulkhead open")))
    assert r.narration == "" and not [e for e in r.events if e.kind == "check"]
    assert [c.agent for c in gs.last.agents] == ["intent_parser"]
    assert gs.state.turn == turn and gs.state.choices[0].kind == "roll"
    assert r.view.pending_check and r.view.pending_check.reason == "force the bulkhead open"
    assert h.store.turns(gs.id)[-1]["kind"] == "pending"
    r = run(h.take_turn(gs, PlayerInput(kind="choice", choice="roll")))
    checks = [e for e in r.events if e.kind == "check"]
    assert checks and checks[0].data["forced"] and checks[0].data["success"]
    assert [c.agent for c in gs.last.agents] == ["narrator", "continuity_checker"] and gs.state.turn == turn + 1
    assert gs.state.flags["bulkhead_open"] is True  # fake Narrator sets it on success: it saw the action
    flag_text = next(f.description for f in gs.world.graph.flags if f.id == "bulkhead_open")
    assert flag_text not in h.store.turns(gs.id)[-1]["output"]["narration"]
    gs.state.forced_rolls = [97]
    r = run(act(h, gs, "force the medical bay door"))
    assert any(e.kind == "check" and not e.data["success"] for e in r.events)


def test_backing_out_of_a_roll_unless_committed(h):
    """H12: typing another action cancels an uncommitted roll (the Narrator hears the hesitation);
    a committed roll must be made."""
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("go to the habitation corridor")))
    run(h.take_turn(gs, text("force the bulkhead open")))
    assert gs.state.pending_check is not None
    run(h.take_turn(gs, text("look around")))
    assert gs.state.pending_check is None or gs.state.pending_check.source != "action"
    assert '"hesitated_over_roll":"' in gs.last.packet and "force the bulkhead open" in gs.last.packet
    run(h.take_turn(gs, text("force the bulkhead open")))
    gs.state.pending_check = gs.state.pending_check.model_copy(update={"committed": True})
    with pytest.raises(HarnessError, match="committed"):
        run(h.take_turn(gs, text("run away")))
    r = run(h.take_turn(gs, text("Would running away get me hurt?")))  # asking isn't backing out
    assert r.meta and gs.state.pending_check is not None and gs.state.pending_check.committed
    assert r.view.pending_check.committed
    r = run(h.take_turn(gs, PlayerInput(kind="roll")))
    assert any(e.kind == "check" for e in r.events)


def test_play_to_an_ending_and_replay_is_identical(h):
    gs = h.new_session("derelict_station", seed=21)
    create_character(h, gs)
    h.save(gs, "start")
    script = [
        "",
        "search the docking ring",
        "go to the habitation corridor",
        "go to the medical bay",
        "talk to the doctor",
        "look around",
        "go back to the corridor",
        "climb the comms room stairs",
        "read the console logs",
        "go back down the stairs",
        "go back to the docking ring",
        "leave station now",
    ]
    for line in script:
        r = run(h.take_turn(gs, PlayerInput(kind="start") if not line else text(line)))
        run(h.post_turn(gs, r))
    assert gs.state.ending == "escaped_with_truth", (gs.state.node, gs.state.clues_found)
    assert r.view.ending is not None and r.view.ending.text
    with pytest.raises(HarnessError, match="ended"):
        run(h.take_turn(gs, text("look around")))
    report = run(replay(h, gs.id, "start"))
    assert report.identical and report.turns == len(script), report


def test_clarifying_question_skips_narrator(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    turn = gs.state.turn
    r = run(h.take_turn(gs, text("...")))
    assert r.narration == "What do you want to do?" and gs.state.turn == turn
    assert [(c.agent, c.tier) for c in gs.last.agents] == [("intent_parser", "small")]  # no step-up (2026-11-30)


def test_escalation_on_low_confidence_is_logged(tmp_path):
    h = make_harness(tmp_path, copy_repo=True)
    # The shipped agents don't step up (Jarrad 2026-11-30); the mechanism is tested with a mod.
    mod = tmp_path / "repo/mods/agents/intent_parser.json"
    mod.parent.mkdir(parents=True, exist_ok=True)
    agent = json.loads((tmp_path / "repo/data/agents/intent_parser.json").read_text())
    mod.write_text(json.dumps({**agent, "escalation": {"to_tier": "mid", "min_confidence": 0.5}}))
    assert h.data.reload() == []
    fakes = tmp_path / "repo/backend/tests/fixtures/fake_responses/intent_parser.json"
    fakes.write_text(
        json.dumps(
            {
                "rules": [
                    {
                        "match": [],
                        "response": {  # a rule outranks the code fake
                            "action": "look",
                            "targets": [],
                            "approach": "",
                            "risk": "none",
                            "edge_case": False,
                            "confidence": 0.45,
                            "meta": False,
                            "committed": False,
                            "clarify": "",
                        },
                    }
                ]
            }
        )
    )
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("look around")))
    rows = [r for r in h.client.cost_log.rows(gs.id) if r["agent"] == "intent_parser"]
    assert [(r["tier"], r["escalated"]) for r in rows] == [("small", 0), ("mid", 1)]


def test_spend_cap_stops_live_calls(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    h.client.backend.name = "live"  # pretend: the cap only counts live spend (the fake still answers)
    h.client.cost_log.write(
        CostRow(
            session=gs.id,
            turn=1,
            agent="narrator",
            tier="mid",
            model="m",
            backend="live",
            batch=False,
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            latency_s=0,
            escalated=False,
            cost_usd=5.01,
        )
    )
    with pytest.raises(HarnessError, match="spend cap reached"):
        run(h.take_turn(gs, PlayerInput(kind="start")))
    assert Usage() == Usage()


def test_story_dial_steps_narrator_up_then_down_after_warning(h):
    gs = h.new_session("derelict_station", seed=3, dial="story")
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    assert gs.last.tier == "top"
    h.client.backend.name = "live"
    h.client.cost_log.write(
        CostRow(
            session=gs.id,
            turn=1,
            agent="narrator",
            tier="top",
            model="m",
            backend="live",
            batch=False,
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            latency_s=0,
            escalated=False,
            cost_usd=3.60,
        )
    )
    run(h.take_turn(gs, text("look around")))
    assert gs.last.tier == "mid"


def test_creation_flavour_and_resume_from_auto_save(h, tmp_path):
    gs = h.new_session("derelict_station", seed=3)
    assert run(h.creation_flavour(gs)).startswith("[fake]")
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("go to the habitation corridor")))
    h.open.clear()
    again = h.get(gs.id)  # S3: resume from the latest auto save
    assert again.state == gs.state and again.state.node == "hab_corridor"


def test_load_abandons_the_later_line_and_replay_follows_the_active_one(h):
    gs = h.new_session("derelict_station", seed=8)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    h.save(gs, "dock")
    run(h.take_turn(gs, text("go to the habitation corridor")))
    run(h.take_turn(gs, text("go to the medical bay")))
    gs = h.load(gs.id, "dock")
    assert gs.state.node == "docking_ring"
    recent = h._recent(gs.id, 10)
    assert not any("medical" in r["player"] or "corridor" in r["player"] for r in recent)
    run(h.take_turn(gs, text("search the docking ring")))
    h.save(gs, "searched")
    run(h.take_turn(gs, text("go to the habitation corridor")))
    report = run(replay(h, gs.id, "dock"))
    assert report.identical and report.turns == 2, report
    assert run(replay(h, gs.id, "searched")).identical


def test_replay_reapplies_debug_edits_and_skips_failed_turns(h):
    from candlelight.debug.commands import DebugContext, run_command

    gs = h.new_session("derelict_station", seed=9)
    create_character(h, gs)
    h.save(gs, "made")
    run(h.take_turn(gs, PlayerInput(kind="start")))
    ctx = DebugContext(h.data, h.client.cost_log, h.library, h)
    run_command(ctx, "force-roll", gs.id, "97")
    run_command(ctx, "jump", gs.id, "hab_corridor")
    real_stream = h.client.stream

    async def broken(*a, **k):
        raise RuntimeError("stream dropped")

    run(h.take_turn(gs, text("force the bulkhead open")))  # H12: stops for the Roll button
    h.client.stream = broken  # the roll is made, then the Narrator call fails
    with pytest.raises(RuntimeError):
        run(h.take_turn(gs, PlayerInput(kind="roll")))
    h.client.stream = real_stream
    gs = h.get(gs.id)
    run(h.take_turn(gs, PlayerInput(kind="roll")))
    report = run(replay(h, gs.id, "made"))
    assert report.identical, report
    with pytest.raises(HarnessError, match="named save"):
        run(replay(h, gs.id, "auto"))


def test_intent_scene_hides_undiscovered_exits(h):
    from candlelight.data.module_graph import ModuleGraph
    from candlelight.engine.world import World
    from candlelight.harness.packet import intent_packet

    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    raw = gs.world.graph.model_dump()
    raw["nodes"][0]["exits"].append({"to": "reactor_deck", "name": "Crawlspace", "visibility": "discoverable"})
    world = World(gs.world.system, ModuleGraph.model_validate(raw))
    scene = json.loads(intent_packet(world, gs.state, "crawl"))["scene"]
    assert [x["to"] for x in scene["exits"]] == ["hab_corridor"]


def test_choices_after_a_move_fit_the_new_place(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("go to the habitation corridor")))
    run(h.take_turn(gs, text("go to the medical bay")))
    labels = [c.label for c in gs.state.choices]
    assert gs.state.node == "med_bay" and labels == ["Search the area", "Go to Back to the corridor"], labels


def test_out_of_game_question_changes_nothing(h):
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    before = gs.state.model_copy(deep=True)
    r = run(h.take_turn(gs, text("Would using my crowbar give me advantage?")))
    assert r.meta and r.narration.startswith("GM:")
    assert gs.state.turn == before.turn and gs.state.choices == before.choices and gs.state.node == before.node
    assert [b.ok for b in r.beats] == [False] and "out-of-game" in r.beats[0].reason
    assert run(h.post_turn(gs, r)) == 0  # no Scribe for a question
    assert h._recent(gs.id, 1)[0]["player"].startswith("Would using")
    report_save = h.save(gs, "after_question")
    run(h.take_turn(gs, text("go to the habitation corridor")))
    assert run(replay(h, gs.id, "after_question")).identical and report_save is None


def test_turns_cost_clock_time_but_questions_and_roll_stops_do_not(h):
    """E11: the opening takes no time; a move costs move minutes; an out-of-game question and a
    stop for the Roll button take none."""
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    assert gs.state.clock == 0
    run(h.take_turn(gs, text("go to the habitation corridor")))
    assert gs.state.clock == h.defs.time_costs.kinds["move"].minutes
    before = gs.state.clock
    run(h.take_turn(gs, text("Would forcing the bulkhead hurt me?")))
    run(h.take_turn(gs, text("force the bulkhead open")))
    assert gs.state.clock == before and gs.state.pending_check is not None


def test_continuity_checker_adds_what_the_prose_showed(h):
    """H13: the prose hands over an item with no gain_item; the checker adds it in the same turn,
    validated by the engine; the turn is marked for the Auditor."""
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    r = run(h.take_turn(gs, text("accept the spare battery")))
    assert any(i.id == "loose:spare_battery" for i in gs.state.character.items)
    added = [b for b in r.beats if b.source == "checker"]
    assert added and added[0].ok and added[0].beat["type"] == "gain_item" and r.audit
    assert [c.agent for c in gs.last.agents] == ["intent_parser", "narrator", "continuity_checker"]
    r = run(h.take_turn(gs, text("Would the battery fit my torch?")))  # H11: no check on GM answers
    assert "continuity_checker" not in [c.agent for c in gs.last.agents]


def test_continuity_check_can_be_switched_off(tmp_path):
    h = make_harness(tmp_path, copy_repo=True)
    mod = tmp_path / "repo/mods/game.json"
    mod.parent.mkdir(parents=True, exist_ok=True)
    mod.write_text(json.dumps({"continuity_check": False}))
    assert h.data.reload() == []
    gs = h.new_session("derelict_station", seed=3)
    create_character(h, gs)
    run(h.take_turn(gs, PlayerInput(kind="start")))
    run(h.take_turn(gs, text("accept the spare battery")))
    assert "continuity_checker" not in [c.agent for c in gs.last.agents]
    assert not any(i.id == "loose:spare_battery" for i in gs.state.character.items)
