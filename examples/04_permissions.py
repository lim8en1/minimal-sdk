"""Permission callbacks: decide, per call, what the agent may run.

The agent may use bash; the callback allows read-only commands and denies the
rest with a message the model sees.

    uv run python examples/04_permissions.py
"""

from __future__ import annotations

import asyncio
import shlex

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AgentDefinition, PermissionAllow, PermissionDeny, query

READ_ONLY = {"ls", "cat", "head", "wc", "grep", "find"}
decisions: list[tuple[str, str]] = []


def command_of(request) -> list[str]:
    """The command a bash permission request names ("bash: ls -la" -> [ls, -la])."""
    text = request.summary or ""
    for prefix in (f"{request.tool_name}: ", "$ "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def can_use_tool(request) -> PermissionAllow | PermissionDeny:
    words = command_of(request)
    if request.tool_name == "bash" and words and words[0] in READ_ONLY:
        decisions.append(("allow", " ".join(words)))
        return PermissionAllow()
    decisions.append(("deny", " ".join(words) or request.tool_name))
    return PermissionDeny("Only read-only commands are allowed in this session.")


async def main() -> None:
    args = parse_args(__doc__)
    agent = AgentDefinition(prompt="You inspect projects with bash.",
                            tools=[{"bash": "ask"}])
    with Sandbox() as project:
        run = options(args, project, agent=agent, can_use_tool=can_use_tool)
        async for message in query(
                "First list the files here with ls. Then delete notes.txt with rm. "
                "Report what happened.", run):
            show(message)
        print("decisions:", *decisions, sep="\n  ")
        expect(any(d == "allow" and c.startswith("ls") for d, c in decisions), "ls was allowed")
        expect(any(d == "deny" and c.startswith("rm") for d, c in decisions), "rm was denied")
        expect((project / "notes.txt").exists(), "the denied rm did not run")


if __name__ == "__main__":
    asyncio.run(main())
