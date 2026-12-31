"""A typed result: the model must finish by submitting a `Review`.

    uv run python examples/typed_result.py path/to/file.py
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass

from minimal_sdk import AgentDefinition, Options, RunFailed, query_result


@dataclass
class Finding:
    line: int
    problem: str


@dataclass
class Review:
    verdict: str          # "ok" or "changes needed"
    findings: list[Finding]


async def main(path: str) -> None:
    agent = AgentDefinition(prompt="You review one file. Read it, then submit your review.",
                            plugins=["tools-fs"])
    try:
        review = await query_result(f"Review {path}", Review, Options(agent=agent))
    except RunFailed as failure:
        print("could not review:", failure)
        return
    print(review.verdict)
    for finding in review.findings:
        print(f"  line {finding.line}: {finding.problem}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "README.md"))
