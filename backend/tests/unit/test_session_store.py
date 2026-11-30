"""S1, S3: sessions, named and auto saves, turn log and model-response log."""

from __future__ import annotations

import pytest
from candlelight.engine.state import GameState
from candlelight.store.sessions import AUTO, SessionStore, StoreError
from engine_helpers import created, make_world


def test_save_load_round_trips_state_with_rng(tmp_path):
    store = SessionStore(tmp_path / "s.db")
    world = make_world()
    state = created(world)
    store.create_session("s1", "derelict_station", "Test", 11, "balanced")
    store.log_response("s1", "narrator", "abc", {"text": "hello"})
    store.log_turn("s1", 0, "creation", {"a": 1}, {"events": []})
    info = store.save("s1", "before the bulkhead", state.turn, state.model_dump_json())
    assert info.response_seq == 1 and info.turn_seq == 1
    loaded_info, raw = store.load("s1", "before the bulkhead")
    assert GameState.model_validate_json(raw) == state and loaded_info.name == "before the bulkhead"


def test_auto_save_is_overwritten_named_saves_kept(tmp_path):
    store = SessionStore(tmp_path / "s.db")
    store.create_session("s1", "x", "T", 1, "balanced")
    store.save("s1", AUTO, 1, "{}")
    store.save("s1", AUTO, 2, "{}")
    store.save("s1", "keep", 2, "{}")
    saves = {s.name: s.turn for s in store.saves("s1")}
    assert saves == {AUTO: 2, "keep": 2}
    with pytest.raises(StoreError):
        store.load("s1", "missing")
    with pytest.raises(StoreError):
        store.save("s1", " ", 1, "{}")


def test_logs_are_ordered_per_session(tmp_path):
    store = SessionStore(tmp_path / "s.db")
    for sid in ("a", "b"):
        store.create_session(sid, "x", "T", 1, "balanced")
    store.log_response("a", "narrator", "h1", {"n": 1})
    store.log_response("b", "narrator", "h1", {"n": 9})
    store.log_response("a", "scribe", "h2", {"n": 2})
    assert [r["response"]["n"] for r in store.responses("a")] == [1, 2]
    assert [r["response"]["n"] for r in store.responses("a", after_seq=1)] == [2]
    assert store.sessions()[0].id in ("a", "b") and store.session("a").scenario == "x"
