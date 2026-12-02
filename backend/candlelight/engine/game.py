"""E5: the game loop's engine side. New game, moving between nodes, hazards, timers, triggers,
endings and player checks. Every public function takes a state and returns a new one plus the
events it produced. Pure: no I/O, no model calls.
"""

from __future__ import annotations

from candlelight.data.module_graph import Effect
from candlelight.engine.dice import Rng, seed_state
from candlelight.engine.evaluate import Lookup, evaluate_int, truthy
from candlelight.engine.gear import add_item, held, loose_id, remove_item
from candlelight.engine.mechanics import check, check_label, run_mechanic, sheet_lookup
from candlelight.engine.resolve import CheckResult
from candlelight.engine.state import Event, GameState, NpcState
from candlelight.engine.world import World

MAX_TRIGGER_PASSES = 5


def module_lookup(world: World, state: GameState) -> Lookup:
    """Module names for conditions; system names (stats, saves, ...) fall through to the sheet."""

    def lookup(path: tuple[str, ...]) -> float:
        root = path[0]
        key = path[1] if len(path) > 1 else ""
        if root == "flags":
            v = state.flags.get(key, False)
            return float(v) if isinstance(v, bool | int) else (1.0 if v else 0.0)
        if root == "clues":
            return 1.0 if key in state.clues_found else 0.0
        if root == "visited":
            return 1.0 if state.knowledge.get(key) in ("visited", "cleared") else 0.0
        if root == "at":
            return 1.0 if state.node == key else 0.0
        if root == "facts":
            return 1.0 if key in state.revealed else 0.0
        if root == "npcs":
            npc = state.npcs.get(key)
            return 1.0 if npc and npc.alive and npc.node == state.node else 0.0
        return 0.0

    return sheet_lookup(world, state.character, extra=lookup)


def new_game(world: World, seed: int, dial: str) -> GameState:
    g = world.graph
    state = GameState(
        system=world.system.id,
        module=g.id,
        dial=dial,
        rng_state=seed_state(seed),
        node=g.start_node,
        flags={f.id: f.initial for f in g.flags},
        npcs={
            n.id: NpcState(
                node=n.node,
                attitude=n.start_attitude,
                health=n.stats.health if n.stats else None,
                known="introduced" if n.start_known == "introduced" else "unseen",
                task=n.start_task,
                presence=start_presence(n),
            )
            for n in g.npcs
        },
    )
    observe(world, state)
    for n in g.nodes:
        if n.start_knowledge != "unknown":
            state.knowledge[n.id] = n.start_knowledge
    state.log("event", f"Session starts: {g.name}.", topic="session")
    return state


def present_npcs(world: World, state: GameState) -> list[str]:
    """Living NPCs at the current node (they can talk, act and be targeted)."""
    return [i for i, n in state.npcs.items() if n.alive and n.node == state.node]


def npcs_at(world: World, state: GameState) -> list[str]:
    """Every NPC at the current node, the dead included (a body stays where it fell)."""
    return [i for i, n in state.npcs.items() if n.node == state.node]


def start_presence(npc) -> str:
    """E15: the compiled start presence; a graph compiled before it falls back to the description
    fact (known = visible, otherwise hiding: the m3 rule, so nothing hidden shows by accident)."""
    if npc.start_presence is not None:
        return npc.start_presence
    return "visible" if npc.description.visibility == "known" else "hiding"


def presence(world: World, state: GameState, npc_id: str) -> str:
    """E15: an NPC's presence now. A save from before E15 (None) keeps the m3 rule: noticed once
    their description is known or revealed."""
    st = state.npcs[npc_id]
    if st.presence is not None:
        return st.presence
    d = world.npcs[npc_id].description
    return "visible" if d.visibility == "known" or d.id in state.revealed else "hiding"


def noticed_npcs(world: World, state: GameState) -> list[str]:
    """E15: NPCs here the character can perceive: visible ones (a hiding or obscured NPC becomes
    visible when revealed or shown with npc_presence)."""
    return [n for n in npcs_at(world, state) if presence(world, state, n) == "visible"]


def remote_npcs(world: World, state: GameState) -> list[str]:
    """E15: living NPCs in contact from elsewhere (radio, intercom, feed): they can talk."""
    return [i for i, n in state.npcs.items() if n.alive and n.presence == "remote"]


def observe(world: World, state: GameState) -> None:
    """E12: NPCs the character notices here are seen (an introduced one stays introduced)."""
    for n in noticed_npcs(world, state):
        if state.npcs[n].known == "unseen":
            state.npcs[n].known = "seen"


