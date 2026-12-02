"""N11: the module rulings book. Compiled interpretations and play interpretation rulings load as
precedents in every later session; a replay never writes the book; a ruling can be promoted to a
correction; low-confidence interpretations are flagged without spoilers."""

from __future__ import annotations

import asyncio
import json

from candlelight.harness.rulings import load_rulings, rulings_path
from candlelight.harness.turn import replay
from harness_helpers import act, make_harness
from test_harness import create_character
from test_library_modules import install


def run(coro):
    return asyncio.run(coro)


def precedents(gs):
    return {e.topic: e.text for e in gs.state.ledger if e.kind == "precedent"}


def test_interpretations_and_play_rulings_hold_across_sessions(tmp_path):
    install(tmp_path)
    h = make_harness(tmp_path)
    gs = h.new_session("lantern_wreck", seed=5)
    assert "module ruling: hits_as_wounds" in precedents(gs)  # compiled interpretation (N11)
    create_character(h, gs)
    h.save(gs, "start")
    run(act(h, gs, ""))
    run(act(h, gs, "check the hits rule on the drone"))
    path = rulings_path(h.library, "lantern_wreck", fake=True)  # fake play keeps its own book
    assert not rulings_path(h.library, "lantern_wreck").exists()
    saved = load_rulings(path)
    assert [r.topic for r in saved] == ["check hits drone"] and saved[0].session == gs.id
    run(act(h, gs, "check the hits rule on the drone"))  # ruled once, then kept
    assert len(load_rulings(path)) == 1
    path.unlink()
    assert run(replay(h, gs.id, "start")).identical
    assert not path.exists()  # a replay never writes the library
    run(act(h, gs, "check the hits rule on the drone"))
    again = h.new_session("lantern_wreck", seed=6)  # a later session rules the same way
    assert precedents(again)["check hits drone"] == "[fake] ruled: check hits drone"


def test_promoting_a_ruling_makes_it_a_correction(tmp_path):
    from candlelight.codex.module import promote_ruling
    from candlelight.codex.pipeline import CodexContext
    from candlelight.harness.rulings import save_ruling

    install(tmp_path)
    out = tmp_path / "library/compiled/lantern_wreck"
    (out / "module_graph.compiled.json").write_text((out / "module_graph.json").read_text())
    (out / "run.json").write_text(
        json.dumps(
            {
                "plan_id": "p", "manifest": "lantern_wreck", "system": "salvage_rules", "finished_at": "",
                "backend": "fake",
                "spent_usd": 0, "classified": 0, "extracted": 0, "second_pass": 0, "settled": 0, "unsettled": 0,
                "failed": [], "flags": 0, "skipped_pages": [], "graph_valid": True, "graph_errors": [],
            }
        )
    )  # fmt: skip
    save_ruling(rulings_path(tmp_path / "library", "lantern_wreck"), "airlock cycle time", "Two minutes.", "s", 3)
    h = make_harness(tmp_path)
    ctx = CodexContext(h.defs, h.client, tmp_path / "library", tmp_path)
    report = promote_ruling(ctx, "lantern_wreck", "airlock_cycle_time")
    assert report.graph_valid, report.graph_errors
    graph = json.loads((out / "module_graph.json").read_text())
    assert any(i["id"] == "airlock_cycle_time" for i in graph["interpretations"])
    assert load_rulings(rulings_path(tmp_path / "library", "lantern_wreck"))[0].promoted
    gs = make_harness(tmp_path).new_session("lantern_wreck", seed=1)
    assert "module ruling: airlock_cycle_time" in precedents(gs) and "airlock cycle time" not in precedents(gs)


def test_low_confidence_interpretations_are_flagged_by_label():
    from candlelight.codex.module import interpretation_flags
    from candlelight.data.loader import load_repo_definitions
    from candlelight.data.module_graph import ModuleGraph
    from conftest import REPO

    graph = ModuleGraph.model_validate_json(
        (REPO / "backend/tests/fixtures/codex/lantern_wreck_graph.json").read_text()
    )
    manifest = load_repo_definitions().sources["lantern_wreck"]
    flags = interpretation_flags(manifest, graph, 0.7)
    assert [(f.record, f.kind, f.page) for f in flags] == [("hits_as_wounds", "interpretation", 2)]
    assert interpretation_flags(manifest, graph, 0.5) == []
