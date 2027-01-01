"""The tool host: serving calls, answering every one, rebinding, closing."""

from __future__ import annotations

import asyncio

import pytest

from minimal_sdk import (
    MinimalClient,
    MinimalError,
    ToolCall,
    ToolResult,
    Toolset,
    tool,
)


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


# --- answering calls ----------------------------------------------------------------------
@tool
def awkward() -> ToolResult:
    """Returns content and display that JSON cannot encode."""
    return ToolResult({(1, 2): "tuple key"}, display={"bad": {1, 2}})


async def test_every_call_is_answered_whatever_the_tool_returned(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [awkward])]
    tools = fake.service.sdk_tools
    async with MinimalClient(options):
        await on_fake(
            fake,
            tools.push(
                {
                    "type": "call",
                    "call_id": "c1",
                    "toolset": "calc",
                    "tool": "awkward",
                    "input": {},
                    "session_id": "s",
                }
            ),
        )
        result = await on_fake(fake, tools.wait_result("c1"))
    assert "tuple key" in result["content"] and not result["is_error"]
    assert "display" not in result


@tool(input_schema={"type": "object", "properties": {"q": {"type": "string"}}})
def explicit(args: dict, call: ToolCall) -> ToolResult:
    """Explicit schema: one dict, plus the call context."""
    return ToolResult(
        f"{args['q']}|{call.call_id}|{call.tool_use_id}|{call.toolset}|{call.tool}", is_error=True
    )


@tool
def nothing() -> None:
    """Returns None."""


async def test_explicit_schema_tools_and_error_results_end_to_end(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [explicit, nothing])]
    tools = fake.service.sdk_tools
    async with MinimalClient(options):
        serve = tools.serves[0]["toolsets"][0]
        assert serve["name"] == "calc"
        assert serve["tools"][0]["input_schema"] == explicit.input_schema
        assert serve["tools"][0]["description"].startswith("Explicit schema")
        await on_fake(
            fake,
            tools.push(
                {
                    "type": "call",
                    "call_id": "c1",
                    "toolset": "calc",
                    "tool": "explicit",
                    "input": {"q": "hi"},
                    "tool_use_id": "tu9",
                    "session_id": "s",
                }
            ),
        )
        await on_fake(
            fake,
            tools.push(
                {"type": "call", "call_id": "c2", "toolset": "calc", "tool": "nothing", "input": {}}
            ),
        )
        first = await on_fake(fake, tools.wait_result("c1"))
        second = await on_fake(fake, tools.wait_result("c2"))
    assert first["content"] == "hi|c1|tu9|calc|explicit" and first["is_error"] is True
    assert second["content"] == "" and second["is_error"] is False


# --- the subscription ---------------------------------------------------------------------
async def test_a_protocol_mismatch_fails_connect(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.ready_protocol = 2
    options.toolsets = [Toolset("calc", [])]
    with pytest.raises(MinimalError, match="protocol 2"):
        async with MinimalClient(options):
            pass


async def test_a_failed_rebind_keeps_the_new_subscription(fake, options):
    @tool
    def ping() -> str:
        "Answers pong."
        return "pong"

    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [ping])]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        session = await client.create_session()
        tools.fail_bind = lambda session_id: True  # every rebind fails from now on
        await on_fake(fake, tools.push(None))  # the server ends the subscription
        host = client.tool_host
        for _ in range(100):
            if host.token == "tok2":
                break
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)  # a torn-down subscription would reconnect by now
        assert host.token == "tok2" and len(tools.serves) == 2
        # Alive, not merely holding the token: no failure, ready, and serving.
        assert host._failure is None and host._ready.is_set()
        assert not host._loop_task.done()
        await on_fake(
            fake,
            tools.push(
                {
                    "type": "call",
                    "call_id": "c9",
                    "session_id": session.session_id,
                    "tool_use_id": "tu",
                    "toolset": "calc",
                    "tool": "ping",
                    "input": {},
                }
            ),
        )
        result = await on_fake(fake, tools.wait_result("c9"))
        assert result["token"] == "tok2" and result["content"] == "pong"
        tools.fail_bind = lambda session_id: False
        await session.close("detach")


async def test_closing_a_session_unbinds_it(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [])]
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.close("detach")
        assert ("tok1", "s1") in fake.service.sdk_tools.unbinds
        assert client.tool_host._bound == set()


async def test_closing_the_client_waits_for_running_tool_calls(fake, options):
    fake.service.sdk_tools.enabled = True
    stopped: list[str] = []

    @tool
    async def long_job() -> str:
        """Runs until cancelled."""
        try:
            await asyncio.sleep(30)
        finally:
            # Cleanup that itself awaits: recorded only if close() waits for
            # the cancelled call to finish, not merely cancels it.
            await asyncio.sleep(0.05)
            stopped.append("long_job")
        return "never"

    options.toolsets = [Toolset("calc", [long_job])]
    client = MinimalClient(options)
    await client.connect()
    host = client.tool_host
    await on_fake(
        fake,
        fake.service.sdk_tools.push(
            {"type": "call", "call_id": "c1", "toolset": "calc", "tool": "long_job", "input": {}}
        ),
    )
    for _ in range(100):
        if host._calls:
            break
        await asyncio.sleep(0.01)
    await client.close()
    assert stopped == ["long_job"] and not host._calls
    # Nothing answers (or reconnects) through the closed client afterwards.
    calls_at_close = len(fake.service.plugin_calls)
    await asyncio.sleep(0.2)
    assert len(fake.service.plugin_calls) == calls_at_close
    assert "c1" not in fake.service.sdk_tools.results