def npc_display(world: World, state: GameState, npc_id: str) -> str:
    """E12: the name once introduced; before that the descriptor (or 'a stranger')."""
    npc = world.npcs[npc_id]
    st = state.npcs[npc_id]
    if st.known == "introduced":
        return npc.name
    if st.presence == "remote" and st.known in ("unseen", "heard_of"):
        return world.settings.npc_remote_stranger  # E15: only a voice so far
    return npc.descriptor or world.settings.npc_stranger


def npc_view_id(world: World, state: GameState, npc_id: str) -> str:
    """E12: the ID the player may see: the real one once introduced, else ``stranger_<n>``."""
    if state.npcs[npc_id].known == "introduced":
        return npc_id
    return f"stranger_{[n.id for n in world.graph.npcs].index(npc_id) + 1}"


def npc_impression(world: World, state: GameState, npc_id: str) -> str:
    """E12: an engaged NPC's attitude as the player reads it; empty until engaged."""
    st = state.npcs[npc_id]
    if not st.engaged:
        return ""
    return world.settings.npc_impressions.get(st.attitude, f"seems {st.attitude}")


def engage(world: World, state: GameState, npc_ids: list[str]) -> None:
    """E12: the character dealt with these NPCs (talked, fought, traded): they're at least seen."""
    for n in npc_ids:
        st = state.npcs.get(n)
        if st is not None:
            st.engaged = True
            if st.known == "unseen":
                st.known = "seen"


def exit_known(state: GameState, x) -> bool:
    """Whether the player knows this way exists: known exits always; discoverable ones once the
    destination is at least known; gm_only never (E9)."""
    if x.visibility == "known":
        return True
    return x.visibility == "discoverable" and state.knowledge.get(x.to, "unknown") not in ("unknown", "rumoured")


def exit_open(world: World, state: GameState, frm: str, to: str) -> tuple[bool, str]:
    """(usable, reason). Discoverable exits are usable once the destination is at least known."""
    node = world.nodes[frm]
    x = next((x for x in node.exits if x.to == to), None)
    if x is None:
        return False, f"no exit from {frm} to {to}"
    if x.visibility == "gm_only":
        return False, "that way is not open to the player"
    if x.visibility == "discoverable" and state.knowledge.get(to, "unknown") in ("unknown", "rumoured"):
        return False, "that way has not been discovered"
    if x.requires and not truthy(x.requires, module_lookup(world, state)):
        return False, x.locked_text or "that way is locked"
    return True, ""


def _rng(state: GameState) -> Rng:
    return Rng(state.rng_state, list(state.forced_rolls))


def _store_rng(state: GameState, rng: Rng) -> None:
    state.rng_state = rng.state
    state.forced_rolls = list(rng.forced)


def _run_hazard(world: World, state: GameState, hazard, events: list[Event]) -> None:
    lookup = module_lookup(world, state)
    if hazard.once and hazard.id in state.hazards_fired:
        return
    if not truthy(hazard.when, lookup):
        return
    rng = _rng(state)
    inputs = {k: evaluate_int(v, lookup) for k, v in hazard.inputs.items()}
    sheet, ev = run_mechanic(
        rng, world, state.character, hazard.mechanic, inputs, extra=lambda p: module_lookup(world, state)(p)
    )
    _store_rng(state, rng)
    state.character = sheet
    state.hazards_fired.append(hazard.id)
    if hazard.fact.visibility == "discoverable" and hazard.fact.id not in state.revealed:
        state.revealed.append(hazard.fact.id)
    events.append(
        Event(
            kind="hazard",
            text=hazard.fact.text,
            data={"hazard": hazard.id, "mechanic": hazard.mechanic, "gm": hazard.fact.visibility == "gm_only"},
        )
    )
    events.extend(ev)


def enter_node(world: World, state: GameState, node_id: str) -> tuple[GameState, list[Event]]:
    """Move there (no exit check: beats validate first), mark it visited, make neighbours known via
    visible exits, fire on-enter hazards, then triggers and endings."""
    state = state.model_copy(deep=True)
    events: list[Event] = []
    node = world.nodes[node_id]
    left = state.node
    state.node = node_id
    for npc in state.npcs.values():  # E13: followers come along (unless down or dead)
        if npc.following and npc.node == left and npc.alive and npc.status not in ("down", "dead"):
            npc.node = node_id
        elif npc.following and npc.node != node_id:
            npc.following = False
    state.raise_knowledge(node_id, "visited")
    for x in node.exits:
        if x.visibility == "known":
            state.raise_knowledge(x.to, "known")
    state.pending_check = None
    state.log("event", f"Entered {node.name}.", refs=[node_id], topic="movement")
    events.append(Event(kind="move", text=f"You enter {node.name}.", data={"node": node_id}))
    for h in node.hazards:
        if h.fires == "on_enter":
            _run_hazard(world, state, h, events)
    settle(world, state, events)
    return state, events


