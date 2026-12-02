"""``uv run python -m candlelight.codex <command>``

  estimate <manifest>            work out what a run would call and cost; saves a plan (C16)
  run <plan_id> --approve        run exactly that plan; refuses if anything changed
      [--keep-compile]           reuse the last compiled rules instead of compiling (free)
  correct <manifest>             re-apply corrections.json to the last compiled schema or module (free)
  full-review <module>           write full_review.md: the whole compiled module, SPOILERS (free)
  promote-ruling <module> <id>   turn a play ruling (rulings.json, N11) into a correction (free)
  status <manifest>              the last run's result
  search <manifest> <words...>   search the rules index, with citations (C8)

The model backend comes from CANDLELIGHT_MODEL_BACKEND (default ``fake``: no API spend). ``run``
refuses the fake backend on your books (no ``--sources-dir``): fake answers are test content.
Live ingestion needs ``CANDLELIGHT_MODEL_BACKEND=live`` and ANTHROPIC_API_KEY in ``.env``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from candlelight import paths
from candlelight.codex.pipeline import CodexContext, CodexError, Plan, estimate, reapply_corrections, run_plan
from candlelight.codex.rules_index import search
from candlelight.data.loader import DataError, load_repo_definitions
from candlelight.llm.client import ModelClientError, make_client

FAKE_WARNING = (
    "WARNING: the model backend is FAKE (canned test answers, no spend). To compile your books, set\n"
    "CANDLELIGHT_MODEL_BACKEND=live (PowerShell: $env:CANDLELIGHT_MODEL_BACKEND = 'live'), then estimate again.\n"
    "Fake runs are for the hand-written test books only (with --sources-dir)."
)


def format_plan(plan: Plan) -> str:
    lines = [
        f"Plan {plan.plan_id}  (manifest {plan.manifest}, backend {plan.backend})",
        "Books: "
        + ", ".join(f"{b} {n} pages" for b, n in plan.books.items())
        + f"; {len(plan.skipped_pages)} blank/art pages skipped locally",
        "",
        f"{'book':<28}{'step':<19}{'model':<20}{'batch':<7}{'run':>5}{'cached':>8}{'tokens in':>11}"
        f"{'out':>9}{'US$':>9}",
    ]
    for s in plan.steps:
        lines.append(
            f"{s.book:<28}{s.step:<19}{s.model:<20}{'yes' if s.batch else 'no':<7}{s.pages_to_run:>5}"
            f"{s.pages_cached:>8}{s.input_tokens:>11,}{s.output_tokens:>9,}{s.cost_usd:>9.2f}"
        )
        if s.note:
            lines.append(f"{'':<47}{s.note}")
    lines += [
        "",
        f"Estimated total: US${plan.total_usd:.2f}{' (upper bound)' if plan.upper_bound else ''}; "
        f"ingest cap US${plan.cap_usd:.2f} per run.",
    ]
    if plan.backend == "fake":
        lines.append("Backend is fake: no real spend (costs show what live would cost).")
    lines.append(f"To run it: uv run python -m candlelight.codex run {plan.plan_id} --approve")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="candlelight.codex", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--sources-dir", type=Path, help="override the manifest's sources_dir")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("estimate")
    p.add_argument("manifest")
    p = sub.add_parser("run")
    p.add_argument("plan_id")
    p.add_argument("--approve", action="store_true")
    p.add_argument(
        "--keep-compile",
        action="store_true",
        help="reuse the last schema's compiled rules (no compile calls); attach current tables and items",
    )
    p = sub.add_parser("correct")
    p.add_argument("manifest")
    p = sub.add_parser("promote-ruling")
    p.add_argument("manifest")
    p.add_argument("ruling_id")
    p = sub.add_parser("full-review")
    p.add_argument("manifest")
    p = sub.add_parser("status")
    p.add_argument("manifest")
    p = sub.add_parser("search")
    p.add_argument("manifest")
    p.add_argument("words", nargs="+")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="  %(message)s")

    try:
        defs = load_repo_definitions()
        if args.command in ("status", "search"):
            out = paths.library_dir() / "compiled" / args.manifest
            if args.command == "status":
                run_file = out / "run.json"
                if not run_file.is_file():
                    print(f"No runs yet for {args.manifest}.")
                    return 0
                print(json.dumps(json.loads(run_file.read_text(encoding="utf-8")), indent=2))
                return 0
            for c in search(out / "rules_index.sqlite", " ".join(args.words), limit=8):
                print(f"{c.book} p.{c.page}: {c.snippet}")
            return 0

        client = make_client(lambda: defs, paths.repo_root(), paths.library_dir(), paths.var_dir() / "candlelight.db")
        ctx = CodexContext(defs, client, paths.library_dir(), paths.repo_root(), args.sources_dir)
        if args.command == "full-review":
            from candlelight.codex.module import full_review

            path = full_review(ctx, args.manifest)
            print(f"Full review (spoilers): {path}")
            return 0
        if args.command == "promote-ruling":
            from candlelight.codex.module import promote_ruling

            report = promote_ruling(ctx, args.manifest, args.ruling_id)
            valid = "valid" if report.graph_valid else "NOT valid"
            print(f"Ruling '{args.ruling_id}' is now a correction; graph {valid}.")
            return 0 if report.graph_valid else 1
        if args.command == "correct":
            report = reapply_corrections(ctx, args.manifest)
            print(
                f"Corrections applied: {len(report.corrections)}; schema "
                f"{'valid' if report.schema_valid else 'NOT valid'}."
            )
            for e in getattr(report, "schema_errors", None) or getattr(report, "graph_errors", []):
                print(f"  {e}")
            return 0 if report.schema_valid else 1
        fake_on_books = client.backend.name == "fake" and args.sources_dir is None
        if args.command == "estimate":
            if fake_on_books:
                print(FAKE_WARNING + "\n")
            print(format_plan(estimate(ctx, args.manifest)))
            return 0
        if fake_on_books:  # fake answers on real books make a wrong schema (2026-12-01)
            print(f"codex: refusing to run on your books with the fake backend.\n{FAKE_WARNING}", file=sys.stderr)
            return 1
        report = asyncio.run(run_plan(ctx, args.plan_id, args.approve, args.keep_compile))
        what = "module graph" if getattr(report, "kind", "") == "module" else "schema"
        print(
            f"Run finished: {what} {'valid' if report.schema_valid else 'NOT valid'}, "
            f"spent US${report.spent_usd:.2f}, {report.flags} flags, {len(report.failed)} failed calls."
        )
        print(f"Review sheet: {paths.library_dir() / 'compiled' / report.manifest / 'review.md'}")
        return 0 if report.schema_valid and not report.failed else 1
    except DataError as e:
        print("Data is invalid:\n  " + "\n  ".join(e.errors), file=sys.stderr)
    except (CodexError, ModelClientError) as e:
        print(f"codex: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
