"""Handling of the protocol additions synced from minimal main (3c21b462):
provider-retry notices, STOP_REASON_GUARDED, ResyncRequired.turn_in_flight,
and CreateSessionRequest's per-stream run limits."""

from __future__ import annotations

import json

import pytest

from minimal_sdk import (
    AssistantMessage,
    CommandResult,
    Compaction,
    MinimalClient,
    Notice,
    PermissionMode,
    ResultMessage,
    ResyncRequired,
    SessionMetadata,
    ThinkingBlock,
    ToolExecution,
    ToolResultBlock,
    query_sync,
)
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, text_reply, turn_completed


async def run_turn(options, fake, script):
    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = [i async for i in session.receive_response()]
        await session.close("detach")
    return items


async def test_a_provider_retry_supersedes_the_failed_attempts_output(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        se = cpb.StreamEvent
        await stream.send(stream_event=se(message_start=cpb.MessageStartEvent(model="m")))
        await stream.send(stream_event=se(text_delta=cpb.TextDeltaEvent(text="half an ans")))
        await stream.send(
            notice=pb.NoticeEvent(
                message="retrying",
                retry=pb.ProviderRetry(
                    error=cpb.ErrorEvent(
                        message="overloaded",
                        http_status=529,
                        category=cpb.LLM_ERROR_CATEGORY_RATE_LIMIT,
                        is_retryable=True,
                    ),
                    attempt=1,
                    max_retries=3,
                    delay_ms=500,
                ),
            )
        )
        await stream.send_all(text_reply("the full answer"))
        await stream.send(**turn_completed())
        await stream.drain()

    items = await run_turn(options, fake, script)
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["the full answer"]
    notice = next(i for i in items if isinstance(i, Notice))
    assert notice.retry is not None
    assert (notice.retry.attempt, notice.retry.max_retries, notice.retry.delay_ms) == (1, 3, 500)
    assert notice.retry.error.http_status == 529 and notice.retry.error.category == "rate_limit"
    # The retried turn succeeded: the superseded attempt's error is not its error.
    result = items[-1]
    assert isinstance(result, ResultMessage)
    assert not result.is_error and not result.errors


async def test_a_model_fallback_supersedes_the_failed_attempt_and_is_reported(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        se = cpb.StreamEvent
        await stream.send(stream_event=se(message_start=cpb.MessageStartEvent(model="m")))
        await stream.send(stream_event=se(text_delta=cpb.TextDeltaEvent(text="half an ans")))
        await stream.send(
            notice=pb.NoticeEvent(
                message="falling back",
                fallback=pb.ProviderFallback(
                    error=cpb.ErrorEvent(
                        message="gone", category=cpb.LLM_ERROR_CATEGORY_MODEL_UNAVAILABLE
                    ),
                    from_model="a/big",
                    to_model="b/small",
                    index=1,
                    count=2,
                ),
            )
        )
        await stream.send_all(text_reply("the full answer"))
        await stream.send(**turn_completed(fallback_model="b/small"))
        await stream.drain()

    items = await run_turn(options, fake, script)
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["the full answer"]
    fallback = next(i for i in items if isinstance(i, Notice)).fallback
    assert fallback is not None
    assert (fallback.from_model, fallback.to_model, fallback.index, fallback.count) == (
        "a/big",
        "b/small",
        1,
        2,
    )
    assert fallback.error.category == "model_unavailable"
    result = items[-1]
    assert isinstance(result, ResultMessage) and result.fallback_model == "b/small"
    assert not result.is_error


async def test_a_plain_notice_keeps_the_open_message(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        se = cpb.StreamEvent
        await stream.send(stream_event=se(message_start=cpb.MessageStartEvent()))
        await stream.send(stream_event=se(text_delta=cpb.TextDeltaEvent(text="kept ")))
        await stream.send(notice=pb.NoticeEvent(message="just information"))
        await stream.send(stream_event=se(text_delta=cpb.TextDeltaEvent(text="whole")))
        await stream.send(stream_event=se(message_stop=cpb.MessageStopEvent()))
        await stream.send(**turn_completed())
        await stream.drain()

    items = await run_turn(options, fake, script)
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["kept whole"]
    assert next(i for i in items if isinstance(i, Notice)).retry is None


async def test_a_guarded_turn_is_an_error_result(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(error=cpb.ErrorEvent(message="repetition-guard: the model repeats"))
        await stream.send(**turn_completed(stop=cpb.STOP_REASON_GUARDED))
        await stream.drain()

    result = (await run_turn(options, fake, script))[-1]
    assert isinstance(result, ResultMessage)
    assert result.stop_reason == "guarded" and result.is_error
    assert result.errors == ["repetition-guard: the model repeats"]


async def test_resync_reports_whether_a_turn_is_in_flight(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(
            resync_required=pb.ResyncRequiredEvent(reason="overflow", turn_in_flight=True)
        )
        await stream.send(resync_required=pb.ResyncRequiredEvent(reason="late_attach"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    resyncs = []
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        async for item in session.receive_messages():
            if isinstance(item, ResyncRequired):
                resyncs.append(item)
            if isinstance(item, ResultMessage):
                break
        await session.close("detach")
    assert [r.turn_in_flight for r in resyncs] == [True, None]


async def test_run_limits_are_sent_on_create_and_resume(fake, options):
    options.max_steps = 5
    options.plugin_options = {"cost-tracker": {"max_usd": 5}, "other": '{"a": 1}'}
    async with MinimalClient(options) as client:
        for session in (await client.create_session(), await client.resume("old")):
            await session.close("detach")
    for request in fake.service.create_requests:
        assert request.max_steps == 5
        assert json.loads(request.plugin_options["cost-tracker"]) == {"max_usd": 5}
        assert request.plugin_options["other"] == '{"a": 1}'


async def test_run_limits_are_validated_before_sending(fake, options):
    async with MinimalClient(options) as client:
        options.max_steps = -1
        with pytest.raises(ValueError, match="max_steps"):
            await client.create_session(options)
        options.max_steps = None
        options.plugin_options = {"cost-tracker": 5}
        with pytest.raises(TypeError, match="plugin_options"):
            await client.create_session(options)
    assert fake.service.create_requests == []


# --- fields passed through ----------------------------------------------------------------
async def test_event_fields_are_passed_through(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(
            tool_execution=cpb.ToolExecutionEvent(
                tool_use_id="t",
                tool_name="script",
                started=True,
                started_at_unix_ms=42,
                command_request_id="sdk-1",
            )
        )
        await stream.send(
            command_result=pb.CommandResult(
                request_id="sdk-1",
                status=pb.COMMAND_STATUS_OK,
                display=pb.COMMAND_DISPLAY_VIEW,
                view_hint="cost",
            )
        )
        await stream.send(
            compaction=pb.CompactionEvent(
                at_seq=7, boundary_seq=5, summary="s", trigger="auto", created_at_unix_ms=9
            )
        )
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
    fake.service.stored["s9"] = [
        pb.StoredMessage(
            seq=0,
            message=cpb.Message(
                role=cpb.ROLE_USER,
                content=[
                    cpb.ContentBlock(
                        tool_result=cpb.ToolResultBlock(
                            tool_use_id="t", display_json='{"kind": "table"}'
                        )
                    ),
                    cpb.ContentBlock(thinking=cpb.ThinkingBlock(redacted=True)),
                ],
            ),
        )
    ]
    async with MinimalClient(options) as client:
        page = await client.get_messages("s9")
        commands = await client.list_commands()
    result, thinking = page.messages[0].message.content
    assert isinstance(result, ToolResultBlock) and result.display == {"kind": "table"}
    assert isinstance(thinking, ThinkingBlock) and thinking.redacted
    assert commands[0].sensitive_args


# --- permission mode spelling -------------------------------------------------------------
def test_permission_mode_matches_the_servers_spelling():
    assert PermissionMode("allow_only") is PermissionMode.ALLOW_ONLY
    assert PermissionMode("allow-only") is PermissionMode.ALLOW_ONLY
    reported = SessionMetadata("s", permission_mode="allow-only")  # as the server sends it
    assert reported.permission_mode == PermissionMode.ALLOW_ONLY


def test_permission_mode_is_sent_for_either_spelling(fake, options):
    options.permission_mode = "allow_only"
    list(query_sync("hi", options))
    assert fake.service.create_requests[-1].run_mode == pb.PERMISSION_RUN_MODE_ALLOW_ONLY
