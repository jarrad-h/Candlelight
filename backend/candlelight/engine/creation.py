"""E4: character creation from the schema's creation procedure. Pure.

Steps run in order. ``roll`` steps roll dice (or a table) into their target; ``choice`` steps take
``choose`` option IDs and apply their effects and skills; ``derived`` steps evaluate their value
expression and run on their own; ``text`` steps are read and continued. When the last step is
done, resources without a value get their ``start`` expression, and the character enters the
module's start node.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from candlelight.data.system_schema import CreationStep
from candlelight.engine.evaluate import evaluate_int, truthy
from candlelight.engine.game import _rng, _store_rng, enter_node
from candlelight.engine.mechanics import run_steps, set_value, sheet_lookup
from candlelight.engine.state import Event, GameState, ItemStack
from candlelight.engine.world import World

SET_ROOTS = ("stats", "saves", "resources")


class CreationAction(BaseModel):
    action: Literal["roll", "choose", "continue", "name"]
    options: list[str] = Field(default_factory=list)
    name: str = ""


class CreationError(ValueError):
    pass


def current_step(world: World, state: GameState) -> CreationStep | None:
    if state.creation is None:
        return None
    steps = world.system.creation
    return steps[state.creation.step] if state.creation.step < len(steps) else None


def _write(world: World, state: GameState, step: CreationStep, value: int, text: str | None = None) -> str:
    target = step.target or step.id
    if target.split(".")[0] in SET_ROOTS:
        after = set_value(world, state.character, target, value)
        return f"{world.label(target)}: {after}"
    state.character.fields[target] = text if text is not None else str(value)
    return f"{step.name}: {state.character.fields[target]}"


def _give(
    world: World, state: GameState, items: list[str], events: list[Event], why: str, loose: list[str] = ()
) -> None:
    """V9: starting gear into the sheet (stacking repeats). ``loose`` are items not in the system's
    item list, kept by name (a pet, a keepsake)."""
    names = {i.id: i.name for i in world.system.items}
    stacks = [(i, "") for i in items] + [(f"loose:{_slug(n)}", n.strip()) for n in loose if n.strip()]
    if not stacks:
        return
    for item, name in stacks:
        stack = next((s for s in state.character.items if s.id == item), None)
        if stack is None:
            state.character.items.append(ItemStack(id=item, name=name))
        else:
            stack.qty += 1
    labels = [name or names.get(i, i) for i, name in stacks]
    events.append(Event(kind="note", text=f"{why}: {', '.join(labels)}", data={"items": [i for i, _ in stacks]}))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "item"


def _choices_lookup(state: GameState):
    """``choices.<step>.<option>`` is 1 once that option was chosen (creation step conditions)."""

    def lookup(path: tuple[str, ...]) -> float:
        if path[0] == "choices" and len(path) == 3:
            return 1 if path[2] in state.character.choices.get(path[1], []) else 0
        return 0

    return lookup


def step_applies(world: World, state: GameState, step: CreationStep) -> bool:
    return truthy(step.when, sheet_lookup(world, state.character, extra=_choices_lookup(state)))


def _finish(world: World, state: GameState, events: list[Event]) -> GameState:
    lookup = sheet_lookup(world, state.character)
    for r in world.system.resources:
        if r.id not in state.character.resources:
            set_value(world, state.character, f"resources.{r.id}", evaluate_int(r.start, lookup))
    state.creation = None
    name = state.character.name or "The character"
    state.log("fact", f"{name} joins the story.", refs=["character"], topic="creation")
    events.append(Event(kind="note", text="Character complete."))
    state, ev = enter_node(world, state, world.graph.start_node)
    events.extend(ev)
    return state


def _auto(world: World, state: GameState, events: list[Event]) -> GameState:
    """Run derived steps on their own; finish after the last step."""
    while state.creation is not None:
        step = current_step(world, state)
        if step is None:
            return _finish(world, state, events)
        if not step_applies(world, state, step):  # e.g. another class's loadout
            state.creation.step += 1
            continue
        if step.kind != "derived":
            return state
        value = evaluate_int(step.value or "0", sheet_lookup(world, state.character))
        text = _write(world, state, step, value)
        state.creation.log.append(text)
        events.append(Event(kind="adjust", text=text, data={"step": step.id}))
        state.creation.step += 1
    return state


def start_creation(world: World, state: GameState) -> tuple[GameState, list[Event]]:
    state = state.model_copy(deep=True)
    events: list[Event] = []
    return _auto(world, state, events), events


def creation_act(world: World, state: GameState, act: CreationAction) -> tuple[GameState, list[Event]]:
    if state.creation is None:
        raise CreationError("creation is finished")
    state = state.model_copy(deep=True)
    events: list[Event] = []
    if act.action == "name":
        name = act.name.strip()
        if not name or len(name) > 60:
            raise CreationError("a name needs 1-60 characters")
        state.character.name = name
        return state, events
    step = current_step(world, state)
    if step is None:
        return _auto(world, state, events), events
    assert state.creation is not None
    match step.kind:
        case "roll":
            if act.action != "roll":
                raise CreationError(f"step '{step.name}' needs a roll")
            rng = _rng(state)
            if step.table:
                table = world.tables[step.table]
                r = rng.roll(table.dice, table.zero_based)
                row = next((row for row in table.rows if row.low <= r.total <= row.high), table.rows[-1])
                text = _write(world, state, step, r.total, row.result)
                run_steps(rng, world, state.character, row.effects, events)
                _give(world, state, row.grants_items, events, "Gear", row.loose_items)
            else:
                r = rng.roll(step.dice or "d100")
                text = _write(world, state, step, r.total)
            _store_rng(state, rng)
            events.append(
                Event(
                    kind="roll",
                    text=f"{step.name}: rolled {r.total}",
                    data={"step": step.id, "total": r.total, "faces": r.faces},
                )
            )
        case "choice":
            if act.action != "choose":
                raise CreationError(f"step '{step.name}' needs a choice")
            valid = {o.id: o for o in step.options}
            picked = list(dict.fromkeys(act.options))
            if len(picked) != step.choose or any(p not in valid for p in picked):
                raise CreationError(f"choose {step.choose} of {sorted(valid)}")
            held = set(state.character.skills) | {sk for p in picked for sk in valid[p].grants_skills}
            for p in picked:
                for sk in valid[p].grants_skills:
                    needs = world.skills[sk].requires_any if sk in world.skills else []
                    if needs and not set(needs) & held:
                        names = ", ".join(world.skills[n].name if n in world.skills else n for n in needs)
                        raise CreationError(f"{valid[p].name} needs one of: {names}")
            rng = _rng(state)
            for p in picked:
                opt = valid[p]
                run_steps(rng, world, state.character, opt.effects, events)
                for sk in opt.grants_skills:
                    if sk not in state.character.skills:
                        state.character.skills.append(sk)
                _give(world, state, opt.grants_items, events, f"Gear from {opt.name}", opt.loose_items)
            _store_rng(state, rng)
            state.character.choices[step.id] = picked
            text = f"{step.name}: {', '.join(valid[p].name for p in picked)}"
            events.append(Event(kind="note", text=text, data={"step": step.id, "options": picked}))
        case _:  # text (derived steps run automatically)
            if act.action != "continue":
                raise CreationError(f"step '{step.name}' is read and continued")
            text = step.name
    _give(world, state, step.grants_items, events, "Gear", step.loose_items)
    state.creation.log.append(text)
    state.creation.step += 1
    return _auto(world, state, events), events
