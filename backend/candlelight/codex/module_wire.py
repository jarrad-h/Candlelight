"""The module compiler's structured-output shape and its conversion to module graph v1 (C9, m3).

Same rules as ``wire.py`` for systems: every field required, no unions, "" (or -1, or an empty
list) means "not set", so the request stays inside the API's structured-output limits. The
module compiles in four sections, each its own call and cache entry:

- ``map``: premise, start node, nodes with descriptions, details and exits;
- ``npcs``: NPCs with motives, voice, secrets and stat blocks;
- ``clues``: conclusions and the clues that point to them (with relocation hints, N6);
- ``rules``: flags, hazards, timers, triggers and endings.

``wire_to_graph`` builds a ``ModuleGraph`` (pydantic rejects malformed output, which feeds the
repair loop); ``graph_to_wire`` goes the other way, for fixtures and the round-trip test.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.data.module_graph import ModuleGraph

VIS = Literal["known", "discoverable", "gm_only"]
KNOW = Literal["unknown", "rumoured", "known", "visited", "cleared"]


class W(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WOut(W):
    schema_version: ClassVar[int] = 1


class WFact(W):
    id: str = Field(description="lowercase_snake_case, unique across the whole module")
    text: str = Field(description="In your own words; never long quotations")
    visibility: VIS
    page: int = Field(description="Source page; 0 if unknown")


class WExit(W):
    to: str = Field(description="Node ID")
    name: str = Field(description="How the player sees the way, e.g. 'Service ladder down'")
    visibility: VIS
    requires: str = Field(description="Expression that must be true to use it, or empty")
    locked_text: str = Field(description="Shown while locked, or empty")


class WNode(W):
    id: str
    name: str
    start_knowledge: KNOW
    description: WFact
    details: list[WFact]
    exits: list[WExit]
    set_piece: bool
    gm_notes: str = Field(description="GM-only notes for the Narrator, or empty")


class CompileMap(WOut):
    overview: str = Field(description="Spoiler-free premise the player may read")
    gm_overview: str = Field(description="The secret shape of the adventure (GM only)")
    start_node: str
    crunch_override: str = Field(description="Dial preset ID, or empty")
    nodes: list[WNode]


class WKeyValue(W):
    key: str
    value: str


class WKeyInt(W):
    key: str = Field(description="System stat or save ID")
    value: int


class WNpc(W):
    id: str
    name: str
    node: str = Field(description="Starting node ID, or empty when off-stage")
    description: WFact
    motive: WFact
    voice: WFact
    secrets: list[WFact]
    has_stats: bool
    stat_values: list[WKeyInt]
    health: int = Field(description="Health from the stat block; -1 if none")
    stat_fields: list[WKeyValue] = Field(description="Other stat-block entries (attacks, armour)")
    stats_page: int = Field(description="Page of the stat block; 0 if none")
    start_attitude: str
    descriptor: str = Field(description="How a stranger sees them before learning their name: 'a wiry miner'")
    start_known: Literal["stranger", "introduced"] = Field(
        description="introduced only if the character knows their name from the start"
    )
    start_task: str = Field(description="GM only: what they are doing when play starts, or empty")
    appearance: str = Field(description="One spoiler-free line on how they look, or empty")
    carries: list[str] = Field(description="What can be taken from them: system item IDs, or names of other gear")
    start_presence: Literal["visible", "obscured", "hiding", "remote"] = Field(
        description="At the start: visible (in plain sight), obscured (there but not obvious), hiding, remote (radio)"
    )


class CompileNpcs(WOut):
    attitudes: list[str] = Field(description="Attitude scale from worst to best")
    npcs: list[WNpc]


class WConclusion(W):
    id: str
    text: str


class WClue(W):
    id: str
    fact: WFact = Field(description="Must be discoverable")
    points_to: str = Field(description="Conclusion ID")
    node: str = Field(description="Node where it is found, or empty")
    npc: str = Field(description="NPC who has it, or empty")
    how: str = Field(description="How it is found (search, talk, a check)")
    relocate_hint: str = Field(description="GM only: where it could move if its holder is lost, by module intent")
    added: bool = Field(description="true if you added this clue to give a conclusion three paths")


class CompileClues(WOut):
    conclusions: list[WConclusion]
    clues: list[WClue]


class WFlag(W):
    id: str
    description: str
    narrator_sets: bool
    initial: str = Field(description="'false', 'true', a number or a word")


class WHazard(W):
    node: str
    id: str
    fact: WFact
    mechanic: str = Field(description="System mechanic ID")
    inputs: list[WKeyValue] = Field(description="Mechanic input name -> expression")
    fires: Literal["on_enter", "on_failed_check"]
    once: bool
    when: str = Field(description="Expression, or empty")


class WTimer(W):
    node: str = Field(description="Node the timer counts at (ignored when anywhere)")
    id: str
    name: str
    turns: int = Field(description="Turns until it fires; 0 when it runs on in-game minutes")
    minutes: str = Field(description="In-game minutes as a number or dice ('10', '1d10+20'), or empty")
    repeat: bool = Field(description="Fires every interval, counting up in its flag")
    exact: bool = Field(description="True only for a countdown the player is told about; otherwise it varies")
    sets_flag: str
    anywhere: bool
    when: str = Field(description="Expression, or empty")
    visibility: VIS


class WInterpretation(W):
    id: str
    text: str = Field(description="What the module says that doesn't fit the system, paraphrased")
    reading: str = Field(description="How to rule it in this system")
    reason: str
    page: int
    confidence: float


class CompileTimers(WOut):
    clock_start: int = Field(description="Time of day play starts, in minutes after midnight; -1 if not given")
    flags: list[WFlag] = Field(description="Flags the timers set")
    timers: list[WTimer]
    interpretations: list[WInterpretation]


class WEffect(W):
    op: Literal["set_flag", "reveal", "move_npc", "note", "gain_item", "lose_item"]
    flag: str = Field(description="set_flag: flag ID, else empty")
    value: str = Field(description="set_flag: 'true', 'false', a number or a word; gain/lose_item: quantity")
    target: str = Field(description="reveal: fact or clue ID; move_npc: NPC ID; gain/lose_item: item ID; else empty")
    to: str = Field(description="move_npc: node ID, or empty to take them off-stage")
    text: str = Field(description="note: ledger text; gain/lose_item: name of gear not in the item list")


class WTrigger(W):
    id: str
    when: str
    once: bool
    effects: list[WEffect]


class WEnding(W):
    id: str
    name: str
    when: str
    text: WFact = Field(description="Shown when the ending is reached: make it discoverable")


class CompileRules(WOut):
    flags: list[WFlag]
    hazards: list[WHazard]
    triggers: list[WTrigger]
    endings: list[WEnding]


MODULE_SECTIONS: tuple[tuple[str, type[WOut]], ...] = (
    ("map", CompileMap),
    ("npcs", CompileNpcs),
    ("clues", CompileClues),
    ("timers", CompileTimers),  # m4: split from rules (grammar size); writes the flags its timers set
    ("rules", CompileRules),
)


class WireError(ValueError):
    """Wire output that can't become a graph; one message per problem."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def module_section_of(error: str) -> str:
    """Which section owns a module-graph validation error, from its leading path."""
    head = error.split(":", 1)[0].strip()
    if ".timers." in head:
        return "timers"
    if ".hazards." in head:
        return "rules"
    root = head.split(".", 1)[0].split("[", 1)[0]
    if root in ("timers", "interpretations", "clock_start"):  # the timers section, wherever they sit
        return "timers"
    if root == "hazards":
        return "rules"
    if root in ("npcs", "attitudes"):
        return "npcs"
    if root in ("clues", "conclusions"):
        return "clues"
    if root in ("flags", "triggers", "endings"):
        return "rules"
    if root.startswith("facts"):  # duplicate fact IDs: the section that wrote it is unknown
        return "map"
    return "map"


