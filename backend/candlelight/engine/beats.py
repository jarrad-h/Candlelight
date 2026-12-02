"""E6: validate and apply beats. Models only propose; this module decides.

Beats: ``reveal``, ``move_to``, ``npc_mood``, ``set_flag``, ``offer_choices``, ``request_check``,
``ruling``, ``apply_mechanic``, ``npc_harm``, ``relocate_clue`` (N6, m3), ``introduce_npc`` and
``npc_move`` (E12, E13, m4), ``use_item``, ``gain_item``, ``lose_item`` and ``adjust_resource``
(E14, m4). An invalid beat is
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
    engage,
    enter_node,
    exit_open,
    noticed_npcs,
    npc_display,
    npc_view_id,
    presence,
    present_npcs,
    reachable_nodes,
    remote_npcs,
    reveal,
    run_mechanic_on_state,
    settle,
)
from candlelight.engine.gear import add_item, find_by_name, held, item_label, loose_id, remove_item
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
    interpretation: bool = Field(
        False,
        description="True when this rules how the module's own wording fits the rules (a wrong term, an "
        "impossible number): it is kept for every later session of this module",
    )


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


class IntroduceNpcBeat(BeatModel):
    """E12: the character learns this NPC's name (they say it, someone names them, a badge)."""

    type: Literal["introduce_npc"] = "introduce_npc"
    npc: str


class NpcMoveBeat(BeatModel):
    """E13: an NPC goes somewhere: to a place (node ID), off-stage, to follow the character, stops
    following and stays where they are, or gets in touch from afar (remote: radio, intercom).
    ``task`` is what they are doing now (GM only)."""

    type: Literal["npc_move"] = "npc_move"
    npc: str
    to: str = Field(description="A node ID, 'offstage', 'follow', 'stay' or 'remote'")
    task: str = Field("", description="What they are doing now, for your notes")


class NpcPresenceBeat(BeatModel):
    """E15: how perceivable an NPC is changes: visible (steps out, is spotted), obscured (slips into
    the dark, falls asleep), hiding (ducks out of sight), remote (in contact by radio or intercom)."""

    type: Literal["npc_presence"] = "npc_presence"
    npc: str
    presence: Literal["visible", "obscured", "hiding", "remote"]
    reason: str = ""


class PassTimeBeat(BeatModel):
    """E11: how long this turn took in the world, when it isn't the usual for its kind (a long
    search, a rest). The engine keeps it within the kind's bounds."""

    type: Literal["pass_time"] = "pass_time"
    kind: str = Field(description="Time kind: move, search, talk, fight, rest, repair or other")
    minutes: int
    reason: str = ""


class AdjustTimerBeat(BeatModel):
    """E11: something in the story brings a timed event sooner (noise draws it) or pushes it later
    (hiding, a barricade). ``amount``: minutes (or turns for a turn timer), negative = sooner."""

    type: Literal["adjust_timer"] = "adjust_timer"
    timer: str = Field(description="Timer ID from the packet")
    amount: int
    reason: str


class UseItemBeat(BeatModel):
    """E14: the character uses up shots, charges or uses of an item they carry (a negative number
    reloads or recharges it, up to its full count)."""

    type: Literal["use_item"] = "use_item"
    item: str = Field(description="Item ID (or name) from the character's items")
    uses: int = Field(1, description="How many used; negative to reload")
    reason: str = ""


class GainItemBeat(BeatModel):
    """E14: the character gets an item: found, given, taken or bought. ``cost`` (if bought) is paid
    from the character's money; the engine refuses it if they can't afford it."""

    type: Literal["gain_item"] = "gain_item"
    item: str = Field(description="Item ID from the rules' item list, or empty for gear not in it (give name)")
    name: str = Field("", description="Name of gear not in the item list, e.g. 'Rusty flare gun'")
    qty: int = 1
    uses: int = Field(-1, description="Uses left if not full (e.g. a half-empty magazine); -1 = as listed")
    cost: int = Field(0, description="Price paid, 0 if not bought")
    reason: str = ""


class LoseItemBeat(BeatModel):
    """E14: the character loses, drops, gives away, sells or uses up an item."""

    type: Literal["lose_item"] = "lose_item"
    item: str = Field(description="Item ID (or name) from the character's items")
    qty: int = 1
    reason: str = ""


