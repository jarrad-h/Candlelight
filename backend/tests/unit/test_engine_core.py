"""E1-E3, E5 and the module graph format: dice, resolution, mechanics, graph validation."""

from __future__ import annotations

import json

import pytest
from candlelight.data.module_graph import ModuleGraph, check_module_graph
from candlelight.data.system_schema import Resolution, SystemSchema
from candlelight.engine.dice import Rng
from candlelight.engine.mechanics import check, resource_max, run_mechanic
from candlelight.engine.resolve import is_double, judge, resolve_check
from candlelight.engine.state import CharacterSheet
from candlelight.engine.world import World
from conftest import REPO

RAW = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())


@pytest.fixture
def world() -> World:
    return World(SystemSchema.model_validate(RAW["system"]), ModuleGraph.model_validate(RAW["module"]))


@pytest.fixture
def sheet() -> CharacterSheet:
    return CharacterSheet(
        name="Test",
        stats={"grit": 40, "wits": 35, "reflex": 30},
        saves={"nerve": 30, "body": 25},
        resources={"health": 14, "strain": 2},
    )


def res(**kw) -> Resolution:
    base = dict(
        id="check",
        name="Check",
        die="d100",
        zero_based=True,
        method="roll_under_or_equal",
        target="input.target + input.bonus",
        critical="doubles",
        auto_failure=[99],
    )
    return Resolution(**{**base, **kw})


# --- E1 dice ---


def test_rng_is_deterministic_and_state_round_trips():
    a, b = Rng(42), Rng(42)
    assert [a.randint(1, 100) for _ in range(20)] == [b.randint(1, 100) for _ in range(20)]
    saved = a.state
    first = [a.randint(0, 99) for _ in range(5)]
    assert [Rng(saved).randint(0, 99) for _ in range(1)] == first[:1]


def test_rng_ranges_and_zero_based():
    rng = Rng(7)
    faces = {rng.roll("d100", zero_based=True).total for _ in range(3000)}
    assert min(faces) == 0 and max(faces) == 99
    rolls = [rng.roll("2d10x10+5").total for _ in range(500)]
    assert all(25 <= r <= 205 and (r - 5) % 10 == 0 for r in rolls)


def test_forced_roll_is_used_once():
    rng = Rng(1, forced=[5])
    assert rng.roll("d100", True).forced and rng.forced == []
    assert not rng.roll("d100", True).forced


# --- E2 resolution ---


def test_doubles_on_zero_based_percentile():
    assert is_double(0, 100) and is_double(55, 100) and not is_double(56, 100) and not is_double(5, 20)


@pytest.mark.parametrize(
    ("roll", "target", "expect"),
    [
        (5, 40, (True, False)),  # plain success
        (44, 40, (False, True)),  # doubles over target: critical failure
        (33, 40, (True, True)),  # doubles under: critical success
        (40, 40, (True, False)),  # roll-under-or-equal
        (99, 120, (False, True)),  # auto failure (and doubles)
    ],
)
def test_judge(roll, target, expect):
    assert judge(res(), roll, target) == expect


def test_roll_under_strict_and_roll_over():
    assert judge(res(method="roll_under", critical="none"), 40, 40) == (False, False)
    over = res(die="d20", zero_based=False, method="roll_over_or_equal", critical="natural_extremes", auto_failure=[])
    assert judge(over, 20, 15) == (True, True) and judge(over, 1, 15) == (False, True)


def test_advantage_keeps_best_and_disadvantage_worst():
    r = res()
    found_adv = found_dis = False
    for seed in range(200):
        a = resolve_check(Rng(seed), r, 50, 0, 1, lambda p: 0)
        d = resolve_check(Rng(seed), r, 50, 0, -1, lambda p: 0)
        assert len(a.rolls) == 2 and a.rolls == d.rolls
        if any(x <= 50 for x in a.rolls):
            assert a.success
            found_adv = True
        if any(x > 50 for x in d.rolls):
            assert not d.success
            found_dis = True
    assert found_adv and found_dis


def test_advantage_rolls_two_dice_even_if_the_schema_says_one():
    """Playtest 2026-12-02: a compiled resolution with advantage_dice 1 showed one die "with advantage"."""
    r = res(advantage_dice=1)
    a = resolve_check(Rng(5), r, 50, 0, 1, lambda p: 0)
    assert len(a.rolls) == 2 and "with advantage, kept" in a.roll_text()
    assert len(resolve_check(Rng(5), r, 50, 0, 0, lambda p: 0).rolls) == 1


def test_forced_check_and_skill_bonus(world, sheet):
    rng = Rng(3, forced=[5])
    r = check(rng, world, sheet, "check", "stats.reflex")
    assert r.forced and r.roll == 5 and r.target == 30 and r.success
    sheet.skills.append("rigging")
    r2 = check(Rng(3, forced=[38]), world, sheet, "check", "stats.reflex", skill="rigging")
    assert r2.target == 40 and r2.success
    r3 = check(Rng(3, forced=[38]), world, sheet, "check", "stats.reflex", skill="demolitions")  # not trained
    assert r3.target == 30 and not r3.success


# --- E3 mechanics ---


def test_take_damage_clamps_and_applies_down(world, sheet):
    new, events = run_mechanic(Rng(1), world, sheet, "take_damage", {"damage": 5})
    assert new.resources["health"] == 9 and sheet.resources["health"] == 14  # pure: input untouched
    new, events = run_mechanic(Rng(1), world, new, "take_damage", {"damage": 50})
    assert new.resources["health"] == 0 and "down" in new.conditions
    assert any(e.kind == "condition" for e in events)


