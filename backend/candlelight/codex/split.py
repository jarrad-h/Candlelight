"""C1: split a PDF into per-page text and page images, keeping the 1-based page number. Local only."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium


@dataclass(frozen=True)
class PageText:
    book: str
    page: int  # 1-based, as printed by PDF viewers
    text: str
    width_pt: float
    height_pt: float

    @property
    def chars(self) -> int:
        return len(self.text.strip())

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()[:16]


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_pdf(path: Path, book: str) -> list[PageText]:
    pdf = pdfium.PdfDocument(str(path))
    try:
        pages = []
        for i in range(len(pdf)):
            page = pdf[i]
            textpage = page.get_textpage()
            text = textpage.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n")
            width, height = page.get_size()
            pages.append(PageText(book=book, page=i + 1, text=text, width_pt=width, height_pt=height))
            textpage.close()
            page.close()
        return pages
    finally:
        pdf.close()


def image_size(page: PageText, max_edge_px: int) -> tuple[int, int]:
    """Pixel size a page renders at so its long edge is ``max_edge_px`` (the API downscales above that)."""
    scale = max_edge_px / max(page.width_pt, page.height_pt)
    return (max(1, round(page.width_pt * scale)), max(1, round(page.height_pt * scale)))


def render_page_png(path: Path, page_number: int, max_edge_px: int) -> tuple[bytes, tuple[int, int]]:
    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[page_number - 1]
        width, height = page.get_size()
        scale = max_edge_px / max(width, height)
        image = page.render(scale=scale).to_pil()
        page.close()
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), image.size
    finally:
        pdf.close()
