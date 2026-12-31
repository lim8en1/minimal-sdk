"""Regression tests for the confirmed findings of the initial-commit review
(.minimal/code-reviews/minimal-sdk-initial-commit.md); each names its finding."""

from __future__ import annotations

import asyncio
import fcntl
import os
import shutil
import tempfile
from typing import TypedDict

try:
    from typing import NotRequired, Required
except ImportError:  # Python 3.10
    from typing_extensions import NotRequired, Required

import grpc
import pytest

from minimal_sdk import (
    AssistantMessage,
    BackgroundTask,
    ErrorEvent,
    MinimalClient,
    MinimalError,
    Options,
    PermissionAllow,
    PermissionMode,
    PromptAnswer,
    ResultMessage,
    RpcFailed,
    SessionEnded,
    SessionMetadata,
    Timeout,
    ToolCall,
    ToolResult,
    Toolset,
    VersionMismatch,
    _transport,
    query_sync,
    tool,
)
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk.session import Session

from .fake_server import FakeServer, FakeStream, launched, text_reply, turn_completed


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


async def collect(agen):
    return [item async for item in agen]


# --- client lifecycle --------------------------------------------------------------------


async def test_1_methods_connect_lazily(fake, options):
    client = MinimalClient(options)  # never entered, never connected
    page = await client.get_messages("nobody")
    assert page.messages == [] and not page.has_more
    await client.close()


async def test_2_failed_connect_leaves_nothing_behind_and_can_retry(fake, options):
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


async def test_3_fork_honours_explicit_options_not_client_defaults(fake, options):
    options.model = "client/default"
    async with MinimalClient(options) as client:
        for session in (await client.fork("src"),
                        await client.fork("src", Options(model="opts/m", name="n")),
                        await client.fork("src", Options(model="opts/m"), model="arg/m")):
            await session.close("detach")
    models = [(r.model, r.name) for r in fake.service.fork_requests]
    assert models == [("", ""), ("opts/m", "n"), ("arg/m", "")]


async def test_4_every_grpc_status_is_a_minimal_error(fake, options):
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


