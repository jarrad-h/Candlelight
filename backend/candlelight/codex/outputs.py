"""Where compiled outputs go (C12), so a bad run never replaces a good result.

A schema or module graph is written to the file play reads (``system_schema.json``,
``module_graph.json``) and its as-compiled copy only when it is valid. Otherwise both go to
``*.rejected.json`` beside them and the last good files stay in place; ``codex correct`` starts
from the rejected compile when there is one, and promotes it once corrections make it valid.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel


def rejected(path: Path) -> Path:
    return path.with_name(path.stem + ".rejected.json")


def write_compiled(out: Path, final: str, raw: str, raw_model: BaseModel, final_model: BaseModel, valid: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pairs = ((out / raw, raw_model), (out / final, final_model))
    for path, model in pairs:
        target = path if valid else rejected(path)
        target.write_text(model.model_dump_json(indent=2), encoding="utf-8")
        if valid:
            rejected(path).unlink(missing_ok=True)


def raw_source(out: Path, raw: str, final: str) -> Path:
    """The compile ``codex correct`` starts from: the latest (rejected) one if any, else the last good."""
    for path in (rejected(out / raw), out / raw, out / final):
        if path.is_file():
            return path
    return out / raw
