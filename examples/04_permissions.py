"""Permission callbacks: decide, per call, what the agent may run.

The agent may use bash; the callback allows a few plain read-only commands
and denies everything else (chains, redirections, other commands) with a
message the model sees.

    uv run python examples/04_permissions.py
"""

from __future__ import annotations

import asyncio
import shlex

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AgentDefinition, PermissionAllow, PermissionDeny, query

# A deliberately small allowlist: commands that only read, whatever their
# flags. (No `find`: -delete/-exec make it a writer. No `sed`, `awk`, `tee`...)
READ_ONLY = {"ls", "cat", "head", "tail", "wc", "grep"}
# Anything that chains, redirects, substitutes or pipes makes the first word
# meaningless as a description of the command: "ls && rm x", "cat a > b".
SHELL_SYNTAX = set(";&|<>`$()\\\n\r")
decisions: list[tuple[str, str]] = []


def command_text(request) -> str:
    """The command a bash permission request shows ("bash: ls -la" -> "ls -la")."""
    text = request.summary or ""
    for prefix in (f"{request.tool_name}: ", "$ "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text.strip()


def can_use_tool(request) -> PermissionAllow | PermissionDeny:
    """Allow one plain read-only command; deny everything else.

    A permission callback is a policy hook, not a sandbox: it judges what the
    request shows. So it fails closed: a command the server could not fully
    name (request.complete is False, e.g. `eval "$X"`), any shell syntax, or a
    command not on the list is denied. For real isolation, run the server's tools in a
    sandbox (a container, a VM, a throwaway user).
    """
    text = command_text(request)
    reason = None
    if request.tool_name != "bash":
        reason = "only bash is allowed"
    elif not request.complete:
        reason = "the server could not name everything this command runs"
    elif any(ch in SHELL_SYNTAX for ch in text):
        reason = "shell syntax (chaining, redirection, substitution) is not allowed"
    else:
        try:
            words = shlex.split(text)
        except ValueError:
            words = []
        if not words or words[0] not in READ_ONLY:
            reason = "not a read-only command"
    decisions.append(("deny" if reason else "allow", text or request.tool_name))
    if reason:
        return PermissionDeny(f"Denied: {reason}. Only plain read-only commands "
                              f"({', '.join(sorted(READ_ONLY))}) are allowed here.")
    return PermissionAllow()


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
