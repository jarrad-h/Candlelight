"""Codex agent outputs (C2, C3, C7) and record validation and diffing (C5).

These pydantic models double as the structured-output schemas sent to the model, so they
avoid recursion, tuples and numeric constraints the API does not support. Each output model
carries a ``schema_version``; bumping it changes every cached step's fingerprint (C15).
"""

from __future__ import annotations

import re
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.codex.wire import CompileCore, CompileCreation, CompileMechanics
from candlelight.data.expr import ExprError, parse_dice

PAGE_TYPES = (
    "rules", "table", "stat_block", "equipment", "creation", "location", "npc",
    "art", "map", "index", "front_matter", "other",
)  # fmt: skip
# Page types that never need extraction, whatever the classifier says.
NO_EXTRACT_TYPES = frozenset({"art", "map", "index", "front_matter"})
# Page types whose image is sent with the text, because layout carries meaning.
IMAGE_TYPES = frozenset({"table", "stat_block", "equipment", "creation"})

RECORD_KINDS = (
    "stat", "save", "resource", "resolution", "mechanic", "table", "reference_table", "item", "skill",
    "condition", "creation_step", "class", "rule",
)  # fmt: skip


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: ClassVar[int] = 2


class PageClassification(Out):
    """C2: what a page holds and whether it needs extraction."""

    page_type: Literal[PAGE_TYPES]  # type: ignore[valid-type]
    needs_extraction: bool
    topics: list[str] = Field(description="A few short topic labels, e.g. 'stress', 'weapons'")
    confidence: float = Field(description="0 to 1")


class FieldValue(Out):
    key: str
    value: str


class RowRecord(Out):
    low: int
    high: int
    result: str


class EntryRecord(Out):
    """One entry of a reference (look-up) table, e.g. a cover type and its armour points."""

    name: str
    fields: list[FieldValue]


class ExtractedRecord(Out):
    """C3: one typed fact from one page. ``rows`` only for rollable tables, ``entries`` only for
    reference tables; ``dice`` for anything rolled."""

    kind: Literal[RECORD_KINDS]  # type: ignore[valid-type]
    id: str = Field(description="lowercase_snake_case, stable across pages (continued tables share it)")
    name: str
    summary: str = Field(description="One or two sentences in your own words; never long quotations")
    fields: list[FieldValue]
    dice: str = Field(description="Dice notation, or empty")
    zero_based: bool
    rows: list[RowRecord]
    entries: list[EntryRecord]
    source_page: int
    confidence: float


class PageExtraction(Out):
    records: list[ExtractedRecord]


class GuidanceSection(Out):
    title: str
    points: list[str] = Field(description="Short paraphrased guidance, one idea each; never quotations")


class NarratorGuidance(Out):
    """m2: a GM guide distilled into paraphrased guidance for the Narrator's cached prefix."""

    sections: list[GuidanceSection]


OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {
    "page_classification": PageClassification,
    "page_extraction": PageExtraction,
    "system_compile_core": CompileCore,
    "system_compile_mechanics": CompileMechanics,
    "system_compile_creation": CompileCreation,
    "narrator_guidance": NarratorGuidance,
}


# --- C5: validation and diff ---------------------------------------------------------------


class Flag(BaseModel):
    """A record that failed validation or disagreed between passes, for the review sheet."""

    model_config = ConfigDict(extra="forbid")
    book: str
    page: int
    record: str
    kind: str
    message: str


_ID_CLEAN = re.compile(r"[^a-z0-9]+")


def normalise_id(text: str) -> str:
    out = _ID_CLEAN.sub("_", text.lower()).strip("_")
    if not out or not out[0].isalpha():
        out = "r_" + out
    return out


def validate_record(rec: ExtractedRecord, book: str, page: int, min_confidence: float) -> list[Flag]:
    """Format and plausibility checks for one extracted record."""
    flags: list[Flag] = []

    def flag(msg: str) -> None:
        flags.append(Flag(book=book, page=page, record=rec.id, kind=rec.kind, message=msg))

    if rec.source_page != page:
        flag(f"source_page {rec.source_page} does not match the page it came from ({page})")
    if not 0 <= rec.confidence <= 1:
        flag(f"confidence {rec.confidence} is outside 0-1")
    elif rec.confidence < min_confidence:
        flag(f"low confidence ({rec.confidence:.2f})")
    if normalise_id(rec.id) != rec.id:
        flag(f"id '{rec.id}' is not lowercase snake_case")

    dice_range = None
    if rec.dice:
        try:
            dice_range = parse_dice(rec.dice).value_range(rec.zero_based)
        except ExprError as e:
            flag(str(e))

    if rec.kind == "table":
        if not rec.rows:
            flag("table has no rows")
        elif dice_range is None and not rec.dice:
            flag("table has no dice")
        for row in rec.rows:
            if row.low > row.high:
                flag(f"row {row.low}-{row.high} is reversed")
            if dice_range and not (dice_range[0] <= row.low and row.high <= dice_range[1]):
                flag(f"row {row.low}-{row.high} is outside {rec.dice} ({dice_range[0]}-{dice_range[1]})")
    elif rec.rows:
        flag(f"{rec.kind} record has table rows")
    if rec.kind == "reference_table":
        if not rec.entries:
            flag("reference table has no entries")
    elif rec.entries:
        flag(f"{rec.kind} record has reference entries")

    if rec.kind in ("stat", "save"):
        values = {f.key: f.value for f in rec.fields}
        if not rec.dice and not values:
            flag(f"{rec.kind} has neither generation dice nor fields")
    return flags


def _record_key(rec: ExtractedRecord) -> tuple[str, str]:
    return (rec.kind, normalise_id(rec.name))


def diff_records(first: list[ExtractedRecord], second: list[ExtractedRecord], book: str, page: int) -> list[Flag]:
    """C5: compare two independent extraction passes of the same page. The second pass
    (C4, Small, different prompt) arrives in m3; this is built and fixture-tested now."""
    flags: list[Flag] = []
    a = {_record_key(r): r for r in first}
    b = {_record_key(r): r for r in second}

    def flag(rec: ExtractedRecord, msg: str) -> None:
        flags.append(Flag(book=book, page=page, record=rec.id, kind=rec.kind, message=msg))

    for key in sorted(a.keys() - b.keys()):
        flag(a[key], "found by the first pass only")
    for key in sorted(b.keys() - a.keys()):
        flag(b[key], "found by the second pass only")
    for key in sorted(a.keys() & b.keys()):
        ra, rb = a[key], b[key]
        if (ra.dice or "").replace(" ", "").lower() != (rb.dice or "").replace(" ", "").lower():
            flag(ra, f"dice extracted as {ra.dice} vs {rb.dice}")
        if ra.zero_based != rb.zero_based:
            flag(ra, "passes disagree on zero-based dice")
        rows_a = [(r.low, r.high) for r in ra.rows]
        rows_b = [(r.low, r.high) for r in rb.rows]
        if rows_a != rows_b:
            flag(ra, f"table rows differ ({len(rows_a)} vs {len(rows_b)} rows or different ranges)")
        fa = {f.key.lower(): f.value.strip() for f in ra.fields}
        fb = {f.key.lower(): f.value.strip() for f in rb.fields}
        for k in sorted(fa.keys() & fb.keys()):
            if fa[k] != fb[k]:
                flag(ra, f"{k} extracted as {fa[k]} vs {fb[k]}")
    return flags
