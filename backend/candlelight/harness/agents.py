"""Calling game agents: escalation (H7), the per-session response log (S1) and replay (S2).

``AgentCaller`` is the harness's only way to reach the model client. Every response is
written to the session's model-response log, so a save can be replayed with exactly the same
responses by swapping in ``SessionLogBackend``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace

from candlelight.llm.backends import TextSink, replay_stream
from candlelight.llm.client import ModelClient
from candlelight.llm.types import ModelRequest, ModelResult, RawResponse, ResolvedCall, Usage
from candlelight.store.sessions import SessionStore


@dataclass
class AgentCall:
    """One agent invocation as seen by debug (D4): the request, the result, any escalation."""

    agent: str
    tier: str
    request_text: str
    system_extra: str
    raw: str | None
    error: str | None
    escalated: bool
    cost_usd: float


@dataclass
class AgentCaller:
    client: ModelClient
    store: SessionStore
    session: str
    turn: int | None = None
    calls: list[AgentCall] = field(default_factory=list)

    def _log(self, result: ModelResult, request: ModelRequest) -> None:
        u = result.usage
        self.store.log_response(
            self.session,
            result.agent_id,
            result.request_hash,
            {
                "text": result.raw_text,
                "error": result.error,
                "model": result.model,
                "usage": {
                    "input_tokens": u.input_tokens,
                    "output_tokens": u.output_tokens,
                    "cache_read_tokens": u.cache_read_tokens,
                    "cache_write_tokens": u.cache_write_tokens,
                },
            },
        )
        self.calls.append(
            AgentCall(
                agent=result.agent_id,
                tier=result.tier_id,
                system_extra=request.system_extra,
                request_text="\n".join(p.text for p in request.parts if p.text),
                raw=result.raw_text,
                error=result.error,
                escalated=result.escalated,
                cost_usd=result.cost_usd,
            )
        )

    async def call(self, request: ModelRequest) -> ModelResult:
        """H7: retry schema failures (up to ``max_schema_failures`` at the agent's tier), then once at
        ``escalation.to_tier``; low ``confidence`` also gets one retry there. Escalations are logged."""
        agent = self.client.defs.agents[request.agent_id]
        esc = agent.escalation
        result: ModelResult | None = None
        for attempt in range(esc.max_schema_failures):
            req = replace(request, custom_id=f"{request.custom_id}-{attempt}") if attempt else request
            result = await self.client.call(req, self.session, self.turn, enforce_cap=True)
            self._log(result, req)
            if result.parsed is not None:
                break
        assert result is not None
        confidence = getattr(result.parsed, "confidence", None)
        low = confidence is not None and confidence < esc.min_confidence
        if esc.to_tier and esc.to_tier != (request.tier or agent.tier) and (result.parsed is None or low):
            req = replace(request, custom_id=f"{request.custom_id}-esc", tier=esc.to_tier, escalated=True)
            stepped = await self.client.call(req, self.session, self.turn, enforce_cap=True)
            self._log(stepped, req)
            if stepped.parsed is not None:
                return stepped
        return result

    async def stream(self, request: ModelRequest, on_text: TextSink) -> ModelResult:
        result = await self.client.stream(request, self.session, on_text, self.turn, enforce_cap=True)
        self._log(result, request)
        return result


class ReplayDiverged(Exception):
    pass


class SessionLogBackend:
    """S2: serves a session's logged responses in order. A request whose hash differs from the
    log's next response for that agent means the replay diverged (code, data or prompt changed)."""

    name = "replay"

    def __init__(self, responses: list[dict]):
        self.pending = list(responses)

    def _next(self, call: ResolvedCall) -> RawResponse:
        for i, entry in enumerate(self.pending):
            if entry["agent"] == call.request.agent_id:
                if entry["request_hash"] != call.request_hash:
                    raise ReplayDiverged(
                        f"{call.request.agent_id}: request differs from the logged one "
                        f"(logged {entry['request_hash'][:8]}, now {call.request_hash[:8]})"
                    )
                self.pending.pop(i)
                r = entry["response"]
                u = r.get("usage", {})
                return RawResponse(
                    call.request.custom_id,
                    r.get("text"),
                    Usage(
                        u.get("input_tokens", 0),
                        u.get("output_tokens", 0),
                        u.get("cache_read_tokens", 0),
                        u.get("cache_write_tokens", 0),
                    ),
                    r.get("model", ""),
                    error=r.get("error"),
                )
        raise ReplayDiverged(f"{call.request.agent_id}: no logged response left")

    async def run(self, calls: list[ResolvedCall], batch: bool) -> list[RawResponse]:
        return [self._next(c) for c in calls]

    async def stream(self, call: ResolvedCall, on_text: TextSink) -> RawResponse:
        return await replay_stream(self._next(call), on_text)


def pretty(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)
