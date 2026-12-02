"""D8: rule-driven fake Intent Parser and Narrator, so the whole loop plays with no API spend.

They read the same JSON packets the real agents get, so they exercise the real pipeline.
Nothing here names a module: they work from exits, clues, details and flags in the packet.

- Intent: movement words plus an exit or destination name -> ``move``; words from an
  action-map intent (its ID or description) -> that intent, medium risk; talk / look words ->
  ``talk`` / ``look``; anything else -> ``other``.
- Narrator: describes what happened; on ``move`` emits ``move_to``; on look/talk/other reveals
  the next hidden clue or detail here (only if this turn's roll, if any, succeeded); sets a flag
  it may set when every word of the flag ID appears in the input (and the roll succeeded);
  nudges a present NPC's attitude up when talked to; spends a use of an item named in the input
  (E14); introduces an NPC talked to and makes them follow on 'follow' (E12, E13); rests on
  'rest' or 'wait' (E11); makes an interpretation ruling on 'rule' (N11); always offers choices.
"""

from __future__ import annotations

import json
import re

from candlelight.llm.types import ResolvedCall

META_OPENERS = {"would", "could", "can", "does", "do", "is", "how", "what", "if", "will", "am"}
MOVE_WORDS = {"go", "enter", "head", "walk", "move", "climb", "return", "back", "through", "into", "take"}
TALK_WORDS = {"talk", "ask", "speak", "tell", "persuade", "greet", "call", "reassure", "calm"}
LOOK_WORDS = {"look", "search", "examine", "read", "inspect", "check", "study", "investigate", "listen"}
STOP = {"the", "and", "to", "a", "of", "on", "at", "in", "or", "it", "something", "by", "back", "door", "down"}
WORD = re.compile(r"[a-z]+")


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def _packet(call: ResolvedCall) -> dict:
    for part in reversed(call.request.parts):
        if part.text and part.text.lstrip().startswith("{"):
            try:
                return json.loads(part.text)
            except json.JSONDecodeError:
                continue
    return {}


def fake_intent(call: ResolvedCall) -> dict | None:
    p = _packet(call)
    text = p.get("player_input", "")
    scene = p.get("scene", {})
    words = _words(text)
    base = {
        "targets": [],
        "approach": text[:60],
        "risk": "none",
        "edge_case": False,
        "confidence": 0.9,
        "clarify": "",
        "meta": False,
        "committed": False,
    }
    first = text.strip().lower().split(" ", 1)[0] if text.strip() else ""
    if text.strip().endswith("?") and first in META_OPENERS:
        return {**base, "action": "other", "meta": True}
    if not words:
        return {**base, "action": "other", "confidence": 0.2, "clarify": "What do you want to do?"}
    if words & MOVE_WORDS:
        best, score = None, 0
        for x in scene.get("exits", []):
            names = (_words(x["name"]) | _words(x["destination"]) | _words(x["to"].replace("_", " "))) - STOP
            overlap = len(words & names)
            if overlap > score:
                best, score = x["to"], overlap
        if best:
            return {**base, "action": "move", "targets": [best]}
    for intent in scene.get("intents", []):
        if set(intent.split("_")) <= words:
            return {**base, "action": intent, "risk": "medium"}
    npcs = [n["id"] for n in scene.get("npcs_here", []) if _words(n["name"]) & words]
    if words & TALK_WORDS:
        return {**base, "action": "talk", "targets": npcs or [n["id"] for n in scene.get("npcs_here", [])][:1]}
    if words & LOOK_WORDS:
        return {**base, "action": "look"}
    return {**base, "action": "other", "risk": "none"}


