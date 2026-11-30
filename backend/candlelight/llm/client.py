"""The one model client (H1, H2, H9, K1). Code names an agent; data decides the tier, the
model, the prompt, the output schema and whether the Batch API is used. Every call writes a
cost-log row. Nothing else in the codebase talks to a model provider.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import replace
from functools import cache
from pathlib import Path

import anthropic  # used only for transform_schema (no network)
from pydantic import BaseModel, ValidationError

from candlelight.codex.records import OUTPUT_SCHEMAS
from candlelight.data.loader import Definitions
from candlelight.llm.backends import AnthropicBackend, Backend, FakeBackend, RecordedBackend
from candlelight.llm.pricing import cost_usd
from candlelight.llm.types import ModelRequest, ModelResult, Part, RawResponse, ResolvedCall, request_hash
from candlelight.store.cost_log import CostLog, CostRow

BACKEND_ENV = "CANDLELIGHT_MODEL_BACKEND"
BACKENDS = ("fake", "recorded", "live")
CUSTOM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ModelClientError(Exception):
    pass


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
        return f"{text}\n\n{extra.strip()}" if extra.strip() else text

    def resolve(self, request: ModelRequest) -> ResolvedCall:
        defs = self.defs
        if request.agent_id not in defs.agents:
            raise ModelClientError(f"unknown agent '{request.agent_id}'")
        if not CUSTOM_ID_RE.match(request.custom_id):
            raise ModelClientError(f"custom_id '{request.custom_id}' must be 1-64 of [A-Za-z0-9_-]")
        agent = defs.agents[request.agent_id]
        tier = defs.tiers[agent.tier]
        if self.backend.name == "live" and tier.provider != "anthropic":
            raise ModelClientError(
                f"tier '{agent.tier}' uses provider '{tier.provider}', which has no live "
                "backend yet (Gemini arrives with the m6 asset pipeline)"
            )
        model = OUTPUT_SCHEMAS[agent.output_schema]
        schema = output_json_schema(model)
        system = self.system_text(request.agent_id, request.system_extra)
        if agent.task_prompt:  # first in the user content, after the cached prefix (H10)
            task = (defs.prompts_dir / agent.task_prompt).read_text(encoding="utf-8").strip()
            request = replace(request, parts=(Part(text=task), *request.parts))
        return ResolvedCall(
            request=request,
            agent=agent,
            tier_id=agent.tier,
            tier=tier,
            system_text=system,
            output_model=model,
            json_schema=schema,
            request_hash=request_hash(request.agent_id, system, request.parts, schema),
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
                escalated=False,
                cost_usd=cost,
                ok=error is None,
                note=error or "",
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
        )

    async def call(self, request: ModelRequest, session: str, turn: int | None = None) -> ModelResult:
        call = self.resolve(request)
        (raw,) = await self.backend.run([call], batch=False)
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
    """Minimal ``.env`` support (KEY=VALUE lines); existing environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def make_backend(name: str, defs: Definitions, root: Path, library: Path) -> Backend:
    game = defs.game
    if name == "fake":
        return FakeBackend(root / game.fake_responses_dir, game.estimate_chars_per_token)
    if name == "recorded":
        return RecordedBackend(library / "recordings")
    load_env_file(root / ".env")
    return AnthropicBackend(
        library / "recordings", library / "batches", game.batch_poll_seconds, game.batch_timeout_seconds
    )


def make_client(
    definitions: Callable[[], Definitions], root: Path, library: Path, cost_log_path: Path, backend: str | None = None
) -> ModelClient:
    name = backend or backend_name()
    return ModelClient(definitions, make_backend(name, definitions(), root, library), CostLog(cost_log_path))
