"""H6, H10, N5: what each agent sees.

``*_prefix`` functions build the stable, prompt-cached part of a system prompt (persona and
beat rules come from the prompt file; then the schema summary, GM guidance and the module
overview without secrets). They depend only on static content, so the cache holds for a whole
session. ``scene_packet`` builds the changing per-turn content, truncated to the agent's input
budget by priority: the current location and its secrets, present NPCs, then precedents, then
older ledger facts (the Lorekeeper ranks those only when there are many to cut).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from candlelight.data.module_graph import Fact
from candlelight.engine.game import (
    clock_text,
    clue_available,
    clue_place,
    exit_known,
    exit_open,
    missed_clues,
    noticed_npcs,
    npc_display,
    npcs_at,
    presence,
    remote_npcs,
    stranded_clues,
    timer_due_in,
)
from candlelight.engine.gear import item_label
from candlelight.engine.mechanics import max_holders, resource_max
from candlelight.engine.state import Event, GameState, LedgerEntry
from candlelight.engine.world import World
from candlelight.harness.outputs import IntentOutput
from candlelight.llm.pricing import estimate_text_tokens

WORD = re.compile(r"[a-z]{4,}")


def system_summary(world: World) -> str:
    s = world.system
    lines = [f"## Rules: {s.name}", "", "The engine enforces these; you never change numbers yourself.", ""]
    lines.append("Stats: " + "; ".join(f"{x.name} (stats.{x.id}): {x.description}" for x in s.stats))
    if s.saves:
        lines.append("Saves: " + "; ".join(f"{x.name} (saves.{x.id}): {x.description}" for x in s.saves))
    if s.resources:
        lines.append(
            "Resources: "
            + "; ".join(
                f"{x.name} (resources.{x.id})" + (f": {x.description}" if x.description else "") for x in s.resources
            )
        )
    if s.conditions:
        lines.append("Conditions: " + "; ".join(f"{c.name}: {c.effect}" for c in s.conditions))
    if s.skills:
        lines.append("Skills: " + "; ".join(f"{k.name} ({k.id}, +{k.bonus})" for k in s.skills))
    if s.mechanics:
        lines.append("Mechanics: " + "; ".join(f"{m.name} ({m.id}): {m.trigger}" for m in s.mechanics))
    if s.items:  # E14: gain_item takes these IDs; prices are guidelines
        lines.append(
            "Items (id, price): "
            + "; ".join(f"{i.name} ({i.id}" + (f", {i.cost})" if i.cost else ")") for i in s.items)
        )
    if s.action_map:
        lines += ["", "Action map (intent: what it covers -> how it resolves):"]
        for a in s.action_map:
            how = f"mechanic {a.mechanic}" if a.mechanic else f"{a.resolution} vs {a.target}"
            lines.append(f"- {a.intent}: {a.description} -> {how}")
    return "\n".join(lines)


def module_summary(world: World) -> str:
    g = world.graph
    return "\n".join(
        [f"## Adventure: {g.name}", "", g.overview, "", "NPC attitudes run: " + ", ".join(g.attitudes) + "."]
    )


def narrator_prefix(world: World, guidance: str = "") -> str:
    parts = [system_summary(world)]
    if guidance.strip():
        parts.append(guidance.strip())
    parts.append(module_summary(world))
    return "\n\n".join(parts)


def intent_prefix(world: World) -> str:
    return system_summary(world)


def _fact(f: Fact, state: GameState) -> dict:
    d = {"id": f.id, "text": f.text, "visibility": f.visibility}
    if f.visibility == "discoverable":
        d["revealed"] = f.id in state.revealed
    return d


def _npc_names(world: World, state: GameState, npc_id: str) -> dict:
    """E12 (playtest 2026-12-02: the Narrator said "Dana" before anyone named her): a stranger's
    real name is kept apart, marked as unknown to the character, so the obvious field to use is
    the descriptor."""
    npc = world.npcs[npc_id]
    if state.npcs[npc_id].known == "introduced":
        return {"name": npc.name}
    return {"call_them": npc_display(world, state, npc_id), "secret_name_unknown_to_character": npc.name}


def sheet_summary(world: World, state: GameState) -> dict:
    c = state.character

    def named(defs: dict, store: dict[str, int]) -> dict[str, int]:
        return {defs[k].name: v for k, v in store.items() if k in defs}

    return {
        "name": c.name,
        "stats": named(world.stats, c.stats),
        "saves": named(world.saves, c.saves),
        "resources": {
            world.resources[k].name: (f"{v}/{m}" if (m := resource_max(world, c, k)) is not None else v)
            for k, v in c.resources.items()
            if k in world.resources and k not in max_holders(world)
        },
        "skills": [world.skills[k].name for k in c.skills if k in world.skills],
        "conditions": [world.conditions[k].name for k in c.conditions if k in world.conditions],
        "items": [{"id": i.id, "item": item_label(world, i, with_stats=True)} for i in c.items],  # E14
        # Rolled table results and other sheet notes (loadout, trinket, patch): the Narrator must
        # see them too (playtest 2026-12-01: it said "no items" while the loadout was on the sheet).
        "notes": dict(c.fields),
    }


def item_list(world: World) -> str:
    """H13: the rules' items by ID, for the continuity checker's (stable) system text."""
    return "Items (id: name): " + "; ".join(f"{i.id}: {i.name}" for i in world.system.items)


def continuity_packet(world: World, state: GameState, prose: str, beats: list[dict]) -> str:
    """H13: the prose, the proposed beats and just the state they might have missed."""
    node = world.nodes[state.node]
    noticed = set(noticed_npcs(world, state))
    data = {
        "prose": prose,
        "beats_proposed": beats,
        "location": node.name,
        "people_here": [
            {
                "id": n,
                **_npc_names(world, state, n),
                "known_to_player": state.npcs[n].known,
                "presence": presence(world, state, n),
                "noticed": n in noticed,
                "following": state.npcs[n].following,
                "status": state.npcs[n].status,
            }
            for n in npcs_at(world, state)
        ],
        # Everyone alive elsewhere: a voice on the comms may be someone not met yet (then only an ID and
        # how the character would think of them; the checker may only put such a person on the comms)
        "people_elsewhere": [
            {
                "id": i,
                **_npc_names(world, state, i),
                "known_to_player": st.known,
                "presence": st.presence or "",
                "at": st.node or "off-stage",
            }
            for i, st in state.npcs.items()
            if st.node != state.node and st.alive
        ],
        "exits": [{"to": x.to, "name": x.name} for x in node.exits if exit_known(state, x)],
        "hidden_here": [
            {"id": f.id, "text": f.text}
            for f in node.details
            if f.visibility == "discoverable" and f.id not in state.revealed
        ]
        + [
            {"id": c.id, "text": c.fact.text}
            for c in world.graph.clues
            if c.id not in state.clues_found and clue_available(world, state, c.id)
        ],
        "carrying": [{"id": i.id, "item": item_label(world, i)} for i in state.character.items],
    }
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def intent_packet(world: World, state: GameState, text: str) -> str:
    """H4: the player's words plus just enough scene to name targets."""
    node = world.nodes[state.node]
    scene = {
        "location": {"id": node.id, "name": node.name},
        "exits": [
            {"to": x.to, "name": x.name, "destination": world.nodes[x.to].name}
            for x in node.exits
            if exit_known(state, x)  # E9: the small model's clarifying question reaches the player
        ],
        "npcs_here": [{"id": n, "name": world.npcs[n].name} for n in noticed_npcs(world, state)],
        "items": [i.id for i in state.character.items],
        "intents": [a.intent for a in world.system.action_map],
    }
    return json.dumps({"player_input": text, "scene": scene}, ensure_ascii=False)


