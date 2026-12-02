"""E14: gear in use. Items carry quantities and, when the system's item lists a uses stat (a
field named in ``game.json`` ``item_uses_fields``, e.g. "shots"), a count of uses. An item with
uses is held one per stack, so each pistol keeps its own shots; other items stack. Pure.
"""

from __future__ import annotations

import re

from candlelight.engine.state import CharacterSheet, ItemStack
from candlelight.engine.world import World

LEADING_INT = re.compile(r"\s*(\d+)")
SLUG = re.compile(r"[^a-z0-9]+")


def loose_id(name: str) -> str:
    """V9: an item not in the system's item list is kept by name as ``loose:<slug>``."""
    return "loose:" + (SLUG.sub("_", name.lower()).strip("_") or "item")


def uses_field(world: World, item_id: str) -> tuple[int | None, str]:
    """(starting uses, the field's name) from the item's stats, or (None, "") if it has none."""
    item = world.item_defs.get(item_id)
    if item is None:
        return None, ""
    wanted = [f.lower() for f in world.settings.item_uses_fields]
    for f in item.fields:
        if f.key.strip().lower() in wanted:
            m = LEADING_INT.match(f.value)
            if m:
                return int(m.group(1)), f.key.strip().lower()
    return None, ""


def item_name(world: World, stack: ItemStack) -> str:
    item = world.item_defs.get(stack.id)
    return item.name if item else (stack.name or stack.id)


def item_label(world: World, stack: ItemStack, with_stats: bool = False) -> str:
    """'Flare pistol (2/3 shots)', 'Ration x3'; ``with_stats`` adds the item's other stats."""
    label = item_name(world, stack)
    if stack.qty != 1:
        label += f" x{stack.qty}"
    extra = []
    if stack.uses is not None:
        _, key = uses_field(world, stack.id)
        extra.append(f"{stack.uses}/{stack.max_uses} {key or 'uses'}" if stack.max_uses else f"{stack.uses} uses")
    item = world.item_defs.get(stack.id)
    if with_stats and item:
        _, key = uses_field(world, stack.id)
        extra += [f"{f.key} {f.value}" for f in item.fields if f.key.strip().lower() != key]
    return label + (f" ({', '.join(extra)})" if extra else "")


def add_item(
    world: World, sheet: CharacterSheet, item_id: str, qty: int = 1, name: str = "", uses: int | None = None
) -> None:
    """Into the sheet. ``uses`` overrides the starting uses (a half-empty pistol, a loose flare gun)."""
    start, _ = uses_field(world, item_id)
    count = uses if uses is not None else start
    if count is None:
        stack = next((s for s in sheet.items if s.id == item_id and s.uses is None), None)
        if stack is None:
            sheet.items.append(ItemStack(id=item_id, qty=qty, name=name))
        else:
            stack.qty += qty
        return
    top = start if start is not None else count
    for _ in range(qty):
        sheet.items.append(ItemStack(id=item_id, name=name, uses=count, max_uses=max(top, count)))


def held(sheet: CharacterSheet, item_id: str) -> int:
    return sum(s.qty for s in sheet.items if s.id == item_id)


def remove_item(sheet: CharacterSheet, item_id: str, qty: int) -> None:
    """Remove ``qty`` (callers check the character holds that many). Emptier stacks go first."""
    left = qty
    for s in sorted((s for s in sheet.items if s.id == item_id), key=lambda s: s.uses or 0):
        take = min(s.qty, left)
        s.qty -= take
        left -= take
        if left == 0:
            break
    sheet.items = [s for s in sheet.items if s.qty > 0]


def find_by_name(world: World, sheet: CharacterSheet, ref: str) -> str | None:
    """An item the character holds, by ID or (case-insensitive) name."""
    for s in sheet.items:
        if s.id == ref or item_name(world, s).lower() == ref.strip().lower():
            return s.id
    return None
