"""Codex pipeline (C14-C16) on the homebrew fixture book with the fake backend."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from candlelight.codex.pipeline import CodexContext, CodexError, estimate, run_plan
from candlelight.data.loader import DataStore
from candlelight.data.system_schema import SystemSchema, check_system_schema
from candlelight.llm.client import make_client
from candlelight.smoke import FIXTURE_BOOKS, build_fixture_pdfs
from conftest import REPO


@pytest.fixture
def ctx(tmp_path: Path):
    """Repo data (copied, so tests can edit it) plus the fixture PDFs in a temp library."""
    import shutil

    root = tmp_path / "repo"
    for d in ("data", "mods", "prompts"):
        shutil.copytree(REPO / d, root / d)
    shutil.copytree(REPO / "backend/tests/fixtures/fake_responses", root / "backend/tests/fixtures/fake_responses")
    sources = tmp_path / "sources"
    build_fixture_pdfs(REPO / FIXTURE_BOOKS, sources)
    store = DataStore(root / "data", root / "mods", root / "prompts", root)
    client = make_client(lambda: store.current, root, tmp_path / "library", tmp_path / "cost.db", backend="fake")
    context = CodexContext(store.current, client, tmp_path / "library", root, sources_dir=sources)
    context.store = store  # type: ignore[attr-defined]
    return context


def run(ctx, plan_id, approve=True):
    return asyncio.run(run_plan(ctx, plan_id, approve))


def test_estimate_then_run_compiles_valid_schema(ctx):
    plan = estimate(ctx, "salvage_rules")
    assert plan.upper_bound and plan.total_usd > 0
    assert plan.skipped_pages == 2  # cover and art page filtered locally
    steps = {(s.book, s.step): s for s in plan.steps}
    assert steps[("salvage_warden_notes", "index")].cost_usd == 0
    assert steps[("salvage_rules_book", "classify")].pages_to_run == 4

    report = run(ctx, plan.plan_id)
    assert report.schema_valid and not report.failed, report
    out = ctx.out_dir("salvage_rules")
    schema = SystemSchema.model_validate_json((out / "system_schema.json").read_text())
    assert check_system_schema(schema) == []
    assert [t.id for t in schema.tables] == ["shaken"]
    assert {i.id: i.cost for i in schema.items} == {"cutting_torch": 40, "hand_lamp": 5}
    assert schema.tables[0].source.page == 4
    review = (out / "review.md").read_text()
    assert "**VALID**" in review and "Strain check" in review


def test_run_needs_approval(ctx):
    plan = estimate(ctx, "salvage_rules")
    with pytest.raises(CodexError, match="not approved"):
        run(ctx, plan.plan_id, approve=False)
    assert ctx.client.cost_log.rows() == []


def test_run_refuses_if_data_changed_since_estimate(ctx):
    plan = estimate(ctx, "salvage_rules")
    prompt = ctx.defs.prompts_dir / "codex" / "record_extractor.md"
    prompt.write_text(prompt.read_text() + "\nBe careful.\n")
    with pytest.raises(CodexError, match="changed since this estimate"):
        run(ctx, plan.plan_id)


def test_second_run_is_free_and_model_change_reruns(ctx):
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    calls = len(ctx.client.cost_log.rows())
    again = estimate(ctx, "salvage_rules")
    assert again.total_usd == 0 and not again.upper_bound
    run(ctx, again.plan_id)
    assert len(ctx.client.cost_log.rows()) == calls  # nothing re-sent

    tier = ctx.defs.prompts_dir.parent / "data" / "tiers" / "mid.json"
    tier.write_text(json.dumps({**json.loads(tier.read_text()), "model": "claude-sonnet-next"}))
    assert ctx.store.reload() == []
    ctx.defs = ctx.store.current
    changed = estimate(ctx, "salvage_rules")
    steps = {s.step: s for s in changed.steps if s.book != "salvage_warden_notes"}
    assert steps["classify"].pages_to_run == 0  # small tier unchanged: still cached
    assert steps["extract"].pages_to_run == 4 and steps["extract"].model == "claude-sonnet-next"


def test_ingest_cap_stops_run(ctx):
    game = ctx.defs.prompts_dir.parent / "data" / "game.json"
    game.write_text(json.dumps({**json.loads(game.read_text()), "ingest_cap_usd": 0.0001}))
    assert ctx.store.reload() == []
    ctx.defs = ctx.store.current
    plan = estimate(ctx, "salvage_rules")
    with pytest.raises(CodexError, match="would pass ingest_cap_usd"):
        run(ctx, plan.plan_id)


def test_missing_pdfs_and_module_manifest_are_clear_errors(ctx):
    ctx.sources_dir = ctx.root / "nowhere"
    with pytest.raises(CodexError, match="missing source PDFs"):
        estimate(ctx, "salvage_rules")
    with pytest.raises(CodexError, match="unknown source manifest"):
        estimate(ctx, "nope")
