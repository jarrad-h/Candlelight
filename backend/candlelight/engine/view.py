"""E9: what the player may see, and the GM view for debug (D5). Pure.

``player_view`` is the only shape the player-facing API serialises. It is built from scratch,
field by field, from visible content only: ``gm_only`` facts, unknown nodes, unrevealed
discoverable facts, NPC motives and voices, GM notes, timers, flags, the ledger and the RNG
never appear in it. The secrets test (``test_secrets.py``) walks every fact to enforce this.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from candlelight.data.module_graph import Fact
from candlelight.engine.creation import current_step
from candlelight.engine.game import (
    clock_text,
    exit_known,
    exit_open,
    noticed_npcs,
    npc_display,
    npc_impression,
    npc_view_id,
    present_npcs,
    remote_npcs,
)
from candlelight.engine.gear import item_label
from candlelight.engine.mechanics import max_holders, resource_max
from candlelight.engine.state import Choice, Event, GameState
from candlelight.engine.world import World


class VisibleFact(BaseModel):
    id: str
    text: str


class VisibleExit(BaseModel):
    to: str
    name: str
    open: bool
    locked_text: str = ""


class VisibleNpc(BaseModel):
    """E12: a stranger shows by descriptor under an opaque ID; the name (and the description fact)
    once introduced; the attitude only as an impression once engaged, never the exact value."""

    id: str
    name: str
    description: str
    impression: str = ""
    introduced: bool = False
    following: bool = False  # E13: with the character
    remote: bool = False  # E15: in contact from elsewhere (radio, intercom)
    status: str = "ok"  # ok, hurt, down, dead (E10)
    facts: list[VisibleFact] = Field(default_factory=list)


class VisibleNode(BaseModel):
    id: str
    name: str
    description: str
    details: list[VisibleFact]
    exits: list[VisibleExit]
    npcs: list[VisibleNpc]


class MapNode(BaseModel):
    id: str
    name: str
    knowledge: str


class SheetValue(BaseModel):
    id: str
    name: str
    value: int
    max: int | None = None


class SheetView(BaseModel):
    name: str
    stats: list[SheetValue]
    saves: list[SheetValue]
    resources: list[SheetValue]
    skills: list[str]
    conditions: list[VisibleFact]
    items: list[str]
    fields: dict[str, str]


class CreationOptionView(BaseModel):
    id: str
    name: str
    description: str


class CreationView(BaseModel):
    step: int
    total: int
    id: str
    name: str
    kind: str
    text: str
    dice: str | None
    choose: int
    options: list[CreationOptionView]
    log: list[str]


class PendingCheckView(BaseModel):
    label: str
    reason: str
    committed: bool = False  # H12: the character can't back out of this roll


class EndingView(BaseModel):
    id: str
    name: str
    text: str


class PlayerView(BaseModel):
    module: str
    module_name: str
    overview: str
    turn: int
    clock: str = ""  # E11
    dial: str
    sheet: SheetView
    creation: CreationView | None
    node: VisibleNode | None
    map: list[MapNode]
    clues: list[VisibleFact]
    choices: list[Choice]
    pending_check: PendingCheckView | None
    ending: EndingView | None


def _visible(fact: Fact, state: GameState) -> bool:
    if fact.visibility == "known":
        return True
    if fact.visibility == "discoverable":
        return fact.id in state.revealed
    return False


def _nameless(npc, state: GameState) -> str:
    """E12 fallback (a module compiled before descriptors): the visible description, unless it
    gives the name away."""
    if not _visible(npc.description, state):
        return ""
    text = npc.description.text
    words = [w for w in npc.name.replace(".", " ").split() if len(w) >= 3]
    return "" if any(w.lower() in text.lower() for w in words) else text


def _sheet(world: World, state: GameState) -> SheetView:
    c = state.character

    def values(defs: dict, store: dict[str, int], with_max: bool = False) -> list[SheetValue]:
        return [
            SheetValue(id=i, name=d.name, value=store[i], max=resource_max(world, c, i) if with_max else None)
            for i, d in defs.items()
            if i in store
        ]

    items = [item_label(world, stack, with_stats=True) for stack in c.items]  # V9, E14
    return SheetView(
        name=c.name,
        stats=values(world.stats, c.stats),
        saves=values(world.saves, c.saves),
        resources=[r for r in values(world.resources, c.resources, with_max=True) if r.id not in max_holders(world)],
        skills=[world.skills[s].name for s in c.skills if s in world.skills],
        conditions=[
            VisibleFact(id=k, text=f"{world.conditions[k].name}: {world.conditions[k].effect}")
            for k in c.conditions
            if k in world.conditions
        ],
        items=items,
        fields=dict(c.fields),
    )


def _creation(world: World, state: GameState) -> CreationView | None:
    step = current_step(world, state)
    if step is None or state.creation is None:
        return None
    return CreationView(
        step=state.creation.step + 1,
        total=len(world.system.creation),
        id=step.id,
        name=step.name,
        kind=step.kind,
        text=step.text,
        dice=step.dice or (world.tables[step.table].dice if step.table else None),
        choose=step.choose,
        options=[CreationOptionView(id=o.id, name=o.name, description=o.description) for o in step.options],
        log=list(state.creation.log),
    )


def player_view(world: World, state: GameState) -> PlayerView:
    g = world.graph
    node_view = None
    if state.creation is None:
        node = world.nodes[state.node]
        exits = []
        for x in node.exits:
            if not exit_known(state, x):
                continue
            ok, _ = exit_open(world, state, node.id, x.to)
            exits.append(VisibleExit(to=x.to, name=x.name, open=ok, locked_text="" if ok else x.locked_text))
        npcs = []
        here = noticed_npcs(world, state)
        for npc_id in here + [n for n in remote_npcs(world, state) if n not in here]:
            npc = world.npcs[npc_id]
            st = state.npcs[npc_id]
            introduced = st.known == "introduced"
            first_glance = npc.appearance or npc.descriptor or _nameless(npc, state)
            if npc_id not in here and st.known in ("unseen", "heard_of"):
                first_glance = ""  # E15: only a voice on the comms so far
            npcs.append(
                VisibleNpc(
                    id=npc_view_id(world, state, npc_id),
                    name=npc_display(world, state, npc_id),
                    description=(npc.description.text if _visible(npc.description, state) else "")
                    if introduced
                    else first_glance,
                    impression=npc_impression(world, state, npc_id),
                    introduced=introduced,
                    following=st.following,
                    remote=st.presence == "remote" and npc_id not in here,
                    status=st.status,
                    facts=[VisibleFact(id=f.id, text=f.text) for f in npc.secrets if _visible(f, state)],
                )
            )
        details = [f for f in node.details if _visible(f, state)]
        details += [h.fact for h in node.hazards if _visible(h.fact, state)]
        node_view = VisibleNode(
            id=node.id,
            name=node.name,
            description=node.description.text if _visible(node.description, state) else "",
            details=[VisibleFact(id=f.id, text=f.text) for f in details],
            exits=exits,
            npcs=npcs,
        )
    known_map = [
        MapNode(id=n.id, name=n.name, knowledge=state.knowledge[n.id])
        for n in g.nodes
        if state.knowledge.get(n.id, "unknown") != "unknown"
    ]
    clues = [VisibleFact(id=c, text=world.clues[c].fact.text) for c in state.clues_found if c in world.clues]
    ending = None
    if state.ending:
        end = next(e for e in g.endings if e.id == state.ending)
        ending = EndingView(id=end.id, name=end.name, text=end.text.text if _visible(end.text, state) else "")
    pending = None
    if state.pending_check:
        pc = state.pending_check
        pending = PendingCheckView(label=pc.target_label, reason=pc.reason, committed=pc.committed)
    return PlayerView(
        module=g.id,
        module_name=g.name,
        overview=g.overview,
        turn=state.turn,
        clock=clock_text(world, state),
        dial=state.dial,
        sheet=_sheet(world, state),
        creation=_creation(world, state),
        node=node_view,
        map=known_map,
        clues=clues,
        choices=list(state.choices),
        pending_check=pending,
        ending=ending,
    )


def gm_view(world: World, state: GameState) -> dict:
    """D5 (debug only): the whole graph and the full state, secrets included."""
    return {
        "state": state.model_dump(mode="json"),
        "module": world.graph.model_dump(mode="json"),
        "present_npcs": present_npcs(world, state),
    }


PLAYER_EVENT_KINDS = frozenset(
    {
        "roll",
        "check",
        "table",
        "adjust",
        "set",
        "condition",
        "note",
        "move",
        "reveal",
        "npc",
        "hazard",
        "ending",
        "pending_check",
        "item",
    }
)


def player_events(events: list[Event]) -> list[dict]:
    """E9: the engine events a player may see (rolls, changes to their character, reveals). GM
    events (triggers, flags, timers, rejected beats, rulings) and anything marked ``gm`` stay out."""
    return [
        {"kind": e.kind, "text": e.text, "data": {k: v for k, v in e.data.items() if k != "gm"}}
        for e in events
        if e.kind in PLAYER_EVENT_KINDS and not e.data.get("gm")
    ]
