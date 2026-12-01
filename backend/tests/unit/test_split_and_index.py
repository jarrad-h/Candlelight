"""C1 splitting keeps page numbers; C8 rules index returns citations."""

from __future__ import annotations

from pathlib import Path

from candlelight.codex.rules_index import build_index, chunk_page, search
from candlelight.codex.split import render_page_png, split_pdf
from candlelight.smoke import FIXTURE_BOOKS, build_fixture_pdfs
from conftest import REPO


def books(tmp_path: Path) -> dict[str, Path]:
    return build_fixture_pdfs(REPO / FIXTURE_BOOKS, tmp_path / "src")


def test_split_keeps_page_numbers(tmp_path: Path):
    pages = split_pdf(books(tmp_path)["salvage_rules_book"], "salvage_rules_book")
    assert [p.page for p in pages] == [1, 2, 3, 4, 5, 6]
    assert "STATS AND SAVES" in pages[1].text
    assert "SHAKEN TABLE" in pages[3].text
    assert all(p.book == "salvage_rules_book" for p in pages)


def test_render_page_respects_max_edge(tmp_path: Path):
    png, (w, h) = render_page_png(books(tmp_path)["salvage_rules_book"], 4, 800)
    assert png.startswith(b"\x89PNG") and max(w, h) == 800


def test_rules_index_search_with_citations(tmp_path: Path):
    pdfs = books(tmp_path)
    pages = split_pdf(pdfs["salvage_rules_book"], "salvage_rules_book") + split_pdf(
        pdfs["salvage_warden_notes"], "salvage_warden_notes"
    )
    db = tmp_path / "index.sqlite"
    assert build_index(db, pages, {}, 400) > 0
    hits = search(db, "rattled disadvantage")
    assert hits and (hits[0].book, hits[0].page) == ("salvage_rules_book", 4)
    assert search(db, "strange sound", book="salvage_warden_notes")[0].page == 1
    assert search(db, "!!!") == []
    assert search(db, "unicorn") == []


def test_chunking_limits_size():
    text = "\n\n".join(["word " * 100] * 5)
    assert all(len(c) <= 600 for c in chunk_page(text, 600))
