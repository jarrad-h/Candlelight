"""C5: per-record validation and the two-pass diff (second pass itself arrives with C4 in m3)."""

from __future__ import annotations

from candlelight.codex.records import ExtractedRecord, diff_records, normalise_id, validate_record


def rec(**kw) -> ExtractedRecord:
    base = dict(
        kind="table",
        id="shaken",
        name="Shaken",
        summary="s",
        fields=[],
        dice="1d10",
        zero_based=False,
        rows=[{"low": 1, "high": 5, "result": "a"}, {"low": 6, "high": 10, "result": "b"}],
        source_page=4,
        confidence=0.9,
        entries=[],
    )
    base.update(kw)
    return ExtractedRecord.model_validate(base)


def msgs(flags) -> list[str]:
    return [f.message for f in flags]


def test_good_record_has_no_flags():
    assert validate_record(rec(), "core", 4, 0.7) == []


def test_validation_flags():
    assert "low confidence (0.40)" in msgs(validate_record(rec(confidence=0.4), "core", 4, 0.7))
    assert any("source_page 9" in m for m in msgs(validate_record(rec(source_page=9), "core", 4, 0.7)))
    assert any("not a dice expression" in m for m in msgs(validate_record(rec(dice="ten"), "core", 4, 0.7)))
    assert any(
        "outside 1d10" in m
        for m in msgs(validate_record(rec(rows=[{"low": 0, "high": 9, "result": "x"}]), "core", 4, 0.7))
    )
    assert validate_record(rec(zero_based=True, rows=[{"low": 0, "high": 9, "result": "x"}]), "core", 4, 0.7) == []
    assert "table has no rows" in msgs(validate_record(rec(rows=[]), "core", 4, 0.7))
    assert any("not lowercase snake_case" in m for m in msgs(validate_record(rec(id="Shaken Table"), "core", 4, 0.7)))
    assert "stat record has table rows" in msgs(validate_record(rec(kind="stat"), "core", 4, 0.7))


def test_diff_agreeing_passes():
    assert diff_records([rec()], [rec(id="shaken_table")], "core", 4) == []


def test_diff_flags_disagreements():
    other = rec(dice="1d20", rows=[{"low": 1, "high": 10, "result": "a"}], fields=[{"key": "Hits", "value": "3"}])
    first = rec(fields=[{"key": "hits", "value": "2"}])
    found = msgs(diff_records([first, rec(kind="item", name="Torch")], [other], "core", 14))
    assert "dice extracted as 1d10 vs 1d20" in found
    assert any("table rows differ" in m for m in found)
    assert "hits extracted as 2 vs 3" in found
    assert "found by the first pass only" in found


def test_normalise_id():
    assert normalise_id("Panic Table (d20)") == "panic_table_d20"
    assert normalise_id("20 Questions") == "r_20_questions"


def test_reference_table_needs_entries_and_others_must_not_have_them():
    ref = rec(
        kind="reference_table",
        id="cover",
        dice="",
        rows=[],
        entries=[{"name": "Crates", "fields": [{"key": "armor_points", "value": "5"}]}],
    )
    assert validate_record(ref, "core", 4, 0.7) == []
    assert "reference table has no entries" in msgs(
        validate_record(rec(kind="reference_table", dice="", rows=[]), "core", 4, 0.7)
    )
    assert "table record has reference entries" in msgs(
        validate_record(rec(entries=[{"name": "x", "fields": []}]), "core", 4, 0.7)
    )
