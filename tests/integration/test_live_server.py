"""Phase 1 against a real minimal-server (set MINIMAL_BUILD to run)."""

from __future__ import annotations

import os
import signal
import subprocess
import time

import pytest

from minimal_sdk import (
    AssistantMessage,
    MinimalClient,
    Options,
    ResultMessage,
    SessionMetadata,
    UserMessage,
    query,
    query_sync,
)


async def collect(agen):
    return [item async for item in agen]


async def test_query_end_to_end(live, provider):
    provider.script.append("hello from the fake model")
    items = await collect(query("hi", live))

    texts = [i.text for i in items if isinstance(i, AssistantMessage)]
    assert texts == ["hello from the fake model"]
    result = items[-1]
    assert isinstance(result, ResultMessage)
    assert result.stop_reason == "end_turn" and not result.is_error
    assert any(isinstance(i, SessionMetadata) and i.model == "local/m" for i in items)
    # the prompt reached the provider
    assert provider.requests[-1]["messages"][-1]["content"] in ("hi", [{"type": "text",
                                                                         "text": "hi"}])


async def test_session_turns_history_resume_fork(live, provider):
    provider.script.extend(["one", "two", "three", "four"])
    async with MinimalClient(live) as client:
        session = await client.create_session()
        sid = session.session_id
        for prompt in ("first", "second"):
            await session.query(prompt)
            await collect(session.receive_response())
        await session.close("detach")

        page = await client.get_messages(sid)
        roles = [type(r.message) for r in sorted(page.messages, key=lambda r: r.seq)]
        assert roles == [UserMessage, AssistantMessage, UserMessage, AssistantMessage]

        listed = [s.session_id async for s in client.list_sessions(cwd=live.cwd)]
        assert sid in listed

        resumed = await client.resume(sid)
        await resumed.query("third")
        items = await collect(resumed.receive_response())
        assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["three"]
        # the resumed history reached the provider
        assert len(provider.requests[-1]["messages"]) >= 5
        await resumed.close("detach")

        forked = await client.fork(sid)
        assert forked.session_id != sid
        assert forked.info.forked_from_session_id == sid
        await forked.query("fourth")
        items = await collect(forked.receive_response())
        assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["four"]
        # the fork carried the source transcript (three turns) to the provider
        assert len(provider.requests[-1]["messages"]) >= 7
        await forked.close("terminate")


async def test_catalogs(live):
    async with MinimalClient(live) as client:
        assert client.server_info is not None and client.server_info.pid > 0
        models, default = await client.list_models()
        assert "local/m" in [m.ref for m in models] and default == "local/m"
        presets, _ = await client.list_agents(cwd=live.cwd)
        assert presets
        commands = await client.list_commands(cwd=live.cwd)
        assert any(c.name == "compact" for c in commands)


def test_query_sync_end_to_end(live, provider):
    provider.script.append("sync reply")
    items = list(query_sync("hi", live))
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["sync reply"]


def _servers_listening_on(socket_path) -> list[int]:
    found = subprocess.run(["pgrep", "-f", f"minimal-server --listen {socket_path}"],
                           capture_output=True, text=True)
    return [int(pid) for pid in found.stdout.split()]


def _stop(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    for _ in range(200):  # wait for it to exit (not our child: no waitpid)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    # Still up after 10s: it must not outlive the test (and its deleted arena).
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


async def test_autospawn(arena, provider, monkeypatch):
    # No server running: the SDK must start one from MINIMAL_SERVER_BIN, using
    # the arena's sandbox (inherited through the environment).
    for key in ("MINIMAL_CONFIG_DIR", "MINIMAL_DATA_DIR", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(key, arena.env[key])
    monkeypatch.setenv("MINIMAL_SERVER_BIN", str(arena.server_bin))
    provider.script.append("spawned")
    options = Options(cwd=arena.project)  # default socket under MINIMAL_DATA_DIR
    socket_path = arena.data / "server.sock"
    try:
        async with MinimalClient(options) as client:
            assert client.server_info is not None
            assert client.server_info.pid in _servers_listening_on(socket_path)
            session = await client.create_session()
            await session.query("hi")
            items = await collect(session.receive_response())
            assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["spawned"]
            await session.close("terminate")
        assert socket_path.exists()
    finally:
        # Whatever failed, the spawned server must not outlive the arena.
        for pid in _servers_listening_on(socket_path):
            _stop(pid)


async def test_run_limits_reach_the_server(live, provider):
    # plugin_options naming a plugin with no round gate is INVALID_ARGUMENT on
    # the server (proto: CreateSessionRequest.plugin_options): proof they arrive.
    from minimal_sdk import InvalidRequest

    live.plugin_options = {"no-such-plugin": {"x": 1}}
    async with MinimalClient(live) as client:
        with pytest.raises(InvalidRequest):
            await client.create_session()
        live.plugin_options = {}
        live.max_steps = 3
        session = await client.create_session(live)
        provider.script.append("within limits")
        await session.query("hi")
        items = [i async for i in session.receive_response()]
        assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["within limits"]
        await session.close()
