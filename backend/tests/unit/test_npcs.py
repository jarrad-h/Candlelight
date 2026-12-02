"""E12 knowing NPCs (seen -> introduced, impressions once engaged) and E13 whereabouts
(npc_move: to a node, off-stage, follow, stay; followers move with the character)."""

from __future__ import annotations

from candlelight.engine.beats import apply_beats
from candlelight.engine.game import enter_node, new_game
from candlelight.engine.view import player_view
from engine_helpers import created, make_world


def bad(outcomes):
    return [o.reason for o in outcomes if not o.ok]


def at_med_bay():
    w = make_world()
    s = created(w)
    for node in ("hab_corridor", "med_bay"):
        s, _ = enter_node(w, s, node)
    return w, s


def test_seen_then_introduced_then_impression():
    w, s = at_med_bay()
    s, _, out = apply_beats(w, s, [{"type": "reveal", "target": "varga_desc"}])  # she steps out
    assert not bad(out) and s.npcs["ilse_varga"].known == "seen"
    npc = player_view(w, s).node.npcs[0]
    assert npc.name == "a gaunt woman in a stained medical coat" and npc.id == "stranger_1"
    assert npc.impression == "" and not npc.introduced
    s, ev, out = apply_beats(w, s, [{"type": "npc_mood", "npc": "ilse_varga", "attitude": "neutral"}])
    npc = player_view(w, s).node.npcs[0]
    assert npc.impression == "seems indifferent" and npc.name != "Dr Ilse Varga"  # engaged, not named
    assert all(e.data.get("gm") for e in ev if e.kind == "npc")  # the exact attitude never shows
    s, ev, out = apply_beats(w, s, [{"type": "introduce_npc", "npc": "ilse_varga"}])
    npc = player_view(w, s).node.npcs[0]
    assert npc.name == "Dr Ilse Varga" and npc.id == "ilse_varga" and npc.introduced
    assert "Dr Ilse Varga" in ev[0].text
    _, _, out = apply_beats(w, s, [{"type": "introduce_npc", "npc": "ilse_varga"}])
    assert bad(out) == ["already introduced"]


def test_start_known_introduced_and_start_task():
    w = make_world()
    raw = w.graph.model_dump()
    raw["npcs"][1]["start_known"] = "introduced"
    from candlelight.data.module_graph import ModuleGraph
    from candlelight.engine.world import World

    w2 = World(w.system, ModuleGraph.model_validate(raw))
    s = new_game(w2, 1, "balanced")
    assert s.npcs["tender"].known == "introduced" and s.npcs["tender"].task.startswith("Tending")
    assert s.npcs["ilse_varga"].known == "unseen"


def test_followers_move_with_the_character_and_stay_on_request():
    w, s = at_med_bay()
    s, _, _ = apply_beats(w, s, [{"type": "reveal", "target": "varga_desc"}])
    s, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "ilse_varga", "to": "follow", "task": "escort"}])
    assert not bad(out) and s.npcs["ilse_varga"].following and s.npcs["ilse_varga"].task == "escort"
    s, _, out = apply_beats(w, s, [{"type": "move_to", "node": "hab_corridor"}])
    assert s.npcs["ilse_varga"].node == "hab_corridor"
    view = player_view(w, s)
    assert [n.following for n in view.node.npcs] == [True]
    s, ev, out = apply_beats(w, s, [{"type": "npc_move", "npc": "ilse_varga", "to": "stay"}])
    assert not bad(out) and not s.npcs["ilse_varga"].following
    s, _, _ = apply_beats(w, s, [{"type": "move_to", "node": "docking_ring"}])
    assert s.npcs["ilse_varga"].node == "hab_corridor"


def test_npc_move_to_a_node_or_offstage_and_validation():
    w, s = at_med_bay()
    s, ev, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "med_bay", "task": "hunting"}])
    assert not bad(out) and s.npcs["tender"].node == "med_bay"
    assert all(e.data.get("gm") for e in ev if e.kind == "npc")  # an arrival is narrated, not announced
    s, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "offstage"}])
    assert not bad(out) and s.npcs["tender"].node is None
    _, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "follow"}])
    assert bad(out) == ["tender must be here and seen to follow the character"]
    _, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "the_moon"}])
    assert "must be a node ID" in bad(out)[0]
    s.npcs["ilse_varga"].alive = False
    s.npcs["ilse_varga"].status = "dead"
    _, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "ilse_varga", "to": "offstage"}])
    assert "dead" in bad(out)[0]


