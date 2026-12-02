"""E6: validate and apply beats. Models only propose; this module decides.

Beats: ``reveal``, ``move_to``, ``npc_mood``, ``set_flag``, ``offer_choices``, ``request_check``,
``ruling``, ``apply_mechanic``, ``npc_harm`` and ``relocate_clue`` (N6, m3). An invalid beat is
dropped, logged as an ``error`` event with the reason, and the turn is flagged for the
Continuity Auditor (N8, m7). Pure.

The same models are the Narrator's tool-call input schemas (N2), so they stay flat and
all-required-with-defaults-as-empty, like the Codex output schemas.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from candlelight.data.expr import ExprError, parse_dice
from candlelight.engine.game import (
    _rng,
    _store_rng,
    clue_available,
    clue_place,
    enter_node,
    exit_open,
    noticed_npcs,
    present_npcs,
    reachable_nodes,
    reveal,
    run_mechanic_on_state,
    settle,
)
from candlelight.engine.mechanics import check_label
from candlelight.engine.state import Choice, ClueMove, Event, GameState, PendingCheck
from candlelight.engine.world import World

MAX_CHOICES = 4


class BeatModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RevealBeat(BeatModel):
    """Reveal a discoverable fact or clue the character has just found or been told."""

    type: Literal["reveal"] = "reveal"
    target: str = Field(description="Fact ID or clue ID from the scene packet")


class MoveToBeat(BeatModel):
    """The character goes through an exit of the current location."""

    type: Literal["move_to"] = "move_to"
    node: str = Field(description="Destination node ID (must be an open exit)")


class NpcMoodBeat(BeatModel):
    """A present NPC's attitude changes."""

    type: Literal["npc_mood"] = "npc_mood"
    npc: str
    attitude: str


class SetFlagBeat(BeatModel):
    """Set a module flag the Narrator is allowed to set."""

    type: Literal["set_flag"] = "set_flag"
    flag: str
    value: bool = True


class OfferChoicesBeat(BeatModel):
    """2-4 short options for what the player might do next (free text is always available too)."""

    type: Literal["offer_choices"] = "offer_choices"
    choices: list[str]


class RequestCheckBeat(BeatModel):
    """Ask the player to roll before the outcome is narrated."""

    type: Literal["request_check"] = "request_check"
    target: str = Field(description="stats.<id> or saves.<id>")
    skill: str = Field("", description="Skill ID that applies, or empty")
    advantage: int = Field(0, description="1 advantage, -1 disadvantage, 0 neither")
    reason: str = Field(description="What is at stake, in one short sentence")
    committed: bool = Field(
        False, description="True only if the character is already committed (mid-leap): they can't back out"
    )


class RulingBeat(BeatModel):
    """A ruling on something the rules don't cover; logged as a precedent for similar cases (N5)."""

    type: Literal["ruling"] = "ruling"
    topic: str = Field(description="A short reusable label, e.g. 'prices at the station bar'")
    text: str


class ApplyMechanicBeat(BeatModel):
    """Run one of the system's mechanics on the character (e.g. damage from an attack or a fall,
    a fear check). Input values are numbers or dice the engine rolls, e.g. {"damage": "1d10"}."""

    type: Literal["apply_mechanic"] = "apply_mechanic"
    mechanic: str = Field(description="Mechanic ID from the rules")
    inputs: dict[str, str] = Field(default_factory=dict, description="The mechanic's inputs: number or dice")
    reason: str = Field("", description="What caused it, in a few words")


class NpcHarmBeat(BeatModel):
    """An NPC is hurt. The engine rolls the damage against their health: at 0 they are dead, or
    down if ``lethal`` is false."""

    type: Literal["npc_harm"] = "npc_harm"
    npc: str
    damage: str = Field(description="A number or dice, e.g. '1d10' (from the weapon or the harm done)")
    lethal: bool = True
    reason: str = ""


