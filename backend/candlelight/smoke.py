"""Fake-model smoke session (D8): ``uv run python -m candlelight.smoke``. Run by tools/check.py.

1. Codex (m1): render the hand-written Salvage Rules test book to PDFs, then estimate, approve
   and run the Codex on the ``salvage_rules`` manifest, in a temporary library. Checks: the
   schema validates, a re-estimate is fully cached, the rules index answers with citations.
2. Game (m2): a scripted session of the homebrew scenario through the real harness: create a
   character, play 10+ turns to an ending, every beat accepted, at most one Small and one Mid
   call per turn on the critical path, no hidden text in any player view, replay identical.

Exit 0 on success. Fake backend only: no live API calls, ever.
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

    problems += asyncio.run(game_session())
    if problems:
        print("SMOKE FAILED:\n  " + "\n  ".join(problems))
        return 1
    print("smoke OK")
    return 0


GAME_SCRIPT = [
    "",
    "#choice:Search the area",
    "go to the habitation corridor",
    "go to the medical bay",
    "talk to the doctor",
    "look around",
    "go back to the corridor",
    "climb the comms room stairs",
    "read the console logs",
    "go back down the stairs",
    "go back to the docking ring",
    "Would leaving now count as finishing the job?",
    "leave station now",
]


async def game_session() -> list[str]:
    """m2: the scripted 10-turn session (done criterion), fake backend, temp store."""
    from candlelight.engine.creation import CreationAction
    from candlelight.engine.view import player_view
    from candlelight.harness.turn import PlayerInput, replay
    from candlelight.runtime import build_runtime

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="candlelight-smoke-game-") as tmp:
        rt = build_runtime(var=Path(tmp) / "var", library=Path(tmp) / "library", backend="fake")
        h = rt.harness
        gs = h.new_session("derelict_station", seed=2026)
        h.create(gs, CreationAction(action="name", name="Smoke"))
        while gs.state.creation is not None:
            step = gs.world.system.creation[gs.state.creation.step]
            kind = {"choice": "choose", "roll": "roll"}.get(step.kind, "continue")
            h.create(gs, CreationAction(action=kind, options=[step.options[0].id] if step.options else []))
        h.save(gs, "created")
        world = gs.world
        hidden = [f.text for f in world.facts.values() if f.visibility == "gm_only"] + [world.graph.gm_overview]
        for line in GAME_SCRIPT:
            if line.startswith("#choice:"):  # a choice button: skips the Intent Parser (H4)
                label = line.split(":", 1)[1]
                choice = next(c for c in gs.state.choices if c.label == label)
                inp = PlayerInput(kind="choice", choice=choice.id)
            else:
                inp = PlayerInput(kind="start") if not line else PlayerInput(kind="text", text=line)
            result = await h.take_turn(gs, inp)
            await h.post_turn(gs, result)
            critical = [c.agent for c in gs.last.agents if c.agent not in ("scribe",)]
            dropped = [b for b in result.beats if not b.ok and not result.meta]  # H11 refuses world beats
            if dropped:
                problems.append(f"turn {gs.state.turn} '{line}': beats dropped: {[b.reason for b in dropped]}")
            if len(critical) > 2:
                problems.append(f"turn {gs.state.turn}: {len(critical)} calls on the critical path: {critical}")
            blob = player_view(world, gs.state).model_dump_json()
            problems += [f"turn {gs.state.turn}: hidden text in the player view" for t in hidden if t in blob]
        print(
            f"game: {gs.state.turn} turns, ending={gs.state.ending}, clues={gs.state.clues_found}, "
            f"ledger={len(gs.state.ledger)} entries"
        )
        if gs.state.turn < 10:
            problems.append(f"game: only {gs.state.turn} turns played")
        if gs.state.ending is None:
            problems.append(f"game: no ending reached (at {gs.state.node})")
        report = await replay(h, gs.id, "created")
        print(f"replay from 'created': {report.turns} turns, identical={report.identical} {report.divergence}")
        if not report.identical:
            problems.append(f"replay diverged: {report.divergence}")
        stats = rt.cost_log.summary(gs.id)
        print(f"game cost log: {stats['calls']} calls, US${stats['cost_usd']:.4f} at list prices (fake: no spend)")
    return problems


if __name__ == "__main__":
    sys.exit(main())
