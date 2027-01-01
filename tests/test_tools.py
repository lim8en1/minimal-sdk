from __future__ import annotations

import asyncio
import enum
import json
from dataclasses import dataclass
from typing import Annotated, Literal, TypedDict

import pytest

from minimal_sdk import (
    AgentDefinition,
    MinimalClient,
    MinimalError,
    PluginMissing,
    ToolCall,
    ToolResult,
    Toolset,
    tool,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, launched, turn_completed


def on_fake(fake, coro):
    """Run a coroutine on the fake server's loop, awaitably from the test's loop."""
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


# --- schemas ---------------------------------------------------------------------------


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Point(TypedDict):
    x: float
    y: float


@dataclass
class Box:
    label: str
    size: int = 1


def test_schema_from_signature():
    @tool
    def draw(
        shape: Literal["circle", "square"],
        at: Point,
        color: Color,
        box: Box,
        tags: list[str],
        scale: Annotated[float, "zoom factor"] = 1.0,
        note: str | None = None,
        extra: dict | None = None,
    ) -> str:
        """Draw a shape.

        More detail here.
        """
        return "ok"

    assert draw.name == "draw"
    assert draw.description.startswith("Draw a shape.")
    schema = draw.input_schema
    assert schema["type"] == "object"
    props = schema["properties"]
    assert props["shape"] == {"enum": ["circle", "square"]}
    assert props["at"] == {
        "type": "object",
        "required": ["x", "y"],
        "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
    }
    assert props["color"] == {"enum": ["red", "blue"]}
    assert props["box"]["required"] == ["label"]
    assert props["tags"] == {"type": "array", "items": {"type": "string"}}
    assert props["scale"] == {"type": "number", "description": "zoom factor"}
    assert props["note"] == {"type": "string"}
    assert schema["required"] == ["shape", "at", "color", "box", "tags"]


def test_explicit_schema_and_context_param():
    @tool(name="lookup", description="Find a thing", input_schema={"properties": {"q": {}}})
    def find(args: dict, call: ToolCall) -> str:
        return args["q"]

    assert find.name == "lookup" and find.takes_dict
    assert find.input_schema == {"type": "object", "properties": {"q": {}}}
    assert find.context_param == "call"


def test_toolset_rejects_duplicates():
    def a() -> str:
        return ""

    with pytest.raises(ValueError, match="duplicate tool names"):
        Toolset("t", [tool(a), tool(a)])


# --- presets ---------------------------------------------------------------------------


def test_agent_definition_renders_and_installs(tmp_path):
    calc = Toolset("calc", [])
    agent = AgentDefinition(
        prompt="You add numbers.\n",
        tools=["ask_user", {"bash": "ask"}],
        plugins=["tools-fs"],
        toolsets=[calc, "other"],
    )
    name = agent.install(tmp_path)
    assert name.startswith("sdk-") and len(name) == 16
    text = (tmp_path / "agents" / f"{name}.md").read_text()
    assert text.startswith("---\n")
    front, body = text[4:].split("\n---\n", 1)
    fields = {json.loads(k): v for k, v in (line.split(": ", 1) for line in front.splitlines())}
    assert json.loads(fields["name"]) == name
    assert json.loads(fields["hidden"]) is True
    assert "tools" not in fields and "tool_sources" not in fields  # 1.2's keys
    assert json.loads(fields["plugins"]) == {
        "tool-ask": {"enabled_tools": ["ask_user"]},
        "tools-bash": {"enabled_tools": ["bash"], "permissions": {"bash": "ask"}},
        "tools-fs": {},
        "sdk-tools": {"options": {"toolsets": ["calc", "other"]}},
    }
    assert body.strip() == "You add numbers."
    # same definition, same name; a change, a new name
    assert agent.install(tmp_path) == name
    agent.prompt = "Changed."
    assert agent.preset_name() != name


# --- the tool host against the fake plugin ------------------------------------------------


@tool
def add(a: float, b: float) -> float:
    """Add two numbers."""
    return a + b


@tool
async def slow(seconds: float, call: ToolCall) -> str:
    """Sleep."""
    await asyncio.sleep(seconds)
    return f"slept in {call.session_id}"


@tool
def explode() -> str:
    """Always fails."""
    raise ValueError("kaboom")


@tool
def rich() -> ToolResult:
    """Returns a ToolResult."""
    return ToolResult({"rows": 3}, display={"kind": "table"})


CALC = Toolset("calc", [add, slow, explode, rich])


async def test_tool_host_serves_calls(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [CALC]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        assert client.tool_host is not None and client.tool_host.token == "tok1"
        serve = tools.serves[0]
        assert serve["protocol"] == 1
        assert [t["name"] for t in serve["toolsets"][0]["tools"]] == [
            "add",
            "slow",
            "explode",
            "rich",
        ]
        session = await client.create_session()
        assert ("tok1", session.session_id) in tools.binds

        async def call(call_id, tool_name, args):
            await on_fake(
                fake,
                tools.push(
                    {
                        "type": "call",
                        "call_id": call_id,
                        "session_id": session.session_id,
                        "tool_use_id": "tu",
                        "toolset": "calc",
                        "tool": tool_name,
                        "input": args,
                    }
                ),
            )
            return await on_fake(fake, tools.wait_result(call_id))

        r = await call("c1", "add", {"a": 2, "b": 3.5})
        assert r == {"token": "tok1", "call_id": "c1", "content": "5.5", "is_error": False}
        r = await call("c2", "explode", {})
        assert r["is_error"] and "ValueError: kaboom" in r["content"]
        r = await call("c3", "rich", {})
        assert json.loads(r["content"]) == {"rows": 3} and r["display"] == {"kind": "table"}
        r = await call("c4", "nope", {})
        assert r["is_error"] and "unknown tool" in r["content"]
        r = await call("c5", "slow", {"seconds": 0})
        assert r["content"] == f"slept in {session.session_id}"

        # a cancelled call is abandoned without an answer
        await on_fake(
            fake,
            tools.push(
                {
                    "type": "call",
                    "call_id": "c6",
                    "toolset": "calc",
                    "tool": "slow",
                    "input": {"seconds": 30},
                    "session_id": session.session_id,
                }
            ),
        )
        await asyncio.sleep(0.1)
        assert "c6" in client.tool_host._calls
        await on_fake(fake, tools.push({"type": "cancel", "call_id": "c6"}))
        await asyncio.sleep(0.1)
        assert "c6" not in client.tool_host._calls and "c6" not in tools.results
        await session.close("detach")


async def test_tool_host_binds_subagent_children(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [CALC]

    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await asyncio.sleep(0.2)
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = parent
    fake.service.scripts["kid"] = child
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        [_ async for _ in session.receive_response()]
        await session.close("detach")
    # Both bound by this client's token: a child bound with a stale or empty
    # token would route its calls nowhere.
    assert set(fake.service.sdk_tools.binds) == {("tok1", "s1"), ("tok1", "kid")}


async def test_tool_host_reconnects_and_rebinds(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [CALC]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await on_fake(fake, tools.push(None))  # the server ends the subscription
        for _ in range(100):
            if len(tools.serves) == 2 and ("tok2", session.session_id) in tools.binds:
                break
            await asyncio.sleep(0.05)
        assert client.tool_host.token == "tok2"
        assert ("tok2", session.session_id) in tools.binds
        await session.close("detach")


async def test_missing_plugin_fails_connect(fake, options):
    options.toolsets = [CALC]  # the fake's sdk-tools stays disabled
    with pytest.raises(PluginMissing):
        async with MinimalClient(options):
            pass


async def test_agent_definition_needs_served_toolsets(fake, options, tmp_path, monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(tmp_path))
    fake.service.sdk_tools.enabled = True
    options.agent = AgentDefinition(prompt="p", toolsets=["not-served"])
    async with MinimalClient(options) as client:
        with pytest.raises(MinimalError, match="not-served"):
            await client.create_session()
    # Toolset objects in the definition are served automatically
    options.agent = AgentDefinition(prompt="p", toolsets=[CALC])
    async with MinimalClient(options) as client:
        session = await client.create_session()
        name = fake.service.create_requests[-1].agent_preset
        assert name.startswith("sdk-") and (tmp_path / "agents" / f"{name}.md").exists()
        await session.close("detach")


async def test_watching_never_binds_but_promoting_does(fake, options):
    # Watching must not take a session's tool calls away from its driver; a
    # promoted watcher drives it, so its calls route here like any attach.
    fake.service.sdk_tools.enabled = True
    options.toolsets = [CALC]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        watched = await client.watch("live-w")
        await asyncio.sleep(0.05)
        assert ("tok1", "live-w") not in tools.binds
        await watched.promote()
        assert ("tok1", "live-w") in tools.binds
        await watched.close("detach")
