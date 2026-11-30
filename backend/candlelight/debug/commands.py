"""Every debug action, in one place (D2). The CLI console, the m2 debug panel and tests call
``run_command``; nothing else implements debug behaviour. m1 commands: data reload (D7),
tier resolution, the model backend in use (D8), cost-log summary and Codex status.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from candlelight.data.loader import DataStore
from candlelight.llm.client import backend_name
from candlelight.store.cost_log import CostLog


@dataclass
class DebugContext:
    store: DataStore
    cost_log: CostLog
    library: Path


@dataclass(frozen=True)
class Command:
    name: str
    usage: str
    help: str
    fn: Callable[..., str]


COMMANDS: dict[str, Command] = {}


class DebugCommandError(Exception):
    pass


def command(name: str, usage: str, help: str):
    def wrap(fn: Callable[..., str]) -> Callable[..., str]:
        COMMANDS[name] = Command(name, usage, help, fn)
        return fn

    return wrap


def run_command(ctx: DebugContext, name: str, *args: str) -> str:
    if name not in COMMANDS:
        raise DebugCommandError(f"unknown command '{name}'; try 'help'")
    cmd = COMMANDS[name]
    try:
        inspect.signature(cmd.fn).bind(ctx, *args)
    except TypeError as e:
        raise DebugCommandError(f"usage: {cmd.usage}") from e
    return cmd.fn(ctx, *args)


@command("help", "help", "list debug commands")
def _help(ctx: DebugContext) -> str:
    return "\n".join(f"{c.usage:<28} {c.help}" for c in COMMANDS.values())


@command("reload", "reload", "hot-reload data/ and mods/; a failed reload keeps the old data (D7)")
def reload_data(ctx: DebugContext) -> str:
    errors = ctx.store.reload()
    if errors:
        return "Reload failed; old data kept. Errors:\n  " + "\n  ".join(errors)
    d = ctx.store.current
    return f"Reloaded: {len(d.tiers)} tiers, {len(d.agents)} agents, {len(d.sources)} source manifests."


@command("tier", "tier <agent_id>", "show which tier and model an agent calls now (H1)")
def show_tier(ctx: DebugContext, agent_id: str) -> str:
    d = ctx.store.current
    if agent_id not in d.agents:
        raise DebugCommandError(f"unknown agent '{agent_id}' (known: {', '.join(sorted(d.agents))})")
    agent = d.agents[agent_id]
    tier = d.tiers[agent.tier]
    return f"{agent_id} -> tier {agent.tier} -> {tier.provider} {tier.model}" + (" (batch)" if agent.batch else "")


@command("tiers", "tiers", "list every tier and the model behind it")
def list_tiers(ctx: DebugContext) -> str:
    return "\n".join(f"{t:<8} {tier.provider} {tier.model}" for t, tier in sorted(ctx.store.current.tiers.items()))


@command("backend", "backend", "show the model backend in use: fake, recorded or live (D8)")
def show_backend(ctx: DebugContext) -> str:
    name = backend_name()
    note = {
        "fake": "canned responses, no API spend",
        "recorded": "replays library/recordings, no API spend",
        "live": "real API calls cost money",
    }[name]
    return f"{name} ({note})"


@command("cost", "cost [session]", "cost-log summary, optionally for one session (K1)")
def cost_summary(ctx: DebugContext, session: str | None = None) -> str:
    s = ctx.cost_log.summary(session)
    lines = [
        f"{s['calls']} calls, US${s['cost_usd']:.4f}, cache hit rate {s['cache_hit_rate']:.0%}, "
        f"{s['escalations']} escalations"
    ]
    if s["by_backend"]:
        lines.append(
            "  by backend: "
            + ", ".join(f"{b} US${c:.4f}" for b, c in s["by_backend"].items())
            + " (only live is real spend)"
        )
    for agent, a in sorted(s["by_agent"].items()):
        lines.append(
            f"  {agent:<26} {a['calls']:>4} calls  US${a['cost_usd']:.4f}  in {a['input']:,}  out {a['output']:,}"
        )
    return "\n".join(lines)


@command("codex-status", "codex-status <manifest>", "the last Codex run for a manifest")
def codex_status(ctx: DebugContext, manifest: str) -> str:
    run_file = ctx.library / "compiled" / manifest / "run.json"
    if not run_file.is_file():
        return f"No Codex runs yet for '{manifest}'."
    r = json.loads(run_file.read_text(encoding="utf-8"))
    return (
        f"{r['plan_id']}: schema {'valid' if r['schema_valid'] else 'NOT valid'}, spent US${r['spent_usd']:.2f}, "
        f"{r['classified']} classified, {r['extracted']} extracted, {r['tables']} tables, {r['items']} items, "
        f"{r['flags']} flags, {len(r['failed'])} failed"
    )


@command("codex-pages", "codex-pages <manifest> [book]", "per page: classification, extraction and records found")
def codex_pages(ctx: DebugContext, manifest: str, book: str | None = None) -> str:
    path = ctx.library / "compiled" / manifest / "page_summary.json"
    if not path.is_file():
        return f"No page summary yet for '{manifest}' (written by `codex run`)."
    lines = []
    for row in json.loads(path.read_text(encoding="utf-8")):
        if book and row["book"] != book:
            continue
        kind = f" [{row['type']}]" if "type" in row else ""
        lines.append(f"{row['book']} p.{row['page']}{kind}: {row['status']}")
        if row.get("records"):
            lines.append("    " + ", ".join(row["records"]))
    return "\n".join(lines) or f"No pages for book '{book}'."
