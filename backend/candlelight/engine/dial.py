"""E7, N4: the crunch dial's adjudication policy, in code. Values come from ``data/dial_presets``."""

from __future__ import annotations

from candlelight.data.models import RISK_LEVELS, DialPreset


def resolve_dial(system_default: str, module_override: str | None, player_choice: str | None, presets: set[str]) -> str:
    """System default, then module override, then the player's choice (unknown IDs are skipped)."""
    dial = system_default
    for candidate in (module_override, player_choice):
        if candidate and candidate in presets:
            dial = candidate
    return dial


def needs_roll(preset: DialPreset, risk: str) -> bool:
    """Roll when the intent's risk reaches the preset's ``roll_at_risk``; unknown risk counts as none."""
    level = RISK_LEVELS.index(risk) if risk in RISK_LEVELS else 0
    return level >= RISK_LEVELS.index(preset.roll_at_risk)


def clerk_needed(preset: DialPreset, mapped: bool, edge_case: bool) -> bool:
    if preset.rules_clerk == "never":
        return False
    if not mapped:
        return True
    return preset.rules_clerk == "unmapped_and_edge" and edge_case


def narrator_tier(preset: DialPreset, warned: bool, warn_tier: str) -> str:
    """The preset's tier; from the spend warning on, ``narrator_warn_tier`` from game.json (K2: Top
    step-ups stop). Set ``narrator_warn_tier`` to the cheapest tier any preset uses."""
    return warn_tier if warned else preset.narrator_tier
