"""H3: the turn pipeline, plus sessions, creation and replay around it.

Order of a turn: input → parse (Intent Parser, Small; choice and roll buttons skip it) →
resolve mechanics (action map, crunch dial, Rules Clerk only when the dial says) → roll
(engine) → build packet (H6) → narrate (Narrator, streamed, beats as tool calls) → validate
and apply beats (engine) → end turn (timers, triggers, endings) → auto-save → post-turn agents
(Scribe, after the player already has the result) → background jobs (none in m2).

The engine decides; agents only propose. Everything streams to the caller through ``emit``.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from candlelight.data.library_modules import LibraryModules
from candlelight.data.loader import DataStore
from candlelight.data.models import Scenario
from candlelight.engine.beats import BeatOutcome, apply_beats
from candlelight.engine.continuity import checker_beats, leaked_npcs, name_leaks
from candlelight.engine.creation import CreationAction, CreationError, creation_act, current_step, start_creation
from candlelight.engine.dial import clerk_needed, narrator_tier, needs_roll, resolve_dial
from candlelight.engine.game import (
    end_turn,
    engage,
    fix_npc_health,
    new_game,
    noticed_npcs,
    player_check,
    present_npcs,
    run_mechanic_on_state,
)
from candlelight.engine.mechanics import check_label
from candlelight.engine.state import Choice, Event, GameState, JournalEntry, PendingCheck
from candlelight.engine.view import PlayerView, player_events, player_view
from candlelight.engine.world import World
from candlelight.harness.agents import AgentCall, AgentCaller, SessionLogBackend
from candlelight.harness.outputs import (
    ContinuityOutput,
    FlavourOutput,
    IntentOutput,
    LoreRanking,
    RulingOutput,
    ScribeOutput,
    StatCheckOutput,
    missed_to_beat,
)
from candlelight.harness.packet import (
    continuity_packet,
    intent_packet,
    intent_prefix,
    item_list,
    narrator_prefix,
    over_budget_candidates,
    scene_packet,
    sheet_summary,
)
from candlelight.harness.rulings import load_precedents, load_rulings, rulings_path, save_ruling
from candlelight.llm.client import ModelClient, SpendCapError
from candlelight.llm.pricing import estimate_text_tokens
from candlelight.llm.types import ModelRequest, Part
from candlelight.store.cost_log import CostLog
from candlelight.store.sessions import AUTO, SessionStore

Emit = Callable[[str, dict], Awaitable[None]]
SAVE_VERSION = 1  # GameState.version this build reads; bump with a migration when the shape changes


async def _no_emit(kind: str, data: dict) -> None:
    return None


class HarnessError(Exception):
    """A request the session can't take right now; the message is shown to the player."""


class PlayerInput(BaseModel):
    kind: Literal["text", "choice", "roll", "start"]
    text: str = ""
    choice: str = ""


@dataclass
class TurnDebug:
    """D4: what the last turn sent and got back."""

    packet: str = ""
    prompt: str = ""
    beats: list[BeatOutcome] = field(default_factory=list)
    agents: list[AgentCall] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    tier: str = ""


@dataclass
class GameSession:
    id: str
    scenario: str
    world: World
    state: GameState
    prefix: str
    last: TurnDebug = field(default_factory=TurnDebug)


class TurnResult(BaseModel):
    narration: str
    events: list[Event]
    beats: list[BeatOutcome]
    audit: bool
    view: PlayerView
    meta: bool = False  # H11: an out-of-game question; the world didn't change
    attacked: list[str] = []  # C13: NPCs the character attacked this turn (hit or miss)


META_BEATS = ("offer_choices", "ruling")  # H11: all an answer to an out-of-game question may do
PLAY_KINDS = ("text", "choice", "roll", "start", "clarify", "meta")  # turn-log rows the story is made of
COMMITTED = "You're committed: roll first."


def state_hash(state: GameState) -> str:
    return hashlib.sha256(state.model_dump_json().encode()).hexdigest()[:16]


