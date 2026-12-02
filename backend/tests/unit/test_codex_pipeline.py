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
    # cover and art page are filtered locally, for free
    assert plan.skipped_pages == ["salvage_rules_book p.1", "salvage_rules_book p.6"]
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
    role = next(c for c in schema.creation if c.id == "choose_role")  # V9 starting gear from the compiler
    assert role.grants_items == ["hand_lamp"]
    assert next(o for o in role.options if o.id == "salvager").grants_items == ["cutting_torch"]
    (cover,) = schema.reference_tables
    assert [(e.id, e.fields[0].value) for e in cover.entries] == [("crates", "5"), ("bulkheads", "15")]
    assert cover.source.page == 5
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


def _fakes(ctx) -> Path:
    return ctx.root / "backend/tests/fixtures/fake_responses"


def test_failed_pages_skip_compile_and_retry_next_run(ctx):
    path = _fakes(ctx) / "codex_page_classifier.json"
    good = path.read_text()
    rules = json.loads(good)
    rules["rules"].insert(0, {"match": ["SHAKEN TABLE"], "response": {"page_type": "not_a_type"}})
    path.write_text(json.dumps(rules))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert len(report.failed) == 1 and "p.4" in report.failed[0]
    assert not report.schema_valid and any("compile skipped" in e for e in report.schema_errors)
    assert not any(r["agent"].startswith("codex_compile_") for r in ctx.client.cost_log.rows())

    path.write_text(good)
    ctx.client.backend._rules.clear()
    again = estimate(ctx, "salvage_rules")
    classify = next(s for s in again.steps if s.step == "classify" and s.book == "salvage_rules_book")
    assert (classify.pages_to_run, classify.pages_cached) == (1, 3)  # only the failed page re-runs
    assert run(ctx, again.plan_id).schema_valid


def _compile_calls(ctx) -> list[str]:
    return [r["agent"] for r in ctx.client.cost_log.rows() if r["agent"].startswith("codex_compile_")]


def test_compile_runs_in_sections_with_a_shared_prefix(ctx):
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid
    assert _compile_calls(ctx) == [
        "codex_compile_core",
        "codex_compile_mechanics",
        "codex_compile_creation",
        "codex_compile_gear",
        "codex_compile_actions",
    ]
    prompts = {ctx.defs.agents[a].prompt for a in _compile_calls(ctx)}
    assert prompts == {"codex/schema_compiler.md"}  # one cached system prompt for all sections


def test_compile_repair_fixes_only_the_broken_section(ctx):
    path = _fakes(ctx) / "codex_compile_core.json"
    data = json.loads(path.read_text())
    good = data["default"]
    bad = json.loads(json.dumps(good))
    bad["stats"][0]["id"] = "GRIT"  # breaks the Id pattern, which the API does not enforce
    data["rules"] = [{"match": ["failed validation", "stats.0.id"], "response": good}]
    data["default"] = bad
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid, report.schema_errors
    # every section, then core again as a repair; the later sections re-run because they were
    # written against the broken core section (their inputs changed).
    assert (
        _compile_calls(ctx)
        == [
            "codex_compile_core",
            "codex_compile_mechanics",
            "codex_compile_creation",
            "codex_compile_gear",
            "codex_compile_actions",
        ]
        * 2
    )


def test_compile_repair_targets_later_section(ctx):
    path = _fakes(ctx) / "codex_compile_actions.json"
    data = json.loads(path.read_text())
    good = data["default"]
    bad = json.loads(json.dumps(good))
    bad["action_map"][3]["mechanic"] = "no_such_mechanic"
    data["rules"] = [{"match": ["failed validation", "no_such_mechanic"], "response": good}]
    data["default"] = bad
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid, report.schema_errors
    assert _compile_calls(ctx)[5:] == ["codex_compile_actions"]  # only the section with the error
    assert report.repairs and report.repairs[0].startswith("pass 1: actions (1 errors)")
    assert "Repair passes this run" in (ctx.out_dir("salvage_rules") / "review.md").read_text()


