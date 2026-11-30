"""Repository locations. ``CANDLELIGHT_ROOT`` overrides the root (tests, other checkouts)."""

from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    env = os.environ.get("CANDLELIGHT_ROOT")
    return Path(env).resolve() if env else Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return repo_root() / "data"


def mods_dir() -> Path:
    return repo_root() / "mods"


def prompts_dir() -> Path:
    return repo_root() / "prompts"


def library_dir() -> Path:
    """Git-ignored home of owned books and everything derived from them (C12)."""
    return Path(os.environ.get("CANDLELIGHT_LIBRARY") or repo_root() / "library")


def var_dir() -> Path:
    """Git-ignored local runtime data: the SQLite store and cost log."""
    return Path(os.environ.get("CANDLELIGHT_VAR") or repo_root() / "var")
