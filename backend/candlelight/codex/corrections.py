"""Hand corrections for a compiled system (C7, m2) or module graph (C9, m3).

``library/compiled/<manifest>/corrections.json`` (git-ignored: corrections quote values from
Jarrad's books) holds a list of entries applied by code after every compile, so a recompile never
loses them and applying them costs nothing::

    [{"target": "stats.credits", "op": "remove", "reason": "no ruling behind it", "page": 17},
     {"target": "mechanics.toxic_atmosphere.steps", "op": "replace", "value": [...], "page": 31}]

Targets: ``<collection>.<id>`` addresses one entry of a list (``stats``, ``mechanics``, ...);
``<collection>.<id>.<field>`` one field of it; a bare top-level field (``crunch_default``) the
field itself. Ops: ``remove`` (an entry), ``replace`` (an entry or field; replacing a missing
entry adds it), ``merge`` (shallow-merge an object into an entry). Richer ops (insert a step at
an index, patch a table row) can be added as new ``op`` values without changing the format.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Container
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

FILE_NAME = "corrections.json"


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(min_length=1)
    op: Literal["remove", "replace", "merge"]
    value: Any = None
    reason: str = ""
    page: int | None = Field(None, ge=1)

    def label(self) -> str:
        page = f" (p.{self.page})" if self.page else ""
        why = f": {self.reason}" if self.reason else ""
        return f"`{self.op}` `{self.target}`{page}{why}"


_LIST = TypeAdapter(list[Correction])


class CorrectionsError(Exception):
    pass


def load(path: Path) -> list[Correction]:
    """An absent file means no corrections. A malformed one is an error, never silently skipped."""
    if not path.is_file():
        return []
    try:
        # utf-8-sig: tolerate the byte-order mark Windows editors add
        return _LIST.validate_python(json.loads(path.read_text(encoding="utf-8-sig")))
    except (json.JSONDecodeError, ValidationError) as e:
        raise CorrectionsError(f"{path}: {str(e).splitlines()[0]}") from e


def _entry_index(items: list, entry_id: str) -> int | None:
    for i, item in enumerate(items):
        if isinstance(item, dict) and item.get("id") == entry_id:
            return i
    return None


def _apply_one(data: dict, c: Correction, fields: Container[str]) -> None:
    parts = c.target.split(".")
    top = parts[0]
    if top not in fields or top in ("schema_version", "module_graph_version", "id"):
        raise CorrectionsError(f"unknown field '{top}'")
    if len(parts) == 1:
        if c.op != "replace":
            raise CorrectionsError("a top-level field can only be replaced")
        data[top] = copy.deepcopy(c.value)
        return
    items = data.get(top)
    if not isinstance(items, list):
        raise CorrectionsError(f"'{top}' is not a list of entries")
    idx = _entry_index(items, parts[1])
    if len(parts) == 2:
        if c.op == "remove":
            if idx is None:
                raise CorrectionsError("no such entry")
            items.pop(idx)
        elif c.op == "replace":
            if not isinstance(c.value, dict):
                raise CorrectionsError("replacing an entry needs an object value")
            value = {"id": parts[1], **copy.deepcopy(c.value)}
            if idx is None:
                items.append(value)
            else:
                items[idx] = value
        else:  # merge
            if idx is None:
                raise CorrectionsError("no such entry")
            if not isinstance(c.value, dict):
                raise CorrectionsError("merge needs an object value")
            items[idx].update(copy.deepcopy(c.value))
        return
    if len(parts) != 3:
        raise CorrectionsError("targets are <field>, <field>.<id> or <field>.<id>.<field>")
    if idx is None:
        raise CorrectionsError("no such entry")
    entry = items[idx]
    field = parts[2]
    if c.op == "remove":
        entry.pop(field, None)
    elif c.op == "replace":
        entry[field] = copy.deepcopy(c.value)
    else:
        if not isinstance(entry.get(field), dict) or not isinstance(c.value, dict):
            raise CorrectionsError("merge needs an object field and an object value")
        entry[field].update(copy.deepcopy(c.value))


def apply[M: BaseModel](schema: M, corrections: list[Correction]) -> tuple[M, list[str], list[str]]:
    """Apply in order. Returns (schema, applied labels, errors). A correction that fails is skipped
    and reported; if the result no longer parses as a schema, the original is returned with the error."""
    data = schema.model_dump(mode="json")
    applied: list[str] = []
    errors: list[str] = []
    for c in corrections:
        trial = copy.deepcopy(data)
        try:
            _apply_one(trial, c, type(schema).model_fields)
        except CorrectionsError as e:
            errors.append(f"correction {c.label()}: {e}")
            continue
        data = trial
        applied.append(c.label())
    try:
        return type(schema).model_validate(data), applied, errors
    except ValidationError as e:
        first = str(e).splitlines()
        return schema, [], errors + [f"corrections make the schema invalid, none applied: {' '.join(first[:3])}"]
