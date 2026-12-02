"""Compiled system schema (C7): a game system's stats, rules and tables as data.

The engine (m2) runs these shapes without system-specific code, so Mothership's numbers
live in ``library/compiled/`` and a homebrew test system lives in ``data/scenarios/``.

Mechanics are flat lists of steps (no recursion, so the shape also works as a model
structured-output schema). A step may carry ``when``, an expression over earlier results.
Richer rules extend this by adding step ``op`` values or optional fields and bumping
``SCHEMA_VERSION``; existing files stay readable until a re-compile.

Expression names (see ``expr.py``): ``stats.<id>``, ``saves.<id>``, ``resources.<id>``,
``skills.<id>`` (the skill's bonus if the character has it, else 0), ``conditions.<id>``
(1 if applied), ``input.<name>`` (declared on the mechanic) and ``vars.<store_as>[.field]``
(a result stored by an earlier step). Check results expose ``.roll``, ``.success`` and
``.critical``; roll and table results expose ``.roll`` (tables also ``.row``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.data.expr import ExprError, names_in, parse_dice, parse_expr

SCHEMA_VERSION = 1

ID_PATTERN = r"^[a-z][a-z0-9_]*$"
Id = Annotated[str, Field(pattern=ID_PATTERN)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cite(Strict):
    """Where a rule came from: a book ID from ``sources`` and a 1-based page."""

    book: Id
    page: int = Field(ge=1)


class SourceBook(Strict):
    id: Id
    title: str
    role: Literal["core_rules", "tables", "gm_guide", "creation_sheet", "module", "homebrew"]


class StatDef(Strict):
    """A stat or save. ``generation`` is a dice expression rolled at creation, if any."""

    id: Id
    name: str
    description: str = ""
    generation: str | None = None
    zero_based: bool = False
    low: int
    high: int
    source: Cite | None = None


class ResourceDef(Strict):
    """A tracked pool such as health, wounds or stress. ``max`` and ``start`` are expressions;
    no ``max`` means the pool has no upper limit (credits, for example)."""

    id: Id
    name: str
    description: str = ""
    low: int = 0
    max: str | None = None
    start: str
    source: Cite | None = None


class Resolution(Strict):
    """How a check resolves: roll ``die`` and compare with ``target`` (an expression)."""

    id: Id
    name: str
    die: str
    zero_based: bool = False
    method: Literal["roll_under", "roll_under_or_equal", "roll_over", "roll_over_or_equal"]
    target: str
    critical: Literal["none", "doubles", "natural_max", "natural_min", "natural_extremes"] = "none"
    auto_success: list[int] = Field(default_factory=list)
    auto_failure: list[int] = Field(default_factory=list)
    advantage_dice: int = Field(2, ge=1, description="Dice rolled with advantage or disadvantage")
    notes: str = ""
    source: Cite | None = None


# --- steps -------------------------------------------------------------------------------


class RollStep(Strict):
    op: Literal["roll"]
    dice: str
    zero_based: bool = False
    store_as: Id
    when: str | None = None


class CheckStep(Strict):
    op: Literal["check"]
    resolution: Id
    target: str
    advantage: str | None = Field(None, description="Expression: >0 advantage, <0 disadvantage")
    store_as: Id
    when: str | None = None


class TableStep(Strict):
    op: Literal["table"]
    table: Id
    roll: str | None = Field(None, description="Expression for the roll; omitted = roll the table's dice")
    modifier: str | None = None
    store_as: Id
    when: str | None = None


class AdjustStep(Strict):
    op: Literal["adjust"]
    target: str = Field(description="stats.<id>, saves.<id> or resources.<id>")
    by: str
    when: str | None = None


class SetStep(Strict):
    op: Literal["set"]
    target: str
    value: str
    when: str | None = None


class ConditionStep(Strict):
    op: Literal["apply_condition", "remove_condition"]
    condition: Id
    when: str | None = None


class NoteStep(Strict):
    """A rule the GM adjudicates in prose; recorded so it is shown, not silently dropped."""

    op: Literal["note"]
    text: str
    when: str | None = None


Step = Annotated[
    RollStep | CheckStep | TableStep | AdjustStep | SetStep | ConditionStep | NoteStep,
    Field(discriminator="op"),
]
STORING_OPS = ("roll", "check", "table")


class Mechanic(Strict):
    """A hard mechanic (panic, wounds, death...) as ordered steps."""

    id: Id
    name: str
    trigger: str = Field(description="When the mechanic applies, in plain words")
    inputs: list[Id] = Field(default_factory=list)
    steps: list[Step]
    source: Cite | None = None


class TableRow(Strict):
    low: int
    high: int
    result: str
    effects: list[Step] = Field(default_factory=list)
    grants_items: list[Id] = Field(default_factory=list, description="V9: items this row gives in creation")
    loose_items: list[str] = Field(
        default_factory=list, description="V9: gear this row gives that isn't in the item list (a pet, a keepsake)"
    )


class Table(Strict):
    id: Id
    name: str
    dice: str
    zero_based: bool = False
    rows: list[TableRow]
    source: Cite | None = None


class KeyValue(Strict):
    key: str
    value: str


class ReferenceEntry(Strict):
    """One entry of a look-up table: its values as key/value fields, and optional effects as steps."""

    id: Id
    name: str
    description: str = ""
    fields: list[KeyValue] = Field(default_factory=list)
    effects: list[Step] = Field(default_factory=list)


class ReferenceTable(Strict):
    """A table you look things up in rather than roll on (cover types, radiation levels, services)."""

    id: Id
    name: str
    entries: list[ReferenceEntry]
    source: Cite | None = None


class ConditionDef(Strict):
    id: Id
    name: str
    effect: str
    steps: list[Step] = Field(default_factory=list)
    source: Cite | None = None


class SkillDef(Strict):
    id: Id
    name: str
    bonus: int
    requires_any: list[Id] = Field(default_factory=list, description="Prerequisite skills (any one)")
    description: str = ""
    source: Cite | None = None


class ItemDef(Strict):
    id: Id
    name: str
    category: str = ""
    cost: int | None = None
    fields: list[KeyValue] = Field(default_factory=list)
    description: str = ""
    source: Cite | None = None


class CreationOption(Strict):
    id: Id
    name: str
    description: str = ""
    effects: list[Step] = Field(default_factory=list)
    grants_skills: list[Id] = Field(default_factory=list)
    grants_items: list[Id] = Field(default_factory=list, description="V9: starting gear (item IDs)")
    loose_items: list[str] = Field(default_factory=list, description="V9: gear not in the item list, by name")


class CreationStep(Strict):
    """One step of character creation: a roll, a choice, a derived value or a text note."""

    id: Id
    name: str
    kind: Literal["roll", "choice", "derived", "text"]
    target: str | None = Field(None, description="stats.<id>, saves.<id>, resources.<id> or a sheet field")
    dice: str | None = None
    value: str | None = Field(None, description="Expression for derived values")
    table: Id | None = None
    options: list[CreationOption] = Field(default_factory=list)
    choose: int = 1
    text: str = ""
    grants_items: list[Id] = Field(default_factory=list, description="V9: gear everyone gets at this step")
    loose_items: list[str] = Field(default_factory=list, description="V9: gear not in the item list, by name")
    when: str | None = Field(
        None,
        description="E4 (playtest 2026-12-01): the step runs only if true, e.g. 'choices.choose_class.android'; "
        "otherwise it is skipped",
    )
    source: Cite | None = None


class ActionMapping(Strict):
    """Maps a player intent to the mechanic or check that resolves it (used by H5)."""

    intent: Id
    description: str
    resolution: Id | None = None
    target: str | None = None
    mechanic: Id | None = None
    notes: str = ""
    source: Cite | None = None


class SystemSchema(Strict):
    schema_version: int
    id: Id
    name: str
    sources: list[SourceBook]
    stats: list[StatDef]
    saves: list[StatDef] = Field(default_factory=list)
    resources: list[ResourceDef] = Field(default_factory=list)
    resolutions: list[Resolution]
    mechanics: list[Mechanic] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    reference_tables: list[ReferenceTable] = Field(default_factory=list)
    conditions: list[ConditionDef] = Field(default_factory=list)
    skills: list[SkillDef] = Field(default_factory=list)
    items: list[ItemDef] = Field(default_factory=list)
    creation: list[CreationStep] = Field(default_factory=list)
    action_map: list[ActionMapping] = Field(default_factory=list)
    crunch_default: Id = "balanced"


# --- semantic validation (C5, C7) --------------------------------------------------------

ROOTS_WITH_IDS = ("stats", "saves", "resources", "skills", "conditions")
# Fields each storing step exposes as vars.<store_as>.<field>.
VAR_FIELDS = {"roll": ("roll",), "check": ("roll", "success", "critical"), "table": ("roll", "row")}
SET_TARGET_ROOTS = ("stats", "saves", "resources")


def check_system_schema(schema: SystemSchema, dial_presets: set[str] | None = None) -> list[str]:
    """Every problem a valid-by-type schema can still have. Empty list = valid."""
    errors: list[str] = []
    err = errors.append

    if schema.schema_version != SCHEMA_VERSION:
        err(f"schema_version {schema.schema_version} != {SCHEMA_VERSION}: re-compile with `codex estimate`")

    ids: dict[str, set[str]] = {}
    for kind in (
        "sources",
        "stats",
        "saves",
        "resources",
        "resolutions",
        "mechanics",
        "tables",
        "reference_tables",
        "conditions",
        "skills",
        "items",
        "creation",
    ):
        seen: set[str] = set()
        for entry in getattr(schema, kind):
            if entry.id in seen:
                err(f"{kind}: duplicate id '{entry.id}'")
            seen.add(entry.id)
        ids[kind] = seen
    books = ids["sources"]

    def cite(where: str, source: Cite | None) -> None:
        if source is not None and source.book not in books:
            err(f"{where}: source book '{source.book}' is not in sources")

    def dice(where: str, text: str | None) -> None:
        if text is None:
            return
        try:
            parse_dice(text)
        except ExprError as e:
            err(f"{where}: {e}")

    def expr(
        where: str, text: str | None, local_vars: dict[str, str], inputs: set[str], choices: dict | None = None
    ) -> None:
        if text is None:
            return
        try:
            node = parse_expr(text)
        except ExprError as e:
            err(f"{where}: {e}")
            return
        for path in names_in(node):
            root = path[0]
            if root in ROOTS_WITH_IDS:
                if len(path) != 2 or path[1] not in ids[root]:
                    err(f"{where}: unknown {root[:-1]} in '{'.'.join(path)}'")
            elif root == "vars":
                if len(path) < 2 or path[1] not in local_vars:
                    err(f"{where}: '{'.'.join(path)}' is not stored by an earlier step")
                elif len(path) > 3 or (len(path) == 3 and path[2] not in VAR_FIELDS[local_vars[path[1]]]):
                    fields = ", ".join(VAR_FIELDS[local_vars[path[1]]])
                    err(f"{where}: '{'.'.join(path)}' is not a result field (a {local_vars[path[1]]} has {fields})")
            elif root == "input":
                if len(path) != 2 or path[1] not in inputs:
                    err(f"{where}: '{'.'.join(path)}' is not a declared input")
            elif root == "choices" and choices is not None:
                if len(path) != 3 or path[1] not in choices or path[2] not in choices[path[1]]:
                    err(f"{where}: '{'.'.join(path)}' is not an option of an earlier choice step")
            else:
                err(f"{where}: unknown name '{'.'.join(path)}'")

    def target(where: str, text: str | None) -> None:
        if text is None:
            return
        parts = text.split(".")
        if len(parts) != 2 or parts[0] not in SET_TARGET_ROOTS or parts[1] not in ids[parts[0]]:
            err(f"{where}: target '{text}' must be stats.<id>, saves.<id> or resources.<id> that exists")

    def steps(where: str, step_list: list, local_vars: dict[str, str], inputs: set[str]) -> None:
        local = dict(local_vars)
        for i, step in enumerate(step_list):
            at = f"{where}.steps[{i}]"
            expr(f"{at}.when", step.when, local, inputs)
            match step.op:
                case "roll":
                    dice(at, step.dice)
                case "check":
                    if step.resolution not in ids["resolutions"]:
                        err(f"{at}: unknown resolution '{step.resolution}'")
                    expr(f"{at}.target", step.target, local, inputs)
                    expr(f"{at}.advantage", step.advantage, local, inputs)
                case "table":
                    if step.table not in ids["tables"]:
                        err(f"{at}: unknown table '{step.table}'")
                    expr(f"{at}.roll", step.roll, local, inputs)
                    expr(f"{at}.modifier", step.modifier, local, inputs)
                case "adjust":
                    target(at, step.target)
                    expr(f"{at}.by", step.by, local, inputs)
                case "set":
                    target(at, step.target)
                    expr(f"{at}.value", step.value, local, inputs)
                case "apply_condition" | "remove_condition":
                    if step.condition not in ids["conditions"]:
                        err(f"{at}: unknown condition '{step.condition}'")
            if step.op in STORING_OPS:
                local[step.store_as] = step.op

    for kind in ("stats", "saves"):
        for s in getattr(schema, kind):
            at = f"{kind}.{s.id}"
            cite(at, s.source)
            if s.low > s.high:
                err(f"{at}: low {s.low} > high {s.high}")
            if s.generation:
                try:
                    lo, hi = parse_dice(s.generation).value_range(s.zero_based)
                    if lo < s.low or hi > s.high:
                        err(f"{at}: generation {s.generation} gives {lo}-{hi}, outside {s.low}-{s.high}")
                except ExprError as e:
                    err(f"{at}: {e}")

    for r in schema.resources:
        at = f"resources.{r.id}"
        cite(at, r.source)
        expr(f"{at}.max", r.max, {}, set())
        expr(f"{at}.start", r.start, {}, set())

    for res in schema.resolutions:
        at = f"resolutions.{res.id}"
        cite(at, res.source)
        dice(at, res.die)
        expr(f"{at}.target", res.target, {}, {"target", "bonus"})
        try:
            lo, hi = parse_dice(res.die).value_range(res.zero_based)
            for v in res.auto_success + res.auto_failure:
                if not lo <= v <= hi:
                    err(f"{at}: auto value {v} outside die range {lo}-{hi}")
        except ExprError:
            pass

    for t in schema.tables:
        at = f"tables.{t.id}"
        cite(at, t.source)
        try:
            lo, hi = parse_dice(t.dice).value_range(t.zero_based)
        except ExprError as e:
            err(f"{at}: {e}")
            continue
        if not t.rows:
            err(f"{at}: no rows")
            continue
        covered: list[tuple[int, int]] = sorted((row.low, row.high) for row in t.rows)
        for row in t.rows:
            if row.low > row.high:
                err(f"{at}: row {row.low}-{row.high} is reversed")
        for (_, a_hi), (b_lo, _) in zip(covered, covered[1:], strict=False):
            if b_lo <= a_hi:
                err(f"{at}: rows overlap at {b_lo}")
            elif b_lo > a_hi + 1:
                err(f"{at}: gap in rows between {a_hi} and {b_lo}")
        if covered[0][0] > lo or covered[-1][1] < hi:
            err(f"{at}: rows cover {covered[0][0]}-{covered[-1][1]} but {t.dice} rolls {lo}-{hi}")
        for j, row in enumerate(t.rows):
            steps(f"{at}.rows[{j}]", row.effects, {}, set())
            for item in row.grants_items:
                if item not in ids["items"]:
                    err(f"{at}.rows[{j}]: grants unknown item '{item}'")

    for rt in schema.reference_tables:
        at = f"reference_tables.{rt.id}"
        cite(at, rt.source)
        if not rt.entries:
            err(f"{at}: no entries")
        seen_entries: set[str] = set()
        for entry in rt.entries:
            if entry.id in seen_entries:
                err(f"{at}: duplicate entry '{entry.id}'")
            seen_entries.add(entry.id)
            steps(f"{at}.{entry.id}", entry.effects, {}, set())

    for m in schema.mechanics:
        at = f"mechanics.{m.id}"
        cite(at, m.source)
        if not m.steps:
            err(f"{at}: no steps")
        steps(at, m.steps, {}, set(m.inputs))

    for c in schema.conditions:
        cite(f"conditions.{c.id}", c.source)
        steps(f"conditions.{c.id}", c.steps, {}, set())

    for s in schema.skills:
        cite(f"skills.{s.id}", s.source)
        for req in s.requires_any:
            if req not in ids["skills"]:
                err(f"skills.{s.id}: requires unknown skill '{req}'")

    for item in schema.items:
        cite(f"items.{item.id}", item.source)

    earlier_choices: dict[str, set[str]] = {}
    for c in schema.creation:
        at = f"creation.{c.id}"
        cite(at, c.source)
        dice(at, c.dice)
        expr(f"{at}.value", c.value, {}, set())
        expr(f"{at}.when", c.when, {}, set(), earlier_choices)
        if c.kind == "choice":
            earlier_choices[c.id] = {o.id for o in c.options}
        if c.table is not None and c.table not in ids["tables"]:
            err(f"{at}: unknown table '{c.table}'")
        if c.kind == "roll" and not (c.dice or c.table):
            err(f"{at}: a roll step needs dice or a table")
        if c.kind == "derived" and not c.value:
            err(f"{at}: a derived step needs a value expression")
        if c.kind == "choice" and not c.options:
            err(f"{at}: a choice step needs options")
        if c.target is not None and c.target.split(".")[0] in SET_TARGET_ROOTS:
            target(at, c.target)
        for opt in c.options:
            steps(f"{at}.options.{opt.id}", opt.effects, {}, set())
            for sk in opt.grants_skills:
                if sk not in ids["skills"]:
                    err(f"{at}.options.{opt.id}: grants unknown skill '{sk}'")
            for item in opt.grants_items:
                if item not in ids["items"]:
                    err(f"{at}.options.{opt.id}: grants unknown item '{item}'")
        for item in c.grants_items:
            if item not in ids["items"]:
                err(f"{at}: grants unknown item '{item}'")

    intents: set[str] = set()
    for i, a in enumerate(schema.action_map):
        at = f"action_map[{i}] ({a.intent})"
        if a.intent in intents:
            err(f"{at}: duplicate intent '{a.intent}'")
        intents.add(a.intent)
        cite(at, a.source)
        if (a.resolution is None) == (a.mechanic is None):
            err(f"{at}: needs exactly one of resolution or mechanic")
        if a.resolution is not None and a.resolution not in ids["resolutions"]:
            err(f"{at}: unknown resolution '{a.resolution}'")
        if a.mechanic is not None and a.mechanic not in ids["mechanics"]:
            err(f"{at}: unknown mechanic '{a.mechanic}'")
        expr(f"{at}.target", a.target, {}, set())

    if dial_presets is not None and schema.crunch_default not in dial_presets:
        err(f"crunch_default: unknown dial preset '{schema.crunch_default}'")

    return errors
