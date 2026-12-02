"""Every debug action, in one place (D2). The CLI console, the debug panel (through the API's
debug route) and tests call ``run_command``; nothing else implements debug behaviour.

m1: data reload (D7), tier resolution, the model backend in use (D8), cost-log summary, Codex
status. m2 (sessions): dice seed and forced rolls (D3), the last packet, prompt, beats and agent
outputs (D4), GM view (D5), jump to a node and set or clear flags (D6), saves, replay (S2),
ledger and journal. A command may return a coroutine; ``run_command_async`` awaits it.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from candlelight.data.loader import DataStore
from candlelight.engine.dice import seed_state
from candlelight.engine.game import (
    clock_text,
    clue_place,
    end_turn,
    enter_node,
    presence,
    settle,
    stranded_clues,
    timer_due_in,
)
from candlelight.engine.gear import add_item, item_label
from candlelight.engine.view import gm_view
from candlelight.harness.turn import GameSession, Harness, HarnessError, replay
from candlelight.llm.client import backend_name
from candlelight.store.cost_log import CostLog
from candlelight.store.sessions import AUTO, StoreError


@dataclass
class DebugContext:
    store: DataStore
    cost_log: CostLog
    library: Path
    harness: Harness | None = None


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


def run_command(ctx: DebugContext, name: str, *args: str) -> Any:
    if name not in COMMANDS:
        raise DebugCommandError(f"unknown command '{name}'; try 'help'")
    cmd = COMMANDS[name]
    try:
        inspect.signature(cmd.fn).bind(ctx, *args)
    except TypeError as e:
        raise DebugCommandError(f"usage: {cmd.usage}") from e
    return cmd.fn(ctx, *args)


async def run_command_async(ctx: DebugContext, name: str, *args: str) -> str:
    result = run_command(ctx, name, *args)
    if inspect.isawaitable(result):
        result = await result
    return result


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


# --- sessions (m2: D3-D6, S1-S2) -------------------------------------------------------------


def _gs(ctx: DebugContext, session: str) -> GameSession:
    if ctx.harness is None:
        raise DebugCommandError("no game runtime here")
    try:
        return ctx.harness.get(session)
    except (StoreError, HarnessError) as e:
        raise DebugCommandError(str(e)) from e


def _persist(ctx: DebugContext, gs: GameSession, command: str) -> None:
    """Debug edits are logged as turns, so a replay re-applies them (S2)."""
    assert ctx.harness is not None
    ctx.harness.log_debug(gs, command)


@command("sessions", "sessions", "list play sessions, newest first")
def list_sessions(ctx: DebugContext) -> str:
    if ctx.harness is None:
        raise DebugCommandError("no game runtime here")
    rows = ctx.harness.store.sessions()
    return "\n".join(f"{s.id}  {s.scenario:<20} {s.dial:<9} seed {s.seed}  {s.title}" for s in rows) or "No sessions."


@command("seed", "seed <session> <n>", "set the dice seed now (D3)")
def set_seed(ctx: DebugContext, session: str, n: str) -> str:
    gs = _gs(ctx, session)
    try:
        gs.state.rng_state = seed_state(int(n))
    except ValueError as e:
        raise DebugCommandError("the seed is a whole number") from e
    _persist(ctx, gs, f"seed {n}")
    return f"Seed set to {int(n)}."


@command("force-roll", "force-roll <session> <value> [...]", "queue results for the next rolls, e.g. 05 (D3)")
def force_roll(ctx: DebugContext, session: str, *values: str) -> str:
    if not values:
        raise DebugCommandError("usage: force-roll <session> <value> [...]")
    gs = _gs(ctx, session)
    try:
        gs.state.forced_rolls += [int(v) for v in values]
    except ValueError as e:
        raise DebugCommandError("roll values are whole numbers") from e
    _persist(ctx, gs, "force-roll " + " ".join(values))
    return f"Next rolls: {gs.state.forced_rolls}"


@command("packet", "packet <session>", "the last scene packet sent to the Narrator (D4)")
def last_packet(ctx: DebugContext, session: str) -> str:
    packet = _gs(ctx, session).last.packet
    if not packet:
        return "No turn yet in this run."
    try:  # sent compact to save tokens; shown readable here
        return json.dumps(json.loads(packet), ensure_ascii=False, indent=1)
    except json.JSONDecodeError:
        return packet


@command("prompt", "prompt <session>", "the Narrator's full system prompt (cached prefix) for the last turn (D4)")
def last_prompt(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    return f"[tier {gs.last.tier}]\n{gs.last.prompt}" if gs.last.prompt else "No turn yet in this run."


@command("beats", "beats <session>", "the last turn's beats and whether the engine accepted them (D4)")
def last_beats(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    lines = [
        ("ok   " if b.ok else "DROP ") + json.dumps(b.beat) + (f"  <- {b.reason}" if b.reason else "")
        for b in gs.last.beats
    ]
    if gs.last.dropped:
        lines.append("packet cuts: " + ", ".join(gs.last.dropped))
    return "\n".join(lines) or "No beats last turn."


@command("agent-output", "agent-output <session> [agent]", "each agent's raw output last turn (D4)")
def agent_output(ctx: DebugContext, session: str, agent: str | None = None) -> str:
    gs = _gs(ctx, session)
    calls = [c for c in gs.last.agents if agent is None or c.agent == agent]
    out = []
    for c in calls:
        head = f"## {c.agent} ({c.tier}{', escalated' if c.escalated else ''}, US${c.cost_usd:.4f})"
        out += [head, c.raw or f"(error: {c.error})", ""]
    return "\n".join(out) or "No agent calls last turn."


@command("gm-view", "gm-view <session>", "everything, secrets included: state and module graph (D5)")
def gm(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    return json.dumps(gm_view(gs.world, gs.state), ensure_ascii=False, indent=1)


@command("clues", "clues <session>", "each conclusion's clues: where they are now, found or stranded (C9, N6)")
def clues(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    w, st = gs.world, gs.state
    stranded = set(stranded_clues(w, st))
    lines = []
    for c in w.graph.conclusions:
        mine = [x for x in w.graph.clues if x.points_to == c.id]
        lines.append(f"{c.id} ({len(mine)} clues): {c.text}")
        for x in mine:
            node, npc = clue_place(w, st, x.id)
            where = f"at {node}" if node else f"from {npc}"
            moved = " (relocated)" if x.id in st.clue_moves else ""
            state = "found" if x.id in st.clues_found else ("STRANDED" if x.id in stranded else "not found")
            added = ", added by the compiler" if x.added else ""
            lines.append(f"  {x.id}: {state}, {where}{moved}{added}")
    relocations = [e.text for e in st.ledger if e.kind == "relocation"]
    if relocations:
        lines += ["relocations:"] + [f"  {t}" for t in relocations]
    return "\n".join(lines) or "This module has no clues."


@command("jump", "jump <session> <node>", "move straight to a node, ignoring exits (D6)")
def jump(ctx: DebugContext, session: str, node: str) -> str:
    gs = _gs(ctx, session)
    if node not in gs.world.nodes:
        raise DebugCommandError(f"unknown node '{node}' (known: {', '.join(gs.world.nodes)})")
    if gs.state.creation is not None:
        raise DebugCommandError("finish character creation first")
    gs.state, events = enter_node(gs.world, gs.state, node)
    _persist(ctx, gs, f"jump {node}")
    return f"Now at {node}." + "".join(f"\n  {e.kind}: {e.text}" for e in events)


@command("flag", "flag <session> <flag> [value|clear]", "set (default true) or clear a module flag (D6)")
def flag(ctx: DebugContext, session: str, name: str, value: str = "true") -> str:
    gs = _gs(ctx, session)
    if name not in {f.id for f in gs.world.graph.flags}:
        raise DebugCommandError(f"unknown flag '{name}' (known: {', '.join(f.id for f in gs.world.graph.flags)})")
    parsed: bool | int | str
    if value in ("clear", "false"):
        parsed = False
    elif value == "true":
        parsed = True
    else:
        parsed = int(value) if value.lstrip("-").isdigit() else value
    gs.state.flags[name] = parsed
    events: list = []
    settle(gs.world, gs.state, events)
    _persist(ctx, gs, f"flag {name} {value}")
    return f"{name} = {parsed!r}" + "".join(f"\n  {e.kind}: {e.text}" for e in events)


@command("npcs", "npcs <session>", "every NPC: what the character knows, where they are, task, attitude (E12, E13)")
def npcs(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    lines = []
    for npc in gs.world.graph.npcs:
        st = gs.state.npcs[npc.id]
        where = st.node or "off-stage"
        tags = (
            [st.known, f"presence {presence(gs.world, gs.state, npc.id)}", st.status, st.attitude]
            + (["engaged"] if st.engaged else [])
            + (["FOLLOWING"] if st.following else [])
        )
        task = f"\n  task: {st.task}" if st.task else ""
        lines.append(f"{npc.id} ({npc.name}) at {where}: {', '.join(tags)}" + task)
    return "\n".join(lines) or "This module has no NPCs."


@command("clock", "clock <session> [+minutes]", "show the in-game clock and timers, or move time on (E11)")
def clock(ctx: DebugContext, session: str, add: str | None = None) -> str:
    gs = _gs(ctx, session)
    events: list = []
    if add is not None:
        try:
            minutes = int(add.lstrip("+"))
        except ValueError as e:
            raise DebugCommandError("give minutes as +N") from e
        if minutes < 0:
            raise DebugCommandError("time only moves forward")
        gs.state, events = end_turn(gs.world, gs.state, minutes)
        gs.state.turn -= 1  # moving time is not a turn
        _persist(ctx, gs, f"clock +{minutes}")
    lines = [f"{clock_text(gs.world, gs.state)} ({gs.state.clock} minutes in)"]
    for t in gs.world.timers.values():
        due = timer_due_in(gs.state, t)
        unit = "turns" if t.minutes is None else "minutes"
        state = "not started" if due is None else f"next in {due} {unit}"
        lines.append(f"  {t.id}: {t.minutes or t.turns} {unit}{' repeat' if t.repeat else ''}, {state}, "
                     f"flag {t.sets_flag} = {gs.state.flags.get(t.sets_flag)!r}")  # fmt: skip
    return "\n".join(lines + [f"  {e.kind}: {e.text}" for e in events])


@command("rulings", "rulings <module>", "the module's rulings book: compiled interpretations and play rulings (N11)")
def rulings(ctx: DebugContext, module: str) -> str:
    from candlelight.harness.rulings import load_rulings, rulings_path

    lines = []
    if ctx.harness is not None and module in ctx.harness.scenarios():
        for i in ctx.harness.world_for(module).graph.interpretations:
            lines.append(f"compiled {i.id} ({i.confidence:.2f}): {i.text} -> {i.reading}")
    for r in load_rulings(rulings_path(ctx.library, module)):
        mark = " (promoted)" if r.promoted else ""
        lines.append(f"play {r.id}{mark}: [{r.topic}] {r.text} (session {r.session}, turn {r.turn})")
    return "\n".join(lines) or f"No rulings for {module} yet."


@command("give", "give <session> <item> [uses]", "add an item to the character, optionally with uses left (E14)")
def give(ctx: DebugContext, session: str, item: str, uses: str | None = None) -> str:
    gs = _gs(ctx, session)
    if item not in gs.world.item_defs:
        raise DebugCommandError(f"unknown item '{item}' (known: {', '.join(gs.world.item_defs)})")
    try:
        count = int(uses) if uses is not None else None
    except ValueError as e:
        raise DebugCommandError("uses is a whole number") from e
    add_item(gs.world, gs.state.character, item, 1, uses=count)
    _persist(ctx, gs, f"give {item}" + (f" {uses}" if uses else ""))
    return "Gear: " + ", ".join(item_label(gs.world, s) for s in gs.state.character.items)


@command("save", "save <session> <name>", "named save of the current state (S1)")
def save(ctx: DebugContext, session: str, name: str) -> str:
    gs = _gs(ctx, session)
    assert ctx.harness is not None
    try:
        ctx.harness.save(gs, name)
    except StoreError as e:
        raise DebugCommandError(str(e)) from e
    return f"Saved '{name}' at turn {gs.state.turn}."


@command("load", "load <session> <name>", "load a named save into the session (S2)")
def load(ctx: DebugContext, session: str, name: str) -> str:
    _gs(ctx, session)
    assert ctx.harness is not None
    try:
        gs = ctx.harness.load(session, name)
    except StoreError as e:
        raise DebugCommandError(str(e)) from e
    return f"Loaded '{name}': turn {gs.state.turn}, at {gs.state.node}."


@command("saves", "saves <session>", "list a session's saves")
def saves(ctx: DebugContext, session: str) -> str:
    _gs(ctx, session)
    assert ctx.harness is not None
    return "\n".join(f"{s.name:<24} turn {s.turn}" for s in ctx.harness.store.saves(session)) or "No saves."


@command(
    "replay",
    "replay <session> [save]",
    "re-run turns since a named save (default: the newest) with the logged responses (S2)",
)
async def replay_cmd(ctx: DebugContext, session: str, save_name: str | None = None) -> str:
    _gs(ctx, session)
    assert ctx.harness is not None
    if save_name is None:
        named = [s for s in ctx.harness.store.saves(session) if s.name != AUTO]
        if not named:
            raise DebugCommandError("no named save to replay from; make one with `save <session> <name>`")
        save_name = named[0].name
    try:
        r = await replay(ctx.harness, session, save_name)
    except (StoreError, HarnessError) as e:
        raise DebugCommandError(str(e)) from e
    if r.identical:
        return f"Replayed {r.turns} turns from '{save_name}': identical."
    return f"Replayed {r.turns} turns from '{save_name}': DIVERGED. {r.divergence}"


@command("ledger", "ledger <session> [n]", "the last n canon ledger entries (E8)")
def ledger(ctx: DebugContext, session: str, n: str = "20") -> str:
    gs = _gs(ctx, session)
    entries = gs.state.ledger[-int(n) :]
    return (
        "\n".join(f"{e.seq:>4} t{e.turn:<3} {e.kind:<10} {e.topic + ': ' if e.topic else ''}{e.text}" for e in entries)
        or "Empty."
    )


@command("journal", "journal <session>", "the Scribe's journal entries (H8; the player journal is m5)")
def journal(ctx: DebugContext, session: str) -> str:
    gs = _gs(ctx, session)
    return "\n".join(f"t{j.turn} {j.title}: {j.text}" for j in gs.state.journal) or "Empty."


# --- compiled schema look-ups (for writing corrections.json) ------------------------------------

SCHEMA_LISTS = (
    "stats",
    "saves",
    "resources",
    "resolutions",
    "mechanics",
    "conditions",
    "skills",
    "tables",
    "reference_tables",
    "creation",
    "items",
)


def _compiled(ctx: DebugContext, manifest: str) -> dict:
    out = ctx.library / "compiled" / manifest
    path = out / "system_schema.compiled.json"
    if not path.is_file():
        path = out / "system_schema.json"
    if not path.is_file():
        raise DebugCommandError(f"no compiled schema for '{manifest}' in {out}")
    return json.loads(path.read_text(encoding="utf-8"))


@command(
    "schema-ids",
    "schema-ids <manifest> [word]",
    "IDs in the compiled schema by section, optionally only those containing a word (for corrections)",
)
def schema_ids(ctx: DebugContext, manifest: str, word: str | None = None) -> str:
    data = _compiled(ctx, manifest)
    lines = []
    for section in SCHEMA_LISTS:
        ids = [e.get("id", "?") for e in data.get(section, []) if word is None or word.lower() in e.get("id", "")]
        if ids:
            lines.append(f"{section}: {', '.join(ids)}")
    if "crunch_default" in data and word is None:
        lines.append(f"crunch_default: {data['crunch_default']}")
    return "\n".join(lines) or f"No IDs containing '{word}'."


@command(
    "schema-entry",
    "schema-entry <manifest> <section>.<id>",
    "one compiled entry as JSON, e.g. mechanics.toxic_atmosphere (as compiled, before corrections)",
)
def schema_entry(ctx: DebugContext, manifest: str, target: str) -> str:
    section, _, entry_id = target.partition(".")
    if section not in SCHEMA_LISTS or not entry_id:
        raise DebugCommandError(f"use <section>.<id> with a section from: {', '.join(SCHEMA_LISTS)}")
    data = _compiled(ctx, manifest)
    entry = next((e for e in data.get(section, []) if e.get("id") == entry_id), None)
    if entry is None:
        raise DebugCommandError(f"no {section} entry '{entry_id}' (try `schema-ids {manifest} {entry_id[:6]}`)")
    refs = []
    needle = entry_id
    for other in SCHEMA_LISTS:
        for e in data.get(other, []):
            if e is not entry and needle in json.dumps(e):
                refs.append(f"{other}.{e.get('id', '?')}")
    tail = f"\nReferenced by: {', '.join(refs)}" if refs else "\nReferenced by: nothing else"
    return json.dumps(entry, ensure_ascii=False, indent=1) + tail