class AdjustResourceBeat(BeatModel):
    """E14: money changes hands (pay, a bribe, a sale). Only resources the rules let you adjust."""

    type: Literal["adjust_resource"] = "adjust_resource"
    resource: str = Field(description="Resource ID, e.g. credits")
    amount: int = Field(description="Positive to gain, negative to spend")
    reason: str = ""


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
    | RelocateClueBeat
    | IntroduceNpcBeat
    | NpcMoveBeat
    | NpcPresenceBeat
    | PassTimeBeat
    | AdjustTimerBeat
    | UseItemBeat
    | GainItemBeat
    | LoseItemBeat
    | AdjustResourceBeat,
    Field(discriminator="type"),
]
BEAT_TYPES: dict[str, type[BeatModel]] = {
    "reveal": RevealBeat, "move_to": MoveToBeat, "npc_mood": NpcMoodBeat, "set_flag": SetFlagBeat,
    "offer_choices": OfferChoicesBeat, "request_check": RequestCheckBeat, "ruling": RulingBeat,
    "apply_mechanic": ApplyMechanicBeat, "npc_harm": NpcHarmBeat, "relocate_clue": RelocateClueBeat,
    "introduce_npc": IntroduceNpcBeat, "npc_move": NpcMoveBeat, "npc_presence": NpcPresenceBeat,
    "pass_time": PassTimeBeat, "adjust_timer": AdjustTimerBeat,
    "use_item": UseItemBeat, "gain_item": GainItemBeat, "lose_item": LoseItemBeat,
    "adjust_resource": AdjustResourceBeat,
}  # fmt: skip
MAX_ROLLED_VALUE = 1000
MAX_ITEMS_PER_BEAT = 20  # sanity bounds on model output, not tuning
MAX_ITEM_NAME = 80
MAX_MONEY_PER_BEAT = 1_000_000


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
    source: str = "narrator"  # H13: "checker" for beats the continuity checker added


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
            if b.npc not in present_npcs(world, state) and b.npc not in remote_npcs(world, state):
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
        case IntroduceNpcBeat():
            if b.npc not in world.npcs:
                return f"unknown npc '{b.npc}'"
            return "already introduced" if state.npcs[b.npc].known == "introduced" else ""
        case NpcMoveBeat():
            if b.npc not in world.npcs:
                return f"unknown npc '{b.npc}'"
            npc = state.npcs[b.npc]
            if not npc.alive or npc.status == "down":
                return f"{b.npc} is {npc.status} and can't move"
            if b.to == "follow":
                if npc.node != state.node or b.npc not in noticed_npcs(world, state):
                    return f"{b.npc} must be here and seen to follow the character"
                return "already following" if npc.following else ""
            if b.to == "remote":
                return "already in contact" if npc.presence == "remote" else ""
            if b.to == "stay":
                return "" if npc.following else f"{b.npc} isn't following"
            if b.to != "offstage" and b.to not in world.nodes:
                return f"'{b.to}' must be a node ID, offstage, follow, stay or remote"
            if (b.to == "offstage" and npc.node is None) or (b.to == npc.node and not npc.following):
                return f"{b.npc} is already there"
            return ""
        case NpcPresenceBeat():
            if b.npc not in world.npcs:
                return f"unknown npc '{b.npc}'"
            st = state.npcs[b.npc]
            if b.presence == "remote" and not st.alive:
                return f"{b.npc} is dead and can't be in contact"
            return "" if presence(world, state, b.npc) != b.presence else f"{b.npc} is already {b.presence}"
        case PassTimeBeat():
            if b.kind not in world.time_costs.kinds:
                return f"kind must be one of {', '.join(world.time_costs.kinds)}"
            return "" if b.minutes >= 0 else "minutes can't be negative"
        case AdjustTimerBeat():
            t = world.timers.get(b.timer)
            if t is None:
                return f"unknown timer '{b.timer}'"
            if not t.repeat and state.flags.get(t.sets_flag) is True:
                return f"timer '{b.timer}' has already run out"
            if b.timer not in state.timer_interval:
                return f"timer '{b.timer}' hasn't started yet"
            if not b.reason.strip():
                return "say what in the story moves it"
            base = state.timer_interval[b.timer]
            limit = max(1, round(base * world.time_costs.timer_adjust_max))
            total = state.timer_shift.get(b.timer, 0) + b.amount
            if b.amount == 0 or abs(total) > limit:
                return f"shift it by 1 to {limit} in total this cycle (now {state.timer_shift.get(b.timer, 0):+d})"
            return ""
        case UseItemBeat():
            item = find_by_name(world, state.character, b.item)
            if item is None:
                return f"the character doesn't carry '{b.item}'"
            stacks = [s for s in state.character.items if s.id == item and s.uses is not None]
            if not stacks:
                return f"'{b.item}' has no shots, charges or uses to spend"
            if b.uses == 0:
                return "uses must not be 0"
            if b.uses > 0 and max(s.uses or 0 for s in stacks) < b.uses:
                return f"'{b.item}' has only {max(s.uses or 0 for s in stacks)} left"
            if b.uses < 0 and all(s.max_uses is not None and (s.uses or 0) >= s.max_uses for s in stacks):
                return f"'{b.item}' is already full"
            return ""
        case GainItemBeat():
            if b.qty < 1 or b.qty > MAX_ITEMS_PER_BEAT:
                return f"qty must be 1 to {MAX_ITEMS_PER_BEAT}"
            if b.item and b.item not in world.item_defs:
                return f"unknown item '{b.item}' (for gear not in the list, leave item empty and give a name)"
            if not b.item and not b.name.strip():
                return "give an item ID or a name"
            if len(b.name) > MAX_ITEM_NAME:
                return f"keep the name under {MAX_ITEM_NAME} characters"
            if b.uses < -1 or b.uses > MAX_ROLLED_VALUE:
                return "uses must be -1 (as listed) or 0 or more"
            if b.cost < 0:
                return "cost can't be negative"
            if b.cost:
                return _spend_ok(world, state, -b.cost)
            return ""
        case LoseItemBeat():
            item = find_by_name(world, state.character, b.item)
            if item is None:
                return f"the character doesn't carry '{b.item}'"
            if b.qty < 1 or held(state.character, item) < b.qty:
                return f"the character carries {held(state.character, item)} of '{b.item}'"
            return ""
        case AdjustResourceBeat():
            if b.resource not in world.settings.narrator_resources:
                allowed = ", ".join(world.settings.narrator_resources) or "none"
                return f"'{b.resource}' can't be adjusted directly (allowed: {allowed}); use a mechanic"
            if b.amount == 0:
                return "amount must not be 0"
            return _spend_ok(world, state, b.amount, b.resource)
    return f"unknown beat {b!r}"