def _apply_effect(world: World, state: GameState, e: Effect, events: list[Event]) -> None:
    match e.op:
        case "set_flag":
            state.flags[e.flag] = e.value  # type: ignore[index]
            events.append(Event(kind="flag", text=f"{e.flag} = {e.value}", data={"flag": e.flag, "gm": True}))
        case "reveal":
            reveal(world, state, e.target or "", events, source="trigger")
        case "move_npc":
            npc = state.npcs[e.target or ""]
            npc.node = e.to
            npc.following = False
            state.log(
                "relocation",
                f"{world.npcs[e.target or ''].name} moves to {e.to or 'off-stage'}.",
                refs=[e.target or ""],
                topic="npc",
            )
            events.append(Event(kind="npc", text=f"npc {e.target} -> {e.to}", data={"npc": e.target, "gm": True}))
        case "note":
            state.log("fact", e.text, topic="trigger")
            events.append(Event(kind="note", text=e.text, data={"gm": True}))
        case "gain_item" | "lose_item":
            item = e.target or loose_id(e.text)
            qty = int(e.value) if isinstance(e.value, int) and not isinstance(e.value, bool) else 1
            name = world.item_defs[item].name if item in world.item_defs else e.text.strip()
            if e.op == "gain_item":
                add_item(world, state.character, item, qty, "" if e.target else e.text.strip())
                events.append(Event(kind="item", text=f"Gained {name}", data={"item": item, "qty": qty}))
            elif held(state.character, item):
                qty = min(qty, held(state.character, item))
                remove_item(state.character, item, qty)
                events.append(Event(kind="item", text=f"Lost {name}", data={"item": item, "qty": -qty}))
            state.log("fact", f"The character {'gains' if e.op == 'gain_item' else 'loses'} {name}.", topic="gear")


def clue_place(world: World, state: GameState, clue_id: str) -> tuple[str | None, str | None]:
    """(node, npc) where a clue can be found now: the module's place unless it was relocated (N6)."""
    move = state.clue_moves.get(clue_id)
    if move is not None:
        return move.node, move.npc
    clue = world.clues[clue_id]
    return clue.node, clue.npc


def clue_available(world: World, state: GameState, clue_id: str) -> bool:
    node, npc = clue_place(world, state, clue_id)
    return (node is not None and node == state.node) or (npc is not None and npc in present_npcs(world, state))


def reachable_nodes(world: World, state: GameState) -> set[str]:
    """Nodes the character could still get to from here: every exit except gm_only ones, locks
    included (a lock can still be opened in play)."""
    seen = {state.node}
    todo = [state.node]
    while todo:
        for x in world.nodes[todo.pop()].exits:
            if x.visibility != "gm_only" and x.to not in seen:
                seen.add(x.to)
                todo.append(x.to)
    return seen


def stranded_clues(world: World, state: GameState) -> list[str]:
    """N6: clues not found yet that can no longer be found where they are: the NPC holding them is
    dead and no reachable place holds them, or their place can't be reached any more."""
    reach = reachable_nodes(world, state)
    out = []
    for clue in world.graph.clues:
        if clue.id in state.clues_found:
            continue
        node, npc = clue_place(world, state, clue.id)
        npc_ok = npc is not None and (st := state.npcs.get(npc)) is not None and st.alive
        node_ok = node is not None and node in reach
        if not (npc_ok or node_ok):
            out.append(clue.id)
    return out


def missed_clues(world: World, state: GameState) -> list[str]:
    """N6 (fail forward): clues not found at places the character has been to and left. The
    Narrator judges whether the player is likely to come back for them."""
    stranded = set(stranded_clues(world, state))
    out = []
    for clue in world.graph.clues:
        if clue.id in state.clues_found or clue.id in stranded:
            continue
        node, _ = clue_place(world, state, clue.id)
        if node is not None and node != state.node and state.knowledge.get(node) in ("visited", "cleared"):
            out.append(clue.id)
    return out


