"""E5, E8: game state and the canon ledger, as plain serialisable models.

The engine owns all of it: models only propose beats, which ``beats.py`` validates and
applies. Every engine function takes a state and returns a new one (``model_copy(deep=True)``
first), so saves (S1) are just ``state.model_dump_json()``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.data.module_graph import KNOWLEDGE_ORDER, Knowledge


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemStack(Model):
    id: str
    qty: int = 1
    name: str = ""  # V9 loose gear: an item not in the system's item list ("loose:<slug>" IDs)
    uses: int | None = None  # E14: shots, charges, ... left (None = the item has no uses)
    max_uses: int | None = None


class CharacterSheet(Model):
    name: str = ""
    stats: dict[str, int] = Field(default_factory=dict)
    saves: dict[str, int] = Field(default_factory=dict)
    resources: dict[str, int] = Field(default_factory=dict)
    skills: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    items: list[ItemStack] = Field(default_factory=list)
    choices: dict[str, list[str]] = Field(default_factory=dict, description="Creation step -> chosen option IDs")
    fields: dict[str, str] = Field(default_factory=dict, description="Free sheet fields (table results, notes)")


class ClueMove(Model):
    """N6: where a clue now is after the plan broke (exactly one of node or npc)."""

    node: str | None = None
    npc: str | None = None


class NpcState(Model):
    node: str | None
    attitude: str
    alive: bool = True
    health: int | None = None  # from the NPC's stat block; None = no stat block (E10)
    status: Literal["ok", "hurt", "down", "dead"] = "ok"
    known: Literal["unseen", "heard_of", "seen", "introduced"] = "unseen"  # E12 (heard_of reserved, E15)
    presence: Literal["visible", "obscured", "hiding", "remote"] | None = None  # E15; None = from description
    engaged: bool = False  # E12: dealt with them; their attitude shows as an impression
    following: bool = False  # E13: moves with the character
    task: str = ""  # E13, GM only: what they are doing now


LedgerKind = Literal["fact", "precedent", "reveal", "relocation", "ruling", "event"]


class LedgerEntry(Model):
    """E8: append-only. ``topic`` groups precedents so later rulings can find them (N5)."""

    seq: int
    turn: int
    kind: LedgerKind
    text: str
    refs: list[str] = Field(default_factory=list)
    topic: str = ""


class JournalEntry(Model):
    """H8: a journal line written by the Scribe (shown to the player from m5, V6)."""

    turn: int
    title: str
    text: str


class Choice(Model):
    """A button offered to the player. ``roll`` choices resolve the pending check."""

    id: str
    label: str
    kind: Literal["action", "roll"] = "action"


class PendingCheck(Model):
    """H12: a roll waiting for the player's Roll button. From the Narrator (``request_check``) or
    from the action map (``source == "action"``: the turn stopped before narration). A mechanic
    roll has ``mechanic`` set and no target. ``committed``: the character can't back out."""

    resolution: str
    target: str = Field("", description="Expression, e.g. stats.reflex; empty for a mechanic")
    target_label: str
    skill: str | None = None
    advantage: int = 0
    reason: str = ""
    intent: str = ""
    mechanic: str | None = None
    committed: bool = False
    source: Literal["narrator", "action"] = "narrator"
    player_text: str = Field("", description="The action that called for the roll (source action)")
    intent_data: dict = Field(default_factory=dict, description="The parsed intent, for the narration")


class CreationProgress(Model):
    step: int = 0
    log: list[str] = Field(default_factory=list)


class GameState(Model):
    version: int = 1
    system: str
    module: str
    dial: str
    turn: int = 0
    rng_state: int
    forced_rolls: list[int] = Field(default_factory=list)
    character: CharacterSheet = Field(default_factory=CharacterSheet)
    creation: CreationProgress | None = Field(default_factory=CreationProgress)
    node: str
    knowledge: dict[str, Knowledge] = Field(default_factory=dict)
    revealed: list[str] = Field(default_factory=list)
    clues_found: list[str] = Field(default_factory=list)
    clue_moves: dict[str, ClueMove] = Field(default_factory=dict, description="N6: relocated clues")
    verified_npcs: list[str] = Field(default_factory=list, description="C13: stat blocks re-read this session")
    flags: dict[str, bool | int | str] = Field(default_factory=dict)
    npcs: dict[str, NpcState] = Field(default_factory=dict)
    hazards_fired: list[str] = Field(default_factory=list)
    timers: dict[str, int] = Field(default_factory=dict, description="Turns counted (turn timers)")
    clock: int = Field(0, description="E11: in-game minutes since the session started")
    turn_minutes: int | None = Field(None, description="E11: this turn's minutes, set by a pass_time beat")
    timer_elapsed: dict[str, int] = Field(default_factory=dict, description="E11: minutes counted (minute timers)")
    timer_interval: dict[str, int] = Field(default_factory=dict, description="E11: this cycle's rolled interval")
    timer_shift: dict[str, int] = Field(default_factory=dict, description="E11: adjust_timer shift this cycle")
    triggers_fired: list[str] = Field(default_factory=list)
    choices: list[Choice] = Field(default_factory=list)
    pending_check: PendingCheck | None = None
    ledger: list[LedgerEntry] = Field(default_factory=list)
    journal: list[JournalEntry] = Field(default_factory=list)
    ending: str | None = None

    def raise_knowledge(self, node: str, level: Knowledge) -> None:
        """Knowledge only moves forward (unknown → rumoured → known → visited → cleared)."""
        current = self.knowledge.get(node, "unknown")
        if KNOWLEDGE_ORDER.index(level) > KNOWLEDGE_ORDER.index(current):
            self.knowledge[node] = level

    def log(self, kind: LedgerKind, text: str, refs: list[str] | None = None, topic: str = "") -> LedgerEntry:
        entry = LedgerEntry(
            seq=len(self.ledger) + 1, turn=self.turn, kind=kind, text=text, refs=refs or [], topic=topic
        )
        self.ledger.append(entry)
        return entry


class Event(Model):
    """Something the engine did this turn, for narration, the UI roll log and the turn log."""

    kind: Literal[
        "roll",
        "check",
        "table",
        "adjust",
        "set",
        "condition",
        "note",
        "move",
        "reveal",
        "flag",
        "npc",
        "hazard",
        "timer",
        "trigger",
        "ending",
        "choices",
        "pending_check",
        "ruling",
        "relocation",
        "item",
        "error",
    ]
    text: str
    data: dict = Field(default_factory=dict)