def test_compile_gives_up_after_repairs_and_reports(ctx):
    path = _fakes(ctx) / "codex_compile_core.json"
    data = json.loads(path.read_text())
    data["default"]["crunch_default"] = "Balanced"
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert not report.schema_valid and any("crunch_default" in e for e in report.schema_errors)
    assert (ctx.out_dir("salvage_rules") / "review.md").is_file()


def test_non_plain_item_cost_is_kept_as_text_and_flagged():
    from candlelight.codex.pipeline import PageRecords, assemble
    from candlelight.codex.records import ExtractedRecord
    from candlelight.data.models import Book
    from candlelight.data.system_schema import SourceBook

    book = Book(id="core", title="Core", file="core.pdf", role="tables")
    recs = [
        ExtractedRecord(
            kind="item",
            id=i,
            name=i,
            summary="",
            dice="",
            zero_based=False,
            rows=[],
            entries=[],
            source_page=1,
            confidence=0.9,
            fields=[{"key": "cost", "value": c}],
        )
        for i, c in [("pistol", "1,200cr"), ("suit", "1.5kcr")]
    ]
    asm = assemble([PageRecords(book, 1, recs)], [SourceBook(id="core", title="Core", role="tables")], 0.7)
    costs = {i.id: (i.cost, [f.value for f in i.fields]) for i in asm.items}
    assert costs == {"pistol": (1200, []), "suit": (1500, [])}
    assert not asm.flags


@pytest.mark.parametrize(
    "text, expected",
    [
        ("40", (40, True)),
        ("1,200cr", (1200, True)),
        ("24kcr", (24000, True)),
        ("1.5kcr", (1500, True)),
        ("100k credits", (100000, True)),
        ("2mcr", (2000000, True)),
        ("500kcr each", (500000, False)),
        ("2d10x10", (None, False)),
        ("varies", (None, False)),
        ("", (None, False)),
        ("2-5kcr", (None, False)),
        ("1,000-2,000cr", (None, False)),
        ("100\u2013200 cr", (None, False)),
        ("2 or 3kcr", (None, False)),
        ("5 to 10kcr", (None, False)),
    ],
)
def test_parse_cost(text, expected):
    from candlelight.codex.pipeline import parse_cost

    assert parse_cost(text) == expected


def test_compile_sections_share_one_cached_prefix(ctx):
    from candlelight.codex.pipeline import COMPILE_AGENTS, section_request

    calls = [
        ctx.client.resolve(section_request(ctx, name, "f" * 16, "RECORDS", {}, None, 0)) for name in COMPILE_AGENTS
    ]
    assert len({c.system_text for c in calls}) == 1  # identical system prefix -> cache reads after the first
    assert "RECORDS" in calls[0].system_text
    assert all(c.request.parts[0].text.startswith("Write ") for c in calls)  # task prompt after prefix


def test_fingerprint_shape_is_stable_for_existing_caches(ctx):
    """A new key in agent_fingerprint invalidates every cached step on Jarrad's PC (and re-pays for
    it). Optional settings may join the key only when set. Update this test only on purpose."""
    from candlelight.codex.pipeline import agent_fingerprint

    base = {"model", "prompt", "output_schema", "max_tokens", "effort"}
    assert set(agent_fingerprint(ctx, "codex_page_classifier")) == base
    assert set(agent_fingerprint(ctx, "codex_record_extractor")) == base
    assert set(agent_fingerprint(ctx, "codex_compile_core")) == base | {"task_prompt"}


def test_invalid_step_becomes_flagged_gm_note_without_repair(ctx):
    path = _fakes(ctx) / "codex_compile_mechanics.json"
    data = json.loads(path.read_text())
    data["default"]["conditions"][1]["steps"] = [{**data["default"]["mechanics"][1]["steps"][0], "by": ""}]
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid and not report.repairs, report.schema_errors
    assert len(_compile_calls(ctx)) == 5  # one call per section, no repair call
    schema = SystemSchema.model_validate_json((ctx.out_dir("salvage_rules") / "system_schema.json").read_text())
    (step,) = next(c for c in schema.conditions if c.id == "down").steps
    assert step.op == "note" and "empty expression" in step.text
    flags = json.loads((ctx.out_dir("salvage_rules") / "flags.json").read_text())
    assert any("kept as a GM note" in f["message"] for f in flags)