def reveal(world: World, state: GameState, target: str, events: list[Event], source: str = "beat") -> None:
    """Reveal a fact or clue (no validation here: callers check visibility and location)."""
    clue = world.clues.get(target) or world.clue_by_fact.get(target)
    fact = clue.fact if clue else world.facts[target]
    if fact.visibility == "gm_only":  # E9 second guard: the module check rejects this ahead of play
        events.append(Event(kind="error", text=f"refused to reveal gm_only fact {fact.id}", data={"gm": True}))
        return
    owner = world.fact_owner.get(fact.id)
    if owner and owner[0] == "npc" and world.npcs[owner[1]].description.id == fact.id:
        st = state.npcs[owner[1]]
        if st.presence in ("obscured", "hiding"):  # E15: shown, so now in plain sight
            st.presence = "visible"
    if fact.id not in state.revealed:
        state.revealed.append(fact.id)
        state.log("reveal", fact.text, refs=[fact.id], topic=source)
        events.append(Event(kind="reveal", text=fact.text, data={"fact": fact.id, "clue": clue.id if clue else None}))
    if clue and clue.id not in state.clues_found:
        state.clues_found.append(clue.id)


def settle(world: World, state: GameState, events: list[Event]) -> None:
    """Run triggers until nothing changes (bounded), then check endings. Mutates ``state``."""
    observe(world, state)
    fired_now: set[str] = set()  # a repeatable trigger fires at most once per settle
    for _ in range(MAX_TRIGGER_PASSES):
        fired = False
        for t in world.graph.triggers:
            if t.id in fired_now or (t.once and t.id in state.triggers_fired):
                continue
            if truthy(t.when, module_lookup(world, state)):
                fired_now.add(t.id)
                fired = True
                if t.id not in state.triggers_fired:
                    state.triggers_fired.append(t.id)
                for e in t.effects:
                    _apply_effect(world, state, e, events)
                events.append(Event(kind="trigger", text=t.id, data={"trigger": t.id, "gm": True}))
        if not fired:
            break
    observe(world, state)
    if state.ending is None:
        for end in world.graph.endings:
            if truthy(end.when, module_lookup(world, state)):
                state.ending = end.id
                reveal(world, state, end.text.id, events, source="ending")
                state.choices = []
                state.pending_check = None
                events.append(Event(kind="ending", text=end.name, data={"ending": end.id}))
                break


MAX_TIMER_FIRES = 50  # per timer per turn: a long rest can't loop forever


def _timer_active(world: World, state: GameState, node_id: str, t) -> bool:
    if not (t.anywhere or state.node == node_id):
        return False
    if not t.repeat and state.flags.get(t.sets_flag) is True:
        return False  # a one-off timer that already fired
    return truthy(t.when, module_lookup(world, state))


def _roll_interval(world: World, state: GameState, t) -> int:
    """E11: a dice interval is rolled; a fixed one varies by ``timer_jitter`` unless exact. Turn
    timers use their turn count."""
    if t.minutes is None:
        return t.turns or 1
    spec = t.minutes.strip()
    rng = _rng(state)
    if spec.isdigit():
        n = int(spec)
        span = 0 if t.exact else round(n * world.time_costs.timer_jitter)
        value = n + (rng.roll(f"1d{2 * span + 1}").total - span - 1 if span else 0)
    else:
        value = rng.roll(spec).total
    _store_rng(state, rng)
    return max(1, value)


def _fire_timer(state: GameState, t, events: list[Event]) -> None:
    if t.repeat:
        before = state.flags.get(t.sets_flag)
        count = before if isinstance(before, int) and not isinstance(before, bool) else 0
        state.flags[t.sets_flag] = count + 1
    else:
        state.flags[t.sets_flag] = True
    events.append(Event(kind="timer", text=f"{t.name}: time is up", data={"timer": t.id, "gm": True}))


def _count_timer(world: World, state: GameState, node_id: str, t, amount: int, events: list[Event]) -> None:
    """Add ``amount`` (turns or minutes) to a timer and fire it as often as it runs out."""
    store = state.timers if t.minutes is None else state.timer_elapsed
    if t.id not in state.timer_interval:
        state.timer_interval[t.id] = _roll_interval(world, state, t)
    store[t.id] = store.get(t.id, 0) + amount
    for _ in range(MAX_TIMER_FIRES):
        due = max(1, state.timer_interval[t.id] + state.timer_shift.get(t.id, 0))
        if store[t.id] < due:
            return
        _fire_timer(state, t, events)
        if not t.repeat:
            return
        store[t.id] -= due
        state.timer_shift.pop(t.id, None)
        state.timer_interval[t.id] = _roll_interval(world, state, t)


