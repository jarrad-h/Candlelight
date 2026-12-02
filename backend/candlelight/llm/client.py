"""The one model client (H1, H2, H9, K1). Code names an agent; data decides the tier, the
model, the prompt, the output schema and whether the Batch API is used. Every call writes a
cost-log row. Nothing else in the codebase talks to a model provider.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from functools import cache
from pathlib import Path

import anthropic  # used only for transform_schema (no network)
from pydantic import BaseModel, ValidationError

from candlelight.data.loader import Definitions
from candlelight.llm.backends import AnthropicBackend, Backend, FakeBackend, RecordedBackend
from candlelight.llm.pricing import cost_usd
from candlelight.llm.schemas import OUTPUT_SCHEMAS, TOOL_SETS
from candlelight.llm.types import ModelRequest, ModelResult, Part, RawResponse, ResolvedCall, request_hash
from candlelight.store.cost_log import CostLog, CostRow

BACKEND_ENV = "CANDLELIGHT_MODEL_BACKEND"
BACKENDS = ("fake", "recorded", "live")
CUSTOM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ModelClientError(Exception):
    pass


class SpendCapError(ModelClientError):
    """K2: the session reached its spend cap; live calls stop."""


TextSink = Callable[[str], Awaitable[None] | None]


@cache
def tool_definitions(tool_set: str) -> tuple[dict, ...]:
    """Tool definitions for the API from a tool set's beat models (N2). The ``type`` field is the
    tool name, so it is left out of the input schema."""
    tools = []
    for name, model in TOOL_SETS[tool_set].items():
        schema = anthropic.transform_schema(model.model_json_schema())
        schema.get("properties", {}).pop("type", None)
        if "required" in schema:
            schema["required"] = [r for r in schema["required"] if r != "type"]
        tools.append({"name": name, "description": (model.__doc__ or name).strip(), "input_schema": schema})
    return tuple(tools)


@cache
def output_json_schema(model: type[BaseModel]) -> dict:
    return anthropic.transform_schema(model.model_json_schema())


class ModelClient:
    def __init__(self, definitions: Callable[[], Definitions], backend: Backend, cost_log: CostLog):
        self._defs = definitions
        self.backend = backend
        self.cost_log = cost_log

    @property
    def defs(self) -> Definitions:
        return self._defs()

    def model_for(self, agent_id: str) -> tuple[str, str]:
        """(tier ID, model ID) an agent resolves to right now (D2 `tier` command uses this)."""
        defs = self.defs
        if agent_id not in defs.agents:
            raise ModelClientError(f"unknown agent '{agent_id}'")
        tier_id = defs.agents[agent_id].tier
        return tier_id, defs.tiers[tier_id].model

    def system_text(self, agent_id: str, extra: str = "") -> str:
        text = self.defs.prompt_path(agent_id).read_text(encoding="utf-8").strip()
        for skill in self.defs.agents[agent_id].skills:  # stable: stays in the cached prefix (H10)
            text += "\n\n" + (self.defs.prompts_dir / skill).read_text(encoding="utf-8").strip()
        return f"{text}\n\n{extra.strip()}" if extra.strip() else text

    def resolve(self, request: ModelRequest) -> ResolvedCall:
        defs = self.defs
        if request.agent_id not in defs.agents:
            raise ModelClientError(f"unknown agent '{request.agent_id}'")
        if not CUSTOM_ID_RE.match(request.custom_id):
            raise ModelClientError(f"custom_id '{request.custom_id}' must be 1-64 of [A-Za-z0-9_-]")
        agent = defs.agents[request.agent_id]
        tier_id = request.tier or agent.tier
        if tier_id not in defs.tiers:
            raise ModelClientError(f"unknown tier '{tier_id}' for agent '{request.agent_id}'")
        tier = defs.tiers[tier_id]
        if self.backend.name == "live" and tier.provider != "anthropic":
            raise ModelClientError(
                f"tier '{tier_id}' uses provider '{tier.provider}', which has no live "
                "backend yet (Gemini arrives with the m6 asset pipeline)"
            )
        model = OUTPUT_SCHEMAS[agent.output_schema]
        tools = [dict(t) for t in tool_definitions(agent.tools)] if agent.tools else None
        schema = {"tools": tools} if tools else output_json_schema(model)
        system = self.system_text(request.agent_id, request.system_extra)
        if agent.task_prompt:  # first in the user content, after the cached prefix (H10)
            task = (defs.prompts_dir / agent.task_prompt).read_text(encoding="utf-8").strip()
            request = replace(request, parts=(Part(text=task), *request.parts))
        return ResolvedCall(
            request=request,
            agent=agent,
            tier_id=tier_id,
            tier=tier,
            system_text=system,
            output_model=model,
            json_schema=schema,
            request_hash=request_hash(request.agent_id, system, request.parts, schema),
            tools=tools,
        )

    def _finish(self, call: ResolvedCall, raw: RawResponse, batch: bool, session: str, turn: int | None) -> ModelResult:
        parsed = None
        error = raw.error
        if raw.text is not None and error is None:
            try:
                parsed = call.output_model.model_validate(json.loads(raw.text))
            except (json.JSONDecodeError, ValidationError) as e:
                error = f"output does not match {call.agent.output_schema}: {str(e).splitlines()[0]}"
        cost = cost_usd(raw.usage, call.tier, batch)
        self.cost_log.write(
            CostRow(
                session=session,
                turn=turn,
                agent=call.request.agent_id,
                tier=call.tier_id,
                model=raw.model or call.tier.model,
                backend=self.backend.name,
                batch=batch,
                input_tokens=raw.usage.input_tokens,
                output_tokens=raw.usage.output_tokens,
                cache_read_tokens=raw.usage.cache_read_tokens,
                cache_write_tokens=raw.usage.cache_write_tokens,
                latency_s=raw.latency_s,
                escalated=call.request.escalated,
                cost_usd=cost,
                ok=error is None,
                note=error or str(call.request.meta.get("cost_note", "")),
            )
        )
        return ModelResult(
            request=call.request,
            agent_id=call.request.agent_id,
            tier_id=call.tier_id,
            model=raw.model or call.tier.model,
            backend=self.backend.name,
            batch=batch,
            usage=raw.usage,
            cost_usd=cost,
            parsed=parsed,
            error=error,
            raw_text=raw.text,
            request_hash=call.request_hash,
            latency_s=raw.latency_s,
            escalated=call.request.escalated,
        )

    def live_spend(self, session: str) -> float:
        """K2: what this session has spent on live calls (fake and recorded calls cost nothing)."""
        return sum(r["cost_usd"] for r in self.cost_log.rows(session) if r["backend"] == "live")

    def check_cap(self, session: str) -> None:
        """K2: refuse live calls once the session's live spend reaches ``spend_cap_usd``."""
        if self.backend.name != "live":
            return
        cap = self.defs.game.spend_cap_usd
        spent = self.live_spend(session)
        if spent >= cap:
            raise SpendCapError(
                f"spend cap reached: US${spent:.2f} of US${cap:.2f} this session. Live model calls "
                "have stopped; raise spend_cap_usd in mods/game.json to continue, or switch to "
                "the fake backend."
            )

    async def call(
        self, request: ModelRequest, session: str, turn: int | None = None, enforce_cap: bool = False
    ) -> ModelResult:
        if enforce_cap:
            self.check_cap(session)
        call = self.resolve(request)
        (raw,) = await self.backend.run([call], batch=False)
        return self._finish(call, raw, False, session, turn)

    async def stream(
        self, request: ModelRequest, session: str, on_text: TextSink, turn: int | None = None, enforce_cap: bool = False
    ) -> ModelResult:
        """N1: stream prose to ``on_text`` as it arrives; tool calls are collected into the result."""
        if enforce_cap:
            self.check_cap(session)
        call = self.resolve(request)
        raw = await self.backend.stream(call, on_text)
        return self._finish(call, raw, False, session, turn)

    async def call_many(
        self, requests: list[ModelRequest], session: str, turn: int | None = None, batch: bool | None = None
    ) -> list[ModelResult]:
        """Run several requests; batched when ``batch`` is True, or when None and the agent says so."""
        calls = [self.resolve(r) for r in requests]
        ids = [c.request.custom_id for c in calls]
        if len(ids) != len(set(ids)):
            raise ModelClientError("custom_id values must be unique within one call_many")
        groups: dict[bool, list[ResolvedCall]] = {True: [], False: []}
        for c in calls:
            groups[c.agent.batch if batch is None else batch].append(c)
        results: dict[str, ModelResult] = {}
        for is_batch, group in groups.items():
            if not group:
                continue
            raws = await self.backend.run(group, batch=is_batch)
            for c, raw in zip(group, raws, strict=True):
                results[c.request.custom_id] = self._finish(c, raw, is_batch, session, turn)
        return [results[i] for i in ids]