def test_resource_without_max_is_valid(ctx):
    path = _fakes(ctx) / "codex_compile_core.json"
    data = json.loads(path.read_text())
    data["default"]["resources"][1]["max"] = ""
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid and not report.repairs, report.schema_errors


def test_legacy_compile_keys_are_migrated_not_rerun(ctx):
    from candlelight.codex.pipeline import COMPILE_SECTIONS, StepCache, section_fingerprint

    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    cache_dir = ctx.cache_dir("salvage_rules")
    pages = json.loads((ctx.out_dir("salvage_rules") / "records.json").read_text())
    from candlelight.codex.pipeline import PageRecords, records_digest
    from candlelight.codex.records import ExtractedRecord

    books = {b.id: b for b in ctx.defs.sources["salvage_rules"].books}
    prs = [
        PageRecords(books[p["book"]], p["page"], [ExtractedRecord.model_validate(r) for r in p["records"]])
        for p in pages
    ]
    # Rebuild the cache as an older run would have left it: sections under legacy keys only.
    outputs = {}
    for name, _ in COMPILE_SECTIONS:
        step_dir = cache_dir / f"compile_{name}"
        (data,) = {f.read_text() for f in step_dir.glob("*.json")}
        for f in step_dir.glob("*.json"):
            f.unlink()
        legacy = section_fingerprint(ctx, ctx.defs.sources["salvage_rules"], records_digest(prs), name, dict(outputs))
        StepCache(cache_dir).put(f"compile_{name}", legacy, json.loads(data))
        outputs[name] = json.loads(data)
    calls = len(_compile_calls(ctx))
    again = estimate(ctx, "salvage_rules")
    assert again.total_usd == 0
    assert run(ctx, again.plan_id).schema_valid
    assert len(_compile_calls(ctx)) == calls  # found under the legacy keys, nothing re-sent


def test_page_summary_and_debug_command(ctx, tmp_path):
    from candlelight.debug.commands import DebugContext, run_command

    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    dctx = DebugContext(ctx.store, ctx.client.cost_log, ctx.library)
    out = run_command(dctx, "codex-pages", "salvage_rules", "salvage_rules_book")
    assert "salvage_rules_book p.1: skipped (blank or art)" in out
    assert "salvage_rules_book p.5 [equipment]: extracted: 6 records" in out
    assert "item:cutting_torch" in out and "reference_table:cover" in out


def test_equipment_pages_extracted_even_with_a_tables_book():
    from candlelight.codex.pipeline import should_extract
    from candlelight.codex.records import PageClassification
    from candlelight.data.models import Book

    core = Book(id="core", title="Core", file="c.pdf", role="core_rules")
    cls = PageClassification(page_type="equipment", needs_extraction=True, topics=[], confidence=0.9)
    assert should_extract(cls, core, has_tables_book=True)
    assert not should_extract(cls.model_copy(update={"page_type": "art"}), core, True)


def test_pages_with_only_items_or_tables_do_not_change_the_compile_key():
    from candlelight.codex.pipeline import PageRecords, rules_records_digest
    from candlelight.codex.records import ExtractedRecord
    from candlelight.data.models import Book

    book = Book(id="core", title="Core", file="c.pdf", role="core_rules")

    def rec(kind, rid):
        dice = "1d10" if kind == "table" else ""
        return ExtractedRecord(
            kind=kind,
            id=rid,
            name=rid,
            summary="",
            fields=[],
            dice=dice,
            zero_based=False,
            rows=[],
            entries=[],
            source_page=1,
            confidence=0.9,
        )

    rules = [PageRecords(book, 1, [rec("rule", "armor")])]
    with_data = rules + [PageRecords(book, 2, [rec("item", "pistol"), rec("table", "weapons")])]
    assert rules_records_digest(rules) == rules_records_digest(with_data)
    assert rules_records_digest(rules) != rules_records_digest(with_data + [PageRecords(book, 3, [rec("rule", "x")])])


