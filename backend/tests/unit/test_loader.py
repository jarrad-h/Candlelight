"""Data loader rules (data requirements, D7): one broken fixture per rule, mods, hot reload."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from candlelight.data.loader import DataError, DataStore, load_definitions, load_repo_definitions
from conftest import FIXTURES, build_tree

BROKEN = sorted(p for p in (FIXTURES / "loader" / "broken").iterdir() if p.is_dir())


def load(tree: Path, mods: bool = True):
    return load_definitions(tree / "data", tree / "mods" if mods else None, tree / "prompts", tree)


def test_good_fixture_loads(good_tree: Path):
    defs = load(good_tree)
    assert set(defs.tiers) == {"small", "mid"}
    assert defs.agents["test_agent"].tier == "small"
    assert defs.game.ingest_cap_usd == 10.0
    assert defs.sources["test_module"].system == "test_system"


def test_repo_data_loads():
    defs = load_repo_definitions()
    assert {"small", "mid", "top"} <= set(defs.tiers)
    assert "mothership" in defs.sources
    assert "derelict_station" in defs.scenarios


@pytest.mark.parametrize("case", BROKEN, ids=[p.name for p in BROKEN])
def test_broken_fixture_is_rejected(case: Path, tmp_path: Path):
    tree = build_tree(tmp_path / "tree", case)
    expected = (case / "expect.txt").read_text(encoding="utf-8").strip()
    with pytest.raises(DataError) as exc:
        load(tree)
    assert any(expected in e for e in exc.value.errors), exc.value.errors


def test_every_error_is_reported_at_once(tmp_path: Path):
    broken = FIXTURES / "loader" / "broken"
    tree = build_tree(tmp_path / "tree", broken / "unknown_field", broken / "missing_prompt")
    with pytest.raises(DataError) as exc:
        load(tree)
    assert len(exc.value.errors) >= 2


def test_mod_replaces_definition_and_merges_game(tmp_path: Path):
    tree = build_tree(tmp_path / "tree", FIXTURES / "loader" / "mod")
    defs = load(tree)
    assert defs.tiers["small"].model == "model-small-modded"
    assert defs.origins["tiers/small"] == "mods/tiers/small.json"
    assert defs.game.ingest_cap_usd == 2.0  # from mods/game.json
    assert defs.game.spend_cap_usd == 5.0  # untouched data/game.json field


def test_mod_replaces_whole_file_not_fields(tmp_path: Path):
    tree = build_tree(tmp_path / "tree")
    (tree / "mods" / "tiers").mkdir(parents=True)
    (tree / "mods" / "tiers" / "small.json").write_text(json.dumps({"model": "only-model"}))
    with pytest.raises(DataError) as exc:
        load(tree)
    assert any("mods/tiers/small.json: provider: Field required" in e for e in exc.value.errors)


def test_failed_reload_keeps_old_data(good_tree: Path):
    store = DataStore(good_tree / "data", good_tree / "mods", good_tree / "prompts", good_tree)
    tier_file = good_tree / "data" / "tiers" / "small.json"
    data = json.loads(tier_file.read_text())
    tier_file.write_text(json.dumps({**data, "modle": "typo"}))
    errors = store.reload()
    assert errors and "unknown field" in errors[0]
    assert store.current.tiers["small"].model == "model-small-a"

    tier_file.write_text(json.dumps({**data, "model": "model-small-b"}))
    assert store.reload() == []
    assert store.current.tiers["small"].model == "model-small-b"