class RelocateClueBeat(BeatModel):
    """N6: the plan broke (the NPC who held a clue is dead, a place was skipped): move a clue not
    found yet to a living NPC or another place, following the module's intent."""

    type: Literal["relocate_clue"] = "relocate_clue"
    clue: str = Field(description="Clue ID")
    node: str = Field("", description="New place (node ID), or empty when an NPC holds it")
    npc: str = Field("", description="New holder (NPC ID), or empty when it is at a place")
    reason: str = Field(description="Why it moved there, for the record")


Beat = Annotated[
    RevealBeat
    | MoveToBeat
    | NpcMoodBeat
    | SetFlagBeat
    | OfferChoicesBeat
    | RequestCheckBeat
    | RulingBeat
    | ApplyMechanicBeat
    | NpcHarmBeat
    | RelocateClueBeat,
    Field(discriminator="type"),
]
BEAT_TYPES: dict[str, type[BeatModel]] = {
    "reveal": RevealBeat, "move_to": MoveToBeat, "npc_mood": NpcMoodBeat, "set_flag": SetFlagBeat,
    "offer_choices": OfferChoicesBeat, "request_check": RequestCheckBeat, "ruling": RulingBeat,
    "apply_mechanic": ApplyMechanicBeat, "npc_harm": NpcHarmBeat, "relocate_clue": RelocateClueBeat,
}  # fmt: skip
MAX_ROLLED_VALUE = 1000


def _amount_ok(text: str) -> str:
    """'' if ``text`` is a whole number (0..MAX) or dice notation."""
    t = text.strip()
    if t.isdigit():
        return "" if int(t) <= MAX_ROLLED_VALUE else f"{t} is too large"
    try:
        parse_dice(t)
    except ExprError:
        return f"'{text}' is not a number or dice"
    return ""


def _roll_amount(state: GameState, text: str, events: list[Event], label: str) -> int:
    t = text.strip()
    if t.isdigit():
        return int(t)
    rng = _rng(state)
    r = rng.roll(t)
    _store_rng(state, rng)
    events.append(Event(kind="roll", text=f"{label}: {t} rolled {r.total}", data={"dice": t, "total": r.total}))
    return r.total


_ADAPTER: TypeAdapter = TypeAdapter(Beat)


class BeatOutcome(BaseModel):
    beat: dict
    ok: bool
    reason: str = ""


def parse_beat(raw: dict) -> BeatModel:
    return _ADAPTER.validate_python(raw)


def _check_reveal(world: World, state: GameState, b: RevealBeat) -> str:
    clue = world.clues.get(b.target) or world.clue_by_fact.get(b.target)
    fact = clue.fact if clue else world.facts.get(b.target)
    if fact is None:
        return f"unknown fact or clue '{b.target}'"
    if fact.visibility == "gm_only":
        return f"'{b.target}' is gm_only and can't be revealed"
    kind, owner = world.fact_owner[fact.id]
    here = present_npcs(world, state)
    if clue is not None:
        if not clue_available(world, state, clue.id):
            return f"clue '{clue.id}' is not available here"
        return ""
    if kind == "node" and owner != state.node:
        return f"'{b.target}' belongs to another location"
    if kind == "npc" and owner not in here:
        return f"'{b.target}' belongs to an NPC who is not here"
    if kind == "ending":
        return "endings are revealed by the engine"
    return ""


