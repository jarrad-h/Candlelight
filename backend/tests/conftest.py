"""Shared fixtures. Tests never call a live model: the backend is forced to fake here too."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

os.environ["CANDLELIGHT_MODEL_BACKEND"] = "fake"

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]


def build_tree(dest: Path, *overlays: Path) -> Path:
    """Copy the good loader fixture to ``dest`` and lay each overlay's files on top."""
    shutil.copytree(FIXTURES / "loader" / "good", dest, dirs_exist_ok=True)
    for overlay in overlays:
        for f in overlay.rglob("*"):
            if f.is_file() and f.name != "expect.txt":
                target = dest / f.relative_to(overlay)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(f, target)
    return dest


@pytest.fixture
def good_tree(tmp_path: Path) -> Path:
    return build_tree(tmp_path / "tree")
