"""Sessions under stress: rewinds, gaps, dead writers, shared events,
interrupted reads, ended streams, and whose prompts and errors are whose.

Each test pins a case that once hung, lost events, or answered the wrong
prompts.
"""

from __future__ import annotations

import asyncio

import pytest

from minimal_sdk import (
    AssistantMessage,
    ErrorEvent,
    MinimalClient,
    PermissionAllow,
    ResultMessage,
    SessionEnded,
    TurnRefused,
    _convert,
)
from minimal_sdk import session as session_module
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb
from minimal_sdk._scope import OwnTurnScope, Role

from .fake_server import FakeStream, launched, text_reply, turn_completed

WAIT = 3.0


async def collect(agen):
    return [item async for item in agen]


async def eventually(predicate, timeout: float = WAIT) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condition never held"
        await asyncio.sleep(0.01)


def background(tool_use_id: str, state: int) -> dict:
    return {
        "background_task": pb.BackgroundTaskEvent(
            tool_use_id=tool_use_id, tool_name="bash", state=state
        )
    }


# --- a rewind clears half-assembled output ------------------------------------------------
def test_a_rewind_drops_the_deltas_before_it():
    assembler = _convert.Assembler("s1")
    se = cpb.StreamEvent

    def event(**payload) -> pb.ServerEvent:
        return pb.ServerEvent(session_id="s1", **payload)

    _convert.server_event(
        event(stream_event=se(message_start=cpb.MessageStartEvent(id="m"))),
        assembler,
        partial=False,
    )
    _convert.server_event(
        event(
            stream_event=se(text_delta=cpb.TextDeltaEvent(block_index=0, text="before the rewind"))
        ),
        assembler,
        partial=False,
    )
    rewound = _convert.server_event(
        event(session_rewound=pb.SessionRewoundEvent(truncated_to_seq=3)), assembler, partial=False
    )
    assert not [m for m in rewound if isinstance(m, AssistantMessage)]  # nothing flushed
    out = _convert.server_event(
        event(stream_event=se(message_start=cpb.MessageStartEvent(id="m2"))),
        assembler,
        partial=False,
    )
    assert not [m for m in out if isinstance(m, AssistantMessage)]  # no phantom message


# --- a gap never leaves another client's turn looking like ours ---------------------------
def test_the_ambient_scope_is_repaired_after_an_overflow():
    ambient = OwnTurnScope("", Role.OWNER)
    ambient.own_done = True
    resync = pb.ServerEvent(
        resync_required=pb.ResyncRequiredEvent(
            reason="overflow", turn_in_flight=True, running_turn_id=2
        )
    )
    ambient.observe(resync)
    ambient.repair_ambient(resync.resync_required)
    prompt = pb.ServerEvent(permission_request=pb.PermissionRequest(request_id="p"))
    assert not ambient.observe(prompt)  # turn 2 is another client's
    ambient.observe(pb.ServerEvent(turn_completed=pb.TurnCompletedEvent()))
    assert ambient.observe(prompt)  # idle again: the session's own


async def test_after_an_overflow_another_clients_prompt_is_not_answered(fake, options):
    async def script(stream: FakeStream) -> None:
        # The gap swallowed another client's TurnStarted: only the snapshot says so.
        await stream.send(
            resync_required=pb.ResyncRequiredEvent(
                reason="overflow", turn_in_flight=True, running_turn_id=7
            )
        )
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-theirs"))
        await stream.send(**turn_completed())
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-ours"))
        await stream.drain()

    seen: list[str] = []

    def allow(request):
        seen.append(request.request_id)
        return PermissionAllow()

    options.can_use_tool = allow
    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await eventually(lambda: "perm-ours" in seen)
        await session.close("detach")
    assert seen == ["perm-ours"]