def validate_beat(world: World, state: GameState, b: BeatModel) -> str:
    """Empty string = valid; otherwise the reason it is rejected."""
    if state.ending is not None:
        return "the session has ended"
    match b:
        case RevealBeat():
            return _check_reveal(world, state, b)
        case MoveToBeat():
            if b.node not in world.nodes:
                return f"unknown node '{b.node}'"
            if b.node == state.node:
                return "already there"
            ok, why = exit_open(world, state, state.node, b.node)
            return "" if ok else why
        case NpcMoodBeat():
            if b.npc not in world.npcs:
                return f"unknown npc '{b.npc}'"
            if b.npc not in present_npcs(world, state):
                return f"{b.npc} is not here"
            if b.attitude not in world.graph.attitudes:
                return f"attitude must be one of {world.graph.attitudes}"
            return ""
        case SetFlagBeat():
            flag = next((f for f in world.graph.flags if f.id == b.flag), None)
            if flag is None:
                return f"unknown flag '{b.flag}'"
            if not flag.narrator_sets:
                return f"flag '{b.flag}' is set by the engine only"
            return ""
        case OfferChoicesBeat():
            if len([c for c in b.choices if c.strip()]) < 2:
                return "offer at least two choices"
            return ""
        case RequestCheckBeat():
            root, _, key = b.target.partition(".")
            if root not in ("stats", "saves") or key not in (world.stats if root == "stats" else world.saves):
                return f"check target '{b.target}' must be stats.<id> or saves.<id>"
            if b.skill and b.skill not in world.skills:
                return f"unknown skill '{b.skill}'"
            if b.advantage not in (-1, 0, 1):
                return "advantage must be -1, 0 or 1"
            return ""
        case RulingBeat():
            return "" if b.text.strip() and b.topic.strip() else "a ruling needs a topic and text"
        case ApplyMechanicBeat():
            mech = world.mechanics.get(b.mechanic)
            if mech is None:
                return f"unknown mechanic '{b.mechanic}' (known: {', '.join(world.mechanics)})"
            if set(b.inputs) != set(mech.inputs):
                return f"mechanic '{b.mechanic}' takes inputs {sorted(mech.inputs)}, got {sorted(b.inputs)}"
            for v in b.inputs.values():
                if why := _amount_ok(v):
                    return why
            return ""
        case NpcHarmBeat():
            if b.npc not in world.npcs:
                return f"unknown npc '{b.npc}'"
            if b.npc not in present_npcs(world, state) or b.npc not in noticed_npcs(world, state):
                return f"{b.npc} is not here (or not alive)"
            return _amount_ok(b.damage)
        case RelocateClueBeat():
            if b.clue not in world.clues:
                return f"unknown clue '{b.clue}'"
            if b.clue in state.clues_found:
                return f"clue '{b.clue}' was already found"
            if bool(b.node) == bool(b.npc):
                return "give exactly one of node or npc"
            if b.node and b.node not in world.nodes:
                return f"unknown node '{b.node}'"
            if b.node and b.node not in reachable_nodes(world, state):
                return f"'{b.node}' can't be reached from here: move the clue into the player's path"
            if b.npc:
                if b.npc not in world.npcs:
                    return f"unknown npc '{b.npc}'"
                if not state.npcs[b.npc].alive:
                    return f"{b.npc} is dead and can't hold a clue"
            if clue_place(world, state, b.clue) == (b.node or None, b.npc or None):
                return "the clue is already there"
            return "" if b.reason.strip() else "say why the clue moved"
    return f"unknown beat {b!r}"


