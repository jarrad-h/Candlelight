"""Fake-model smoke session (D8): ``uv run python -m candlelight.smoke``. Run by tools/check.py.

m1 scope: render the hand-written Salvage Rules test book to PDFs, then estimate, approve and
run the Codex on the ``salvage_rules`` manifest with the fake backend, in a temporary library.
Checks: the compiled schema validates, a re-estimate is fully cached and costs nothing, and the
rules index answers with citations. Exit 0 on success. No live API calls, ever.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from candlelight import paths

FIXTURE_BOOKS = "backend/tests/fixtures/codex/salvage_books.json"
MANIFEST = "salvage_rules"


def build_fixture_pdfs(spec: Path, out_dir: Path) -> dict[str, Path]:
    """Render each fixture book (a list of page texts) to ``<out_dir>/<book>.pdf``."""
    from fpdf import FPDF  # dev dependency: test content only

    books = {k: v for k, v in json.loads(spec.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for book, pages in books.items():
        pdf = FPDF(format=(148, 210))
        pdf.set_auto_page_break(False)
        for text in pages:
            pdf.add_page()
            pdf.set_font("Helvetica", size=10)
            pdf.multi_cell(0, 5, text)
        path = out_dir / f"{book}.pdf"
        pdf.output(str(path))
        written[book] = path
    return written


def main() -> int:
    os.environ["CANDLELIGHT_MODEL_BACKEND"] = "fake"
    from candlelight.codex.pipeline import CodexContext, estimate, run_plan
    from candlelight.codex.rules_index import search
    from candlelight.data.loader import load_repo_definitions
    from candlelight.llm.client import make_client

    root = paths.repo_root()
    defs = load_repo_definitions()
    with tempfile.TemporaryDirectory(prefix="candlelight-smoke-") as tmp:
        tmp_path = Path(tmp)
        sources = tmp_path / "sources"
        build_fixture_pdfs(root / FIXTURE_BOOKS, sources)
        library = tmp_path / "library"
        client = make_client(lambda: defs, root, library, tmp_path / "var" / "candlelight.db", backend="fake")
        ctx = CodexContext(defs, client, library, root, sources_dir=sources)

        plan = estimate(ctx, MANIFEST)
        print(f"estimate: {plan.plan_id} US${plan.total_usd:.4f} (upper bound: {plan.upper_bound})")
        report = asyncio.run(run_plan(ctx, plan.plan_id, approve=True))
        print(
            f"run: valid={report.schema_valid} classified={report.classified} extracted={report.extracted} "
            f"tables={report.tables} items={report.items} flags={report.flags} spent=US${report.spent_usd:.4f}"
        )
        problems = []
        if not report.schema_valid:
            problems += [f"schema: {e}" for e in report.schema_errors] or ["schema missing"]
        problems += [f"call: {f}" for f in report.failed]

        again = estimate(ctx, MANIFEST)
        print(f"re-estimate: US${again.total_usd:.4f} (all cached: {again.total_usd == 0})")
        if again.total_usd != 0:
            problems.append("re-estimate after a full run should cost nothing (step cache)")

        hits = search(library / "compiled" / MANIFEST / "rules_index.sqlite", "strain check nerve")
        print("search 'strain check nerve': " + ", ".join(f"{c.book} p.{c.page}" for c in hits[:3]))
        if not hits:
            problems.append("rules index returned no citations")

        stats = client.cost_log.summary()
        print(f"cost log: {stats['calls']} calls, US${stats['cost_usd']:.4f} (fake backend: no real spend)")

    if problems:
        print("SMOKE FAILED:\n  " + "\n  ".join(problems))
        return 1
    print("smoke OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