class Harness:
    def __init__(self, data: DataStore, client: ModelClient, sessions: SessionStore, library: Path):
        self.data = data
        self.client = client
        self.store = sessions
        self.library = library
        self.library_modules = LibraryModules(library)
        self.open: dict[str, GameSession] = {}
        self.readonly_library = False  # a replay never writes the library (N11 rulings, C13 cache)
        self._saved_at: dict[str, float] = {}  # our last auto save per session, to spot outside edits

    @property
    def defs(self):
        return self.data.current

    # --- sessions (S1-S3) ---

    def scenarios(self) -> dict[str, Scenario]:
        """Hand-written scenarios plus playable compiled modules from the library (m3)."""
        compiled, _ = self.library_modules.scan(self.defs)
        return {**compiled, **self.defs.scenarios}

    def world_for(self, scenario: str) -> World:
        sc = self.scenarios().get(scenario)
        if sc is None:
            _, problems = self.library_modules.scan(self.defs)
            if scenario in problems:
                raise HarnessError(f"module '{scenario}' can't be played: {problems[scenario]}")
            raise HarnessError(f"unknown scenario '{scenario}'")
        return World(sc.system, sc.module, self.defs.game, self.defs.time_costs)

    def guidance_for(self, world: World) -> str:
        path = self.library / "compiled" / world.system.id / "guidance.md"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _session(self, sid: str, scenario: str, state: GameState) -> GameSession:
        world = self.world_for(scenario)
        gs = GameSession(sid, scenario, world, state, narrator_prefix(world, self.guidance_for(world)))
        self.open[sid] = gs
        return gs

    def new_session(
        self, scenario: str, seed: int | None = None, dial: str | None = None, title: str = ""
    ) -> GameSession:
        world = self.world_for(scenario)
        seed = secrets.randbits(48) if seed is None else seed
        presets = set(self.defs.dial_presets)
        dial_id = resolve_dial(world.system.crunch_default, world.graph.crunch_override, dial, presets)
        sid = secrets.token_hex(6)
        state = new_game(world, seed, dial_id)
        load_precedents(world, state, load_rulings(self._rulings_path(scenario)))  # N11
        state, _ = start_creation(world, state)
        self.store.create_session(sid, scenario, title or world.graph.name, seed, dial_id)
        gs = self._session(sid, scenario, state)
        self.autosave(gs)
        return gs

    def autosave(self, gs: GameSession) -> None:
        info = self.store.save(gs.id, AUTO, gs.state.turn, gs.state.model_dump_json())
        self._saved_at[gs.id] = info.created

    def get(self, sid: str) -> GameSession:
        """The open session, reloaded from its auto save if something else (the debug console in
        another process) saved it since."""
        if sid in self.open:
            latest = next((s.created for s in self.store.saves(sid) if s.name == AUTO), 0.0)
            if latest <= self._saved_at.get(sid, 0.0):
                return self.open[sid]
        return self.load(sid, AUTO)

    def load(self, sid: str, save: str = AUTO) -> GameSession:
        info = self.store.session(sid)
        saved, raw = self.store.load(sid, save)
        state = GameState.model_validate_json(raw)
        if state.version != SAVE_VERSION:
            raise HarnessError(f"save '{save}' is format {state.version}; this build reads {SAVE_VERSION}")
        gs = self._session(sid, info.scenario, state)
        if save == AUTO:
            self._saved_at[sid] = saved.created
        else:  # loading a named save makes it the current state and its line of play the active one
            self.store.activate_lineage(sid, save)
            self.autosave(gs)
        return gs

    def log_debug(self, gs: GameSession, command: str) -> None:
        """A debug edit to the state (D3, D6), logged as a turn so a replay re-applies it (S2)."""
        self.store.log_turn(
            gs.id,
            gs.state.turn,
            "debug",
            {"command": command},
            {"state": gs.state.model_dump(mode="json"), "state_hash": state_hash(gs.state)},
        )
        self.autosave(gs)

    def save(self, gs: GameSession, name: str) -> None:
        self.store.save(gs.id, name, gs.state.turn, gs.state.model_dump_json())

    def view(self, gs: GameSession) -> PlayerView:
        return player_view(gs.world, gs.state)

    # --- creation (E4, V2, N9) ---

    def create(self, gs: GameSession, action: CreationAction) -> list[Event]:
        try:
            gs.state, events = creation_act(gs.world, gs.state, action)
        except CreationError as e:
            raise HarnessError(str(e)) from e
        self.store.log_turn(
            gs.id,
            gs.state.turn,
            "creation",
            action.model_dump(),
            {"events": [e.model_dump() for e in events], "state_hash": state_hash(gs.state)},
        )
        self.autosave(gs)
        return events

    async def creation_flavour(self, gs: GameSession) -> str:
        """N9: one line of in-world flavour for the current step; empty when off or on failure."""
        step = current_step(gs.world, gs.state)
        if step is None or not self.defs.game.creation_guide:
            return ""
        caller = AgentCaller(self.client, self.store, gs.id, gs.state.turn)
        content = json.dumps(
            {
                "step": step.name,
                "kind": step.kind,
                "text": step.text,
                "options": [o.name for o in step.options],
                "character_so_far": sheet_summary(gs.world, gs.state),
            },
            ensure_ascii=False,
        )
        try:
            res = await caller.call(
                ModelRequest(
                    "creation_guide",
                    (Part(text=content),),
                    custom_id=f"cg-{step.id}"[:64],
                    system_extra=f"Setting: {gs.world.graph.overview}",
                )
            )
        except SpendCapError:
            return ""
        return res.parsed.text if isinstance(res.parsed, FlavourOutput) else ""

    # --- the turn (H3) ---

    async def take_turn(self, gs: GameSession, inp: PlayerInput, emit: Emit = _no_emit) -> TurnResult:
        """One turn. If it fails part-way, the responses it already logged are set aside so a
        replay doesn't trip over them (S2)."""
        before = self.store.response_count(gs.id)
        try:
            return await self._take_turn(gs, inp, emit)
        except BaseException:
            fresh = [r["seq"] for r in self.store.responses(gs.id)][before:]
            self.store.deactivate_responses(gs.id, fresh)
            raise

    async def _take_turn(self, gs: GameSession, inp: PlayerInput, emit: Emit) -> TurnResult:
        world, defs = gs.world, self.defs
        game = defs.game
        if gs.state.creation is not None:
            raise HarnessError("finish creating your character first")
        if gs.state.ending is not None:
            raise HarnessError("this story has ended; start a new session")
        turn = gs.state.turn + 1
        caller = AgentCaller(self.client, self.store, gs.id, turn)
        preset = defs.dial_presets[gs.state.dial]
        state = gs.state.model_copy(deep=True)
        mech: list[Event] = []
        intent: IntentOutput | None = None
        text = ""
        meta = False

        abandoned = ""
        if inp.kind == "choice":
            choice = next((c for c in state.choices if c.id == inp.choice), None)
            if choice is None:
                raise HarnessError("that choice is no longer available")
            if choice.kind == "roll":
                inp = PlayerInput(kind="roll")
            else:
                text = choice.label
        if inp.kind in ("text", "choice") and state.pending_check is not None:
            if state.pending_check.committed and inp.kind == "choice":
                raise HarnessError(COMMITTED)
            abandoned = f"{state.pending_check.target_label}: {state.pending_check.reason}"
        if inp.kind == "roll":
            pc = state.pending_check
            if pc is None:
                raise HarnessError("there is nothing to roll for")
            if pc.mechanic:  # H12: a mechanic that rolls, from the action map
                state.pending_check = None
                state, ev = run_mechanic_on_state(world, state, pc.mechanic)
            else:
                state, _, ev = player_check(world, state, pc.target, pc.skill, pc.advantage, pc.resolution, pc.reason)
            mech += ev
            if pc.source == "action":  # the turn stopped before narration; narrate the action now
                text = f"{pc.player_text} (rolls {pc.target_label})"
                intent = IntentOutput.model_validate(pc.intent_data) if pc.intent_data else None
            else:
                text = f"(rolls {pc.target_label}: {pc.reason})"
        elif inp.kind == "text":
            text = inp.text.strip()
            if not text:
                raise HarnessError("say what you do")
            if len(text) > game.player_input_max_chars:
                raise HarnessError(f"keep it under {game.player_input_max_chars} characters")
        if inp.kind in ("text", "choice"):
            state.choices = []
            state.pending_check = None

        try:
            if inp.kind == "text":
                res = await caller.call(
                    ModelRequest(
                        "intent_parser",
                        (Part(text=intent_packet(world, state, text)),),
                        custom_id=f"in-{turn}",
                        system_extra=intent_prefix(world),
                    )
                )
                intent = res.parsed if isinstance(res.parsed, IntentOutput) else None
                if intent and intent.clarify and intent.confidence < game.intent_clarify_below:
                    # H4: the input wasn't understood, so choices and any pending roll stay
                    return await self._clarify(gs, gs.state.model_copy(deep=True), text, intent, caller, emit)
                meta = intent is not None and intent.meta
                pc = gs.state.pending_check
                if not meta and pc is not None and pc.committed:  # asking the GM isn't backing out
                    raise HarnessError(COMMITTED)
                if meta:
                    state = gs.state.model_copy(deep=True)  # H11: choices and any pending roll stay
                    abandoned = ""
                elif intent is not None:
                    state, pending = await self._mechanics(gs, state, intent, text, preset, caller)
                    if pending is not None:  # H12: stop here; the Roll button finishes the turn
                        pending = pending.model_copy(
                            update={
                                "source": "action",
                                "reason": text,
                                "player_text": text,
                                "committed": intent.committed,
                                "intent": intent.action,
                                "intent_data": intent.model_dump(),
                            }
                        )
                        return await self._stop_for_roll(gs, state, text, pending, caller, emit)
            for e in mech:
                await emit("event", e.model_dump())

            # Packet and narration.
            warned = (
                self.client.live_spend(gs.id) >= game.spend_warn_usd if self.client.backend.name == "live" else False
            )
            tier = narrator_tier(preset, warned, game.narrator_warn_tier)
            agent = defs.agents["narrator"]
            system_text = self.client.system_text("narrator", gs.prefix)
            budget = agent.input_budget_tokens - estimate_text_tokens(system_text, game.estimate_chars_per_token)
            recent = self._recent(gs.id, game.packet_recent_turns)
            kwargs: dict[str, Any] = dict(
                player_input=text,
                intent=intent,
                mechanics=mech,
                recent=recent,
                dial_weight=preset.narrative_weight,
                budget_tokens=budget,
                chars_per_token=game.estimate_chars_per_token,
                max_ledger=game.packet_ledger_facts,
                max_precedents=game.packet_precedents,
                out_of_game=meta,
                abandoned_roll=abandoned,
            )
            packet = scene_packet(world, state, **kwargs)
            candidates = over_budget_candidates(state, game.packet_ledger_facts)
            if packet.dropped and len(candidates) >= game.lorekeeper_min_candidates:
                keep = await self._lorekeeper(world, state, text, candidates, caller, turn)
                if keep:
                    packet = scene_packet(world, state, keep_seqs=keep, **kwargs)

            async def on_text(delta: str) -> None:
                await emit("narration", {"text": delta})

            req = ModelRequest(
                "narrator",
                (Part(text=packet.text),),
                custom_id=f"nr-{turn}",
                system_extra=gs.prefix,
                tier=None if tier == agent.tier else tier,
                meta={"cost_note": f"N4 step-up: narrator at {tier}"} if tier != agent.tier else {},
            )
            res = await caller.stream(req, on_text)
        except SpendCapError as e:
            raise HarnessError(str(e)) from e

        beats: list[dict] = []
        prose = ""
        events: list[Event] = list(mech)
        if res.parsed is not None:
            prose = res.parsed.text  # type: ignore[attr-defined]
            beats = res.parsed.beats  # type: ignore[attr-defined]
        else:
            prose = "(The narrator loses the thread for a moment. Try again, or rephrase.)"
            await emit("narration", {"text": prose})
            events.append(Event(kind="error", text=f"narrator: {res.error}"))
        refused: list[BeatOutcome] = []
        if meta:  # H11: an answer changes nothing in the world, and time doesn't pass
            refused = [
                BeatOutcome(beat=b, ok=False, reason="out-of-game question: the world doesn't change")
                for b in beats
                if b.get("type") not in META_BEATS
            ]
            beats = [b for b in beats if b.get("type") in META_BEATS]
        missed: list[dict] = []
        if not meta and res.parsed is not None:
            missed = await self._continuity(gs, state, prose, beats, caller, turn)
        state, ev, outcomes = apply_beats(world, state, beats)
        outcomes += refused
        events += ev
        leaks = name_leaks(world, state, prose)  # D-check (playtest 2026-12-02): before any fix-up
        # H13: a name the player has read is known: introduce them so the panel matches the prose
        missed = [b for b in missed if b.get("type") != "introduce_npc"] + [
            {"type": "introduce_npc", "npc": n} for n in leaked_npcs(world, state, prose)
        ]
        missed = checker_beats(world, state, missed, outcomes)
        if missed:  # H13: what the prose showed but the Narrator didn't record, validated as usual
            state, ev, checked = apply_beats(world, state, missed)
            outcomes += [o.model_copy(update={"source": "checker"}) for o in checked]
            events += ev
        self._keep_rulings(gs, outcomes, turn)
        if intent is not None and not meta and intent.action not in ("move", "look"):
            here = set(noticed_npcs(world, state))  # E12: dealing with someone engages them
            engage(world, state, [t for t in intent.targets if t in here])
        if not meta:
            # E11: the turn's default time from its action kind (the opening scene takes none)
            kind = world.time_costs.kinds[world.time_costs.kind_for(intent.action if intent else None)]
            state, ev = end_turn(world, state, 0 if inp.kind == "start" else kind.minutes)
            events += ev
        for e in events[len(mech) :]:
            await emit("event", e.model_dump())
        for why in leaks:
            ev_leak = Event(kind="error", text=f"continuity: {why}", data={"gm": True})
            events.append(ev_leak)
            await emit("event", ev_leak.model_dump())
        audit = (
            res.parsed is None
            or any(not o.ok and o.source == "narrator" for o in outcomes)
            or bool(leaks)
            or any(o.ok and o.source == "checker" for o in outcomes)  # the Narrator missed something
        )
        gs.state = state
        gs.last = TurnDebug(
            packet=packet.text,
            prompt=system_text,
            beats=outcomes,
            agents=caller.calls,
            dropped=packet.dropped,
            tier=tier,
        )
        self._log(gs, inp, text, prose, events, outcomes, audit, kind="meta" if meta else None)
        view = player_view(world, state)
        await emit("state", view.model_dump())
        await emit("done", {"audit": audit})
        attacked: list[str] = []
        if intent is not None and intent.action in defs.game.verify_on_intents and not meta:
            here = [n for n in noticed_npcs(world, state) if n in present_npcs(world, state)]
            attacked = [t for t in intent.targets if t in here] or here[:1]
        return TurnResult(
            narration=prose, events=events, beats=outcomes, audit=audit, view=view, meta=meta, attacked=attacked
        )

    async def _continuity(
        self, gs: GameSession, state: GameState, prose: str, beats: list[dict], caller: AgentCaller, turn: int
    ) -> list[dict]:
        """H13: a Small check of the prose against the state and the proposed beats; returns the
        missed beats (only the kinds the checker may add). Empty when switched off or on failure."""
        if not self.defs.game.continuity_check or "continuity_checker" not in self.defs.agents or not prose.strip():
            return []
        try:
            res = await caller.call(
                ModelRequest(
                    "continuity_checker",
                    (Part(text=continuity_packet(gs.world, state, prose, beats)),),
                    custom_id=f"cc-{turn}",
                    system_extra=item_list(gs.world),
                )
            )
        except SpendCapError:
            return []
        if not isinstance(res.parsed, ContinuityOutput):
            return []
        return [missed_to_beat(m) for m in res.parsed.missed]

    def _keep_rulings(self, gs: GameSession, outcomes: list[BeatOutcome], turn: int) -> None:
        """N11: an interpretation ruling is saved for the module, so later sessions rule the same."""
        if self.readonly_library:
            return
        for o in outcomes:
            if o.ok and o.beat.get("type") == "ruling" and o.beat.get("interpretation"):
                save_ruling(self._rulings_path(gs.scenario), o.beat["topic"], o.beat["text"], gs.id, turn)

    def _rulings_path(self, scenario: str) -> Path:
        """N11: fake-backend rulings go to their own file, so test answers never reach live play."""
        return rulings_path(self.library, scenario, fake=self.client.backend.name == "fake")

    async def _clarify(
        self, gs: GameSession, state: GameState, text: str, intent: IntentOutput, caller: AgentCaller, emit: Emit
    ) -> TurnResult:
        """H4: ask instead of guessing. No Narrator call; the turn counter doesn't move."""
        gs.state = state
        await emit("narration", {"text": intent.clarify})
        gs.last = TurnDebug(agents=caller.calls)
        self._log(gs, PlayerInput(kind="text", text=text), text, intent.clarify, [], [], False, kind="clarify")
        view = player_view(gs.world, state)
        await emit("state", view.model_dump())
        await emit("done", {"audit": False})
        return TurnResult(narration=intent.clarify, events=[], beats=[], audit=False, view=view)

    async def _mechanics(
        self, gs: GameSession, state: GameState, intent: IntentOutput, text: str, preset, caller: AgentCaller
    ) -> tuple[GameState, PendingCheck | None]:
        """Action map first; the Rules Clerk only when the dial calls for it (H5, E7). Rolls
        nothing: a roll comes back as a pending check for the player's Roll button (H12)."""
        world = gs.world
        if intent.action == "move":
            return state, None  # movement is a beat; the Narrator asks for a check if it is risky
        roll = needs_roll(preset, intent.risk)
        mapping = world.actions.get(intent.action)
        target, skill, advantage, mechanic, resolution = None, None, 0, None, None
        if mapping is not None:
            mechanic, target, resolution = mapping.mechanic, mapping.target, mapping.resolution
        wants_clerk = clerk_needed(preset, mapped=mapping is not None, edge_case=intent.edge_case)
        if roll and wants_clerk:
            ruling = await self._clerk(world, state, text, intent, caller)
            if ruling is not None:
                if ruling.mechanic in world.mechanics:
                    mechanic, target = ruling.mechanic, None
                elif ruling.target:
                    mechanic, target, resolution = None, ruling.target, None
                    skill = ruling.skill if ruling.skill in world.skills else None
                    advantage = max(-1, min(1, ruling.advantage))
                cite = f" ({ruling.citation.book} p.{ruling.citation.page})" if ruling.citation.page else ""
                state = state.model_copy(deep=True)
                state.log("ruling", f"{ruling.explanation}{cite}", topic=intent.action)
        if not roll:
            return state, None
        res_id = resolution or world.default_resolution
        if mechanic:
            return state, PendingCheck(
                resolution=res_id, target_label=world.mechanics[mechanic].name, mechanic=mechanic
            )
        if target:
            root, _, key = target.partition(".")
            if (root == "stats" and key in world.stats) or (root == "saves" and key in world.saves):
                label = check_label(world, state.character, res_id, target, skill, advantage)
                return state, PendingCheck(
                    resolution=res_id, target=target, target_label=label, skill=skill, advantage=advantage
                )
        return state, None

    async def _stop_for_roll(
        self, gs: GameSession, state: GameState, text: str, pending: PendingCheck, caller: AgentCaller, emit: Emit
    ) -> TurnResult:
        """H12: the action needs a roll. No Narrator call yet; the turn, clock and timers move when
        the player clicks Roll (or the player does something else instead, unless committed)."""
        state = state.model_copy(deep=True)
        state.pending_check = pending
        state.choices = [Choice(id="roll", label=f"Roll {pending.target_label}", kind="roll")]
        event = Event(kind="pending_check", text=f"Roll {pending.target_label}: {pending.reason}")
        gs.state = state
        await emit("event", event.model_dump())
        gs.last = TurnDebug(agents=caller.calls)
        self._log(gs, PlayerInput(kind="text", text=text), text, "", [event], [], False, kind="pending")
        view = player_view(gs.world, state)
        await emit("state", view.model_dump())
        await emit("done", {"audit": False})
        return TurnResult(narration="", events=[event], beats=[], audit=False, view=view)

    async def _clerk(
        self, world: World, state: GameState, text: str, intent: IntentOutput, caller: AgentCaller
    ) -> RulingOutput | None:
        """H5: Rules Clerk with rules-index passages (when the system was compiled from books)."""
        hits = []
        index = self.library / "compiled" / world.system.id / "rules_index.sqlite"
        if index.is_file() and self.defs.game.rules_index_hits:
            from candlelight.codex.rules_index import search

            hits = [
                {"book": c.book, "page": c.page, "text": c.snippet}
                for c in search(index, f"{intent.action} {intent.approach}", limit=self.defs.game.rules_index_hits)
            ]
        content = json.dumps(
            {
                "player_input": text,
                "intent": intent.model_dump(),
                "character": sheet_summary(world, state),
                "rules_passages": hits,
            },
            ensure_ascii=False,
        )
        res = await caller.call(
            ModelRequest(
                "rules_clerk",
                (Part(text=content),),
                custom_id=f"rc-{state.turn + 1}",
                system_extra=intent_prefix(world),
            )
        )
        return res.parsed if isinstance(res.parsed, RulingOutput) else None

    async def _lorekeeper(
        self, world: World, state: GameState, text: str, candidates, caller: AgentCaller, turn: int
    ) -> list[int]:
        content = json.dumps(
            {
                "player_input": text,
                "location": world.nodes[state.node].name,
                "candidates": [{"seq": e.seq, "text": e.text} for e in candidates],
            },
            ensure_ascii=False,
        )
        res = await caller.call(ModelRequest("lorekeeper", (Part(text=content),), custom_id=f"lk-{turn}"))
        valid = {e.seq for e in candidates}
        return [s for s in res.parsed.keep if s in valid] if isinstance(res.parsed, LoreRanking) else []

    # --- after the turn (H8) ---

    async def post_turn(self, gs: GameSession, result: TurnResult, logged: dict | None = None) -> int:
        """Post-turn step, off the critical path: C13 re-verification, then the Scribe (new ledger
        facts and journal lines). Returns facts added. ``logged`` is the row a replay re-applies:
        its verifier verdicts are used as logged, so a replay never depends on the library cache."""
        if not result.narration or result.meta or gs.state.creation is not None:
            return 0
        caller = AgentCaller(self.client, self.store, gs.id, gs.state.turn)
        state = gs.state.model_copy(deep=True)
        verdicts = await self._verify_npcs(
            gs, state, result, caller, None if logged is None else logged.get("verify", [])
        )
        content = json.dumps(
            {
                "narration": result.narration,
                "events": [e["text"] for e in player_events(result.events)],  # nothing GM-only in the journal
                "location": gs.world.nodes[state.node].name,
                "recent_facts": [e.text for e in state.ledger[-10:]],
            },
            ensure_ascii=False,
        )
        res = None
        if not (logged or {}).get("scribe_skipped"):
            try:
                res = await caller.call(ModelRequest("scribe", (Part(text=content),), custom_id=f"sc-{state.turn}"))
            except SpendCapError:
                res = None
        if res is None and not verdicts:
            return 0
        added = self._apply_scribe(state, res.parsed) if res is not None and isinstance(res.parsed, ScribeOutput) else 0
        gs.state = state
        # Logged as its own row, so a replay runs this step exactly where it ran (S2).
        self.store.log_turn(
            gs.id,
            state.turn,
            "scribe",
            {},
            {"state_hash": state_hash(state), "facts": added, "verify": verdicts, "scribe_skipped": res is None},
        )
        self.autosave(gs)
        gs.last.agents += caller.calls
        return added

    # --- C13: lazy re-verification ---

    def _verify_candidates(self, gs: GameSession, state: GameState, result: TurnResult) -> list[str]:
        """NPCs that just started to matter: attacked or harmed this turn, or present when the
        character was hit."""
        out: list[str] = list(result.attacked)
        for b in result.beats:
            if not b.ok:
                continue
            if b.beat.get("type") == "npc_harm":
                out.append(b.beat["npc"])
            elif b.beat.get("type") == "apply_mechanic":
                out += [n for n in noticed_npcs(gs.world, state) if n in present_npcs(gs.world, state)]
        return [n for n in dict.fromkeys(out) if n not in state.verified_npcs]

    def _source_page(self, module: str, page: int) -> str | None:
        manifest = self.defs.sources.get(module)
        if manifest is None:
            return None
        for book in manifest.books:
            path = self.library / "compiled" / module / "pages" / f"{book.id}.json"
            if book.role == "module" and path.is_file():
                pages = json.loads(path.read_text(encoding="utf-8"))["pages"]
                found = next((p["text"] for p in pages if p["page"] == page), None)
                if found is not None:
                    return found
        return None

    async def _verify_npcs(
        self, gs: GameSession, state: GameState, result: TurnResult, caller: AgentCaller, logged: list[dict] | None
    ) -> list[dict]:
        """C13: the first time an NPC matters, re-read their stat block against its page (Small).
        Verdicts are cached per module in the library and returned for the turn log; a confident
        disagreement fixes this session's NPC health and is listed in ``play_flags.json``."""
        if logged is not None:  # replay: apply what was logged, touch nothing in the library
            for v in logged:
                state.verified_npcs.append(v["npc"])
                if v.get("check"):
                    self._apply_check(gs, state, result, v["npc"], StatCheckOutput.model_validate(v["check"]), False)
            return logged
        if gs.scenario in self.defs.scenarios or "stat_verifier" not in self.defs.agents:
            return []  # hand-written scenarios have no source pages
        out = self.library / "compiled" / gs.scenario
        agent = self.defs.agents["stat_verifier"]
        verdicts: list[dict] = []
        for npc_id in self._verify_candidates(gs, state, result):
            npc = gs.world.npcs[npc_id]
            stats = npc.stats
            page_text = self._source_page(gs.scenario, stats.source_page) if stats and stats.source_page else None
            check: StatCheckOutput | None = None
            if stats is not None and page_text is not None:
                record = {"name": npc.name, "stats": stats.model_dump()}
                prompt = self.defs.prompt_path("stat_verifier").read_text(encoding="utf-8")
                model = self.defs.tiers[agent.tier].model
                key = hashlib.sha256(
                    json.dumps([record, page_text, prompt, model], sort_keys=True).encode()
                ).hexdigest()[:24]
                cache = out / "verify" / f"{npc_id}.json"
                cached = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else None
                if cached is not None and cached.get("key") == key:
                    check = StatCheckOutput.model_validate(cached["result"])
                else:
                    content = json.dumps(
                        {"npc": record, "page": stats.source_page, "page_text": page_text}, ensure_ascii=False
                    )
                    try:
                        res = await caller.call(
                            ModelRequest("stat_verifier", (Part(text=content),), custom_id=f"sv-{npc_id}")
                        )
                    except SpendCapError:
                        break  # not verified: it is tried again next time the NPC matters
                    if isinstance(res.parsed, StatCheckOutput):
                        check = res.parsed
                        cache.parent.mkdir(parents=True, exist_ok=True)
                        cache.write_text(
                            json.dumps({"key": key, "result": check.model_dump()}, indent=1), encoding="utf-8"
                        )
            state.verified_npcs.append(npc_id)
            verdicts.append({"npc": npc_id, "check": check.model_dump() if check else None})
            if check is not None:
                self._apply_check(gs, state, result, npc_id, check, True)
        return verdicts

    def _apply_check(
        self, gs: GameSession, state: GameState, result: TurnResult, npc_id: str, check: StatCheckOutput, write: bool
    ) -> None:
        stats = gs.world.npcs[npc_id].stats
        if stats is None or check.matches or check.health < 0 or check.health == stats.health:
            return
        applied = check.confidence >= self.defs.game.verify_min_confidence
        if applied:
            result.events.extend(fix_npc_health(gs.world, state, npc_id, check.health, check.note))
        if write:
            self._play_flag(
                self.library / "compiled" / gs.scenario, npc_id, stats.source_page or 0, check, stats.health, applied
            )

    def _play_flag(
        self, out: Path, npc_id: str, page: int, check: StatCheckOutput, recorded: int | None, applied: bool
    ) -> None:
        """Listed for a correction. The verifier's free-text note stays out (C10: review.md shows this)."""
        path = out / "play_flags.json"
        flags = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
        book = next((b.id for b in self.defs.sources[out.name].books if b.role == "module"), "?")
        message = (
            f"health re-read in play as {check.health} (compiled {recorded}); "
            + ("applied to the session" if applied else f"not applied (confidence {check.confidence:.2f})")
            + "; add a correction"
        )
        flags = [f for f in flags if f["record"] != npc_id] + [
            {"book": book, "page": page, "record": npc_id, "kind": "npc", "message": message}
        ]
        path.write_text(json.dumps(flags, indent=1), encoding="utf-8")

    def _apply_scribe(self, state: GameState, out: ScribeOutput) -> int:
        added = 0
        for fact in out.facts[: self.defs.game.scribe_max_facts]:
            if fact.strip():
                state.log("fact", fact.strip()[:300], topic="scribe")
                added += 1
        for j in out.journal[: self.defs.game.scribe_max_journal]:
            state.journal.append(JournalEntry(turn=state.turn, title=j.title[:80], text=j.text[:500]))
        for note in out.entities[: self.defs.game.scribe_max_entities]:
            state.log("fact", f"{note.entity}: {note.note}"[:300], refs=[note.entity], topic="scribe")
        return added

    # --- logs ---

    def _recent(self, sid: str, n: int) -> list[dict]:
        if n <= 0:
            return []
        played = [t for t in self.store.turns(sid, last=n * 3) if t["kind"] in PLAY_KINDS]
        return [
            {"player": t["output"].get("player", ""), "narration": t["output"].get("narration", "")}
            for t in played[-n:]
        ]

    def _log(
        self,
        gs: GameSession,
        inp: PlayerInput,
        text: str,
        prose: str,
        events: list[Event],
        outcomes: list[BeatOutcome],
        audit: bool,
        kind: str | None = None,
    ) -> None:
        self.store.log_turn(
            gs.id,
            gs.state.turn,
            kind or inp.kind,
            inp.model_dump(),
            {
                "player": text,
                "narration": prose,
                "events": [e.model_dump() for e in events],
                "beats": [o.model_dump() for o in outcomes],
                "audit": audit,
                "state_hash": state_hash(gs.state),
            },
        )
        self.autosave(gs)


