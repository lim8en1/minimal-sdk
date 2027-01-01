"""Strict JSON in, strict JSON out: a node with both contracts.

The agent is a node. Its input is a JSON document matching SupportTicket --
the server checks it before the model runs, so a bad ticket costs nothing --
and it must finish with a Triage. The Triage schema is strict (closed, every
key required), so the provider enforces it while decoding: no missing keys,
no stray ones, only the listed categories and priorities.

uv run python examples/11_json_in_json_out.py
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass
from typing import Literal

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import (
    AgentDefinition,
    InputRejected,
    output_schema_for,
    query_result,
    strict_compatible,
)


@dataclass
class SupportTicket:
    customer: str
    plan: Literal["free", "pro", "enterprise"]
    subject: str
    message: str


@dataclass
class Triage:
    category: Literal["billing", "bug", "how-to", "account"]
    priority: Literal["low", "normal", "urgent"]
    summary: str
    needs_human: bool


TRIAGE = AgentDefinition(
    prompt=(
        "You triage support tickets. The user message is one ticket as JSON.\n"
        "- category: billing (charges, invoices, refunds), bug (something broken), "
        "how-to (a question about using the product), account (login, users, settings).\n"
        "- priority: urgent when the customer cannot work at all; low for questions; "
        "normal otherwise.\n"
        "- needs_human: true for every enterprise customer and every billing dispute, "
        "else false.\n"
        "- summary: one short sentence.\n"
        "Submit the triage with submit_result."
    ),
    result_description="The ticket's triage, by the rules in your instructions.",
    extra={"steps": 6},
)

TICKETS = [
    SupportTicket(
        customer="Northwind Logistics",
        plan="enterprise",
        subject="Nothing loads since this morning",
        message="Since 08:00 every page shows a 500 error. Our whole warehouse team "
        "is blocked and cannot ship anything.",
    ),
    SupportTicket(
        customer="Sam",
        plan="free",
        subject="Export?",
        message="Hi! Is there a way to export my reports as CSV? Thanks.",
    ),
]


async def main() -> None:
    args = parse_args(__doc__)
    expect(strict_compatible(output_schema_for(Triage)), "the Triage contract is strict")
    with Sandbox() as project:
        run = options(args, project, agent=TRIAGE)

        # A ticket that breaks the input contract never reaches the model.
        bad = {"customer": "X", "plan": "gold", "subject": "hi", "message": "hello"}
        try:
            await query_result(bad, Triage, run, input_type=SupportTicket)
            expect(False, "a bad ticket is rejected")
        except InputRejected as rejected:
            print(f"rejected before the model ran:\n  {rejected}")
            expect("plan" in str(rejected), "the rejection names the field")

        results = []
        for ticket in TICKETS:
            print(f"\nin:  {json.dumps(asdict(ticket))}")
            triage = await query_result(ticket, Triage, run, input_type=SupportTicket)
            print(f"out: {json.dumps(asdict(triage))}")
            results.append(triage)

    outage, question = results
    expect(isinstance(outage, Triage), "the result is a Triage")
    expect(outage.category == "bug" and outage.priority == "urgent", "the outage is an urgent bug")
    expect(outage.needs_human, "an enterprise ticket goes to a human")
    expect(question.category == "how-to", "the export question is a how-to")
    expect(not question.needs_human, "a free user's how-to needs no human")


if __name__ == "__main__":
    asyncio.run(main())