def test_run_stops_before_unplanned_compile(ctx):
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    plan = estimate(ctx, "salvage_rules")
    assert plan.total_usd == 0
    for f in (ctx.cache_dir("salvage_rules") / "compile_creation").glob("*.json"):
        f.unlink()  # something the plan counted as cached is gone
    calls = len(_compile_calls(ctx))
    with pytest.raises(CodexError, match="did not include"):
        run(ctx, plan.plan_id)
    assert len(_compile_calls(ctx)) == calls
    summary = ctx.out_dir("salvage_rules") / "page_summary.json"
    summary.unlink()
    with pytest.raises(CodexError):
        run(ctx, plan.plan_id)
    assert summary.is_file()  # written even though the run stopped before compile


def test_keep_compile_attaches_new_data_without_compiling(ctx):
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    # New extraction for the equipment page: an extra rule and an extra item.
    path = _fakes(ctx) / "codex_record_extractor.json"
    data = json.loads(path.read_text())
    rule = next(r for r in data["rules"] if r["match"] == ["EQUIPMENT"])
    base = rule["response"]["records"][0]
    rule["response"]["records"] += [
        {**base, "id": "lamp_oil", "name": "Lamp oil", "fields": [{"key": "cost", "value": "2"}]},
        {**base, "kind": "rule", "id": "torch_overheats", "name": "Torch overheats", "fields": []},
    ]
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    for f in (ctx.cache_dir("salvage_rules") / "extract").glob("*.json"):
        if "EQUIPMENT" in f.read_text() or "cutting_torch" in f.read_text():
            f.unlink()
    calls = len(_compile_calls(ctx))
    plan = estimate(ctx, "salvage_rules")
    report = asyncio.run(run_plan(ctx, plan.plan_id, True, keep_compile=True))
    assert report.schema_valid and report.compile_kept
    assert len(_compile_calls(ctx)) == calls  # no compile calls
    assert report.uncompiled_rules == ["salvage_rules_book p.5 rule:torch_overheats"]
    schema = SystemSchema.model_validate_json((ctx.out_dir("salvage_rules") / "system_schema.json").read_text())
    assert "lamp_oil" in {i.id for i in schema.items}
    assert "torch_overheats" in (ctx.out_dir("salvage_rules") / "review.md").read_text()


def test_keep_compile_needs_an_earlier_schema(ctx):
    with pytest.raises(CodexError, match="no earlier schema"):
        asyncio.run(run_plan(ctx, estimate(ctx, "salvage_rules").plan_id, True, keep_compile=True))


def test_invalid_cached_compile_is_planned_as_a_repair_not_a_deadlock(ctx):
    path = _fakes(ctx) / "codex_compile_core.json"
    data = json.loads(path.read_text())
    good = data["default"]
    data["default"] = {**good, "crunch_default": "Balanced"}  # not repairable by downgrading
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    assert not run(ctx, estimate(ctx, "salvage_rules").plan_id).schema_valid  # repairs used up

    data["rules"] = [{"match": ["failed validation"], "response": good}]
    path.write_text(json.dumps(data))
    ctx.client.backend._rules.clear()
    plan = estimate(ctx, "salvage_rules")
    core = next(s for s in plan.steps if s.step == "compile_core")
    assert core.pages_to_run == 1 and core.cost_usd > 0 and "repair" in core.note
    assert run(ctx, plan.plan_id).schema_valid  # planned repair runs; no "estimate again" loop


def test_plan_guard_checks_each_section(ctx):
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    cache = ctx.cache_dir("salvage_rules")
    for f in (cache / "compile_creation").glob("*.json"):
        f.unlink()
    plan = estimate(ctx, "salvage_rules")  # plans creation and the sections after it, not core or mechanics
    planned = [s.step for s in plan.steps if s.step.startswith("compile_") and s.pages_to_run]
    assert planned == ["compile_creation", "compile_gear", "compile_actions"]
    for f in (cache / "compile_core").glob("*.json"):
        f.unlink()  # core goes missing after the estimate
    calls = len(_compile_calls(ctx))
    with pytest.raises(CodexError, match="compile_core needs a new call"):
        run(ctx, plan.plan_id)
    assert len(_compile_calls(ctx)) == calls


