"""Sessions, saves, turn log and model-response log (S1-S3), in SQLite under git-ignored ``var/``.

- ``sessions``: one row per play session (scenario, seed, dial, title).
- ``saves``: named snapshots of the whole engine state (RNG state included); the ``auto`` save
  is rewritten after every turn (S3), named saves are kept. Each save records its lineage: the
  turn-log and response-log rows that led to it. Loading a save marks exactly those rows active,
  so turns played after it on an abandoned line drop out of the Narrator's recent turns, the
  resumed story and replays (they stay in the file, inactive).
- ``turns``: the player input and everything the turn produced (events, beats, narration).
- ``responses``: every model response in the session, in order, keyed by agent and request
  hash, so ``replay`` serves exactly the same responses (S2).
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    scenario TEXT NOT NULL,
    title TEXT NOT NULL,
    seed INTEGER NOT NULL,
    dial TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS saves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL,
    name TEXT NOT NULL,
    turn INTEGER NOT NULL,
    response_seq INTEGER NOT NULL,
    turn_seq INTEGER NOT NULL,
    created REAL NOT NULL,
    state TEXT NOT NULL,
    lineage TEXT NOT NULL DEFAULT '{}',
    UNIQUE(session, name)
);
CREATE TABLE IF NOT EXISTS turns (
    session TEXT NOT NULL,
    seq INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,
    input TEXT NOT NULL,
    output TEXT NOT NULL,
    created REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (session, seq)
);
CREATE TABLE IF NOT EXISTS responses (
    session TEXT NOT NULL,
    seq INTEGER NOT NULL,
    agent TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response TEXT NOT NULL,
    created REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (session, seq)
);
"""

AUTO = "auto"
MIGRATIONS = (
    ("saves", "lineage", "TEXT NOT NULL DEFAULT '{}'"),
    ("turns", "active", "INTEGER NOT NULL DEFAULT 1"),
    ("responses", "active", "INTEGER NOT NULL DEFAULT 1"),
)


@dataclass(frozen=True)
class SessionInfo:
    id: str
    scenario: str
    title: str
    seed: int
    dial: str
    created: float
    updated: float


@dataclass(frozen=True)
class SaveInfo:
    session: str
    name: str
    turn: int
    response_seq: int
    turn_seq: int
    created: float


class StoreError(Exception):
    pass


class SessionStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)
            for table, column, decl in MIGRATIONS:  # databases made before the column existed
                cols = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                if column not in cols:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- sessions ---

    def create_session(self, session_id: str, scenario: str, title: str, seed: int, dial: str) -> SessionInfo:
        now = time.time()
        with self._db() as db:
            db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)", (session_id, scenario, title, seed, dial, now, now)
            )
        return SessionInfo(session_id, scenario, title, seed, dial, now, now)

    def session(self, session_id: str) -> SessionInfo:
        with self._db() as db:
            row = db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise StoreError(f"no session '{session_id}'")
        return SessionInfo(**dict(row))

    def sessions(self) -> list[SessionInfo]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM sessions ORDER BY updated DESC").fetchall()
        return [SessionInfo(**dict(r)) for r in rows]

    def touch(self, session_id: str) -> None:
        with self._db() as db:
            db.execute("UPDATE sessions SET updated = ? WHERE id = ?", (time.time(), session_id))

    # --- saves (S1, S3) ---

    def save(self, session_id: str, name: str, turn: int, state_json: str) -> SaveInfo:
        name = name.strip()
        if not name or len(name) > 60:
            raise StoreError("a save name needs 1-60 characters")
        now = time.time()
        with self._db() as db:
            tseqs = [
                r[0]
                for r in db.execute(
                    "SELECT seq FROM turns WHERE session = ? AND active = 1 ORDER BY seq", (session_id,)
                )
            ]
            rseqs = [
                r[0]
                for r in db.execute(
                    "SELECT seq FROM responses WHERE session = ? AND active = 1 ORDER BY seq", (session_id,)
                )
            ]
            lineage = json.dumps({"turns": tseqs, "responses": rseqs})
            rseq, tseq = (rseqs[-1] if rseqs else 0), (tseqs[-1] if tseqs else 0)
            db.execute(
                "INSERT INTO saves (session, name, turn, response_seq, turn_seq, created, state, lineage) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(session, name) DO UPDATE SET "
                "turn = excluded.turn, response_seq = excluded.response_seq, turn_seq = excluded.turn_seq, "
                "created = excluded.created, state = excluded.state, lineage = excluded.lineage",
                (session_id, name, turn, rseq, tseq, now, state_json, lineage),
            )
            db.execute("UPDATE sessions SET updated = ? WHERE id = ?", (now, session_id))
        return SaveInfo(session_id, name, turn, rseq, tseq, now)

    def lineage(self, session_id: str, name: str) -> tuple[set[int], set[int]]:
        """(turn seqs, response seqs) that led to a save."""
        with self._db() as db:
            row = db.execute("SELECT lineage FROM saves WHERE session = ? AND name = ?", (session_id, name)).fetchone()
        if row is None:
            raise StoreError(f"no save '{name}' in session '{session_id}'")
        data = json.loads(row["lineage"] or "{}")
        return set(data.get("turns", [])), set(data.get("responses", []))

    def activate_lineage(self, session_id: str, name: str) -> None:
        """Loading a save: only the rows that led to it are active from now on."""
        turns, responses = self.lineage(session_id, name)
        with self._db() as db:
            for table, keep in (("turns", turns), ("responses", responses)):
                db.execute(f"UPDATE {table} SET active = 0 WHERE session = ?", (session_id,))
                db.executemany(
                    f"UPDATE {table} SET active = 1 WHERE session = ? AND seq = ?", [(session_id, k) for k in keep]
                )

    def deactivate_responses(self, session_id: str, seqs: list[int]) -> None:
        """Responses of a turn that failed part-way: kept in the file, left out of replays."""
        with self._db() as db:
            db.executemany(
                "UPDATE responses SET active = 0 WHERE session = ? AND seq = ?", [(session_id, k) for k in seqs]
            )

    def load(self, session_id: str, name: str = AUTO) -> tuple[SaveInfo, str]:
        with self._db() as db:
            row = db.execute("SELECT * FROM saves WHERE session = ? AND name = ?", (session_id, name)).fetchone()
        if row is None:
            raise StoreError(f"no save '{name}' in session '{session_id}'")
        d = dict(row)
        state = d.pop("state")
        d.pop("id")
        d.pop("lineage", None)
        return SaveInfo(**d), state

    def saves(self, session_id: str) -> list[SaveInfo]:
        with self._db() as db:
            rows = db.execute(
                "SELECT session, name, turn, response_seq, turn_seq, created FROM saves "
                "WHERE session = ? ORDER BY created DESC",
                (session_id,),
            ).fetchall()
        return [SaveInfo(**dict(r)) for r in rows]

    # --- turn log ---

    def turn_count(self, session_id: str) -> int:
        with self._db() as db:
            (n,) = db.execute("SELECT COUNT(*) FROM turns WHERE session = ? AND active = 1", (session_id,)).fetchone()
        return int(n)

    def log_turn(self, session_id: str, turn: int, kind: str, input_data: dict, output: dict) -> int:
        with self._db() as db:
            (n,) = db.execute("SELECT COALESCE(MAX(seq), 0) FROM turns WHERE session = ?", (session_id,)).fetchone()
            db.execute(
                "INSERT INTO turns (session, seq, turn, kind, input, output, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, n + 1, turn, kind, json.dumps(input_data), json.dumps(output), time.time()),
            )
        return n + 1

    def turns(self, session_id: str, after_seq: int = 0, last: int | None = None) -> list[dict]:
        """Active turns (the current line of play), oldest first; ``last`` = only the newest n."""
        with self._db() as db:
            if last is not None:
                rows = db.execute(
                    "SELECT * FROM (SELECT * FROM turns WHERE session = ? AND seq > ? AND active = 1 "
                    "ORDER BY seq DESC LIMIT ?) ORDER BY seq",
                    (session_id, after_seq, last),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM turns WHERE session = ? AND seq > ? AND active = 1 ORDER BY seq",
                    (session_id, after_seq),
                ).fetchall()
        return [{**dict(r), "input": json.loads(r["input"]), "output": json.loads(r["output"])} for r in rows]

    # --- model-response log (S1, S2) ---

    def response_count(self, session_id: str) -> int:
        with self._db() as db:
            (n,) = db.execute(
                "SELECT COUNT(*) FROM responses WHERE session = ? AND active = 1", (session_id,)
            ).fetchone()
        return int(n)

    def log_response(self, session_id: str, agent: str, request_hash: str, response: dict) -> int:
        with self._db() as db:
            (n,) = db.execute("SELECT COALESCE(MAX(seq), 0) FROM responses WHERE session = ?", (session_id,)).fetchone()
            db.execute(
                "INSERT INTO responses (session, seq, agent, request_hash, response, created) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, n + 1, agent, request_hash, json.dumps(response), time.time()),
            )
        return n + 1

    def responses(self, session_id: str, after_seq: int = 0, exclude: set[int] | None = None) -> list[dict]:
        """Active responses, oldest first, leaving out ``exclude`` (a save's lineage)."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM responses WHERE session = ? AND seq > ? AND active = 1 ORDER BY seq",
                (session_id, after_seq),
            ).fetchall()
        return [{**dict(r), "response": json.loads(r["response"])} for r in rows if r["seq"] not in (exclude or ())]
