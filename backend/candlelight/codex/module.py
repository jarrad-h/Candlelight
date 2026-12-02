"""The Codex pipeline for a module manifest (C1-C6, C9, C10, C12, C15, C16; m3).

A module compiles against its system's already-compiled schema (never re-running the system):

1. split (free), classify (Small, batch) and extract module records (Mid, batch);
2. C4: a numbers-only second pass (Small, different prompt, batch) over stat blocks, tables
   and other pages listed in ``codex_second_pass_types``;
3. C5: validate records and diff the two passes; C6: pages with disagreements or failures are
   re-read from the page image (Top) and their records settled;
4. C9: compile the graph in four sections (Top), convert, check against the system, repair the
   sections that own errors, then downgrade what still fails (to GM notes, flagged);
5. hand corrections (free), then ``module_graph.json``, ``review.md`` (spoiler-safe, C10) and the
   rest under ``library/compiled/<module>/``. ``full_review`` writes the whole graph on demand.

Every model step is cached under a fingerprint of its inputs (C15), and a run only does what its
approved plan listed (C16).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from candlelight.codex import corrections as corr
from candlelight.codex.module_wire import MODULE_SECTIONS, WireError, module_section_of, wire_to_graph
from candlelight.codex.outputs import raw_source, rejected, write_compiled
from candlelight.codex.pipeline import (
    CLASSIFIER,
    IMAGE_TYPES,
    BookPages,
    CodexContext,
    CodexError,
    Plan,
    SpendGuard,
    StepCache,
    StepEstimate,
    WorkItem,
    _digest,
    _estimate_call,
    _pydantic_lines,
    _run_items,
    _step_estimate,
    agent_fingerprint,
    classify_items,
    extract_items,
    get_section,
    load_books,
    page_prompt,
    page_summary,
)
from candlelight.codex.records import (
    Flag,
    ModulePageExtraction,
    ModuleRecord,
    NumbersExtraction,
    PageClassification,
    SettleOutput,
    diff_numbers,
    normalise_id,
    validate_module_record,
)
from candlelight.codex.split import render_page_png
from candlelight.data.models import SourceManifest
from candlelight.data.module_graph import MODULE_GRAPH_VERSION, ModuleGraph, check_module_graph, thin_conclusions
from candlelight.data.system_schema import SystemSchema
from candlelight.llm.pricing import estimate_text_tokens
from candlelight.llm.types import ModelRequest, Part

log = logging.getLogger("candlelight.codex")

MODULE_EXTRACTOR = "codex_module_extractor"
SECOND_PASS = "codex_second_pass"
SETTLER = "codex_settler"
MODULE_COMPILE_AGENTS = {name: f"codex_module_{name}" for name, _ in MODULE_SECTIONS}
MODULE_ROLES = ("module",)
REPAIR_PROMPT = "codex/schema_compiler_repair.md"
GRAPH_FILE = "module_graph.json"
RAW_GRAPH = "module_graph.compiled.json"  # as compiled, before corrections
FULL_REVIEW = "full_review.md"


class ModuleRunReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = "module"
    plan_id: str
    manifest: str
    system: str
    finished_at: str
    backend: str
    spent_usd: float
    classified: int
    extracted: int
    second_pass: int
    settled: int
    unsettled: int
    failed: list[str]
    flags: int
    skipped_pages: list[str]
    graph_valid: bool
    graph_errors: list[str]
    repairs: list[str] = []
    downgraded: list[str] = []
    thin_conclusions: list[str] = []
    corrections: list[str] = []
    counts: dict[str, int] = {}

    @property
    def schema_valid(self) -> bool:  # same name as the system report, for the CLI
        return self.graph_valid


# --- the system the module runs on --------------------------------------------------------------


def load_system(ctx: CodexContext, manifest: SourceManifest) -> SystemSchema:
    path = ctx.out_dir(manifest.system or "") / "system_schema.json"
    if not path.is_file():
        raise CodexError(
            f"module needs the compiled '{manifest.system}' system first: run `codex estimate {manifest.system}` "
            "and its plan (or copy its library/compiled folder to this machine)"
        )
    return SystemSchema.model_validate_json(path.read_text(encoding="utf-8"))


def system_summary(system: SystemSchema, presets: list[str]) -> str:
    """What the module compiler may reference, by ID (stable across a recompile of the module)."""
    lines = [f"System: {system.name} ({system.id})"]
    for key in ("stats", "saves", "resources", "conditions", "skills"):
        entries = getattr(system, key)
        lines.append(f"{key}: " + (", ".join(f"{e.id} ({e.name})" for e in entries) or "(none)"))
    lines.append("mechanics (id: inputs - trigger):")
    lines += [f"- {m.id}: inputs [{', '.join(m.inputs)}] - {m.trigger or m.name}" for m in system.mechanics]
    lines.append(f"dial presets: {', '.join(presets)}")
    return "\n".join(lines)


def _system_ids(system: SystemSchema) -> dict:
    return {
        "id": system.id,
        **{
            k: sorted(e.id for e in getattr(system, k)) for k in ("stats", "saves", "resources", "conditions", "skills")
        },
        "mechanics": sorted(f"{m.id}:{','.join(sorted(m.inputs))}" for m in system.mechanics),
    }


# --- second pass and settling (C4, C5, C6) ----------------------------------------------------


def second_pass_items(ctx: CodexContext, classify: list[WorkItem], cache: StepCache) -> list[WorkItem]:
    game = ctx.defs.game
    agent_fp = agent_fingerprint(ctx, SECOND_PASS)
    out = []
    for ci in classify:
        if ci.cached is None:
            continue
        cls = PageClassification.model_validate(ci.cached)
        if not cls.needs_extraction or cls.page_type not in game.codex_second_pass_types:
            continue
        with_image = cls.page_type in IMAGE_TYPES or ci.page.chars < game.codex_image_below_chars
        fp = _digest(
            {
                "step": "second_pass",
                **agent_fp,
                "book": ci.book.id,
                "page": ci.page.page,
                "text": ci.page.text_hash,
                "type": cls.page_type,
                "image": ci.file_hash if with_image else "",
                "edge": game.codex_image_max_edge_px if with_image else 0,
            }
        )
        out.append(
            WorkItem(
                "second_pass",
                ci.book,
                ci.page,
                ci.pdf,
                fp,
                with_image,
                cls.page_type,
                cached=cache.get("second_pass", fp),
                file_hash=ci.file_hash,
            )
        )
    return out


@dataclass
class SettleItem:
    book_id: str
    page: int
    work: WorkItem  # the extract item (page text, pdf)
    disputed: list[ModuleRecord]
    second: list[dict]
    flags: list[Flag]
    fingerprint: str
    cached: dict | None = None


def page_flags(ctx: CodexContext, extract: WorkItem, second: WorkItem | None) -> tuple[list[ModuleRecord], list[Flag]]:
    """First-pass records of a page and their validation and diff flags."""
    recs = ModulePageExtraction.model_validate(extract.cached).records if extract.cached else []
    min_conf = ctx.defs.game.codex_flag_below_confidence
    flags = [f for r in recs for f in validate_module_record(r, extract.book.id, extract.page.page, min_conf)]
    if second is not None and second.cached is not None:
        nums = NumbersExtraction.model_validate(second.cached).records
        flags += diff_numbers(recs, nums, extract.book.id, extract.page.page)
    return recs, flags


def settle_items(
    ctx: CodexContext, extract: list[WorkItem], second: list[WorkItem], cache: StepCache
) -> tuple[list[SettleItem], int]:
    """Pages with disputed records, once both passes are known; and how many pages are not known
    yet (so the estimate is an upper bound)."""
    agent_fp = agent_fingerprint(ctx, SETTLER)
    by_page = {(s.book.id, s.page.page): s for s in second}
    out: list[SettleItem] = []
    unknown = 0
    for ex in extract:
        sp = by_page.get((ex.book.id, ex.page.page))
        if ex.cached is None or (sp is not None and sp.cached is None):
            unknown += 1 if sp is not None else 0
            continue
        recs, flags = page_flags(ctx, ex, sp)
        if not flags:
            continue
        ids = {f.record for f in flags}
        disputed = [r for r in recs if r.id in ids]
        second_recs = [] if sp is None else sp.cached["records"]
        fp = _digest(
            {
                "step": "settle",
                **agent_fp,
                "book": ex.book.id,
                "page": ex.page.page,
                "text": ex.page.text_hash,
                "image": ex.file_hash or "",
                "disputed": [r.model_dump() for r in disputed],
                "second": second_recs,
                "flags": [f.message for f in flags],
            }
        )
        out.append(
            SettleItem(ex.book.id, ex.page.page, ex, disputed, second_recs, flags, fp, cached=cache.get("settle", fp))
        )
    return out, unknown


def settle_request(ctx: CodexContext, item: SettleItem, with_pixels: bool) -> ModelRequest:
    edge = ctx.defs.game.codex_image_max_edge_px
    parts: list[Part] = []
    if with_pixels:
        png, size = render_page_png(item.work.pdf, item.page, edge)
        parts.append(Part(image_png=png, image_size=size))
    else:
        from candlelight.codex.split import image_size

        parts.append(Part(image_size=image_size(item.work.page, edge)))
    body = {
        "problems": [f"{f.record}: {f.message}" for f in item.flags],
        "first_pass": [r.model_dump() for r in item.disputed],
        "second_pass": item.second,
    }
    parts.append(Part(text=page_prompt(item.work) + "\n\n--- disputed ---\n" + json.dumps(body, ensure_ascii=False)))
    return ModelRequest(
        SETTLER, tuple(parts), custom_id=f"se-{item.fingerprint[:20]}", meta={"book": item.book_id, "page": item.page}
    )


@dataclass
class ModulePage:
    book_id: str
    page: int
    records: list[ModuleRecord]


@dataclass
class Settled:
    pages: list[ModulePage]
    flags: list[Flag]  # still open: review them
    settled: list[Flag] = field(default_factory=list)  # fixed by C6 (counted in the review)
    notes: list[Flag] = field(default_factory=list)  # the settler's free text: full review only (C10)
    unsettled: int = 0


def apply_settling(
    ctx: CodexContext, extract: list[WorkItem], second: list[WorkItem], settles: list[SettleItem]
) -> Settled:
    """Records per page after settling. A resolved record replaces the first pass's and its flags
    close; an unresolved one keeps its flags plus the settler's note."""
    by_page = {(s.book.id, s.page.page): s for s in second}
    settled_by_page = {(s.book_id, s.page): s for s in settles}
    out = Settled([], [])
    for ex in sorted(extract, key=lambda i: (i.book.id, i.page.page)):
        if ex.cached is None:
            continue
        recs, flags = page_flags(ctx, ex, by_page.get((ex.book.id, ex.page.page)))
        st = settled_by_page.get((ex.book.id, ex.page.page))
        if st is not None and st.cached is not None:
            result = SettleOutput.model_validate(st.cached)
            fixed = {s.id: s for s in result.records}
            new_recs = []
            for r in recs:
                s = fixed.pop(r.id, None)
                new_recs.append(s.record if s else r)
            new_recs += [s.record for s in fixed.values()]  # found by the second pass only
            resolved = {s.id for s in result.records if s.resolved}
            for f in flags:
                (out.settled if f.record in resolved else out.flags).append(f)
            out.notes += [
                Flag(book=ex.book.id, page=ex.page.page, record=r.id, kind="settle", message=r.note)
                for r in result.records
                if r.note
            ]
            out.unsettled += sum(1 for s in result.records if not s.resolved)
            recs = new_recs
        else:
            out.flags += flags
        out.pages.append(ModulePage(ex.book.id, ex.page.page, recs))
    return out