@dataclass
class Packet:
    text: str
    tokens: int
    dropped: list[str]
    ranked_by_lorekeeper: bool = False


def relevant_precedents(state: GameState, words: set[str], limit: int = 5) -> list[LedgerEntry]:
    """N5: precedents whose topic or text shares a word with this turn's input, newest first;
    then the most recent ones."""
    precedents = [e for e in state.ledger if e.kind in ("precedent", "ruling")]
    matched = [e for e in reversed(precedents) if words & set(WORD.findall(f"{e.topic} {e.text}".lower()))]
    rest = [e for e in reversed(precedents) if e not in matched]
    return (matched + rest)[:limit]


def scene_packet(
    world: World,
    state: GameState,
    *,
    player_input: str,
    intent: IntentOutput | None,
    mechanics: list[Event],
    recent: list[dict],
    dial_weight: str,
    budget_tokens: int,
    chars_per_token: float,
    max_ledger: int,
    max_precedents: int = 5,
    keep_seqs: list[int] | None = None,
    out_of_game: bool = False,
    abandoned_roll: str = "",
) -> Packet:
    """The Narrator's per-turn content (H6). ``keep_seqs`` (from the Lorekeeper) orders which
    ledger entries to keep when cutting."""
    node = world.nodes[state.node]
    words = set(WORD.findall(player_input.lower()))
    location = {
        "id": node.id,
        "name": node.name,
        "description": _fact(node.description, state),
        "details": [_fact(f, state) for f in node.details],
        "exits": [
            {
                "to": x.to,
                "name": x.name,
                "visibility": x.visibility,
                "discovered": exit_known(state, x),
                "open": exit_open(world, state, node.id, x.to)[0],
                "locked_text": x.locked_text,
                # So a move can be narrated as an arrival, with choices that fit the new place.
                "destination": {
                    "name": world.nodes[x.to].name,
                    "description": world.nodes[x.to].description.text,
                    "exits": [y.name for y in world.nodes[x.to].exits if exit_known(state, y)],
                },
            }
            for x in node.exits
        ],
        "hazards": [
            {"id": h.id, **_fact(h.fact, state), "fires": h.fires, "fired": h.id in state.hazards_fired}
            for h in node.hazards
        ],
        "set_piece": node.set_piece,
        "gm_notes": node.gm_notes,
    }
    npcs = []
    noticed = set(noticed_npcs(world, state))
    for n in npcs_at(world, state):  # the dead too: a body stays where it fell
        npc = world.npcs[n]
        npcs.append(
            {
                "id": npc.id,
                # E12: before "introduced" the character doesn't know the name: call them this
                **_npc_names(world, state, n),
                "known_to_player": state.npcs[n].known,
                # E15: visible ones are in plain sight (describe them); obscured or hiding ones only
                # once noticed (reveal their description, or npc_presence)
                "presence": presence(world, state, n),
                "following": state.npcs[n].following,
                "task": state.npcs[n].task,
                "carries": npc.carries,
                "attitude": state.npcs[n].attitude,
                "status": state.npcs[n].status,
                "health": state.npcs[n].health,
                "description": _fact(npc.description, state),
                "noticed": n in noticed,
                "motive": npc.motive.text,
                "voice": npc.voice.text,
                "secrets": [_fact(f, state) for f in npc.secrets],
                "stats": npc.stats.model_dump() if npc.stats else None,
            }
        )
    clues_here = [
        {"id": c.id, "text": c.fact.text, "how": c.how, "found": c.id in state.clues_found}
        for c in world.graph.clues
        if clue_available(world, state, c.id)
    ]
    packet: dict = {
        "turn": state.turn,
        "dial": dial_weight,
        "player_input": player_input,
        "out_of_game_question": out_of_game,
        "intent": intent.model_dump() if intent else None,
        "mechanics": [e.text for e in mechanics],
        "character": sheet_summary(world, state),
        "location": location,
        "npcs_here": npcs,
        "clues_here": clues_here,
        # E15: people in contact from elsewhere (radio, intercom): they can talk, not be touched
        "npcs_in_contact": [
            {"id": i, **_npc_names(world, state, i), "known_to_player": state.npcs[i].known}
            for i in remote_npcs(world, state)
            if state.npcs[i].node != state.node
        ],
        # E13: everyone the character has met who isn't here: where they are now and what they're doing
        "npcs_elsewhere": [
            {
                "id": i,
                **_npc_names(world, state, i),
                "known_to_player": st.known,
                "at": world.nodes[st.node].name if st.node else "off-stage",
                "task": st.task,
                "status": st.status,
            }
            for i, st in state.npcs.items()
            if st.known != "unseen" and st.node != state.node
        ],
        "flags": [
            {"id": f.id, "value": state.flags.get(f.id), "description": f.description, "you_may_set": f.narrator_sets}
            for f in world.graph.flags
        ],
        "adventure_secrets": world.graph.gm_overview,
        "clues_found": [world.clues[c].fact.text for c in state.clues_found if c in world.clues],
        "stranded_clues": [
            {
                "id": c,
                "text": world.clues[c].fact.text,
                "points_to": world.conclusions[world.clues[c].points_to].text,
                "relocate_hint": world.clues[c].relocate_hint,
            }
            for c in stranded_clues(world, state)
        ],
        "missed_clues": [
            {
                "id": c,
                "text": world.clues[c].fact.text,
                "at": world.nodes[clue_place(world, state, c)[0] or ""].name,
                "points_to": world.conclusions[world.clues[c].points_to].text,
                "relocate_hint": world.clues[c].relocate_hint,
            }
            for c in missed_clues(world, state)
        ],
        # E11: the clock, and when each timed event comes next (never told to the player as numbers)
        "clock": clock_text(world, state),
        "timers": [
            {
                "id": t.id,
                "name": t.name,
                "next_in": (
                    None
                    if (due := timer_due_in(state, t)) is None
                    else f"{due} {'turns' if t.minutes is None else 'minutes'}"
                ),
                "repeats": t.repeat,
                "fired": state.flags.get(t.sets_flag),
                "shifted": state.timer_shift.get(t.id, 0),
            }
            for t in world.timers.values()
            if t.repeat or state.flags.get(t.sets_flag) is not True
        ],
        "pending_check": state.pending_check.model_dump() if state.pending_check else None,
        # H12: the player was asked to roll and chose to do something else instead.
        "hesitated_over_roll": abandoned_roll,
        "ending": state.ending,
    }
    precedents = relevant_precedents(state, words, max_precedents)
    facts = [e for e in reversed(state.ledger) if e.kind not in ("precedent", "ruling")][:max_ledger]
    if keep_seqs:
        rank = {s: i for i, s in enumerate(keep_seqs)}
        facts.sort(key=lambda e: rank.get(e.seq, len(rank) + (state.turn - e.turn)))
    packet["precedents"] = [{"topic": e.topic, "ruling": e.text} for e in precedents]
    packet["ledger"] = [{"seq": e.seq, "turn": e.turn, "kind": e.kind, "text": e.text} for e in facts]
    packet["recent_turns"] = recent

    dropped: list[str] = []

    def size() -> int:
        return estimate_text_tokens(json.dumps(packet, ensure_ascii=False, separators=(",", ":")), chars_per_token)

    # Cut lowest priority first: the roster of NPCs elsewhere, older ledger facts, then
    # precedents, then older recent turns.
    while size() > budget_tokens and packet["npcs_elsewhere"]:
        dropped.append(f"npc elsewhere {packet['npcs_elsewhere'].pop()['id']}")
    while size() > budget_tokens and packet["ledger"]:
        dropped.append(f"ledger {packet['ledger'].pop()['seq']}")
    while size() > budget_tokens and packet["precedents"]:
        dropped.append(f"precedent {packet['precedents'].pop()['topic']}")
    while size() > budget_tokens and len(packet["recent_turns"]) > 1:
        packet["recent_turns"].pop(0)
        dropped.append("recent turn")
    text = json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
    return Packet(text=text, tokens=size(), dropped=dropped, ranked_by_lorekeeper=bool(keep_seqs))


def over_budget_candidates(state: GameState, max_ledger: int) -> list[LedgerEntry]:
    return [e for e in reversed(state.ledger) if e.kind not in ("precedent", "ruling")][:max_ledger]
