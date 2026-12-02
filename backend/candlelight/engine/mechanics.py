"""E3: run the schema's hard mechanics (flat step lists) against a character sheet. Pure.

Steps: ``roll``, ``check``, ``table``, ``adjust``, ``set``, ``apply_condition``,
``remove_condition``, ``note``. Results stored with ``store_as`` are read by later steps as
``vars.<name>.roll|success|critical|row`` (a bare ``vars.<name>`` is the roll). Values are
clamped to the stat's range or the resource's ``low``..``max``. Table rows and conditions may
carry their own effect steps, run in turn (bounded depth).
"""

from __future__ import annotations

from typing import Any

from candlelight.data.system_schema import Step
from candlelight.engine.dice import Rng
from candlelight.engine.evaluate import Lookup, evaluate_int, truthy
from candlelight.engine.resolve import CheckResult, resolve_check
from candlelight.engine.state import CharacterSheet, Event
from candlelight.engine.world import World

MAX_DEPTH = 4


def sheet_lookup(
    world: World,
    sheet: CharacterSheet,
    inputs: dict[str, float] | None = None,
    local: dict[str, dict[str, float]] | None = None,
    extra: Lookup | None = None,
) -> Lookup:
    inputs = {} if inputs is None else inputs
    local = {} if local is None else local

    def lookup(path: tuple[str, ...]) -> float:
        root = path[0]
        key = path[1] if len(path) > 1 else ""
        if root == "stats":
            return sheet.stats.get(key, 0)
        if root == "saves":
            return sheet.saves.get(key, 0)
        if root == "resources":
            return sheet.resources.get(key, 0)
        if root == "skills":
            return world.skills[key].bonus if key in sheet.skills and key in world.skills else 0
        if root == "conditions":
            return 1 if key in sheet.conditions else 0
        if root == "input":
            return inputs.get(key, 0)
        if root == "vars":
            stored = local.get(key, {})
            return stored.get(path[2] if len(path) > 2 else "roll", 0)
        if extra is not None:
            return extra(path)
        return 0

    return lookup


def resource_max(world: World, sheet: CharacterSheet, resource: str) -> int | None:
    r = world.resources.get(resource)
    if r is None or r.max is None:
        return None
    return evaluate_int(r.max, sheet_lookup(world, sheet))


def resource_start(world: World, sheet: CharacterSheet, resource: str) -> int:
    """A resource's start value now (0 if it has none or it can't be worked out yet)."""
    r = world.resources.get(resource)
    if r is None or not r.start:
        return 0
    try:
        return evaluate_int(r.start, sheet_lookup(world, sheet))
    except Exception:  # noqa: BLE001 - a start that needs values not rolled yet: begin at 0
        return 0


def max_holders(world: World) -> set[str]:
    """Resources that only hold another resource's maximum (e.g. ``max_health`` when health's
    ``max`` is ``resources.max_health``). Sheets fold them into that resource's "value / max"."""
    return {
        r.max.strip().removeprefix("resources.")
        for r in world.system.resources
        if r.max and r.max.strip().startswith("resources.") and r.max.strip()[10:] in world.resources
    }


def _clamp(world: World, sheet: CharacterSheet, root: str, key: str, value: int) -> int:
    if root in ("stats", "saves"):
        d = (world.stats if root == "stats" else world.saves).get(key)
        return max(d.low, min(d.high, value)) if d else value
    if root == "resources":
        r = world.resources.get(key)
        if r is None:
            return value
        hi = resource_max(world, sheet, key)
        value = max(r.low, value)
        return min(hi, value) if hi is not None else value
    return value


def set_value(world: World, sheet: CharacterSheet, target: str, value: int) -> int:
    root, _, key = target.partition(".")
    store: dict[str, int] = getattr(sheet, root)
    store[key] = _clamp(world, sheet, root, key, value)
    return store[key]


def check(
    rng: Rng,
    world: World,
    sheet: CharacterSheet,
    resolution: str,
    target: str,
    skill: str | None = None,
    advantage: int = 0,
    extra: Lookup | None = None,
) -> CheckResult:
    """A player-facing check: ``target`` is an expression (e.g. ``stats.reflex``); a skill the
    character has adds its bonus as ``input.bonus``."""
    lookup = sheet_lookup(world, sheet, extra=extra)
    bonus = world.skills[skill].bonus if skill and skill in sheet.skills and skill in world.skills else 0
    base = evaluate_int(target, lookup)
    result = resolve_check(rng, world.resolutions[resolution], base, bonus, advantage, lookup)
    return result.model_copy(update={"base": base, "bonus": bonus})


def check_label(
    world: World, sheet: CharacterSheet, resolution: str, target: str, skill: str | None = None, advantage: int = 0
) -> str:
    """What the player is rolling against, with the numbers: 'Wits 33 + Rigging 10 = 43, with
    advantage'. An untrained skill is named with +0."""
    lookup = sheet_lookup(world, sheet)
    base = evaluate_int(target, lookup)
    text = f"{world.label(target)} {base}"
    bonus = 0
    if skill and skill in world.skills:
        trained = skill in sheet.skills
        bonus = world.skills[skill].bonus if trained else 0
        text += f" + {world.skills[skill].name} {bonus}" + ("" if trained else " (untrained)")
    res = world.resolutions[resolution]

    def names(path: tuple[str, ...]) -> float:
        return {("input", "target"): base, ("input", "bonus"): bonus}.get(path, lookup(path))

    final = evaluate_int(res.target, names)
    if final != base:
        text += f" = {final}"
    if advantage:
        text += ", with advantage" if advantage > 0 else ", with disadvantage"
    return text


