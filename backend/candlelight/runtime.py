"""Builds the running pieces from the repo (data store, model client, session store, harness),
for the API, the debug console and the smoke session alike."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from candlelight import paths
from candlelight.data.loader import DataStore, repo_store
from candlelight.harness.fakes import FAKE_HANDLERS
from candlelight.harness.turn import Harness
from candlelight.llm.client import make_client
from candlelight.store.cost_log import CostLog
from candlelight.store.sessions import SessionStore

DEBUG_ENV = "CANDLELIGHT_DEBUG"


def debug_enabled() -> bool:
    """D1: debug routes, panel and commands exist only with CANDLELIGHT_DEBUG=1."""
    return os.environ.get(DEBUG_ENV, "").strip() == "1"


@dataclass
class Runtime:
    data: DataStore
    harness: Harness
    cost_log: CostLog
    library: Path


def build_runtime(
    var: Path | None = None, library: Path | None = None, backend: str | None = None, data: DataStore | None = None
) -> Runtime:
    data = data or repo_store()
    var = var or paths.var_dir()
    library = library or paths.library_dir()
    client = make_client(
        lambda: data.current,
        paths.repo_root(),
        library,
        var / "candlelight.db",
        backend=backend,
        handlers=FAKE_HANDLERS,
    )
    harness = Harness(data, client, SessionStore(var / "sessions.db"), library)
    return Runtime(data, harness, client.cost_log, library)
