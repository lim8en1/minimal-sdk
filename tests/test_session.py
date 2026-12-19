from __future__ import annotations

import asyncio
import json

import pytest

from minimal_sdk import (
    AssistantMessage,
    CommandResult,
    MinimalClient,
    Options,
    PermissionAllow,
    PermissionDeny,
    PromptAnswer,
    ResultMessage,
    SessionEndedEvent,
    SessionIdle,
    StreamEvent,
    SubagentStarted,
    TextBlock,
    ToolUseBlock,
    query,
)
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, text_reply, turn_completed

pytestmark = pytest.mark.asyncio


async def collect(agen):
    return [item async for item in agen]


async def test_query_streams_reply_and_detaches(fake, options):
    items = await collect(query("hi", options))

    assistant = [i for i in items if isinstance(i, AssistantMessage)]
    assert [m.text for m in assistant] == ["echo: hi"]
    assert assistant[0].model == "fake/m"
    assert assistant[0].stop_reason == "end_turn"
    assert assistant[0].usage.output_tokens == 2
    result = items[-1]
    assert isinstance(result, ResultMessage)
    assert result.stop_reason == "end_turn" and not result.is_error

    created = fake.service.create_requests[0]
    assert created.run_mode == pb.PERMISSION_RUN_MODE_ALLOW_ONLY  # no can_use_tool
    assert created.project_root == str(options.cwd)
    stream = fake.service.streams[0]
    assert stream.first.WhichOneof("payload") == "attach"  # the stream is named first
    assert fake.service.ends("s1") == [pb.EndSession.DETACH]