def test_strain_check_failure_adds_strain_and_rolls_table(world, sheet):
    rng = Rng(9, forced=[90])  # nerve 30: forced 90 fails
    new, events = run_mechanic(rng, world, sheet, "strain_check")
    assert new.resources["strain"] == 3
    table = next(e for e in events if e.kind == "table")
    assert table.data["table"] == "shaken" and 1 <= table.data["roll"] <= 10


def test_strain_check_success_changes_nothing(world, sheet):
    new, events = run_mechanic(Rng(9, forced=[10]), world, sheet, "strain_check")
    assert new.resources == sheet.resources and not any(e.kind == "table" for e in events)


def test_resource_max_from_expression(world, sheet):
    assert resource_max(world, sheet, "health") == 14
    assert resource_max(world, sheet, "strain") == 20


# --- module graph v1 ---


def test_homebrew_graph_is_valid(world):
    assert check_module_graph(world.graph, world.system, {"balanced", "crunchy", "story"}) == []
    assert len(world.graph.nodes) == 5 and len(world.graph.npcs) == 2 and len(world.graph.clues) == 3


def test_graph_errors_name_the_problem(world):
    raw = json.loads(json.dumps(RAW["module"]))
    raw["nodes"][0]["exits"][0]["to"] = "nowhere"
    raw["clues"][0]["points_to"] = "nothing"
    raw["clues"][1]["fact"]["visibility"] = "known"
    raw["nodes"][3]["hazards"][0]["inputs"] = {}
    raw["triggers"][0]["when"] = "flags.missing"
    raw["npcs"][0]["start_attitude"] = "giddy"
    errors = check_module_graph(ModuleGraph.model_validate(raw), world.system)
    text = "\n".join(errors)
    for expected in (
        "exit to unknown node 'nowhere'",
        "unknown conclusion 'nothing'",
        "must be discoverable",
        "inputs [] != mechanic inputs ['damage']",
        "unknown flags entry in 'flags.missing'",
        "start_attitude 'giddy'",
    ):
        assert expected in text, (expected, text)


def test_gm_only_reveals_and_ending_texts_are_rejected(world):
    raw = json.loads(json.dumps(RAW["module"]))
    raw["triggers"][0]["effects"].append({"op": "reveal", "target": "varga_motive"})
    raw["endings"][0]["text"]["visibility"] = "gm_only"
    text = "\n".join(check_module_graph(ModuleGraph.model_validate(raw), world.system))
    assert "can't reveal gm_only fact 'varga_motive'" in text and "endings.lost: text is gm_only" in text


def test_reveal_refuses_gm_only_as_second_guard(world):
    from candlelight.engine.game import new_game, reveal

    state = new_game(world, 1, "balanced")
    events = []
    reveal(world, state, "varga_motive", events, source="trigger")
    assert "varga_motive" not in state.revealed and events[0].data["gm"] is True


def test_stat_re_read_never_revives_or_knocks_out_an_npc():
    """C13: fix_npc_health shifts a living NPC's health, keeps it at least 1, and leaves down or dead
    NPCs as play left them."""
    import json

    from candlelight.data.module_graph import ModuleGraph
    from candlelight.data.system_schema import SystemSchema
    from candlelight.engine.game import fix_npc_health, new_game
    from candlelight.engine.world import World
    from conftest import REPO

    raw = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())
    graph = ModuleGraph.model_validate_json(
        (REPO / "backend/tests/fixtures/codex/lantern_wreck_graph.json").read_text()
    )
    w = World(SystemSchema.model_validate(raw["system"]), graph)
    state = new_game(w, 1, "balanced")
    drone = state.npcs["loader_drone"]  # compiled health 8
    drone.health = 5
    assert fix_npc_health(w, state, "loader_drone", 12, "x") and drone.health == 9
    drone.health = 2
    fix_npc_health(w, state, "loader_drone", 4, "x")
    assert drone.health == 1 and drone.alive
    drone.health, drone.status, drone.alive = 0, "dead", False
    assert fix_npc_health(w, state, "loader_drone", 20, "x") == [] and drone.health == 0


def test_a_resource_that_only_holds_a_maximum_is_folded_into_its_resource():
    """Playtest 2026-12-01: Mothership compiled max_health as its own resource; the sheet showed
    "Max health 15/20" beside "Health 15/15". Now only "Health 15/15" shows, and the Narrator's
    sheet carries rolled notes (loadout) and item names."""
    from candlelight.data.system_schema import ResourceDef
    from candlelight.engine.view import player_view
    from candlelight.engine.world import World
    from candlelight.harness.packet import sheet_summary
    from engine_helpers import created, make_world

    w = make_world()
    health = next(r for r in w.system.resources if r.id == "health")
    holder = ResourceDef(id="max_health", name="Max health", low=0, max="20", start="15")
    resources = [holder] + [
        r if r.id != "health" else health.model_copy(update={"max": "resources.max_health"}) for r in w.system.resources
    ]
    w = World(w.system.model_copy(update={"resources": resources}), w.graph)
    state = created(w)
    state.character.fields["loadout"] = "Vaccsuit, pet cat"
    shown = [r.id for r in player_view(w, state).sheet.resources]
    assert "max_health" not in shown and "health" in shown
    summary = sheet_summary(w, state)
    assert "Max health" not in summary["resources"] and summary["notes"]["loadout"] == "Vaccsuit, pet cat"
    assert any(i["item"].startswith("Cutting torch") for i in summary["items"])
