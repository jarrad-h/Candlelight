"""Token estimates and US$ costs, from the prices in ``data/tiers/`` (K1)."""

from __future__ import annotations

import math

from candlelight.data.models import Tier
from candlelight.llm.types import Part, Usage

# Anthropic's published image-token rule: about width * height / 750 tokens per image.
IMAGE_PIXELS_PER_TOKEN = 750


def cost_usd(usage: Usage, tier: Tier, batch: bool) -> float:
    total = (
        usage.input_tokens * tier.input_usd_per_mtok
        + usage.output_tokens * tier.output_usd_per_mtok
        + usage.cache_read_tokens * tier.cache_read_usd_per_mtok
        + usage.cache_write_tokens * tier.cache_write_usd_per_mtok
    ) / 1_000_000
    return total * (tier.batch_discount if batch else 1.0)


def estimate_text_tokens(text: str, chars_per_token: float) -> int:
    return math.ceil(len(text) / chars_per_token) if text else 0


def estimate_image_tokens(width: int, height: int) -> int:
    return math.ceil(width * height / IMAGE_PIXELS_PER_TOKEN)


def estimate_input_tokens(system_text: str, parts: tuple[Part, ...], chars_per_token: float) -> int:
    total = estimate_text_tokens(system_text, chars_per_token)
    for p in parts:
        if p.text:
            total += estimate_text_tokens(p.text, chars_per_token)
        if p.image_size:
            total += estimate_image_tokens(*p.image_size)
    return total
