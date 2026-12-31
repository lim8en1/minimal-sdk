"""Python functions as tools: the model calls them, they run in this process.

    uv run python examples/03_python_tools.py
"""

from __future__ import annotations

import asyncio

from _common import Sandbox, expect, options, parse_args, show

from minimal_sdk import AgentDefinition, AssistantMessage, ToolCall, Toolset, query, tool

PRICES = {"bolt": 0.12, "nut": 0.05, "washer": 0.02}
calls: list[str] = []


@tool
def price_of(part: str) -> str:
    """The unit price of a warehouse part, in USD. Parts: bolt, nut, washer."""
    calls.append(f"price_of({part})")
    if part not in PRICES:
        raise KeyError(f"unknown part {part!r}")
    return f"{PRICES[part]:.2f}"


@tool
def multiply(a: float, b: float, call: ToolCall) -> str:
    """Multiply two numbers exactly."""
    calls.append(f"multiply({a}, {b}) for {call.session_id[:8]}")
    return repr(a * b)


warehouse = Toolset("warehouse", [price_of, multiply])


async def main() -> None:
    args = parse_args(__doc__)
    agent = AgentDefinition(
        prompt="You answer questions about warehouse costs. Never guess a price or do "
               "arithmetic in your head: always use the warehouse tools.",
        toolsets=[warehouse])
    with Sandbox() as project:
        answer = ""
        async for message in query("What do 40 bolts cost?", options(args, project, agent=agent)):
            show(message)
            if isinstance(message, AssistantMessage):
                answer += message.text
        print("tool calls that ran here:", calls)
        expect(any(c.startswith("price_of(bolt") for c in calls), "price_of ran in this process")
        expect("4.8" in answer, "the answer uses the tools' numbers (40 x 0.12 = 4.80)")


if __name__ == "__main__":
    asyncio.run(main())
