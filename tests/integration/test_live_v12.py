"""minimal 1.2 behaviour against a real server: owned launched runs, two
clients on one session, Presence holding the server, and a refused toolset."""

from __future__ import annotations

import asyncio

import pytest

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    MinimalClient,
    Options,
    PermissionAllow,
    PluginRefused,
    ResultMessage,
    SessionIdle,
    SessionLaunched,
    Toolset,
    tool,
)


async def collect(agen):
    return [item async for item in agen]


async def test_an_owned_subagent_is_attached_and_its_output_delivered(live, arena, provider,
                                                                      monkeypatch):
    monkeypatch.setenv("MINIMAL_CONFIG_DIR", str(arena.config))
    provider.script.extend([
        [("spawn_subagent", {"agent_preset": "explore", "task": "look around"})],
        "the child looked",
        "parent finished",
    ])
    live.agent = AgentDefinition(
        prompt="Delegate.", tools=["spawn_subagent"],
        extra={"tool_config": {"subagents": {"allowed": ["explore"]}}})
    live.can_use_tool = lambda request: PermissionAllow()

    async with MinimalClient(live) as client:
        session = await client.create_session()
        await session.query("delegate it")
        items = await collect(session.receive_response())
        await session.close("detach")

    launches = [i for i in items if isinstance(i, SessionLaunched) and i.owned]
    assert launches, [type(i).__name__ for i in items]
    child = launches[0].launched_session_id
    assert launches[0].launched_by_session_id == session.session_id
    texts = {(i.session_id, i.text) for i in items if isinstance(i, AssistantMessage) and i.text}
    assert (child, "the child looked") in texts
    assert (session.session_id, "parent finished") in texts
    # The children settle before the parent's response ends: it ends on the
    # parent's own terminal item (its idle, after the detached child work).
    assert isinstance(items[-1], (ResultMessage, SessionIdle)), items[-1]
    assert items[-1].session_id == session.session_id

    async with MinimalClient(live) as client:
        info = await client.get_session(child)
        assert info.launched_by_session_id == session.session_id
        assert info.root_session_id == session.session_id and info.depth == 1
        kids = [s.session_id async for s in client.list_sessions(cwd=live.cwd,
                                                                 children_of=session.session_id)]
        assert kids == [child]


async def test_two_clients_on_one_session_each_get_their_own_turn(live, provider):
    provider.script.extend(["first answer", "second answer", "third answer"])
    async with MinimalClient(live) as a, MinimalClient(live) as b:
        session_a = await a.create_session()
        await session_a.query("first")
        first = await collect(session_a.receive_response())

        session_b = await b.resume(session_a.session_id)  # live: joins as a guest
        await session_b.query("second")
        second = await collect(session_b.receive_response())

        await session_a.query("third")
        third = await collect(session_a.receive_response())
        await session_b.close("detach")
        await session_a.close("detach")

    def texts(items):
        return [i.text for i in items if isinstance(i, AssistantMessage) and i.text]

    assert texts(first) == ["first answer"]
    assert texts(second) == ["second answer"]
    assert texts(third) == ["third answer"]  # B's turn never ended A's response


async def test_presence_keeps_the_server_up_and_its_end_lets_it_go(live, arena):
    async with MinimalClient(live) as client:
        await asyncio.sleep(3)  # no session, no stream: only Presence holds it
        assert arena.process is not None and arena.process.poll() is None
        assert (await client.list_models())[1] == "local/m"
    for _ in range(100):  # gone soon after the last client (server.idle_grace_ms)
        if arena.process.poll() is not None:
            break
        await asyncio.sleep(0.1)
    assert arena.process.poll() is not None, "the server outlived its last client"


@tool
def add(a: float, b: float) -> str:
    """Add."""
    return str(a + b)


@tool
def other(x: int) -> str:
    """Something else under the same toolset name."""
    return str(x)


async def test_a_toolset_served_with_different_tools_is_refused(live):
    async with MinimalClient(Options(server=live.server, autospawn=False,
                                     toolsets=[Toolset("calc", [add])])):
        with pytest.raises(PluginRefused, match="already served"):
            async with MinimalClient(Options(server=live.server, autospawn=False,
                                             toolsets=[Toolset("calc", [other])])):
                pass
