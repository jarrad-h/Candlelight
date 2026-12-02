"""Module ingestion (C4, C6, C9, C10; m3): the Lantern Wreck test module through the Codex with
the fake backend, compiled against the homebrew system compiled first."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from candlelight.codex.module import full_review
from candlelight.codex.module_wire import graph_to_wire
from candlelight.codex.pipeline import CodexContext, CodexError, estimate, reapply_corrections, run_plan
from candlelight.data.loader import DataStore
from candlelight.data.module_graph import ModuleGraph
from candlelight.llm.client import make_client
from candlelight.smoke import FIXTURE_BOOKS, build_fixture_pdfs
from conftest import REPO

MODULE_BOOKS = REPO / "backend/tests/fixtures/codex/lantern_wreck_books.json"
GRAPH = REPO / "backend/tests/fixtures/codex/lantern_wreck_graph.json"
FAKES = REPO / "backend/tests/fixtures/fake_responses"


@pytest.fixture
def ctx(tmp_path: Path):
    import shutil

    root = tmp_path / "repo"
    for d in ("data", "mods", "prompts"):
        shutil.copytree(REPO / d, root / d)
    shutil.copytree(FAKES, root / "backend/tests/fixtures/fake_responses")
    sources = tmp_path / "sources"
    build_fixture_pdfs(REPO / FIXTURE_BOOKS, sources)
    build_fixture_pdfs(MODULE_BOOKS, sources)
    store = DataStore(root / "data", root / "mods", root / "prompts", root)
    client = make_client(lambda: store.current, root, tmp_path / "library", tmp_path / "cost.db", backend="fake")
    return CodexContext(store.current, client, tmp_path / "library", root, sources_dir=sources)


def run(ctx, plan_id):
    return asyncio.run(run_plan(ctx, plan_id, True))


def compile_system(ctx):
    report = run(ctx, estimate(ctx, "salvage_rules").plan_id)
    assert report.schema_valid, report.schema_errors


def test_module_needs_its_compiled_system(ctx):
    with pytest.raises(CodexError, match="compiled 'salvage_rules' system first"):
        estimate(ctx, "lantern_wreck")


def test_compile_fakes_match_the_target_graph():
    graph = ModuleGraph.model_validate_json(GRAPH.read_text())
    for name, section in graph_to_wire(graph).items():
        fake = json.loads((FAKES / f"codex_module_{name}.json").read_text())["default"]
        assert fake == section, f"re-run make_module_fakes.py ({name} is stale)"


def test_module_compiles_settles_and_reviews_without_spoilers(ctx):
    compile_system(ctx)
    plan = estimate(ctx, "lantern_wreck")
    steps = {s.step: s for s in plan.steps}
    assert plan.upper_bound  # nothing classified yet: settle and extract are upper bounds
    assert steps["module_map"].pages_to_run == 1 and steps["module_map"].model == "claude-opus-5-5"
    assert {"classify", "extract", "second_pass", "settle", "module_npcs", "module_clues", "module_rules"} <= set(steps)

    report = run(ctx, plan.plan_id)
    assert report.graph_valid and not report.failed, (report.graph_errors, report.failed)
    out = ctx.out_dir("lantern_wreck")
    graph = ModuleGraph.model_validate_json((out / "module_graph.json").read_text())
    target = ModuleGraph.model_validate_json(GRAPH.read_text())
    assert graph == target
    assert report.counts["clues"] == 4 and report.counts["clues_added"] == 1
    assert report.thin_conclusions == []  # four clues for the one conclusion

    # C4/C6: the second pass misread the drone's health; settling fixed it from the page image.
    assert report.second_pass == 3 and report.settled >= 1
    settled = json.loads((out / "settled.json").read_text())
    assert any(f["record"] == "loader_drone" and "health" in f["message"] for f in settled)
    records = json.loads((out / "records.json").read_text())
    drone = next(r for p in records for r in p["records"] if r["id"] == "loader_drone")
    assert {f["key"]: f["value"] for f in drone["fields"]}["health"] == "8"

    # C10: the review names no one and nothing.
    review = (out / "review.md").read_text()
    assert "**VALID**" in review and "spoiler-safe" in review
    assert "full-review lantern_wreck" in review
    for secret in ("Oda", "Renn", "drone", "Drone", "bridge", "Bridge", "captain", "core", "Lantern Wreck book"):
        assert secret not in review.replace("The Lantern Wreck (spoiler-safe)", ""), secret

    # Re-estimate: everything cached, nothing to pay.
    again = estimate(ctx, "lantern_wreck")
    assert again.total_usd == 0 and not again.upper_bound, [s for s in again.steps if s.cost_usd]


def test_review_flags_are_redacted_with_page_references(ctx):
    compile_system(ctx)
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    out = ctx.out_dir("lantern_wreck")
    # A flag that survives settling shows with a label and page, never the name.
    flags = json.loads((out / "flags.json").read_text())
    flags.append(
        {
            "book": "lantern_wreck_book",
            "page": 3,
            "record": "oda_renn",
            "kind": "npc",
            "message": "health extracted as 10 vs 12",
        }
    )
    (out / "flags.json").write_text(json.dumps(flags))
    report = reapply_corrections(ctx, "lantern_wreck")
    assert report.graph_valid
    review = (out / "review.md").read_text()
    assert "health extracted as 10 vs 12, lantern_wreck_book p.3" in review
    assert "NPC #" in review and "oda" not in review.lower()


def test_full_review_shows_everything(ctx):
    compile_system(ctx)
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    path = full_review(ctx, "lantern_wreck")
    text = path.read_text()
    assert path.name == "full_review.md"
    assert "Captain Oda Renn" in text and "[gm_only]" in text and "(ADDED by the compiler)" in text
    assert "If lost: Oda keeps a copy" in text
    assert "loader_drone" in text and "health 8" in text


def test_module_corrections_apply_after_compile_and_for_free(ctx):
    compile_system(ctx)
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    out = ctx.out_dir("lantern_wreck")
    (out / "corrections.json").write_text(
        json.dumps([{"target": "npcs.oda_renn.start_attitude", "op": "replace", "value": "neutral", "page": 3}])
    )
    calls = len(ctx.client.cost_log.rows())
    report = reapply_corrections(ctx, "lantern_wreck")
    assert report.graph_valid and report.corrections
    graph = ModuleGraph.model_validate_json((out / "module_graph.json").read_text())
    assert next(n for n in graph.npcs if n.id == "oda_renn").start_attitude == "neutral"
    assert len(ctx.client.cost_log.rows()) == calls


def test_a_changed_prompt_needs_a_new_estimate(ctx):
    compile_system(ctx)
    plan = estimate(ctx, "lantern_wreck")
    (ctx.root / "prompts/codex/module_compile_map.md").write_text("changed")
    with pytest.raises(CodexError, match="changed since this estimate"):
        run(ctx, plan.plan_id)


def test_redactor_registers_every_spelling_of_one_thing():
    from candlelight.codex.module_review import Redactor

    r = Redactor()
    a = r.add("npc", "oda_renn", "Oda Renn")
    b = r.add("npc", "captain_oda", "Oda Renn")  # same NPC, another ID on another page
    assert a == b == "NPC #1"
    assert r("captain_oda and oda_renn met Oda Renn") == "NPC #1 and NPC #1 met NPC #1"


def test_settler_notes_stay_out_of_the_spoiler_safe_review(ctx):
    compile_system(ctx)
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    out = ctx.out_dir("lantern_wreck")
    notes = json.loads((out / "settle_notes.json").read_text())
    assert notes and notes[0]["message"] == "health is 8 on the page"
    assert "health is 8 on the page" not in (out / "review.md").read_text()
    assert "health is 8 on the page" in full_review(ctx, "lantern_wreck").read_text()


def test_settle_is_planned_for_every_page_not_extracted_yet(ctx):
    """C16: before extraction, any page may produce flags, so the settle upper bound covers all pages."""
    compile_system(ctx)
    plan = estimate(ctx, "lantern_wreck")
    settle = next(s for s in plan.steps if s.step == "settle")
    assert settle.pages_to_run == 5 and "upper bound" in settle.note


def test_a_run_refuses_more_settle_calls_than_its_plan(ctx):
    compile_system(ctx)
    plan = estimate(ctx, "lantern_wreck")
    for s in plan.steps:
        if s.step == "settle":
            s.pages_to_run = 0
    path = ctx.out_dir("lantern_wreck") / "plans" / f"{plan.plan_id}.json"
    path.write_text(plan.model_dump_json())
    with pytest.raises(CodexError, match="plan listed 0"):
        run(ctx, plan.plan_id)


def test_module_map_pages_are_extracted_but_art_is_not():
    from candlelight.codex.pipeline import should_extract
    from candlelight.codex.records import PageClassification
    from candlelight.data.models import Book

    module = Book(id="m", title="M", file="m.pdf", role="module")
    rules = Book(id="r", title="R", file="r.pdf", role="core_rules")

    def cls(t, need=False):
        return PageClassification(page_type=t, needs_extraction=need, topics=[], confidence=0.9)

    assert should_extract(cls("map"), module, False)  # a pamphlet sheet: map plus room key
    assert not should_extract(cls("art", True), module, False)
    assert not should_extract(cls("map", True), rules, False)


def test_nothing_extracted_means_no_compile_calls(ctx):
    compile_system(ctx)
    for agent in ("codex_module_extractor", "codex_second_pass"):  # every page reads as empty
        fakes = ctx.root / f"backend/tests/fixtures/fake_responses/{agent}.json"
        data = json.loads(fakes.read_text())
        data["rules"] = []
        fakes.write_text(json.dumps(data))
    report = run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    assert not report.graph_valid and "no records were extracted" in report.graph_errors[0]
    assert not [
        r
        for r in ctx.client.cost_log.rows()
        if r["agent"].startswith("codex_module_") and r["agent"] != "codex_module_extractor"
    ]


def test_anywhere_timers_with_no_node_compile_without_a_repair(ctx):
    """First Ypsilon 14 compile: the rules section left anywhere timers' node empty; that is valid
    (the timers section writes them from m4)."""
    compile_system(ctx)
    fake = ctx.root / "backend/tests/fixtures/fake_responses/codex_module_timers.json"
    data = json.loads(fake.read_text())
    for t in data["default"]["timers"]:
        if t["anywhere"]:
            t["node"] = ""
    fake.write_text(json.dumps(data))
    report = run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    assert report.graph_valid and report.repairs == [], (report.graph_errors, report.repairs)


def test_compiled_room_details_stay_hidden_until_revealed(ctx):
    """C9 rule (2026-12-01): a detail compiled as known ("Mike's old bunk has been cleaned out") is
    made discoverable; the node description stays the first glance."""
    compile_system(ctx)
    fake = ctx.root / "backend/tests/fixtures/fake_responses/codex_module_map.json"
    data = json.loads(fake.read_text())
    hold = next(n for n in data["default"]["nodes"] if n["id"] == "cargo_hold")
    hold["details"][0]["visibility"] = "known"
    fake.write_text(json.dumps(data))
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    graph = ModuleGraph.model_validate_json((ctx.out_dir("lantern_wreck") / "module_graph.json").read_text())
    hold = next(n for n in graph.nodes if n.id == "cargo_hold")
    assert hold.description.visibility == "known"
    assert all(d.visibility != "known" for n in graph.nodes for d in n.details)


def test_sections_after_a_re_run_are_marked_as_an_upper_bound(ctx):
    compile_system(ctx)
    run(ctx, estimate(ctx, "lantern_wreck").plan_id)
    for f in (ctx.cache_dir("lantern_wreck") / "module_map").glob("*.json"):
        f.unlink()
    plan = estimate(ctx, "lantern_wreck")
    steps = {s.step: s for s in plan.steps}
    assert steps["module_map"].note == "" or "upper bound" not in steps["module_map"].note
    assert "reused if the sections before it keep their IDs" in steps["module_npcs"].note
    assert plan.upper_bound


def test_rewording_a_mechanic_or_adding_a_dial_preset_reruns_no_module_section(ctx):
    """m4: the module section key sees the system by IDs and inputs only (it used to hash the
    trigger prose and the dial preset list, so either would have re-paid every Top section)."""
    import shutil

    compile_system(ctx)
    assert run(ctx, estimate(ctx, "lantern_wreck").plan_id).graph_valid
    path = ctx.out_dir("salvage_rules") / "system_schema.json"
    system = json.loads(path.read_text())
    system["mechanics"][0]["trigger"] = "Reworded trigger text."
    path.write_text(json.dumps(system))
    preset = ctx.root / "data/dial_presets/balanced.json"
    shutil.copy(preset, preset.with_name("gritty.json"))
    from candlelight.data.loader import DataStore

    ctx.defs = DataStore(ctx.root / "data", ctx.root / "mods", ctx.root / "prompts", ctx.root).current
    assert "gritty" in ctx.defs.dial_presets
    plan = estimate(ctx, "lantern_wreck")
    module_steps = [s for s in plan.steps if s.step.startswith("module_") and s.step != "module_extract"]
    assert module_steps and all(s.pages_to_run == 0 for s in module_steps), [
        (s.step, s.pages_to_run) for s in module_steps
    ]


def test_sections_cached_under_the_m3_key_are_found_and_migrated(ctx):
    from candlelight.codex.module import compile_base, section_keys, stable_base
    from candlelight.codex.pipeline import StepCache

    compile_system(ctx)
    assert run(ctx, estimate(ctx, "lantern_wreck").plan_id).graph_valid
    cache = StepCache(ctx.cache_dir("lantern_wreck"))
    # Move the map section to the key an m3 run wrote it under, then estimate again.
    from candlelight.codex.module import load_pages, load_system

    pages = load_pages(ctx.out_dir("lantern_wreck"))
    system = load_system(ctx, ctx.manifest("lantern_wreck", "module"))
    base = compile_base(ctx.manifest("lantern_wreck", "module"), system, sorted(ctx.defs.dial_presets), pages)
    new, legacy = section_keys(ctx, base, stable_base(base, system, sorted(ctx.defs.dial_presets)), "map", {})
    assert new != legacy
    cache.path("module_map", new).rename(cache.path("module_map", legacy))
    steps = {s.step: s for s in estimate(ctx, "lantern_wreck").steps}
    assert steps["module_map"].pages_to_run == 0 and cache.path("module_map", new).is_file()
