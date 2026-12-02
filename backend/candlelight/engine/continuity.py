"""Deterministic continuity checks on the Narrator's prose (playtest 2026-12-02). Pure.

They only flag (the turn goes to the Auditor, N8, and shows in debug); they never change state.
Future checks (an item handed over with no gain_item, a person described with no reveal) can be
added here as further functions returning the same kind of message list.
"""

from __future__ import annotations

import re

from candlelight.engine.beats import BeatOutcome
from candlelight.engine.game import remote_npcs
from candlelight.engine.state import GameState
from candlelight.engine.world import World

TITLES = {"dr", "doc", "doctor", "captain", "capt", "chief", "mr", "mrs", "ms", "miss", "sir", "the"}
MIN_NAME_PART = 3


def _name_parts(name: str) -> list[str]:
    parts = [p for p in re.split(r"[^A-Za-z'-]+", name) if p]
    return [p for p in parts if len(p) >= MIN_NAME_PART and p.lower() not in TITLES]


def leaked_npcs(world: World, state: GameState, prose: str) -> list[str]:
    """IDs of the NPCs ``name_leaks`` flags."""
    return [m.split()[2] for m in name_leaks(world, state, prose)]


def name_leaks(world: World, state: GameState, prose: str) -> list[str]:
    """E12: the prose uses the name (or part of it, as a capitalised word) of an NPC the character
    hasn't been introduced to (checked after this turn's beats, so an introduction counts)."""
    out = []
    for npc in world.graph.npcs:
        if state.npcs[npc.id].known == "introduced":
            continue
        for part in _name_parts(npc.name):
            if re.search(rf"(?<![A-Za-z]){re.escape(part)}(?![A-Za-z])", prose):
                out.append(f"prose names {npc.id} ('{part}') before the character knows their name")
                break
    return out


NPC_BEATS = ("introduce_npc", "npc_presence", "npc_move")
ITEM_BEATS = ("gain_item", "lose_item", "use_item")


def checker_beats(world: World, state: GameState, beats: list[dict], narrator: list[BeatOutcome]) -> list[dict]:
    """H13 limits on the continuity checker's beats, beyond the engine's usual checks: it may only
    touch NPCs here (or in contact), except to put someone on the comms, and never repeats an item
    change the Narrator already made."""
    here = {i for i, n in state.npcs.items() if n.node == state.node} | set(remote_npcs(world, state))
    done = {
        (o.beat.get("type"), str(o.beat.get("item") or o.beat.get("name") or "").lower())
        for o in narrator
        if o.ok and o.beat.get("type") in ITEM_BEATS
    }
    done_types = {t for t, _ in done}
    out, seen = [], set()
    for b in beats:
        kind = b.get("type")
        opens_channel = (kind == "npc_move" and b.get("to") == "remote") or (
            kind == "npc_presence" and b.get("presence") == "remote"
        )  # a voice on the comms can be anyone, met or not (playtest 2026-12-02: Sonya)
        if kind in NPC_BEATS and b.get("npc") not in here and not opens_channel:
            continue
        if kind in ITEM_BEATS:
            key = (kind, str(b.get("item") or b.get("name") or "").lower())
            if key in done or kind in done_types or key in seen:
                continue  # the Narrator already changed gear this way: don't risk counting it twice
            seen.add(key)
        out.append(b)
    return out
