"""Protocol additions since minimal 1.2.0: a confirmation names the command that
asks it, and a launch carries a generation. A 1.2.0 server leaves both empty
(0), and the SDK then behaves as before."""

from __future__ import annotations

import asyncio

from minimal_sdk import AssistantMessage, ConfirmationRequest, MinimalClient, SessionLaunched
from minimal_sdk._proto.minimal.v1 import session_service_pb2 as pb

from .fake_server import FakeStream, launched, text_reply, turn_completed

WAIT = 3.0


async def collect(agen):
    return [item async for item in agen]


def confirmation(request_id: str, command: str = "") -> dict:
    return {
        "confirmation_request": pb.ConfirmationRequest(
            request_id=request_id,
            kind="command_confirmation",
            title=request_id,
            options=["yes", "no"],
            safe_option="no",
            command_request_id=command,
        )
    }


def launch_ended(child: str, generation: int, *, session_ended: bool = False) -> dict:
    return {
        "session_launch_ended": pb.SessionLaunchEndedEvent(
            session_id=child,
            launched_by_session_id="s1",
            root_session_id="s1",
            session_ended=session_ended,
            generation=generation,
        )
    }


# --- confirmations name their command ----------------------------------------------------


async def test_a_confirmation_for_another_clients_command_is_not_answered(fake, options):
    # No turn runs, so the owner's scope would claim any question; the
    # command id says whose it is.
    answered: list[str] = []
    seen: list[ConfirmationRequest] = []

    async def script(stream: FakeStream) -> None:
        mine = (await stream.recv_kind("command")).command.request_id
        await stream.send(**confirmation("c-theirs", command="cmd-of-another-client"))
        await stream.send(**confirmation("c-mine", command=mine))
        answered.append(
            (await stream.recv_kind("confirmation_response")).confirmation_response.request_id
        )
        await stream.send(
            command_result=pb.CommandResult(request_id=mine, status=pb.COMMAND_STATUS_OK)
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    options.on_confirmation = lambda request: (seen.append(request), "yes")[1]
    async with MinimalClient(options) as client:
        session = await client.create_session()
        request_id = await session.command("clear")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert answered == ["c-mine"]
    assert [(r.request_id, r.command_request_id) for r in seen] == [("c-mine", request_id)]


async def test_our_commands_confirmation_is_answered_during_another_clients_turn(fake, options):
    # Another client's turn is running: by scope the question would be
    # foreign, but it names our command.
    fake.service.auto_turn = False
    answered: list[str] = []

    async def script(stream: FakeStream) -> None:
        await stream.send(turn_queued=pb.TurnQueuedEvent(turn_id=7, request_id="their-turn"))
        await stream.send(turn_started=pb.TurnStartedEvent(turn_id=7))
        mine = (await stream.recv_kind("command")).command.request_id
        await stream.send(**confirmation("c-mine", command=mine))
        answered.append(
            (await stream.recv_kind("confirmation_response")).confirmation_response.chosen_option
        )
        await stream.send(
            command_result=pb.CommandResult(request_id=mine, status=pb.COMMAND_STATUS_OK)
        )
        await stream.send(**turn_completed())  # the other client's turn ends
        await stream.drain()

    fake.service.scripts["s1"] = script
    options.on_confirmation = lambda request: "yes"
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await asyncio.sleep(0.1)  # the other turn is running
        await session.command("clear")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert answered == ["yes"]


async def test_a_confirmation_naming_no_command_keeps_the_scope_rule(fake, options):
    # A 1.2.0 server (or a question no command asks): the turn scope decides,
    # as before -- our command's question is ours.
    answered: list[str] = []

    async def script(stream: FakeStream) -> None:
        mine = (await stream.recv_kind("command")).command.request_id
        await stream.send(**confirmation("c-old"))
        answered.append(
            (await stream.recv_kind("confirmation_response")).confirmation_response.request_id
        )
        await stream.send(
            command_result=pb.CommandResult(request_id=mine, status=pb.COMMAND_STATUS_OK)
        )
        await stream.drain()

    fake.service.scripts["s1"] = script
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.command("clear")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert answered == ["c-old"]


async def test_a_launched_run_answers_only_confirmations_that_are_ours(fake, options):
    kid_answers: list[str] = []

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid"))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        await stream.send(**confirmation("k-theirs", command="cmd-of-another-client"))
        await stream.send(**confirmation("k-plain"))
        kid_answers.append(
            (await stream.recv_kind("confirmation_response")).confirmation_response.request_id
        )
        await stream.send(**turn_completed())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert kid_answers == ["k-plain"]


# --- launches carry a generation ---------------------------------------------------------


def _kid_script(runs: list[str]):
    async def kid(stream: FakeStream) -> None:
        runs.append(f"kid run {len(runs) + 1}")
        await stream.send_all(text_reply(runs[-1]))
        await stream.send(**turn_completed())
        await stream.drain()

    return kid


async def test_a_launch_heard_again_is_not_followed_again_but_a_continue_is(fake, options):
    runs: list[str] = []

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid", generation=1))
        await stream.send(**turn_completed())
        await stream.send(**launch_ended("kid", 1))
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.recv_kind("chat_turn")
        # A continue, followed to its end; then the first launch again (a
        # late copy from another ancestor's stream): old news, though no
        # stream of the run is open -- without generations it was followed.
        await stream.send(**launched("kid", generation=2))
        await asyncio.wait_for(kid_done.wait(), WAIT)
        await asyncio.sleep(0.2)  # the client has seen the run's stream end
        await stream.send(**launched("kid", generation=1))
        await asyncio.sleep(0.2)
        await stream.send(**turn_completed())
        await stream.send(**launch_ended("kid", 2))
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    kid_done = asyncio.Event()
    kid = _kid_script(runs)

    async def kid_then_signal(stream: FakeStream) -> None:
        await kid(stream)
        if len(runs) == 2:
            kid_done.set()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid_then_signal
    async with MinimalClient(options) as client:
        session = await client.create_session()
        texts, launches = [], []
        for prompt in ("first", "again"):
            await session.query(prompt)
            items = await asyncio.wait_for(collect(session.receive_response()), WAIT)
            texts += [
                i.text for i in items if isinstance(i, AssistantMessage) and i.session_id == "kid"
            ]
            launches += [i.generation for i in items if isinstance(i, SessionLaunched)]
        await session.close("detach")
    assert runs == ["kid run 1", "kid run 2"]
    assert texts == ["kid run 1", "kid run 2"]
    assert 2 in launches  # the generation reaches the caller


async def test_a_launch_whose_end_was_heard_first_is_not_followed(fake, options):
    runs: list[str] = []

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        # The end came first (the start was on another, slower stream).
        await stream.send(**launch_ended("kid", 3, session_ended=True))
        await stream.send(**launched("kid", generation=3))
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = _kid_script(runs)
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert runs == []


async def test_a_continue_heard_while_the_last_launch_closes_is_followed_after(fake, options):
    runs: list[str] = []
    first_closing = asyncio.Event()
    second_done = asyncio.Event()

    async def main(stream: FakeStream) -> None:
        await stream.recv_kind("chat_turn")
        await stream.send(**launched("kid", generation=1))
        await first_closing.wait()
        await stream.send(**launched("kid", generation=2))  # its stream is still closing
        await asyncio.wait_for(second_done.wait(), WAIT)
        await stream.send(**turn_completed())
        await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    async def kid(stream: FakeStream) -> None:
        runs.append(f"kid run {len(runs) + 1}")
        await stream.send_all(text_reply(runs[-1]))
        await stream.send(**turn_completed())
        await stream.drain()  # the client half-closed: this stream is closing
        if len(runs) == 1:
            first_closing.set()
            await asyncio.sleep(0.3)  # and stays open a while
        else:
            second_done.set()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = kid
    async with MinimalClient(options) as client:
        session = await client.create_session()
        await session.query("go")
        items = await asyncio.wait_for(collect(session.receive_response()), WAIT * 2)
        await session.close("detach")
    assert runs == ["kid run 1", "kid run 2"]
    assert [
        i.text for i in items if isinstance(i, AssistantMessage) and i.session_id == "kid"
    ] == runs


async def test_without_generations_a_finished_run_is_followed_again(fake, options):
    # A 1.2.0 server: generation 0 on every launch. A re-announcement after
    # the run's stream finished is followed (the 1.2 behaviour).
    runs: list[str] = []

    async def main(stream: FakeStream) -> None:
        for _ in range(2):
            await stream.recv_kind("chat_turn")
            await stream.send(**launched("kid"))
            await stream.send(**turn_completed())
            await stream.send(**launch_ended("kid", 0))
            await stream.send(session_idle=pb.SessionIdleEvent())
        await stream.drain()

    fake.service.scripts["s1"] = main
    fake.service.scripts["kid"] = _kid_script(runs)
    async with MinimalClient(options) as client:
        session = await client.create_session()
        for prompt in ("first", "again"):
            await session.query(prompt)
            await asyncio.wait_for(collect(session.receive_response()), WAIT)
        await session.close("detach")
    assert runs == ["kid run 1", "kid run 2"]
