"""C8: a rules index over book text, searchable with citations (book, page). SQLite FTS5, local only."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from candlelight.codex.split import PageText

_WORD = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class Citation:
    book: str
    page: int
    snippet: str
    score: float


def chunk_page(text: str, max_chars: int) -> list[str]:
    """Split a page into paragraph-sized chunks of at most about ``max_chars``."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paras:
        while len(para) > max_chars:
            cut = para.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para[:cut].strip())
            para = para[cut:].strip()
        if current and len(current) + len(para) + 1 > max_chars:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks


def build_index(db_path: Path, pages: list[PageText], titles: dict[str, str], max_chars: int) -> int:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(db_path)
    try:
        db.execute(
            "CREATE VIRTUAL TABLE chunks USING fts5("
            "text, book UNINDEXED, title UNINDEXED, page UNINDEXED, tokenize='porter unicode61')"
        )
        rows = [
            (chunk, p.book, titles.get(p.book, p.book), p.page)
            for p in pages
            for chunk in chunk_page(p.text, max_chars)
        ]
        db.executemany("INSERT INTO chunks (text, book, title, page) VALUES (?, ?, ?, ?)", rows)
        db.commit()
        return len(rows)
    finally:
        db.close()


def search(db_path: Path, query: str, limit: int = 5, book: str | None = None) -> list[Citation]:
    """Plain-word search (any punctuation ignored); best matches first."""
    words = _WORD.findall(query)
    if not words or not db_path.exists():
        return []
    match = " ".join(f'"{w}"' for w in words)
    sql = "SELECT book, page, snippet(chunks, 0, '[', ']', ' ... ', 24), bm25(chunks) FROM chunks WHERE chunks MATCH ?"
    args: list = [match]
    if book:
        sql += " AND book = ?"
        args.append(book)
    sql += " ORDER BY bm25(chunks) LIMIT ?"
    args.append(limit)
    db = sqlite3.connect(db_path)
    try:
        return [Citation(b, int(p), s, float(score)) for b, p, s, score in db.execute(sql, args)]
    finally:
        db.close()