# --- compile (C9) ---------------------------------------------------------------------------


def compile_base(manifest: SourceManifest, system: SystemSchema, presets: list[str], pages: list[ModulePage]) -> str:
    lines = [f"Module: {manifest.name}", "Books:"]
    lines += [f"- {b.id}: {b.title} ({b.role})" for b in manifest.books if b.use]
    lines += ["", system_summary(system, presets), "", "Records (one JSON object per line):"]
    for p in pages:
        for r in p.records:
            lines.append(
                json.dumps(
                    {
                        "book": p.book_id,
                        "page": p.page,
                        "kind": r.kind,
                        "id": r.id,
                        "name": r.name,
                        "summary": r.summary,
                        "details": r.details,
                        "secret": r.secret,
                        "fields": {f.key: f.value for f in r.fields},
                        "dice": r.dice,
                        "rows": [[x.low, x.high, x.result] for x in r.rows],
                    },
                    ensure_ascii=False,
                )
            )
    return "\n".join(lines)


def _section_ids(earlier: dict[str, dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for name, section in earlier.items():
        for key, value in section.items():
            if isinstance(value, list):
                out[f"{name}.{key}"] = sorted(str(x.get("id")) for x in value if isinstance(x, dict))
            else:
                out[f"{name}.{key}"] = [str(value)[:0]]  # text fields: presence only
    return out


def stable_base(base: str, system: SystemSchema, presets: list[str]) -> str:
    """The compile base as a cache key sees it (m4): the system by IDs and mechanic inputs only, so
    rewording a mechanic's trigger or adding a dial preset doesn't re-run (and re-pay for) every
    module section. The compiler still sees the full summary."""
    return base.replace(system_summary(system, presets), json.dumps(_system_ids(system), sort_keys=True))


def section_keys(ctx: CodexContext, base: str, stable: str, name: str, earlier: dict[str, dict]) -> tuple[str, str]:
    """(key, m3 key). The m3 key hashed the full base; it is still looked up (and a hit migrated)
    so sections compiled before m4 stay cached."""
    repair = hashlib.sha256((ctx.defs.prompts_dir / REPAIR_PROMPT).read_bytes()).hexdigest()[:16]
    common = {
        "step": f"module_{name}",
        **agent_fingerprint(ctx, MODULE_COMPILE_AGENTS[name]),
        "graph_version": MODULE_GRAPH_VERSION,
        "repair_prompt": repair,
        "earlier_ids": _section_ids(earlier),
    }
    key = _digest({**common, "v": 2, "base": hashlib.sha256(stable.encode()).hexdigest()})
    return key, _digest({**common, "base": hashlib.sha256(base.encode()).hexdigest()})


def section_request(
    ctx: CodexContext,
    name: str,
    fp: str,
    base: str,
    earlier: dict[str, dict],
    repair: tuple[list[str], str] | None,
    attempt: int,
) -> ModelRequest:
    parts: list[Part] = []
    if earlier:
        parts.append(
            Part(
                text="Sections already written (reference their IDs; do not repeat them):\n"
                + json.dumps(earlier, ensure_ascii=False, separators=(",", ":"))
            )
        )
    if repair is not None:
        template = (ctx.defs.prompts_dir / REPAIR_PROMPT).read_text(encoding="utf-8")
        errors, previous = repair
        parts.append(
            Part(text=template.replace("{{errors}}", "- " + "\n- ".join(errors)).replace("{{previous}}", previous))
        )
    return ModelRequest(
        MODULE_COMPILE_AGENTS[name], tuple(parts), system_extra=base, custom_id=f"m{name[:2]}-{fp[:16]}-{attempt}"
    )


_HAZARD = re.compile(r"^nodes\.(?P<node>[a-z0-9_]+)\.(?P<what>hazards|timers)\.(?P<id>[a-z0-9_]+)")
_EXIT = re.compile(r"^nodes\.(?P<node>[a-z0-9_]+)\.exits\.(?P<to>[a-z0-9_]+)\.requires")
_TRIGGER = re.compile(r"^triggers\.(?P<id>[a-z0-9_]+)")
_CLUE = re.compile(r"^clues\.(?P<id>[a-z0-9_]+)")


def downgrade(sections: dict[str, dict], errors: list[str]) -> tuple[list[str], list[str]]:
    """Turn parts that still fail validation into GM notes instead of failing the graph: a hazard,
    timer or trigger is dropped and described in the GM notes; an exit's broken lock becomes a GM
    note; a clue at an unknown place is dropped. Returns (remaining errors, what was downgraded)."""
    m, r, c = sections["map"], sections["rules"], sections["clues"]
    owner = {"hazards": r, "timers": sections["timers"]}  # m4: timers have their own section
    nodes = {n["id"]: n for n in m["nodes"]}
    remaining: list[str] = []
    done: list[str] = []

    def note(node: dict | None, text: str) -> None:
        if node is None:
            m["gm_overview"] = (m["gm_overview"] + " " + text).strip()
        else:
            node["gm_notes"] = (node["gm_notes"] + " " + text).strip()

    for e in errors:
        problem = e.split(":", 1)[1].strip() if ":" in e else e
        if mm := _HAZARD.match(e):
            key = mm["what"]
            found = next((x for x in owner[key][key] if x["id"] == mm["id"]), None)
            if found is None:
                remaining.append(e)
                continue
            owner[key][key].remove(found)
            text = found.get("fact", {}).get("text") or found.get("name", "")
            note(
                nodes.get(mm["node"]), f"[GM rules {key[:-1]} {mm['id']}: {text} (compiled version invalid: {problem})]"
            )
            done.append(f"{key[:-1]} {mm['id']}: {problem}")
        elif mm := _EXIT.match(e):
            node = nodes.get(mm["node"])
            ex = next((x for x in node["exits"] if x["to"] == mm["to"]), None) if node else None
            if ex is None:
                remaining.append(e)
                continue
            note(
                node,
                f"[The way to {mm['to']} should stay closed until: {ex['requires']} (expression invalid: {problem})]",
            )
            ex["requires"] = ""
            done.append(f"exit {mm['node']} -> {mm['to']} lock: {problem}")
        elif mm := _TRIGGER.match(e):
            found = next((x for x in r["triggers"] if x["id"] == mm["id"]), None)
            if found is None:
                remaining.append(e)
                continue
            r["triggers"].remove(found)
            effects = "; ".join(f"{x['op']} {x['flag'] or x['target'] or x['text']}" for x in found["effects"])
            note(None, f"[GM handles trigger {mm['id']}: when {found['when']} then {effects} (invalid: {problem})]")
            done.append(f"trigger {mm['id']}: {problem}")
        elif (mm := _CLUE.match(e)) and ("unknown node" in e or "unknown npc" in e or "needs a node" in e):
            found = next((x for x in c["clues"] if x["id"] == mm["id"]), None)
            if found is None:
                remaining.append(e)
                continue
            c["clues"].remove(found)
            done.append(f"clue {mm['id']} dropped: {problem}")
        else:
            remaining.append(e)
    return remaining, done


def build_graph(
    sections: dict[str, dict], manifest_id: str, manifest: SourceManifest, system: SystemSchema, presets: set[str]
) -> tuple[ModuleGraph | None, list[str]]:
    try:
        graph = wire_to_graph(sections, manifest_id, manifest.name, system.id)
    except ValidationError as e:
        return None, _pydantic_lines(e)
    except WireError as e:
        return None, e.errors
    except ValueError as e:
        return None, [str(e)]
    graph = hide_details(graph)
    return graph, check_module_graph(graph, system, presets)


def hide_details(graph: ModuleGraph) -> ModuleGraph:
    """C9 rule (Jarrad 2026-12-01): a node's description is the first glance on entering; its
    details stay hidden until the Narrator reveals them, whatever visibility the compiler gave.
    ("Mike's old bunk has been cleaned out" showed on entering the quarters.) gm_only stays gm_only."""
    nodes = [
        n.model_copy(
            update={
                "details": [
                    d.model_copy(update={"visibility": "discoverable"}) if d.visibility == "known" else d
                    for d in n.details
                ]
            }
        )
        for n in graph.nodes
    ]
    return graph.model_copy(update={"nodes": nodes})


async def compile_module(
    ctx: CodexContext,
    guard: SpendGuard,
    cache: StepCache,
    manifest: SourceManifest,
    manifest_id: str,
    system: SystemSchema,
    base: str,
    session: str,
    failed: list[str],
    repairs: list[str],
    planned: set[str],
) -> tuple[ModuleGraph | None, list[str], list[str]]:
    """Sections in order, each cached on its own; validation errors go back to the sections that own
    them (``codex_compile_repairs`` passes), then what still fails is downgraded. Returns
    (graph, errors, downgraded)."""
    presets = set(ctx.defs.dial_presets)
    outputs: dict[str, dict] = {}
    pending: dict[str, tuple[list[str], str]] = {}
    # A plan with every section cached promised no compile spend: no paid repairs then (straight
    # to the free downgrade); estimate again after fixing data or prompts to plan new calls.
    passes_left = ctx.defs.game.codex_compile_repairs if planned else 0
    attempt = 0
    names = [n for n, _ in MODULE_SECTIONS]
    stable = stable_base(base, system, sorted(presets))
    while True:
        restart = False
        for name, model in MODULE_SECTIONS:
            earlier = {n: outputs[n] for n in names[: names.index(name)]}
            keys = section_keys(ctx, base, stable, name, earlier)
            fp = keys[0]
            step = f"module_{name}"
            if name not in pending:
                cached = get_section(cache, step, keys)
                if cached is not None:
                    try:
                        model.model_validate(cached)
                        outputs[name] = cached
                        continue
                    except ValidationError:
                        pass
            if step not in planned and attempt == 0:
                raise CodexError(
                    f"{step} needs a call that this plan did not include. Nothing was spent on it and earlier "
                    "steps are cached: run `codex estimate` again to see the cost."
                )
            repair = pending.pop(name, None)
            req = section_request(ctx, name, fp, base, earlier, repair, attempt)
            guard.check(step + (" repair" if repair else ""), _estimate_call(ctx, req.agent_id, req)[2])
            log.info("%s%s", step, " (repair)" if repair else "")
            res = await ctx.client.call(req, session=session)
            guard.add([res])
            if res.parsed is not None:
                outputs[name] = res.parsed.model_dump()
                cache.put(step, fp, outputs[name])
            elif res.raw_text is not None and passes_left > 0:
                passes_left -= 1
                attempt += 1
                pending[name] = ([res.error or "output does not match the schema"], res.raw_text)
                repairs.append(f"pass {attempt}: {name} off-schema: {res.error}")
                restart = True
                break
            elif res.raw_text is not None:
                return None, [f"{step}: {res.error}"], []
            else:
                failed.append(f"{step}: {res.error}")
                return None, [], []
        if restart:
            continue
        graph, errors = build_graph(outputs, manifest_id, manifest, system, presets)
        if graph is not None and not errors:
            return graph, [], []
        if passes_left <= 0:
            if graph is None:
                return None, errors, []
            work = json.loads(json.dumps(outputs))
            remaining, done = downgrade(work, errors)
            graph2, errors2 = build_graph(work, manifest_id, manifest, system, presets)
            if done and graph2 is not None and not errors2:
                return graph2, [], done
            return graph, errors, []
        passes_left -= 1
        attempt += 1
        by_section: dict[str, list[str]] = {}
        for e in errors:
            by_section.setdefault(module_section_of(e), []).append(e)
        for name, errs in by_section.items():
            pending[name] = (errs, json.dumps(outputs[name], ensure_ascii=False))
            repairs.append(f"pass {attempt}: {name} ({len(errs)} errors): " + "; ".join(errs[:5]))


# --- plan ------------------------------------------------------------------------------------


def module_plan_fingerprint(
    ctx: CodexContext, manifest: SourceManifest, books: list[BookPages], system: SystemSchema
) -> str:
    agents = (CLASSIFIER, MODULE_EXTRACTOR, SECOND_PASS, SETTLER, *MODULE_COMPILE_AGENTS.values())
    return _digest(
        {
            "manifest": manifest.model_dump(),
            "books": {bp.book.id: bp.file_hash for bp in books},
            "agents": {a: agent_fingerprint(ctx, a) for a in agents},
            "tiers": {t: tier.model_dump() for t, tier in ctx.defs.tiers.items()},
            "game": ctx.defs.game.model_dump(),
            "graph_version": MODULE_GRAPH_VERSION,
            "system": _digest(system.model_dump()),
            "backend": ctx.client.backend.name,
        }
    )


@dataclass
class _Work:
    books: list[BookPages]
    classify: list[WorkItem]
    skipped: list[str]
    extract: list[WorkItem]
    unknown: list[WorkItem]
    second: list[WorkItem]


def _work(ctx: CodexContext, manifest_id: str, cache: StepCache) -> _Work:
    books = load_books(ctx, manifest_id)
    classify, skipped = classify_items(ctx, books, cache, MODULE_ROLES)
    extract, unknown = extract_items(ctx, classify, cache, False, MODULE_EXTRACTOR)
    return _Work(books, classify, skipped, extract, unknown, second_pass_items(ctx, classify, cache))


def _compile_estimates(
    ctx: CodexContext, cache: StepCache, base: str | None, extract_out_tokens: int, system: SystemSchema
) -> list[StepEstimate]:
    cpt = ctx.defs.game.estimate_chars_per_token
    text = base if base is not None else "x" * int(extract_out_tokens * cpt)
    out = []
    earlier: dict[str, dict] = {}
    missed = base is None
    presets = sorted(ctx.defs.dial_presets)
    written_tokens = 0
    for name, model in MODULE_SECTIONS:
        agent_id = MODULE_COMPILE_AGENTS[name]
        agent = ctx.defs.agents[agent_id]
        cached = None
        if not missed:
            keys = section_keys(ctx, text, stable_base(text, system, presets), name, earlier)
            cached = get_section(cache, f"module_{name}", keys)
            if cached is not None:
                try:
                    model.model_validate(cached)
                except ValidationError:
                    cached = None
        if cached is not None:
            earlier[name] = cached
            out.append(
                StepEstimate(
                    book="(all)",
                    step=f"module_{name}",
                    agent=agent_id,
                    model=ctx.defs.tiers[agent.tier].model,
                    batch=False,
                    pages_to_run=0,
                    pages_cached=1,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                )
            )
            continue
        # Counted because an earlier section re-runs: it is reused if that section keeps its IDs.
        after_rerun = any(e.pages_to_run for e in out)
        missed = True
        earlier_tokens = written_tokens + (estimate_text_tokens(json.dumps(earlier), cpt) if earlier else 0)
        filler = (Part(text="x" * int(earlier_tokens * cpt)),) if earlier_tokens else ()
        tin, tout, cost = _estimate_call(
            ctx, agent_id, ModelRequest(agent_id, filler, system_extra=text, custom_id="estimate")
        )
        written_tokens += agent.estimate_output_tokens
        out.append(
            StepEstimate(
                book="(all)",
                step=f"module_{name}",
                agent=agent_id,
                model=ctx.defs.tiers[agent.tier].model,
                batch=agent.batch,
                pages_to_run=1,
                pages_cached=0,
                input_tokens=tin,
                output_tokens=tout,
                cost_usd=round(cost, 4),
                note="upper bound: reused if the sections before it keep their IDs" if after_rerun else "",
            )
        )
    repairs = ctx.defs.game.codex_compile_repairs
    if repairs and any(e.pages_to_run for e in out):
        repair = f"up to {repairs} repair pass(es) more if validation fails (only the sections with errors)"
        out[-1].note = f"{out[-1].note}; {repair}" if out[-1].note else repair
    return out


def estimate_module(ctx: CodexContext, manifest_id: str) -> Plan:
    """C16 for a module: what a run would call and cost. Saved as a plan."""
    manifest = ctx.manifest(manifest_id, "module")
    system = load_system(ctx, manifest)
    out = ctx.out_dir(manifest_id)
    cache = StepCache(ctx.cache_dir(manifest_id))
    w = _work(ctx, manifest_id, cache)
    steps: list[StepEstimate] = []
    for bp in w.books:
        if bp.book.role not in MODULE_ROLES:
            steps.append(
                StepEstimate(
                    book=bp.book.id,
                    step="skip",
                    agent="-",
                    model="-",
                    batch=False,
                    pages_to_run=0,
                    pages_cached=0,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                    note=f"role {bp.book.role} is not read for modules",
                )
            )
            continue
        mine = [i for i in w.classify if i.book.id == bp.book.id]
        steps.append(_step_estimate(ctx, bp.book.id, "classify", CLASSIFIER, mine))
        known = [i for i in w.extract if i.book.id == bp.book.id]
        guess = [
            WorkItem("extract", i.book, i.page, i.pdf, "unknown-" + i.fingerprint, True, "location")
            for i in w.unknown
            if i.book.id == bp.book.id
        ]
        note = f"upper bound: {len(guess)} pages not classified yet, all assumed extracted with images" if guess else ""
        steps.append(_step_estimate(ctx, bp.book.id, "extract", MODULE_EXTRACTOR, known + guess, note))
        sp_known = [i for i in w.second if i.book.id == bp.book.id]
        sp_guess = [
            WorkItem("second_pass", i.book, i.page, i.pdf, "unknown-" + i.fingerprint, True, "stat_block")
            for i in w.unknown
            if i.book.id == bp.book.id
        ]
        steps.append(
            _step_estimate(
                ctx,
                bp.book.id,
                "second_pass",
                SECOND_PASS,
                sp_known + sp_guess,
                "numbers only (C4)" + (", upper bound" if sp_guess else ""),
            )
        )
        # C6: exact when both passes are cached, else every page the second pass reads (upper bound).
        settle_known, pending = settle_items(ctx, [i for i in known if i.cached is not None], sp_known, cache)
        to_settle = [s for s in settle_known if s.cached is None]
        cost = tin = tout = 0
        for s in to_settle:
            a, b, c = _estimate_call(ctx, SETTLER, settle_request(ctx, s, with_pixels=False))
            tin, tout, cost = tin + a, tout + b, cost + c
        # Any page whose records aren't known yet may need settling: not classified, not extracted,
        # or extracted but its second pass not run yet (validation flags can come from any page).
        unsure = pending + len(guess) + sum(1 for i in known if i.cached is None)
        if unsure:
            sample = next(iter(known + guess), None)
            if sample is not None:
                fake = SettleItem(bp.book.id, sample.page.page, sample, [], [], [], "estimate")
                a, b, c = _estimate_call(ctx, SETTLER, settle_request(ctx, fake, with_pixels=False))
                tin, tout, cost = tin + a * unsure, tout + b * unsure, cost + c * unsure
        agent = ctx.defs.agents[SETTLER]
        steps.append(
            StepEstimate(
                book=bp.book.id,
                step="settle",
                agent=SETTLER,
                model=ctx.defs.tiers[agent.tier].model,
                batch=agent.batch,
                pages_to_run=len(to_settle) + unsure,
                pages_cached=sum(1 for s in settle_known if s.cached is not None),
                input_tokens=tin,
                output_tokens=tout,
                cost_usd=round(cost, 4),
                note=(
                    "upper bound: only pages where the passes disagree are re-read"
                    if unsure
                    else "pages where the passes disagree (C6)"
                ),
            )
        )

    upper = bool(w.unknown) or any(s.step == "settle" and "upper bound" in s.note for s in steps)
    base = None
    sp_done = all(i.cached is not None for i in w.second)
    ex_done = all(i.cached is not None for i in w.extract)
    if not w.unknown and sp_done and ex_done:
        settles, _ = settle_items(ctx, w.extract, w.second, cache)
        if all(s.cached is not None for s in settles):
            pages = apply_settling(ctx, w.extract, w.second, settles).pages
            base = compile_base(manifest, system, sorted(ctx.defs.dial_presets), pages)
    extract_out = sum(s.output_tokens for s in steps if s.step == "extract")
    extract_out += sum(
        estimate_text_tokens(json.dumps(i.cached), ctx.defs.game.estimate_chars_per_token)
        for i in w.extract
        if i.cached is not None
    )
    steps += _compile_estimates(ctx, cache, base, extract_out, system)
    upper = upper or any(s.step.startswith("module_") and "upper bound" in s.note for s in steps)

    created = datetime.now(UTC)
    fp = module_plan_fingerprint(ctx, manifest, w.books, system)
    plan = Plan(
        plan_id=f"{manifest_id}-{created:%Y%m%d-%H%M%S}-{fp[:4]}",
        manifest=manifest_id,
        created_at=created.isoformat(timespec="seconds"),
        backend=ctx.client.backend.name,
        fingerprint=fp,
        books={bp.book.id: len(bp.pages) for bp in w.books},
        skipped_pages=w.skipped,
        steps=steps,
        total_usd=round(sum(s.cost_usd for s in steps), 4),
        cap_usd=ctx.defs.game.ingest_cap_usd,
        upper_bound=upper,
    )
    path = out / "plans" / f"{plan.plan_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return plan


# --- run ---------------------------------------------------------------------------------------


async def _run_settles(
    ctx: CodexContext,
    guard: SpendGuard,
    cache: StepCache,
    items: list[SettleItem],
    session: str,
    failed: list[str],
    planned: int,
) -> None:
    todo = [s for s in items if s.cached is None]
    if not todo:
        return
    if len(todo) > planned:  # C16: never more Top calls than the approved plan listed
        raise CodexError(
            f"settling needs {len(todo)} page(s) but this plan listed {planned}. Nothing was spent on it and "
            "earlier steps are cached: run `codex estimate` again to see the cost."
        )
    guard.check(
        f"settle ({len(todo)} pages)", sum(_estimate_call(ctx, SETTLER, settle_request(ctx, s, False))[2] for s in todo)
    )
    log.info("settle: %d pages", len(todo))
    results = await ctx.client.call_many([settle_request(ctx, s, True) for s in todo], session=session)
    guard.add(results)
    for item, res in zip(todo, results, strict=True):
        if res.parsed is None:
            failed.append(f"settle {item.book_id} p.{item.page}: {res.error}")
            continue
        item.cached = res.parsed.model_dump()
        cache.put("settle", item.fingerprint, item.cached)


def apply_graph_corrections(
    out: Path, graph: ModuleGraph, system: SystemSchema, presets: set[str]
) -> tuple[ModuleGraph, list[str], list[str]]:
    try:
        fixes = corr.load(out / corr.FILE_NAME)
    except corr.CorrectionsError as e:
        return graph, [], [str(e)]
    if not fixes:
        return graph, [], []
    fixed, applied, errors = corr.apply(graph, fixes)
    if applied:
        errors += [f"after corrections: {e}" for e in check_module_graph(fixed, system, presets)]
    return fixed, applied, errors


def interpretation_flags(manifest: SourceManifest, graph: ModuleGraph | None, below: float) -> list[Flag]:
    """N11: low-confidence interpretations, for a human to check (labels only in review.md)."""
    if graph is None:
        return []
    book = next((b.id for b in manifest.books if b.role == "module"), "-")
    return [
        Flag(
            book=book,
            page=i.page or 0,
            record=i.id,
            kind="interpretation",
            message=f"low-confidence ruling ({i.confidence:.2f}): check it against the page",
        )
        for i in graph.interpretations
        if i.confidence < below
    ]


def graph_counts(graph: ModuleGraph | None) -> dict[str, int]:
    if graph is None:
        return {}
    return {
        "nodes": len(graph.nodes),
        "npcs": len(graph.npcs),
        "clues": len(graph.clues),
        "clues_added": sum(1 for c in graph.clues if c.added),
        "conclusions": len(graph.conclusions),
        "hazards": sum(len(n.hazards) for n in graph.nodes),
        "timers": sum(len(n.timers) for n in graph.nodes),
        "interpretations": len(graph.interpretations),
        "triggers": len(graph.triggers),
        "endings": len(graph.endings),
    }


async def run_module_plan(ctx: CodexContext, plan: Plan) -> ModuleRunReport:
    from candlelight.codex import module_review

    manifest = ctx.manifest(plan.manifest, "module")
    system = load_system(ctx, manifest)
    out = ctx.out_dir(plan.manifest)
    cache = StepCache(ctx.cache_dir(plan.manifest))
    w = _work(ctx, plan.manifest, cache)
    if module_plan_fingerprint(ctx, manifest, w.books, system) != plan.fingerprint:
        raise CodexError(
            "data, prompts, models, books, the compiled system or backend changed since this estimate; "
            f"run `codex estimate {plan.manifest}` again"
        )
    guard = SpendGuard(plan.cap_usd)
    session = f"codex:{plan.plan_id}"
    failed: list[str] = []

    await _run_items(ctx, guard, cache, "classify", CLASSIFIER, w.classify, session, failed)
    w.extract, _ = extract_items(ctx, w.classify, cache, False, MODULE_EXTRACTOR)
    w.second = second_pass_items(ctx, w.classify, cache)
    await _run_items(ctx, guard, cache, "extract", MODULE_EXTRACTOR, w.extract, session, failed)
    await _run_items(ctx, guard, cache, "second_pass", SECOND_PASS, w.second, session, failed)
    settles, _ = settle_items(ctx, w.extract, w.second, cache)
    if not failed:
        planned_settles = sum(s.pages_to_run for s in plan.steps if s.step == "settle")
        await _run_settles(ctx, guard, cache, settles, session, failed, planned_settles)
    st = apply_settling(ctx, w.extract, w.second, settles)
    out.mkdir(parents=True, exist_ok=True)
    (out / "page_summary.json").write_text(
        json.dumps(page_summary(w.books, w.classify, w.extract, w.skipped, False), indent=1), encoding="utf-8"
    )

    graph: ModuleGraph | None = None
    errors: list[str] = []
    repairs: list[str] = []
    downgraded: list[str] = []
    applied: list[str] = []
    presets = set(ctx.defs.dial_presets)
    if failed:
        errors = [
            f"compile skipped: {len(failed)} call(s) failed; run `codex estimate {plan.manifest}` again "
            "to retry them (finished pages stay cached)"
        ]
    elif not any(p.records for p in st.pages):  # don't pay four Top calls to compile nothing
        errors = [
            "compile skipped: no records were extracted; see page_summary.json for how each page was "
            "classified (nothing was spent on compile)"
        ]
    else:
        base = compile_base(manifest, system, sorted(presets), st.pages)
        planned = {s.step for s in plan.steps if s.step.startswith("module_") and s.pages_to_run}
        graph, errors, downgraded = await compile_module(
            ctx, guard, cache, manifest, plan.manifest, system, base, session, failed, repairs, planned
        )
        compiled = graph
        if graph is not None:
            graph, applied, corr_errors = apply_graph_corrections(out, graph, system, presets)
            errors += corr_errors
            # A failing graph never replaces the last good one.
            write_compiled(out, GRAPH_FILE, RAW_GRAPH, compiled, graph, not errors and not failed)
    flags = list(st.flags)
    flags += [Flag(book="-", page=0, record="graph", kind="downgrade", message=d) for d in downgraded]
    flags += interpretation_flags(manifest, graph, ctx.defs.game.codex_flag_below_confidence)
    thin = thin_conclusions(graph, ctx.defs.game.codex_clue_paths) if graph else []
    rows = [{"book": p.book_id, "page": p.page, "records": [r.model_dump() for r in p.records]} for p in st.pages]
    (out / "records.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "flags.json").write_text(json.dumps([f.model_dump() for f in flags], indent=1), encoding="utf-8")
    (out / "settled.json").write_text(json.dumps([f.model_dump() for f in st.settled], indent=1), encoding="utf-8")
    (out / "settle_notes.json").write_text(json.dumps([f.model_dump() for f in st.notes], indent=1), encoding="utf-8")
    report = ModuleRunReport(
        plan_id=plan.plan_id,
        manifest=plan.manifest,
        system=system.id,
        finished_at=datetime.now(UTC).isoformat(timespec="seconds"),
        backend=ctx.client.backend.name,
        spent_usd=round(guard.spent, 4),
        classified=sum(1 for i in w.classify if i.cached is not None),
        extracted=sum(1 for i in w.extract if i.cached is not None),
        second_pass=sum(1 for i in w.second if i.cached is not None),
        settled=len(st.settled),
        unsettled=st.unsettled,
        failed=failed,
        flags=len(flags),
        skipped_pages=w.skipped,
        graph_valid=graph is not None and not errors and not failed,
        graph_errors=errors,
        repairs=repairs,
        downgraded=downgraded,
        thin_conclusions=thin,
        corrections=applied,
        counts=graph_counts(graph),
    )
    (out / "run.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    shown = flags + read_flags(out / "play_flags.json")  # C13 findings from play
    (out / "review.md").write_text(module_review.render(manifest, graph, shown, report, st.pages), encoding="utf-8")
    return report


def reapply_module_corrections(ctx: CodexContext, manifest_id: str) -> ModuleRunReport:
    """``codex correct <module>``: re-apply ``corrections.json`` to the graph as compiled. Free."""
    from candlelight.codex import module_review

    manifest = ctx.manifest(manifest_id, "module")
    system = load_system(ctx, manifest)
    out = ctx.out_dir(manifest_id)
    raw, run_file = raw_source(out, RAW_GRAPH, GRAPH_FILE), out / "run.json"
    if not raw.is_file() or not run_file.is_file():
        raise CodexError(f"no compiled graph for '{manifest_id}' yet; run the Codex first")
    report = ModuleRunReport.model_validate_json(run_file.read_text(encoding="utf-8"))
    graph = ModuleGraph.model_validate_json(raw.read_text(encoding="utf-8"))
    presets = set(ctx.defs.dial_presets)
    fixed, applied, errors = apply_graph_corrections(out, graph, system, presets)
    all_errors = errors if applied else check_module_graph(fixed, system, presets) + errors
    write_compiled(out, GRAPH_FILE, RAW_GRAPH, graph, fixed, not all_errors)
    update = {
        "corrections": applied,
        "graph_errors": all_errors,
        "graph_valid": not all_errors and not report.failed,
        "counts": graph_counts(fixed),
    }
    report = report.model_copy(update=update)
    run_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    flags = read_flags(out / "flags.json") + read_flags(out / "play_flags.json")
    text = module_review.render(manifest, fixed, flags, report, load_pages(out))
    (out / "review.md").write_text(text, encoding="utf-8")
    return report


def promote_ruling(ctx: CodexContext, manifest_id: str, ruling_id: str) -> ModuleRunReport:
    """N11: ``codex promote-ruling <module> <id>``: a play ruling becomes a correction that adds it
    to the graph's interpretations (so it survives recompiles). Free."""
    from candlelight.harness.rulings import load_rulings, rulings_path

    out = ctx.out_dir(manifest_id)
    path = rulings_path(ctx.library, manifest_id)
    rulings = load_rulings(path)
    found = next((r for r in rulings if r.id == ruling_id), None)
    if found is None:
        known = ", ".join(r.id for r in rulings) or "none"
        raise CodexError(f"no play ruling '{ruling_id}' for {manifest_id} (known: {known})")
    fixes = corr.load(out / corr.FILE_NAME)
    target = f"interpretations.{found.id}"
    if not any(c.target == target for c in fixes):
        value = {"text": found.topic, "reading": found.text, "reason": "ruled in play", "confidence": 1.0}
        fixes.append(corr.Correction(target=target, op="replace", value=value, reason="promoted play ruling"))
        (out / corr.FILE_NAME).write_text(
            json.dumps([c.model_dump(exclude_none=True) for c in fixes], ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    report = reapply_module_corrections(ctx, manifest_id)
    if report.graph_valid:  # now loaded from the graph, not twice
        found.promoted = True
        path.write_text(json.dumps([r.model_dump() for r in rulings], indent=1), encoding="utf-8")
    return report


def read_flags(path: Path) -> list[Flag]:
    if not path.is_file():
        return []
    return [Flag.model_validate(f) for f in json.loads(path.read_text(encoding="utf-8"))]


def load_pages(out: Path) -> list[ModulePage]:
    path = out / "records.json"
    if not path.is_file():
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [ModulePage(p["book"], p["page"], [ModuleRecord.model_validate(r) for r in p["records"]]) for p in rows]


def full_review(ctx: CodexContext, manifest_id: str) -> Path:
    """``codex full-review <module>``: the whole compiled module, spoilers included (free)."""
    from candlelight.codex import module_review

    manifest = ctx.manifest(manifest_id, "module")
    out = ctx.out_dir(manifest_id)
    path = rejected(out / GRAPH_FILE)  # the latest compile, if it failed validation
    is_rejected = path.is_file()
    if not is_rejected:
        path = out / GRAPH_FILE
    if not path.is_file():
        raise CodexError(f"no compiled graph for '{manifest_id}' yet; run the Codex first")
    graph = ModuleGraph.model_validate_json(path.read_text(encoding="utf-8"))
    flags = read_flags(out / "flags.json") + read_flags(out / "play_flags.json")
    settled = read_flags(out / "settled.json")
    target = out / FULL_REVIEW
    notes = read_flags(out / "settle_notes.json")
    text = module_review.render_full(manifest, graph, flags, settled, notes)
    if is_rejected:
        text = text.replace("\n", "\n\n**This is the latest compile, which failed validation (see review.md).**\n", 1)
    target.write_text(text, encoding="utf-8")
    return target


def normalise(text: str) -> str:  # re-exported for the review's redaction
    return normalise_id(text)