async def test_7_failed_tool_binding_closes_the_new_session(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.fail_bind = lambda session_id: True
    options.toolsets = [Toolset("calc", [])]
    async with MinimalClient(options) as client:
        with pytest.raises(MinimalError):
            await client.create_session()
        assert client._sessions == []
    assert fake.service.ends("s1") == [pb.EndSession.TERMINATE]


# --- the session stream ------------------------------------------------------------------


async def test_9_an_unknown_enum_value_does_not_end_the_stream(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(background_task=pb.BackgroundTaskEvent(tool_use_id="t", state=99))
        await stream.send_all(text_reply("still here"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        items = []
        # Every item, not just the response: the task event names no task of
        # this turn's, and a conversion failure would surface only as an
        # (ownerless) SDK ErrorEvent that receive_response never shows.
        async for item in session.receive_messages():
            items.append(item)
            if isinstance(item, ResultMessage):
                break
        await session.close("detach")
    tasks = [i for i in items if isinstance(i, BackgroundTask)]
    assert [(t.tool_use_id, t.state) for t in tasks] == [("t", "unspecified")]
    assert not [i for i in items if isinstance(i, ErrorEvent) and i.category == "sdk"]
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["still here"]


async def test_10_writing_to_an_ended_session_raises_session_ended(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(session_ended=pb.SessionEndedEvent())

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await collect(session.receive_response())
        for _ in range(100):
            if session.ended:
                break
            await asyncio.sleep(0.01)
        with pytest.raises(SessionEnded):
            await session.query("again")
        await session.close()  # and closing it is quiet


async def test_11_cancelling_a_writer_does_not_cancel_the_stream(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        for _ in range(20):
            task = asyncio.create_task(session.query("abandoned"))
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert not session.ended
        await session.query("kept")
        texts = []
        async for item in session.receive_messages():
            if isinstance(item, AssistantMessage):
                texts.append(item.text)
                if item.text == "echo: kept":
                    break
        assert not session.ended
        await session.close()


async def test_12_a_child_binding_failure_is_reported_not_fatal(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.fail_bind = lambda session_id: session_id == "kid"
    options.toolsets = [Toolset("calc", [])]

    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await asyncio.sleep(0.2)
        await stream.send_all(text_reply("parent finished"))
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
        items = await collect(session.receive_response())
        await session.close("detach")
    errors = [i.message for i in items if isinstance(i, ErrorEvent)]
    assert any("kid" in e for e in errors)
    assert "parent finished" in [i.text for i in items if isinstance(i, AssistantMessage)]


async def test_13_unusable_callback_results_still_answer_the_server(fake, options):
    answers: list = []

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(plugin_prompt=pb.PluginPromptRequest(request_id="q1", kind="ask",
                                                                payload_json="{}"))
        answers.append((await stream.recv_kind("plugin_prompt_response")).plugin_prompt_response)
        await stream.send(permission_request=pb.PermissionRequest(
            request_id="p1", tool_name="bash",
            grants=[pb.GrantOffer(key="k", label="k")]))
        answers.append((await stream.recv_kind("permission_response")).permission_response)
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    options.on_prompt = lambda prompt: PromptAnswer({1, 2})  # a set: not JSON
    options.can_use_tool = lambda request: PermissionAllow(granted_keys=None)  # type: ignore[arg-type]
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await collect(session.receive_response())
        await session.close("detach")
    assert answers[0].outcome == pb.PROMPT_OUTCOME_UNAVAILABLE
    assert answers[1].decision == pb.PERMISSION_DECISION_ALLOW
    assert list(answers[1].granted_keys) == []


# --- tools ------------------------------------------------------------------------------


@tool
def awkward() -> ToolResult:
    """Returns content and display that JSON cannot encode."""
    return ToolResult({(1, 2): "tuple key"}, display={"bad": {1, 2}})


async def test_14_every_call_is_answered_whatever_the_tool_returned(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [awkward])]
    tools = fake.service.sdk_tools
    async with MinimalClient(options):
        await on_fake(fake, tools.push({"type": "call", "call_id": "c1", "toolset": "calc",
                                        "tool": "awkward", "input": {}, "session_id": "s"}))
        result = await on_fake(fake, tools.wait_result("c1"))
    assert "tuple key" in result["content"] and not result["is_error"]
    assert "display" not in result


async def test_15_a_failed_rebind_keeps_the_new_subscription(fake, options):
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
        await on_fake(fake, tools.push({"type": "call", "call_id": "c9",
                                        "session_id": session.session_id, "tool_use_id": "tu",
                                        "toolset": "calc", "tool": "ping", "input": {}}))
        result = await on_fake(fake, tools.wait_result("c9"))
        assert result["token"] == "tok2" and result["content"] == "pong"
        tools.fail_bind = lambda session_id: False
        await session.close("detach")


async def test_30_closing_a_session_unbinds_it(fake, options):
    fake.service.sdk_tools.enabled = True
    options.toolsets = [Toolset("calc", [])]
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.close("detach")
        assert ("tok1", "s1") in fake.service.sdk_tools.unbinds
        assert client.tool_host._bound == set()


def test_16_optional_without_default_is_required_and_nullable():
    @tool
    def f(note: str | None, tag: str | None = None) -> str:
        "x"
        return ""

    assert f.input_schema["required"] == ["note"]
    assert f.input_schema["properties"]["note"] == {"type": ["string", "null"]}
    assert f.input_schema["properties"]["tag"] == {"type": "string"}


class Partial(TypedDict):
    a: str
    b: NotRequired[int]


class Optional_(TypedDict, total=False):
    a: Required[str]
    b: int


def test_17_typeddict_required_markers_are_unwrapped():
    @tool
    def g(p: Partial) -> str:
        "x"
        return ""

    schema = g.input_schema["properties"]["p"]
    assert schema["properties"]["b"] == {"type": "integer"}
    assert schema["required"] == ["a"]

    @tool
    def h(p: Optional_) -> str:
        "x"
        return ""

    schema = h.input_schema["properties"]["p"]
    assert schema["properties"]["a"] == {"type": "string"}  # Required[...] unwrapped
    assert schema["required"] == ["a"]  # total=False: only the Required field


def test_return_annotation_is_not_a_context_parameter():
    @tool
    def h(x: int) -> ToolCall:  # type: ignore[return-value]
        "x"

    assert h.context_param is None


# --- transport, sync, types ---------------------------------------------------------------


async def test_19_a_client_that_waited_for_the_lock_spawns_itself(monkeypatch):
    root = tempfile.mkdtemp(prefix="msdk-lock-", dir="/tmp")
    socket = f"{root}/s.sock"
    monkeypatch.setenv("MINIMAL_DATA_DIR", root)
    spawned: list[FakeServer] = []

    class Running:
        def poll(self):
            return None

    def fake_spawn(binary, sock, log):
        server = FakeServer()
        server.socket = str(sock)
        spawned.append(server.start())
        read_end, write_end = os.pipe()
        spawned_pipes.append(write_end)
        return Running(), read_end

    spawned_pipes: list[int] = []
    monkeypatch.setattr(_transport, "_spawn", fake_spawn)
    # The first probe must fail fast: with its real 2s timeout the holder had
    # long released the lock, and the wait below was never exercised.
    monkeypatch.setattr(_transport, "PROBE_TIMEOUT", 0.05)
    hold = 1.0
    holder = os.open(f"{socket}.spawn.lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(holder, fcntl.LOCK_EX)  # another client is "spawning" ...
    loop = asyncio.get_running_loop()
    loop.call_later(hold, os.close, holder)  # ... and dies
    started = loop.time()
    try:
        await _transport.ensure_server(f"unix://{socket}", server_bin="/bin/sh")
        assert len(spawned) == 1
        assert loop.time() - started >= hold * 0.9  # it waited for the lock
    finally:
        for server in spawned:
            server.stop()
        for fd in spawned_pipes:
            os.close(fd)
        shutil.rmtree(root, ignore_errors=True)


def test_33_sync_cleanup_failure_does_not_mask_the_callers_error(fake, options, monkeypatch):
    async def broken_close(self, mode="terminate"):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(Session, "close", broken_close)
    # Thrown INTO the iterator, so its cleanup runs while the caller's error
    # propagates. (Raising in a for-loop body is not enough: the generator is
    # finalized later, and a cleanup error there is only an unraisable warning.)
    it = query_sync("hi", options)
    next(it)
    with pytest.raises(ValueError, match="mine"):
        it.throw(ValueError("mine"))


def test_permission_mode_matches_the_servers_spelling():
    assert PermissionMode("allow_only") is PermissionMode.ALLOW_ONLY
    assert PermissionMode("allow-only") is PermissionMode.ALLOW_ONLY
    reported = SessionMetadata("s", permission_mode="allow-only")  # as the server sends it
    assert reported.permission_mode == PermissionMode.ALLOW_ONLY


def test_permission_mode_is_sent_for_either_spelling(fake, options):
    options.permission_mode = "allow_only"
    list(query_sync("hi", options))
    assert fake.service.create_requests[-1].run_mode == pb.PERMISSION_RUN_MODE_ALLOW_ONLY