def timer_due_in(state: GameState, t) -> int | None:
    """Turns or minutes until the timer fires next (None before it has started counting)."""
    if t.id not in state.timer_interval:
        return None
    store = state.timers if t.minutes is None else state.timer_elapsed
    return max(0, state.timer_interval[t.id] + state.timer_shift.get(t.id, 0) - store.get(t.id, 0))


def end_turn(world: World, state: GameState, minutes: int = 0) -> tuple[GameState, list[Event]]:
    """Advance the turn and the clock (E11: a ``pass_time`` beat's minutes win over ``minutes``),
    tick timers, then settle."""
    state = state.model_copy(deep=True)
    events: list[Event] = []
    state.turn += 1
    spent = state.turn_minutes if state.turn_minutes is not None else minutes
    state.turn_minutes = None
    state.clock += spent
    for n in world.graph.nodes:
        for t in n.timers:
            if not _timer_active(world, state, n.id, t):
                continue
            amount = 1 if t.minutes is None else spent
            if amount:
                _count_timer(world, state, n.id, t, amount, events)
    settle(world, state, events)
    return state, events


def clock_text(world: World, state: GameState) -> str:
    """E11: 'Day 1, 22:15' when the module gives a start time, else elapsed 'T+1:35'."""
    if world.graph.clock_start is None:
        return f"T+{state.clock // 60}:{state.clock % 60:02d}"
    now = world.graph.clock_start + state.clock
    return f"Day {now // 1440 + 1}, {now % 1440 // 60:02d}:{now % 60:02d}"


def run_mechanic_on_state(
    world: World, state: GameState, mechanic: str, inputs: dict[str, float] | None = None
) -> tuple[GameState, list[Event]]:
    """E3: run a mechanic on the character (with module names available), then settle."""
    state = state.model_copy(deep=True)
    rng = _rng(state)
    sheet, events = run_mechanic(
        rng, world, state.character, mechanic, inputs, extra=lambda p: module_lookup(world, state)(p)
    )
    _store_rng(state, rng)
    state.character = sheet
    settle(world, state, events)
    return state, events


def player_check(
    world: World,
    state: GameState,
    target: str,
    skill: str | None = None,
    advantage: int = 0,
    resolution: str | None = None,
    reason: str = "",
) -> tuple[GameState, CheckResult, list[Event]]:
    """E2: the player's roll. A failure fires the node's on-failed-check hazards."""
    state = state.model_copy(deep=True)
    rng = _rng(state)
    res_id = resolution or world.default_resolution
    result = check(
        rng, world, state.character, res_id, target, skill, advantage, extra=lambda p: module_lookup(world, state)(p)
    )
    _store_rng(state, rng)
    label = check_label(world, state.character, res_id, target, skill, advantage)
    events = [
        Event(
            kind="check",
            text=f"{label}: {result.roll_text()}, {result.outcome}",
            data={**result.model_dump(), "label": label, "reason": reason},
        )
    ]
    state.pending_check = None
    if not result.success:
        for h in world.nodes[state.node].hazards:
            if h.fires == "on_failed_check":
                _run_hazard(world, state, h, events)
    settle(world, state, events)
    return state, result, events


def fix_npc_health(world: World, state: GameState, npc_id: str, health: int, note: str) -> list[Event]:
    """C13: the NPC's stat block re-read from its page says a different health. Shift the session's
    health by the difference (harm already taken stays taken); the compiled graph is untouched."""
    npc = state.npcs[npc_id]
    stats = world.npcs[npc_id].stats
    recorded = stats.health if stats and stats.health is not None else None
    if recorded is None or health == recorded or npc.health is None or not npc.alive or npc.status in ("down", "dead"):
        return []  # a downed or dead NPC stays as play left them
    before = npc.health
    npc.health = max(1, npc.health + health - recorded)  # a re-read never knocks anyone out
    name = world.npcs[npc_id].name
    state.log(
        "fact",
        f"{name}'s health is {health} by the book (was recorded as {recorded}): {note}",
        refs=[npc_id],
        topic="verify",
    )
    return [
        Event(
            kind="note", text=f"{name}: health {before} -> {npc.health} (re-verified)", data={"npc": npc_id, "gm": True}
        )
    ]
