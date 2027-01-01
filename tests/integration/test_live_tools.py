"""Phase 2 against a real minimal-server and its sdk-tools plugin."""

from __future__ import annotations

import asyncio
import json

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    MinimalClient,
    ResultMessage,
    ToolExecution,
    Toolset,
    query,
    tool,
)

calls: list[tuple[float, float]] = []
cancelled: list[str] = []


@tool
def add(a: float, b: float) -> str:
    """Add two numbers."""
    calls.append((a, b))
    return str(a + b)


@tool
async def wait_forever() -> str:
    """Never returns on its own."""
    try:
        await asyncio.sleep(3600)
    except asyncio.CancelledError:
        cancelled.append("wait_forever")
        raise
    return "unreachable"


CALC = Toolset("calc", [add, wait_forever])


def tool_messages(request: dict) -> list[dict]:
    return [m for m in request["messages"] if m.get("role") == "tool"]


async def test_model_calls_a_python_tool(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    calls.clear()
    provider.script.extend([[("sdk__calc__add", {"a": 2, "b": 3})], "The sum is 5."])
    live.agent = AgentDefinition(prompt="You add numbers with the add tool.", toolsets=[CALC])

    items = [i async for i in query("what is 2+3?", live)]

    assert calls == [(2, 3)]
    executions = [i for i in items if isinstance(i, ToolExecution)]
    assert executions and executions[0].tool_name == "sdk__calc__add"
    finished = [e for e in executions if not e.started]
    assert finished and finished[0].is_error is False
    assert [i.text for i in items if isinstance(i, AssistantMessage) and i.text] == [
        "The sum is 5."
    ]
    assert isinstance(items[-1], ResultMessage) and not items[-1].is_error

    # the model was offered the tool, and got the Python function's result back
    offered = [t["function"]["name"] for t in provider.requests[0].get("tools", [])]
    assert "sdk__calc__add" in offered and "sdk__calc__wait_forever" in offered
    results = tool_messages(provider.requests[1])
    assert results and "5" in json.dumps(results[-1]["content"])


async def test_interrupt_cancels_the_python_task(live, arena, provider, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    cancelled.clear()
    provider.script.extend([[("sdk__calc__wait_forever", {})]])
    live.agent = AgentDefinition(prompt="Wait.", toolsets=[CALC])

    async with MinimalClient(live) as client:
        session = await client.create_session()
        await session.query("wait")
        async for item in session.receive_response():
            if isinstance(item, ToolExecution) and item.started:
                await asyncio.sleep(0.3)  # the call is now running in this process
                await session.interrupt()
            if isinstance(item, ResultMessage):
                assert item.stop_reason == "cancelled"
        for _ in range(50):
            if cancelled:
                break
            await asyncio.sleep(0.05)
        assert cancelled == ["wait_forever"]
        await session.close()


async def test_status_reports_the_served_toolset(live, arena, monkeypatch):
    live.toolsets = [CALC]
    async with MinimalClient(live) as client:
        status = await client.plugin_call("sdk-tools", "status")
        assert status["toolsets"]["calc"]["servers"] == 1
        assert "sdk__calc__add" in status["toolsets"]["calc"]["tools"]
    # the client is gone: the server notices and unpublishes
    async with MinimalClient(live.__class__(server=live.server, autospawn=False)) as observer:
        for _ in range(40):
            status = await observer.plugin_call("sdk-tools", "status")
            if "calc" not in status["toolsets"]:
                break
            await asyncio.sleep(0.1)
        assert "calc" not in status["toolsets"]
        assert "calc" in status["remembered"]
