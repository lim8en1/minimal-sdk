"""MinimalClient: connecting, errors, options, listing."""

from __future__ import annotations

import grpc
import pytest

from minimal_sdk import (
    MinimalClient,
    MinimalError,
    Options,
    RpcFailed,
    Timeout,
    Toolset,
    VersionMismatch,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb


# --- connecting ---------------------------------------------------------------------------
async def test_methods_connect_lazily(fake, options):
    client = MinimalClient(options)  # never entered, never connected
    page = await client.get_messages("nobody")
    assert page.messages == [] and not page.has_more
    await client.close()


async def test_a_failed_connect_leaves_nothing_behind_and_can_retry(fake, options):
    fake.service.server_info_status = grpc.StatusCode.UNIMPLEMENTED
    client = MinimalClient(options)
    with pytest.raises(VersionMismatch):
        await client.connect()
    assert client._channel is None and client._stub is None and client._presence_task is None
    fake.service.server_info_status = None
    await client.connect()
    assert client.server_info is not None
    await client.close()

    bad = MinimalClient(Options(server=options.server, autospawn=False, toolsets=["calc"]))
    with pytest.raises(TypeError):
        await bad.connect()
    assert bad._channel is None


async def test_every_grpc_status_becomes_a_minimal_error(fake, options):
    async with MinimalClient(options) as client:
        fake.service.plugin_status = grpc.StatusCode.DEADLINE_EXCEEDED
        with pytest.raises(Timeout):
            await client.plugin_call("x", "y")
        fake.service.plugin_status = grpc.StatusCode.INTERNAL
        with pytest.raises(RpcFailed) as raised:
            await client.plugin_call("x", "y")
        assert raised.value.code == grpc.StatusCode.INTERNAL
        fake.service.plugin_status = None
        # The fake has no ListModels: UNIMPLEMENTED, an older server.
        with pytest.raises(VersionMismatch):
            await client.list_models()


# --- sessions -----------------------------------------------------------------------------
async def test_fork_uses_explicit_options_not_the_client_defaults(fake, options):
    options.model = "client/default"
    async with MinimalClient(options) as client:
        for session in (await client.fork("src"),
                        await client.fork("src", Options(model="opts/m", name="n")),
                        await client.fork("src", Options(model="opts/m"), model="arg/m")):
            await session.close("detach")
    models = [(r.model, r.name) for r in fake.service.fork_requests]
    assert models == [("", ""), ("opts/m", "n"), ("arg/m", "")]


async def test_a_failed_tool_binding_terminates_the_new_session(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.fail_bind = lambda session_id: True
    options.toolsets = [Toolset("calc", [])]
    async with MinimalClient(options) as client:
        with pytest.raises(MinimalError):
            await client.create_session()
        assert client._sessions == []
    assert fake.service.ends("s1") == [pb.EndSession.TERMINATE]


async def test_session_options_are_a_copy(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        session.options.on_prompt = lambda prompt: None
        assert client.options.on_prompt is None
        await session.close("detach")


async def test_list_sessions_pages_past_the_servers_cap(fake, options):
    fake.service.listed = [pb.SessionSummary(session_id=f"x{i}", updated_at_unix_ms=100 - i)
                           for i in range(5)]
    async with MinimalClient(options) as client:
        ids = [s.session_id async for s in client.list_sessions(limit=10)]
    assert ids == ["x0", "x1", "x2", "x3", "x4"]
