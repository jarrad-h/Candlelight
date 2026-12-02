"""E2: resolve a check or save from the compiled schema's resolution procedure. Pure.

Supports roll-under / roll-over (with or without equality), advantage and disadvantage
(roll ``advantage_dice`` dice, keep the best or worst), automatic success / failure faces and
criticals (``doubles``, ``natural_max``, ``natural_min``, ``natural_extremes``). A forced roll
(D3) replaces the whole roll, advantage included.
"""

from __future__ import annotations

from pydantic import BaseModel

from candlelight.data.expr import parse_dice
from candlelight.data.system_schema import Resolution
from candlelight.engine.dice import Rng
from candlelight.engine.evaluate import Lookup, evaluate_int


class CheckResult(BaseModel):
    resolution: str
    roll: int
    rolls: list[int]
    target: int
    success: bool
    critical: bool
    advantage: int = 0
    forced: bool = False
    base: int | None = None  # the stat/save value before the skill bonus (player checks)
    bonus: int = 0

    def roll_text(self) -> str:
        """'rolled 12', or with advantage 'rolled 67 and 12 with advantage, kept 12'."""
        if self.forced:
            return f"rolled {self.roll} (forced)"
        if len(self.rolls) > 1:
            mode = "advantage" if self.advantage > 0 else "disadvantage"
            return f"rolled {' and '.join(str(r) for r in self.rolls)} with {mode}, kept {self.roll}"
        return f"rolled {self.roll}"

    @property
    def outcome(self) -> str:
        if self.success:
            return "critical success" if self.critical else "success"
        return "critical failure" if self.critical else "failure"


def is_double(value: int, sides: int) -> bool:
    if sides < 100:
        return False
    v = value % 100
    return v // 10 == v % 10


def judge(res: Resolution, roll: int, target: int) -> tuple[bool, bool]:
    """(success, critical) for one die result."""
    dice = parse_dice(res.die)
    lo, hi = dice.value_range(res.zero_based)
    if roll in res.auto_success:
        success = True
    elif roll in res.auto_failure:
        success = False
    else:
        success = {
            "roll_under": roll < target,
            "roll_under_or_equal": roll <= target,
            "roll_over": roll > target,
            "roll_over_or_equal": roll >= target,
        }[res.method]
    critical = {
        "none": False,
        "doubles": is_double(roll, dice.sides),
        "natural_max": roll == hi,
        "natural_min": roll == lo,
        "natural_extremes": roll in (lo, hi),
    }[res.critical]
    return success, critical


def _rank(res: Resolution, roll: int, success: bool, critical: bool) -> tuple[int, int]:
    tier = (2 if critical else 1) if success else (-1 if critical else 0)
    under = res.method.startswith("roll_under")
    return tier, -roll if under else roll


def resolve_check(
    rng: Rng, res: Resolution, target_value: int, bonus: int, advantage: int, lookup: Lookup
) -> CheckResult:
    """``advantage`` > 0 keeps the best of ``advantage_dice`` rolls, < 0 the worst."""

    def names(path: tuple[str, ...]) -> float:
        if path == ("input", "target"):
            return target_value
        if path == ("input", "bonus"):
            return bonus
        return lookup(path)

    target = evaluate_int(res.target, names)
    if rng.forced:
        roll = rng.roll(res.die, res.zero_based).total
        success, critical = judge(res, roll, target)
        return CheckResult(
            resolution=res.id,
            roll=roll,
            rolls=[roll],
            target=target,
            success=success,
            critical=critical,
            advantage=advantage,
            forced=True,
        )
    # Advantage means rolling more than one die, whatever the compiled schema says (playtest
    # 2026-12-02: a compile with advantage_dice 1 rolled one die labelled "with advantage").
    count = max(2, res.advantage_dice) if advantage else 1
    rolls = [rng.roll(res.die, res.zero_based, use_forced=False).total for _ in range(count)]
    judged = [(r, *judge(res, r, target)) for r in rolls]
    ranked = sorted(judged, key=lambda j: _rank(res, *j), reverse=advantage >= 0)
    roll, success, critical = ranked[0]
    return CheckResult(
        resolution=res.id,
        roll=roll,
        rolls=rolls,
        target=target,
        success=success,
        critical=critical,
        advantage=advantage,
    )
