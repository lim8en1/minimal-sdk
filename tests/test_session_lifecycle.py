"""Session lifecycle against the fake server: launched runs continued after they
ended, closing by role, withdrawing queued turns, what a resync snapshot
settles, a launched run's own failure, tool-call bindings, and watching."""

from __future__ import annotations

import asyncio

import grpc
import pytest

from minimal_sdk import (
    AssistantMessage,
    ErrorEvent,
    EventsLost,
    MinimalClient,
    PermissionAllow,
    Toolset,
    TurnWithdrawn,
    tool,
)
from minimal_sdk import session as session_module
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, launched, text_reply, turn_completed

WAIT = 3.0


async def collect(agen):
    return [item async for item in agen]


def launch_ended(child: str) -> dict:
    return {
        "session_launch_ended": pb.SessionLaunchEndedEvent(
            session_id=child, launched_by_session_id="s1", root_session_id="s1"
        )
    }


def overflow(*, commands: list[str] = (), prompts: list[str] = ()) -> dict:
    return {
        "resync_required": pb.ResyncRequiredEvent(
            reason="overflow",
            turn_in_flight=False,
            snapshot=pb.ResyncSnapshot(
                commands_in_flight=list(commands), open_prompts=list(prompts)
            ),
        )
    }


# --- a continued launched run is attached again ----------------------------------------


async def test_a_continued_run_is_attached_again_after_it_ended(fake, options):
    kid_streams: list[int] = []

    async def main(stream: FakeStream) -> None:
        for _ in range(2):  # the second turn continues the same child
            await stream.recv_kind("chat_turn")
            await stream.send(**launched("kid"))
            await stream.send(**turn_completed())
            await stream.send(**launch_ended("kid"))
            await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        kid_streams.append(1)
        await stream.send_all(text_reply(f"kid run {len(kid_streams)}"))
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        texts = []
        for prompt in ("first", "again"):
            await session.query(prompt)
            items = await asyncio.wait_for(collect(session.receive_response()), WAIT)
            texts += [
                i.text for i in items if isinstance(i, AssistantMessage) and i.session_id == "kid"
            ]
        await session.close("detach")
    assert len(kid_streams) == 2
    assert texts == ["kid run 1", "kid run 2"]


# --- closing: the default follows whose session it is -----------------------------------


async def test_closing_defaults_by_role(fake, options):
    async with MinimalClient(options) as client:
        own = await client.create_session()
        await own.close()  # created here: terminated
        joined = await client.attach("live-x")
        await joined.close()  # joined: detached, someone else may drive it
        forced = await client.attach("live-y")
        await forced.close("terminate")  # asked for explicitly: terminated
        async with await client.attach("live-z"):
            pass  # a context manager's exit is the default close
    assert fake.service.ends(own.session_id) == [pb.EndSession.TERMINATE]
    assert fake.service.ends("live-x") == [pb.EndSession.DETACH]
    assert fake.service.ends("live-y") == [pb.EndSession.TERMINATE]
    assert fake.service.ends("live-z") == [pb.EndSession.DETACH]


# --- interrupt(include_queued=True) withdraws this client's later queued turns -----------


async def test_include_queued_withdraws_every_queued_turn_of_ours(fake, options):
    withdrawn: list[int] = []

    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        first = await stream.recv_kind("chat_turn")
        second = await stream.recv_kind("chat_turn")
        ids = [
            await stream.announce_turn(first, start=False),
            await stream.announce_turn(second, start=False),
        ]
        for _ in ids:
            event = await stream.recv_kind("cancel_queued_turn")
            withdrawn.append(event.cancel_queued_turn.turn_id)
            await stream.send(
                turn_canceled=pb.TurnCanceledEvent(
                    turn_id=event.cancel_queued_turn.turn_id, removed=True
                )
            )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("one")
        await session.query("two")
        await asyncio.sleep(0.1)  # both named (TurnQueued) by now
        await session.interrupt(include_queued=True)
        for _ in range(2):
            with pytest.raises(TurnWithdrawn):
                await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert sorted(withdrawn) == [1, 2]


async def test_without_include_queued_only_the_first_turn_is_withdrawn(fake, options):
    withdrawn: list[int] = []

    async def script(stream: FakeStream) -> None:
        stream.auto_turn = False
        first = await stream.recv_kind("chat_turn")
        second = await stream.recv_kind("chat_turn")
        await stream.announce_turn(first, start=False)
        await stream.announce_turn(second, start=False)
        while (event := await stream.recv()) is not None:
            if event.WhichOneof("payload") == "cancel_queued_turn":
                withdrawn.append(event.cancel_queued_turn.turn_id)

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("one")
        await session.query("two")
        await asyncio.sleep(0.1)
        await session.interrupt()
        await asyncio.sleep(0.2)
        await session.close("detach")
    assert withdrawn == [1]


# --- a resync snapshot settles switches and prompts the gap answered --------------------


@pytest.fixture
def fast_switch_grace(monkeypatch):
    monkeypatch.setattr(session_module, "SWITCH_SENT_GRACE", 0.0)
    monkeypatch.setattr(session_module, "SWITCH_RESULT_GRACE", 0.05)


