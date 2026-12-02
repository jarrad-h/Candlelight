"""E14: gear in use: uses from item stats, use/gain/lose beats, money (credits) through beats."""

from __future__ import annotations

from candlelight.engine.beats import apply_beats
from candlelight.engine.gear import add_item, item_label, uses_field
from candlelight.engine.view import player_view
from engine_helpers import created, make_world


def setup():
    w = make_world()
    s = created(w)
    s.character.items = []
    s.character.resources["credits"] = 50
    return w, s


def ok(outcomes):
    return [o.reason for o in outcomes if not o.ok]


def test_starting_uses_come_from_the_named_item_stat():
    w, s = setup()
    assert uses_field(w, "flare_pistol") == (3, "shots")
    assert uses_field(w, "hand_lamp") == (None, "")
    add_item(w, s.character, "flare_pistol", 2)
    add_item(w, s.character, "hand_lamp", 2)
    pistols = [i for i in s.character.items if i.id == "flare_pistol"]
    assert [p.uses for p in pistols] == [3, 3] and all(p.qty == 1 for p in pistols)  # one stack each
    assert [i.qty for i in s.character.items if i.id == "hand_lamp"] == [2]  # no uses: stacked
    assert item_label(w, pistols[0]) == "Flare pistol (3/3 shots)"


def test_shots_count_down_and_reload_up_to_full():
    w, s = setup()
    add_item(w, s.character, "flare_pistol")
    s, ev, out = apply_beats(w, s, [{"type": "use_item", "item": "flare_pistol", "uses": 2}])
    assert not ok(out) and s.character.items[0].uses == 1
    assert player_view(w, s).sheet.items[0] == "Flare pistol (1/3 shots, damage 1d10)"
    s, _, out = apply_beats(w, s, [{"type": "use_item", "item": "Flare pistol", "uses": 2}])  # by name
    assert ok(out) == ["'Flare pistol' has only 1 left"]
    s, _, out = apply_beats(w, s, [{"type": "use_item", "item": "flare_pistol", "uses": -5}])
    assert not ok(out) and s.character.items[0].uses == 3  # capped at full
    s, _, out = apply_beats(w, s, [{"type": "use_item", "item": "flare_pistol", "uses": -1}])
    assert ok(out) == ["'flare_pistol' is already full"]
    s, _, out = apply_beats(w, s, [{"type": "use_item", "item": "hand_lamp", "uses": 1}])
    assert "doesn't carry" in ok(out)[0]


def test_gain_buy_lose_and_money():
    w, s = setup()
    s, ev, out = apply_beats(
        w, s, [{"type": "gain_item", "item": "flare_pistol", "cost": 30, "reason": "from the quartermaster"}]
    )
    assert not ok(out) and s.character.resources["credits"] == 20
    assert any(e.kind == "adjust" and "Credits -30" in e.text for e in ev)
    s, _, out = apply_beats(w, s, [{"type": "gain_item", "item": "flare_pistol", "cost": 30}])
    assert ok(out) == ["not enough Credits: has 20, needs 30"] and s.character.resources["credits"] == 20
    s, _, out = apply_beats(w, s, [{"type": "gain_item", "item": "", "name": "Rusty flare gun", "uses": 1}])
    assert not ok(out) and any(i.id == "loose:rusty_flare_gun" and i.uses == 1 for i in s.character.items)
    s, _, out = apply_beats(w, s, [{"type": "gain_item", "item": "laser_cannon"}])
    assert "unknown item" in ok(out)[0]
    s, _, out = apply_beats(w, s, [{"type": "lose_item", "item": "flare_pistol", "qty": 2}])
    assert "carries 1" in ok(out)[0]
    s, _, out = apply_beats(w, s, [{"type": "lose_item", "item": "flare_pistol", "reason": "sold"}])
    assert not ok(out) and not any(i.id == "flare_pistol" for i in s.character.items)
    s, _, out = apply_beats(w, s, [{"type": "adjust_resource", "resource": "credits", "amount": 15}])
    assert not ok(out) and s.character.resources["credits"] == 35
    s, _, out = apply_beats(w, s, [{"type": "adjust_resource", "resource": "credits", "amount": -100}])
    assert "not enough" in ok(out)[0]
    s, _, out = apply_beats(w, s, [{"type": "adjust_resource", "resource": "health", "amount": 5}])
    assert "can't be adjusted directly" in ok(out)[0]
    credits = next(r for r in player_view(w, s).sheet.resources if r.id == "credits")
    assert credits.value == 35  # shown under Condition with the other resources


def test_trigger_effects_give_and_take_gear():
    from candlelight.data.module_graph import ModuleGraph, check_module_graph
    from candlelight.engine.game import settle
    from candlelight.engine.world import World

    w = make_world()
    raw = w.graph.model_dump()
    raw["flags"].append({"id": "locker_open", "description": "test", "initial": False})
    raw["triggers"].append(
        {
            "id": "locker_gear",
            "when": "flags.locker_open",
            "effects": [
                {"op": "gain_item", "target": "flare_pistol", "value": 1},
                {"op": "gain_item", "text": "Crew keycard", "value": 1},
                {"op": "lose_item", "target": "hand_lamp", "value": 1},
            ],
        }
    )
    graph = ModuleGraph.model_validate(raw)
    assert check_module_graph(graph, w.system) == []
    w2 = World(w.system, graph)
    s = created(w2)
    s.character.items = []
    add_item(w2, s.character, "hand_lamp")
    s.flags["locker_open"] = True
    events = []
    settle(w2, s, events)
    assert {i.id for i in s.character.items} == {"flare_pistol", "loose:crew_keycard"}
    assert [e.text for e in events if e.kind == "item"] == [
        "Gained Flare pistol",
        "Gained Crew keycard",
        "Lost Hand lamp",
    ]
    bad = raw | {"triggers": raw["triggers"] + [
        {"id": "t2", "when": "flags.locker_open", "effects": [{"op": "gain_item", "target": "laser", "value": 1}]}
    ]}  # fmt: skip
    assert any("unknown item 'laser'" in e for e in check_module_graph(ModuleGraph.model_validate(bad), w.system))
