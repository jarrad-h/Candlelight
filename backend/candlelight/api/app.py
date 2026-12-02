"""The player-facing API (FastAPI) and, with ``CANDLELIGHT_DEBUG=1`` only, the debug routes.

``uv run uvicorn candlelight.api.app:app --reload``. The player API serialises only
``PlayerView`` and filtered engine events (E9): no ``gm_only`` field, unknown node, flag, timer,
ledger entry or rejected beat crosses it. Turns stream as server-sent events (N1):
``narration`` (text deltas), ``event`` (rolls, changes, reveals), ``state`` (the new view),
``done``, or ``error``. The Scribe runs after ``done`` (H8: off the critical path).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from candlelight import paths
from candlelight.data.loader import DataError
from candlelight.debug.commands import DebugCommandError, DebugContext, run_command_async
from candlelight.engine.creation import CreationAction
from candlelight.engine.view import player_events
from candlelight.harness.turn import GameSession, HarnessError, PlayerInput, TurnResult
from candlelight.llm.client import ModelClientError, backend_name
from candlelight.runtime import Runtime, build_runtime, debug_enabled
from candlelight.store.sessions import StoreError

log = logging.getLogger("candlelight.api")
PLAY_KINDS = ("start", "text", "choice", "roll", "clarify", "meta", "pending")


class NewSession(BaseModel):
    scenario: str
    dial: str | None = None
    title: str = ""
    seed: int | None = Field(None, description="Debug only; ignored otherwise")


class SaveRequest(BaseModel):
    name: str


class DebugRequest(BaseModel):
    command: str
    args: list[str] = Field(default_factory=list)


def create_app(runtime: Runtime | None = None, debug: bool | None = None) -> FastAPI:
    debug = debug_enabled() if debug is None else debug
    state: dict[str, Any] = {"rt": runtime}
    locks: dict[str, asyncio.Lock] = {}
    background: set[asyncio.Task] = set()  # keeps post-turn work alive after the stream closes

    def _finished(task: asyncio.Task) -> None:
        background.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("turn task failed", exc_info=task.exception())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if state["rt"] is None:
            try:
                state["rt"] = build_runtime()
            except ModelClientError as e:  # e.g. live backend without an API key: say so and stop
                log.critical("%s", e)
                raise SystemExit(1) from e
        yield

    app = FastAPI(title="Candlelight", lifespan=lifespan)

    def rt() -> Runtime:
        if state["rt"] is None:
            state["rt"] = build_runtime()
        return state["rt"]

    def session(sid: str) -> GameSession:
        try:
            return rt().harness.get(sid)
        except (StoreError, HarnessError) as e:
            raise HTTPException(404, str(e)) from e

    def lock(sid: str) -> asyncio.Lock:
        return locks.setdefault(sid, asyncio.Lock())

    def view(gs: GameSession) -> dict:
        return rt().harness.view(gs).model_dump()

    @app.get("/api/config")
    def config() -> dict:
        d = rt().data.current
        return {
            "debug": debug,
            "backend": backend_name(),
            "scenarios": [
                {"id": k, "name": v.module.name, "overview": v.module.overview}
                for k, v in sorted(rt().harness.scenarios().items())
            ],
            "dials": [
                {"id": k, "name": v.name, "description": v.description} for k, v in sorted(d.dial_presets.items())
            ],
        }

    @app.get("/api/sessions")
    def list_sessions() -> list[dict]:
        return [
            {"id": s.id, "scenario": s.scenario, "title": s.title, "dial": s.dial, "updated": s.updated}
            for s in rt().harness.store.sessions()
        ]

    @app.post("/api/sessions")
    def new_session(body: NewSession) -> dict:
        try:
            gs = rt().harness.new_session(
                body.scenario, seed=body.seed if debug else None, dial=body.dial, title=body.title
            )
        except HarnessError as e:
            raise HTTPException(400, str(e)) from e
        return {"session": gs.id, "view": view(gs)}

    @app.get("/api/sessions/{sid}")
    def get_session(sid: str) -> dict:
        gs = session(sid)
        return {"session": gs.id, "view": view(gs)}

    @app.post("/api/sessions/{sid}/creation")
    async def creation(sid: str, body: CreationAction) -> dict:
        gs = session(sid)
        async with lock(sid):
            try:
                events = rt().harness.create(gs, body)
            except HarnessError as e:
                raise HTTPException(400, str(e)) from e
        return {"events": player_events(events), "view": view(gs)}

    @app.get("/api/sessions/{sid}/creation/flavour")
    async def flavour(sid: str) -> dict:
        return {"text": await rt().harness.creation_flavour(session(sid))}

    @app.post("/api/sessions/{sid}/turn")
    async def turn(sid: str, body: PlayerInput) -> StreamingResponse:
        session(sid)  # 404 before the stream starts
        harness = rt().harness
        queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()

        async def emit(kind: str, data: dict) -> None:
            if kind == "event":  # E9: player-visible engine events only
                visible = player_events([_event(data)])
                if not visible:
                    return
                data = visible[0]
            await queue.put((kind, data))

        async def work() -> None:
            async with lock(sid):
                gs = session(sid)  # under the lock: a load that ran first is seen here
                try:
                    result: TurnResult = await harness.take_turn(gs, body, emit)
                except (HarnessError, ModelClientError) as e:
                    await queue.put(("error", {"message": str(e)}))
                    await queue.put(None)
                    return
                except Exception as e:  # noqa: BLE001 - shown to the player, logged by the server
                    await queue.put(("error", {"message": f"Something went wrong: {type(e).__name__}"}))
                    await queue.put(None)
                    raise
                await queue.put(None)  # the player has the turn; the Scribe runs after
                try:
                    await harness.post_turn(gs, result)
                except Exception:
                    log.exception("post-turn agents failed for session %s", sid)

        async def stream() -> AsyncIterator[str]:
            task = asyncio.create_task(work())
            background.add(task)
            task.add_done_callback(_finished)
            while (item := await queue.get()) is not None:
                kind, data = item
                yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        )

    @app.get("/api/sessions/{sid}/log")
    def turn_log(sid: str) -> list[dict]:
        """The story so far, for resuming (S3): player lines, narration and player-visible events."""
        session(sid)
        out = []
        last = ""
        for t in rt().harness.store.turns(sid):
            if t["kind"] not in PLAY_KINDS:
                continue
            events = player_events([_event(e) for e in t["output"].get("events", [])])
            # H12: the action was already shown on the row that stopped for the Roll button
            after_stop = t["kind"] == "roll" and last == "pending"
            last = t["kind"]
            out.append(
                {
                    "player": "" if after_stop else t["output"].get("player", ""),
                    "narration": t["output"].get("narration", ""),
                    "events": events,
                }
            )
        return out

    @app.post("/api/sessions/{sid}/save")
    def save(sid: str, body: SaveRequest) -> dict:
        gs = session(sid)
        try:
            rt().harness.save(gs, body.name)
        except StoreError as e:
            raise HTTPException(400, str(e)) from e
        return {"saved": body.name, "turn": gs.state.turn}

    @app.get("/api/sessions/{sid}/saves")
    def saves(sid: str) -> list[dict]:
        session(sid)
        return [{"name": s.name, "turn": s.turn, "created": s.created} for s in rt().harness.store.saves(sid)]

    @app.post("/api/sessions/{sid}/load")
    async def load(sid: str, body: SaveRequest) -> dict:
        session(sid)
        async with lock(sid):
            try:
                gs = rt().harness.load(sid, body.name)
            except StoreError as e:
                raise HTTPException(404, str(e)) from e
        return {"session": gs.id, "view": view(gs)}

    if debug:  # D1: these routes don't exist otherwise

        @app.get("/api/debug/commands")
        def debug_commands() -> dict:
            from candlelight.debug.commands import COMMANDS

            return {"commands": [{"name": c.name, "usage": c.usage, "help": c.help} for c in COMMANDS.values()]}

        @app.post("/api/debug/command")
        async def debug_command(body: DebugRequest) -> dict:
            r = rt()
            ctx = DebugContext(r.data, r.cost_log, r.library, r.harness)
            try:
                out = await run_command_async(ctx, body.command, *body.args)
            except DebugCommandError as e:
                return {"ok": False, "output": str(e)}
            except DataError as e:
                return {"ok": False, "output": "\n".join(e.errors)}
            return {"ok": True, "output": out}

    dist = paths.repo_root() / "frontend" / "dist"
    if (dist / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str, request: Request) -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "not found")
            target = (dist / path).resolve()
            if path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(Path(dist / "index.html"))

    return app


def _event(data: dict):
    from candlelight.engine.state import Event

    return Event.model_validate(data)


app = create_app()
