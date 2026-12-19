"""query(): one prompt, one session, streamed -- the SDK's `minimal -p`."""

from __future__ import annotations

from typing import AsyncIterator

from . import types as t
from .client import MinimalClient


async def query(prompt: str, options: t.Options | None = None) -> AsyncIterator[t.Message]:
    """Run `prompt` in a new session (or options.resume) and yield its output.

    Ends with the turn's ResultMessage (or, when the turn spawned subagents or
    background work, at SessionIdle once all of it has settled). On normal
    completion the session is detached -- stored and resumable, like after
    `minimal -p`; if the caller stops iterating early, the turn is cancelled
    and the session terminated.

        async for message in query("What's in this repo?"):
            if isinstance(message, AssistantMessage):
                print(message.text)

    Prefer `async with contextlib.aclosing(query(...)) as stream:` when you may
    break out early, so cleanup runs promptly.
    """
    options = options or t.Options()
    async with MinimalClient(options) as client:
        session = await client.create_session(options)
        finished = False
        try:
            await session.query(prompt)
            async for message in session.receive_response():
                yield message
            finished = True
        finally:
            if finished or session.ended:
                await session.close("detach")
            else:
                try:
                    await session.interrupt(include_queued=True)
                finally:
                    await session.close("terminate")
