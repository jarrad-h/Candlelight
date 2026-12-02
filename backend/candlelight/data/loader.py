"""DataLoader: read, validate and cross-check every definition in ``data/`` and ``mods/``.

Rules (data/README.md): files are ``<type>/<id>.json`` with snake_case IDs; unknown fields,
unknown type folders and bad references are errors; a ``mods/`` file with the same ID
replaces the ``data/`` one; ``mods/game.json`` overrides only the fields it lists. Any error
stops the load and every error is reported with its file and field. ``DataStore`` keeps the
last good load so a failed hot reload (D7) changes nothing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from candlelight.data.models import (
    DEFINITION_TYPES,
    Agent,
    Definition,
    DialPreset,
    GameSettings,
    Scenario,
    SourceManifest,
    StyleBible,
    Theme,
    Tier,
    TimeCosts,
)
from candlelight.data.module_graph import check_module_graph
from candlelight.data.system_schema import check_system_schema

ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
GAME_FILE = "game.json"
TIME_FILE = "time_costs.json"  # E11
TOP_FILES = (GAME_FILE, TIME_FILE)  # single files at the top of data/ (mods override field by field)
IGNORED_FILES = {"README.md", ".gitkeep"}


class DataError(Exception):
    """Invalid data. ``errors`` lists every problem as ``<file>: <field>: <message>``."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("invalid data:\n  " + "\n  ".join(errors))


@dataclass(frozen=True)
class Definitions:
    """One validated, cross-checked snapshot of all definitions."""

    game: GameSettings
    time_costs: TimeCosts = field(default_factory=lambda: TimeCosts())
    tiers: dict[str, Tier] = field(default_factory=dict)
    agents: dict[str, Agent] = field(default_factory=dict)
    dial_presets: dict[str, DialPreset] = field(default_factory=dict)
    themes: dict[str, Theme] = field(default_factory=dict)
    style_bibles: dict[str, StyleBible] = field(default_factory=dict)
    scenarios: dict[str, Scenario] = field(default_factory=dict)
    sources: dict[str, SourceManifest] = field(default_factory=dict)
    origins: dict[str, str] = field(default_factory=dict, compare=False)
    prompts_dir: Path = Path("prompts")

    def prompt_path(self, agent_id: str) -> Path:
        return self.prompts_dir / self.agents[agent_id].prompt


