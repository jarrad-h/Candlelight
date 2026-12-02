"""Writes the fake-backend responses for the Lantern Wreck test module (m3).

Run from the repo root after changing ``lantern_wreck_graph.json`` or the records below:
``uv run python backend/tests/fixtures/codex/make_module_fakes.py``. ``test_codex_module``
checks the committed files match. Original test content only.
"""

from __future__ import annotations

import json
from pathlib import Path

from candlelight.codex.module_wire import graph_to_wire
from candlelight.data.module_graph import ModuleGraph

HERE = Path(__file__).parent
OUT = HERE.parent / "fake_responses"
PAGE = "{{meta.page}}"


def rec(kind, id, name, summary, details=(), secret=False, fields=None, conf=0.9):
    return {
        "kind": kind, "id": id, "name": name, "summary": summary, "details": list(details), "secret": secret,
        "fields": [{"key": k, "value": v} for k, v in (fields or {}).items()],
        "dice": "", "zero_based": False, "rows": [], "source_page": PAGE, "confidence": conf,
    }  # fmt: skip


EXTRACT = [
    (
        ["THE LANTERN WRECK"],
        [
            rec(
                "background",
                "lantern_premise",
                "The Lantern",
                "A dark ore hauler; the claim is yours if nobody objects.",
            ),
            rec(
                "background",
                "lantern_truth",
                "What really happened",
                "The captain smuggled a core and vented the crew.",
                secret=True,
            ),
        ],
    ),
    (
        ["AIRLOCK AND CARGO HOLD"],
        [
            rec(
                "location",
                "airlock",
                "Airlock",
                "A cold airlock where the players dock.",
                fields={"exit_1": "hatch to the cargo hold"},
            ),
            rec(
                "location",
                "cargo_hold",
                "Cargo Hold",
                "Stacked crates; one marked with radiation warnings.",
                fields={"exit_1": "ladder to the bridge", "exit_2": "door aft to the engine room"},
            ),
            rec(
                "clue",
                "manifest_mismatch",
                "Cargo manifest",
                "Lists ore, but a crate is marked for radiation.",
                secret=True,
            ),
            rec(
                "npc",
                "loader_drone",
                "Loader Drone",
                "A damaged drone guarding the marked crate.",
                fields={"grit": "40", "reflex": "25", "health": "8", "attack": "clamp, 1d5 damage"},
            ),
        ],
    ),
    (
        ["THE BRIDGE"],
        [
            rec("location", "bridge", "The Bridge", "Dim, smells of stale coffee.", fields={"exit_1": "ladder down"}),
            rec("clue", "captains_log", "Captain's log", "Locked; a Wits check reads the venting order.", secret=True),
            rec(
                "npc",
                "oda_renn",
                "Oda Renn",
                "The frightened captain hiding behind the console.",
                details=["Wants the players gone", "Talks fast"],
                fields={"grit": "30", "wits": "45", "health": "10"},
            ),
        ],
    ),
    (
        ["ENGINE ROOM"],
        [
            rec(
                "location", "engine_room", "Engine Room", "Hot, faintly glowing air.", fields={"exit_1": "door forward"}
            ),
            rec("clue", "burn_marks", "Burn marks", "Where a second core was bolted in.", secret=True),
            rec("hazard", "engine_radiation", "Radiation", "Entering deals damage.", fields={"damage": "3"}),
            rec(
                "timer",
                "core_countdown",
                "Core going critical",
                "The core goes critical after boarding.",
                fields={"turns": "10"},
            ),
        ],
    ),
    (
        ["ENDINGS"],
        [
            rec("ending", "proof", "Salvage with proof", "Leave with proof; the court rules for you."),
            rec("ending", "no_proof", "Away with nothing", "Leave without proof."),
            rec("ending", "lost", "Lost aboard", "Fall aboard."),
        ],
    ),
]

CLASSIFY = [
    (["THE LANTERN WRECK"], "other", ["premise"]),
    (["AIRLOCK AND CARGO HOLD"], "stat_block", ["locations", "npcs"]),
    (["THE BRIDGE"], "npc", ["locations", "npcs"]),
    (["ENGINE ROOM"], "location", ["hazards"]),
    (["ENDINGS"], "other", ["endings"]),
]


def nums(name, fields, kind="stat_block"):
    return {"kind": kind, "name": name, "fields": [{"key": k, "value": v} for k, v in fields.items()], "dice": "",
            "rows": [], "source_page": PAGE}  # fmt: skip


# The second pass misreads the drone's health (10 vs 8), so the settle step (C6) has work to do.
SECOND = [
    (["AIRLOCK AND CARGO HOLD"], [nums("Loader Drone", {"grit": "40", "reflex": "25", "health": "10"})]),
    (["THE BRIDGE"], [nums("Oda Renn", {"grit": "30", "wits": "45", "health": "10"})]),
    (
        ["ENGINE ROOM"],
        [nums("Radiation", {"damage": "3"}, "number"), nums("Core going critical", {"turns": "10"}, "number")],
    ),
]

SETTLE = [
    (["AIRLOCK AND CARGO HOLD"], [{
        "id": "loader_drone", "resolved": True, "note": "health is 8 on the page",
        "record": EXTRACT[1][1][3],
    }]),
]  # fmt: skip


def main() -> None:
    graph = ModuleGraph.model_validate_json((HERE / "lantern_wreck_graph.json").read_text(encoding="utf-8"))
    wire = graph_to_wire(graph)
    for name, section in wire.items():
        write(
            f"codex_module_{name}",
            {"_comment": f"Lantern Wreck test module, compile section {name} (generated)", "default": section},
        )
    write("codex_module_extractor", {
        "_comment": "Lantern Wreck test module records (generated by make_module_fakes.py)",
        "rules": [{"match": m, "response": {"records": r}} for m, r in EXTRACT],
        "default": {"records": []},
    })  # fmt: skip
    write("codex_second_pass", {
        "_comment": "Second pass for the Lantern Wreck (generated); misreads the drone's health on purpose",
        "rules": [{"match": m, "response": {"records": r}} for m, r in SECOND],
        "default": {"records": []},
    })  # fmt: skip
    write("codex_settler", {
        "_comment": "C6 settle for the Lantern Wreck (generated)",
        "rules": [{"match": m, "response": {"records": r}} for m, r in SETTLE],
        "default": {"records": []},
    })  # fmt: skip
    cls_path = OUT / "codex_page_classifier.json"
    cls = json.loads(cls_path.read_text(encoding="utf-8"))
    cls["rules"] = [r for r in cls["rules"] if not r.get("module")] + [
        {"match": m, "module": True, "response": classified(t, topics)} for m, t, topics in CLASSIFY
    ]  # fmt: skip
    cls_path.write_text(json.dumps(cls, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def classified(page_type: str, topics: list[str]) -> dict:
    return {"page_type": page_type, "needs_extraction": True, "topics": topics, "confidence": 0.9}


def write(agent: str, data: dict) -> None:
    (OUT / f"{agent}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
