"""Cost log (K1): one row per model call, in SQLite under git-ignored ``var/``.

Written only by ``candlelight.llm``; read by debug commands and (m4) the cost dashboard.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cost_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    turn INTEGER,
    agent TEXT NOT NULL,
    tier TEXT NOT NULL,
    model TEXT NOT NULL,
    backend TEXT NOT NULL,
    batch INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    latency_s REAL NOT NULL,
    escalated INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    ok INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS cost_log_session ON cost_log(session);
"""


@dataclass(frozen=True)
class CostRow:
    session: str
    turn: int | None
    agent: str
    tier: str
    model: str
    backend: str
    batch: bool
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_s: float
    escalated: bool
    cost_usd: float
    ok: bool = True
    note: str = ""


class CostLog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Commit on success and always close: an open handle blocks deleting the file on Windows."""
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def write(self, row: CostRow) -> None:
        data = asdict(row)
        cols = ", ".join(["ts", *data])
        marks = ", ".join("?" * (len(data) + 1))
        with self._connect() as db:
            db.execute(f"INSERT INTO cost_log ({cols}) VALUES ({marks})", [time.time(), *data.values()])

    def rows(self, session: str | None = None) -> list[dict]:
        with self._connect() as db:
            if session is None:
                cur = db.execute("SELECT * FROM cost_log ORDER BY id")
            else:
                cur = db.execute("SELECT * FROM cost_log WHERE session = ? ORDER BY id", (session,))
            return [dict(r) for r in cur.fetchall()]

    def session_total(self, session: str) -> float:
        with self._connect() as db:
            (total,) = db.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM cost_log WHERE session = ?", (session,)
            ).fetchone()
        return float(total)

    def summary(self, session: str | None = None) -> dict:
        rows = self.rows(session)
        by_agent: dict[str, dict] = {}
        for r in rows:
            a = by_agent.setdefault(r["agent"], {"calls": 0, "cost_usd": 0.0, "input": 0, "output": 0})
            a["calls"] += 1
            a["cost_usd"] += r["cost_usd"]
            a["input"] += r["input_tokens"]
            a["output"] += r["output_tokens"]
        total_in = sum(r["input_tokens"] + r["cache_read_tokens"] + r["cache_write_tokens"] for r in rows)
        cached = sum(r["cache_read_tokens"] for r in rows)
        return {
            "calls": len(rows),
            "cost_usd": sum(r["cost_usd"] for r in rows),
            "cache_hit_rate": (cached / total_in) if total_in else 0.0,
            "escalations": sum(1 for r in rows if r["escalated"]),
            "by_backend": {
                b: sum(r["cost_usd"] for r in rows if r["backend"] == b) for b in sorted({r["backend"] for r in rows})
            },
            "by_agent": by_agent,
        }
