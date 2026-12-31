"""Fan out several runs as one group with a shared budget, and watch them.

    uv run python examples/fan_out_with_budget.py
"""

from __future__ import annotations

import asyncio

from minimal_sdk import MinimalClient, Options, ResultMessage

TASKS = ["summarise README.md", "list the TODOs in src/", "describe the test layout"]


async def run_one(client: MinimalClient, group_id: str, task: str) -> str:
    session = await client.create_session(Options(group=group_id, budget_usd=0.50))
    await session.query(task)
    result = None
    async for message in session.receive_response():
        if isinstance(message, ResultMessage):
            result = message
    await session.close("detach")
    if result and result.stop and result.stop.budget_exceeded:
        return f"{task}: stopped by {result.stop}"
    return f"{task}: {result.stop_reason if result else 'no result'}"


async def main() -> None:
    async with MinimalClient() as client:
        group, _ = await client.groups.create("survey", title="Repo survey", budget_usd=2.0)
        outcomes = await asyncio.gather(*(run_one(client, group.group_id, t) for t in TASKS))
        print("\n".join(outcomes))
        totals = await client.costs.totals(group=group.group_id)
        print(f"group spend: ${totals.cost:.4f}" + ("" if totals.cost_known else " (at least)"))


if __name__ == "__main__":
    asyncio.run(main())
