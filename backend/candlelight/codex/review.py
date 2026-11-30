"""The hand-review sheet for a compiled system: ``library/compiled/<system>/review.md``.

Lists what the engine will enforce (stats, saves, resolution, mechanics, tables, creation)
with page references, so Jarrad can check it against his books. It contains book-derived
content, so it only ever lives in git-ignored ``library/``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from candlelight.codex.records import Flag
from candlelight.data.models import SourceManifest
from candlelight.data.system_schema import Cite, SystemSchema

if TYPE_CHECKING:
    from candlelight.codex.pipeline import RunReport


def _cite(c: Cite | None) -> str:
    return f"{c.book} p.{c.page}" if c else "no source"


def _steps(steps) -> list[str]:
    out = []
    for s in steps:
        d = s.model_dump(exclude_none=True)
        op = d.pop("op")
        when = d.pop("when", None)
        body = ", ".join(f"{k}={v}" for k, v in d.items())
        out.append(f"    - `{op}` {body}" + (f" **when** `{when}`" if when else ""))
    return out


def render(manifest: SourceManifest, schema: SystemSchema | None, flags: list[Flag], report: RunReport) -> str:
    lines = [f"# Review: {manifest.name}", ""]
    status = "VALID" if report.schema_valid else "NOT VALID"
    lines += [
        f"Plan `{report.plan_id}`, finished {report.finished_at}, backend `{report.backend}`, "
        f"spent US${report.spent_usd:.2f}.",
        "",
        f"Schema: **{status}**. Pages classified {report.classified}, extracted {report.extracted}; "
        f"{report.tables} tables, {report.reference_tables} reference tables and {report.items} items attached; "
        f"{report.flags} flags; "
        f"{report.index_chunks} rules-index chunks.",
        "",
        "Check each section against the book page given. Anything wrong: note it as a playtest bug "
        "(prompt or extraction fix), not by editing this file.",
        "",
    ]
    if report.skipped_pages:
        lines += [
            "Skipped locally as blank or art-only (check none holds an image-only table): "
            + ", ".join(report.skipped_pages),
            "",
        ]
    if report.schema_errors:
        lines += ["## Validation errors", ""] + [f"- {e}" for e in report.schema_errors] + [""]
    if report.compile_kept:
        lines += [
            "## Compile kept from the last schema (`--keep-compile`)",
            "",
            "Stats, saves, resolution, mechanics, creation and the action map are from the last compile. "
            "Tables, reference tables and items are current. These rule records are not compiled yet "
            "(a normal run compiles them):",
            "",
        ]
        lines += [f"- {r}" for r in report.uncompiled_rules] or ["- none"]
        lines.append("")
    if report.corrections:
        lines += ["## Corrections applied (`corrections.json`)", ""] + [f"- {c}" for c in report.corrections] + [""]
    if report.guidance:
        lines += [f"Narrator guidance: {report.guidance}.", ""]
    if report.repairs:
        lines += ["## Repair passes this run", ""] + [f"- {r}" for r in report.repairs] + [""]
    if report.failed:
        lines += ["## Failed calls (retried on the next run)", ""] + [f"- {f}" for f in report.failed] + [""]
    if schema is None:
        return "\n".join(lines)

    lines += ["## Stats", ""]
    for s in schema.stats:
        lines.append(
            f"- **{s.name}** (`{s.id}`): {s.generation or 'no roll'}, range {s.low}-{s.high}. "
            f"{s.description} — {_cite(s.source)}"
        )
    lines += ["", "## Saves", ""]
    for s in schema.saves:
        lines.append(
            f"- **{s.name}** (`{s.id}`): {s.generation or 'no roll'}, range {s.low}-{s.high}. "
            f"{s.description} — {_cite(s.source)}"
        )
    lines += ["", "## Resources", ""]
    for r in schema.resources:
        cap = f"`{r.max}`" if r.max else "none"
        lines.append(
            f"- **{r.name}** (`{r.id}`): start `{r.start}`, max {cap}, min {r.low}. {r.description} — {_cite(r.source)}"
        )
    lines += ["", "## Resolution", ""]
    for r in schema.resolutions:
        lines.append(
            f"- **{r.name}** (`{r.id}`): roll {r.die}{' (zero-based)' if r.zero_based else ''}, "
            f"{r.method.replace('_', ' ')} `{r.target}`; critical: {r.critical}; "
            f"auto success {r.auto_success or '-'}; auto failure {r.auto_failure or '-'}; "
            f"advantage rolls {r.advantage_dice}. {r.notes} — {_cite(r.source)}"
        )
    lines += ["", "## Mechanics (stress, panic, wounds, ...)", ""]
    for m in schema.mechanics:
        inputs = f" inputs: {', '.join(m.inputs)}." if m.inputs else ""
        lines.append(f"- **{m.name}** (`{m.id}`): {m.trigger}{inputs} — {_cite(m.source)}")
        lines += _steps(m.steps)
    lines += ["", "## Conditions", ""]
    for c in schema.conditions:
        lines.append(f"- **{c.name}** (`{c.id}`): {c.effect} — {_cite(c.source)}")
    lines += ["", "## Tables", ""]
    for t in schema.tables:
        lines.append(
            f"- **{t.name}** (`{t.id}`): {t.dice}{' zero-based' if t.zero_based else ''}, "
            f"{len(t.rows)} rows — {_cite(t.source)}"
        )
        for row in t.rows:
            span = f"{row.low}" if row.low == row.high else f"{row.low}-{row.high}"
            lines.append(f"    - {span}: {row.result}")
    lines += ["", "## Reference tables", ""]
    for rt in schema.reference_tables:
        lines.append(f"- **{rt.name}** (`{rt.id}`): {len(rt.entries)} entries — {_cite(rt.source)}")
        for e in rt.entries:
            values = "; ".join(f"{f.key} {f.value}" for f in e.fields)
            lines.append(f"    - {e.name}: {values}")
    lines += ["", "## Character creation", ""]
    for i, c in enumerate(schema.creation, 1):
        detail = c.dice or c.value or (f"table {c.table}" if c.table else "")
        target = f" → `{c.target}`" if c.target else ""
        lines.append(f"{i}. **{c.name}** ({c.kind}) {detail}{target}. {c.text} — {_cite(c.source)}")
        for opt in c.options:
            skills = f" skills: {', '.join(opt.grants_skills)}" if opt.grants_skills else ""
            lines.append(f"    - {opt.name}: {opt.description}{skills}")
            lines += ["  " + s for s in _steps(opt.effects)]
    lines += ["", "## Skills", ""]
    for s in schema.skills:
        req = f", requires one of {', '.join(s.requires_any)}" if s.requires_any else ""
        lines.append(f"- {s.name} (`{s.id}`): +{s.bonus}{req} — {_cite(s.source)}")
    lines += ["", "## Action map", ""]
    for a in schema.action_map:
        how = f"mechanic `{a.mechanic}`" if a.mechanic else f"`{a.resolution}` vs `{a.target}`"
        lines.append(f"- {a.intent}: {a.description} → {how}")
    lines += ["", f"## Items ({len(schema.items)})", ""]
    for item in schema.items:
        cost = f", cost {item.cost}" if item.cost is not None else ""
        extra = "; ".join(f"{f.key} {f.value}" for f in item.fields)
        lines.append(f"- {item.name} ({item.category or 'item'}{cost}) {extra} — {_cite(item.source)}")
    lines += ["", f"Crunch default: `{schema.crunch_default}`", ""]
    lines += ["## Flags", ""] + (
        [f"- {f.book} p.{f.page} {f.kind} `{f.record}`: {f.message}" for f in flags] or ["- none"]
    )
    return "\n".join(lines) + "\n"
