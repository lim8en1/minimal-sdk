"""A Python tool the model can call, end to end.

Needs a running minimal (or `minimal-server` on PATH / $MINIMAL_SERVER_BIN for
autospawn), a configured provider, and the server's sdk-tools plugin.

    uv run python examples/calculator.py "what is 1234 * 5678?"
"""

from __future__ import annotations

import asyncio
import sys

from minimal_sdk import (
    AgentDefinition,
    AssistantMessage,
    Options,
    ResultMessage,
    ToolExecution,
    Toolset,
    query,
    tool,
)


@tool
def multiply(a: float, b: float) -> str:
    """Multiply two numbers exactly."""
    return repr(a * b)


@tool
def add(a: float, b: float) -> str:
    """Add two numbers exactly."""
    return repr(a + b)


calc = Toolset("calc", [add, multiply])

agent = AgentDefinition(
    description="Does arithmetic with exact tools.",
    prompt="You are a calculator. Always use the calc tools for arithmetic; never guess.",
    toolsets=[calc],
)


async def main(prompt: str) -> None:
    async for message in query(prompt, Options(agent=agent)):
        if isinstance(message, ToolExecution) and message.started:
            print(f"  [tool] {message.tool_name} {message.input}")
        elif isinstance(message, AssistantMessage) and message.text:
            print(message.text)
        elif isinstance(message, ResultMessage):
            print(f"[{message.stop_reason}; {message.usage.output_tokens} output tokens]")


if __name__ == "__main__":
    asyncio.run(main(" ".join(sys.argv[1:]) or "What is 1234 * 5678, plus 1?"))
