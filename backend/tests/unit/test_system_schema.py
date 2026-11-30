"""System schema format and semantic validation (C5, C7)."""

from __future__ import annotations

import copy
import json

import pytest
from candlelight.data.expr import Dice, ExprError, names_in, parse_dice, parse_expr
from candlelight.data.system_schema import SystemSchema, check_system_schema
from conftest import REPO

HOMEBREW = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())["system"]


def schema(mutate=None) -> SystemSchema:
    raw = copy.deepcopy(HOMEBREW)
    if mutate:
        mutate(raw)
    return SystemSchema.model_validate(raw)


@pytest.mark.parametrize(
    "text, dice, rng",
    [
        ("d100", Dice(1, 100, 0), (1, 100)),
        ("2d10+25", Dice(2, 10, 25), (27, 45)),
        ("1d10 - 1", Dice(1, 10, -1), (0, 9)),
        ("2d10x10", Dice(2, 10, 0, 10), (20, 200)),
        ("2d10*10+5", Dice(2, 10, 5, 10), (25, 205)),
        ("1d6\u00d7100", Dice(1, 6, 0, 100), (100, 600)),
    ],
)
def test_parse_dice(text, dice, rng):
    assert parse_dice(text) == dice
    assert parse_dice(text).value_range() == rng


def test_zero_based_dice_range():
    assert parse_dice("d100").value_range(zero_based=True) == (0, 99)
    assert parse_dice("1d10").value_range(zero_based=True) == (0, 9)


@pytest.mark.parametrize("bad", ["", "d", "2x10", "d1", "0d6", "d10+", "2d10x", "2d10x0"])
def test_bad_dice(bad):
    with pytest.raises(ExprError):
        parse_dice(bad)


def test_expression_names_and_precedence():
    node = parse_expr("10 + floor(stats.grit / 10) >= 15 and not vars.hold.success")
    assert names_in(node) == [("stats", "grit"), ("vars", "hold", "success")]
    assert parse_expr("1 + 2 * 3").right.op == "*"  # type: ignore[union-attr]


@pytest.mark.parametrize("bad", ["", "1 +", "foo(1)", "(1", "1 2", "stats.grit $ 2", "and"])
def test_bad_expressions(bad):
    with pytest.raises(ExprError):
        parse_expr(bad)


def test_homebrew_schema_is_valid():
    assert check_system_schema(schema(), {"crunchy", "balanced", "story"}) == []


def _err(mutate) -> list[str]:
    return check_system_schema(schema(mutate), {"crunchy", "balanced", "story"})


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda r: r.update(schema_version=99), "re-compile"),
        (lambda r: r["stats"].append(dict(r["stats"][0])), "stats: duplicate id 'grit'"),
        (lambda r: r["stats"][0].update(generation="2d10+90"), "outside 0-100"),
        (lambda r: r["stats"][0].update(generation="2q10"), "not a dice expression"),
        (lambda r: r["stats"][0]["source"].update(book="nope"), "source book 'nope' is not in sources"),
        (lambda r: r["resources"][0].update(max="10 + stats.might"), "unknown stat in 'stats.might'"),
        (
            lambda r: r["mechanics"][0]["steps"][1].update(when="not vars.later.success"),
            "not stored by an earlier step",
        ),
        (lambda r: r["mechanics"][0]["steps"][0].update(resolution="nope"), "unknown resolution 'nope'"),
        (lambda r: r["mechanics"][0]["steps"][2].update(table="nope"), "unknown table 'nope'"),
        (lambda r: r["mechanics"][1]["steps"][0].update(by="0 - input.dmg"), "'input.dmg' is not a declared input"),
        (lambda r: r["mechanics"][1]["steps"][1].update(condition="nope"), "unknown condition 'nope'"),
        (lambda r: r["mechanics"][1]["steps"][0].update(target="resources.fuel"), "target 'resources.fuel'"),
        (lambda r: r["tables"][0]["rows"].pop(1), "gap in rows between 4 and 8"),
        (lambda r: r["tables"][0]["rows"][1].update(low=3), "rows overlap at 3"),
        (lambda r: r["tables"][0]["rows"].pop(), "rows cover 1-9 but 1d10 rolls 1-10"),
        (lambda r: r["resolutions"][0].update(auto_failure=[101]), "auto value 101 outside die range 0-99"),
        (lambda r: r["skills"][2].update(requires_any=["nope"]), "requires unknown skill 'nope'"),
        (lambda r: r["creation"][5]["options"][0].update(grants_skills=["nope"]), "grants unknown skill 'nope'"),
        (lambda r: r["creation"][6].update(value=None), "a derived step needs a value expression"),
        (lambda r: r["action_map"][0].update(mechanic="strain_check"), "needs exactly one of resolution or mechanic"),
        (lambda r: r["action_map"][3].update(mechanic="nope"), "unknown mechanic 'nope'"),
        (lambda r: r.update(crunch_default="silly"), "unknown dial preset 'silly'"),
        (
            lambda r: r["reference_tables"][0]["entries"].append(dict(r["reference_tables"][0]["entries"][0])),
            "duplicate entry 'crates'",
        ),
        (lambda r: r["reference_tables"][0].update(entries=[]), "reference_tables.cover: no entries"),
        (
            lambda r: r["reference_tables"][0]["entries"][2]["effects"][1].update(when="vars.nope.success"),
            "not stored by an earlier step",
        ),
        (lambda r: r["mechanics"][0]["steps"][1].update(when="not vars.hold.sucess"), "is not a result field"),
        (lambda r: r["action_map"].append(dict(r["action_map"][0])), "duplicate intent 'sneak'"),
    ],
)
def test_schema_errors(mutate, expected):
    errors = _err(mutate)
    assert any(expected in e for e in errors), errors


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        schema(lambda r: r["stats"][0].update(genration="2d10"))