def test_narrator_packet_roster_lists_npcs_met_elsewhere():
    import json

    from candlelight.harness.packet import scene_packet

    w, s = at_med_bay()
    s, _, _ = apply_beats(w, s, [{"type": "reveal", "target": "varga_desc"}])
    s, _, _ = apply_beats(w, s, [{"type": "move_to", "node": "hab_corridor"}])
    kw = dict(player_input="", intent=None, mechanics=[], recent=[], dial_weight="", chars_per_token=4.0,
              max_ledger=10)  # fmt: skip
    p = json.loads(scene_packet(w, s, budget_tokens=100_000, **kw).text)
    assert [(n["id"], n["at"]) for n in p["npcs_elsewhere"]] == [("ilse_varga", "Medical bay")]
    small = scene_packet(w, s, budget_tokens=10, **kw)
    assert "npc elsewhere ilse_varga" in small.dropped


def test_packet_keeps_a_strangers_name_apart_and_prose_naming_them_is_flagged():
    import json

    from candlelight.engine.continuity import name_leaks
    from candlelight.harness.packet import scene_packet

    w, s = at_med_bay()
    s, _, _ = apply_beats(w, s, [{"type": "reveal", "target": "varga_desc"}])
    kw = dict(player_input="", intent=None, mechanics=[], recent=[], dial_weight="", chars_per_token=4.0,
              max_ledger=10, budget_tokens=100_000)  # fmt: skip
    npc = json.loads(scene_packet(w, s, **kw).text)["npcs_here"][0]
    assert "name" not in npc and npc["call_them"] == "a gaunt woman in a stained medical coat"
    assert npc["secret_name_unknown_to_character"] == "Dr Ilse Varga"
    assert name_leaks(w, s, "The doctor, Varga, looks up.") == [
        "prose names ilse_varga ('Varga') before the character knows their name"
    ]
    assert name_leaks(w, s, "A gaunt woman looks up from a tray of instruments.") == []
    s, _, _ = apply_beats(w, s, [{"type": "introduce_npc", "npc": "ilse_varga"}])
    assert name_leaks(w, s, "Varga looks up.") == []
    assert json.loads(scene_packet(w, s, **kw).text)["npcs_here"][0]["name"] == "Dr Ilse Varga"


def test_presence_visible_is_seen_on_arrival_hiding_only_when_revealed():
    """E15 (playtest 2026-12-02: a woman at the readouts was described but never 'seen')."""
    from candlelight.data.module_graph import ModuleGraph
    from candlelight.engine.world import World

    w = make_world()
    raw = w.graph.model_dump()
    raw["npcs"][0]["start_presence"] = "visible"  # the doctor, description still discoverable
    w2 = World(w.system, ModuleGraph.model_validate(raw))
    s = created(w2)
    for node in ("hab_corridor", "med_bay"):
        s, _ = enter_node(w2, s, node)
    assert s.npcs["ilse_varga"].known == "seen" and player_view(w2, s).node.npcs[0].name.startswith("a gaunt")
    assert "varga_desc" not in s.revealed  # her description text is still to be learned

    w, s = at_med_bay()  # the scenario: obscured until shown
    assert s.npcs["ilse_varga"].known == "unseen" and player_view(w, s).node.npcs == []
    s, _, out = apply_beats(w, s, [{"type": "npc_presence", "npc": "ilse_varga", "presence": "visible"}])
    assert not bad(out) and s.npcs["ilse_varga"].known == "seen"
    s, _, out = apply_beats(w, s, [{"type": "npc_presence", "npc": "ilse_varga", "presence": "hiding"}])
    assert not bad(out) and player_view(w, s).node.npcs == []
    s, _, _ = apply_beats(w, s, [{"type": "reveal", "target": "varga_desc"}])  # spotted again
    assert s.npcs["ilse_varga"].presence == "visible"


def test_remote_npcs_can_talk_from_elsewhere_but_not_be_harmed():
    w, s = at_med_bay()
    s, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "remote", "task": "on the comms"}])
    assert not bad(out)
    npc = next(n for n in player_view(w, s).node.npcs if n.remote)
    assert npc.name == "a voice on the comms" and npc.id == "stranger_2"
    s, _, out = apply_beats(w, s, [{"type": "npc_mood", "npc": "tender", "attitude": "wary"}])
    assert not bad(out)
    _, _, out = apply_beats(w, s, [{"type": "npc_harm", "npc": "tender", "damage": "3"}])
    assert bad(out)
    s, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "med_bay"}])
    assert not bad(out) and s.npcs["tender"].presence == "visible" and s.npcs["tender"].known == "seen"