async def test_a_switch_whose_result_fell_in_a_gap_fails(fake, options, fast_switch_grace):
    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("set_model")
        await stream.send(**overflow(commands=[]))  # answered inside the gap
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        with pytest.raises(EventsLost):
            await asyncio.wait_for(session.set_model("p/m"), WAIT)
        await session.close("detach")


async def test_a_switch_still_in_flight_or_answered_behind_the_notice_succeeds(
    fake, options, fast_switch_grace
):
    async def script(stream: FakeStream) -> None:
        listed = await stream.recv_kind("set_model")
        await stream.send(**overflow(commands=[listed.set_model.request_id]))
        await asyncio.sleep(0.2)  # well past the grace: it is still listed
        await stream.send(
            command_result=pb.CommandResult(
                request_id=listed.set_model.request_id, status=pb.COMMAND_STATUS_OK
            )
        )
        behind = await stream.recv_kind("set_model")
        await stream.send(**overflow(commands=[]))
        await stream.send(
            command_result=pb.CommandResult(  # queued right behind
                request_id=behind.set_model.request_id, status=pb.COMMAND_STATUS_OK
            )
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        assert (await asyncio.wait_for(session.set_model("p/a"), WAIT)).status == "ok"
        assert (await asyncio.wait_for(session.set_model("p/b"), WAIT)).status == "ok"
        await session.close("detach")


async def test_a_prompt_the_gap_resolved_stops_its_callback(fake, options):
    started = asyncio.Event()
    cancelled = asyncio.Event()
    responses: list[pb.ClientEvent] = []

    async def slow(request):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return PermissionAllow()

    async def script(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(permission_request=pb.PermissionRequest(request_id="p1"))
        await stream.send(permission_request=pb.PermissionRequest(request_id="p2"))
        await asyncio.sleep(0.2)
        await stream.send(**overflow(prompts=["p2"]))  # p1 was answered elsewhere
        while (event := await stream.recv()) is not None:
            if event.WhichOneof("payload") == "permission_response":
                responses.append(event)

    fake.service.scripts["s1"] = script
    options.can_use_tool = slow
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        await asyncio.wait_for(started.wait(), WAIT)
        await asyncio.wait_for(cancelled.wait(), WAIT)
        assert ("s1", "p1") not in session._pending
        assert ("s1", "p2") in session._pending  # still open: still being answered
        await session.close("detach")
    assert responses == []


async def test_a_launched_runs_prompt_the_gap_resolved_stops_too(fake, options):
    cancelled = asyncio.Event()

    async def slow(request):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return PermissionAllow()

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await stream.send(permission_request=pb.PermissionRequest(request_id="k1"))
        await asyncio.sleep(0.2)
        await stream.send(**overflow(prompts=[]))
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    options.can_use_tool = slow
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        await asyncio.wait_for(cancelled.wait(), WAIT)
        await session.close("detach")


# --- a launched run's own stream failure reaches its launcher's response ----------------


async def test_a_launched_runs_stream_failure_is_reported_to_its_launcher(fake, options):
    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await asyncio.sleep(0.2)  # the kid's stream fails meanwhile
        await stream.send(**launch_ended("kid"))
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await stream.context.abort(grpc.StatusCode.UNAVAILABLE, "kid's transport broke")

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    errors = [i for i in items if isinstance(i, ErrorEvent) and i.session_id == "kid"]
    assert [e.category for e in errors] == ["transport"]
    assert "kid's transport broke" in errors[0].message


# --- every launched run bound for tool calls is released on close -----------------------


@tool
def noop() -> str:
    """Does nothing."""
    return "ok"


async def test_a_finished_launched_run_is_unbound_on_close(fake, options):
    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(**launch_ended("kid"))
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.sdk_tools.enabled = True
    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    options.toolsets = [Toolset("nop", [noop])]
    tools = fake.service.sdk_tools
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await asyncio.sleep(0.1)  # the kid's stream closed at its turn's end
        assert "kid" not in session._children
        await session.close("detach")
    assert ("tok1", "kid") in tools.binds
    assert ("tok1", "kid") in tools.unbinds


# --- watch() returns once the server has the observer -----------------------------------


async def test_watch_returns_only_after_the_servers_first_event(fake, options):
    fake.service.observer_notice = False

    async def script(stream: FakeStream) -> None:
        await asyncio.sleep(0.3)  # the server registers the observer late
        await stream.send(resync_required=pb.ResyncRequiredEvent(reason="late_attach"))
        await stream.drain()

    fake.service.scripts["live-w"] = script
    async with MinimalClient(options) as client:
        loop = asyncio.get_running_loop()
        start = loop.time()
        watched = await client.watch("live-w")
        assert loop.time() - start >= 0.25
        await watched.close()


async def test_watch_gives_up_waiting_after_its_bound(fake, options, monkeypatch):
    fake.service.observer_notice = False
    monkeypatch.setattr(session_module, "WATCH_SYNC_TIMEOUT", 0.2)

    async def script(stream: FakeStream) -> None:
        await stream.drain()  # never says anything

    fake.service.scripts["live-q"] = script
    async with MinimalClient(options) as client:
        watched = await asyncio.wait_for(client.watch("live-q"), WAIT)
        assert watched.observing
        await watched.close()
