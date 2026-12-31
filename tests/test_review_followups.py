"""Regression tests for the second pass over the initial-commit review: the
lower-priority findings and minors judged worth fixing, plus the coverage gaps
(28, 29, 31, 32) the review named."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import sys
from typing import Literal

import pytest

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    CommandResult,
    Compaction,
    ConfirmationRequest,
    EventsLost,
    MinimalClient,
    MinimalError,
    PermissionAllow,
    ResultMessage,
    ServerUnavailable,
    SyncClient,
    ThinkingBlock,
    ToolCall,
    ToolExecution,
    ToolResult,
    ToolResultBlock,
    Toolset,
    _paths,
    _transport,
    tool,
)
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk.session import Session

from .fake_server import FakeStream, launched, text_reply, turn_completed


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


async def collect(agen):
    return [item async for item in agen]


async def run_turn(options, script, prompt="go"):
    """One turn against `script` (as session s1); returns the response's items."""
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query(prompt)
        items = await collect(session.receive_response())
        await session.close("detach")
    return items


# --- the session stream ------------------------------------------------------------------


async def test_prompt_ids_are_per_session_so_a_childs_resolve_spares_the_parent(fake, options):
    """The server numbers prompts per session: parent and child both send perm-1."""
    parent_answer: list = []

    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-1",
                                                                  tool_name="parent_tool"))
        parent_answer.append((await stream.recv_kind("permission_response"))
                             .permission_response)
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-1",
                                                                  tool_name="child_tool"))
        await asyncio.sleep(0.1)
        # another client answered the CHILD's perm-1
        await stream.send(prompt_resolved=pb.PromptResolvedEvent(request_id="perm-1"))
        await stream.send(**turn_completed())
        await stream.drain()

    async def can_use_tool(request):
        await asyncio.sleep(0.4 if request.tool_name == "parent_tool" else 30)
        return PermissionAllow()

    fake.service.scripts["s1"] = parent
    fake.service.scripts["kid"] = child
    options.can_use_tool = can_use_tool
    await run_turn(options, parent)
    assert parent_answer and parent_answer[0].decision == pb.PERMISSION_DECISION_ALLOW


