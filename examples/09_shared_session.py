"""One session, several clients: two drivers and a watcher.

Each driver's receive_response() follows its own turn only, even when the
two submit at once; the watcher (read-only) sees both.

    uv run python examples/09_shared_session.py
"""

from __future__ import annotations

import asyncio

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import AssistantMessage, MinimalClient, ResultMessage


async def ask(session, prompt: str) -> str:
    await session.query(prompt)
    return "".join(
        [m.text async for m in session.receive_response() if isinstance(m, AssistantMessage)]
    )


WATCH_TIMEOUT = 30.0


async def main() -> None:
    args = parse_args(__doc__)
    with Sandbox() as project:
        run = options(args, project)
        async with (
            MinimalClient(run) as alice,
            MinimalClient(run) as bob,
            MinimalClient(run) as watcher,
        ):
            session_a = await alice.create_session()
            watched = await watcher.watch(session_a.session_id)
            session_b = await bob.resume(session_a.session_id)  # live: Bob joins it

            answers = await asyncio.gather(
                ask(session_a, "Reply with exactly the word: apple"),
                ask(session_b, "Reply with exactly the word: banana"),
            )
            print(f"alice got: {answers[0]!r}\nbob got:   {answers[1]!r}")

            # Both turns are over, so the watcher only has to catch up: a
            # bound, so a missed turn fails the check instead of hanging.
            results: list[ResultMessage] = []

            async def both_turns() -> None:
                async for message in watched.receive_messages():
                    if isinstance(message, ResultMessage):
                        results.append(message)
                        if len(results) == 2:
                            return

            try:
                await asyncio.wait_for(both_turns(), WATCH_TIMEOUT)
            except asyncio.TimeoutError:
                pass  # checked below
            turns = len(results)
            await watched.close()
            await session_b.close("detach")
            await session_a.close()
        expect(
            "apple" in answers[0].lower() and "banana" not in answers[0].lower(),
            "alice's response is alice's turn",
        )
        expect(
            "banana" in answers[1].lower() and "apple" not in answers[1].lower(),
            "bob's response is bob's turn",
        )
        expect(turns == 2, "the watcher saw both turns")


if __name__ == "__main__":
    asyncio.run(main())
