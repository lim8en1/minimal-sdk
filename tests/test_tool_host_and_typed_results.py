"""The tool host's reconnects and version check, explicit-schema tools,
preset permission slices, and query()'s typed results and cleanup."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass

import pytest

from minimal_sdk import (
    AgentDefinition,
    MinimalClient,
    RunFailed,
    ToolCall,
    Toolset,
    query,
    tool,
)
from minimal_sdk import tools as tools_module
from minimal_sdk.errors import VersionMismatch
from minimal_sdk.query import build_output
from minimal_sdk.session import Session
from minimal_sdk.tools import ToolHost

from .fake_server import FakeStream, text_reply, turn_completed


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


async def collect(agen):
    return [item async for item in agen]


@tool
def echo(text: str) -> str:
    """Echoes."""
    return text


ECHO = Toolset("echo", [echo])


# --- the tool host --------------------------------------------------------------------------


async def test_a_reconnect_survives_a_server_that_is_still_down(fake, options, monkeypatch):
    # Once served, a transport error on the way back (a restarted server not
    # up yet) is retried with backoff, not fatal to the host.
    monkeypatch.setattr(tools_module, "RECONNECT_BACKOFF", (0.01,))
    fake.service.sdk_tools.enabled = True
    options.toolsets = [ECHO]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        host = client.tool_host
        assert host.token == "tok1"
        tools.fail_serves = 2
        await on_fake(fake, tools.queues[0].put(None))  # the server drops us
        for _ in range(200):
            if host.token == "tok2":
                break
            await asyncio.sleep(0.02)
        assert host.token == "tok2" and host._failure is None
        assert not host._loop_task.done() and tools.fail_serves == 0
        await on_fake(
            fake,
            tools.push(
                {
                    "type": "call",
                    "call_id": "c9",
                    "session_id": "s1",
                    "tool_use_id": "tu",
                    "toolset": "echo",
                    "tool": "echo",
                    "input": {"text": "hi"},
                }
            ),
        )
        answer = await on_fake(fake, tools.wait_result("c9"))
        assert answer["token"] == "tok2" and answer["content"] == "hi"


async def test_a_plugin_speaking_another_protocol_fails_before_serving(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.hello_protocol = 2
    options.toolsets = [ECHO]
    with pytest.raises(VersionMismatch, match="protocol 2"):
        async with MinimalClient(options):
            pass
    assert fake.service.sdk_tools.serves == []


@tool(input_schema={"type": "object", "properties": {"x": {"type": "integer"}}})
def context_first(call: ToolCall, args: dict) -> str:
    """The ToolCall comes before the arguments dict."""
    return f"{call.call_id}:{args['x']}"


@tool(input_schema={"type": "object"})
def positional_dict(args, /, call: ToolCall) -> str:
    """The arguments dict is positional-only."""
    return f"{call.call_id}:{sorted(args)}"


@pytest.mark.parametrize(
    ("sdk_tool", "expected"),
    [
        (context_first, "c1:7"),
        (positional_dict, "c1:['x']"),
    ],
)
async def test_an_explicit_schema_tool_gets_its_dict_whatever_the_order(sdk_tool, expected):
    message = {
        "call_id": "c1",
        "session_id": "s1",
        "tool_use_id": "tu",
        "toolset": "t",
        "input": {"x": 7},
    }
    assert await ToolHost._invoke(None, sdk_tool, message) == expected  # type: ignore[arg-type]


# --- presets --------------------------------------------------------------------------------


def test_a_string_toolset_name_is_checked():
    with pytest.raises(ValueError, match="toolset"):
        AgentDefinition(prompt="p", toolsets=["bad__name"]).render("n")
    plugins = AgentDefinition(prompt="p", toolsets=["calc"]).plugin_entries()
    assert plugins == {"sdk-tools": {"options": {"toolsets": ["calc"]}}}


def test_a_null_sdk_tools_slice_is_no_rules():
    AgentDefinition(prompt="p", plugins=[{"sdk-tools": None}]).render("n")


@pytest.mark.parametrize(
    ("slice_", "ok"),
    [
        ({"toolsets": {"calc": "allow"}, "tools": {"sdk__calc__add": "deny"}}, True),
        ({"toolsets": {"calc": "maybe"}}, False),
        ({"tools": {"sdk__calc__add": "Allow"}}, False),
        ({"tools": {"sdk__calc__add": None}}, False),
    ],
)
def test_permission_modes_are_the_servers(slice_, ok):
    agent = AgentDefinition(prompt="p", plugins=[{"sdk-tools": slice_}])
    if ok:
        agent.render("n")
    else:
        with pytest.raises(ValueError, match="mode"):
            agent.render("n")


def test_a_comment_key_is_refused_as_the_server_does():
    # A preset is YAML: its comments are '#', and the server refuses a '//' key
    # anywhere in the frontmatter.
    agent = AgentDefinition(prompt="p", plugins=[{"sdk-tools": {"toolsets": {"//": "x"}}}])
    with pytest.raises(ValueError, match="'//'"):
        agent.render("n")


# --- typed results and query() cleanup ------------------------------------------------------


@dataclass
class Part:
    sku: str


@dataclass
class Line:
    pair: tuple[int, Part]
    tags: tuple[str, ...] = ()


def test_a_fixed_tuple_converts_each_position():
    line = build_output(Line, {"pair": [2, {"sku": "a"}], "tags": ["x", "y"]})
    assert line == Line((2, Part("a")), ("x", "y"))
    with pytest.raises(TypeError, match="2 items"):
        build_output(Line, {"pair": [2]})


def _failing_script(stream_result: dict):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed(**stream_result))
        await stream.drain()

    return script


async def test_query_closes_the_response_before_the_session(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))
    order: list[str] = []
    real_response, real_close = Session.receive_response, Session.close

    def receive_response(self):
        async def tracked():
            try:
                async for message in real_response(self):
                    yield message
            finally:
                order.append("response closed")

        return tracked()

    async def close(self, *args, **kwargs):
        order.append("session closed")
        return await real_close(self, *args, **kwargs)

    monkeypatch.setattr(Session, "receive_response", receive_response)
    monkeypatch.setattr(Session, "close", close)
    fake.service.scripts["s1"] = _failing_script({"result_failure": "no"})
    with pytest.raises(RunFailed):
        await collect(query("x", options, output_type=Part))
    assert order[:2] == ["response closed", "session closed"]


def _close_fails_once(monkeypatch) -> None:
    real_close = Session.close
    failed: list[bool] = []

    async def close(self, *args, **kwargs):
        await real_close(self, *args, **kwargs)
        if not failed:
            failed.append(True)
            raise RuntimeError("close failed")

    monkeypatch.setattr(Session, "close", close)


async def test_a_cleanup_failure_never_hides_run_failed(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))
    _close_fails_once(monkeypatch)
    fake.service.scripts["s1"] = _failing_script({"result_failure": "no"})
    with pytest.raises(RunFailed):
        await collect(query("x", options, output_type=Part))


async def test_a_cleanup_failure_never_hides_the_callers_error(fake, options, monkeypatch):
    _close_fails_once(monkeypatch)

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send_all(text_reply("partial answer"))
        await stream.drain()

    fake.service.scripts["s1"] = script

    async def consume() -> None:
        async with contextlib.aclosing(query("x", options)) as stream:
            async for _ in stream:
                raise ValueError("mine")

    with pytest.raises(ValueError, match="mine"):
        await consume()


async def test_a_cleanup_failure_is_raised_when_nothing_else_is(fake, options, monkeypatch):
    _close_fails_once(monkeypatch)

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    with pytest.raises(RuntimeError, match="close failed"):
        await collect(query("x", options))