# --- wire -> graph -----------------------------------------------------------------------------


def _value(text: str) -> bool | int | str:
    t = text.strip()
    if t.lower() in ("true", "false"):
        return t.lower() == "true"
    try:
        return int(t)
    except ValueError:
        return t


def _fact(f: dict) -> dict:
    return {"id": f["id"], "text": f["text"], "visibility": f["visibility"], "source_page": f["page"] or None}


def _opt(s: str) -> str | None:
    return s if s else None


def wire_to_graph(sections: dict[str, dict], module_id: str, name: str, system: str) -> ModuleGraph:
    m, n, c, t_sec, r = (sections[k] for k, _ in MODULE_SECTIONS)
    hazards: dict[str, list] = {}
    for h in r["hazards"]:
        hazards.setdefault(h["node"], []).append(
            {
                "id": h["id"],
                "fact": _fact(h["fact"]),
                "mechanic": h["mechanic"],
                "inputs": {kv["key"]: kv["value"] for kv in h["inputs"]},
                "fires": h["fires"],
                "once": h["once"],
                "when": _opt(h["when"]),
            }
        )
    node_ids = {x["id"] for x in m["nodes"]}
    timers: dict[str, list] = {}
    for t in t_sec["timers"]:
        # An ``anywhere`` timer counts on every turn, so its node doesn't matter: the compiler may
        # leave it empty (found on the first Ypsilon 14 compile); it is filed under the start node.
        node = m["start_node"] if t["anywhere"] and t["node"] not in node_ids else t["node"]
        timers.setdefault(node, []).append(
            {
                "id": t["id"],
                "name": t["name"],
                "turns": t["turns"] if t["turns"] > 0 else None,
                "minutes": t["minutes"].strip() or None,
                "repeat": t["repeat"],
                "exact": t["exact"],
                "sets_flag": t["sets_flag"],
                "anywhere": t["anywhere"],
                "when": _opt(t["when"]),
                "visibility": t["visibility"],
            }
        )
    errors = [f"hazards.{h['id']}: unknown node '{h['node']}'" for h in r["hazards"] if h["node"] not in node_ids]
    errors += [
        f"timers.{t['id']}: unknown node '{t['node']}' (set a node, or anywhere true)"
        for t in t_sec["timers"]
        if t["node"] not in node_ids and not t["anywhere"]
    ]
    if errors:
        raise WireError(errors)
    nodes = [
        {
            "id": x["id"],
            "name": x["name"],
            "start_knowledge": x["start_knowledge"],
            "description": _fact(x["description"]),
            "details": [_fact(f) for f in x["details"]],
            "exits": [
                {
                    "to": e["to"],
                    "name": e["name"],
                    "visibility": e["visibility"],
                    "requires": _opt(e["requires"]),
                    "locked_text": e["locked_text"],
                }
                for e in x["exits"]
            ],
            "hazards": hazards.get(x["id"], []),
            "timers": timers.get(x["id"], []),
            "set_piece": x["set_piece"],
            "gm_notes": x["gm_notes"],
        }
        for x in m["nodes"]
    ]
    npcs = []
    for p in n["npcs"]:
        stats = None
        if p["has_stats"]:
            stats = {
                "values": {kv["key"]: kv["value"] for kv in p["stat_values"]},
                "health": None if p["health"] < 0 else p["health"],
                "fields": {kv["key"]: kv["value"] for kv in p["stat_fields"]},
                "source_page": p["stats_page"] or None,
            }
        npcs.append(
            {
                "id": p["id"],
                "name": p["name"],
                "node": _opt(p["node"]),
                "description": _fact(p["description"]),
                "motive": _fact(p["motive"]),
                "voice": _fact(p["voice"]),
                "secrets": [_fact(f) for f in p["secrets"]],
                "stats": stats,
                "start_attitude": p["start_attitude"],
                "descriptor": p["descriptor"],
                "start_known": p["start_known"],
                "start_task": p["start_task"],
                "appearance": p["appearance"],
                "carries": [x for x in p["carries"] if x.strip()],
                "start_presence": p["start_presence"],
            }
        )
    clues = [
        {
            "id": x["id"],
            "fact": _fact(x["fact"]),
            "points_to": x["points_to"],
            "node": _opt(x["node"]),
            "npc": _opt(x["npc"]),
            "how": x["how"],
            "relocate_hint": x["relocate_hint"],
            "added": x["added"],
        }
        for x in c["clues"]
    ]
    triggers = [
        {
            "id": t["id"],
            "when": t["when"],
            "once": t["once"],
            "effects": [
                {
                    "op": e["op"],
                    "flag": _opt(e["flag"]),
                    "value": _value(e["value"]) if e["value"] else True,
                    "target": _opt(e["target"]),
                    "to": _opt(e["to"]),
                    "text": e["text"],
                }
                for e in t["effects"]
            ],
        }
        for t in r["triggers"]
    ]
    data = {
        "id": module_id,
        "name": name,
        "system": system,
        "overview": m["overview"],
        "gm_overview": m["gm_overview"],
        "start_node": m["start_node"],
        "attitudes": n["attitudes"],
        "crunch_override": _opt(m["crunch_override"]),
        "flags": [
            {
                "id": f["id"],
                "description": f["description"],
                "narrator_sets": f["narrator_sets"],
                "initial": _value(f["initial"]) if f["initial"] else False,
            }
            for f in r["flags"] + t_sec["flags"]
        ],
        "nodes": nodes,
        "npcs": npcs,
        "clues": clues,
        "conclusions": [{"id": x["id"], "text": x["text"], "visibility": "gm_only"} for x in c["conclusions"]],
        "triggers": triggers,
        "clock_start": t_sec["clock_start"] if t_sec["clock_start"] >= 0 else None,
        "interpretations": [
            {
                "id": i["id"],
                "text": i["text"],
                "reading": i["reading"],
                "reason": i["reason"],
                "page": i["page"] or None,
                "confidence": i["confidence"],
            }
            for i in t_sec["interpretations"]
        ],
        "endings": [
            {"id": e["id"], "name": e["name"], "when": e["when"], "text": _fact(e["text"])} for e in r["endings"]
        ],
    }
    if not data["attitudes"]:
        del data["attitudes"]  # the default scale
    return ModuleGraph.model_validate(data)


