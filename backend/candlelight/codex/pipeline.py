"""The Codex pipeline for a system manifest (C1-C3, C5, C7, C8, C12, C14-C16).

``estimate`` works out what a run would do and cost, and saves it as a plan. ``run_plan``
executes an approved plan: split and index locally, then classify (Small, batch), extract
(Mid, batch), validate, and compile (Mid). Every model step is cached under a fingerprint
of its inputs, so reruns only pay for what changed (C15). Outputs go to
``library/compiled/<manifest>/`` (git-ignored, C12).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from candlelight.codex import corrections as corr
from candlelight.codex import review
from candlelight.codex.outputs import raw_source, write_compiled
from candlelight.codex.records import (
    IMAGE_TYPES,
    NO_EXTRACT_TYPES,
    OUTPUT_SCHEMAS,
    ExtractedRecord,
    Flag,
    PageClassification,
    PageExtraction,
    normalise_id,
    validate_record,
)
from candlelight.codex.rules_index import build_index
from candlelight.codex.split import PageText, file_hash, image_size, render_page_png, split_pdf
from candlelight.codex.wire import COMPILE_SECTIONS, CompileOutput, attach_table_items, section_of, wire_to_fields
from candlelight.data.loader import Definitions
from candlelight.data.models import Book, SourceManifest
from candlelight.data.system_schema import (
    SCHEMA_VERSION,
    Cite,
    ItemDef,
    KeyValue,
    NoteStep,
    ReferenceEntry,
    ReferenceTable,
    SourceBook,
    SystemSchema,
    Table,
    TableRow,
    check_system_schema,
)
from candlelight.llm.client import ModelClient, output_json_schema
from candlelight.llm.pricing import cost_usd, estimate_input_tokens, estimate_text_tokens
from candlelight.llm.types import ModelRequest, ModelResult, Part, Usage

log = logging.getLogger("candlelight.codex")

CLASSIFIER = "codex_page_classifier"
EXTRACTOR = "codex_record_extractor"
REPAIR_PROMPT = "codex/schema_compiler_repair.md"
COMPILE_AGENTS = {name: f"codex_compile_{name}" for name, _ in COMPILE_SECTIONS}
GUIDANCE = "codex_guidance"
GUIDANCE_ROLES = ("gm_guide",)
GUIDANCE_FILE = "guidance.md"
EXTRACT_ROLES = ("core_rules", "tables", "creation_sheet")
INDEX_ROLES = ("core_rules", "tables", "gm_guide", "creation_sheet")
# When two books hold the same table or item, keep the first by this role order.
TABLE_PRIORITY = ("core_rules", "tables", "creation_sheet")
ITEM_PRIORITY = ("tables", "core_rules", "creation_sheet")


class CodexError(Exception):
    """A run that cannot go ahead or had to stop; the message says what to do."""


# --- Narrator guidance (m2) ----------------------------------------------------------------


def guidance_request(ctx: CodexContext, books: list[BookPages]) -> tuple[ModelRequest, str] | None:
    """One request over every gm_guide page with readable text, and its cache fingerprint;
    None when the manifest has no GM guide."""
    guides = [bp for bp in books if bp.book.role in GUIDANCE_ROLES]
    if not guides or GUIDANCE not in ctx.defs.agents:
        return None
    blank = ctx.defs.game.codex_blank_page_chars
    chunks = []
    for bp in guides:
        chunks.append(f"# Book: {bp.book.title} ({bp.book.id})")
        chunks += [f"[p.{p.page}]\n{p.text.strip()}" for p in bp.pages if p.chars >= blank]
    fp = _digest({"agent": agent_fingerprint(ctx, GUIDANCE), "books": {bp.book.id: bp.file_hash for bp in guides}})
    return ModelRequest(GUIDANCE, (Part(text="\n\n".join(chunks)),), custom_id=f"gd-{fp[:20]}"), fp


def guidance_estimate(ctx: CodexContext, books: list[BookPages], cache: StepCache) -> StepEstimate | None:
    built = guidance_request(ctx, books)
    if built is None:
        return None
    req, fp = built
    agent = ctx.defs.agents[GUIDANCE]
    book_ids = "+".join(bp.book.id for bp in books if bp.book.role in GUIDANCE_ROLES)
    cached = cache.get("guidance", fp) is not None
    tin, tout, cost = (0, 0, 0.0) if cached else _estimate_call(ctx, GUIDANCE, req)
    return StepEstimate(
        book=book_ids,
        step="guidance",
        agent=GUIDANCE,
        model=ctx.defs.tiers[agent.tier].model,
        batch=agent.batch,
        pages_to_run=0 if cached else 1,
        pages_cached=1 if cached else 0,
        input_tokens=tin,
        output_tokens=tout,
        cost_usd=round(cost, 4),
        note="one call over the whole GM guide; Narrator guidance (paraphrased)",
    )


def render_guidance(data: dict, titles: list[str]) -> str:
    lines = [f"# GM guidance (paraphrased from {', '.join(titles)})", ""]
    for sec in data.get("sections", []):
        lines += [f"## {sec['title']}", ""] + [f"- {p}" for p in sec["points"]] + [""]
    return "\n".join(lines)


async def _guidance(
    ctx: CodexContext,
    guard: SpendGuard,
    cache: StepCache,
    books: list[BookPages],
    out: Path,
    session: str,
    failed: list[str],
) -> str:
    """Run (or reuse) the guidance step and write ``guidance.md``. Returns a status line."""
    built = guidance_request(ctx, books)
    if built is None:
        return ""
    req, fp = built
    data = cache.get("guidance", fp)
    if data is None:
        guard.check("guidance", _estimate_call(ctx, GUIDANCE, req)[2])
        (res,) = await ctx.client.call_many([req], session=session)
        guard.add([res])
        if res.parsed is None:
            failed.append(f"guidance: {res.error}")
            return "failed (retried on the next run)"
        data = res.parsed.model_dump()
        cache.put("guidance", fp, data)
    titles = [bp.book.title for bp in books if bp.book.role in GUIDANCE_ROLES]
    out.mkdir(parents=True, exist_ok=True)
    (out / GUIDANCE_FILE).write_text(render_guidance(data, titles), encoding="utf-8")
    n = sum(len(s["points"]) for s in data.get("sections", []))
    return f"{len(data.get('sections', []))} sections, {n} points in {GUIDANCE_FILE}"


# --- context and fingerprints ---------------------------------------------------------------


@dataclass
class CodexContext:
    defs: Definitions
    client: ModelClient
    library: Path
    root: Path
    sources_dir: Path | None = None  # overrides the manifest's sources_dir (tests, smoke)

    def manifest(self, manifest_id: str, kind: str | None = None) -> SourceManifest:
        if manifest_id not in self.defs.sources:
            known = ", ".join(sorted(self.defs.sources)) or "none"
            raise CodexError(f"unknown source manifest '{manifest_id}' (known: {known})")
        manifest = self.defs.sources[manifest_id]
        if kind is not None and manifest.kind != kind:
            raise CodexError(f"'{manifest_id}' is a {manifest.kind} manifest, not a {kind} manifest")
        return manifest

    def out_dir(self, manifest_id: str) -> Path:
        return self.library / "compiled" / manifest_id

    def cache_dir(self, manifest_id: str) -> Path:
        """C15 step cache. The fake backend gets its own folder, so a fake answer can never stand in
        for a paid one in a later live run (found 2026-12-01: a fake creation section was cached)."""
        name = "cache_fake" if self.client.backend.name == "fake" else "cache"
        return self.out_dir(manifest_id) / name

    def book_path(self, manifest: SourceManifest, book: Book) -> Path:
        base = self.sources_dir if self.sources_dir is not None else self.root / manifest.sources_dir
        return base / book.file


def _digest(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:24]


def agent_fingerprint(ctx: CodexContext, agent_id: str) -> dict:
    """What changes an agent's output: model, prompt text, output schema (as sent), max tokens and
    effort. Budgets, escalation, batching and estimates don't, so tuning them never re-runs pages."""
    agent = ctx.defs.agents[agent_id]
    prompt = ctx.defs.prompt_path(agent_id).read_bytes()
    schema = output_json_schema(OUTPUT_SCHEMAS[agent.output_schema])
    fp = {
        "model": ctx.defs.tiers[agent.tier].model,
        "prompt": hashlib.sha256(prompt).hexdigest()[:16],
        "output_schema": _digest(schema),
        "max_tokens": agent.output_budget_tokens,
        "effort": agent.effort,
    }
    # Optional settings join the key only when set: adding a key for every agent would change every
    # cached step's fingerprint and re-run (and re-pay for) the whole book.
    if agent.skills:
        fp["skills"] = [hashlib.sha256((ctx.defs.prompts_dir / k).read_bytes()).hexdigest()[:16] for k in agent.skills]
    if agent.task_prompt:
        fp["task_prompt"] = hashlib.sha256((ctx.defs.prompts_dir / agent.task_prompt).read_bytes()).hexdigest()[:16]
    return fp