def test_graphs_without_start_presence_keep_the_m3_rule():
    from candlelight.engine.game import start_presence

    w = make_world()
    raw = w.graph.model_dump()
    for n in raw["npcs"]:
        n["start_presence"] = None
    from candlelight.data.module_graph import ModuleGraph

    g = ModuleGraph.model_validate(raw)
    assert [start_presence(n) for n in g.npcs] == ["hiding", "visible"]  # discoverable vs known description


def test_checker_beats_are_limited_to_npcs_here_and_never_repeat_an_item_change():
    """H13 review: the checker can't touch people not here (or never met) and can't double a
    gear change the Narrator made."""
    from candlelight.engine.beats import BeatOutcome
    from candlelight.engine.continuity import checker_beats

    w, s = at_med_bay()
    narrator = [BeatOutcome(beat={"type": "gain_item", "item": "flare_pistol", "qty": 1}, ok=True)]
    proposed = [
        {"type": "introduce_npc", "npc": "tender"},  # on the reactor deck, never met
        {"type": "npc_presence", "npc": "ilse_varga", "presence": "visible"},  # here: allowed
        {"type": "gain_item", "item": "", "name": "Flare gun", "qty": 1},  # the Narrator already gained gear
        {"type": "use_item", "item": "cutting_torch", "uses": 1},
        {"type": "use_item", "item": "cutting_torch", "uses": 1},  # the same change twice
    ]
    kept = checker_beats(w, s, proposed, narrator)
    assert [b["type"] for b in kept] == ["npc_presence", "use_item"]


def test_a_leaked_name_is_introduced_in_the_same_turn(tmp_path):
    """H13: a name the prose used too early is flagged, and introduced so the panel matches."""
    import asyncio

    from candlelight.harness import fakes
    from candlelight.harness.turn import PlayerInput
    from harness_helpers import make_harness
    from test_harness import create_character

    real = fakes.FAKE_HANDLERS["narrator"]

    def leaky(call):
        out = real(call)
        return out and {**out, "text": out["text"] + " Varga watches you."}

    fakes.FAKE_HANDLERS["narrator"] = leaky
    try:
        h = make_harness(tmp_path)
        gs = h.new_session("derelict_station", seed=3)
        create_character(h, gs)
        asyncio.run(h.take_turn(gs, PlayerInput(kind="start")))
        for node in ("hab_corridor", "med_bay"):
            gs.state, _ = enter_node(gs.world, gs.state, node)
        asyncio.run(h.take_turn(gs, PlayerInput(kind="text", text="look around")))
    finally:
        fakes.FAKE_HANDLERS["narrator"] = real
    assert gs.state.npcs["ilse_varga"].known == "introduced"
    beats = gs.last.beats
    assert any(b.source == "checker" and b.beat == {"type": "introduce_npc", "npc": "ilse_varga"} for b in beats)
    log = h.store.turns(gs.id)[-1]["output"]
    assert any("continuity: prose names ilse_varga" in e["text"] for e in log["events"]) and log["audit"]


def test_recording_where_a_caller_is_keeps_them_on_the_comms():
    """Playtest 2026-12-02: Sonya spoke over the comms; recording that she is in the workspace
    (npc_move to her node) took her off the channel. Only arriving where the character is does."""
    w, s = at_med_bay()
    s, _, _ = apply_beats(w, s, [{"type": "npc_presence", "npc": "tender", "presence": "remote"}])
    s, _, out = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "hab_corridor", "task": "at a panel"}])
    assert not bad(out) and s.npcs["tender"].presence == "remote"
    assert [n.remote for n in player_view(w, s).node.npcs] == [True]
    s, _, _ = apply_beats(w, s, [{"type": "npc_move", "npc": "tender", "to": "med_bay"}])
    assert s.npcs["tender"].presence == "visible"


def test_the_checker_may_put_an_unmet_speaker_on_the_comms_but_not_introduce_them():
    from candlelight.engine.continuity import checker_beats

    w, s = at_med_bay()
    kept = checker_beats(
        w,
        s,
        [
            {"type": "npc_presence", "npc": "tender", "presence": "remote", "reason": "speaks over the comms"},
            {"type": "introduce_npc", "npc": "tender"},
        ],
        [],
    )
    assert [b["type"] for b in kept] == ["npc_presence"]