async def test_subagent_output_is_delivered_before_the_parents_idle(fake, options):
    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())  # before the child's output lands
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        await asyncio.sleep(0.3)
        await stream.send_all(text_reply("late child output"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = parent
    fake.service.scripts["kid"] = child
    items = await run_turn(options, parent)
    kinds = [(type(i).__name__, i.session_id) for i in items]
    child_msg = kinds.index(("AssistantMessage", "kid"))
    assert kinds.index(("SessionLaunched", "s1")) < child_msg  # announced before its output
    assert child_msg < len(kinds) - 1 and kinds[-1] == ("SessionIdle", "s1")


async def test_session_options_are_a_copy(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        session.options.on_prompt = lambda prompt: None
        assert client.options.on_prompt is None
        await session.close("detach")


async def test_a_stream_hole_discards_the_half_message(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        se = cpb.StreamEvent
        await stream.send(stream_event=se(message_start=cpb.MessageStartEvent()))
        await stream.send(stream_event=se(text_delta=cpb.TextDeltaEvent(text="before the ")))
        await stream.send(resync_required=pb.ResyncRequiredEvent(reason="overflow"))
        await stream.send_all(text_reply("after"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        with pytest.raises(EventsLost):  # the gap may hold this turn's edges
            [_ async for _ in session.receive_response()]
        texts = []
        async for item in session.receive_messages():  # what the stream carried
            if isinstance(item, AssistantMessage):
                texts.append(item.text)
            if isinstance(item, ResultMessage):
                break
        await session.close("detach")
    assert texts == ["after"]  # "before the " was never stitched onto it


async def test_command_arguments_keep_their_quoting(fake, options):
    raw: list[str] = []

    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("command")
        raw.append(event.command.args.raw)
        await stream.send(command_result=pb.CommandResult(request_id=event.command.request_id,
                                                          status=pb.COMMAND_STATUS_OK))
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.command("rename", "my new name", "x")
        await collect(session.receive_response())
        await session.close("detach")
    assert raw == ["'my new name' x"]


# --- protocol fields that used to be dropped (finding 23) --------------------------------


async def test_dropped_fields_are_passed_through(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(tool_execution=cpb.ToolExecutionEvent(
            tool_use_id="t", tool_name="script", started=True, started_at_unix_ms=42,
            command_request_id="sdk-1"))
        await stream.send(command_result=pb.CommandResult(
            request_id="sdk-1", status=pb.COMMAND_STATUS_OK,
            display=pb.COMMAND_DISPLAY_VIEW, view_hint="cost"))
        await stream.send(compaction=pb.CompactionEvent(at_seq=7, boundary_seq=5, summary="s",
                                                        trigger="auto", created_at_unix_ms=9))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = []
        async for item in session.receive_messages():
            items.append(item)
            if isinstance(item, ResultMessage):
                break
        await session.close("detach")
    execution = next(i for i in items if isinstance(i, ToolExecution))
    assert (execution.command_request_id, execution.started_at_unix_ms) == ("sdk-1", 42)
    result = next(i for i in items if isinstance(i, CommandResult))
    assert (result.display, result.view_hint) == ("view", "cost")
    compaction = next(i for i in items if isinstance(i, Compaction))
    assert (compaction.at_seq, compaction.boundary_seq, compaction.created_at_unix_ms) == (7, 5, 9)


async def test_stored_blocks_and_commands_keep_their_fields(fake, options):
    fake.service.stored["s9"] = [pb.StoredMessage(seq=0, message=cpb.Message(
        role=cpb.ROLE_USER, content=[
            cpb.ContentBlock(tool_result=cpb.ToolResultBlock(
                tool_use_id="t", display_json='{"kind": "table"}')),
            cpb.ContentBlock(thinking=cpb.ThinkingBlock(redacted=True))]))]
    async with MinimalClient(options) as client:
        page = await client.get_messages("s9")
        commands = await client.list_commands()
    result, thinking = page.messages[0].message.content
    assert isinstance(result, ToolResultBlock) and result.display == {"kind": "table"}
    assert isinstance(thinking, ThinkingBlock) and thinking.redacted
    assert commands[0].sensitive_args


async def test_list_sessions_pages_past_the_servers_cap(fake, options):
    fake.service.listed = [pb.SessionSummary(session_id=f"x{i}", updated_at_unix_ms=100 - i)
                           for i in range(5)]
    async with MinimalClient(options) as client:
        ids = [s.session_id async for s in client.list_sessions(limit=10)]
    assert ids == ["x0", "x1", "x2", "x3", "x4"]


# --- transport ----------------------------------------------------------------------------


def test_a_long_unix_uri_is_refused_too():
    with pytest.raises(ValueError, match="103-byte limit"):
        _paths.resolve_target("unix:///tmp/" + "x" * 120 + ".sock")


def test_an_explicit_server_bin_must_be_an_executable_file(tmp_path, monkeypatch):
    monkeypatch.delenv("MINIMAL_SERVER_BIN", raising=False)
    with pytest.raises(ServerUnavailable, match="not an executable file"):
        _transport.find_server_binary(tmp_path)  # a directory
    plain = tmp_path / "plain"
    plain.write_text("")
    with pytest.raises(ServerUnavailable, match="not an executable file"):
        _transport.find_server_binary(plain)
    plain.chmod(plain.stat().st_mode | stat.S_IXUSR)
    assert _transport.find_server_binary(plain) == plain
    monkeypatch.setenv("MINIMAL_SERVER_BIN", str(tmp_path))
    with pytest.raises(ServerUnavailable, match="MINIMAL_SERVER_BIN"):
        _transport.find_server_binary()


def test_the_log_tail_keeps_fatal_lines(tmp_path):
    log = tmp_path / "log"
    log.write_text("FATAL: providers.json is broken\n" + "noise line\n" * 2000)
    tail = _transport._log_tail(log, 0)
    assert tail.startswith("FATAL: providers.json is broken") and len(tail) <= 4000
    assert tail.rstrip().endswith("noise line")  # and the most recent lines stay


# --- tools --------------------------------------------------------------------------------


def test_toolset_and_tool_names_follow_the_plugins_rules():
    with pytest.raises(ValueError, match="toolset"):
        Toolset("bad__name")
    with pytest.raises(ValueError, match="toolset"):
        Toolset("trailing_")

    def fine() -> str:
        return ""

    with pytest.raises(ValueError, match="over 64"):
        Toolset("t", [tool(fine, name="x" * 60)])
    with pytest.raises(ValueError, match="tool name"):
        Toolset("t", [tool(fine, name="has space")])


async def test_a_protocol_mismatch_fails_connect(fake, options):
    fake.service.sdk_tools.enabled = True
    fake.service.sdk_tools.ready_protocol = 2
    options.toolsets = [Toolset("calc", [])]
    with pytest.raises(MinimalError, match="protocol 2"):
        async with MinimalClient(options):
            pass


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
    await on_fake(fake, fake.service.sdk_tools.push(
        {"type": "call", "call_id": "c1", "toolset": "calc", "tool": "long_job", "input": {}}))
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


@tool(input_schema={"type": "object", "properties": {"q": {"type": "string"}}})
def explicit(args: dict, call: ToolCall) -> ToolResult:
    """Explicit schema: one dict, plus the call context."""
    return ToolResult(f"{args['q']}|{call.call_id}|{call.tool_use_id}|{call.toolset}|{call.tool}",
                      is_error=True)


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
        await on_fake(fake, tools.push({"type": "call", "call_id": "c1", "toolset": "calc",
                                        "tool": "explicit", "input": {"q": "hi"},
                                        "tool_use_id": "tu9", "session_id": "s"}))
        await on_fake(fake, tools.push({"type": "call", "call_id": "c2", "toolset": "calc",
                                        "tool": "nothing", "input": {}}))
        first = await on_fake(fake, tools.wait_result("c1"))
        second = await on_fake(fake, tools.wait_result("c2"))
    assert first["content"] == "hi|c1|tu9|calc|explicit" and first["is_error"] is True
    assert second["content"] == "" and second["is_error"] is False


def test_schema_scalar_types_and_unions_exactly():
    @tool
    def f(count: int, flag: bool, ratio: float, mode: int | str,
          kind: Literal[1, 2]) -> str:
        "x"
        return ""

    props = f.input_schema["properties"]
    assert props["count"] == {"type": "integer"}
    assert props["flag"] == {"type": "boolean"}
    assert props["ratio"] == {"type": "number"}
    assert props["mode"] == {"anyOf": [{"type": "integer"}, {"type": "string"}]}
    assert props["kind"] == {"enum": [1, 2]}


# --- callbacks and controls (finding 32) ----------------------------------------------------


@pytest.mark.parametrize("answer, expected", [
    (lambda request: "yes", "yes"),          # a listed option
    (lambda request: "maybe", ""),           # not an option: declined
    (None, ""),                              # no callback: declined
    (lambda request: 1 / 0, ""),             # the callback raises: declined, still answered
])
async def test_confirmation_answers(fake, options, answer, expected):
    seen: list[ConfirmationRequest] = []
    chosen: list[str] = []

    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("command")
        await stream.send(confirmation_request=pb.ConfirmationRequest(
            request_id="confirm-1", kind="command_confirmation", title="Really?",
            options=["yes", "no"]))
        chosen.append((await stream.recv_kind("confirmation_response"))
                      .confirmation_response.chosen_option)
        await stream.send(command_result=pb.CommandResult(request_id=event.command.request_id,
                                                          status=pb.COMMAND_STATUS_OK))
        await stream.drain()

    def callback(request):
        seen.append(request)
        return answer(request)

    fake.service.scripts["s1"] = script
    options.on_confirmation = callback if answer else None
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.command("clear")
        await collect(session.receive_response())
        await session.close("detach")
    assert chosen == [expected]
    if answer:
        assert seen[0].title == "Really?" and seen[0].options == ["yes", "no"]


async def test_session_controls_send_the_right_events(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.interrupt(include_queued=True)  # nothing of ours outstanding: a no-op
        await session.cancel_queued(7)
        await session.set_paused(True)
        await session.set_permission_mode("bypass")
        await session.background_tools()
        await session.rewind(3)
        await session.rewind_step()
        await session.redo()
        await session.close("detach")
    sent = [e for e in fake.service.client_events if e.session_id == "s1"]
    kinds = [e.WhichOneof("payload") for e in sent]
    assert kinds == ["attach", "cancel_queued_turn", "set_paused", "set_run_mode",
                     "background_tools", "rewind", "rewind", "rewind", "end_session"]
    assert sent[0].attach.mode == pb.Attach.DRIVER
    assert sent[1].cancel_queued_turn.turn_id == 7
    assert sent[2].set_paused.paused
    assert sent[3].set_run_mode.run_mode == pb.PERMISSION_RUN_MODE_BYPASS
    rewinds = [e.rewind for e in sent if e.WhichOneof("payload") == "rewind"]
    assert [r.WhichOneof("action") for r in rewinds] == ["target_seq", "step", "redo"]
    assert rewinds[0].target_seq == 3


# --- presets ------------------------------------------------------------------------------


def test_presets_are_utf8_escaped_and_guarded(tmp_path):
    agent = AgentDefinition(prompt="Réponds en français — merci ✓",
                            extra={"odd: key\nwith newline": 1, "steps": 20})
    # Installed by a process whose locale encoding is ASCII: the locale is
    # read at interpreter start, so setting LC_ALL in this process tested
    # nothing. A write that relied on it fails there.
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0",
           "PYTHONCOERCECLOCALE": "0", "PYTHONIOENCODING": "utf-8"}
    code = ("import sys; from minimal_sdk import AgentDefinition as A; "
            "print(A(prompt='Réponds en français — merci ✓', "
            "extra={'odd: key\\nwith newline': 1, 'steps': 20}).install(sys.argv[1]))")
    run = subprocess.run([sys.executable, "-c", code, str(tmp_path)], env=env,
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    name = run.stdout.strip()
    assert name == agent.preset_name()
    path = tmp_path / "agents" / f"{name}.md"
    text = path.read_bytes().decode("utf-8")
    assert "merci ✓" in text
    front = text.split("\n---\n", 1)[0].removeprefix("---\n").splitlines()
    keys = [json.JSONDecoder().raw_decode(line)[0] for line in front]  # each key is JSON
    assert "odd: key\nwith newline" in keys and "steps" in keys
    with pytest.raises(ValueError, match="may not set"):
        AgentDefinition(prompt="p", extra={"name": "hijack"}).render("x")

    path.write_text("")  # damaged (e.g. a crash mid-write elsewhere)
    assert agent.install(tmp_path) == name
    assert path.read_bytes().decode("utf-8") == text


# --- sync facade --------------------------------------------------------------------------


def test_sync_context_exits_do_not_mask_the_callers_error(fake, options, monkeypatch):
    async def broken_close(self, mode="terminate"):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(Session, "close", broken_close)
    with pytest.raises(ValueError, match="mine"):
        with SyncClient(options) as client:
            with client.create_session():
                raise ValueError("mine")
