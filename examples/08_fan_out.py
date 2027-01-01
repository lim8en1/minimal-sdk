"""Fan-out: parallel runs in one group, with budgets and a live status view.

Each run is its own session; the group gives them one budget (cost-tracker)
and one status, and watch_status() shows every member's state as it moves.

    uv run python examples/08_fan_out.py
    uv run python examples/08_fan_out.py --runs 16     # more parallel runs
"""

from __future__ import annotations

import asyncio
import sys

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import MinimalClient, ResultMessage

QUESTIONS = [
    "In one sentence: what does README.md say this service does?",
    "List the function names defined in inventory.py, comma-separated.",
    "When is the deploy window, per notes.txt?",
    "Which part is out of stock, per inventory.py?",
]


async def one_run(client: MinimalClient, run_options, question: str) -> ResultMessage | None:
    async with await client.create_session(run_options) as session:
        await session.query(question)
        result = None
        async for message in session.receive_response():
            if isinstance(message, ResultMessage):
                result = message
        return result


async def watch(client: MinimalClient, group_id: str, seen: set[str]) -> None:
    last = ""
    async for status in client.watch_status(group=group_id):
        line = "  ".join(f"{m.session_id[-6:]}:{m.live_state}" for m in status.members)
        if line != last:
            print(f"  status  {line}")
            last = line
        seen.update(m.live_state for m in status.members)


async def main() -> None:
    args = parse_args(
        __doc__,
        extra=lambda p: p.add_argument(
            "--runs", type=int, default=len(QUESTIONS), help="parallel runs (questions repeat)"
        ),
    )
    questions = [QUESTIONS[i % len(QUESTIONS)] for i in range(args.runs)]
    with Sandbox() as project:
        base = options(args, project)
        async with MinimalClient(base) as client:
            group, _ = await client.groups.create(
                "fan-out-example", title="Fan-out example", budget_usd=0.25 * args.runs, cwd=project
            )
            print(f"group {group.name} ({group.group_id})")
            run_options = options(args, project, group=group.group_id, budget_usd=0.25)
            seen: set[str] = set()
            watcher = asyncio.create_task(watch(client, group.group_id, seen))
            runs = [asyncio.create_task(one_run(client, run_options, q)) for q in questions]
            try:
                results = await asyncio.gather(*runs)
                await asyncio.sleep(0.5)  # the last status deltas
                for question, result in zip(questions, results, strict=True):
                    outcome = result.stop_reason if result else "no result"
                    print(f"- {question[:50]}...: {outcome}")
                # The tool that runs a group records its outcome.
                finished = sum(1 for r in results if r is not None and r.stop_reason == "end_turn")
                outcome = "ok" if finished == len(results) else "partial" if finished else "failed"
                await client.groups.update(group.group_id, status=outcome)
                costs = await client.costs.totals(group=group.group_id)
                print(
                    f"group spend: ${costs.cost:.5f}"
                    f"{'' if costs.cost_known else ' (at least)'} over {costs.turns} turns"
                )
                final = await client.groups.get(group.group_id)
                print(f"group status: {final.status}, members: {final.member_count}")
                group_status = final.status
            finally:
                # Whatever happened above: end every run (one failing leaves
                # its siblings live, and the server refuses to delete a group
                # with live members), stop watching, and -- unless --keep --
                # remove the group, whose sandbox is about to be deleted.
                for task in (*runs, watcher):
                    task.cancel()  # a finished one is left as it is
                await asyncio.gather(*runs, watcher, return_exceptions=True)
                if not args.keep:
                    try:
                        await client.groups.delete(group.group_id)
                    except Exception as error:  # noqa: BLE001 -- never hide what failed above
                        print(
                            f"warning: group {group.group_id} not deleted: {error}", file=sys.stderr
                        )
        expect(
            all(r is not None and r.stop_reason == "end_turn" for r in results),
            "every run finished",
        )
        expect("running" in seen, "the status view saw members running")
        expect(costs.turns >= len(questions), "the group's costs cover every run")
        expect(group_status == "ok", "the group records its outcome")


if __name__ == "__main__":
    asyncio.run(main())