def apply_beats(
    world: World, state: GameState, raw_beats: list[dict]
) -> tuple[GameState, list[Event], list[BeatOutcome]]:
    """Validate each beat against the state as it stands after the previous ones, apply the valid
    ones, drop the rest. Choices and pending checks are replaced, not accumulated."""
    state = state.model_copy(deep=True)
    events: list[Event] = []
    outcomes: list[BeatOutcome] = []
    for raw in raw_beats:
        try:
            b = parse_beat(raw)
        except ValidationError as e:
            reason = f"malformed beat: {str(e).splitlines()[0]}"
            outcomes.append(BeatOutcome(beat=raw, ok=False, reason=reason))
            events.append(Event(kind="error", text=reason, data={"beat": raw}))
            continue
        reason = validate_beat(world, state, b)
        outcomes.append(BeatOutcome(beat=b.model_dump(), ok=not reason, reason=reason))
        if reason:
            events.append(Event(kind="error", text=f"beat {b.type} rejected: {reason}", data={"beat": b.model_dump()}))
            continue
        match b:
            case RevealBeat():
                reveal(world, state, b.target, events)
                settle(world, state, events)
            case MoveToBeat():
                state, ev = enter_node(world, state, b.node)
                events.extend(ev)
            case NpcMoodBeat():
                before = state.npcs[b.npc].attitude
                state.npcs[b.npc].attitude = b.attitude
                if before != b.attitude:
                    state.log(
                        "fact",
                        f"{world.npcs[b.npc].name} is now {b.attitude} (was {before}).",
                        refs=[b.npc],
                        topic="npc",
                    )
                    events.append(
                        Event(
                            kind="npc",
                            text=f"{world.npcs[b.npc].name}: {before} → {b.attitude}",
                            data={"npc": b.npc, "attitude": b.attitude},
                        )
                    )
            case SetFlagBeat():
                state.flags[b.flag] = b.value
                events.append(Event(kind="flag", text=f"{b.flag} = {b.value}", data={"flag": b.flag}))
                settle(world, state, events)
            case OfferChoicesBeat():
                labels = [c.strip() for c in b.choices if c.strip()][:MAX_CHOICES]
                state.choices = [Choice(id=f"c{i + 1}", label=label) for i, label in enumerate(labels)]
                events.append(Event(kind="choices", text=" / ".join(labels)))
            case RequestCheckBeat():
                state.pending_check = PendingCheck(
                    resolution=world.default_resolution,
                    target=b.target,
                    target_label=check_label(
                        world, state.character, world.default_resolution, b.target, b.skill or None, b.advantage
                    ),
                    skill=b.skill or None,
                    advantage=b.advantage,
                    reason=b.reason,
                    committed=b.committed,
                )
                events.append(Event(kind="pending_check", text=f"Roll {state.pending_check.target_label}: {b.reason}"))
            case RulingBeat():
                state.log("precedent", b.text, topic=b.topic.strip().lower())
                events.append(Event(kind="ruling", text=b.text, data={"topic": b.topic}))
            case ApplyMechanicBeat():
                inputs = {k: _roll_amount(state, v, events, k) for k, v in b.inputs.items()}
                state, ev = run_mechanic_on_state(world, state, b.mechanic, inputs)
                events.extend(ev)
            case NpcHarmBeat():
                npc = state.npcs[b.npc]
                name = world.npcs[b.npc].name
                amount = _roll_amount(state, b.damage, events, f"Damage to {name}")
                npc.health = (npc.health if npc.health is not None else 0) - amount
                if npc.health <= 0:
                    npc.health = 0
                    npc.status = "dead" if b.lethal else "down"
                    npc.alive = not b.lethal
                else:
                    npc.status = "hurt"
                state.log(
                    "fact",
                    f"{name} takes {amount} harm and is {npc.status}" + (f" ({b.reason})" if b.reason else "") + ".",
                    refs=[b.npc],
                    topic="npc",
                )
                events.append(
                    Event(kind="npc", text=f"{name}: {npc.status}", data={"npc": b.npc, "status": npc.status})
                )
                settle(world, state, events)
            case RelocateClueBeat():
                before = clue_place(world, state, b.clue)
                state.clue_moves[b.clue] = ClueMove(node=b.node or None, npc=b.npc or None)
                where = world.nodes[b.node].name if b.node else world.npcs[b.npc].name
                was = (world.nodes[before[0]].name if before[0] else world.npcs[before[1]].name) if any(before) else "?"
                state.log(
                    "relocation", f"Clue {b.clue} moved from {was} to {where}: {b.reason}", refs=[b.clue], topic="clue"
                )
                events.append(
                    Event(kind="relocation", text=f"clue {b.clue} -> {where}", data={"clue": b.clue, "gm": True})
                )
        if state.ending is not None:
            break
    if state.pending_check is not None:
        roll = Choice(id="roll", label=f"Roll {state.pending_check.target_label}", kind="roll")
        state.choices = [roll] + [c for c in state.choices if c.kind != "roll"][: MAX_CHOICES - 1]
    return state, events, outcomes
