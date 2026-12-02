"""C9 (m3): the module compiler's wire shape converts to module graph v1 and back."""

from __future__ import annotations

import copy
import json

import pytest
from candlelight.codex.module_wire import MODULE_SECTIONS, graph_to_wire, module_section_of, wire_to_graph
from candlelight.data.module_graph import ModuleGraph, check_module_graph, thin_conclusions
from candlelight.data.system_schema import SystemSchema
from conftest import REPO


def _scenario() -> tuple[SystemSchema, ModuleGraph]:
    raw = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())
    return SystemSchema.model_validate(raw["system"]), ModuleGraph.model_validate(raw["module"])


def test_round_trip_keeps_the_graph():
    system, graph = _scenario()
    wire = graph_to_wire(graph)
    for name, model in MODULE_SECTIONS:
        model.model_validate(wire[name])  # every section is valid model output
    rebuilt = wire_to_graph(wire, graph.id, graph.name, graph.system)
    assert rebuilt.model_dump(exclude={"flags"}) == graph.model_dump(exclude={"flags"})
    # timer flags come back after the others (two sections write them)
    assert sorted(rebuilt.flags, key=lambda f: f.id) == sorted(graph.flags, key=lambda f: f.id)
    assert check_module_graph(rebuilt, system) == []


def test_empty_attitudes_fall_back_to_the_default_scale():
    _, graph = _scenario()
    wire = graph_to_wire(graph)
    wire["npcs"]["attitudes"] = []
    assert wire_to_graph(wire, graph.id, graph.name, graph.system).attitudes == ModuleGraph.model_fields[
        "attitudes"
    ].get_default(call_default_factory=True)


def test_hazard_on_unknown_node_is_an_error():
    _, graph = _scenario()
    wire = graph_to_wire(graph)
    if not wire["rules"]["hazards"]:
        pytest.skip("scenario has no hazards")
    wire = copy.deepcopy(wire)
    wire["rules"]["hazards"][0]["node"] = "nowhere"
    with pytest.raises(ValueError, match="unknown node 'nowhere'"):
        wire_to_graph(wire, graph.id, graph.name, graph.system)


def test_validation_errors_map_to_their_section():
    assert module_section_of("nodes.a.exits.b.requires: bad") == "map"
    assert module_section_of("nodes.a.hazards.h: unknown mechanic 'x'") == "rules"
    assert module_section_of("nodes.a.timers.t: unknown flag 'x'") == "timers"  # m4: own section
    assert module_section_of("npcs.doc: unknown node 'x'") == "npcs"
    assert module_section_of("clues.c1: points to unknown conclusion 'x'") == "clues"
    assert module_section_of("triggers.t.effects[0]: unknown flag 'x'") == "rules"
    assert module_section_of("endings.e: text is gm_only") == "rules"
    assert module_section_of("timers.t: unknown node ''") == "timers"  # first Ypsilon 14 compile
    assert module_section_of("interpretations: duplicate id 'x'") == "timers"
    assert module_section_of("hazards.h: unknown node 'x'") == "rules"


def test_thin_conclusions_lists_conclusions_with_fewer_than_three_clues():
    _, graph = _scenario()
    wire = graph_to_wire(graph)
    wire["clues"]["conclusions"].append({"id": "lonely", "text": "Nothing points here"})
    g = wire_to_graph(wire, graph.id, graph.name, graph.system)
    assert any("'lonely' has 0 clue(s)" in w for w in thin_conclusions(g))


def test_anywhere_timer_needs_no_node():
    """First Ypsilon 14 compile: anywhere timers came with node '' and the graph failed."""
    _, graph = _scenario()
    wire = graph_to_wire(graph)
    t = next(t for t in wire["timers"]["timers"] if t["anywhere"])
    t["node"] = ""
    rebuilt = wire_to_graph(wire, graph.id, graph.name, graph.system)
    start = next(n for n in rebuilt.nodes if n.id == graph.start_node)
    assert t["id"] in [x.id for x in start.timers]
    t["anywhere"] = False
    with pytest.raises(ValueError, match="set a node, or anywhere true"):
        wire_to_graph(wire, graph.id, graph.name, graph.system)