# --- graph -> wire (fixtures, round-trip test) --------------------------------------------------


def _wfact(f) -> dict:
    return {"id": f.id, "text": f.text, "visibility": f.visibility, "page": f.source_page or 0}


def _wvalue(v: bool | int | str) -> str:
    return str(v).lower() if isinstance(v, bool) else str(v)


def _wflag(f) -> dict:
    return {"id": f.id, "description": f.description, "narrator_sets": f.narrator_sets, "initial": _wvalue(f.initial)}


def graph_to_wire(g: ModuleGraph) -> dict[str, dict]:
    """Flags a timer sets go to the timers section; the rest to rules (the order is kept)."""
    timer_flags = {t.sets_flag for x in g.nodes for t in x.timers}
    return {
        "map": {
            "overview": g.overview,
            "gm_overview": g.gm_overview,
            "start_node": g.start_node,
            "crunch_override": g.crunch_override or "",
            "nodes": [
                {
                    "id": x.id,
                    "name": x.name,
                    "start_knowledge": x.start_knowledge,
                    "description": _wfact(x.description),
                    "details": [_wfact(f) for f in x.details],
                    "exits": [
                        {
                            "to": e.to,
                            "name": e.name,
                            "visibility": e.visibility,
                            "requires": e.requires or "",
                            "locked_text": e.locked_text,
                        }
                        for e in x.exits
                    ],
                    "set_piece": x.set_piece,
                    "gm_notes": x.gm_notes,
                }
                for x in g.nodes
            ],
        },
        "npcs": {
            "attitudes": list(g.attitudes),
            "npcs": [
                {
                    "id": p.id,
                    "name": p.name,
                    "node": p.node or "",
                    "description": _wfact(p.description),
                    "motive": _wfact(p.motive),
                    "voice": _wfact(p.voice),
                    "secrets": [_wfact(f) for f in p.secrets],
                    "has_stats": p.stats is not None,
                    "stat_values": [{"key": k, "value": v} for k, v in (p.stats.values if p.stats else {}).items()],
                    "health": p.stats.health if p.stats and p.stats.health is not None else -1,
                    "stat_fields": [{"key": k, "value": v} for k, v in (p.stats.fields if p.stats else {}).items()],
                    "stats_page": (p.stats.source_page or 0) if p.stats else 0,
                    "start_attitude": p.start_attitude,
                    "descriptor": p.descriptor,
                    "start_known": p.start_known,
                    "start_task": p.start_task,
                    "appearance": p.appearance,
                    "carries": list(p.carries),
                    "start_presence": p.start_presence
                    or ("visible" if p.description.visibility == "known" else "hiding"),
                }
                for p in g.npcs
            ],
        },
        "clues": {
            "conclusions": [{"id": x.id, "text": x.text} for x in g.conclusions],
            "clues": [
                {
                    "id": x.id,
                    "fact": _wfact(x.fact),
                    "points_to": x.points_to,
                    "node": x.node or "",
                    "npc": x.npc or "",
                    "how": x.how,
                    "relocate_hint": x.relocate_hint,
                    "added": x.added,
                }
                for x in g.clues
            ],
        },
        "timers": {
            "clock_start": g.clock_start if g.clock_start is not None else -1,
            "flags": [_wflag(f) for f in g.flags if f.id in timer_flags],
            "timers": [
                {
                    "node": x.id,
                    "id": t.id,
                    "name": t.name,
                    "turns": t.turns or 0,
                    "minutes": t.minutes or "",
                    "repeat": t.repeat,
                    "exact": t.exact,
                    "sets_flag": t.sets_flag,
                    "anywhere": t.anywhere,
                    "when": t.when or "",
                    "visibility": t.visibility,
                }
                for x in g.nodes
                for t in x.timers
            ],
            "interpretations": [
                {
                    "id": i.id,
                    "text": i.text,
                    "reading": i.reading,
                    "reason": i.reason,
                    "page": i.page or 0,
                    "confidence": i.confidence,
                }
                for i in g.interpretations
            ],
        },
        "rules": {
            "flags": [_wflag(f) for f in g.flags if f.id not in timer_flags],
            "hazards": [
                {
                    "node": x.id,
                    "id": h.id,
                    "fact": _wfact(h.fact),
                    "mechanic": h.mechanic,
                    "inputs": [{"key": k, "value": v} for k, v in h.inputs.items()],
                    "fires": h.fires,
                    "once": h.once,
                    "when": h.when or "",
                }
                for x in g.nodes
                for h in x.hazards
            ],
            "triggers": [
                {
                    "id": t.id,
                    "when": t.when,
                    "once": t.once,
                    "effects": [
                        {
                            "op": e.op,
                            "flag": e.flag or "",
                            "value": _wvalue(e.value),
                            "target": e.target or "",
                            "to": e.to or "",
                            "text": e.text,
                        }
                        for e in t.effects
                    ],
                }
                for t in g.triggers
            ],
            "endings": [{"id": e.id, "name": e.name, "when": e.when, "text": _wfact(e.text)} for e in g.endings],
        },
    }
