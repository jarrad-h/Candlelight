"""Module graph format v1 (C9, m2): an adventure as data the engine runs.

Hand-written for ``data/scenarios/`` in m2; written by the Codex module compiler from m3
(git-ignored ``library/compiled/<module>/module_graph.json``). Every piece of text a player
might see is a ``Fact`` with a visibility:

- ``known``: the player may see it as soon as its owner (node, NPC) is visible;
- ``discoverable``: hidden until a validated ``reveal`` beat (or a trigger) reveals it;
- ``gm_only``: never crosses the player-facing API (E9); the Narrator may play around it.

Conditions (``when``) use the expression language from ``expr.py`` with module names:
``flags.<id>`` (the flag's value, false = 0), ``clues.<id>`` (1 once found), ``visited.<node>``
(1 once entered), ``at.<node>`` (1 while there), ``facts.<id>`` (1 once revealed),
``npcs.<id>`` (1 while the NPC is alive and present at the current node) and the system
names ``stats.<id>``, ``saves.<id>``, ``resources.<id>``, ``conditions.<id>``.

Richer modules extend the format with optional fields or new effect ``op`` values and bump
``MODULE_GRAPH_VERSION``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from candlelight.data.expr import ExprError, names_in, parse_dice, parse_expr
from candlelight.data.system_schema import ID_PATTERN, SystemSchema

MODULE_GRAPH_VERSION = 1

Id = Annotated[str, Field(pattern=ID_PATTERN)]
Visibility = Literal["known", "discoverable", "gm_only"]
Knowledge = Literal["unknown", "rumoured", "known", "visited", "cleared"]
Presence = Literal["visible", "obscured", "hiding", "remote"]  # E15; "disguised" reserved (NpcDisguise)
KNOWLEDGE_ORDER: tuple[str, ...] = ("unknown", "rumoured", "known", "visited", "cleared")
DEFAULT_ATTITUDES = ["hostile", "wary", "neutral", "friendly", "allied"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fact(Strict):
    """One piece of text with its visibility. IDs are unique across the whole graph."""

    id: Id
    text: str
    visibility: Visibility = "known"
    source_page: int | None = None


class Exit(Strict):
    to: Id
    name: str = Field(description="How the player sees the way, e.g. 'Service ladder down'")
    visibility: Visibility = "known"
    requires: str | None = Field(None, description="Expression; the exit can't be used until it is true")
    locked_text: str = Field("", description="Shown (if the exit is visible) while it is locked")


class Hazard(Strict):
    """A danger at a node. ``fires`` says when the engine runs the mechanic: on entering the node,
    or when a check made at the node fails."""

    id: Id
    fact: Fact
    mechanic: Id
    inputs: dict[str, str] = Field(default_factory=dict, description="Input name -> expression")
    fires: Literal["on_enter", "on_failed_check"] = "on_enter"
    once: bool = True
    when: str | None = None


class Timer(Strict):
    """Counts turns spent at its node (or ``anywhere``) while ``when`` holds (default: always),
    or in-game minutes (E11, m4); sets ``sets_flag`` when it runs out. Exactly one of ``turns`` and
    ``minutes``. ``minutes`` is a number or dice, rolled afresh each interval; a fixed number
    varies by ``timer_jitter`` (data) unless ``exact`` (a countdown the player is told about). A
    ``repeat`` timer starts again and counts up in its flag (1, 2, 3...)."""

    id: Id
    name: str
    turns: int | None = Field(None, ge=1)
    minutes: str | None = Field(None, description="E11: in-game minutes, a number or dice ('1d10+20')")
    repeat: bool = False
    exact: bool = False
    sets_flag: Id
    anywhere: bool = False
    when: str | None = None
    visibility: Visibility = "gm_only"

    @model_validator(mode="after")
    def _one_clock(self) -> Timer:
        if (self.turns is None) == (self.minutes is None):
            raise ValueError(f"timer {self.id}: give exactly one of turns or minutes")
        return self


class Interpretation(Strict):
    """N11: where the module's wording doesn't fit the system, how it is ruled (GM only)."""

    id: Id
    text: str = Field(description="What the module says, paraphrased")
    reading: str = Field(description="How it is ruled in this system")
    reason: str = ""
    page: int | None = None
    confidence: float = Field(1.0, ge=0, le=1)


class Node(Strict):
    id: Id
    name: str
    start_knowledge: Knowledge = "unknown"
    description: Fact
    details: list[Fact] = Field(default_factory=list)
    exits: list[Exit] = Field(default_factory=list)
    hazards: list[Hazard] = Field(default_factory=list)
    timers: list[Timer] = Field(default_factory=list)
    set_piece: bool = Field(False, description="N10: the Narrator steps up to Top here (m7)")
    gm_notes: str = Field("", description="Never sent to the player; Narrator only")


class NpcStats(Strict):
    """A light stat block: values by system stat/save ID plus health. Systems with a different
    shape fill ``fields``."""

    values: dict[str, int] = Field(default_factory=dict)
    health: int | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    source_page: int | None = Field(None, description="C13: the stat block's page, for re-verification in play")


class NpcDisguise(Strict):
    """E15, reserved (not used by the engine yet): how a disguised NPC is seen and what they call
    themselves, so disguises can come later without a format change."""

    descriptor: str
    cover_name: str = ""


class Npc(Strict):
    id: Id
    name: str
    node: Id | None = Field(None, description="Where the NPC starts; None = off-stage")
    description: Fact
    motive: Fact
    voice: Fact
    secrets: list[Fact] = Field(default_factory=list)
    stats: NpcStats | None = None
    start_attitude: str = "neutral"
    descriptor: str = Field("", description="E12: how a stranger is seen before their name is known ('a wiry miner')")
    start_known: Literal["stranger", "introduced"] = Field(
        "stranger", description="E12: introduced = the character knows their name from the start"
    )
    start_task: str = Field("", description="E13, GM only: what they are doing when the session starts")
    appearance: str = Field("", description="Player-safe look, for portraits (m6, m7) and the first glance")
    carries: list[str] = Field(
        default_factory=list, description="E14: what can be taken from them: item IDs, or names of other gear"
    )
    start_presence: Presence | None = Field(
        None, description="E15: visible, obscured, hiding or remote; absent = from the description fact"
    )
    disguise: NpcDisguise | None = Field(None, description="E15, reserved for later")


class Clue(Strict):
    """A discoverable fact that points to a conclusion. Found at a node and/or from an NPC."""

    id: Id
    fact: Fact
    points_to: Id
    node: Id | None = None
    npc: Id | None = None
    how: str = Field("", description="How it is found, for the Narrator (search, talk, a check)")
    relocate_hint: str = Field(
        "", description="N6, GM only: where the clue could move if its holder is lost, following the module's intent"
    )
    added: bool = Field(False, description="C9: added by the compiler to give its conclusion three paths")


class Conclusion(Strict):
    id: Id
    text: str
    visibility: Visibility = "gm_only"


class FlagDef(Strict):
    id: Id
    description: str
    narrator_sets: bool = Field(True, description="Whether a set_flag beat may set it")
    initial: bool | int | str = False


class Effect(Strict):
    """What a trigger does. ``op``: set_flag, reveal (a fact or clue), move_npc, note (ledger),
    gain_item / lose_item (E14: ``target`` an item ID, or none with the gear's name in ``text``
    for gear not in the system's item list; ``value`` the quantity)."""

    op: Literal["set_flag", "reveal", "move_npc", "note", "gain_item", "lose_item"]
    flag: Id | None = None
    value: bool | int | str = True
    target: Id | None = None
    to: Id | None = None
    text: str = ""


class Trigger(Strict):
    id: Id
    when: str
    effects: list[Effect]
    once: bool = True


class Ending(Strict):
    """``text`` is revealed by the engine when the ending is reached (make it ``discoverable``)."""

    id: Id
    name: str
    when: str
    text: Fact


class ModuleGraph(Strict):
    module_graph_version: int = MODULE_GRAPH_VERSION
    id: Id
    name: str
    system: Id
    overview: str = Field(description="Spoiler-free premise for the Narrator's cached prefix and the player")
    gm_overview: str = Field("", description="The secret shape of the adventure; Narrator only")
    start_node: Id
    attitudes: list[str] = Field(default_factory=lambda: list(DEFAULT_ATTITUDES))
    crunch_override: Id | None = Field(None, description="E7: module override of the system's crunch default")
    flags: list[FlagDef] = Field(default_factory=list)
    nodes: list[Node]
    npcs: list[Npc] = Field(default_factory=list)
    clues: list[Clue] = Field(default_factory=list)
    conclusions: list[Conclusion] = Field(default_factory=list)
    triggers: list[Trigger] = Field(default_factory=list)
    endings: list[Ending] = Field(min_length=1)
    clock_start: int | None = Field(
        None, ge=0, lt=1440, description="E11: time of day play starts, in minutes after midnight"
    )
    interpretations: list[Interpretation] = Field(default_factory=list, description="N11: GM-only rulings")


MODULE_ROOTS = ("flags", "clues", "visited", "at", "facts", "npcs")
SYSTEM_ROOTS = ("stats", "saves", "resources", "conditions", "skills")


def all_facts(graph: ModuleGraph) -> dict[str, Fact]:
    facts: dict[str, Fact] = {}
    for n in graph.nodes:
        facts[n.description.id] = n.description
        for f in n.details:
            facts[f.id] = f
        for h in n.hazards:
            facts[h.fact.id] = h.fact
    for npc in graph.npcs:
        for f in (npc.description, npc.motive, npc.voice, *npc.secrets):
            facts[f.id] = f
    for c in graph.clues:
        facts[c.fact.id] = c.fact
    for e in graph.endings:
        facts[e.text.id] = e.text
    return facts


def check_module_graph(graph: ModuleGraph, system: SystemSchema, dial_presets: set[str] | None = None) -> list[str]:
    """Every reference and expression problem. Empty list = valid."""
    errors: list[str] = []
    err = errors.append
    if graph.module_graph_version != MODULE_GRAPH_VERSION:
        err(f"module_graph_version {graph.module_graph_version} != {MODULE_GRAPH_VERSION}: re-compile the module")
    if graph.system != system.id:
        err(f"system '{graph.system}' does not match the system schema '{system.id}'")

    def unique(kind: str, ids: list[str]) -> set[str]:
        seen: set[str] = set()
        for i in ids:
            if i in seen:
                err(f"{kind}: duplicate id '{i}'")
            seen.add(i)
        return seen

    nodes = unique("nodes", [n.id for n in graph.nodes])
    npcs = unique("npcs", [n.id for n in graph.npcs])
    clues = unique("clues", [c.id for c in graph.clues])
    conclusions = unique("conclusions", [c.id for c in graph.conclusions])
    flags = unique("flags", [f.id for f in graph.flags])
    unique("triggers", [t.id for t in graph.triggers])
    unique("interpretations", [i.id for i in graph.interpretations])
    unique("endings", [e.id for e in graph.endings])
    fact_ids: list[str] = []
    for n in graph.nodes:
        fact_ids += [n.description.id, *(f.id for f in n.details), *(h.fact.id for h in n.hazards)]
    for npc in graph.npcs:
        fact_ids += [npc.description.id, npc.motive.id, npc.voice.id, *(f.id for f in npc.secrets)]
    fact_ids += [c.fact.id for c in graph.clues] + [e.text.id for e in graph.endings]
    facts = unique("facts", fact_ids)
    fact_vis = {f.id: f.visibility for f in all_facts(graph).values()}
    sys_ids = {k: {e.id for e in getattr(system, k)} for k in SYSTEM_ROOTS}
    mechanics = {m.id: m for m in system.mechanics}
    sys_items = {i.id for i in system.items}
    ids = {"flags": flags, "clues": clues, "visited": nodes, "at": nodes, "facts": facts, "npcs": npcs}

    def expr(where: str, text: str | None) -> None:
        if text is None:
            return
        try:
            node = parse_expr(text)
        except ExprError as e:
            err(f"{where}: {e}")
            return
        for path in names_in(node):
            root = path[0]
            if root in ids:
                if len(path) != 2 or path[1] not in ids[root]:
                    err(f"{where}: unknown {root} entry in '{'.'.join(path)}'")
            elif root in SYSTEM_ROOTS:
                if len(path) != 2 or path[1] not in sys_ids[root]:
                    err(f"{where}: unknown {root[:-1]} in '{'.'.join(path)}'")
            else:
                err(f"{where}: unknown name '{'.'.join(path)}'")

    if graph.start_node not in nodes:
        err(f"start_node '{graph.start_node}' is not a node")
    if graph.crunch_override and dial_presets is not None and graph.crunch_override not in dial_presets:
        err(f"crunch_override '{graph.crunch_override}' is not a dial preset")
    if not graph.attitudes:
        err("attitudes: needs at least one attitude")
    for n in graph.nodes:
        at = f"nodes.{n.id}"
        for x in n.exits:
            if x.to not in nodes:
                err(f"{at}: exit to unknown node '{x.to}'")
            expr(f"{at}.exits.{x.to}.requires", x.requires)
        for h in n.hazards:
            if h.mechanic not in mechanics:
                err(f"{at}.hazards.{h.id}: unknown mechanic '{h.mechanic}'")
            else:
                declared = set(mechanics[h.mechanic].inputs)
                if set(h.inputs) != declared:
                    err(f"{at}.hazards.{h.id}: inputs {sorted(h.inputs)} != mechanic inputs {sorted(declared)}")
            for name, value in h.inputs.items():
                expr(f"{at}.hazards.{h.id}.inputs.{name}", value)
            expr(f"{at}.hazards.{h.id}.when", h.when)
        for t in n.timers:
            if t.sets_flag not in flags:
                err(f"{at}.timers.{t.id}: unknown flag '{t.sets_flag}'")
            expr(f"{at}.timers.{t.id}.when", t.when)
            if t.minutes is not None and _amount_error(t.minutes):
                err(f"{at}.timers.{t.id}: minutes '{t.minutes}' {_amount_error(t.minutes)}")
    for npc in graph.npcs:
        at = f"npcs.{npc.id}"
        if npc.node is not None and npc.node not in nodes:
            err(f"{at}: unknown node '{npc.node}'")
        if npc.start_attitude not in graph.attitudes:
            err(f"{at}: start_attitude '{npc.start_attitude}' is not one of {graph.attitudes}")
        if npc.stats:
            for k in npc.stats.values:
                if k not in sys_ids["stats"] and k not in sys_ids["saves"]:
                    err(f"{at}.stats: unknown stat or save '{k}'")
    for c in graph.clues:
        at = f"clues.{c.id}"
        if c.points_to not in conclusions:
            err(f"{at}: points to unknown conclusion '{c.points_to}'")
        if c.node is None and c.npc is None:
            err(f"{at}: needs a node or an npc where it can be found")
        if c.node is not None and c.node not in nodes:
            err(f"{at}: unknown node '{c.node}'")
        if c.npc is not None and c.npc not in npcs:
            err(f"{at}: unknown npc '{c.npc}'")
        if c.fact.visibility != "discoverable":
            err(f"{at}: a clue's fact must be discoverable")
    for t in graph.triggers:
        at = f"triggers.{t.id}"
        expr(f"{at}.when", t.when)
        for i, e in enumerate(t.effects):
            where = f"{at}.effects[{i}]"
            if e.op == "set_flag" and e.flag not in flags:
                err(f"{where}: unknown flag '{e.flag}'")
            if e.op == "reveal":
                if e.target not in facts and e.target not in clues:
                    err(f"{where}: unknown fact or clue '{e.target}'")
                elif e.target in facts and fact_vis[e.target] == "gm_only":
                    err(f"{where}: can't reveal gm_only fact '{e.target}' (make it discoverable)")
            if e.op in ("gain_item", "lose_item"):
                if e.target is None and not e.text.strip():
                    err(f"{where}: give an item ID (target) or the gear's name (text)")
                elif e.target is not None and e.target not in sys_items:
                    err(f"{where}: unknown item '{e.target}'")
                if not isinstance(e.value, int) or isinstance(e.value, bool) or not 1 <= e.value <= 20:
                    err(f"{where}: value is the quantity, a whole number from 1 to 20")
            if e.op == "move_npc":
                if e.target not in npcs:
                    err(f"{where}: unknown npc '{e.target}'")
                if e.to is not None and e.to not in nodes:
                    err(f"{where}: unknown node '{e.to}'")
    for e in graph.endings:
        expr(f"endings.{e.id}.when", e.when)
        if e.text.visibility == "gm_only":
            err(f"endings.{e.id}: text is gm_only but is shown when the ending is reached (make it discoverable)")
    return errors


def _amount_error(text: str) -> str:
    """'' if ``text`` is a positive whole number or dice notation."""
    t = text.strip()
    if t.isdigit():
        return "" if int(t) >= 1 else "must be at least 1"
    try:
        parse_dice(t)
    except ExprError:
        return "is not a number or dice"
    return ""


def thin_conclusions(graph: ModuleGraph, paths: int = 3) -> list[str]:
    """C9: conclusions reachable by fewer than ``paths`` clues (a review warning, not an error)."""
    counts = {c.id: 0 for c in graph.conclusions}
    for clue in graph.clues:
        if clue.points_to in counts:
            counts[clue.points_to] += 1
    return [f"conclusion '{cid}' has {n} clue(s), fewer than {paths}" for cid, n in counts.items() if n < paths]
