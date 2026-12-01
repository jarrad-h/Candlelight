"""The compiler's structured-output shape ("wire" models) and its conversion to the system schema.

Anthropic structured outputs allow at most 24 optional and 16 union-typed properties per
request, so the model fills a flat shape where every field is required and nothing is a
union: an empty string (or page 0, or an empty list) means "not set", and every step uses one
``WStep`` model whatever its ``op``. ``wire_to_fields`` turns that into ``SystemSchema``
fields, and pydantic then rejects anything malformed, which feeds the compile repair loop.
``schema_to_wire`` goes the other way, for fixtures and the round-trip test.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.data.system_schema import SystemSchema

STEP_OPS = ("roll", "check", "table", "adjust", "set", "apply_condition", "remove_condition", "note")
# Which wire fields each step op uses (the rest must be left empty).
STEP_FIELDS: dict[str, tuple[str, ...]] = {
    "roll": ("dice", "zero_based", "store_as"),
    "check": ("resolution", "target", "advantage", "store_as"),
    "table": ("table", "roll", "modifier", "store_as"),
    "adjust": ("target", "by"),
    "set": ("target", "value"),
    "apply_condition": ("condition",),
    "remove_condition": ("condition",),
    "note": ("text",),
}


class W(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WCite(W):
    book: str = Field(description="Book ID")
    page: int = Field(description="1-based page; 0 if unknown")


class WStep(W):
    op: Literal[STEP_OPS]  # type: ignore[valid-type]
    dice: str = Field(description="roll: dice, e.g. 1d10")
    zero_based: bool = Field(description="roll: faces start at 0")
    store_as: str = Field(description="roll/check/table: name to store the result under")
    resolution: str = Field(description="check: resolution ID")
    target: str = Field(description="check: expression; adjust/set: stats.<id>, saves.<id> or resources.<id>")
    advantage: str = Field(description="check: expression, >0 advantage, <0 disadvantage")
    table: str = Field(description="table: table ID")
    roll: str = Field(description="table: expression replacing the table's dice")
    modifier: str = Field(description="table: expression added to the roll")
    by: str = Field(description="adjust: expression")
    value: str = Field(description="set: expression")
    condition: str = Field(description="apply_condition/remove_condition: condition ID")
    text: str = Field(description="note: the rule in plain words")
    when: str = Field(description="Any op: expression; the step runs only if true")


class WStat(W):
    id: str
    name: str
    description: str
    generation: str = Field(description="Dice rolled at creation, or empty")
    zero_based: bool
    low: int
    high: int
    source: WCite


class WResource(W):
    id: str
    name: str
    description: str
    low: int
    max: str
    start: str
    source: WCite


class WResolution(W):
    id: str
    name: str
    die: str
    zero_based: bool
    method: Literal["roll_under", "roll_under_or_equal", "roll_over", "roll_over_or_equal"]
    target: str
    critical: Literal["none", "doubles", "natural_max", "natural_min", "natural_extremes"]
    auto_success: list[int]
    auto_failure: list[int]
    advantage_dice: int
    notes: str
    source: WCite


class WMechanic(W):
    id: str
    name: str
    trigger: str
    inputs: list[str]
    steps: list[WStep]
    source: WCite


class WCondition(W):
    id: str
    name: str
    effect: str
    steps: list[WStep]
    source: WCite


class WSkill(W):
    id: str
    name: str
    bonus: int
    requires_any: list[str]
    description: str
    source: WCite


class WCreationOption(W):
    id: str
    name: str
    description: str
    effects: list[WStep]
    grants_skills: list[str]


class WCreationStep(W):
    id: str
    name: str
    kind: Literal["roll", "choice", "derived", "text"]
    target: str
    dice: str
    value: str
    table: str
    options: list[WCreationOption]
    choose: int
    text: str
    source: WCite


class WAction(W):
    intent: str
    description: str
    resolution: str = Field(description="Resolution ID, or empty when a mechanic is used")
    target: str
    mechanic: str = Field(description="Mechanic ID, or empty when a resolution is used")
    notes: str
    source: WCite


class CompileOutput(W):
    """C7: what the compiler writes. Tables, items and sources are attached by code from the
    extracted records, so long tables are never re-transcribed by the model."""

    schema_version: ClassVar[int] = 2

    stats: list[WStat]
    saves: list[WStat]
    resources: list[WResource]
    resolutions: list[WResolution]
    mechanics: list[WMechanic]
    conditions: list[WCondition]
    skills: list[WSkill]
    creation: list[WCreationStep]
    action_map: list[WAction]
    crunch_default: str


class CompileCore(W):
    """Compile section 1: stats, saves, resources, resolution, skills and the crunch default."""

    schema_version: ClassVar[int] = 1
    stats: list[WStat]
    saves: list[WStat]
    resources: list[WResource]
    resolutions: list[WResolution]
    skills: list[WSkill]
    crunch_default: str


class CompileMechanics(W):
    """Compile section 2: hard mechanics and conditions."""

    schema_version: ClassVar[int] = 1
    mechanics: list[WMechanic]
    conditions: list[WCondition]


class CompileCreation(W):
    """Compile section 3: character creation and the action map."""

    schema_version: ClassVar[int] = 1
    creation: list[WCreationStep]
    action_map: list[WAction]


# Sections in compile order. Each is one call with its own (small) output schema, because the
# API rejects a single grammar for the whole schema as too large.
COMPILE_SECTIONS: tuple[tuple[str, type[W]], ...] = (
    ("core", CompileCore),
    ("mechanics", CompileMechanics),
    ("creation", CompileCreation),
)


def section_of(error: str) -> str:
    """Which section a validation error belongs to, from its leading path."""
    head = error.split(".", 1)[0].split("[", 1)[0].split(":", 1)[0].strip()
    for name, model in COMPILE_SECTIONS:
        if head in model.model_fields:
            return name
    return "core"


# --- wire -> schema ----------------------------------------------------------------------------

# Fields where "" means "not set" (None in the schema).
_NULLABLE = {
    "generation",
    "when",
    "advantage",
    "roll",
    "modifier",
    "target",
    "dice",
    "value",
    "table",
    "resolution",
    "mechanic",
    "max",
}


def _cite(c: dict) -> dict | None:
    return None if not c or c.get("page", 0) <= 0 else c


def _step(s: dict) -> dict:
    op = s["op"]
    out = {"op": op}
    for key in STEP_FIELDS.get(op, ()):
        value = s.get(key)
        if key in _NULLABLE and value == "":
            continue
        out[key] = value
    if s.get("when"):
        out["when"] = s["when"]
    return out


def _clean(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if k == "source":
            out[k] = _cite(v)
        elif k in ("steps", "effects"):
            out[k] = [_step(s) for s in v]
        elif k == "options":
            out[k] = [_clean(o) for o in v]
        elif k in _NULLABLE and v == "":
            out[k] = None
        else:
            out[k] = v
    return out


def wire_to_fields(out: CompileOutput) -> dict:
    """``SystemSchema`` keyword arguments (minus schema_version, id, name, sources, tables, items)."""
    data = out.model_dump()
    fields = {k: [_clean(x) for x in v] for k, v in data.items() if isinstance(v, list)}
    fields["crunch_default"] = data["crunch_default"]
    return fields


# --- schema -> wire (fixtures, tests) ------------------------------------------------------------


def _wire_step(step: dict) -> dict:
    blank = {f: "" for f in WStep.model_fields if f not in ("op", "zero_based")}
    return {**blank, "zero_based": False, **{k: ("" if v is None else v) for k, v in step.items()}}


def _wire(d: dict, model: type[W]) -> dict:
    out = {}
    for k, v in d.items():
        if k not in model.model_fields:
            continue
        if k == "source":
            out[k] = v if v else {"book": "", "page": 0}
        elif k in ("steps", "effects"):
            out[k] = [_wire_step(s) for s in v]
        elif k == "options":
            out[k] = [_wire(o, WCreationOption) for o in v]
        else:
            out[k] = "" if v is None else v
    return out


def schema_to_wire(schema: SystemSchema) -> dict:
    data = schema.model_dump()
    models = {
        "stats": WStat,
        "saves": WStat,
        "resources": WResource,
        "resolutions": WResolution,
        "mechanics": WMechanic,
        "conditions": WCondition,
        "skills": WSkill,
        "creation": WCreationStep,
        "action_map": WAction,
    }
    wire = {k: [_wire(x, m) for x in data[k]] for k, m in models.items()}
    wire["crunch_default"] = data["crunch_default"]
    return CompileOutput.model_validate(wire).model_dump()
