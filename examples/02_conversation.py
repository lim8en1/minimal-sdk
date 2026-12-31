"""A multi-turn session: context carries across turns; fork it to try a branch.

    uv run python examples/02_conversation.py
"""

from __future__ import annotations

import asyncio

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AssistantMessage, MinimalClient, UserMessage


async def turn(session, prompt: str) -> str:
    print(f"\nuser: {prompt}")
    await session.query(prompt)
    text = ""
    async for message in session.receive_response():
        show(message)
        if isinstance(message, AssistantMessage):
            text += message.text
    return text


async def main() -> None:
    args = parse_args(__doc__)
    with Sandbox() as project:
        async with MinimalClient(options(args, project)) as client:
            async with await client.create_session() as session:
                await turn(session, "My favourite colour is teal. Just acknowledge it briefly.")
                answer = await turn(session, "What is my favourite colour? One word.")
                expect("teal" in answer.lower(), "the second turn remembers the first")

                # A fork starts from this transcript; the original is untouched.
                fork = await client.fork(session.session_id)
                forked = await turn(fork, "Remind me: what colour did I say? One word.")
                expect("teal" in forked.lower(), "the fork carries the conversation")
                await fork.close()

                page = await session.messages()
                users = [m for m in page.messages if isinstance(m.message, UserMessage)]
                expect(len(users) >= 2, f"the stored transcript has both prompts ({len(users)})")


if __name__ == "__main__":
    asyncio.run(main())
