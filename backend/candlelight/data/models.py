"""Pydantic models for every tunable definition in ``data/`` (fields and defaults: data/README.md).

Unknown fields are errors (``extra="forbid"``), which catches typos in hand-edited JSON.
Cross-file references (agent -> tier, module -> system, ...) are checked by the loader.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from candlelight.data.module_graph import ModuleGraph
from candlelight.data.system_schema import SystemSchema


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str | None = Field(None, description="Optional; must match the file name if present")


class TimeKind(BaseModel):
    """E11: one kind of action's time cost, in in-game minutes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    minutes: int = Field(ge=0, description="Default cost")
    min: int = Field(ge=0, description="Least the Narrator may set")
    max: int = Field(ge=0, description="Most the Narrator may set")

    @model_validator(mode="after")
    def _ordered(self) -> TimeKind:
        if not self.min <= self.minutes <= self.max:
            raise ValueError("needs min <= minutes <= max")
        return self


def _default_kinds() -> dict[str, TimeKind]:
    k = TimeKind
    return {
        "move": k(minutes=5, min=1, max=60), "search": k(minutes=10, min=1, max=120),
        "talk": k(minutes=5, min=1, max=60), "fight": k(minutes=1, min=1, max=10),
        "rest": k(minutes=60, min=10, max=720), "repair": k(minutes=30, min=5, max=480),
        "other": k(minutes=5, min=0, max=60),
    }  # fmt: skip


