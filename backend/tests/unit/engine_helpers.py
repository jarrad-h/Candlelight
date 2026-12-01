"""Shared builders for engine tests: the homebrew scenario as a World, and a ready character."""

from __future__ import annotations

import json

from candlelight.data.module_graph import ModuleGraph
from candlelight.data.system_schema import SystemSchema
from candlelight.engine.creation import CreationAction, creation_act, start_creation
from candlelight.engine.game import new_game
from candlelight.engine.state import GameState
from candlelight.engine.world import World
from conftest import REPO

RAW = json.loads((REPO / "data/scenarios/derelict_station.json").read_text())


def make_world() -> World:
    return World(SystemSchema.model_validate(RAW["system"]), ModuleGraph.model_validate(RAW["module"]))


def created(world: World, seed: int = 11, role: str = "salvager") -> GameState:
    """A finished character standing in the start node."""
    state, _ = start_creation(world, new_game(world, seed, "balanced"))
    state, _ = creation_act(world, state, CreationAction(action="name", name="Rook"))
    while state.creation is not None:
        step = world.system.creation[state.creation.step]
        act = (
            CreationAction(action="choose", options=[role])
            if step.kind == "choice"
            else (CreationAction(action="roll") if step.kind == "roll" else CreationAction(action="continue"))
        )
        state, _ = creation_act(world, state, act)
    return state
