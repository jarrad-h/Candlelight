"""Model backends (H9, D8). Only ``AnthropicBackend`` talks to a provider; it is never used by
tests, smoke runs or ``tools/check.py`` (``CANDLELIGHT_MODEL_BACKEND`` defaults to ``fake``).

- ``fake``: canned responses from ``game.fake_responses_dir``. Per agent, either an exact
  recording ``<agent>/<request_hash>.json`` or a rules file ``<agent>.json``:
  ``{"rules": [{"match": ["text", ...], "response": {...}}], "default": {...}}``. A rule matches
  when every string appears in the user content; string values ``"{{meta.<key>}}"`` are
  replaced by the request's meta value (e.g. the page number). Agents with no matching rule
  fall back to a code handler when one is registered (the rule-driven fake Narrator and
  Intent Parser, D8), then to ``default``.
- ``recorded``: exact recordings only, from git-ignored ``library/recordings/`` (S2 replay).
- ``live``: Anthropic Messages API; Batch API when the agent says ``batch`` (K5). Every live
  response is also written to ``library/recordings/`` so it can be replayed for free.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol

from candlelight.llm.pricing import estimate_input_tokens, estimate_text_tokens
from candlelight.llm.types import RawResponse, ResolvedCall, Usage

log = logging.getLogger("candlelight.llm")


TextSink = Callable[[str], Awaitable[None] | None]
FakeHandler = Callable[[ResolvedCall], dict | None]
CHUNK_CHARS = 48


class Backend(Protocol):
    name: str

    async def run(self, calls: list[ResolvedCall], batch: bool) -> list[RawResponse]: ...

    async def stream(self, call: ResolvedCall, on_text: TextSink) -> RawResponse: ...


async def _sink(on_text: TextSink, text: str) -> None:
    result = on_text(text)
    if inspect.isawaitable(result):
        await result


async def replay_stream(resp: RawResponse, on_text: TextSink) -> RawResponse:
    """For non-live backends: feed the prose of a finished response to ``on_text`` in chunks."""
    if resp.text is None:
        return resp
    try:
        prose = json.loads(resp.text).get("text", "")
    except (json.JSONDecodeError, AttributeError):
        prose = ""
    words = prose.split(" ")
    chunk = ""
    for w in words:
        piece = (" " if chunk else "") + w
        if len(chunk) + len(piece) > CHUNK_CHARS and chunk:
            await _sink(on_text, chunk + " ")
            chunk = w
        else:
            chunk += piece
    if chunk:
        await _sink(on_text, chunk)
    return resp


def _user_text(call: ResolvedCall) -> str:
    return "\n".join(p.text for p in call.request.parts if p.text)


def _fill(value: Any, meta: dict[str, Any]) -> Any:
    if isinstance(value, str) and value.startswith("{{meta.") and value.endswith("}}"):
        return meta.get(value[7:-2], value)
    if isinstance(value, dict):
        return {k: _fill(v, meta) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, meta) for v in value]
    return value


def _read_recording(path: Path, call: ResolvedCall) -> RawResponse:
    data = json.loads(path.read_text(encoding="utf-8"))
    u = data.get("usage", {})
    return RawResponse(
        custom_id=call.request.custom_id,
        text=data["text"],
        usage=Usage(
            u.get("input_tokens", 0),
            u.get("output_tokens", 0),
            u.get("cache_read_tokens", 0),
            u.get("cache_write_tokens", 0),
        ),
        model=data.get("model", call.tier.model),
    )


class FakeBackend:
    name = "fake"

    def __init__(
        self, responses_dir: Path, chars_per_token: float = 4.0, handlers: dict[str, FakeHandler] | None = None
    ):
        self.dir = responses_dir
        self.chars_per_token = chars_per_token
        self._rules: dict[str, dict] = {}
        self.handlers = dict(handlers or {})

    def _rules_for(self, agent_id: str) -> dict:
        if agent_id not in self._rules:
            path = self.dir / f"{agent_id}.json"
            self._rules[agent_id] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return self._rules[agent_id]

    def respond(self, call: ResolvedCall) -> RawResponse:
        agent_id = call.request.agent_id
        exact = self.dir / agent_id / f"{call.request_hash}.json"
        if exact.is_file():
            return _read_recording(exact, call)
        rules = self._rules_for(agent_id)
        text = _user_text(call)
        response = None
        for rule in rules.get("rules", []):
            if all(m in text for m in rule["match"]):
                response = rule["response"]
                break
        if response is None and agent_id in self.handlers:
            response = self.handlers[agent_id](call)
        if response is None:
            response = rules.get("default")
        if response is None:
            return RawResponse(
                call.request.custom_id,
                None,
                Usage(),
                call.tier.model,
                error=f"no fake response for agent '{agent_id}' in {self.dir}",
            )
        body = json.dumps(_fill(response, call.request.meta))
        usage = Usage(
            input_tokens=estimate_input_tokens(call.system_text, call.request.parts, self.chars_per_token),
            output_tokens=estimate_text_tokens(body, self.chars_per_token),
        )
        return RawResponse(call.request.custom_id, body, usage, call.tier.model)

    async def run(self, calls: list[ResolvedCall], batch: bool) -> list[RawResponse]:
        return [self.respond(c) for c in calls]

    async def stream(self, call: ResolvedCall, on_text: TextSink) -> RawResponse:
        return await replay_stream(self.respond(call), on_text)


class RecordedBackend:
    name = "recorded"

    def __init__(self, recordings_dir: Path):
        self.dir = recordings_dir

    async def stream(self, call: ResolvedCall, on_text: TextSink) -> RawResponse:
        (resp,) = await self.run([call], batch=False)
        return await replay_stream(resp, on_text)

    async def run(self, calls: list[ResolvedCall], batch: bool) -> list[RawResponse]:
        out = []
        for c in calls:
            path = self.dir / c.request.agent_id / f"{c.request_hash}.json"
            if path.is_file():
                out.append(_read_recording(path, c))
            else:
                out.append(
                    RawResponse(
                        c.request.custom_id,
                        None,
                        Usage(),
                        c.tier.model,
                        error=f"no recording {path.name} for agent '{c.request.agent_id}'",
                    )
                )
        return out


def build_params(call: ResolvedCall) -> dict[str, Any]:
    """Messages API parameters for one call: cached stable prefix first, content last (H10)."""
    content: list[dict[str, Any]] = []
    for p in call.request.parts:
        if p.image_png is not None:
            data = base64.standard_b64encode(p.image_png).decode("ascii")
            source = {"type": "base64", "media_type": "image/png", "data": data}
            content.append({"type": "image", "source": source})
    for p in call.request.parts:
        if p.text:
            content.append({"type": "text", "text": p.text})
    output_config: dict[str, Any] = {}
    if call.tools is None:
        output_config["format"] = {"type": "json_schema", "schema": call.json_schema}
    if call.agent.effort:
        output_config["effort"] = call.agent.effort
    params: dict[str, Any] = {
        "model": call.tier.model,
        "max_tokens": call.agent.output_budget_tokens,
        "system": [{"type": "text", "text": call.system_text, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": content}],
    }
    if output_config:
        params["output_config"] = output_config
    if call.tools is not None:
        # Tool definitions sit ahead of the system prompt in the cache order, so they are cached too.
        tools = [dict(t) for t in call.tools]
        tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
        params["tools"] = tools
        params["tool_choice"] = {"type": "auto"}
    return params


def parse_message(custom_id: str, message: Any, latency_s: float, tools: bool = False) -> RawResponse:
    u = message.usage
    usage = Usage(
        input_tokens=u.input_tokens or 0,
        output_tokens=u.output_tokens or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )
    if message.stop_reason in ("refusal", "max_tokens"):
        return RawResponse(custom_id, None, usage, message.model, latency_s, error=f"stopped: {message.stop_reason}")
    if tools:  # N2: prose plus beats proposed as tool calls, in the NarrationOutput shape
        prose = "".join(b.text for b in message.content if b.type == "text")
        beats = [{"type": b.name, **(b.input or {})} for b in message.content if b.type == "tool_use"]
        return RawResponse(custom_id, json.dumps({"text": prose, "beats": beats}), usage, message.model, latency_s)
    text = next((b.text for b in message.content if b.type == "text"), None)
    if text is None:
        return RawResponse(custom_id, None, usage, message.model, latency_s, error="no text block")
    return RawResponse(custom_id, text, usage, message.model, latency_s)


def batch_entry_response(entry: Any, latency_s: float) -> RawResponse:
    result = entry.result
    if result.type == "succeeded":
        return parse_message(entry.custom_id, result.message, latency_s)
    detail = ""
    if result.type == "errored":
        inner = getattr(getattr(result, "error", None), "error", None)
        detail = f"{getattr(inner, 'type', '')}: {getattr(inner, 'message', '')}".strip(": ")
    return RawResponse(
        entry.custom_id,
        None,
        Usage(),
        "",
        latency_s,
        error=f"batch request {result.type}" + (f" ({detail})" if detail else ""),
    )


class AnthropicBackend:
    name = "live"

    def __init__(self, recordings_dir: Path, batches_dir: Path, poll_seconds: int, timeout_seconds: int):
        import anthropic  # imported here so tests never construct a live client by accident

        self.client = anthropic.AsyncAnthropic()
        self.recordings = recordings_dir
        self.batches = batches_dir
        self.poll_seconds = poll_seconds
        self.timeout_seconds = timeout_seconds

    def _record(self, call: ResolvedCall, resp: RawResponse) -> None:
        if resp.text is None:
            return
        path = self.recordings / call.request.agent_id / f"{call.request_hash}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        u = resp.usage
        path.write_text(
            json.dumps(
                {
                    "text": resp.text,
                    "model": resp.model,
                    "usage": {
                        "input_tokens": u.input_tokens,
                        "output_tokens": u.output_tokens,
                        "cache_read_tokens": u.cache_read_tokens,
                        "cache_write_tokens": u.cache_write_tokens,
                    },
                }
            ),
            encoding="utf-8",
        )

    async def _single(self, call: ResolvedCall) -> RawResponse:
        import anthropic

        start = time.monotonic()
        try:
            async with self.client.messages.stream(**build_params(call)) as stream:
                message = await stream.get_final_message()
        except anthropic.APIStatusError as e:
            return RawResponse(
                call.request.custom_id,
                None,
                Usage(),
                call.tier.model,
                time.monotonic() - start,
                error=f"API {e.status_code}: {e.message}",
            )
        except anthropic.APIConnectionError as e:
            return RawResponse(
                call.request.custom_id,
                None,
                Usage(),
                call.tier.model,
                time.monotonic() - start,
                error=f"connection: {e}",
            )
        return parse_message(call.request.custom_id, message, time.monotonic() - start, call.tools is not None)

    async def stream(self, call: ResolvedCall, on_text: TextSink) -> RawResponse:
        """N1: forward text deltas as they arrive; tool calls come with the final message."""
        import anthropic

        start = time.monotonic()
        try:
            async with self.client.messages.stream(**build_params(call)) as stream:
                async for delta in stream.text_stream:
                    await _sink(on_text, delta)
                message = await stream.get_final_message()
        except anthropic.APIStatusError as e:
            return RawResponse(
                call.request.custom_id,
                None,
                Usage(),
                call.tier.model,
                time.monotonic() - start,
                error=f"API {e.status_code}: {e.message}",
            )
        except anthropic.APIConnectionError as e:
            return RawResponse(
                call.request.custom_id,
                None,
                Usage(),
                call.tier.model,
                time.monotonic() - start,
                error=f"connection: {e}",
            )
        resp = parse_message(call.request.custom_id, message, time.monotonic() - start, call.tools is not None)
        self._record(call, resp)
        return resp

    def _pending_path(self, calls: list[ResolvedCall]) -> Path:
        """Where a submitted batch's ID is kept until its results are collected. Keyed by the
        exact request set, so an interrupted run resumes the same (already paid) batch."""
        key = hashlib.sha256("\n".join(sorted(c.request_hash for c in calls)).encode()).hexdigest()[:24]
        return self.batches / f"{key}.json"

    async def _batch(self, calls: list[ResolvedCall]) -> list[RawResponse]:
        start = time.monotonic()
        pending = self._pending_path(calls)
        if pending.is_file():
            batch_id = json.loads(pending.read_text(encoding="utf-8"))["batch_id"]
            batch = await self.client.messages.batches.retrieve(batch_id)
            log.info("batch %s resumed (%s)", batch.id, batch.processing_status)
        else:
            batch = await self.client.messages.batches.create(
                requests=[{"custom_id": c.request.custom_id, "params": build_params(c)} for c in calls]
            )
            pending.parent.mkdir(parents=True, exist_ok=True)
            pending.write_text(json.dumps({"batch_id": batch.id, "requests": len(calls)}), encoding="utf-8")
            log.info("batch %s submitted (%d requests)", batch.id, len(calls))
        cancelled = False
        while batch.processing_status != "ended":
            if not cancelled and time.monotonic() - start > self.timeout_seconds:
                # Cancel, but still wait for it to end: requests that finished are paid for and kept.
                log.info("batch %s ran past %ds; cancelling", batch.id, self.timeout_seconds)
                await self.client.messages.batches.cancel(batch.id)
                cancelled = True
            await asyncio.sleep(self.poll_seconds)
            batch = await self.client.messages.batches.retrieve(batch.id)
            counts = batch.request_counts
            log.info(
                "batch %s: %s (%d processing, %d done)",
                batch.id,
                batch.processing_status,
                counts.processing,
                counts.succeeded + counts.errored,
            )
        latency = time.monotonic() - start
        by_id: dict[str, RawResponse] = {}
        async for entry in await self.client.messages.batches.results(batch.id):
            by_id[entry.custom_id] = batch_entry_response(entry, latency)
        pending.unlink(missing_ok=True)
        return [
            by_id.get(c.request.custom_id)
            or RawResponse(
                c.request.custom_id, None, Usage(), c.tier.model, latency, error="missing from batch results"
            )
            for c in calls
        ]

    async def run(self, calls: list[ResolvedCall], batch: bool) -> list[RawResponse]:
        results = await self._batch(calls) if batch and calls else [await self._single(c) for c in calls]
        for call, resp in zip(calls, results, strict=True):
            self._record(call, resp)
        return results