async def test_partial_messages_and_tool_use_assembly(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        se = cpb.StreamEvent
        await stream.send_all([
            {"stream_event": se(message_start=cpb.MessageStartEvent(model="fake/m"))},
            {"stream_event": se(tool_use_start=cpb.ToolUseStartEvent(
                block_index=1, id="tu1", name="read_file"))},
            {"stream_event": se(tool_use_input_delta=cpb.ToolUseInputDeltaEvent(
                block_index=1, partial_json='{"path": "a'))},
            {"stream_event": se(tool_use_input_delta=cpb.ToolUseInputDeltaEvent(
                block_index=1, partial_json='.txt"}'))},
            {"stream_event": se(text_delta=cpb.TextDeltaEvent(block_index=0, text="Reading"))},
            {"stream_event": se(message_delta=cpb.MessageDeltaEvent(
                stop_reason=cpb.STOP_REASON_TOOL_USE))},
            {"stream_event": se(message_stop=cpb.MessageStopEvent())},
        ])
        await stream.send_all(text_reply("done"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    options.include_partial_messages = True
    items = await collect(query("go", options))

    assistant = [i for i in items if isinstance(i, AssistantMessage)]
    first = assistant[0]
    assert first.content == [TextBlock("Reading"),
                              ToolUseBlock("tu1", "read_file", {"path": "a.txt"})]
    assert first.stop_reason == "tool_use"
    assert assistant[1].text == "done"
    partial = [i for i in items if isinstance(i, StreamEvent)]
    assert partial[0].type == "message_start"
    assert any(p.type == "tool_use_input_delta" for p in partial)


def _permission_script(grants=("bash:/usr/bin/make",)):
    responses: list[pb.PermissionResponse] = []

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(permission_request=pb.PermissionRequest(
            request_id="p1", tool_name="bash", summary="$ make",
            grants=[pb.GrantOffer(key=k, label=k) for k in grants], complete=True))
        response = await stream.recv_kind("permission_response")
        responses.append(response.permission_response)
        await stream.send(**turn_completed())
        await stream.drain()

    return script, responses


async def test_permission_allow_filters_grant_keys(fake, options):
    script, responses = _permission_script()
    fake.service.scripts["s1"] = script
    seen = []

    async def can_use_tool(request):
        seen.append(request)
        return PermissionAllow(granted_keys=["bash:/usr/bin/make", "invented:key"])

    options.can_use_tool = can_use_tool
    await collect(query("build", options))

    assert fake.service.create_requests[0].run_mode == pb.PERMISSION_RUN_MODE_NORMAL
    assert seen[0].tool_name == "bash" and seen[0].summary == "$ make"
    assert responses[0].decision == pb.PERMISSION_DECISION_ALLOW
    assert list(responses[0].granted_keys) == ["bash:/usr/bin/make"]


async def test_permission_sync_callback_deny_with_message(fake, options):
    script, responses = _permission_script()
    fake.service.scripts["s1"] = script
    options.can_use_tool = lambda request: PermissionDeny("use ninja", stop_turn=True)
    await collect(query("build", options))
    assert responses[0].decision == pb.PERMISSION_DECISION_DENY
    assert responses[0].deny_message == "use ninja" and responses[0].stop_turn


async def test_permission_callback_error_denies(fake, options):
    script, responses = _permission_script()
    fake.service.scripts["s1"] = script

    async def broken(request):
        raise RuntimeError("boom")

    options.can_use_tool = broken
    await collect(query("build", options))
    assert responses[0].decision == pb.PERMISSION_DECISION_DENY
    assert "boom" in responses[0].deny_message


async def test_permission_without_callback_denies(fake, options):
    script, responses = _permission_script()
    fake.service.scripts["s1"] = script
    await collect(query("build", options))
    assert responses[0].decision == pb.PERMISSION_DECISION_DENY


async def test_plugin_prompt_default_unavailable_and_answered(fake, options):
    responses: list[pb.PluginPromptResponse] = []

    async def script(stream: FakeStream) -> None:
        for _ in range(2):
            await stream.recv_kind("chat_turn")
            await stream.send(plugin_prompt=pb.PluginPromptRequest(
                request_id="q", kind="ask", payload_json='{"question": "color?"}'))
            responses.append((await stream.recv_kind("plugin_prompt_response"))
                             .plugin_prompt_response)
            await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    asked = []

    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("one")
        await collect(session.receive_response())

        def on_prompt(prompt):
            asked.append(prompt.payload)
            return PromptAnswer({"choice": "blue"})

        session.options.on_prompt = on_prompt
        await session.query("two")
        await collect(session.receive_response())
        await session.close("detach")

    assert responses[0].outcome == pb.PROMPT_OUTCOME_UNAVAILABLE
    assert responses[1].outcome == pb.PROMPT_OUTCOME_ANSWERED
    assert json.loads(responses[1].answer_json) == {"choice": "blue"}
    assert asked == [{"question": "color?"}]


async def test_prompt_resolved_elsewhere_cancels_callback(fake, options):
    gate = asyncio.Event()
    cancelled = []
    answered = []

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(permission_request=pb.PermissionRequest(request_id="p1",
                                                                  tool_name="bash"))
        await asyncio.sleep(0.2)
        await stream.send(prompt_resolved=pb.PromptResolvedEvent(request_id="p1"))
        await stream.send(**turn_completed())
        while (event := await stream.recv()) is not None:
            if event.WhichOneof("payload") == "permission_response":
                answered.append(event)

    fake.service.scripts["s1"] = script

    async def slow(request):
        try:
            await gate.wait()
        except asyncio.CancelledError:
            cancelled.append(request.request_id)
            raise
        return PermissionAllow()

    options.can_use_tool = slow
    await collect(query("x", options))
    await asyncio.sleep(0.1)
    assert cancelled == ["p1"]
    assert answered == []


async def test_subagent_child_is_attached_and_merged(fake, options):
    child_streams: list[FakeStream] = []

    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(subagent_started=pb.SubagentStartedEvent(
            child_session_id="c1", task="explore", blocking=True))
        # wait for the client to attach the child before finishing
        for _ in range(100):
            if child_streams:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.2)
        await stream.send_all(text_reply("parent done"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        child_streams.append(stream)
        await stream.send_all(text_reply("child says hi"))
        await stream.send(**turn_completed())
        await stream.drain()  # the client half-closes after the child's turn

    fake.service.scripts["s1"] = parent
    fake.service.scripts["c1"] = child
    items = await collect(query("delegate", options))

    assert child_streams and child_streams[0].first.WhichOneof("payload") == "attach"
    assert any(isinstance(i, SubagentStarted) and i.child_session_id == "c1" for i in items)
    child_msgs = [i for i in items if isinstance(i, AssistantMessage) and i.session_id == "c1"]
    assert [m.text for m in child_msgs] == ["child says hi"]
    # parent's turn ended, but detached work was seen: the response runs to idle
    assert isinstance(items[-1], SessionIdle)
    results = [i for i in items if isinstance(i, ResultMessage)]
    assert {r.session_id for r in results} == {"c1", "s1"}


async def test_subagent_messages_can_be_hidden(fake, options):
    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(subagent_started=pb.SubagentStartedEvent(child_session_id="c1"))
        await asyncio.sleep(0.3)
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        await stream.send_all(text_reply("hidden"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = parent
    fake.service.scripts["c1"] = child
    options.include_subagent_messages = False
    items = await collect(query("x", options))
    assert all(i.session_id == "s1" for i in items)
    assert any(s.first.session_id == "c1" for s in fake.service.streams)  # still attached


async def test_errors_ride_on_result(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(error=cpb.ErrorEvent(
            category=cpb.LLM_ERROR_CATEGORY_RATE_LIMIT, message="slow down", http_status=429))
        await stream.send(**turn_completed(stop=cpb.STOP_REASON_END_TURN))
        await stream.drain()

    fake.service.scripts["s1"] = script
    items = await collect(query("x", options))
    result = items[-1]
    assert isinstance(result, ResultMessage)
    assert result.errors == ["slow down"] and result.is_error


async def test_command_result_ends_response(fake, options):
    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("command")
        assert event.command.name == "compact"
        assert list(event.command.args.positional) == ["now"]
        await stream.send(command_result=pb.CommandResult(
            request_id=event.command.request_id, status=pb.COMMAND_STATUS_OK, message="ok"))
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.command("/compact", "now")
        items = await collect(session.receive_response())
        await session.close("detach")
    assert isinstance(items[-1], CommandResult) and items[-1].status == "ok"


async def test_session_ended_stops_everything(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(session_ended=pb.SessionEndedEvent())

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        items = await collect(session.receive_response())
        assert isinstance(items[-1], SessionEndedEvent)
        await asyncio.sleep(0.1)
        assert session.ended
        assert await collect(session.receive_messages()) == []


async def test_context_manager_terminates(fake, options):
    async with MinimalClient(options) as client:
        async with await client.create_session() as session:
            await session.query("a")
            await collect(session.receive_response())
            await session.query("b")
            texts = [i.text async for i in session.receive_response()
                     if isinstance(i, AssistantMessage)]
            assert texts == ["echo: b"]
    assert fake.service.ends("s1") == [pb.EndSession.TERMINATE]


async def test_early_break_interrupts_and_terminates(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send_all(text_reply("first"))
        while (event := await stream.recv()) is not None:
            if event.WhichOneof("payload") == "end_session":
                return

    fake.service.scripts["s1"] = script
    agen = query("x", options)
    async for item in agen:
        if isinstance(item, AssistantMessage):
            break
    await agen.aclose()
    kinds = [e.WhichOneof("payload") for e in fake.service.client_events
             if e.session_id == "s1"]
    assert "cancel" in kinds
    assert fake.service.ends("s1") == [pb.EndSession.TERMINATE]


async def test_resume_sends_only_session_id(fake, options):
    options.resume = "old-session"
    options.agent = "build"
    await collect(query("again", options))
    request = fake.service.create_requests[0]
    assert request.session_id == "old-session"
    assert request.project_root == "" and request.name == ""
    assert request.agent_preset == "build"


async def test_get_messages_converts(fake, options):
    fake.service.stored["s9"] = [
        pb.StoredMessage(seq=0, message=cpb.Message(role=cpb.ROLE_USER, content=[
            cpb.ContentBlock(text=cpb.TextBlock(text="hi"))])),
        pb.StoredMessage(seq=1, model="p/m", message=cpb.Message(
            role=cpb.ROLE_ASSISTANT, content=[cpb.ContentBlock(text=cpb.TextBlock(text="yo"))])),
    ]
    async with MinimalClient(options) as client:
        page = await client.get_messages("s9")
        with pytest.raises(ValueError):
            await client.get_messages("s9", before_seq=1, after_seq=0)
    rows = page.messages
    assert [r.seq for r in rows] == [1, 0]
    assert isinstance(rows[0].message, AssistantMessage) and rows[0].message.text == "yo"
    assert rows[0].model == "p/m" and not page.has_more
    assert [c.at_seq for c in page.compactions] == [1]
    assert page.compactions[0].summary == "folded"


async def test_plugin_call_missing_plugin(fake, options):
    from minimal_sdk import PluginMissing

    async with MinimalClient(options) as client:
        with pytest.raises(PluginMissing):
            await client.plugin_call("sdk-tools", "hello")
        fake.service.plugin_handler = lambda req: json.dumps({"protocol": 1})
        assert await client.plugin_call("sdk-tools", "hello") == {"protocol": 1}
