"""Deterministic continuity checks on the Narrator's prose (playtest 2026-12-02). Pure.

They only flag (the turn goes to the Auditor, N8, and shows in debug); they never change state.
Future checks (an item handed over with no gain_item, a person described with no reveal) can be
added here as further functions returning the same kind of message list.
"""

from __future__ import annotations

import re

from candlelight.engine.state import GameState
from candlelight.engine.world import World

TITLES = {"dr", "doc", "doctor", "captain", "capt", "chief", "mr", "mrs", "ms", "miss", "sir", "the"}
MIN_NAME_PART = 3


def _name_parts(name: str) -> list[str]:
    parts = [p for p in re.split(r"[^A-Za-z'-]+", name) if p]
    return [p for p in parts if len(p) >= MIN_NAME_PART and p.lower() not in TITLES]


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
