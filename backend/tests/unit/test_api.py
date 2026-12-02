"""API (V1 backend, E9 at the boundary, D1): play the homebrew scenario through HTTP + SSE with the
fake backend and check that no hidden text ever crosses the player API."""

from __future__ import annotations

import json

import pytest
from candlelight.api.app import create_app
from candlelight.runtime import build_runtime
from engine_helpers import make_world
from fastapi.testclient import TestClient


def sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        out.append((lines["event"], json.loads(lines["data"])))
    return out


@pytest.fixture
def client(tmp_path):
    rt = build_runtime(var=tmp_path / "var", library=tmp_path / "library", backend="fake")
    with TestClient(create_app(rt, debug=False)) as c:
        c.rt = rt  # type: ignore[attr-defined]
        yield c


def hidden_texts() -> list[str]:
    world = make_world()
    texts = [f.text for f in world.facts.values() if f.visibility == "gm_only"]
    texts += [n.gm_notes for n in world.graph.nodes if n.gm_notes]
    texts += [world.graph.gm_overview, *(c.text for c in world.graph.conclusions)]
    texts += [t.name for n in world.graph.nodes for t in n.timers]
    texts += [f.description for f in world.graph.flags]
    return texts


def test_full_session_over_http_never_leaks(client):
    bodies: list[str] = []
    cfg = client.get("/api/config").json()
    assert cfg["debug"] is False and cfg["scenarios"][0]["id"] == "derelict_station"
    r = client.post("/api/sessions", json={"scenario": "derelict_station"})
    sid = r.json()["session"]
    bodies.append(r.text)
    view = r.json()["view"]
    client.post(f"/api/sessions/{sid}/creation", json={"action": "name", "name": "Rook"})
    while view["creation"] is not None:
        c = view["creation"]
        act = (
            {"action": "choose", "options": [c["options"][0]["id"]]}
            if c["kind"] == "choice"
            else {"action": "roll" if c["kind"] == "roll" else "continue"}
        )
        assert client.get(f"/api/sessions/{sid}/creation/flavour").json()["text"]
        r = client.post(f"/api/sessions/{sid}/creation", json=act)
        bodies.append(r.text)
        view = r.json()["view"]
    assert view["node"]["id"] == "docking_ring" and view["sheet"]["name"] == "Rook"

    inputs = [{"kind": "start"}] + [
        {"kind": "text", "text": t}
        for t in (
            "search the docking ring",
            "go to the habitation corridor",
            "force the bulkhead open",
            "go to the medical bay",
            "talk to the doctor",
            "look around",
            "go back to the corridor",
            "climb the comms room stairs",
            "read the console logs",
            "go back down the stairs",
            "go back to the docking ring",
            "leave station now",
        )
    ]
    rolls = 0
    for inp in inputs:
        r = client.post(f"/api/sessions/{sid}/turn", json=inp)
        assert r.headers["content-type"].startswith("text/event-stream")
        bodies.append(r.text)
        events = sse(r.text)
        assert events[-1][0] == "done", events[-1]
        if not any(k == "narration" for k, _ in events):  # H12: the turn stopped for the Roll button
            state = [d for k, d in events if k == "state"][-1]
            assert state["choices"][0]["kind"] == "roll" and state["pending_check"]
            r = client.post(f"/api/sessions/{sid}/turn", json={"kind": "choice", "choice": "roll"})
            bodies.append(r.text)
            events = sse(r.text)
            rolls += 1
        assert any(k == "narration" for k, _ in events)
    assert rolls >= 1
    final = [d for k, d in events if k == "state"][-1]
    assert final["ending"]["id"] == "escaped_with_truth"
    r = client.post(f"/api/sessions/{sid}/turn", json={"kind": "text", "text": "look"})
    assert sse(r.text)[-1][0] == "error"
    bodies.append(client.get(f"/api/sessions/{sid}").text)
    log = client.get(f"/api/sessions/{sid}/log")
    assert (
        log.status_code == 200 and len(log.json()) == len(inputs) + rolls
    )  # the refused turn after the ending is not logged
    bodies.append(log.text)
    blob = "\n".join(bodies)
    revealed = set(client.rt.harness.get(sid).state.revealed)
    world = make_world()
    unrevealed = [f.text for fid, f in world.facts.items() if f.visibility == "discoverable" and fid not in revealed]
    for text in hidden_texts() + unrevealed:
        assert text not in blob, f"leaked: {text[:60]}"
    for key in ('"rng_state"', '"ledger"', '"flags"', '"gm"', '"beats"', '"motive"'):
        assert key not in blob


def test_saves_and_resume(client):
    sid = client.post("/api/sessions", json={"scenario": "derelict_station"}).json()["session"]
    assert client.post(f"/api/sessions/{sid}/save", json={"name": "fresh"}).json()["saved"] == "fresh"
    client.post(f"/api/sessions/{sid}/creation", json={"action": "roll"})
    names = {s["name"] for s in client.get(f"/api/sessions/{sid}/saves").json()}
    assert names == {"auto", "fresh"}
    view = client.post(f"/api/sessions/{sid}/load", json={"name": "fresh"}).json()["view"]
    assert view["creation"]["step"] == 1
    assert client.get("/api/sessions/nope").status_code == 404


def test_debug_routes_absent_without_debug(client):
    assert client.post("/api/debug/command", json={"command": "help"}).status_code in (404, 405)
    assert client.get("/api/debug/commands").status_code == 404


def test_debug_routes_with_debug(tmp_path):
    rt = build_runtime(var=tmp_path / "var", library=tmp_path / "library", backend="fake")
    with TestClient(create_app(rt, debug=True)) as c:
        sid = c.post("/api/sessions", json={"scenario": "derelict_station", "seed": 7}).json()["session"]
        out = c.post("/api/debug/command", json={"command": "gm-view", "args": [sid]}).json()
        assert out["ok"] and "gm_overview" in out["output"]
        out = c.post("/api/debug/command", json={"command": "force-roll", "args": [sid, "05"]}).json()
        assert out["output"] == "Next rolls: [5]"
        out = c.post("/api/debug/command", json={"command": "jump", "args": [sid, "med_bay"]}).json()
        assert not out["ok"] and "creation" in out["output"]
        assert c.post("/api/debug/command", json={"command": "nope"}).json()["ok"] is False
