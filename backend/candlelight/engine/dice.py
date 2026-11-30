"""E1, D3: the one seeded dice RNG. All randomness in a session goes through it.

A small splitmix64 generator whose whole state is one integer, so it is saved with the game
state (S1) and a replay from a save rolls exactly the same dice (S2). ``forced`` holds results
queued by the debug ``force-roll`` command (D3): the next roll returns the first of them.
Pure: no I/O, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from candlelight.data.expr import Dice, parse_dice

MASK = (1 << 64) - 1


def seed_state(seed: int) -> int:
    return seed & MASK


@dataclass
class RollResult:
    dice: str
    total: int
    faces: list[int]
    zero_based: bool = False
    forced: bool = False


@dataclass
class Rng:
    state: int
    forced: list[int] = field(default_factory=list)

    def next64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def randint(self, low: int, high: int) -> int:
        """Uniform in [low, high], unbiased (rejection sampling)."""
        span = high - low + 1
        if span <= 0:
            raise ValueError(f"empty range {low}..{high}")
        limit = (1 << 64) - ((1 << 64) % span)
        while True:
            v = self.next64()
            if v < limit:
                return low + v % span

    def face(self, sides: int, zero_based: bool) -> int:
        return self.randint(0, sides - 1) if zero_based else self.randint(1, sides)

    def roll(self, dice: str | Dice, zero_based: bool = False, use_forced: bool = True) -> RollResult:
        d = parse_dice(dice) if isinstance(dice, str) else dice
        text = dice if isinstance(dice, str) else f"{d.count}d{d.sides}"
        if use_forced and self.forced:
            value = self.forced.pop(0)
            return RollResult(text, value, [value], zero_based, forced=True)
        faces = [self.face(d.sides, zero_based) for _ in range(d.count)]
        return RollResult(text, sum(faces) * d.multiplier + d.modifier, faces, zero_based)