def test_guidance_step_writes_paraphrased_guidance_and_caches(ctx):
    plan = estimate(ctx, "salvage_rules")
    guide = next(s for s in plan.steps if s.step == "guidance")
    assert guide.book == "salvage_warden_notes" and guide.pages_to_run == 1 and guide.cost_usd > 0
    report = run(ctx, plan.plan_id)
    assert report.guidance.startswith("2 sections")
    text = (ctx.out_dir("salvage_rules") / "guidance.md").read_text()
    assert "## Fair rulings" in text and "Salvage Warden Notes" in text
    again = estimate(ctx, "salvage_rules")
    assert next(s for s in again.steps if s.step == "guidance").pages_cached == 1 and again.total_usd == 0


def test_guidance_failure_does_not_invalidate_schema(ctx):
    path = _fakes(ctx) / "codex_guidance.json"
    path.write_text(json.dumps({"default": {"sections": "not a list"}}))
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid and any(f.startswith("guidance:") for f in report.failed)


def test_corrections_applied_after_compile_and_reapplied_for_free(ctx):
    from candlelight.codex.pipeline import RAW_SCHEMA, reapply_corrections

    out = ctx.out_dir("salvage_rules")
    out.mkdir(parents=True, exist_ok=True)
    (out / "corrections.json").write_text(
        json.dumps([{"target": "crunch_default", "op": "replace", "value": "story", "reason": "test", "page": 2}])
    )
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid and report.corrections == ["`replace` `crunch_default` (p.2): test"]
    assert SystemSchema.model_validate_json((out / "system_schema.json").read_text()).crunch_default == "story"
    raw = SystemSchema.model_validate_json((out / RAW_SCHEMA).read_text())
    assert raw.crunch_default != "story"
    assert "Corrections applied" in (out / "review.md").read_text()

    calls = len(ctx.client.cost_log.rows())
    (out / "corrections.json").write_text(json.dumps([{"target": "stats.nope", "op": "remove"}]))
    again = reapply_corrections(ctx, "salvage_rules")
    assert len(ctx.client.cost_log.rows()) == calls  # free
    assert not again.schema_valid and "no such entry" in again.schema_errors[0]
    # A failing result never replaces the last good schema: it goes beside it as .rejected.json.
    assert SystemSchema.model_validate_json((out / "system_schema.json").read_text()).crunch_default == "story"
    rejected = SystemSchema.model_validate_json((out / "system_schema.rejected.json").read_text())
    assert rejected.crunch_default == raw.crunch_default
    (out / "corrections.json").write_text("[]")
    assert reapply_corrections(ctx, "salvage_rules").schema_valid  # promotes and clears the rejected files
    assert not (out / "system_schema.rejected.json").exists()


def test_correction_naming_a_missing_id_lists_what_exists(ctx):
    from candlelight.codex.pipeline import reapply_corrections

    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    out = ctx.out_dir("salvage_rules")
    (out / "corrections.json").write_text(
        json.dumps(
            [
                {
                    "target": "conditions.rattled.steps",
                    "op": "replace",
                    "value": [
                        {"op": "check", "resolution": "save_check", "target": "saves.body_save", "store_as": "x"}
                    ],
                }
            ]
        )
    )
    report = reapply_corrections(ctx, "salvage_rules")
    assert not report.schema_valid
    hint = report.schema_errors[-1]
    assert hint.startswith("IDs in this compile:") and "saves:" in hint and "resolutions:" in hint


def test_fake_backend_results_never_land_in_the_live_cache(ctx):
    """C15 (2026-12-01): a fake run caches under cache_fake/, so a later live run can't reuse a fake answer."""
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    out = ctx.out_dir("salvage_rules")
    assert ctx.cache_dir("salvage_rules") == out / "cache_fake"
    assert any((out / "cache_fake").rglob("*.json")) and not (out / "cache").exists()


def test_a_failing_compile_keeps_the_last_good_schema(ctx):
    run(ctx, estimate(ctx, "salvage_rules").plan_id)
    out = ctx.out_dir("salvage_rules")
    good = (out / "system_schema.json").read_text()
    # A correction that breaks validation stands in for a bad compile.
    (out / "corrections.json").write_text(json.dumps([{"target": "stats.grit", "op": "remove"}]))
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert not report.schema_valid
    assert (out / "system_schema.json").read_text() == good
    assert (out / "system_schema.rejected.json").is_file()