def _spend_ok(world: World, state: GameState, amount: int, resource: str | None = None) -> str:
    """'' if adding ``amount`` (negative = spending) to the resource keeps it at or above its low."""
    rid = resource or world.settings.currency_resource
    if rid not in world.resources or rid not in state.character.resources:
        return f"the character has no '{rid}' to pay with"
    have = state.character.resources[rid]
    if have + amount < world.resources[rid].low:
        return f"not enough {world.resources[rid].name}: has {have}, needs {-amount}"
    if abs(amount) > MAX_MONEY_PER_BEAT:
        return f"{abs(amount)} is too large for one beat"
    return ""


def _money(world: World, state: GameState, amount: int, events: list[Event], why: str, rid: str | None = None) -> None:
    rid = rid or world.settings.currency_resource
    state.character.resources[rid] += amount
    name = world.resources[rid].name
    text = f"{name} {'+' if amount > 0 else ''}{amount} ({why}): now {state.character.resources[rid]}"
    events.append(Event(kind="adjust", text=text, data={"resource": rid, "amount": amount}))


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
                engage(world, state, [b.npc])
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
                            data={"npc": b.npc, "attitude": b.attitude, "gm": True},  # E12: impressions only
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
                engage(world, state, [b.npc])
                shown = npc_display(world, state, b.npc)
                amount = _roll_amount(state, b.damage, events, f"Damage to {shown}")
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
                    Event(
                        kind="npc",
                        text=f"{shown}: {npc.status}",
                        data={"npc": npc_view_id(world, state, b.npc), "status": npc.status},
                    )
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
            case IntroduceNpcBeat():
                state.npcs[b.npc].known = "introduced"
                name = world.npcs[b.npc].name
                state.log("fact", f"The character knows {name} by name.", refs=[b.npc], topic="npc")
                events.append(Event(kind="npc", text=f"You learn their name: {name}", data={"npc": b.npc}))
            case NpcMoveBeat():
                npc = state.npcs[b.npc]
                name = world.npcs[b.npc].name
                if b.to == "follow":
                    npc.following = True
                    where = "follows the character"
                elif b.to == "remote":
                    npc.presence = "remote"
                    where = "gets in touch from afar"
                elif b.to == "stay":
                    npc.following = False
                    where = f"stays at {world.nodes[npc.node].name}" if npc.node else "stays behind"
                else:
                    npc.following = False
                    npc.node = None if b.to == "offstage" else b.to
                    if b.to == state.node and npc.presence == "remote":
                        npc.presence = "visible"  # E15: they turn up in person (elsewhere: still on the comms)
                    where = f"goes to {world.nodes[b.to].name}" if b.to != "offstage" else "goes off-stage"
                if b.task.strip():
                    npc.task = b.task.strip()[:200]
                state.log("event", f"{name} {where}" + (f": {npc.task}" if b.task.strip() else "") + ".",
                          refs=[b.npc], topic="npc")  # fmt: skip
                if b.to in ("follow", "stay"):  # the player sees who comes with them
                    shown = npc_display(world, state, b.npc)
                    text = f"{shown} {'comes with you' if b.to == 'follow' else 'stays behind'}"
                    shown_id = npc_view_id(world, state, b.npc)  # E12: no real ID before introduced
                    events.append(Event(kind="npc", text=text[0].upper() + text[1:], data={"npc": shown_id}))
                else:
                    events.append(Event(kind="npc", text=f"npc {b.npc} -> {b.to}", data={"npc": b.npc, "gm": True}))
                settle(world, state, events)
            case NpcPresenceBeat():
                before = presence(world, state, b.npc)
                state.npcs[b.npc].presence = b.presence
                name = world.npcs[b.npc].name
                state.log("event", f"{name}: {before} -> {b.presence}" + (f" ({b.reason})" if b.reason else ""),
                          refs=[b.npc], topic="npc")  # fmt: skip
                events.append(Event(kind="npc", text=f"npc {b.npc} {b.presence}", data={"npc": b.npc, "gm": True}))
                settle(world, state, events)
            case PassTimeBeat():
                kind = world.time_costs.kinds[b.kind]
                state.turn_minutes = max(kind.min, min(kind.max, b.minutes))
                events.append(
                    Event(kind="note", text=f"{state.turn_minutes} minutes pass ({b.kind})", data={"gm": True})
                )
            case AdjustTimerBeat():
                state.timer_shift[b.timer] = state.timer_shift.get(b.timer, 0) + b.amount
                name = world.timers[b.timer].name
                when = "later" if b.amount > 0 else "sooner"
                state.log("event", f"{name} comes {abs(b.amount)} {when}: {b.reason}", refs=[b.timer], topic="timer")
                events.append(Event(kind="timer", text=f"{name}: {b.amount:+d}", data={"timer": b.timer, "gm": True}))
            case UseItemBeat():
                item = find_by_name(world, state.character, b.item) or b.item
                stacks = [s for s in state.character.items if s.id == item and s.uses is not None]
                if b.uses > 0:  # spend from the fullest that has enough
                    stack = max((s for s in stacks if (s.uses or 0) >= b.uses), key=lambda s: s.uses or 0)
                    stack.uses = (stack.uses or 0) - b.uses
                else:  # reload the emptiest
                    stack = min(stacks, key=lambda s: s.uses or 0)
                    top = stack.max_uses if stack.max_uses is not None else (stack.uses or 0) - b.uses
                    stack.uses = min(top, (stack.uses or 0) - b.uses)
                events.append(
                    Event(
                        kind="item",
                        text=item_label(world, stack) + (f": {b.reason}" if b.reason else ""),
                        data={"item": item, "uses": stack.uses},
                    )
                )
            case GainItemBeat():
                item = b.item or loose_id(b.name)
                if b.cost:
                    _money(world, state, -b.cost, events, f"bought {b.name or world.item_defs[item].name}")
                add_item(world, state.character, item, b.qty, b.name.strip(), None if b.uses < 0 else b.uses)
                label = (b.name.strip() or world.item_defs[item].name) + (f" x{b.qty}" if b.qty != 1 else "")
                state.log("fact", f"The character gains {label}" + (f" ({b.reason})" if b.reason else "") + ".",
                          refs=[item], topic="gear")  # fmt: skip
                events.append(Event(kind="item", text=f"Gained {label}", data={"item": item, "qty": b.qty}))
            case LoseItemBeat():
                item = find_by_name(world, state.character, b.item) or b.item
                stack = next(s for s in state.character.items if s.id == item)
                label = item_label(world, stack.model_copy(update={"qty": b.qty, "uses": None}))
                remove_item(state.character, item, b.qty)
                state.log("fact", f"The character no longer has {label}" + (f" ({b.reason})" if b.reason else "") + ".",
                          refs=[item], topic="gear")  # fmt: skip
                events.append(Event(kind="item", text=f"Lost {label}", data={"item": item, "qty": -b.qty}))
            case AdjustResourceBeat():
                _money(world, state, b.amount, events, b.reason or "paid", b.resource)
                settle(world, state, events)
        if state.ending is not None:
            break
    if state.pending_check is not None:
        roll = Choice(id="roll", label=f"Roll {state.pending_check.target_label}", kind="roll")
        state.choices = [roll] + [c for c in state.choices if c.kind != "roll"][: MAX_CHOICES - 1]
    return state, events, outcomes
