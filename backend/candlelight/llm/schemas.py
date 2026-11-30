"""Every structured-output schema and tool set an agent may name in data (H2)."""

from __future__ import annotations

from pydantic import BaseModel

from candlelight.codex.records import OUTPUT_SCHEMAS as CODEX_SCHEMAS
from candlelight.harness.outputs import GAME_OUTPUT_SCHEMAS, TOOL_SETS

OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {**CODEX_SCHEMAS, **GAME_OUTPUT_SCHEMAS}

__all__ = ["OUTPUT_SCHEMAS", "TOOL_SETS"]
