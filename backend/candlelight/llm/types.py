"""Request and response shapes shared by the model client and its backends."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from candlelight.data.models import Agent, Tier


@dataclass(frozen=True)
class Part:
    """One piece of user content: text, or a PNG image (sent before the text)."""

    text: str | None = None
    image_png: bytes | None = None
    image_size: tuple[int, int] | None = None  # (width, height) in pixels, for token estimates


@dataclass(frozen=True)
class ModelRequest:
    """A call by agent ID. ``system_extra`` is appended to the agent's prompt as part of the
    stable, cached prefix (H10); ``parts`` is the changing content. ``meta`` is not sent."""

    agent_id: str
    parts: tuple[Part, ...]
    custom_id: str
    system_extra: str = ""
    meta: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)
    tier: str | None = None  # overrides the agent's tier (H7 escalation, N4 step-up)
    escalated: bool = False  # logged on the cost row (H7)


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class ResolvedCall:
    """A request with its agent, tier and prompt resolved from data (H1, H2)."""

    request: ModelRequest
    agent: Agent
    tier_id: str
    tier: Tier
    system_text: str
    output_model: type[BaseModel]
    json_schema: dict[str, Any]
    request_hash: str
    tools: list[dict[str, Any]] | None = None  # tool definitions instead of a structured output (N2)


@dataclass(frozen=True)
class RawResponse:
    custom_id: str
    text: str | None
    usage: Usage
    model: str
    latency_s: float = 0.0
    error: str | None = None


@dataclass(frozen=True)
class ModelResult:
    request: ModelRequest
    agent_id: str
    tier_id: str
    model: str
    backend: str
    batch: bool
    usage: Usage
    cost_usd: float
    parsed: BaseModel | None
    error: str | None = None
    raw_text: str | None = None  # the model's output as received, for repair prompts
    request_hash: str = ""
    latency_s: float = 0.0
    escalated: bool = False


def request_hash(agent_id: str, system_text: str, parts: tuple[Part, ...], schema: dict[str, Any]) -> str:
    """Stable key for fakes and recordings: what the model sees, not which model sees it."""
    h = hashlib.sha256()
    h.update(agent_id.encode())
    h.update(system_text.encode())
    h.update(json.dumps(schema, sort_keys=True).encode())
    for p in parts:
        if p.text is not None:
            h.update(b"T" + p.text.encode())
        if p.image_png is not None:
            h.update(b"I" + hashlib.sha256(p.image_png).digest())
    return h.hexdigest()[:32]
