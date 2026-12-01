"""A Harness on the repo's data with the fake backend and the rule-driven fakes, in a temp dir."""

from __future__ import annotations

import shutil
from pathlib import Path

from candlelight.data.loader import DataStore
from candlelight.harness.fakes import FAKE_HANDLERS
from candlelight.harness.turn import Harness
from candlelight.llm.client import make_client
from candlelight.store.sessions import SessionStore
from conftest import REPO


def make_harness(tmp: Path, copy_repo: bool = False) -> Harness:
    root = REPO
    if copy_repo:
        root = tmp / "repo"
        for d in ("data", "mods", "prompts"):
            shutil.copytree(REPO / d, root / d)
        shutil.copytree(REPO / "backend/tests/fixtures/fake_responses", root / "backend/tests/fixtures/fake_responses")
    store = DataStore(root / "data", root / "mods", root / "prompts", root)
    client = make_client(
        lambda: store.current, root, tmp / "library", tmp / "cost.db", backend="fake", handlers=FAKE_HANDLERS
    )
    return Harness(store, client, SessionStore(tmp / "sessions.db"), tmp / "library")
