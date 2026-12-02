"""Structured outputs of the game agents (H2, H4-H8, N2, N9).

Like the Codex outputs, every field is required and there are no unions, so the shapes stay
inside the structured-output limits; empty string / empty list / 0 mean "not set". The
Narrator is the exception: it streams prose and proposes beats as tool calls (N2), collected
into ``NarrationOutput``.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from candlelight.engine.beats import BEAT_TYPES

RISKS = ("none", "low", "medium", "high")


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: ClassVar[int] = 1


class IntentOutput(Out):
    """H4: what the player is trying to do."""

    action: str = Field(description="An intent ID from the action map, or move, look, talk, use, other")
    targets: list[str] = Field(description="Scene IDs (exit destination, NPC, item) the action aims at")
    approach: str = Field(description="How, in a few words")
    risk: Literal["none", "low", "medium", "high"]
    edge_case: bool = Field(description="True if the rules may not obviously cover this")
    confidence: float
    clarify: str = Field(description="A short question to ask the player if the intent is ambiguous, else empty")
    meta: bool = Field(description="True for an out-of-character question to the GM, not an action")
    committed: bool = Field(
        description="True only if, should this need a roll, the character can't back out (already mid-action)"
    )


class Citation(Out):
    book: str
    page: int


class RulingOutput(Out):
    """H5: how the rules resolve an action the action map does not cover."""

    mechanic: str = Field(description="Mechanic ID to run, or empty")
    target: str = Field(description="Check target: stats.<id> or saves.<id>, or empty")
    skill: str = Field(description="Skill ID that applies, or empty")
    advantage: int = Field(description="1, 0 or -1")
    explanation: str
    citation: Citation
    confidence: float


class LoreRanking(Out):
    """H6: which ledger entries matter for this scene, most relevant first."""

    keep: list[int] = Field(description="Ledger seq numbers to keep, most relevant first")


class JournalNote(Out):
    title: str
    text: str


class EntityNote(Out):
    entity: str = Field(description="ID of the node, NPC or item")
    note: str


class ScribeOutput(Out):
    """H8: new canon from the turn just played."""

    facts: list[str] = Field(description="New established facts, one short sentence each")
    journal: list[JournalNote]
    entities: list[EntityNote]


class FlavourOutput(Out):
    """N9: one line of in-world flavour for a creation step."""

    text: str


class NarrationOutput(Out):
    """N1, N2: streamed prose plus the beats proposed as tool calls (collected after the stream)."""

    text: str
    beats: list[dict]


class StatValue(Out):
    key: str
    value: int


class StatCheckOutput(Out):
    """C13: an NPC's compiled stat block re-read against its source page."""

    matches: bool = Field(description="true if the recorded numbers match the page")
    health: int = Field(description="Health as printed on the page; -1 if the page gives none")
    values: list[StatValue] = Field(description="Each stat as printed, by the recorded stat's key")
    note: str = Field(description="What differs, briefly, without quoting the book")
    confidence: float = Field(description="0 to 1")


GAME_OUTPUT_SCHEMAS: dict[str, type[BaseModel]] = {
    "intent": IntentOutput,
    "ruling": RulingOutput,
    "lore_ranking": LoreRanking,
    "scribe": ScribeOutput,
    "flavour": FlavourOutput,
    "narration": NarrationOutput,
    "stat_check": StatCheckOutput,
}
# Tool sets an agent can use instead of a structured output (agent field ``tools``).
TOOL_SETS: dict[str, dict[str, type[BaseModel]]] = {"beats": BEAT_TYPES}
