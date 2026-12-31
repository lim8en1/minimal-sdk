"""Subagents: an orchestrator fans work out to child sessions that run in parallel.

The children are presets defined here (AgentDefinition); the SDK attaches to
each owned child, so their output arrives in the same stream, tagged with the
child's session id. Use a model that handles concurrency (the default).

    uv run python examples/07_subagents.py
"""

from __future__ import annotations

import asyncio

from _common import CONCURRENT_MODEL, Sandbox, expect, options, parse_args, show

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    MinimalClient,
    PermissionAllow,
    PermissionDeny,
    SessionLaunched,
)

reader = AgentDefinition(
    description="Answers one question about the project by reading its files.",
    prompt="Answer the question you are given by reading the project's files. Be brief.",
    tools=["read", "grep", "glob"])


def allow_spawns(request) -> PermissionAllow | PermissionDeny:
    # Spawning a child asks per target; everything else stays denied.
    return PermissionAllow() if request.tool_name == "spawn_subagent" else PermissionDeny()


async def main() -> None:
    args = parse_args(__doc__, CONCURRENT_MODEL)
    with Sandbox() as project:
        run = options(args, project, can_use_tool=allow_spawns)
        reader_name = reader.install()
        orchestrator = AgentDefinition(
            prompt="You coordinate. Delegate each question to its own subagent with "
                   f"spawn_subagent (agent_preset {reader_name!r}, blocking false), all at "
                   "once, then wait for every answer and combine them into one short report.",
            tools=["spawn_subagent", "wait_task"],
            extra={"tool_config": {"subagents": {"allowed": [reader_name]}}})
        async with MinimalClient(run) as client:
            async with await client.create_session(agent=orchestrator) as session:
                await session.query(
                    "Two questions, one subagent each: (1) What does this service do, per "
                    "README.md? (2) Which TODOs are in inventory.py?")
                launched, child_text, report = set(), 0, ""
                async for message in session.receive_response():
                    show(message, indent="  " if message.session_id != session.session_id else "")
                    if isinstance(message, SessionLaunched) and message.owned:
                        launched.add(message.launched_session_id)
                    if isinstance(message, AssistantMessage):
                        if message.session_id == session.session_id:
                            if message.text.strip():
                                report = message.text  # the last one: the combined report
                        elif message.text.strip():
                            child_text += 1
        print(f"\nchildren launched: {len(launched)}")
        expect(len(launched) >= 2, "two subagents were launched")
        expect(child_text >= 2, "the children's own output was streamed here")
        expect("todo" in report.lower() or "negative" in report.lower(),
               "the report covers the TODOs")


if __name__ == "__main__":
    asyncio.run(main())
