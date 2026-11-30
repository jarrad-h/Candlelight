"""Model client (H1, H2, H9, K1): tiers from data, fake backend, cost log."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from candlelight.data.loader import DataStore
from candlelight.data.models import Tier
from candlelight.llm.backends import FakeBackend, build_params
from candlelight.llm.client import ModelClient, ModelClientError, backend_name
from candlelight.llm.pricing import cost_usd
from candlelight.llm.types import ModelRequest, Part, Usage
from candlelight.store.cost_log import CostLog
from conftest import build_tree

CLASSIFICATION = {"page_type": "rules", "needs_extraction": True, "topics": ["x"], "confidence": 0.9}


@pytest.fixture
def setup(tmp_path: Path):
    tree = build_tree(tmp_path / "tree")
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    (fakes / "test_agent.json").write_text(
        json.dumps(
            {
                "rules": [
                    {
                        "match": ["TABLE PAGE"],
                        "response": {**CLASSIFICATION, "page_type": "table", "topics": ["{{meta.book}}"]},
                    }
                ],
                "default": CLASSIFICATION,
            }
        )
    )
    store = DataStore(tree / "data", tree / "mods", tree / "prompts", tree)
    client = ModelClient(lambda: store.current, FakeBackend(fakes), CostLog(tmp_path / "cost.db"))
    return tree, store, client


def req(text: str, cid: str = "r1", **meta) -> ModelRequest:
    return ModelRequest(agent_id="test_agent", parts=(Part(text=text),), custom_id=cid, meta=meta)


def test_agent_resolves_through_tier(setup):
    _, _, client = setup
    assert client.model_for("test_agent") == ("small", "model-small-a")


def test_changing_tier_mapping_changes_model_called(setup):
    """Milestone 1 'done when': a tier mapping change in data changes which model is called."""
    tree, store, client = setup
    asyncio.run(client.call(req("hello"), session="s"))
    agent_file = tree / "data" / "agents" / "test_agent.json"
    agent_file.write_text(json.dumps({**json.loads(agent_file.read_text()), "tier": "mid"}))
    assert store.reload() == []
    asyncio.run(client.call(req("hello"), session="s"))
    tier_file = tree / "data" / "tiers" / "mid.json"
    tier_file.write_text(json.dumps({**json.loads(tier_file.read_text()), "model": "model-mid-b"}))
    assert store.reload() == []
    asyncio.run(client.call(req("hello"), session="s"))
    rows = client.cost_log.rows("s")
    assert [(r["tier"], r["model"]) for r in rows] == [
        ("small", "model-small-a"),
        ("mid", "model-mid-a"),
        ("mid", "model-mid-b"),
    ]


def test_fake_rules_and_meta_fill(setup):
    _, _, client = setup
    a, b = asyncio.run(client.call_many([req("a TABLE PAGE", "r1", book="core"), req("plain", "r2")], session="s"))
    assert a.parsed.page_type == "table" and a.parsed.topics == ["core"]
    assert b.parsed.page_type == "rules"
    assert a.batch and b.batch  # agent definition says batch


def test_cost_row_written_per_call(setup):
    _, _, client = setup
    res = asyncio.run(client.call(req("x" * 400), session="s1", turn=3))
    (row,) = client.cost_log.rows("s1")
    assert row["agent"] == "test_agent" and row["turn"] == 3 and row["backend"] == "fake"
    assert row["input_tokens"] == res.usage.input_tokens > 100
    assert row["cost_usd"] == pytest.approx(res.cost_usd) and row["ok"] == 1


def test_bad_output_is_an_error_not_a_crash(setup, tmp_path):
    _, _, client = setup
    (tmp_path / "fakes" / "test_agent.json").write_text(json.dumps({"default": {"page_type": "nonsense"}}))
    client.backend._rules.clear()
    res = asyncio.run(client.call(req("x"), session="s"))
    assert res.parsed is None and "does not match page_classification" in res.error
    assert client.cost_log.rows("s")[0]["ok"] == 0


def test_missing_fake_is_reported(setup, tmp_path):
    _, store, _ = setup
    client = ModelClient(lambda: store.current, FakeBackend(tmp_path / "none"), CostLog(tmp_path / "c.db"))
    res = asyncio.run(client.call(req("x"), session="s"))
    assert res.parsed is None and "no fake response" in res.error


def test_custom_ids_checked(setup):
    _, _, client = setup
    with pytest.raises(ModelClientError):
        asyncio.run(client.call(req("x", cid="bad id!"), session="s"))
    with pytest.raises(ModelClientError):
        asyncio.run(client.call_many([req("x", "same"), req("y", "same")], session="s"))


def test_cost_arithmetic_and_batch_discount():
    tier = Tier(
        provider="anthropic",
        model="m",
        input_usd_per_mtok=2,
        output_usd_per_mtok=10,
        cache_read_usd_per_mtok=0.1,
        cache_write_usd_per_mtok=2.5,
        batch_discount=0.5,
    )
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=1_000_000, cache_write_tokens=0)
    assert cost_usd(usage, tier, batch=False) == pytest.approx(2 + 1 + 0.1)
    assert cost_usd(usage, tier, batch=True) == pytest.approx((2 + 1 + 0.1) / 2)


def test_live_params_put_cached_prefix_first(setup):
    _, _, client = setup
    call = client.resolve(
        ModelRequest(
            agent_id="test_agent",
            custom_id="r",
            parts=(Part(text="page"), Part(image_png=b"\x89PNG", image_size=(10, 10))),
        )
    )
    params = build_params(call)
    assert params["model"] == "model-small-a"
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert [c["type"] for c in params["messages"][0]["content"]] == ["image", "text"]
    assert params["output_config"]["format"]["type"] == "json_schema"


def test_backend_defaults_to_fake(monkeypatch):
    monkeypatch.delenv("CANDLELIGHT_MODEL_BACKEND", raising=False)
    assert backend_name() == "fake"
    monkeypatch.setenv("CANDLELIGHT_MODEL_BACKEND", "nonsense")
    with pytest.raises(ModelClientError):
        backend_name()


def test_env_file_with_bom_crlf_and_empty_existing_var(tmp_path, monkeypatch):
    from candlelight.llm.client import load_env_file

    env = tmp_path / ".env"
    env.write_bytes("﻿ANTHROPIC_API_KEY=sk-test-1\r\nexport OTHER_KEY='x'\r\n".encode())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("OTHER_KEY", raising=False)
    load_env_file(env)
    import os

    assert os.environ["ANTHROPIC_API_KEY"] == "sk-test-1" and os.environ["OTHER_KEY"] == "x"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "already-set")
    load_env_file(env)
    assert os.environ["ANTHROPIC_API_KEY"] == "already-set"


def test_live_backend_without_key_is_a_clear_error(tmp_path, monkeypatch):
    import pytest
    from candlelight.data.loader import DataStore
    from candlelight.llm.client import ModelClientError, make_backend
    from conftest import REPO

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    store = DataStore(REPO / "data", REPO / "mods", REPO / "prompts", REPO)
    with pytest.raises(ModelClientError, match="ANTHROPIC_API_KEY is not set"):
        make_backend("live", store.current, tmp_path, tmp_path / "library")