def _rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _pydantic_errors(where: str, exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "(file)"
        msg = e["msg"]
        if e["type"] == "extra_forbidden":
            msg = "unknown field"
        out.append(f"{where}: {loc}: {msg}")
    return out


def _read_json(path: Path, where: str, errors: list[str]) -> Any:
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as e:
        errors.append(f"{where}: (file): invalid JSON at line {e.lineno} column {e.colno}: {e.msg}")
    except OSError as e:
        errors.append(f"{where}: (file): cannot read: {e}")
    return None


def _scan(base: Path, root: Path, errors: list[str]) -> tuple[dict[str, Any], dict[str, dict]]:
    """Raw JSON from one tree (data/ or mods/): {top file: raw} and {type: {id: (raw, where)}}."""
    tops: dict[str, Any] = {}
    found: dict[str, dict] = {t: {} for t in DEFINITION_TYPES}
    if not base.is_dir():
        return tops, found
    for entry in sorted(base.iterdir()):
        where = _rel(entry, root)
        if entry.name in IGNORED_FILES or entry.name.startswith("."):
            continue
        if entry.is_file():
            if entry.name in TOP_FILES:
                raw = _read_json(entry, where, errors)
                if raw is not None and not isinstance(raw, dict):
                    errors.append(f"{where}: (file): must be a JSON object")
                elif raw is not None:
                    tops[entry.name] = raw
            else:
                errors.append(f"{where}: (file): unexpected file; definitions live in <type>/<id>.json")
            continue
        if entry.name not in DEFINITION_TYPES:
            known = ", ".join(sorted(DEFINITION_TYPES))
            errors.append(f"{where}: (folder): unknown definition type (known: {known})")
            continue
        for f in sorted(entry.rglob("*")):
            fwhere = _rel(f, root)
            if f.is_dir() or f.name in IGNORED_FILES or f.name.startswith("."):
                continue
            if f.suffix != ".json":
                errors.append(f"{fwhere}: (file): not a .json file")
                continue
            if f.parent != entry:
                errors.append(f"{fwhere}: (file): definitions must sit directly in {entry.name}/")
                continue
            def_id = f.stem
            if not ID_RE.match(def_id):
                errors.append(f"{fwhere}: (file): ID '{def_id}' must be lowercase snake_case")
                continue
            raw = _read_json(f, fwhere, errors)
            if raw is None:
                continue
            if not isinstance(raw, dict):
                errors.append(f"{fwhere}: (file): must be a JSON object")
                continue
            found[entry.name][def_id] = (raw, fwhere)
    return tops, found


def load_definitions(
    data_dir: Path, mods_dir: Path | None = None, prompts_dir: Path | None = None, root: Path | None = None
) -> Definitions:
    """Load and validate everything; raise ``DataError`` listing every problem."""
    root = root or data_dir.parent
    prompts_dir = prompts_dir or root / "prompts"
    errors: list[str] = []

    tops, found = _scan(data_dir, root, errors)
    if mods_dir is not None:
        mod_tops, mod_found = _scan(mods_dir, root, errors)
        for name, raw in mod_tops.items():
            tops[name] = {**tops.get(name, {}), **raw}
        for type_name, items in mod_found.items():
            found[type_name].update(items)  # same ID replaces the data/ file completely

    game = GameSettings()
    if GAME_FILE in tops:
        try:
            game = GameSettings.model_validate(tops[GAME_FILE])
        except ValidationError as e:
            errors.extend(_pydantic_errors(GAME_FILE + " (data + mods)", e))
    time_costs = TimeCosts()
    if TIME_FILE in tops:
        try:
            time_costs = TimeCosts.model_validate(tops[TIME_FILE])
        except ValidationError as e:
            errors.extend(_pydantic_errors(TIME_FILE + " (data + mods)", e))

    parsed: dict[str, dict[str, Definition]] = {t: {} for t in DEFINITION_TYPES}
    origins: dict[str, str] = {}
    for type_name, items in found.items():
        model = DEFINITION_TYPES[type_name]
        for def_id, (raw, where) in sorted(items.items()):
            if "id" in raw and raw["id"] != def_id:
                errors.append(f"{where}: id: '{raw['id']}' does not match the file name '{def_id}'")
                continue
            try:
                parsed[type_name][def_id] = model.model_validate(raw)
                origins[f"{type_name}/{def_id}"] = where
            except ValidationError as e:
                errors.extend(_pydantic_errors(where, e))

    defs = Definitions(game=game, time_costs=time_costs, origins=origins, prompts_dir=prompts_dir, **parsed)  # type: ignore[arg-type]
    errors.extend(check_references(defs))
    if errors:
        raise DataError(errors)
    return defs


def check_references(defs: Definitions) -> list[str]:
    """Cross-file checks: every ID one definition names must exist."""
    from candlelight.llm.schemas import OUTPUT_SCHEMAS, TOOL_SETS  # local: codex imports data

    errors: list[str] = []
    for agent_id, agent in defs.agents.items():
        where = defs.origins.get(f"agents/{agent_id}", agent_id)
        if agent.tier not in defs.tiers:
            errors.append(f"{where}: tier: unknown tier '{agent.tier}'")
        if agent.escalation.to_tier is not None and agent.escalation.to_tier not in defs.tiers:
            errors.append(f"{where}: escalation.to_tier: unknown tier '{agent.escalation.to_tier}'")
        if agent.output_schema not in OUTPUT_SCHEMAS:
            errors.append(
                f"{where}: output_schema: unknown schema '{agent.output_schema}' "
                f"(known: {', '.join(sorted(OUTPUT_SCHEMAS))})"
            )
        if agent.tools is not None and agent.tools not in TOOL_SETS:
            errors.append(f"{where}: tools: unknown tool set '{agent.tools}' (known: {', '.join(sorted(TOOL_SETS))})")
        prompt = defs.prompts_dir / agent.prompt
        if Path(agent.prompt).is_absolute() or ".." in Path(agent.prompt).parts or not prompt.is_file():
            errors.append(f"{where}: prompt: no file prompts/{agent.prompt}")
        if agent.task_prompt is not None:
            task = Path(agent.task_prompt)
            if task.is_absolute() or ".." in task.parts or not (defs.prompts_dir / task).is_file():
                errors.append(f"{where}: task_prompt: no file prompts/{agent.task_prompt}")
        for skill in agent.skills:
            path = Path(skill)
            if path.is_absolute() or ".." in path.parts or not (defs.prompts_dir / path).is_file():
                errors.append(f"{where}: skills: no file prompts/{skill}")
        if agent.estimate_output_tokens > agent.output_budget_tokens:
            errors.append(f"{where}: estimate_output_tokens: larger than output_budget_tokens")

    if defs.game.narrator_warn_tier not in defs.tiers:
        errors.append(f"game.json: narrator_warn_tier: unknown tier '{defs.game.narrator_warn_tier}'")
    for preset_id, preset in defs.dial_presets.items():
        if preset.narrator_tier not in defs.tiers:
            where = defs.origins.get(f"dial_presets/{preset_id}", preset_id)
            errors.append(f"{where}: narrator_tier: unknown tier '{preset.narrator_tier}'")

    for src_id, manifest in defs.sources.items():
        where = defs.origins.get(f"sources/{src_id}", src_id)
        if manifest.kind == "module":
            target = defs.sources.get(manifest.system or "")
            if target is None or target.kind != "system":
                errors.append(f"{where}: system: unknown system manifest '{manifest.system}'")

    for sc_id, scenario in defs.scenarios.items():
        where = defs.origins.get(f"scenarios/{sc_id}", sc_id)
        for problem in check_system_schema(scenario.system, set(defs.dial_presets)):
            errors.append(f"{where}: system: {problem}")
        for problem in check_module_graph(scenario.module, scenario.system, set(defs.dial_presets)):
            errors.append(f"{where}: module: {problem}")
    return errors


class DataStore:
    """Holds the current definitions; ``reload`` swaps them only if the new load is valid (D7)."""

    def __init__(self, data_dir: Path, mods_dir: Path | None, prompts_dir: Path, root: Path | None = None):
        self._args = (data_dir, mods_dir, prompts_dir, root)
        self.current = load_definitions(*self._args)

    def reload(self) -> list[str]:
        """Returns the errors of a failed reload (old data kept), or [] on success."""
        try:
            new = load_definitions(*self._args)
        except DataError as e:
            return e.errors
        self.current = new
        return []


def load_repo_definitions() -> Definitions:
    from candlelight import paths

    return load_definitions(paths.data_dir(), paths.mods_dir(), paths.prompts_dir(), paths.repo_root())


def repo_store() -> DataStore:
    from candlelight import paths

    return DataStore(paths.data_dir(), paths.mods_dir(), paths.prompts_dir(), paths.repo_root())
