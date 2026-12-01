"""Compiled modules in git-ignored ``library/compiled/`` offered for play next to ``data/scenarios/`` (m3).

A module manifest (``data/sources/<id>.json``, kind ``module``) is playable once the Codex has
written ``library/compiled/<id>/module_graph.json`` and its system's ``system_schema.json``, and
both still validate. Nothing here names a module (C14): any compiled module drops in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from candlelight.data.loader import Definitions
from candlelight.data.models import Scenario
from candlelight.data.module_graph import ModuleGraph, check_module_graph
from candlelight.data.system_schema import SystemSchema, check_system_schema


@dataclass
class LibraryModules:
    """Reads compiled modules, re-reading a file only when it changes."""

    library: Path
    _cache: dict[tuple[str, float, float], Scenario | str] = field(default_factory=dict)

    def scan(self, defs: Definitions) -> tuple[dict[str, Scenario], dict[str, str]]:
        """(playable modules by ID, problems by ID for compiled modules that can't be played)."""
        playable: dict[str, Scenario] = {}
        problems: dict[str, str] = {}
        compiled = self.library / "compiled"
        for mid, manifest in sorted(defs.sources.items()):
            if manifest.kind != "module" or not manifest.system:
                continue
            graph_path = compiled / mid / "module_graph.json"
            system_path = compiled / manifest.system / "system_schema.json"
            if not graph_path.is_file():
                continue
            if not system_path.is_file():
                problems[mid] = f"its system '{manifest.system}' is not compiled on this machine"
                continue
            key = (mid, graph_path.stat().st_mtime, system_path.stat().st_mtime)
            if key not in self._cache:
                self._cache = {k: v for k, v in self._cache.items() if k[0] != mid}
                self._cache[key] = _load(mid, manifest.name, graph_path, system_path, set(defs.dial_presets))
            found = self._cache[key]
            if isinstance(found, str):
                problems[mid] = found
            else:
                playable[mid] = found
        return playable, problems


def _load(mid: str, name: str, graph_path: Path, system_path: Path, presets: set[str]) -> Scenario | str:
    try:
        system = SystemSchema.model_validate_json(system_path.read_text(encoding="utf-8"))
        graph = ModuleGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
    except (ValidationError, ValueError) as e:
        return f"does not load ({str(e).splitlines()[0]}); re-run the Codex"
    errors = check_system_schema(system, presets) + check_module_graph(graph, system, presets)
    if errors:
        return f"{len(errors)} validation errors (first: {errors[0]}); see review.md"
    return Scenario(id=mid, name=name, description="Compiled module (library)", system=system, module=graph)