class StepCache:
    def __init__(self, base: Path):
        self.base = base

    def path(self, step: str, fp: str) -> Path:
        return self.base / step / f"{fp}.json"

    def get(self, step: str, fp: str) -> dict | None:
        p = self.path(step, fp)
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    def put(self, step: str, fp: str, data: dict) -> None:
        p = self.path(step, fp)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


# --- pages and work items -------------------------------------------------------------------


@dataclass
class BookPages:
    book: Book
    path: Path
    file_hash: str
    pages: list[PageText]


@dataclass
class WorkItem:
    step: str  # "classify" | "extract"
    book: Book
    page: PageText
    pdf: Path
    fingerprint: str
    with_image: bool
    page_type: str | None = None
    cached: dict | None = None
    file_hash: str = ""

    @property
    def custom_id(self) -> str:
        return f"{self.step[:2]}-{self.fingerprint[:20]}"


def load_books(ctx: CodexContext, manifest_id: str, missing_ok: bool = False) -> list[BookPages]:
    """C1: split every used book (cached by file hash). Missing PDFs are an error unless ``missing_ok``."""
    manifest = ctx.manifest(manifest_id)
    out: list[BookPages] = []
    missing: list[str] = []
    split_dir = ctx.out_dir(manifest_id) / "pages"
    for book in manifest.books:
        if not book.use:
            continue
        path = ctx.book_path(manifest, book)
        if not path.is_file():
            missing.append(f"{book.file} ({book.role}) expected at {path}")
            continue
        fhash = file_hash(path)
        cache_file = split_dir / f"{book.id}.json"
        pages: list[PageText] | None = None
        if cache_file.is_file():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if data.get("file_hash") == fhash:
                pages = [PageText(**p) for p in data["pages"]]
        if pages is None:
            pages = split_pdf(path, book.id)
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps({"file_hash": fhash, "pages": [p.__dict__ for p in pages]}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
        out.append(BookPages(book, path, fhash, pages))
    if missing and not missing_ok:
        raise CodexError("missing source PDFs (put your own copies in library/sources/):\n  " + "\n  ".join(missing))
    return out


def classify_items(
    ctx: CodexContext, books: list[BookPages], cache: StepCache, roles: tuple[str, ...] = EXTRACT_ROLES
) -> tuple[list[WorkItem], list[str]]:
    """Pages to classify, and the pages skipped locally as blank or art-only (free)."""
    game = ctx.defs.game
    agent_fp = agent_fingerprint(ctx, CLASSIFIER)
    items: list[WorkItem] = []
    skipped: list[str] = []
    for bp in books:
        if bp.book.role not in roles:
            continue
        for page in bp.pages:
            if page.chars < game.codex_blank_page_chars:
                skipped.append(f"{bp.book.id} p.{page.page}")
                continue
            with_image = page.chars < game.codex_image_below_chars
            fp = _digest(
                {
                    "step": "classify",
                    **agent_fp,
                    "role": bp.book.role,
                    "title": bp.book.title,
                    "page": page.page,
                    "text": page.text_hash,
                    "image": bp.file_hash if with_image else "",
                    "edge": game.codex_image_max_edge_px if with_image else 0,
                }
            )
            items.append(
                WorkItem(
                    "classify",
                    bp.book,
                    page,
                    bp.path,
                    fp,
                    with_image,
                    cached=cache.get("classify", fp),
                    file_hash=bp.file_hash,
                )
            )
    return items, skipped


def should_extract(classification: PageClassification, book: Book, has_tables_book: bool) -> bool:
    # Equipment is extracted from whichever book has it (the Mothership Data Tables turned out to
    # hold no equipment lists); a table or item found in two books is flagged and one copy kept.
    if book.role == "module":
        # A module's map pages carry the room key, and a pamphlet page holds map, rooms and NPCs at once
        # (Ypsilon 14 is two sheets): every module page with text is read unless it is pure art.
        return classification.page_type != "art"
    return classification.needs_extraction and classification.page_type not in NO_EXTRACT_TYPES


def extract_items(
    ctx: CodexContext, classify: list[WorkItem], cache: StepCache, has_tables_book: bool, agent_id: str = EXTRACTOR
) -> tuple[list[WorkItem], list[WorkItem]]:
    """(known extract items, pages whose classification is not known yet)."""
    game = ctx.defs.game
    agent_fp = agent_fingerprint(ctx, agent_id)
    known: list[WorkItem] = []
    unknown: list[WorkItem] = []
    for ci in classify:
        if ci.cached is None:
            unknown.append(ci)
            continue
        cls = PageClassification.model_validate(ci.cached)
        if not should_extract(cls, ci.book, has_tables_book):
            continue
        with_image = cls.page_type in IMAGE_TYPES or ci.page.chars < game.codex_image_below_chars
        fp = _digest(
            {
                "step": "extract",
                **agent_fp,
                "role": ci.book.role,
                "title": ci.book.title,
                "book": ci.book.id,
                "page": ci.page.page,
                "text": ci.page.text_hash,
                "type": cls.page_type,
                "image": ci.file_hash if with_image else "",
                "edge": game.codex_image_max_edge_px if with_image else 0,
            }
        )
        known.append(
            WorkItem(
                "extract", ci.book, ci.page, ci.pdf, fp, with_image, cls.page_type, cached=cache.get("extract", fp)
            )
        )
    return known, unknown


def page_prompt(item: WorkItem) -> str:
    head = f"Book: {item.book.title} (book id: {item.book.id}, role: {item.book.role})\nPage {item.page.page}"
    if item.page_type:
        head += f"\nPage type: {item.page_type}"
    return f"{head}\n\n--- page text ---\n{item.page.text.strip()}"


def page_request(ctx: CodexContext, item: WorkItem, agent_id: str, with_pixels: bool) -> ModelRequest:
    """``with_pixels=False`` builds a request with the image's size only, for estimates."""
    edge = ctx.defs.game.codex_image_max_edge_px
    parts: list[Part] = []
    if item.with_image:
        if with_pixels:
            png, size = render_page_png(item.pdf, item.page.page, edge)
            parts.append(Part(image_png=png, image_size=size))
        else:
            parts.append(Part(image_size=image_size(item.page, edge)))
    parts.append(Part(text=page_prompt(item)))
    return ModelRequest(
        agent_id=agent_id,
        parts=tuple(parts),
        custom_id=item.custom_id,
        meta={"book": item.book.id, "page": item.page.page},
    )


# --- estimates and plans --------------------------------------------------------------------


class StepEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    book: str
    step: str
    agent: str
    model: str
    batch: bool
    pages_to_run: int
    pages_cached: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    note: str = ""


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    manifest: str
    created_at: str
    backend: str
    fingerprint: str
    books: dict[str, int]
    skipped_pages: list[str]
    steps: list[StepEstimate]
    total_usd: float
    cap_usd: float
    upper_bound: bool


def plan_fingerprint(ctx: CodexContext, manifest: SourceManifest, books: list[BookPages]) -> str:
    """Hash of every input a run depends on; ``run_plan`` refuses if it changed (C16)."""
    return _digest(
        {
            "manifest": manifest.model_dump(),
            "books": {bp.book.id: bp.file_hash for bp in books},
            "agents": {
                a: agent_fingerprint(ctx, a)
                for a in (CLASSIFIER, EXTRACTOR, *COMPILE_AGENTS.values(), GUIDANCE)
                if a in ctx.defs.agents
            },
            "tiers": {t: tier.model_dump() for t, tier in ctx.defs.tiers.items()},
            "game": ctx.defs.game.model_dump(),
            "schema_version": SCHEMA_VERSION,
            "backend": ctx.client.backend.name,
        }
    )


def _estimate_call(ctx: CodexContext, agent_id: str, request: ModelRequest) -> tuple[int, int, float]:
    agent = ctx.defs.agents[agent_id]
    tier = ctx.defs.tiers[agent.tier]
    system = ctx.client.system_text(agent_id, request.system_extra)
    tokens_in = estimate_input_tokens(system, request.parts, ctx.defs.game.estimate_chars_per_token)
    tokens_out = agent.estimate_output_tokens
    return tokens_in, tokens_out, cost_usd(Usage(tokens_in, tokens_out), tier, agent.batch)


def _step_estimate(
    ctx: CodexContext, book: str, step: str, agent_id: str, items: list[WorkItem], note: str = ""
) -> StepEstimate:
    agent = ctx.defs.agents[agent_id]
    tin = tout = 0
    cost = 0.0
    to_run = [i for i in items if i.cached is None]
    for item in to_run:
        a, b, c = _estimate_call(ctx, agent_id, page_request(ctx, item, agent_id, with_pixels=False))
        tin, tout, cost = tin + a, tout + b, cost + c
    return StepEstimate(
        book=book,
        step=step,
        agent=agent_id,
        model=ctx.defs.tiers[agent.tier].model,
        batch=agent.batch,
        pages_to_run=len(to_run),
        pages_cached=len(items) - len(to_run),
        input_tokens=tin,
        output_tokens=tout,
        cost_usd=round(cost, 4),
        note=note,
    )


def section_fingerprint(
    ctx: CodexContext, manifest: SourceManifest, records_dig: str, section: str, earlier: dict[str, dict]
) -> str:
    """Legacy key (first Mothership runs): all records and the full text of earlier sections."""
    repair = hashlib.sha256((ctx.defs.prompts_dir / REPAIR_PROMPT).read_bytes()).hexdigest()[:16]
    return _digest(
        {
            "step": f"compile_{section}",
            **agent_fingerprint(ctx, COMPILE_AGENTS[section]),
            "manifest": manifest.model_dump(),
            "records": records_dig,
            "system_schema_version": SCHEMA_VERSION,
            "repair_prompt": repair,
            "earlier": _digest(earlier),
        }
    )


def _section_ids(earlier: dict[str, dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for section in earlier.values():
        for key, value in section.items():
            if isinstance(value, list):
                out[key] = sorted(str(x.get("id") or x.get("intent")) for x in value if isinstance(x, dict))
            else:
                out[key] = [str(value)]
    return out


def compile_records_digest(pages: list[PageRecords]) -> str:
    """v2 key input: every record except items."""
    return _digest([[p.book.id, p.page, [r.model_dump() for r in p.records if r.kind != "item"]] for p in pages])


# Record kinds code attaches to the schema itself; the compiler only sees their IDs.
DATA_KINDS = frozenset({"item", "table", "reference_table"})


def rules_records_digest(pages: list[PageRecords]) -> str:
    """Key input: the rule records the compiler works from. Items, tables and reference tables are
    attached by code, so new equipment or tables do not re-run compile; pages holding only those
    leave the key unchanged."""
    rows = []
    for p in pages:
        recs = [r.model_dump() for r in p.records if r.kind not in DATA_KINDS]
        if recs:
            rows.append([p.book.id, p.page, recs])
    return _digest(rows)


def section_keys(
    ctx: CodexContext, manifest: SourceManifest, pages: list[PageRecords], section: str, earlier: dict[str, dict]
) -> tuple[str, ...]:
    """(key, older keys...). A section depends on the rule records, its agent, and the IDs (not the
    full text) of earlier sections, so repairing a value in an earlier section does not re-run the
    later ones. Older key formats are still looked up so existing caches stay valid."""
    repair = hashlib.sha256((ctx.defs.prompts_dir / REPAIR_PROMPT).read_bytes()).hexdigest()[:16]
    common = {
        "step": f"compile_{section}",
        **agent_fingerprint(ctx, COMPILE_AGENTS[section]),
        "manifest": manifest.model_dump(),
        "system_schema_version": SCHEMA_VERSION,
        "repair_prompt": repair,
        "earlier_ids": _section_ids(earlier),
    }
    v3 = _digest({**common, "v": 3, "records": rules_records_digest(pages)})
    v2 = _digest({**common, "v": 2, "records": compile_records_digest(pages)})
    return v3, v2, section_fingerprint(ctx, manifest, records_digest(pages), section, earlier)


def get_section(cache: StepCache, step: str, keys: tuple[str, ...]) -> dict | None:
    """Look up a compile section by its key, falling back to older keys (and migrating the hit)."""
    for i, key in enumerate(keys):
        found = cache.get(step, key)
        if found is not None:
            if i:
                cache.put(step, keys[0], found)
            return found
    return None


def migrate_compile_keys(
    ctx: CodexContext, cache: StepCache, manifest: SourceManifest, pages: list[PageRecords]
) -> None:
    """Copy cached sections found under older keys to the current key, using the records already
    extracted. Run before new pages are extracted, so a run that only adds equipment or tables
    still finds its compile output."""
    earlier: dict[str, dict] = {}
    for name, _ in COMPILE_SECTIONS:
        found = get_section(cache, f"compile_{name}", section_keys(ctx, manifest, pages, name, earlier))
        if found is None:
            return
        earlier[name] = found


def section_request(
    ctx: CodexContext,
    section: str,
    fp: str,
    base: str,
    earlier: dict[str, dict],
    repair: tuple[list[str], str] | None,
    attempt: int,
) -> ModelRequest:
    """Records go in the cached system prefix (shared by all three sections); the section's task
    prompt, earlier sections and any repair request follow in the user content (H10)."""
    parts: list[Part] = []
    if earlier:
        merged = {k: v for out in earlier.values() for k, v in out.items()}
        parts.append(
            Part(
                text="Sections already written (reference their IDs; do not repeat them):\n"
                + json.dumps(merged, ensure_ascii=False, separators=(",", ":"))
            )
        )
    if repair is not None:
        template = (ctx.defs.prompts_dir / REPAIR_PROMPT).read_text(encoding="utf-8")
        errors, previous = repair
        parts.append(
            Part(text=template.replace("{{errors}}", "- " + "\n- ".join(errors)).replace("{{previous}}", previous))
        )
    return ModelRequest(
        agent_id=COMPILE_AGENTS[section],
        parts=tuple(parts),
        system_extra=base,
        custom_id=f"c{section[:2]}-{fp[:16]}-{attempt}",
    )


@dataclass
class CompileInputs:
    """What the compiler would see, known once every page is classified (estimates use it)."""

    base: str
    pages: list[PageRecords]
    asm: Assembled
    sources: list[SourceBook]
    manifest_id: str


def compile_estimates(
    ctx: CodexContext, cache: StepCache, manifest: SourceManifest, known: CompileInputs | None, extract_out_tokens: int
) -> list[StepEstimate]:
    """One estimate per compile section. With ``known`` inputs, cached sections are recognised, and
    when all are cached the merged schema is validated too: sections that would need a repair are
    planned (with their cost), so a run never needs a call its plan left out."""
    cpt = ctx.defs.game.estimate_chars_per_token
    base = known.base if known else "x" * int(extract_out_tokens * cpt)
    earlier: dict[str, dict] = {}
    missed = known is None
    out = []
    written: list[str] = []
    for name, section_model in COMPILE_SECTIONS:
        agent_id = COMPILE_AGENTS[name]
        agent = ctx.defs.agents[agent_id]
        written_before, written = list(written), [*written, name]
        model = ctx.defs.tiers[agent.tier].model
        cached = None
        if not missed:
            cached = get_section(cache, f"compile_{name}", section_keys(ctx, manifest, known.pages, name, earlier))
            if cached is not None:
                try:
                    section_model.model_validate(cached)
                except ValidationError:
                    cached = None
        if cached is not None:
            earlier[name] = cached
            out.append(
                StepEstimate(
                    book="(all)",
                    step=f"compile_{name}",
                    agent=agent_id,
                    model=model,
                    batch=False,
                    pages_to_run=0,
                    pages_cached=1,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                )
            )
            continue
        missed = True
        # Earlier sections are sent along: size them by what was cached or their typical output.
        earlier_tokens = sum(
            ctx.defs.agents[COMPILE_AGENTS[n]].estimate_output_tokens for n in written_before if n not in earlier
        )
        earlier_tokens += estimate_text_tokens(json.dumps(earlier), cpt) if earlier else 0
        filler = (Part(text="x" * int(earlier_tokens * cpt)),) if earlier_tokens else ()
        req = ModelRequest(agent_id=agent_id, parts=filler, system_extra=base, custom_id="estimate")
        tin, tout, cost = _estimate_call(ctx, agent_id, req)
        out.append(
            StepEstimate(
                book="(all)",
                step=f"compile_{name}",
                agent=agent_id,
                model=model,
                batch=agent.batch,
                pages_to_run=1,
                pages_cached=0,
                input_tokens=tin,
                output_tokens=tout,
                cost_usd=round(cost, 4),
            )
        )
    repairs = ctx.defs.game.codex_compile_repairs
    if known is not None and not missed:  # everything cached: would the merged schema need a repair?
        merged = {k: v for section in earlier.values() for k, v in section.items()}
        schema, errors = _build_schema(
            merged, known.manifest_id, manifest, known.sources, known.asm, set(ctx.defs.dial_presets), []
        )
        if errors and repairs:
            needs = {section_of(e) for e in errors}
            for est, (name, _) in zip(out, COMPILE_SECTIONS, strict=True):
                if name not in needs:
                    continue
                previous = json.dumps(earlier[name])
                req = ModelRequest(
                    agent_id=est.agent,
                    parts=(Part(text="x" * (len(previous) * 2)),),
                    system_extra=known.base,
                    custom_id="estimate",
                )
                tin, tout, cost = _estimate_call(ctx, est.agent, req)
                est.pages_to_run, est.pages_cached = 1, 0
                est.input_tokens, est.output_tokens, est.cost_usd = tin, tout, round(cost, 4)
                est.note = f"repair: the cached output fails validation ({len(errors)} errors)"
            return out
    if repairs and any(e.pages_to_run for e in out):
        out[-1].note = (
            f"up to {repairs} repair pass(es) more if validation fails (only the sections with errors); "
            "counted against the cap"
        )
    return out


def estimate(ctx: CodexContext, manifest_id: str) -> Plan:
    """C16: what a run would call and cost. Saved as a plan for ``run_plan``."""
    manifest = ctx.manifest(manifest_id)
    if manifest.kind == "module":
        from candlelight.codex.module import estimate_module

        return estimate_module(ctx, manifest_id)
    books = load_books(ctx, manifest_id)
    out = ctx.out_dir(manifest_id)
    cache = StepCache(ctx.cache_dir(manifest_id))
    has_tables = any(bp.book.role == "tables" for bp in books)

    classify, skipped = classify_items(ctx, books, cache)
    extract_known, unknown = extract_items(ctx, classify, cache, has_tables)
    steps: list[StepEstimate] = []
    for bp in books:
        if bp.book.role not in EXTRACT_ROLES:
            steps.append(
                StepEstimate(
                    book=bp.book.id,
                    step="index",
                    agent="-",
                    model="-",
                    batch=False,
                    pages_to_run=len(bp.pages),
                    pages_cached=0,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                    note="rules index only, no API calls",
                )
            )
            continue
        steps.append(
            _step_estimate(ctx, bp.book.id, "classify", CLASSIFIER, [i for i in classify if i.book.id == bp.book.id])
        )
        known = [i for i in extract_known if i.book.id == bp.book.id]
        # Pages not classified yet: assume every one is extracted with its image (upper bound).
        guess = [
            WorkItem("extract", i.book, i.page, i.pdf, "unknown-" + i.fingerprint, True, "rules")
            for i in unknown
            if i.book.id == bp.book.id
        ]
        note = f"upper bound: {len(guess)} pages not classified yet, all assumed extracted with images" if guess else ""
        steps.append(_step_estimate(ctx, bp.book.id, "extract", EXTRACTOR, known + guess, note))

    upper_bound = bool(unknown)
    known = None
    pending = [i for i in extract_known if i.cached is None]
    if not unknown:
        pages = collect_records(extract_known)[0]
        migrate_compile_keys(ctx, cache, manifest, pages)
        sources = [SourceBook(id=bp.book.id, title=bp.book.title, role=bp.book.role) for bp in books]
        asm = assemble(pages, sources, ctx.defs.game.codex_flag_below_confidence)
        known = CompileInputs(compile_prompt(manifest, sources, asm), pages, asm, sources, manifest_id)
    extract_out = sum(s.output_tokens for s in steps if s.step == "extract")
    extract_out += sum(
        estimate_text_tokens(json.dumps(i.cached), ctx.defs.game.estimate_chars_per_token)
        for i in extract_known
        if i.cached is not None
    )
    compile_steps = compile_estimates(ctx, cache, manifest, known, extract_out)
    if pending and compile_steps and all(c.pages_to_run == 0 for c in compile_steps):
        compile_steps[-1].note = (
            f"cached unless the {len(pending)} new page(s) add rules the compiler reads; "
            "if they do, the run stops before compile and asks you to estimate again"
        )
    steps.extend(compile_steps)
    guide_step = guidance_estimate(ctx, books, cache)
    if guide_step is not None:
        steps.append(guide_step)

    created = datetime.now(UTC)
    fp = plan_fingerprint(ctx, manifest, books)
    plan = Plan(
        plan_id=f"{manifest_id}-{created:%Y%m%d-%H%M%S}-{fp[:4]}",
        manifest=manifest_id,
        created_at=created.isoformat(timespec="seconds"),
        backend=ctx.client.backend.name,
        fingerprint=fp,
        books={bp.book.id: len(bp.pages) for bp in books},
        skipped_pages=skipped,
        steps=steps,
        total_usd=round(sum(s.cost_usd for s in steps), 4),
        cap_usd=ctx.defs.game.ingest_cap_usd,
        upper_bound=upper_bound,
    )
    plan_path = out / "plans" / f"{plan.plan_id}.json"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    return plan


def load_plan(ctx: CodexContext, plan_id: str) -> Plan:
    manifest_id = plan_id.rsplit("-", 3)[0]
    path = ctx.out_dir(manifest_id) / "plans" / f"{plan_id}.json"
    if not re.match(r"^[a-z0-9_]+-\d{8}-\d{6}-[0-9a-f]{4}$", plan_id) or not path.is_file():
        raise CodexError(f"no plan '{plan_id}'; run `codex estimate <manifest>` first")
    return Plan.model_validate_json(path.read_text(encoding="utf-8"))


# --- records, tables and items ---------------------------------------------------------------


@dataclass
class PageRecords:
    book: Book
    page: int
    records: list[ExtractedRecord]


def collect_records(extract: list[WorkItem]) -> tuple[list[PageRecords], list[Flag]]:
    out: list[PageRecords] = []
    flags: list[Flag] = []
    for item in sorted(extract, key=lambda i: (i.book.id, i.page.page)):
        if item.cached is None:
            continue
        recs = PageExtraction.model_validate(item.cached).records
        out.append(PageRecords(item.book, item.page.page, recs))
    return out, flags


def records_digest(pages: list[PageRecords]) -> str:
    return _digest([[p.book.id, p.page, [r.model_dump() for r in p.records]] for p in pages])


_COST_RE = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*([km])?\s*(?:cr|credits?)?(?![a-z])\s*(.*)$", re.IGNORECASE)
_COST_SCALE = {"": 1, "k": 1_000, "m": 1_000_000}


def parse_cost(text: str) -> tuple[int | None, bool]:
    """(credits, exact). ``24kcr`` -> 24000, ``1.5kcr`` -> 1500, ``100k credits`` -> 100000.
    Trailing words (``500kcr each``) keep the number but mark it inexact, so the text is kept too.
    Anything else (dice, ranges) is not a number: (None, False)."""
    m = _COST_RE.match(text or "")
    if not m or re.match(r"^(?:[-\u2013\u2014]|to\b|or\b)\s*\d", m.group(3), re.IGNORECASE):
        return None, False  # no number, or a range / alternatives ("2-5kcr", "2 or 3kcr")
    value = float(m.group(1).replace(",", "")) * _COST_SCALE[(m.group(2) or "").lower()]
    return round(value), not m.group(3)


def _priority(role: str, order: tuple[str, ...]) -> int:
    return order.index(role) if role in order else len(order)


@dataclass
class Assembled:
    tables: list[Table] = field(default_factory=list)
    reference_tables: list[ReferenceTable] = field(default_factory=list)
    items: list[ItemDef] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    other: list[tuple[PageRecords, ExtractedRecord]] = field(default_factory=list)


def assemble(pages: list[PageRecords], sources: list[SourceBook], min_confidence: float) -> Assembled:
    """C5 per-record validation, then tables and items built by code from extracted records."""
    out = Assembled()
    tables: dict[str, list[tuple[PageRecords, ExtractedRecord]]] = {}
    items: dict[str, list[tuple[PageRecords, ExtractedRecord]]] = {}
    refs: dict[str, list[tuple[PageRecords, ExtractedRecord]]] = {}
    for pr in pages:
        for rec in pr.records:
            out.flags.extend(validate_record(rec, pr.book.id, pr.page, min_confidence))
            rec_id = normalise_id(rec.id)
            if rec.kind == "table":
                tables.setdefault(rec_id, []).append((pr, rec))
            elif rec.kind == "item":
                items.setdefault(rec_id, []).append((pr, rec))
            elif rec.kind == "reference_table":
                refs.setdefault(rec_id, []).append((pr, rec))
            else:
                out.other.append((pr, rec))

    def keep_first_book(entries, order):
        entries = sorted(entries, key=lambda e: (_priority(e[0].book.role, order), e[0].book.id, e[0].page))
        book = entries[0][0].book.id
        for pr, rec in entries:
            if pr.book.id != book:
                out.flags.append(
                    Flag(
                        book=pr.book.id,
                        page=pr.page,
                        record=rec.id,
                        kind=rec.kind,
                        message=f"also in {book}; kept the {book} version",
                    )
                )
        return [e for e in entries if e[0].book.id == book]

    for table_id, entries in sorted(tables.items()):
        entries = keep_first_book(entries, TABLE_PRIORITY)
        first_pr, first = entries[0]
        if not first.dice:
            out.flags.append(
                Flag(
                    book=first_pr.book.id,
                    page=first_pr.page,
                    record=table_id,
                    kind="table",
                    message="table has no dice; not attached",
                )
            )
            continue
        rows: dict[tuple[int, int], str] = {}
        for _, rec in entries:  # a table continued over pages shares its id
            for row in rec.rows:
                rows.setdefault((row.low, row.high), row.result)
        table = Table(
            id=table_id,
            name=first.name,
            dice=first.dice,
            zero_based=first.zero_based,
            rows=[TableRow(low=lo, high=hi, result=res) for (lo, hi), res in sorted(rows.items())],
            source=Cite(book=first_pr.book.id, page=first_pr.page),
        )
        probe = SystemSchema(
            schema_version=SCHEMA_VERSION,
            id="probe",
            name="probe",
            sources=sources,
            stats=[],
            resolutions=[],
            tables=[table],
        )
        problems = check_system_schema(probe)
        if problems:
            for p in problems:
                out.flags.append(
                    Flag(
                        book=first_pr.book.id,
                        page=first_pr.page,
                        record=table_id,
                        kind="table",
                        message=f"not attached: {p.split(': ', 1)[-1]}",
                    )
                )
            continue
        out.tables.append(table)

    for ref_id, entries in sorted(refs.items()):
        entries = keep_first_book(entries, TABLE_PRIORITY)
        first_pr, first = entries[0]
        merged: dict[str, tuple[str, dict[str, str]]] = {}
        for _, rec in entries:  # a look-up table continued over pages shares its id
            for e in rec.entries:
                name_id = normalise_id(e.name)
                fields = merged.setdefault(name_id, (e.name, {}))[1]
                for f in e.fields:
                    fields.setdefault(f.key, f.value)
        if not merged:
            out.flags.append(
                Flag(
                    book=first_pr.book.id,
                    page=first_pr.page,
                    record=ref_id,
                    kind="reference_table",
                    message="reference table has no entries; not attached",
                )
            )
            continue
        out.reference_tables.append(
            ReferenceTable(
                id=ref_id,
                name=first.name,
                source=Cite(book=first_pr.book.id, page=first_pr.page),
                entries=[
                    ReferenceEntry(id=eid, name=name, fields=[KeyValue(key=k, value=v) for k, v in fields.items()])
                    for eid, (name, fields) in merged.items()
                ],
            )
        )

    for item_id, entries in sorted(items.items()):
        entries = keep_first_book(entries, ITEM_PRIORITY)
        pr, rec = entries[0]
        fields = {f.key: f.value for _, r in entries for f in r.fields}
        cost_text = fields.pop("cost", "").strip()
        cost, exact = parse_cost(cost_text)
        if cost_text and cost is None:
            out.flags.append(
                Flag(
                    book=pr.book.id,
                    page=pr.page,
                    record=item_id,
                    kind="item",
                    message=f"cost '{cost_text}' is not a number; kept as cost_text",
                )
            )
        category = fields.pop("category", "")
        out.items.append(
            ItemDef(
                id=item_id,
                name=rec.name,
                category=category,
                cost=cost,
                fields=[KeyValue(key=k, value=v) for k, v in fields.items()]
                + ([KeyValue(key="cost_text", value=cost_text)] if cost_text and not exact else []),
                description=rec.summary,
                source=Cite(book=pr.book.id, page=pr.page),
            )
        )
    return out


def compile_prompt(manifest: SourceManifest, sources: list[SourceBook], asm: Assembled) -> str:
    lines = ["Books:"]
    lines += [f"- {s.id}: {s.title} ({s.role})" for s in sources]
    lines.append("\nAttached tables (reference by id; rows are attached by code):")
    lines += [
        f'- {t.id}: "{t.name}" {t.dice}{" zero-based" if t.zero_based else ""}, '
        + f"{t.source.book if t.source else '?'} p.{t.source.page if t.source else '?'}; rows: "
        # Row results let the creation section put each loadout row's gear in table_items (V9).
        + " | ".join(f"{r.low}-{r.high}: {r.result[:160]}" for r in t.rows)
        for t in asm.tables
    ]
    if not asm.tables:
        lines.append("- (none)")
    lines.append("\nAttached reference tables (look-up tables; reference by id in notes; entries attached by code):")
    lines += [f'- {r.id}: "{r.name}", entries: {", ".join(e.name for e in r.entries)}' for r in asm.reference_tables]
    if not asm.reference_tables:
        lines.append("- (none)")
    lines.append("\nAttached items (reference by id for starting gear; stats attached by code):")
    lines += [f'- {i.id}: "{i.name}"' for i in asm.items] or ["- (none)"]
    lines.append("\nRecords (one JSON object per line):")
    for pr, rec in asm.other:
        lines.append(
            json.dumps(
                {
                    "book": pr.book.id,
                    "page": pr.page,
                    "kind": rec.kind,
                    "id": rec.id,
                    "name": rec.name,
                    "summary": rec.summary,
                    "fields": {f.key: f.value for f in rec.fields},
                    "dice": rec.dice,
                    "zero_based": rec.zero_based,
                    "confidence": rec.confidence,
                },
                ensure_ascii=False,
            )
        )
    return "\n".join(lines)


def page_summary(
    books: list[BookPages], classify: list[WorkItem], extract: list[WorkItem], skipped: list[str], has_tables_book: bool
) -> list[dict]:
    """Per page: how it was classified, whether it was extracted (and why not), and the records
    found (kinds and IDs only, no book text). Read with the `codex-pages` debug command."""
    cls = {(i.book.id, i.page.page): i.cached for i in classify}
    ext = {(i.book.id, i.page.page): i.cached for i in extract}
    rows = []
    for bp in books:
        for page in bp.pages:
            key = (bp.book.id, page.page)
            row: dict[str, Any] = {"book": bp.book.id, "page": page.page}
            if bp.book.role not in EXTRACT_ROLES:
                row["status"] = "index only"
            elif f"{bp.book.id} p.{page.page}" in skipped:
                row["status"] = "skipped (blank or art)"
            elif cls.get(key) is None:
                row["status"] = "not classified (failed call)"
            else:
                c = cls[key]
                row["type"] = c["page_type"]
                if key not in ext:
                    reason = (
                        "not needed"
                        if not c["needs_extraction"] or c["page_type"] in NO_EXTRACT_TYPES
                        else ("not extracted")
                    )
                    row["status"] = f"not extracted ({reason})"
                elif ext[key] is None:
                    row["status"] = "extract failed"
                else:
                    records = ext[key]["records"]
                    row["status"] = f"extracted: {len(records)} records"
                    row["records"] = [f"{r['kind']}:{r['id']}" for r in records]
            rows.append(row)
    return rows


# --- running a plan --------------------------------------------------------------------------


class SpendGuard:
    """Stops a run before a step would push spend past the ingest cap (C16)."""

    def __init__(self, cap: float):
        self.cap = cap
        self.spent = 0.0

    def check(self, label: str, estimate_usd: float) -> None:
        if self.spent + estimate_usd > self.cap:
            raise CodexError(
                f"stopped before {label}: estimated US${estimate_usd:.2f} on top of US${self.spent:.2f} spent "
                f"would pass ingest_cap_usd US${self.cap:.2f}. Finished steps are cached; raise the cap in "
                "data/game.json or mods/game.json, then estimate again."
            )

    def add(self, results: list[ModelResult]) -> None:
        self.spent += sum(r.cost_usd for r in results)


class RunReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    manifest: str
    finished_at: str
    backend: str
    spent_usd: float
    classified: int
    extracted: int
    failed: list[str]
    flags: int
    tables: int
    reference_tables: int = 0
    items: int
    index_chunks: int
    skipped_pages: list[str]
    schema_valid: bool
    schema_errors: list[str]
    repairs: list[str] = []
    compile_kept: bool = False
    uncompiled_rules: list[str] = []
    corrections: list[str] = []
    guidance: str = ""


async def _run_items(
    ctx: CodexContext,
    guard: SpendGuard,
    cache: StepCache,
    step: str,
    agent_id: str,
    items: list[WorkItem],
    session: str,
    failed: list[str],
) -> None:
    todo = [i for i in items if i.cached is None]
    if not todo:
        return
    est = sum(_estimate_call(ctx, agent_id, page_request(ctx, i, agent_id, with_pixels=False))[2] for i in todo)
    guard.check(f"{step} ({len(todo)} pages)", est)
    log.info("%s: %d pages (%d cached)", step, len(todo), len(items) - len(todo))
    requests = [page_request(ctx, i, agent_id, with_pixels=True) for i in todo]
    results = await ctx.client.call_many(requests, session=session)
    guard.add(results)
    for item, res in zip(todo, results, strict=True):
        if res.parsed is None:
            failed.append(f"{step} {item.book.id} p.{item.page.page}: {res.error}")
            continue
        data = res.parsed.model_dump()
        cache.put(step, item.fingerprint, data)
        item.cached = data


def _pydantic_lines(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(x) for x in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()]


_STEP_ERROR = re.compile(
    r"^(?:(?P<kind>mechanics|conditions)\.(?P<id>[a-z0-9_]+)"
    r"|creation\.(?P<cid>[a-z0-9_]+)\.options\.(?P<opt>[a-z0-9_]+))\.steps\[(?P<i>\d+)\](?P<rest>.*)$"
)


def _downgrade_steps(schema: SystemSchema, errors: list[str], notes: list[Flag]) -> list[str]:
    """Turn rule steps the validator rejects into GM notes (flagged for review) instead of failing
    the whole schema; returns the errors that remain. The note keeps what the step said."""
    remaining = []
    seen: set[tuple] = set()
    for error in errors:
        m = _STEP_ERROR.match(error)
        if not m:
            remaining.append(error)
            continue
        if m["kind"]:
            owner = next(x for x in getattr(schema, m["kind"]) if x.id == m["id"])
            step_list, source, record, kind = owner.steps, owner.source, owner.id, m["kind"][:-1]
        else:
            creation = next(x for x in schema.creation if x.id == m["cid"])
            owner = next(o for o in creation.options if o.id == m["opt"])
            step_list, source, record, kind = owner.effects, creation.source, f"{creation.id}.{owner.id}", "creation"
        index = int(m["i"])
        if (record, index) in seen or index >= len(step_list):
            remaining.append(error)
            continue
        seen.add((record, index))
        step = step_list[index]
        if step.op == "note":
            remaining.append(error)
            continue
        problem = m["rest"].lstrip(".: ")
        detail = ", ".join(f"{k}={v}" for k, v in step.model_dump(exclude_none=True).items() if k != "op")
        step_list[index] = NoteStep(
            op="note", text=f"GM rules this {step.op} step ({detail}); the compiled version was invalid: {problem}"
        )
        notes.append(
            Flag(
                book=source.book if source else "?",
                page=source.page if source else 0,
                record=record,
                kind=kind,
                message=f"step {index} ({step.op}) was invalid ({problem}); kept as a GM note",
            )
        )
    return remaining


def _build_schema(
    compiled: dict,
    manifest_id: str,
    manifest: SourceManifest,
    sources: list[SourceBook],
    asm: Assembled,
    presets: set[str],
    notes: list[Flag] | None = None,
) -> tuple[SystemSchema | None, list[str]]:
    try:
        out = CompileOutput.model_validate(compiled)
        fields = wire_to_fields(out)
        tables, item_errors = attach_table_items(asm.tables, [t.model_dump() for t in out.table_items])
        schema = SystemSchema(
            schema_version=SCHEMA_VERSION,
            id=manifest_id,
            name=manifest.name,
            sources=sources,
            tables=tables,
            reference_tables=asm.reference_tables,
            items=asm.items,
            **fields,
        )
    except ValidationError as e:
        return None, _pydantic_lines(e)
    errors = item_errors + check_system_schema(schema, presets)
    if notes is not None:
        errors = _downgrade_until_stable(schema, errors, presets, notes)
    return schema, errors


def _downgrade_until_stable(schema: SystemSchema, errors: list[str], presets: set[str], notes: list[Flag]) -> list[str]:
    """Downgrade, re-check, repeat: a downgraded step that stored a result can break later
    references, which are then downgraded too (bounded)."""
    for _ in range(10):
        if not errors:
            break
        downgraded: list[Flag] = []
        remaining = _downgrade_steps(schema, errors, downgraded)
        if not downgraded:
            return remaining
        notes.extend(downgraded)
        errors = check_system_schema(schema, presets)
    return errors


async def _compile(
    ctx: CodexContext,
    guard: SpendGuard,
    cache: StepCache,
    manifest: SourceManifest,
    manifest_id: str,
    sources: list[SourceBook],
    asm: Assembled,
    pages: list[PageRecords],
    session: str,
    failed: list[str],
    repairs: list[str],
    planned: set[str] | None = None,
) -> tuple[SystemSchema | None, list[str]]:
    """Compile in sections (core, mechanics, creation), each cached on its own. If the merged
    schema fails validation, the sections that own the errors are sent back with them, up to
    ``codex_compile_repairs`` passes."""
    presets = set(ctx.defs.dial_presets)
    base = compile_prompt(manifest, sources, asm)
    outputs: dict[str, dict] = {}
    pending: dict[str, tuple[list[str], str]] = {}
    passes_left = ctx.defs.game.codex_compile_repairs
    attempt = 0
    while True:
        restart = False
        for name, model in COMPILE_SECTIONS:
            names = [n for n, _ in COMPILE_SECTIONS]
            earlier = {n: outputs[n] for n in names[: names.index(name)]}
            keys = section_keys(ctx, manifest, pages, name, earlier)
            fp = keys[0]
            step = f"compile_{name}"
            if name not in pending:
                cached = get_section(cache, step, keys)
                if cached is not None:
                    try:
                        model.model_validate(cached)
                        outputs[name] = cached
                        continue
                    except ValidationError:
                        pass
            if planned is not None and step not in planned and attempt == 0:  # repair passes are in the plan note
                raise CodexError(
                    f"{step} needs a new call that this plan did not include (the new pages added records the "
                    "compiler reads, or validation needs a repair). Nothing was spent on it and extraction is "
                    "cached: run `codex estimate` again to see the cost."
                )
            repair = pending.pop(name, None)
            req = section_request(ctx, name, fp, base, earlier, repair, attempt)
            guard.check(step + (" repair" if repair else ""), _estimate_call(ctx, req.agent_id, req)[2])
            log.info(
                "%s: %d records, %d tables%s", step, len(asm.other), len(asm.tables), " (repair)" if repair else ""
            )
            res = await ctx.client.call(req, session=session)
            guard.add([res])
            if res.parsed is not None:
                outputs[name] = res.parsed.model_dump()
                cache.put(step, fp, outputs[name])
            elif res.raw_text is not None and passes_left > 0:  # arrived but off-schema: repairable
                passes_left -= 1
                attempt += 1
                pending[name] = ([res.error or "output does not match the schema"], res.raw_text)
                repairs.append(f"pass {attempt}: {name} off-schema: {res.error}")
                restart = True
                break
            elif res.raw_text is not None:
                return None, [f"{step}: {res.error}"]
            else:  # transport error or refusal: not repairable here
                failed.append(f"{step}: {res.error}")
                return None, []
        if restart:
            continue
        merged = {k: v for out in outputs.values() for k, v in out.items()}
        notes: list[Flag] = []
        schema, errors = _build_schema(merged, manifest_id, manifest, sources, asm, presets, notes)
        if (schema is not None and not errors) or passes_left <= 0:
            asm.flags.extend(notes)
            return schema, errors
        passes_left -= 1
        attempt += 1
        by_section: dict[str, list[str]] = {}
        for e in errors:
            by_section.setdefault(section_of(e), []).append(e)
        for name, errs in by_section.items():
            pending[name] = (errs, json.dumps(outputs[name], ensure_ascii=False))
            repairs.append(
                f"pass {attempt}: {name} ({len(errs)} errors): "
                + "; ".join(errs[:5])
                + (f"; ... {len(errs) - 5} more" if len(errs) > 5 else "")
            )


RAW_SCHEMA = "system_schema.compiled.json"  # as compiled, before corrections


def apply_corrections(out: Path, schema: SystemSchema, presets: set[str]) -> tuple[SystemSchema, list[str], list[str]]:
    """Apply ``corrections.json`` (free). Returns (corrected schema, applied labels, errors: failed
    corrections plus validation errors of the corrected schema). The caller writes the files."""
    try:
        fixes = corr.load(out / corr.FILE_NAME)
    except corr.CorrectionsError as e:
        return schema, [], [str(e)]
    if not fixes:
        return schema, [], []
    fixed, applied, errors = corr.apply(schema, fixes)
    if applied:
        after = check_system_schema(fixed, presets)
        errors += [f"after corrections: {e}" for e in after]
        if after:  # a recompile can rename IDs that corrections point at: say what exists now
            errors.append(
                "IDs in this compile: "
                + "; ".join(
                    f"{k}: {', '.join(e.id for e in getattr(fixed, k))}"
                    for k in ("stats", "saves", "resources", "resolutions", "conditions")
                )
            )
    return fixed, applied, errors


def reapply_corrections(ctx: CodexContext, manifest_id: str) -> RunReport:
    """``codex correct <manifest>``: re-apply ``corrections.json`` to the last compiled schema and
    rewrite the schema and review sheet. No model calls."""
    if ctx.manifest(manifest_id).kind == "module":
        from candlelight.codex.module import reapply_module_corrections

        return reapply_module_corrections(ctx, manifest_id)  # type: ignore[return-value]
    out = ctx.out_dir(manifest_id)
    raw = raw_source(out, RAW_SCHEMA, "system_schema.json")
    run_file = out / "run.json"
    if not raw.is_file() or not run_file.is_file():
        raise CodexError(f"no compiled schema for '{manifest_id}' yet; run the Codex first")
    report = RunReport.model_validate_json(run_file.read_text(encoding="utf-8"))
    schema = SystemSchema.model_validate_json(raw.read_text(encoding="utf-8"))
    presets = set(ctx.defs.dial_presets)
    fixed, applied, errors = apply_corrections(out, schema, presets)
    all_errors = errors if applied else check_system_schema(fixed, presets) + errors
    write_compiled(out, "system_schema.json", RAW_SCHEMA, schema, fixed, not all_errors)
    report = report.model_copy(
        update={
            "corrections": applied,
            "schema_errors": all_errors,
            "schema_valid": not all_errors and not report.failed,
        }
    )
    run_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    flags_file = out / "flags.json"
    flags = (
        [Flag.model_validate(f) for f in json.loads(flags_file.read_text(encoding="utf-8"))]
        if flags_file.is_file()
        else []
    )
    (out / "review.md").write_text(review.render(ctx.manifest(manifest_id), fixed, flags, report), encoding="utf-8")
    return report


COMPILE_FIELDS = (
    "stats",
    "saves",
    "resources",
    "resolutions",
    "mechanics",
    "conditions",
    "skills",
    "creation",
    "action_map",
    "crunch_default",
)


def _rule_keys(pages: list[PageRecords]) -> set[str]:
    return {f"{p.book.id} p.{p.page} {r.kind}:{r.id}" for p in pages for r in p.records if r.kind not in DATA_KINDS}


def _keep_compile(
    out: Path,
    manifest_id: str,
    manifest: SourceManifest,
    sources: list[SourceBook],
    asm: Assembled,
    pages: list[PageRecords],
    presets: set[str],
) -> tuple[SystemSchema | None, list[str], list[str]]:
    """``--keep-compile``: reuse the last schema's compiled parts (no API calls) and attach the current
    tables, reference tables and items. Returns (schema, errors, rule records not compiled yet)."""
    prev_path = out / RAW_SCHEMA if (out / RAW_SCHEMA).is_file() else out / "system_schema.json"
    if not prev_path.is_file():
        raise CodexError("--keep-compile: there is no earlier schema to keep; run without it")
    prev = SystemSchema.model_validate_json(prev_path.read_text(encoding="utf-8"))
    baseline_path = out / "compiled_records.json"
    if not baseline_path.is_file():  # first use: the records the last full compile saw
        old = out / "records.json"
        old_keys = (
            sorted(
                {
                    f"{p['book']} p.{p['page']} {r['kind']}:{r['id']}"
                    for p in json.loads(old.read_text(encoding="utf-8"))
                    for r in p["records"]
                    if r["kind"] not in DATA_KINDS
                }
            )
            if old.is_file()
            else []
        )
        baseline_path.write_text(json.dumps(old_keys, indent=1), encoding="utf-8")
    baseline = set(json.loads(baseline_path.read_text(encoding="utf-8")))
    uncompiled = sorted(_rule_keys(pages) - baseline)
    kept_items = [
        {"table": t.id, "low": r.low, "items": r.grants_items, "loose": r.loose_items}
        for t in prev.tables
        for r in t.rows
        if r.grants_items or r.loose_items
    ]
    tables, _ = attach_table_items(asm.tables, kept_items)
    schema = SystemSchema(
        schema_version=SCHEMA_VERSION,
        id=manifest_id,
        name=manifest.name,
        sources=sources,
        tables=tables,
        reference_tables=asm.reference_tables,
        items=asm.items,
        **{f: getattr(prev, f) for f in COMPILE_FIELDS},
    )
    notes: list[Flag] = []
    errors = _downgrade_until_stable(schema, check_system_schema(schema, presets), presets, notes)
    asm.flags.extend(notes)
    return schema, errors, uncompiled


async def run_plan(ctx: CodexContext, plan_id: str, approve: bool, keep_compile: bool = False) -> RunReport:
    """Execute an approved plan. Refuses without approval or if any input changed since the estimate.
    ``keep_compile`` reuses the last schema's compiled parts instead of compiling (no compile calls)."""
    if not approve:
        raise CodexError("not approved: re-run with --approve after reading the estimate")
    plan = load_plan(ctx, plan_id)
    manifest = ctx.manifest(plan.manifest)
    if manifest.kind == "module":
        from candlelight.codex.module import run_module_plan

        return await run_module_plan(ctx, plan)  # type: ignore[return-value]
    books = load_books(ctx, plan.manifest)
    if plan_fingerprint(ctx, manifest, books) != plan.fingerprint:
        raise CodexError(
            "data, prompts, models, books or backend changed since this estimate; "
            f"run `codex estimate {plan.manifest}` again"
        )
    out = ctx.out_dir(plan.manifest)
    cache = StepCache(ctx.cache_dir(plan.manifest))
    guard = SpendGuard(plan.cap_usd)
    session = f"codex:{plan_id}"
    failed: list[str] = []
    game = ctx.defs.game

    # C1 + C8: local, free.
    titles = {bp.book.id: bp.book.title for bp in books}
    index_pages = [p for bp in books if bp.book.role in INDEX_ROLES for p in bp.pages]
    chunks = build_index(out / "rules_index.sqlite", index_pages, titles, game.codex_rules_chunk_chars)
    log.info("rules index: %d chunks from %d pages", chunks, len(index_pages))

    # C2, C3: classify then extract (Batch API per the agent definitions).
    classify, skipped = classify_items(ctx, books, cache)
    await _run_items(ctx, guard, cache, "classify", CLASSIFIER, classify, session, failed)
    has_tables = any(bp.book.role == "tables" for bp in books)
    extract, _ = extract_items(ctx, classify, cache, has_tables)
    migrate_compile_keys(ctx, cache, manifest, collect_records(extract)[0])
    await _run_items(ctx, guard, cache, "extract", EXTRACTOR, extract, session, failed)

    # C5: validate records; tables and items assembled by code.
    sources = [SourceBook(id=bp.book.id, title=bp.book.title, role=bp.book.role) for bp in books]
    pages, _ = collect_records(extract)
    asm = assemble(pages, sources, game.codex_flag_below_confidence)

    # Written before compile, so a run that stops there still shows what each page produced.
    out.mkdir(parents=True, exist_ok=True)
    (out / "page_summary.json").write_text(
        json.dumps(page_summary(books, classify, extract, skipped, has_tables), indent=1), encoding="utf-8"
    )
    # C7: compile, with repair calls if the output fails validation. Skipped while any page
    # failed: compiling a partial book would cost a Mid call and give a misleading schema.
    schema: SystemSchema | None = None
    errors: list[str] = []
    repairs: list[str] = []
    compile_skipped = ""
    uncompiled: list[str] = []
    if failed:
        compile_skipped = (
            f"compile skipped: {len(failed)} page call(s) failed; run `codex estimate "
            f"{plan.manifest}` again to retry them (finished pages stay cached)"
        )
    elif keep_compile:
        schema, errors, uncompiled = _keep_compile(
            out, plan.manifest, manifest, sources, asm, pages, set(ctx.defs.dial_presets)
        )
        log.info("compile kept from the last schema; %d rule records not compiled yet", len(uncompiled))
    else:
        planned = {s.step for s in plan.steps if s.step.startswith("compile_") and s.pages_to_run}
        schema, errors = await _compile(
            ctx, guard, cache, manifest, plan.manifest, sources, asm, pages, session, failed, repairs, planned
        )
        if schema is not None and not errors:
            (out / "compiled_records.json").write_text(
                json.dumps(sorted(_rule_keys(pages)), indent=1), encoding="utf-8"
            )

    # m2: hand corrections, applied by code after every compile (free).
    applied: list[str] = []
    compiled = schema
    if schema is not None:
        schema, applied, corr_errors = apply_corrections(out, schema, set(ctx.defs.dial_presets))
        errors = errors + corr_errors

    # Narrator guidance from the gm_guide book (one call, cached). Its failure doesn't touch the schema.
    compile_failed = bool(failed)
    guidance = await _guidance(ctx, guard, cache, books, out, session, failed)

    # C12: write outputs.
    out.mkdir(parents=True, exist_ok=True)
    if schema is not None and compiled is not None:  # a failing schema never replaces the last good one
        write_compiled(out, "system_schema.json", RAW_SCHEMA, compiled, schema, not errors and not compile_failed)
    (out / "records.json").write_text(
        json.dumps(
            [{"book": p.book.id, "page": p.page, "records": [r.model_dump() for r in p.records]} for p in pages],
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    (out / "flags.json").write_text(json.dumps([f.model_dump() for f in asm.flags], indent=1), encoding="utf-8")
    report = RunReport(
        plan_id=plan_id,
        manifest=plan.manifest,
        finished_at=datetime.now(UTC).isoformat(timespec="seconds"),
        backend=ctx.client.backend.name,
        spent_usd=round(guard.spent, 4),
        classified=sum(1 for i in classify if i.cached is not None),
        extracted=sum(1 for i in extract if i.cached is not None),
        failed=failed,
        flags=len(asm.flags),
        tables=len(asm.tables),
        reference_tables=len(asm.reference_tables),
        items=len(asm.items),
        index_chunks=chunks,
        skipped_pages=skipped,
        schema_valid=schema is not None and not errors and not compile_failed,
        schema_errors=errors + ([compile_skipped] if compile_skipped else []),
        repairs=repairs,
        compile_kept=keep_compile and not failed,
        uncompiled_rules=uncompiled,
        corrections=applied,
        guidance=guidance,
    )
    (out / "run.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    (out / "review.md").write_text(review.render(manifest, schema, asm.flags, report), encoding="utf-8")
    return report