class TimeCosts(BaseModel):
    """``data/time_costs.json`` (E11): the in-game clock. Each turn costs its action kind's default
    minutes; the Narrator's ``pass_time`` beat may set them within the kind's bounds."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kinds: dict[str, TimeKind] = Field(default_factory=_default_kinds)
    actions: dict[str, str] = Field(
        default_factory=lambda: {"move": "move", "look": "search", "talk": "talk", "use": "other", "other": "other"},
        description="Intent action -> kind; action-map intents not listed use default_kind",
    )
    default_kind: str = "other"
    timer_jitter: float = Field(0.25, ge=0, le=0.9, description="A fixed-minute timer varies by up to this fraction")
    timer_adjust_max: float = Field(
        0.5, ge=0, le=1, description="adjust_timer may move a firing by up to this fraction of its interval"
    )

    @model_validator(mode="after")
    def _known_kinds(self) -> TimeCosts:
        unknown = sorted({self.default_kind, *self.actions.values()} - set(self.kinds))
        if unknown:
            raise ValueError(f"unknown time kind(s) {unknown}; known: {', '.join(sorted(self.kinds))}")
        return self

    def kind_for(self, action: str | None) -> str:
        return self.actions.get(action or "", self.default_kind)


class GameSettings(BaseModel):
    """``data/game.json``. ``mods/game.json`` overrides only the fields it lists."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    spend_cap_usd: float = Field(5.00, gt=0)
    spend_warn_usd: float = Field(3.50, gt=0)
    ingest_cap_usd: float = Field(10.00, gt=0)
    codex_blank_page_chars: int = Field(40, ge=0)
    codex_image_below_chars: int = Field(400, ge=0)
    codex_image_max_edge_px: int = Field(1568, ge=200)
    codex_flag_below_confidence: float = Field(0.7, ge=0, le=1)
    codex_rules_chunk_chars: int = Field(1200, ge=200)
    codex_compile_repairs: int = Field(1, ge=0)
    codex_second_pass_types: list[str] = Field(
        default_factory=lambda: ["stat_block", "table", "npc", "location", "map"],
        description="C4: module page types the numbers-only second pass re-reads",
    )
    codex_clue_paths: int = Field(3, ge=1, description="C9: clues each conclusion should have")
    verify_on_intents: list[str] = Field(
        default_factory=lambda: ["attack", "shoot", "melee", "fight", "grapple", "ranged_attack", "melee_attack"],
        description="C13: action-map intents that make the NPCs they target matter (hit or miss)",
    )

    @field_validator("codex_second_pass_types")
    @classmethod
    def _page_types(cls, v: list[str]) -> list[str]:
        from candlelight.codex.records import PAGE_TYPES  # local: the codex imports data models

        unknown = [t for t in v if t not in PAGE_TYPES]
        if unknown:
            raise ValueError(f"unknown page type(s) {unknown}; known: {', '.join(PAGE_TYPES)}")
        return v

    estimate_chars_per_token: float = Field(4.0, gt=0)
    batch_poll_seconds: int = Field(30, ge=1)
    batch_timeout_seconds: int = Field(86400, ge=60)
    fake_responses_dir: str = "backend/tests/fixtures/fake_responses"
    narrator_warn_tier: str = Field("mid", description="Narrator tier once the spend warning is reached (K2)")
    intent_clarify_below: float = Field(0.4, ge=0, le=1, description="Ask the player below this intent confidence (H4)")
    packet_recent_turns: int = Field(4, ge=0, description="Recent narrations included in the scene packet (H6)")
    packet_ledger_facts: int = Field(30, ge=0, description="Most ledger entries considered for a packet (H6)")
    lorekeeper_min_candidates: int = Field(8, ge=1, description="Lorekeeper ranks only from this many candidates (H6)")
    scribe_max_facts: int = Field(5, ge=0, description="Most new ledger facts the Scribe may add per turn (H8)")
    creation_guide: bool = Field(True, description="Ask the Creation Guide for flavour per step (N9)")
    player_input_max_chars: int = Field(500, ge=20, description="Longest free-text action accepted (H4)")
    scribe_max_journal: int = Field(3, ge=0, description="Most journal entries the Scribe adds per turn (H8)")
    scribe_max_entities: int = Field(5, ge=0, description="Most entity notes the Scribe adds per turn (H8)")
    verify_min_confidence: float = Field(
        0.8, ge=0, le=1, description="C13: a stat re-read below this confidence is listed but not applied"
    )
    packet_precedents: int = Field(5, ge=0, description="Most precedents in a Narrator packet (N5)")
    rules_index_hits: int = Field(3, ge=0, description="Rules-index passages given to the Rules Clerk (H5)")
    continuity_check: bool = Field(
        True, description="H13: a Small check after the prose adds beats the Narrator missed"
    )
    item_uses_fields: list[str] = Field(
        default_factory=lambda: ["shots", "ammo", "rounds", "uses", "charges"],
        description="E14: item stats (case-insensitive) whose leading number is the item's starting uses",
    )
    npc_impressions: dict[str, str] = Field(
        default_factory=lambda: {
            "hostile": "seems hostile",
            "wary": "seems wary",
            "neutral": "seems indifferent",
            "friendly": "seems friendly",
            "allied": "seems to be on your side",
        },
        description="E12: how an engaged NPC's attitude reads to the player (other attitudes: 'seems <attitude>')",
    )
    npc_stranger: str = Field("a stranger", description="E12: a seen NPC with no compiled descriptor")
    npc_remote_stranger: str = Field(
        "a voice on the comms", description="E15: an NPC in remote contact the character hasn't met"
    )
    currency_resource: str = Field("credits", description="E14: the resource gain_item costs are paid from")
    narrator_resources: list[str] = Field(
        default_factory=lambda: ["credits"],
        description="E14: resources the Narrator may change directly with adjust_resource (pay, bribes)",
    )

    @model_validator(mode="after")
    def _warn_below_cap(self) -> GameSettings:
        if self.spend_warn_usd >= self.spend_cap_usd:
            raise ValueError("spend_warn_usd must be below spend_cap_usd")
        return self


class Tier(Definition):
    """``data/tiers/<id>.json`` (H1): the model behind a tier, and its prices for the cost log."""

    provider: Literal["anthropic", "gemini"]
    model: str = Field(min_length=1)
    input_usd_per_mtok: float = Field(ge=0)
    output_usd_per_mtok: float = Field(ge=0)
    cache_read_usd_per_mtok: float = Field(ge=0)
    cache_write_usd_per_mtok: float = Field(ge=0)
    batch_discount: float = Field(0.5, gt=0, le=1, description="Price multiplier for Batch API calls")


