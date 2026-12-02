"""Review sheets for a compiled module (C10, m3), in git-ignored ``library/compiled/<module>/``.

- ``review.md`` is spoiler-safe: only flagged fields, problems and page references, with every
  name and ID replaced by a label such as "NPC #3" ("NPC #3: health extracted as 20 vs 25, p.9").
  Blind ingestion only ever reads this one.
- ``full_review.md`` (``codex full-review``) is the whole compiled module with each field's
  visibility and page, for checking ingestion against the book when spoilers don't matter.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from candlelight.codex.records import Flag, normalise_id
from candlelight.data.models import SourceManifest
from candlelight.data.module_graph import Fact, ModuleGraph

if TYPE_CHECKING:
    from candlelight.codex.module import ModulePage, ModuleRunReport

KIND_LABELS = {
    "location": "Location",
    "npc": "NPC",
    "clue": "Clue",
    "hazard": "Hazard",
    "timer": "Timer",
    "event": "Event",
    "ending": "Ending",
    "item": "Item",
    "table": "Table",
    "background": "Background",
    "other": "Record",
    "stat_block": "Stat block",
    "number": "Number",
}


class Redactor:
    """Replaces every known name and ID with a stable label, longest terms first."""

    def __init__(self) -> None:
        self.labels: dict[str, str] = {}
        self.counts: dict[str, int] = {}

    def add(self, kind: str, *terms: str) -> str:
        """Label for these terms (an existing label if any term already has one); every term is
        registered under it, so a second ID or spelling of the same thing is redacted too."""
        terms = tuple(t for t in terms if t and len(t) >= 2)
        label = next((self.labels[k] for t in terms for k in (t.lower(), normalise_id(t)) if k in self.labels), None)
        if label is None:
            base = KIND_LABELS.get(kind, kind.replace("_", " ").capitalize())
            self.counts[base] = self.counts.get(base, 0) + 1
            label = f"{base} #{self.counts[base]}"
        for t in terms:
            self.labels.setdefault(t.lower(), label)
            self.labels.setdefault(normalise_id(t), label)
        return label

    def label_for(self, term: str, kind: str) -> str:
        return self.labels.get(term.lower()) or self.labels.get(normalise_id(term)) or self.add(kind, term)

    def __call__(self, text: str) -> str:
        if not self.labels:
            return text
        terms = sorted(self.labels, key=len, reverse=True)
        pattern = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(t) for t in terms) + r")(?![A-Za-z0-9_])", re.I)
        return pattern.sub(lambda m: self.labels[m.group(1).lower()], text)


def build_redactor(pages: list[ModulePage], graph: ModuleGraph | None) -> Redactor:
    r = Redactor()
    for p in pages:
        for rec in p.records:
            r.add(rec.kind, rec.id, rec.name)
    if graph is not None:
        for n in graph.nodes:
            r.add("location", n.id, n.name)
        for npc in graph.npcs:
            r.add("npc", npc.id, npc.name)
        for c in graph.clues:
            r.add("clue", c.id)
        for c in graph.conclusions:
            r.add("conclusion", c.id)
        for f in graph.flags:
            r.add("flag", f.id)
        for t in graph.triggers:
            r.add("trigger", t.id)
        for e in graph.endings:
            r.add("ending", e.id, e.name)
        for n in graph.nodes:
            for h in n.hazards:
                r.add("hazard", h.id)
            for t in n.timers:
                r.add("timer", t.id, t.name)
        for i in graph.interpretations:
            r.add("interpretation", i.id)
        from candlelight.data.module_graph import all_facts

        for fid in all_facts(graph):
            r.add("fact", fid)
    return r


def render(
    manifest: SourceManifest,
    graph: ModuleGraph | None,
    flags: list[Flag],
    report: ModuleRunReport,
    pages: list[ModulePage],
) -> str:
    """Spoiler-safe: problems only, every name and ID redacted."""
    red = build_redactor(pages, graph)
    status = "VALID" if report.graph_valid else "NOT VALID"
    lines = [
        f"# Review: {manifest.name} (spoiler-safe)",
        "",
        f"Plan `{report.plan_id}`, finished {report.finished_at}, backend `{report.backend}`, "
        f"spent US${report.spent_usd:.2f}. Compiled against system `{report.system}`.",
        "",
        f"Module graph: **{status}**. Pages classified {report.classified}, extracted {report.extracted}, "
        f"second pass {report.second_pass}; {report.settled} disagreements settled from the page image, "
        f"{report.unsettled} still unclear; {len(flags)} open flags.",
        "",
        "Names, places and IDs are replaced with labels, so nothing here spoils the module. Check each flag "
        "against the page given; fix what is wrong with a correction (see data/README.md), not by editing files.",
        "",
    ]
    if report.failed:
        lines += ["## Failed calls", ""] + [f"- {red(f)}" for f in report.failed] + [""]
    if report.graph_errors:
        lines += ["## Validation errors", ""] + [f"- {red(e)}" for e in report.graph_errors] + [""]
    if report.skipped_pages:
        lines += ["Skipped locally as blank or art-only: " + ", ".join(report.skipped_pages), ""]
    open_flags = [f for f in flags if f.kind != "downgrade"]
    if open_flags:
        lines += ["## Flagged fields", ""]
        for f in sorted(open_flags, key=lambda f: (f.book, f.page)):
            who = red.label_for(f.record, f.kind)
            lines.append(f"- {who}: {red(f.message)}, {f.book} p.{f.page}")
        lines.append("")
    if report.downgraded:
        lines += ["## Kept as GM notes (the compiled version was invalid)", ""]
        lines += [f"- {red(d)}" for d in report.downgraded] + [""]
    if report.thin_conclusions:
        lines += ["## Conclusions with too few clues", ""] + [f"- {red(t)}" for t in report.thin_conclusions] + [""]
    if report.repairs:
        lines += ["## Repair passes", ""] + [f"- {red(x)}" for x in report.repairs] + [""]
    if report.corrections:
        lines += ["## Corrections applied", ""] + [f"- {red(c)}" for c in report.corrections] + [""]
    if not (open_flags or report.graph_errors or report.downgraded or report.thin_conclusions or report.failed):
        lines += ["Nothing flagged.", ""]
    lines += [
        "To see the whole compiled module (spoilers), run "
        f"`uv run python -m candlelight.codex full-review {report.manifest}`.",
        "",
    ]
    return "\n".join(lines)


# --- full review (spoilers) ---------------------------------------------------------------------


def _fact(f: Fact) -> str:
    page = f" (p.{f.source_page})" if f.source_page else ""
    return f"[{f.visibility}] {f.text}{page}"


def render_full(
    manifest: SourceManifest, graph: ModuleGraph, flags: list[Flag], settled: list[Flag], notes: list[Flag] = ()
) -> str:
    g = graph
    out = [
        f"# Full review: {manifest.name} (SPOILERS)",
        "",
        "Everything the Codex compiled, with each field's visibility ([known] shown at once, [discoverable] "
        "shown once found, [gm_only] never shown) and its page. Compare it with the book.",
        "",
        f"System `{g.system}`; start node `{g.start_node}`; attitudes {', '.join(g.attitudes)}"
        + (f"; crunch override `{g.crunch_override}`" if g.crunch_override else "")
        + (f"; clock starts {g.clock_start // 60:02d}:{g.clock_start % 60:02d}" if g.clock_start is not None else ""),
        "",
        "## Premise (player-facing)",
        "",
        g.overview,
        "",
        "## Hidden truth (GM only)",
        "",
        g.gm_overview or "(none)",
        "",
        "## Locations",
        "",
    ]
    for n in g.nodes:
        out.append(f"### {n.name} (`{n.id}`, starts {n.start_knowledge}{', SET PIECE' if n.set_piece else ''})")
        out += ["", f"- Description: {_fact(n.description)}"]
        out += [f"- Detail `{d.id}`: {_fact(d)}" for d in n.details]
        for x in n.exits:
            lock = f" requires `{x.requires}`" if x.requires else ""
            locked = f" (locked: {x.locked_text})" if x.locked_text else ""
            out.append(f"- Exit to `{x.to}`: {x.name} [{x.visibility}]{lock}{locked}")
        for h in n.hazards:
            inputs = ", ".join(f"{k}={v}" for k, v in h.inputs.items())
            when = f" when `{h.when}`" if h.when else ""
            out.append(f"- Hazard `{h.id}` ({h.fires}, mechanic `{h.mechanic}` {inputs}{when}): {_fact(h.fact)}")
        for t in n.timers:
            where = "anywhere" if t.anywhere else "here"
            every = f"{t.turns} turns" if t.minutes is None else f"{t.minutes} minutes"
            how = (" repeating" if t.repeat else "") + (" exact" if t.exact else "")
            out.append(f"- Timer `{t.id}` {t.name}: {every}{how} {where}, sets `{t.sets_flag}` [{t.visibility}]")
        if n.gm_notes:
            out.append(f"- GM notes: {n.gm_notes}")
        out.append("")
    out += ["## NPCs", ""]
    for p in g.npcs:
        out.append(f"### {p.name} (`{p.id}`, starts at `{p.node or 'off-stage'}`, {p.start_attitude})")
        out += [
            "",
            f"- Description: {_fact(p.description)}",
            f"- Motive: {_fact(p.motive)}",
            f"- Voice: {_fact(p.voice)}",
        ]
        out += [f"- Secret `{s.id}`: {_fact(s)}" for s in p.secrets]
        seen = f'seen as "{p.descriptor}"' if p.descriptor else "no descriptor"
        out.append(
            f"- Known: {p.start_known}, {seen}; presence {p.start_presence or 'not compiled'}"
            + (f"; looks: {p.appearance}" if p.appearance else "")
        )
        if p.start_task:
            out.append(f"- Starts: {p.start_task}")
        if p.carries:
            out.append(f"- Carries: {', '.join(p.carries)}")
        if p.stats:
            vals = ", ".join(f"{k} {v}" for k, v in p.stats.values.items())
            extra = ", ".join(f"{k}: {v}" for k, v in p.stats.fields.items())
            page = f" (p.{p.stats.source_page})" if p.stats.source_page else ""
            out.append(f"- Stats{page}: {vals}; health {p.stats.health}" + (f"; {extra}" if extra else ""))
        out.append("")
    out += ["## Conclusions and clues", ""]
    for c in g.conclusions:
        clues = [x for x in g.clues if x.points_to == c.id]
        out += [f"### `{c.id}`: {c.text} ({len(clues)} clues)", ""]
        for x in clues:
            where = f"at `{x.node}`" if x.node else ""
            who = f"from `{x.npc}`" if x.npc else ""
            added = " (ADDED by the compiler)" if x.added else ""
            out.append(f"- `{x.id}` {where}{' ' if where and who else ''}{who}{added}: {_fact(x.fact)}")
            if x.how:
                out.append(f"  - How: {x.how}")
            if x.relocate_hint:
                out.append(f"  - If lost: {x.relocate_hint}")
        out.append("")
    out += ["## Flags", ""]
    out += [f"- `{f.id}` (initial {f.initial}, narrator sets: {f.narrator_sets}): {f.description}" for f in g.flags]
    out += ["", "## Triggers", ""]
    for t in g.triggers:
        effects = "; ".join(
            f"{e.op} {e.flag or e.target or ''}{f' = {e.value}' if e.op == 'set_flag' else ''}"
            f"{f' to {e.to}' if e.to else ''}{f' ({e.text})' if e.text else ''}"
            for e in t.effects
        )
        out.append(f"- `{t.id}` when `{t.when}`{' (once)' if t.once else ''}: {effects}")
    out += ["", "## Interpretations (N11, GM only)", ""]
    out += [
        f"- `{i.id}` (p.{i.page or '?'}, confidence {i.confidence:.2f}): {i.text} Ruled: {i.reading}"
        + (f" ({i.reason})" if i.reason else "")
        for i in g.interpretations
    ] or ["- none"]
    out += ["", "## Endings", ""]
    out += [f"- `{e.id}` {e.name} when `{e.when}`: {_fact(e.text)}" for e in g.endings]
    out += ["", "## Open flags", ""]
    out += [f"- `{f.record}` ({f.kind}): {f.message}, {f.book} p.{f.page}" for f in flags] or ["- none"]
    out += ["", "## Settled from the page image (C6)", ""]
    out += [f"- `{f.record}` ({f.kind}): {f.message}, {f.book} p.{f.page}" for f in settled] or ["- none"]
    out += ["", "## Settler notes (free text, kept out of the spoiler-safe review)", ""]
    out += [f"- `{f.record}`: {f.message}, {f.book} p.{f.page}" for f in notes] or ["- none"]
    out.append("")
    return "\n".join(out)
