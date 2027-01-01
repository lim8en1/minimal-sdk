"""Session behaviour against the minimal 1.2 protocol: own-turn scoping in a
shared session, targeted cancels, launched runs, Presence, SessionEnded,
confirmations, prompt replays, and the sdk-tools lost-race case."""

from __future__ import annotations

import asyncio

import grpc
import pytest

from minimal_sdk import (
    AssistantMessage,
    MinimalClient,
    PermissionAllow,
    PluginRefused,
    ResultMessage,
    ServerUnavailable,
    SessionLaunched,
    Toolset,
    TurnRefused,
    TurnWithdrawn,
    VersionMismatch,
)
from minimal_sdk._proto.minimal.v1 import common_pb2 as cpb
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, launched, text_reply, turn_completed


async def collect(agen):
    return [item async for item in agen]


def on_fake(fake, coro):
    return asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coro, fake.loop))


async def foreign_turn(stream: FakeStream, text: str, *, prompt: bool = False) -> None:
    """Another client's whole turn on the same session (no request id of ours)."""
    ids = stream.service.turn_ids
    ids[stream.session_id] = ids.get(stream.session_id, 0) + 1
    tid = ids[stream.session_id]
    await stream.send(
        turn_queued=pb.TurnQueuedEvent(turn_id=tid, text=text, request_id="someone-else")
    )
    await stream.send(turn_started=pb.TurnStartedEvent(turn_id=tid))
    if prompt:
        await stream.send(
            permission_request=pb.PermissionRequest(request_id="perm-foreign", tool_name="bash")
        )
    await stream.send_all(text_reply(text))
    await stream.send(**turn_completed())


# --- own-turn scoping in a shared session ----------------------------------------------


async def test_a_response_skips_another_clients_turns_before_and_after(fake, options):
    answered: list[str] = []

    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        await foreign_turn(stream, "theirs before", prompt=True)  # runs ahead of ours
        tid = await stream.announce_turn(event)
        await stream.send_all(text_reply("ours"))
        await stream.send(**turn_completed())
        await foreign_turn(stream, "theirs after")
        while (e := await stream.recv()) is not None:
            if e.WhichOneof("payload") == "permission_response":
                answered.append(e.permission_response.request_id)
        assert tid == 2

    async def can_use_tool(request):
        return PermissionAllow()

    fake.service.scripts["s1"] = script
    options.can_use_tool = can_use_tool
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("mine")
        items = await collect(session.receive_response())
        await asyncio.sleep(0.1)
        await session.close("detach")
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["ours"]
    assert sum(isinstance(i, ResultMessage) for i in items) == 1
    assert answered == []  # another client's prompt is theirs to answer
    sent = next(e for e in fake.service.client_events if e.WhichOneof("payload") == "chat_turn")
    assert sent.chat_turn.own_turn and sent.chat_turn.request_id.startswith("turn-")