class Escalation(BaseModel):
    """H7 (used from m2): retry at ``to_tier`` on low confidence or repeated schema failures."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    to_tier: str | None = None
    min_confidence: float = Field(0.0, ge=0, le=1)
    max_schema_failures: int = Field(2, ge=1)


class Agent(Definition):
    """``data/agents/<id>.json`` (H2)."""

    tier: str
    prompt: str = Field(description="Path under prompts/")
    input_budget_tokens: int = Field(gt=0)
    output_budget_tokens: int = Field(gt=0, description="max_tokens sent with the call (thinking included)")
    estimate_output_tokens: int = Field(gt=0, description="Typical output, used by cost estimates")
    output_schema: str
    task_prompt: str | None = Field(
        None,
        description="Prompt file sent first in the user content, after the "
        "cached prefix (lets agents share one cached system prompt)",
    )
    skills: list[str] = Field(
        default_factory=list,
        description="Prompt files under prompts/ appended to the system prompt, inside the cached prefix "
        "(e.g. the Narrator's game-mastering craft)",
    )
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    batch: bool = Field(False, description="Send through the Batch API (K5)")
    tools: str | None = Field(None, description="Tool set ID (e.g. 'beats'): stream prose and collect tool calls (N2)")
    escalation: Escalation = Field(default_factory=Escalation)


RISK_LEVELS = ("none", "low", "medium", "high")


class DialPreset(Definition):
    """``data/dial_presets/<id>.json`` (E7, N3, N4): the crunch dial's adjudication policy."""

    name: str
    description: str = ""
    roll_at_risk: Literal["low", "medium", "high"] = Field(
        "medium", description="Lowest risk (from the Intent Parser) that calls for a roll"
    )
    rules_clerk: Literal["unmapped_and_edge", "unmapped", "never"] = Field(
        "unmapped", description="When the Rules Clerk runs (H5); 'never' = the Narrator rules, logged as a precedent"
    )
    narrator_tier: str = Field("mid", description="Tier the Narrator runs at with this setting (N4)")
    narrative_weight: str = Field("", description="One line for the Narrator prompt about how much story vs rules")


class Theme(Definition):
    """``data/themes/<id>.json`` (V8; visual fields arrive in m5)."""

    name: str
    description: str = ""


class StyleBible(Definition):
    """``data/style_bibles/<id>.json`` (A2; fields arrive in m6)."""

    name: str
    description: str = ""


class Scenario(Definition):
    """``data/scenarios/<id>.json``: hand-written test content: a system schema and a module graph (m2)."""

    name: str
    description: str = ""
    system: SystemSchema
    module: ModuleGraph


class Book(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    title: str
    file: str = Field(min_length=1, description="File name under the manifest's sources_dir")
    role: Literal["core_rules", "tables", "gm_guide", "creation_sheet", "module"]
    use: bool = Field(True, description="false = listed for the record but not ingested")


class SourceManifest(Definition):
    """``data/sources/<id>.json`` (C14): which books make up a system or module. File names only."""

    name: str
    kind: Literal["system", "module"]
    system: str | None = Field(None, description="For modules: the system manifest ID")
    sources_dir: str = "library/sources"
    books: list[Book] = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> SourceManifest:
        ids = [b.id for b in self.books]
        if len(ids) != len(set(ids)):
            raise ValueError("books: duplicate book id")
        if self.kind == "module" and not self.system:
            raise ValueError("system: a module manifest must name its system manifest")
        if self.kind == "system" and self.system:
            raise ValueError("system: only module manifests name a system")
        return self


DEFINITION_TYPES: dict[str, type[Definition]] = {
    "tiers": Tier,
    "agents": Agent,
    "dial_presets": DialPreset,
    "themes": Theme,
    "style_bibles": StyleBible,
    "scenarios": Scenario,
    "sources": SourceManifest,
}
