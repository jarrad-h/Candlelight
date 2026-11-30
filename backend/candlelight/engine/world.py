"""The static content a session runs on: a compiled system schema plus a module graph, with
indexes by ID. Read-only; the engine never changes it."""

from __future__ import annotations

from dataclasses import dataclass, field

from candlelight.data.module_graph import Clue, Fact, ModuleGraph, Node, Npc, all_facts
from candlelight.data.system_schema import (
    ActionMapping,
    ConditionDef,
    Mechanic,
    ReferenceTable,
    Resolution,
    ResourceDef,
    SkillDef,
    StatDef,
    SystemSchema,
    Table,
)


@dataclass
class World:
    system: SystemSchema
    graph: ModuleGraph
    stats: dict[str, StatDef] = field(init=False)
    saves: dict[str, StatDef] = field(init=False)
    resources: dict[str, ResourceDef] = field(init=False)
    resolutions: dict[str, Resolution] = field(init=False)
    mechanics: dict[str, Mechanic] = field(init=False)
    tables: dict[str, Table] = field(init=False)
    reference_tables: dict[str, ReferenceTable] = field(init=False)
    conditions: dict[str, ConditionDef] = field(init=False)
    skills: dict[str, SkillDef] = field(init=False)
    actions: dict[str, ActionMapping] = field(init=False)
    nodes: dict[str, Node] = field(init=False)
    npcs: dict[str, Npc] = field(init=False)
    clues: dict[str, Clue] = field(init=False)
    facts: dict[str, Fact] = field(init=False)
    clue_by_fact: dict[str, Clue] = field(init=False)

    def __post_init__(self) -> None:
        s, g = self.system, self.graph
        self.stats = {x.id: x for x in s.stats}
        self.saves = {x.id: x for x in s.saves}
        self.resources = {x.id: x for x in s.resources}
        self.resolutions = {x.id: x for x in s.resolutions}
        self.mechanics = {x.id: x for x in s.mechanics}
        self.tables = {x.id: x for x in s.tables}
        self.reference_tables = {x.id: x for x in s.reference_tables}
        self.conditions = {x.id: x for x in s.conditions}
        self.skills = {x.id: x for x in s.skills}
        self.actions = {x.intent: x for x in s.action_map}
        self.nodes = {x.id: x for x in g.nodes}
        self.npcs = {x.id: x for x in g.npcs}
        self.clues = {x.id: x for x in g.clues}
        self.facts = all_facts(g)
        self.clue_by_fact = {c.fact.id: c for c in g.clues}

    @property
    def default_resolution(self) -> str:
        return self.system.resolutions[0].id

    def label(self, target: str) -> str:
        """'stats.reflex' -> 'Reflex' for the UI and the Narrator."""
        root, _, ident = target.partition(".")
        table = {"stats": self.stats, "saves": self.saves, "resources": self.resources}.get(root)
        if table and ident in table:
            return table[ident].name
        return target
