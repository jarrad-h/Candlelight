"""Agent output schemas stay within Anthropic structured-output limits: at most 24 optional
and 16 union-typed properties per request (we aim for none), and no recursion."""

from __future__ import annotations

import copy
import json

import pytest
from candlelight.codex.wire import CompileOutput, schema_to_wire, wire_to_fields
from candlelight.data.system_schema import SystemSchema, check_system_schema
from candlelight.llm.client import output_json_schema
from candlelight.llm.schemas import OUTPUT_SCHEMAS
from conftest import REPO


def _complexity(schema: dict) -> tuple[int, int]:
    optional = unions = 0

    def is_union(node: dict) -> bool:
        return "anyOf" in node or "oneOf" in node or isinstance(node.get("type"), list)

    def walk(node):
        nonlocal optional, unions
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                required = set(node.get("required", []))
                for name, prop in node["properties"].items():
                    optional += name not in required
                    unions += is_union(prop) or (prop.get("type") == "array" and is_union(prop.get("items", {})))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return optional, unions


@pytest.mark.parametrize("name", sorted(n for n in OUTPUT_SCHEMAS if n != "narration"))  # narration: tool calls
def test_output_schema_within_api_limits(name):
    schema = output_json_schema(OUTPUT_SCHEMAS[name])
    optional, unions = _complexity(schema)
    assert (optional, unions) == (0, 0), f"{name}: {optional} optional, {unions} union properties"
    assert "oneOf" not in json.dumps(schema)


def test_wire_round_trip_keeps_the_schema():
    raw = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())["system"]
    schema = SystemSchema.model_validate(raw)
    fields = wire_to_fields(CompileOutput.model_validate(schema_to_wire(schema)))
    rebuilt = SystemSchema(
        schema_version=schema.schema_version,
        id=schema.id,
        name=schema.name,
        sources=schema.sources,
        tables=schema.tables,
        items=schema.items,
        reference_tables=schema.reference_tables,
        **fields,
    )
    assert rebuilt == schema
    assert check_system_schema(rebuilt) == []


def test_wire_errors_surface_as_validation_errors():
    raw = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())["system"]
    wire = schema_to_wire(SystemSchema.model_validate(raw))
    bad = copy.deepcopy(wire)
    bad["stats"][0]["id"] = "STR"
    bad["mechanics"][0]["steps"][0]["store_as"] = ""
    fields = wire_to_fields(CompileOutput.model_validate(bad))
    with pytest.raises(ValueError) as exc:
        SystemSchema(schema_version=1, id="x", name="x", sources=[], **fields)
    text = str(exc.value)
    assert "stats.0.id" in text and "store_as" in text


def test_row_gear_errors_go_to_the_gear_section():
    from candlelight.codex.wire import section_of

    assert section_of("tables.loadout.rows[2]: grants unknown item 'laser'") == "gear"
    assert section_of("table_items[0]: unknown table 'x'") == "gear"
    assert section_of("action_map[3] (attack): unknown resolution 'x'") == "actions"
    assert section_of("creation.roll_kit.when: unknown name 'x'") == "creation"
    assert section_of("tables.loadout: no rows") == "core"


# Largest output schema the API has accepted so far (Ypsilon 14's module rules section, 2026-12-01);
# a 6.1k creation schema was refused as "compiled grammar is too large". Checked here so a schema
# that grows past what is known to work fails the health check before any paid run.
GRAMMAR_BUDGET_CHARS = 4700


@pytest.mark.parametrize("name", sorted(n for n in OUTPUT_SCHEMAS if n != "narration"))
def test_output_schema_stays_under_the_known_grammar_size(name):
    size = len(json.dumps(output_json_schema(OUTPUT_SCHEMAS[name])))
    assert size <= GRAMMAR_BUDGET_CHARS, f"{name}: {size} chars; split the section (API grammar limit)"