# --- a writer that dies leaves no caller waiting ------------------------------------------
async def test_a_dead_writer_fails_every_pending_write(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        stream = session._main
        stuck = asyncio.Event()

        async def never(event):
            stuck.set()
            await asyncio.Event().wait()

        stream._call.write = never
        first = asyncio.ensure_future(session.set_paused(True))
        second = asyncio.ensure_future(session.set_paused(False))
        await asyncio.wait_for(stuck.wait(), WAIT)
        stream.writer.cancel()  # as half_close does after DRAIN_TIMEOUT
        for pending in (first, second):
            with pytest.raises(SessionEnded):
                await asyncio.wait_for(pending, WAIT)
        with pytest.raises(SessionEnded):  # and nothing later waits either
            await asyncio.wait_for(session.set_paused(True), WAIT)
        stream._call.cancel()
        await session.close("detach")


# --- a response whose events were read elsewhere ends -------------------------------------
async def test_a_response_already_read_by_receive_messages_ends(fake, options):
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        async for item in session.receive_messages():
            if isinstance(item, ResultMessage):
                break
        assert await asyncio.wait_for(collect(session.receive_response()), WAIT) == []
        await session.close("detach")


async def test_one_session_idle_ends_two_responses(fake, options):
    # Two submissions with detached work; one wake turn and one SessionIdle
    # end both. Each response gets them.
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")  # A: turn 1
        await stream.send(**background("bg-a", pb.BackgroundTaskEvent.STARTED))
        await stream.send(**turn_completed())
        await stream.recv_kind("chat_turn")  # B: turn 2
        await stream.send(**background("bg-b", pb.BackgroundTaskEvent.STARTED))
        await stream.send(**turn_completed())
        await stream.send(**background("bg-a", pb.BackgroundTaskEvent.COMPLETED))
        await stream.send(**background("bg-b", pb.BackgroundTaskEvent.COMPLETED))
        await stream.send(turn_started=pb.TurnStartedEvent(turn_id=0))
        await stream.send_all(text_reply("both done"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("a")
        await session.query("b")
        first = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        second = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    for items in (first, second):
        assert "both done" in [i.text for i in items if isinstance(i, AssistantMessage)]
        assert type(items[-1]).__name__ == "SessionIdle"


# --- stopping while children's output is yielded loses nothing ----------------------------
async def test_breaking_out_during_child_output_keeps_other_responses(fake, options):
    gate: dict[str, asyncio.Event] = {}

    def event(name: str) -> asyncio.Event:  # made on the fake's loop
        return gate.setdefault(name, asyncio.Event())

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")  # A: launches kid
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(
            session_launch_ended=pb.SessionLaunchEndedEvent(
                session_id="kid", launched_by_session_id="s1", root_session_id="s1"
            )
        )
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.recv_kind("chat_turn")  # B: queued while A settles its child
        await stream.send_all(text_reply("b's answer"))
        await stream.send(**turn_completed())
        event("b_sent").set()
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await event("b_sent").wait()
        await stream.send_all(text_reply("kid output"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("a")
        await session.query("b")
        first = session.receive_response()
        broke = False
        async for item in first:
            if item.session_id == "kid":
                broke = True
                break  # stop reading A in the middle of its child's output
        await first.aclose()  # as `async with aclosing(...)` would
        second = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert broke  # it did stop during the child's output
    assert "b's answer" in [i.text for i in second if isinstance(i, AssistantMessage)]
    assert isinstance(second[-1], ResultMessage)


# --- a switch never waits on a stream that ended ------------------------------------------
async def test_a_switch_fails_when_the_stream_ends_without_session_ended(fake, options):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("set_model")
        # The RPC ends: a clean EOF, no SessionEnded, no CommandResult.

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        with pytest.raises(SessionEnded):
            await asyncio.wait_for(session.set_model("other/model"), WAIT)
        await session.close("detach")


# --- a guest's own command gets its prompts answered --------------------------------------
async def test_a_guests_command_answers_its_own_prompts_only(fake, options):
    from .test_v12 import foreign_turn

    answered: list[str] = []

    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("command")
        await foreign_turn(stream, "theirs", prompt=True)  # perm-foreign: not ours
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-cmd"))
        try:
            response = await asyncio.wait_for(stream.recv_kind("permission_response"), 2)
            answered.append(response.permission_response.request_id)
        finally:
            await stream.send(
                command_result=pb.CommandResult(
                    request_id=event.command.request_id, status=pb.COMMAND_STATUS_OK
                )
            )
        await stream.drain()

    options.can_use_tool = lambda request: PermissionAllow()
    fake.service.scripts["live-1"] = script
    async with MinimalClient(options) as client:
        session = await client.attach("live-1")
        assert session.role is Role.GUEST
        await session.command("deploy")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert answered == ["perm-cmd"]


# --- errors stay with their own turn ------------------------------------------------------
async def test_a_refusals_error_never_lands_on_a_later_result(fake, options):
    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        refused = await stream.recv_kind("chat_turn")
        await stream.send(
            error=cpb.ErrorEvent(
                message="unknown model 'nope/x'", request_id=refused.chat_turn.request_id
            )
        )
        stream.auto_turn = True
        await stream.recv_kind("chat_turn")
        await stream.send_all(text_reply("fine"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x", model="nope/x")
        with pytest.raises(TurnRefused):
            await collect(session.receive_response())
        await session.query("y")
        items = await collect(session.receive_response())
        await session.close("detach")
    assert items[-1].errors == [] and not items[-1].is_error


async def test_a_turns_errors_are_its_own_and_a_childs_are_the_childs(fake, options):
    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(error=cpb.ErrorEvent(message="parent hiccup"))
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(
            session_launch_ended=pb.SessionLaunchEndedEvent(
                session_id="kid", launched_by_session_id="s1", root_session_id="s1"
            )
        )
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await stream.send(error=cpb.ErrorEvent(message="kid broke"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    results = {i.session_id: i for i in items if isinstance(i, ResultMessage)}
    assert results["s1"].errors == ["parent hiccup"]
    assert results["kid"].errors == ["kid broke"]


# --- a prompt answer is abandoned when its stream ends ------------------------------------
async def test_an_answer_in_flight_is_abandoned_when_the_stream_ends(fake, options):
    asked = asyncio.Event()
    abandoned = asyncio.Event()

    async def slow_human(request):
        asked.set()
        try:
            await asyncio.Event().wait()
        finally:
            abandoned.set()

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(permission_request=pb.PermissionRequest(request_id="perm-1"))
        await asyncio.sleep(0.2)
        # The RPC ends (no answer will ever be read).

    options.can_use_tool = slow_human
    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await asyncio.wait_for(asyncio.shield(asked.wait()), WAIT)
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await asyncio.wait_for(abandoned.wait(), WAIT)  # before close(), not by it
        await session.close("detach")


# --- any failure attaching a child cleans up ----------------------------------------------
async def test_a_child_that_fails_to_attach_is_not_left_half_registered(fake, options, monkeypatch):
    original = session_module._Stream.open

    async def open_(self, mode=pb.Attach.DRIVER):
        if self.child:
            raise RuntimeError("boom")
        await original(self, mode)

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        monkeypatch.setattr(session_module._Stream, "open", open_)
        await session.query("x")
        items = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        assert "kid" not in session._children and "kid" not in session._attached
        await session.close("detach")
    errors = [i for i in items if isinstance(i, ErrorEvent)]
    assert errors and errors[0].category == "sdk" and "boom" in errors[0].message
