"""N11: the module rulings book. Where a module's wording doesn't fit the system, intent is ruled
once and kept: the compiler's ``interpretations`` (in the module graph) and the Narrator's
interpretation rulings from play (``library/compiled/<module>/rulings.json``, git-ignored) are
loaded as precedents when a session starts, so every later session rules the same way.

File format (a list; richer fields can be added without a format change)::

    [{"id": "hits_mean_wounds", "topic": "hits mean wounds", "text": "...", "session": "...",
      "turn": 4, "promoted": false}]

``promoted`` entries became corrections (``codex promote-ruling``) and are loaded from the graph
instead.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from candlelight.engine.state import GameState
from candlelight.engine.world import World

FILE_NAME = "rulings.json"
FAKE_FILE_NAME = "rulings_fake.json"  # fake-backend play never feeds a live session's precedents
MODULE_TOPIC = "module ruling"


class PlayRuling(BaseModel):
    id: str
    topic: str
    text: str
    session: str = ""
    turn: int = 0
    promoted: bool = Field(False, description="Became a correction (an interpretation in the graph)")


def rulings_path(library: Path, module: str, fake: bool = False) -> Path:
    return library / "compiled" / module / (FAKE_FILE_NAME if fake else FILE_NAME)


def load_rulings(path: Path) -> list[PlayRuling]:
    if not path.is_file():
        return []
    return [PlayRuling.model_validate(r) for r in json.loads(path.read_text(encoding="utf-8-sig"))]


def save_ruling(path: Path, topic: str, text: str, session: str, turn: int) -> PlayRuling | None:
    """Add a play ruling unless one on the same topic exists (ruled once, then kept)."""
    rulings = load_rulings(path)
    key = topic.strip().lower()
    if any(r.topic == key for r in rulings):
        return None
    slug = re.sub(r"[^a-z0-9]+", "_", key).strip("_")[:40] or "ruling"
    ids = {r.id for r in rulings}
    rid, n = slug, 2
    while rid in ids:
        rid, n = f"{slug}_{n}", n + 1
    ruling = PlayRuling(id=rid, topic=key, text=text.strip(), session=session, turn=turn)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([r.model_dump() for r in [*rulings, ruling]], indent=1), encoding="utf-8")
    return ruling


def load_precedents(world: World, state: GameState, play: list[PlayRuling]) -> None:
    """At session start: the module's interpretations, then earlier play rulings, as precedents."""
    for i in world.graph.interpretations:
        state.log("precedent", f"{i.text} Ruled: {i.reading}", refs=[i.id], topic=f"{MODULE_TOPIC}: {i.id}")
    for r in play:
        if not r.promoted:
            state.log("precedent", r.text, refs=[r.id], topic=r.topic)
