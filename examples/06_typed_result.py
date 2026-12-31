"""A typed result: the run ends by submitting a value of your dataclass.

    uv run python examples/06_typed_result.py
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import AgentDefinition, RunFailed, query_result


@dataclass
class Finding:
    line: int
    problem: str


@dataclass
class Review:
    verdict: str  # "ok" or "changes needed"
    findings: list[Finding]


async def main() -> None:
    args = parse_args(__doc__)
    agent = AgentDefinition(
        prompt="You review one Python file. Read it with the read tool, then submit your "
               "review: a verdict and one finding per bug, with its line number.",
        tools=["read"])
    with Sandbox() as project:
        try:
            review = await query_result("Review inventory.py.", Review,
                                        options(args, project, agent=agent))
        except RunFailed as failure:
            expect(False, f"the run produced a review (it reported: {failure})")
            return
        print(f"verdict: {review.verdict}")
        for finding in review.findings:
            print(f"  line {finding.line}: {finding.problem}")
        expect(isinstance(review, Review), "the result is a Review")
        expect(all(isinstance(f, Finding) for f in review.findings), "findings are Findings")
        expect(len(review.findings) >= 1, "it found at least one of the bugs")


if __name__ == "__main__":
    asyncio.run(main())