def backend_name() -> str:
    name = os.environ.get(BACKEND_ENV, "fake").strip().lower() or "fake"
    if name not in BACKENDS:
        raise ModelClientError(f"{BACKEND_ENV}={name!r}: expected one of {', '.join(BACKENDS)}")
    return name


def load_env_file(path: Path) -> None:
    """Minimal ``.env`` support (KEY=VALUE lines, optional ``export``). A non-empty environment
    variable wins; an empty one is filled from the file. Tolerates a UTF-8 byte-order mark (Windows
    editors add one) and CRLF line endings."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and not os.environ.get(key):
            os.environ[key] = value


API_KEY_ENV = "ANTHROPIC_API_KEY"


def make_backend(name: str, defs: Definitions, root: Path, library: Path, handlers: dict | None = None) -> Backend:
    game = defs.game
    if name == "fake":
        return FakeBackend(root / game.fake_responses_dir, game.estimate_chars_per_token, handlers)
    if name == "recorded":
        return RecordedBackend(library / "recordings")
    load_env_file(root / ".env")
    if not os.environ.get(API_KEY_ENV, "").strip():
        raise ModelClientError(
            f"live backend: {API_KEY_ENV} is not set. Put a line {API_KEY_ENV}=sk-ant-... in {root / '.env'} "
            f"(or set the environment variable), or use CANDLELIGHT_MODEL_BACKEND=fake."
        )
    return AnthropicBackend(
        library / "recordings", library / "batches", game.batch_poll_seconds, game.batch_timeout_seconds
    )


def make_client(
    definitions: Callable[[], Definitions],
    root: Path,
    library: Path,
    cost_log_path: Path,
    backend: str | None = None,
    handlers: dict | None = None,
) -> ModelClient:
    """``handlers``: code fallbacks for the fake backend (the harness registers its rule-driven fakes, D8)."""
    name = backend or backend_name()
    return ModelClient(definitions, make_backend(name, definitions(), root, library, handlers), CostLog(cost_log_path))