async def test_a_turn_started_before_its_acceptance_is_still_ours(fake, options):
    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        # The worker starts it before TurnQueued names it (an idle worker).
        await stream.send(turn_started=pb.TurnStartedEvent(turn_id=1))
        await stream.send(
            turn_queued=pb.TurnQueuedEvent(turn_id=1, request_id=event.chat_turn.request_id)
        )
        await stream.send_all(text_reply("early"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        items = await collect(session.receive_response())
        await session.close("detach")
    assert [i.text for i in items if isinstance(i, AssistantMessage)] == ["early"]


async def test_a_refused_turn_raises(fake, options):
    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        await stream.send(
            error=cpb.ErrorEvent(
                message="unknown model 'nope/x'", request_id=event.chat_turn.request_id
            )
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x", model="nope/x")
        with pytest.raises(TurnRefused, match="unknown model"):
            await collect(session.receive_response())
        await session.close("detach")


async def test_a_withdrawn_turn_raises(fake, options):
    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        tid = await stream.announce_turn(event, start=False)
        await stream.send(turn_canceled=pb.TurnCanceledEvent(turn_id=tid, removed=True))
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        with pytest.raises(TurnWithdrawn):
            await collect(session.receive_response())
        await session.close("detach")


async def test_interrupt_names_our_turn(fake, options):
    cancels: list[pb.ClientEvent] = []

    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        tid = await stream.announce_turn(event, start=False)  # queued, not running
        cancels.append(await stream.recv_kind("cancel_queued_turn"))
        await stream.send(turn_started=pb.TurnStartedEvent(turn_id=tid))  # popped anyway
        cancels.append(await stream.recv_kind("cancel"))
        await stream.send(**turn_completed(stop=cpb.STOP_REASON_CANCELLED))
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        reader = asyncio.create_task(collect(session.receive_response()))
        await asyncio.sleep(0.1)
        # While queued: cancel_queued_turn now, and the cancel stays wanted.
        await session.interrupt(include_queued=True)
        await asyncio.sleep(0.2)
        # Usually a no-op by now: the `cancel` asserted below is the automatic
        # resend of the deferred cancel once the turn started running, which
        # is what this test pins (not this second call).
        await session.interrupt(include_queued=True)
        items = await reader
        await session.close("detach")
    assert cancels[0].cancel_queued_turn.turn_id == 1
    assert cancels[1].cancel.turn_id == 1 and cancels[1].cancel.include_queued
    assert items[-1].stop_reason == "cancelled"


async def test_an_interrupt_before_the_turn_is_named_waits_for_it(fake, options):
    cancels: list[pb.ClientEvent] = []

    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        event = await stream.recv_kind("chat_turn")
        await asyncio.sleep(0.2)  # the interrupt lands now, before TurnQueued
        await stream.announce_turn(event)
        cancels.append(await stream.recv_kind("cancel"))
        await stream.send(**turn_completed(stop=cpb.STOP_REASON_CANCELLED))
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await session.interrupt()
        await collect(session.receive_response())
        await session.close("detach")
    assert cancels[0].cancel.turn_id == 1


# --- launched runs ---------------------------------------------------------------


async def test_owned_runs_are_attached_once_unowned_never(fake, options):
    async def parent(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**launched("kid"))  # announced again: same run
        await stream.send(**launched("tool-run", owned=False))  # a run with its own client
        await asyncio.sleep(0.3)
        await stream.send_all(text_reply("parent done"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def child(stream: FakeStream) -> None:
        await stream.send(**launched("grandkid", by="kid", depth=2))  # a unit launch: the root's
        await stream.send_all(text_reply("kid output"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())  # its own run settled
        await stream.drain()

    fake.service.scripts["s1"] = parent
    fake.service.scripts["kid"] = child
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = await collect(session.receive_response())
        await session.close("detach")
    attached = [s.first.session_id for s in fake.service.streams]
    assert attached.count("kid") == 1 and "tool-run" not in attached
    assert [s.first.attach.mode for s in fake.service.streams] == [pb.Attach.DRIVER] * len(attached)
    launches = [i for i in items if isinstance(i, SessionLaunched)]
    assert {(x.launched_session_id, x.owned) for x in launches} >= {("kid", True)}
    assert "kid output" in [i.text for i in items if isinstance(i, AssistantMessage)]


# --- stream obligations ------------------------------------------------------------


async def test_the_stream_is_closed_on_session_ended(fake, options):
    closed = asyncio.Event()

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(session_ended=pb.SessionEndedEvent())
        await stream.drain()  # returns once the client half-closes
        closed.set()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await collect(session.receive_response())
        await on_fake(fake, asyncio.wait_for(closed.wait(), 3))
        await session.close()


async def test_confirmations_default_to_the_safe_option(fake, options):
    chosen: list[str] = []

    async def script(stream: FakeStream) -> None:
        event = await stream.recv_kind("command")
        await stream.send(
            confirmation_request=pb.ConfirmationRequest(
                request_id="confirm-1",
                title="Clear?",
                options=["clear", "keep"],
                safe_option="keep",
            )
        )
        chosen.append(
            (await stream.recv_kind("confirmation_response")).confirmation_response.chosen_option
        )
        await stream.send(
            command_result=pb.CommandResult(
                request_id=event.command.request_id, status=pb.COMMAND_STATUS_OK
            )
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.command("clear")
        await collect(session.receive_response())
        await session.close("detach")
    assert chosen == ["keep"]


async def test_a_prompt_replayed_after_a_resync_is_answered_once(fake, options):
    answers: list[str] = []

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        prompt = pb.PermissionRequest(request_id="perm-1", tool_name="bash")
        await stream.send(permission_request=prompt)
        await stream.send(
            resync_required=pb.ResyncRequiredEvent(
                reason="late_attach", snapshot=pb.ResyncSnapshot(open_prompts=["perm-1"])
            )
        )
        await stream.send(permission_request=prompt)  # the replay
        answers.append(
            (await stream.recv_kind("permission_response")).permission_response.request_id
        )
        await asyncio.sleep(0.3)
        await stream.send(**turn_completed())
        while (e := await stream.recv()) is not None:
            if e.WhichOneof("payload") == "permission_response":
                answers.append(e.permission_response.request_id)

    async def slow_allow(request):
        await asyncio.sleep(0.1)
        return PermissionAllow()

    fake.service.scripts["s1"] = script
    options.can_use_tool = slow_allow
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("x")
        await collect(session.receive_response())
        await session.close("detach")
    assert answers == ["perm-1"]


# --- Presence -------------------------------------------------------------------


async def test_the_client_holds_presence_while_connected(fake, options):
    async with MinimalClient(options):
        await asyncio.sleep(0.1)
        assert fake.service.presence_holds == 1
    await asyncio.sleep(0.2)
    assert fake.service.presence_holds == 0


async def test_a_server_without_presence_is_too_old(fake, options):
    fake.service.presence_status = grpc.StatusCode.UNIMPLEMENTED
    with pytest.raises(VersionMismatch, match=r"1\.2"):
        async with MinimalClient(options):
            pass


async def test_a_draining_server_with_no_successor_is_unavailable(fake, options, monkeypatch):
    from minimal_sdk import _transport

    # The handover waits (within the startup budget) for the draining server
    # to go; this one never does. A short budget keeps the test quick.
    monkeypatch.setattr(_transport, "STARTUP_TIMEOUT", 1.0)
    fake.service.presence_status = grpc.StatusCode.UNAVAILABLE
    fake.service.presence_details = "minimal.server.draining"
    options.autospawn = False
    with pytest.raises(ServerUnavailable):
        async with MinimalClient(options):
            pass


# --- sdk-tools ---------------------------------------------------------------------


async def test_a_lost_toolset_race_fails_loudly(fake, options):
    tools = fake.service.sdk_tools
    tools.enabled = True
    tools.lose_race = (
        "toolset 'calc' is already served, with different tools, by another SDK client"
    )
    options.toolsets = [Toolset("calc", [])]
    with pytest.raises(PluginRefused, match="already served"):
        async with MinimalClient(options):
            pass
