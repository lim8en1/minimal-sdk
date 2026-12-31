"""One prompt, streamed: the smallest program (the SDK's `minimal run`).

    uv run python examples/01_query.py
"""

from __future__ import annotations

import asyncio

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AssistantMessage, ResultMessage, query


async def main() -> None:
    args = parse_args(__doc__)
    with Sandbox() as project:
        reply, result = "", None
        async for message in query("In one sentence: what is a race condition?",
                                   options(args, project)):
            show(message)
            if isinstance(message, AssistantMessage):
                reply += message.text
            if isinstance(message, ResultMessage):
                result = message
        expect(result is not None and result.stop_reason == "end_turn", "the turn ended normally")
        expect(len(reply.strip()) > 20, "the model answered")


if __name__ == "__main__":
    asyncio.run(main())
