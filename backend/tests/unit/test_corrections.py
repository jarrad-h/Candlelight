"""C7 corrections overlay: ID-addressed remove / replace / merge, applied after compile."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from candlelight.codex import corrections as corr
from candlelight.data.system_schema import SystemSchema, check_system_schema
from conftest import REPO


@pytest.fixture
def schema() -> SystemSchema:
    data = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())
    return SystemSchema.model_validate(data["system"])


def C(**kw) -> corr.Correction:
    return corr.Correction(**kw)


def test_remove_replace_merge(schema):
    first_stat = schema.stats[0].id
    fixed, applied, errors = corr.apply(
        schema,
        [
            C(target="resources.health", op="merge", value={"description": "fixed"}, page=3, reason="wording"),
            C(target="mechanics.take_damage.steps", op="replace", value=[{"op": "note", "text": "GM applies damage"}]),
            C(target="crunch_default", op="replace", value="story"),
            C(target="items.spare_part", op="replace", value={"name": "Spare part", "cost": 3}),
        ],
    )
    assert errors == [] and len(applied) == 4
    assert "(p.3): wording" in applied[0]
    assert next(r for r in fixed.resources if r.id == "health").description == "fixed"
    assert [s.op for s in next(m for m in fixed.mechanics if m.id == "take_damage").steps] == ["note"]
    assert fixed.crunch_default == "story"
    assert any(i.id == "spare_part" for i in fixed.items)  # replace on a missing entry adds it
    assert schema.stats[0].id == first_stat


def test_bad_corrections_are_reported_and_skipped(schema):
    fixed, applied, errors = corr.apply(
        schema,
        [
            C(target="stats.nope", op="remove"),
            C(target="bogus.x", op="remove"),
            C(target="crunch_default", op="merge", value={}),
            C(target="resources.health", op="replace", value={"name": "Health"}),  # missing required 'start'
        ],
    )
    assert applied == []
    assert any("stats.nope" in e and "no such entry" in e for e in errors)
    assert any("unknown field 'bogus'" in e for e in errors)
    assert any("only be replaced" in e for e in errors)
    assert any("invalid, none applied" in e for e in errors)
    assert fixed == schema


def test_removing_a_referenced_stat_shows_in_validation(schema, tmp_path: Path):
    stat = schema.stats[0].id
    fixed, applied, errors = corr.apply(schema, [C(target=f"stats.{stat}", op="remove")])
    assert applied and not errors
    assert check_system_schema(fixed)  # references to it now fail validation, reported to the run


def test_load_missing_and_malformed(tmp_path: Path):
    assert corr.load(tmp_path / "none.json") == []
    bad = tmp_path / "c.json"
    bad.write_text('[{"target": "stats.x", "op": "delete"}]')
    with pytest.raises(corr.CorrectionsError):
        corr.load(bad)


def test_load_tolerates_a_bom(tmp_path: Path):
    f = tmp_path / "c.json"
    f.write_bytes('﻿[{"target": "crunch_default", "op": "replace", "value": "story"}]'.encode())
    assert corr.load(f)[0].value == "story"