def run_steps(
    rng: Rng,
    world: World,
    sheet: CharacterSheet,
    steps: list[Step],
    events: list[Event],
    inputs: dict[str, float] | None = None,
    depth: int = 0,
    extra: Lookup | None = None,
) -> None:
    """Run steps in order, mutating ``sheet`` (callers pass a copy) and appending events."""
    if depth > MAX_DEPTH:
        events.append(Event(kind="error", text="effects nested too deep; stopped"))
        return
    local: dict[str, dict[str, float]] = {}
    lookup = sheet_lookup(world, sheet, inputs, local, extra)
    for step in steps:
        if not truthy(step.when, lookup):
            continue
        match step.op:
            case "roll":
                r = rng.roll(step.dice, step.zero_based)
                local[step.store_as] = {"roll": r.total}
                events.append(
                    Event(
                        kind="roll",
                        text=f"Rolled {step.dice}: {r.total}",
                        data={"dice": step.dice, "total": r.total, "faces": r.faces},
                    )
                )
            case "check":
                adv = evaluate_int(step.advantage, lookup) if step.advantage else 0
                res = world.resolutions[step.resolution]
                result = resolve_check(rng, res, evaluate_int(step.target, lookup), 0, adv, lookup)
                local[step.store_as] = {
                    "roll": result.roll,
                    "success": int(result.success),
                    "critical": int(result.critical),
                }
                events.append(
                    Event(
                        kind="check",
                        text=f"{res.name} vs {result.target}: {result.roll_text()}, {result.outcome}",
                        data=result.model_dump(),
                    )
                )
            case "table":
                table = world.tables[step.table]
                if step.roll:
                    value = evaluate_int(step.roll, lookup)
                    faces: list[int] = []
                else:
                    r = rng.roll(table.dice, table.zero_based)
                    value, faces = r.total, r.faces
                if step.modifier:
                    value += evaluate_int(step.modifier, lookup)
                lo = min(row.low for row in table.rows)
                hi = max(row.high for row in table.rows)
                value = max(lo, min(hi, value))
                index, row = next((i, row) for i, row in enumerate(table.rows) if row.low <= value <= row.high)
                local[step.store_as] = {"roll": value, "row": index + 1}
                events.append(
                    Event(
                        kind="table",
                        text=f"{table.name} ({value}): {row.result}",
                        data={"table": table.id, "roll": value, "faces": faces, "result": row.result},
                    )
                )
                run_steps(rng, world, sheet, row.effects, events, None, depth + 1, extra)
            case "adjust" | "set":
                root, _, key = step.target.partition(".")
                before = getattr(sheet, root).get(key)
                if before is None:  # a resource not set yet starts from its start value (Android +1 wound)
                    before = resource_start(world, sheet, key) if root == "resources" else 0
                amount = evaluate_int(step.by if step.op == "adjust" else step.value, lookup)
                after = set_value(world, sheet, step.target, before + amount if step.op == "adjust" else amount)
                if after != before:
                    events.append(
                        Event(
                            kind="adjust",
                            text=f"{world.label(step.target)} {before} → {after}",
                            data={"target": step.target, "before": before, "after": after},
                        )
                    )
            case "apply_condition":
                if step.condition not in sheet.conditions:
                    sheet.conditions.append(step.condition)
                    cond = world.conditions[step.condition]
                    events.append(
                        Event(
                            kind="condition",
                            text=f"{cond.name}: {cond.effect}",
                            data={"condition": cond.id, "applied": True},
                        )
                    )
                    run_steps(rng, world, sheet, cond.steps, events, None, depth + 1, extra)
            case "remove_condition":
                if step.condition in sheet.conditions:
                    sheet.conditions.remove(step.condition)
                    events.append(
                        Event(
                            kind="condition",
                            text=f"{world.conditions[step.condition].name} ends",
                            data={"condition": step.condition, "applied": False},
                        )
                    )
            case "note":
                events.append(Event(kind="note", text=step.text))


def run_mechanic(
    rng: Rng,
    world: World,
    sheet: CharacterSheet,
    mechanic: str,
    inputs: dict[str, Any] | None = None,
    extra: Lookup | None = None,
) -> tuple[CharacterSheet, list[Event]]:
    """Run a mechanic on a copy of the sheet. Missing declared inputs count as 0."""
    m = world.mechanics[mechanic]
    sheet = sheet.model_copy(deep=True)
    events: list[Event] = [Event(kind="note", text=m.name, data={"mechanic": m.id})]
    values = {k: float((inputs or {}).get(k, 0)) for k in m.inputs}
    run_steps(rng, world, sheet, m.steps, events, values, extra=extra)
    return sheet, events