# --- replay (S2) ---


class ReplayReport(BaseModel):
    session: str
    save: str
    turns: int
    identical: bool
    divergence: str = ""


async def replay(harness: Harness, sid: str, save: str) -> ReplayReport:
    """S2: re-run every turn of the current line played after the named ``save``, with the logged
    model responses, in a scratch store. Each turn's state must match the hash logged for it, and
    the end state must match the auto save. Debug edits are re-applied from their logged state."""
    if save == AUTO:
        raise HarnessError("replay needs a named save to start from (the auto save is the latest state)")
    _, raw = harness.store.load(sid, save)
    turn_line, response_line = harness.store.lineage(sid, save)
    session = harness.store.session(sid)
    active = harness.store.turns(sid)
    turns = [t for t in active if t["seq"] not in turn_line]
    responses = harness.store.responses(sid, exclude=response_line)
    with tempfile.TemporaryDirectory(prefix="candlelight-replay-") as tmp:
        scratch = SessionStore(Path(tmp) / "replay.db")
        scratch.create_session(sid, session.scenario, session.title, session.seed, session.dial)
        for t in active:
            if t["seq"] in turn_line:
                scratch.log_turn(sid, t["turn"], t["kind"], t["input"], t["output"])
        client = ModelClient(lambda: harness.defs, SessionLogBackend(responses), CostLog(Path(tmp) / "cost.db"))
        h = Harness(harness.data, client, scratch, harness.library)
        h.readonly_library = True
        gs = h._session(sid, session.scenario, GameState.model_validate_json(raw))
        count = 0

        def diverged(why: str) -> ReplayReport:
            return ReplayReport(session=sid, save=save, turns=count, identical=False, divergence=why)

        last_result: TurnResult | None = None
        try:
            for t in turns:
                result = None
                if t["kind"] == "scribe":
                    if last_result is None:
                        return diverged(f"turn log {t['seq']}: Scribe row without a turn before it")
                    await h.post_turn(gs, last_result, logged=t["output"])
                elif t["kind"] == "creation":
                    h.create(gs, CreationAction.model_validate(t["input"]))
                elif t["kind"] == "debug":
                    gs.state = GameState.model_validate(t["output"]["state"])
                    h.log_debug(gs, t["input"].get("command", "debug"))
                else:
                    result = await h.take_turn(gs, PlayerInput.model_validate(t["input"]))
                count += t["kind"] != "scribe"
                if state_hash(gs.state) != t["output"].get("state_hash"):
                    return diverged(f"turn log {t['seq']} ({t['kind']}): state differs")
                if result is not None and t["output"].get("narration") != result.narration:
                    return diverged(f"turn log {t['seq']}: narration differs")
                if result is not None:
                    last_result = result
        except Exception as e:  # noqa: BLE001 - a replay reports any failure as a divergence
            return diverged(f"turn log entry {count + 1}: {type(e).__name__}: {e}")
        _, final_raw = harness.store.load(sid, AUTO)
        same = state_hash(gs.state) == state_hash(GameState.model_validate_json(final_raw))
        return ReplayReport(
            session=sid,
            save=save,
            turns=count,
            identical=same,
            divergence="" if same else "final state differs from the session's auto save",
        )
