"""E11: the in-game clock. Turns cost minutes by action kind (pass_time within bounds); minute
timers roll dice or jitter (unless exact), repeat timers count up, adjust_timer is bounded."""

from __future__ import annotations

from candlelight.data.models import TimeCosts
from candlelight.data.module_graph import ModuleGraph
from candlelight.engine.beats import apply_beats
from candlelight.engine.game import clock_text, end_turn, timer_due_in
from candlelight.engine.world import World
from engine_helpers import created, make_world


def world_with(timers: list[dict], clock_start: int | None = None, **costs) -> World:
    w = make_world()
    raw = w.graph.model_dump()
    for n in raw["nodes"]:
        n["timers"] = []
    raw["nodes"][0]["timers"] = timers
    raw["flags"] += [
        {
            "id": t["sets_flag"],
            "description": "test",
            "narrator_sets": False,
            "initial": 0 if t.get("repeat") else False,
        }
        for t in timers
    ]
    raw["clock_start"] = clock_start
    return World(w.system, ModuleGraph.model_validate(raw), w.settings, TimeCosts(**costs))


def timer(**kw) -> dict:
    return {"id": "lurker", "name": "The lurker", "sets_flag": "lurker_comes", "anywhere": True, **kw}


def bad(out):
    return [o.reason for o in out if not o.ok]


def test_turns_cost_minutes_and_pass_time_is_clamped():
    w = world_with([])
    s = created(w)
    s, _ = end_turn(w, s, 5)
    assert s.clock == 5 and clock_text(w, s) == "T+0:05"
    s, _, out = apply_beats(w, s, [{"type": "pass_time", "kind": "rest", "minutes": 5000}])
    assert not bad(out) and s.turn_minutes == 720  # rest's max
    s, _ = end_turn(w, s, 5)
    assert s.clock == 725 and s.turn_minutes is None
    _, _, out = apply_beats(w, s, [{"type": "pass_time", "kind": "nap", "minutes": 5}])
    assert "kind must be one of" in bad(out)[0]


def test_clock_shows_station_time_when_the_module_gives_a_start():
    w = world_with([], clock_start=22 * 60 + 30)
    s = created(w)
    s, _ = end_turn(w, s, 95)
    assert clock_text(w, s) == "Day 2, 00:05"


def test_exact_minute_timer_fires_on_time_and_only_once():
    w = world_with([timer(minutes="30", exact=True)])
    s = created(w)
    for _ in range(5):
        s, _ = end_turn(w, s, 5)
    assert s.flags["lurker_comes"] is False and timer_due_in(s, w.timers["lurker"]) == 5
    s, ev = end_turn(w, s, 5)
    assert s.flags["lurker_comes"] is True and [e.kind for e in ev if e.kind == "timer"] == ["timer"]
    s, ev = end_turn(w, s, 60)
    assert not [e for e in ev if e.kind == "timer"]


def test_fixed_minutes_vary_by_the_jitter_and_dice_are_rolled():
    intervals = set()
    for seed in range(40):
        w = world_with([timer(minutes="20")])
        s = created(w, seed=seed)
        s, _ = end_turn(w, s, 1)
        intervals.add(s.timer_interval["lurker"])
    assert min(intervals) >= 15 and max(intervals) <= 25 and len(intervals) > 3  # 20 +/- 25%
    w = world_with([timer(minutes="20")], timer_jitter=0)
    s, _ = end_turn(w, created(w), 1)
    assert s.timer_interval["lurker"] == 20
    w = world_with([timer(minutes="1d10+20")])
    s, _ = end_turn(w, created(w, seed=3), 1)
    assert 21 <= s.timer_interval["lurker"] <= 30


def test_repeating_timer_counts_up_and_rerolls():
    w = world_with([timer(minutes="10", exact=True, repeat=True)])
    s = created(w)
    s, ev = end_turn(w, s, 35)  # a long search: fires three times
    assert s.flags["lurker_comes"] == 3 and len([e for e in ev if e.kind == "timer"]) == 3
    assert s.timer_elapsed["lurker"] == 5


def test_adjust_timer_moves_the_next_firing_within_bounds():
    w = world_with([timer(minutes="20", exact=True)])
    s = created(w)
    _, _, out = apply_beats(w, s, [{"type": "adjust_timer", "timer": "lurker", "amount": 5, "reason": "hid"}])
    assert "hasn't started" in bad(out)[0]
    s, _ = end_turn(w, s, 5)
    s, _, out = apply_beats(w, s, [{"type": "adjust_timer", "timer": "lurker", "amount": -8, "reason": "noise"}])
    assert not bad(out) and timer_due_in(s, w.timers["lurker"]) == 7
    _, _, out = apply_beats(w, s, [{"type": "adjust_timer", "timer": "lurker", "amount": -5, "reason": "more"}])
    assert "1 to 10 in total" in bad(out)[0]  # half of 20, and -8 already used
    s, _ = end_turn(w, s, 7)
    assert s.flags["lurker_comes"] is True
    _, _, out = apply_beats(w, s, [{"type": "adjust_timer", "timer": "lurker", "amount": 1, "reason": "x"}])
    assert "already run out" in bad(out)[0]


def test_turn_timers_still_count_turns():
    w = world_with([timer(turns=2)])
    s = created(w)
    s, _ = end_turn(w, s, 0)
    assert s.flags["lurker_comes"] is False
    s, _ = end_turn(w, s, 0)
    assert s.flags["lurker_comes"] is True


def test_a_timer_needs_exactly_one_of_turns_or_minutes():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="exactly one of turns or minutes"):
        world_with([timer(turns=2, minutes="5")])
    w = make_world()
    raw = w.graph.model_dump()
    raw["nodes"][0]["timers"] = [timer(minutes="soon")]
    raw["flags"].append({"id": "lurker_comes", "description": "x"})
    from candlelight.data.module_graph import check_module_graph

    errors = check_module_graph(ModuleGraph.model_validate(raw), w.system)
    assert any("minutes 'soon' is not a number or dice" in e for e in errors)
