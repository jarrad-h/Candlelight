"""Codex agent outputs (C2, C3, C7) and record validation and diffing (C5).

These pydantic models double as the structured-output schemas sent to the model, so they
avoid recursion, tuples and numeric constraints the API does not support. Each output model
carries a ``schema_version``; bumping it changes every cached step's fingerprint (C15).
"""

from __future__ import annotations

import re
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.codex.module_wire import CompileClues, CompileMap, CompileNpcs, CompileRules, CompileTimers
from candlelight.codex.wire import CompileActions, CompileCore, CompileCreation, CompileGear, CompileMechanics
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


# --- m3: module records (C3 for modules, C4 second pass, C6 settle) --------------------------

MODULE_RECORD_KINDS = (
    "location", "npc", "clue", "hazard", "timer", "event", "ending", "item", "table", "background", "other",
)  # fmt: skip
# What the second pass (C4) re-reads: kinds that carry numbers an engine enforces.
NUMBER_KINDS = ("stat_block", "table", "number")


class ModuleRecord(Out):
    """C3 for a module page: one location, NPC, clue, hazard, ... with its numbers in ``fields``."""

    kind: Literal[MODULE_RECORD_KINDS]  # type: ignore[valid-type]
    id: str = Field(description="lowercase_snake_case, stable across pages (an NPC on two pages shares it)")
    name: str
    summary: str = Field(description="One or two sentences in your own words")
    details: list[str] = Field(description="Paraphrased points a GM needs (layout, what is here, what it means)")
    secret: bool = Field(description="true if players should only learn this by discovering it")
    fields: list[FieldValue] = Field(description="Numbers and short values: health, damage, turns, exits")
    dice: str = Field(description="Dice notation, or empty")
    zero_based: bool
    rows: list[RowRecord]
    source_page: int
    confidence: float


class ModulePageExtraction(Out):
    records: list[ModuleRecord]


class NumberRecord(Out):
    """C4: the second pass reads only numbers: stat blocks, tables and key values."""

    kind: Literal[NUMBER_KINDS]  # type: ignore[valid-type]
    name: str = Field(description="The name as printed (an NPC, creature, table or hazard)")
    fields: list[FieldValue] = Field(description="Each number with a short key, as printed")
    dice: str
    rows: list[RowRecord]
    source_page: int


class NumbersExtraction(Out):
    records: list[NumberRecord]


class SettledRecord(Out):
    id: str = Field(description="The first-pass record ID")
    resolved: bool = Field(description="false if the page itself is unclear")
    note: str = Field(description="What was wrong, briefly, without quoting the book")
    record: ModuleRecord


class SettleOutput(Out):
    """C6: disputed records re-read from the page image."""

    records: list[SettledRecord]


OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {
    "page_classification": PageClassification,
    "page_extraction": PageExtraction,
    "system_compile_core": CompileCore,
    "system_compile_mechanics": CompileMechanics,
    "system_compile_creation": CompileCreation,
    "system_compile_gear": CompileGear,
    "system_compile_actions": CompileActions,
    "narrator_guidance": NarratorGuidance,
    "module_page_extraction": ModulePageExtraction,
    "numbers_extraction": NumbersExtraction,
    "settle_output": SettleOutput,
    "module_compile_map": CompileMap,
    "module_compile_npcs": CompileNpcs,
    "module_compile_clues": CompileClues,
    "module_compile_rules": CompileRules,
    "module_compile_timers": CompileTimers,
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


_DIGITS = re.compile(r"\d")


def _numeric_fields(fields: list[FieldValue]) -> dict[str, str]:
    return {normalise_id(f.key): f.value.replace(" ", "").lower() for f in fields if _DIGITS.search(f.value)}


def diff_numbers(first: list[ModuleRecord], second: list[NumberRecord], book: str, page: int) -> list[Flag]:
    """C4/C5 for modules: compare the first pass's numbers with the numbers-only second pass.
    Records match by name. A first-pass record with numbers the second pass did not find, a number
    read differently, or a stat block only the second pass found, is flagged for settling (C6)."""
    flags: list[Flag] = []
    by_name = {normalise_id(r.name): r for r in first}
    by_id = {r.id: r for r in first}
    seen: set[str] = set()
    for nr in second:
        key = normalise_id(nr.name)
        rec = by_name.get(key) or by_id.get(key)
        if rec is None:
            if nr.fields or nr.rows:
                flags.append(
                    Flag(book=book, page=page, record=key, kind=nr.kind, message="found by the second pass only")
                )
            continue
        seen.add(rec.id)

        def flag(msg: str, rec: ModuleRecord = rec) -> None:
            flags.append(Flag(book=book, page=page, record=rec.id, kind=rec.kind, message=msg))

        fa, fb = _numeric_fields(rec.fields), _numeric_fields(nr.fields)
        for k in sorted(fa.keys() & fb.keys()):
            if fa[k] != fb[k]:
                flag(f"{k} extracted as {fa[k]} vs {fb[k]}")
        for k in sorted(fb.keys() - fa.keys()):
            flag(f"{k} found by the second pass only ({fb[k]})")
        if (rec.dice or nr.dice) and rec.dice.replace(" ", "").lower() != nr.dice.replace(" ", "").lower():
            flag(f"dice extracted as {rec.dice or '-'} vs {nr.dice or '-'}")
        if rec.rows or nr.rows:
            ra = [(r.low, r.high) for r in rec.rows]
            rb = [(r.low, r.high) for r in nr.rows]
            if ra != rb:
                flag(f"table rows differ ({len(ra)} vs {len(rb)} rows or different ranges)")
    for rec in first:
        if rec.id not in seen and (_numeric_fields(rec.fields) or rec.rows):
            flags.append(
                Flag(
                    book=book,
                    page=page,
                    record=rec.id,
                    kind=rec.kind,
                    message="numbers not confirmed by the second pass",
                )
            )
    return flags


def validate_module_record(rec: ModuleRecord, book: str, page: int, min_confidence: float) -> list[Flag]:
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
    if rec.dice:
        try:
            lo, hi = parse_dice(rec.dice).value_range(rec.zero_based)
            for row in rec.rows:
                if not (lo <= row.low <= row.high <= hi):
                    flag(f"row {row.low}-{row.high} is outside {rec.dice} ({lo}-{hi})")
        except ExprError as e:
            flag(str(e))
    elif rec.rows:
        flag("table has rows but no dice")
    return flags