def fake_narrator(call: ResolvedCall) -> dict | None:
    p = _packet(call)
    if not p:
        return None
    loc = p.get("location", {})
    intent = p.get("intent") or {}
    action = intent.get("action", "other")
    text_in = p.get("player_input", "")
    words = _words(text_in)
    mech = " ".join(p.get("mechanics", []))
    failed = "failure" in mech
    beats: list[dict] = []
    lines: list[str] = []
    if p.get("ending"):
        return {"text": "The story is over.", "beats": []}
    if p.get("out_of_game_question"):  # H11: answer as the GM; nothing in the world changes
        return {
            "text": "GM: [fake] Good question. You won't know for sure until you try.",
            "beats": [{"type": "move_to", "node": "nowhere"}],
        }  # refused by the harness, on purpose
    if not text_in:
        lines.append(f"[fake] You stand in {loc.get('name', 'the dark')}. {loc.get('description', {}).get('text', '')}")
    elif not intent and (
        dest := next(
            (x["to"] for x in loc.get("exits", []) if x["name"].lower() in text_in.lower() and x.get("open")), None
        )
    ):
        lines.append(f"[fake] You head for {dest.replace('_', ' ')}.")  # a choice button, no intent
        beats.append({"type": "move_to", "node": dest})
    elif action == "move" and intent.get("targets"):
        dest = intent["targets"][0]
        name = next((x["name"] for x in loc.get("exits", []) if x["to"] == dest), dest)
        lines.append(f"[fake] You take the way marked '{name}'.")
        beats.append({"type": "move_to", "node": dest})
    else:
        lines.append(f"[fake] You try: {text_in}." + (f" ({mech})" if mech else ""))
        foes = [n for n in p.get("npcs_here", []) if n.get("noticed") and n.get("status") != "dead"]
        if action == "attack" and foes and not failed:
            beats.append({"type": "npc_harm", "npc": foes[0]["id"], "damage": "1d10", "lethal": True})
            lines.append("You land a blow.")
        elif action == "attack" and foes:
            lines.append("They twist away.")
        elif not failed:
            unnoticed = [n["description"] for n in p.get("npcs_here", []) if not n.get("noticed")]
            hidden = unnoticed + [c for c in p.get("clues_here", []) if not c["found"]]
            hidden_details = [
                d for d in loc.get("details", []) if d.get("visibility") == "discoverable" and not d.get("revealed")
            ]
            secrets = [
                s
                for n in p.get("npcs_here", [])
                for s in n.get("secrets", [])
                if s.get("visibility") == "discoverable" and not s.get("revealed")
            ]
            if action == "talk":
                for n in [n for n in p.get("npcs_here", []) if n.get("status") != "dead"]:
                    if n["id"] in intent.get("targets", []) or len(p.get("npcs_here", [])) == 1:
                        if n.get("noticed") and n.get("known_to_player") != "introduced":  # E12
                            beats.append({"type": "introduce_npc", "npc": n["id"]})
                        if "follow" in words and n.get("noticed") and not n.get("following"):  # E13
                            beats.append({"type": "npc_move", "npc": n["id"], "to": "follow", "task": "fake"})
                        beats.append(
                            {
                                "type": "npc_mood",
                                "npc": n["id"],
                                "attitude": "neutral" if n["attitude"] in ("hostile", "wary") else "friendly",
                            }
                        )
                        break
            target = (hidden + hidden_details + secrets)[:1]
            for t in target:
                beats.append({"type": "reveal", "target": t["id"]})
                lines.append(f"You find something: {t['text']}")
            for f in p.get("flags", []):
                if f["you_may_set"] and not f["value"] and set(f["id"].split("_")) <= words:
                    beats.append({"type": "set_flag", "flag": f["id"], "value": True})
                    lines.append("That does it.")  # never quote the flag's GM description
        else:
            lines.append("It doesn't go your way.")
    if "rule" in words and text_in:  # N11: an interpretation ruling, kept for the module
        topic = " ".join(w for w in WORD.findall(text_in.lower()) if w not in STOP and w != "rule")[:40]
        beats.append({"type": "ruling", "topic": topic, "text": f"[fake] ruled: {topic}", "interpretation": True})
    if "accept" in words and text_in:  # H13: an item handed over in prose with no gain_item (on purpose)
        thing = " ".join(w for w in WORD.findall(text_in.lower()) if w not in STOP and w != "accept")
        lines.append(f"Someone hands you a {thing}.")
    if words & {"rest", "wait"}:  # E11: a long pause
        beats.append({"type": "pass_time", "kind": "rest", "minutes": 60, "reason": "fake"})
    for it in (p.get("character") or {}).get("items", []):  # E14: an item used by name spends a use
        m = re.match(r"(.+?) \((\d+)/\d+ ", it["item"])
        if m and int(m.group(2)) > 0 and _words(m.group(1)) <= words:
            beats.append({"type": "use_item", "item": it["id"], "uses": 1, "reason": "fake"})
            break
    for c in p.get("stranded_clues", [])[:1]:  # N6: move a stranded clue to where the character is
        beats.append({"type": "relocate_clue", "clue": c["id"], "node": loc.get("id", ""), "npc": "", "reason": "fake"})
    exits = [x for x in loc.get("exits", []) if x.get("discovered")]  # never name an undiscovered way
    moved = next((b["node"] for b in beats if b["type"] == "move_to"), None)
    if moved:  # choices for the place being entered, from the exit's destination
        dest = next(x["destination"] for x in loc.get("exits", []) if x["to"] == moved)
        choices = ["Search the area"] + [f"Go to {name}" for name in dest["exits"]][:3]
    else:
        choices = ["Search the area"] + [f"Go to {x['name']}" for x in exits][:3]
    beats.append({"type": "offer_choices", "choices": choices})
    return {"text": " ".join(lines), "beats": beats}


HANDED = re.compile(r"hands you an? ([a-z ]+?)[.,]")


def fake_continuity(call: ResolvedCall) -> dict | None:
    """H13: catches an item handed over in prose with no gain_item, and a stranger's name in prose."""
    p = _packet(call)
    prose = p.get("prose", "")
    missed = []
    gained = any(b.get("type") == "gain_item" for b in p.get("beats_proposed", []))
    for m in HANDED.finditer(prose.lower()):
        if not gained:
            missed.append({"type": "gain_item", "npc": "", "target": "", "presence": "", "to": "", "item": "",
                           "name": m.group(1).strip().capitalize(), "qty": 1, "evidence": m.group(0)})  # fmt: skip
    named = [
        n["id"]
        for n in p.get("people_here", []) + p.get("people_elsewhere", [])
        if n.get("secret_name_unknown_to_character") and n["secret_name_unknown_to_character"] in prose
    ]
    return {"missed": missed, "named_too_soon": named}


FAKE_HANDLERS = {"intent_parser": fake_intent, "narrator": fake_narrator, "continuity_checker": fake_continuity}
