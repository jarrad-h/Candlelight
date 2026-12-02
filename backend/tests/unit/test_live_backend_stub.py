"""The live backend's batch handling and response parsing, against a stub client (no network)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from candlelight.data.loader import DataStore
from candlelight.engine.beats import BEAT_TYPES
from candlelight.llm.backends import AnthropicBackend, parse_message
from candlelight.llm.client import ModelClient
from candlelight.llm.types import ModelRequest, Part
from candlelight.store.cost_log import CostLog
from conftest import build_tree

OK_TEXT = '{"page_type": "rules", "needs_extraction": true, "topics": [], "confidence": 0.9}'


def message(text=OK_TEXT, stop="end_turn"):
    usage = NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=50, cache_creation_input_tokens=0)
    return NS(usage=usage, stop_reason=stop, model="model-small-a", content=[NS(type="text", text=text)])


class StubBatches:
    def __init__(self, statuses, results):
        self.statuses = list(statuses)
        self.results_by_id = results
        self.created = 0
        self.cancelled = 0
        self.ids: list[str] = []

    async def create(self, requests):
        self.created += 1
        self.ids = [r["custom_id"] for r in requests]
        return NS(id="batch_1", processing_status="in_progress")

    async def retrieve(self, batch_id):
        status = self.statuses.pop(0) if self.statuses else "ended"
        return NS(
            id=batch_id,
            processing_status=status,
            request_counts=NS(processing=0 if status == "ended" else 1, succeeded=0, errored=0),
        )

    async def cancel(self, batch_id):
        self.cancelled += 1

    async def results(self, batch_id):
        async def gen():
            for cid in self.ids:
                if cid in self.results_by_id:
                    yield NS(custom_id=cid, result=self.results_by_id[cid])

        return gen()


def make_backend(tmp_path: Path, batches: StubBatches, timeout=86400) -> AnthropicBackend:
    backend = AnthropicBackend.__new__(AnthropicBackend)  # skip __init__: no real client
    backend.client = NS(messages=NS(batches=batches))
    backend.recordings = tmp_path / "recordings"
    backend.batches = tmp_path / "batches"
    backend.poll_seconds = 0
    backend.timeout_seconds = timeout
    return backend


@pytest.fixture
def client_for(tmp_path):
    tree = build_tree(tmp_path / "tree")
    store = DataStore(tree / "data", tree / "mods", tree / "prompts", tree)

    def make(backend):
        return ModelClient(lambda: store.current, backend, CostLog(tmp_path / "cost.db"))

    return make


def reqs(n=2):
    return [ModelRequest(agent_id="test_agent", parts=(Part(text=f"page {i}"),), custom_id=f"c{i}") for i in range(n)]


def test_batch_results_mapped_by_custom_id_with_errors(tmp_path, client_for):
    stub = StubBatches(
        ["in_progress", "ended"],
        {
            "c0": NS(type="succeeded", message=message()),
            "c1": NS(
                type="errored", error=NS(type="error", error=NS(type="invalid_request_error", message="bad effort"))
            ),
        },
    )
    client = client_for(make_backend(tmp_path, stub))
    ok, bad = asyncio.run(client.call_many(reqs(), session="s"))
    assert ok.parsed.page_type == "rules" and ok.batch
    assert bad.parsed is None and "invalid_request_error: bad effort" in bad.error
    rows = client.cost_log.rows("s")
    assert len(rows) == 2 and rows[0]["cache_read_tokens"] == 50
    assert (tmp_path / "recordings" / "test_agent").is_dir()  # live responses recorded for replay
    assert not list((tmp_path / "batches").glob("*.json"))  # pending marker removed once collected


def test_interrupted_batch_is_resumed_not_resubmitted(tmp_path, client_for):
    stub = StubBatches(
        ["in_progress"], {"c0": NS(type="succeeded", message=message()), "c1": NS(type="succeeded", message=message())}
    )

    async def boom(*_):
        raise KeyboardInterrupt

    real_retrieve = stub.retrieve
    stub.retrieve = boom
    client = client_for(make_backend(tmp_path, stub))
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(client.call_many(reqs(), session="s"))
    assert stub.created == 1 and list((tmp_path / "batches").glob("*.json"))

    stub.retrieve = real_retrieve
    results = asyncio.run(client.call_many(reqs(), session="s"))
    assert stub.created == 1  # same batch, not paid for twice
    assert all(r.parsed is not None for r in results)


def test_timed_out_batch_is_cancelled_and_finished_results_kept(tmp_path, client_for):
    stub = StubBatches(
        ["in_progress", "canceling", "ended"],
        {"c0": NS(type="succeeded", message=message()), "c1": NS(type="canceled")},
    )
    client = client_for(make_backend(tmp_path, stub, timeout=-1))
    ok, cancelled = asyncio.run(client.call_many(reqs(), session="s"))
    assert stub.cancelled == 1
    assert ok.parsed is not None and cancelled.error == "batch request canceled"


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_and_truncation_are_errors(stop):
    resp = parse_message("c", message(stop=stop), 0.1)
    assert resp.text is None and resp.error == f"stopped: {stop}" and resp.usage.input_tokens == 100


def test_narrator_tool_calls_become_beats_and_params_carry_tools():
    import json

    from candlelight.llm.backends import build_params
    from candlelight.llm.client import make_client
    from conftest import REPO

    store = DataStore(REPO / "data", REPO / "mods", REPO / "prompts", REPO)
    client = make_client(
        lambda: store.current, REPO, Path("/nonexistent"), Path("/tmp/cl-cost-stub.db"), backend="fake"
    )
    call = client.resolve(ModelRequest("narrator", (Part(text="{}"),), custom_id="nr-1"))
    params = build_params(call)
    names = [t["name"] for t in params["tools"]]
    assert (
        names
        == [
            "reveal",
            "move_to",
            "npc_mood",
            "set_flag",
            "offer_choices",
            "request_check",
            "ruling",
            "apply_mechanic",
            "npc_harm",
            "relocate_clue",
        ]
        + [n for n in BEAT_TYPES][10:]
    )  # later beats keep their order after these
    assert names == list(BEAT_TYPES)
    assert "output_config" not in params and params["tools"][-1]["cache_control"]["type"] == "ephemeral"
    assert all("type" not in t["input_schema"].get("properties", {}) for t in params["tools"])
    usage = NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    msg = NS(
        usage=usage,
        stop_reason="tool_use",
        model="m",
        content=[
            NS(type="text", text="You step in. "),
            NS(type="text", text="Cold."),
            NS(type="tool_use", name="move_to", input={"node": "hab_corridor"}),
            NS(type="tool_use", name="offer_choices", input={"choices": ["A", "B"]}),
        ],
    )
    resp = parse_message("nr-1", msg, 0.1, tools=True)
    assert json.loads(resp.text) == {
        "text": "You step in. Cold.",
        "beats": [{"type": "move_to", "node": "hab_corridor"}, {"type": "offer_choices", "choices": ["A", "B"]}],
    }
