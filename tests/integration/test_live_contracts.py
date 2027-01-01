"""Node runs against a real server: the output contract goes out strict, the
input gate refuses a bad input, and a typed input arrives as JSON."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest

from minimal_sdk import (
    InputRejected,
    MinimalClient,
    output_schema_for,
    query,
    query_result,
    strict_compatible,
)


@dataclass
class Part:
    sku: str
    qty: int


@dataclass
class Order:
    parts: list[Part]
    note: str | None = None


def _tool(request: dict[str, Any], name: str) -> dict[str, Any] | None:
    for tool in request.get("tools", []):
        if tool["function"]["name"] == name:
            return dict(tool["function"])
    return None


async def test_an_output_contract_is_sent_strict(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    assert strict_compatible(output_schema_for(Order))
    provider.script.extend([[("submit_result", {"parts": [{"sku": "a", "qty": 1}], "note": None})]])
    order = await query_result("list the parts", Order, live)
    assert order == Order([Part("a", 1)])
    submit = _tool(provider.requests[0], "submit_result")
    assert submit is not None and submit.get("strict") is True
    assert submit["parameters"]["additionalProperties"] is False


async def test_a_node_ignores_the_projects_agents_md(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    (arena.project / "AGENTS.md").write_text("House rule: ZEBRA-MARKER-7.\n")
    async with MinimalClient(live) as client:
        await client.trust.decide(arena.project, True)
    provider.script.extend(["ok"])
    [_ async for _ in query("hi", live)]  # a plain agent reads it
    assert "ZEBRA-MARKER-7" in json.dumps(provider.requests[-1]["messages"][0])
    provider.script.extend([[("submit_result", {"parts": [], "note": None})]])
    await query_result("list the parts", Order, live)
    assert "ZEBRA-MARKER-7" not in json.dumps(provider.requests[-1]["messages"])


async def test_a_bad_input_is_rejected_before_the_model_runs(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    with pytest.raises(InputRejected, match="input"):
        await query_result({"sku": "a", "qty": "two"}, Order, live, input_type=Part)
    with pytest.raises(InputRejected, match="not JSON"):
        await query_result("three bolts", Order, live, input_type=Part)
    assert provider.requests == []  # the model never ran

    provider.script.extend([[("submit_result", {"parts": [{"sku": "a", "qty": 2}], "note": "x"})]])
    order = await query_result(Part("a", 2), Order, live, input_type=Part)
    assert order == Order([Part("a", 2)], "x")
    user = [m for m in provider.requests[0]["messages"] if m["role"] == "user"][-1]
    assert '"qty": 2' in json.dumps(user["content"]).replace('\\"', '"')
