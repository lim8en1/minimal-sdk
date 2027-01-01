"""Nodes chained by JSON contracts, with deterministic code between them.

    Email --extract--> OrderDraft --match--> Matched
          (node 1)        (node 2; its input is node 1's output)
    Matched --checks--> (Python: the match changed nothing it was given)
            --price---> Quote (Python: SKUs priced from the catalog -- no model
                               does arithmetic)
    Quote --reply--> Reply (node 3)  --checks--> (the total and what is
                                                  unavailable are in it)

Every node has an input contract (the server refuses a value that breaks it)
and a strict output contract (the provider enforces it while decoding). The
SKU field is an enum of the catalog's SKUs, so node 2 can't return one that
doesn't exist. What a schema can't express -- quantities carried over
unchanged, arithmetic, the reply naming the right total -- is checked in
code between the steps. A failed check retries that step once.

uv run python examples/13_node_pipeline.py
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import AgentDefinition, Options, query_result

# --- the contracts ---------------------------------------------------------------


@dataclass
class Email:
    sender: str
    body: str


@dataclass
class DraftLine:
    product: str  # as the customer wrote it
    qty: int


@dataclass
class OrderDraft:
    customer: str
    lines: list[DraftLine]


Sku = Literal["BOLT-M6", "NUT-M6", "WASHER-M6", "BRACKET-L", "UNKNOWN"]


@dataclass
class MatchedLine:
    product: str
    qty: int
    sku: Sku


@dataclass
class Matched:
    lines: list[MatchedLine]


@dataclass
class QuoteLine:
    sku: str
    name: str
    qty: int
    unit_price: str
    line_total: str


@dataclass
class Quote:
    customer: str
    lines: list[QuoteLine]
    total: str  # "43.60", in EUR
    unavailable: list[str]


@dataclass
class Reply:
    subject: str
    body: str


# --- the nodes -------------------------------------------------------------------

CATALOG = {  # sku: (name, unit price in EUR cents)
    "BOLT-M6": ("M6 bolt", 12),
    "NUT-M6": ("M6 nut", 5),
    "WASHER-M6": ("M6 washer", 3),
    "BRACKET-L": ("L-shaped bracket", 240),
}

EXTRACT = AgentDefinition(
    prompt=(
        "You read a customer's order email, given as JSON, and submit the order: the "
        "customer (their company if they give one, else their name) and one line per "
        "product they want, with the product as they wrote it and the quantity as a "
        "number (work out phrases like 'the same number'). Leave nothing out, add "
        "nothing."
    ),
    extra={"steps": 6},
)

MATCH = AgentDefinition(
    prompt=(
        "You match an order's lines, given as JSON, to catalog SKUs. The catalog:\n"
        + "\n".join(f"- {sku}: {name}" for sku, (name, _) in CATALOG.items())
        + "\nKeep every line, in order, with its product and qty unchanged; set sku to "
        "the matching SKU, or UNKNOWN when the catalog has no such product."
    ),
    extra={"steps": 6},
)

REPLY = AgentDefinition(
    prompt=(
        "You write the reply to a customer's order, from the quote given as JSON. Thank "
        "them, list each line with its quantity and line total, state the total exactly "
        "as given (EUR), and say plainly which requested products we do not carry. "
        "Short and friendly; plain text."
    ),
    extra={"steps": 6},
)


async def node(
    name: str, agent: AgentDefinition, value: Any, in_type: Any, out_type: Any, run: Options
) -> Any:
    """One node run: a value in, a value of out_type out (both contracts checked)."""
    print(f"\n[{name}] in:  {json.dumps(asdict(value))}")
    out = await query_result(value, out_type, replace(run, agent=agent), input_type=in_type)
    print(f"[{name}] out: {json.dumps(asdict(out))}")
    return out


# --- the code between them ---------------------------------------------------------


def match_problems(draft: OrderDraft, matched: Matched) -> list[str]:
    """What node 2 changed that it was told to keep."""
    problems = []
    given = Counter((line.product, line.qty) for line in draft.lines)
    got = Counter((line.product, line.qty) for line in matched.lines)
    if given != got:
        problems.append(f"lines changed: given {sorted(given)}, got {sorted(got)}")
    known = [line.sku for line in matched.lines if line.sku != "UNKNOWN"]
    if len(known) != len(set(known)):
        problems.append(f"a SKU matched twice: {known}")
    return problems


def price(customer: str, matched: Matched) -> Quote:
    """The quote, in whole cents: the arithmetic is code's, not a model's."""
    lines, total = [], 0
    for line in matched.lines:
        if line.sku == "UNKNOWN":
            continue
        name, cents = CATALOG[line.sku]
        lines.append(QuoteLine(line.sku, name, line.qty, _eur(cents), _eur(cents * line.qty)))
        total += cents * line.qty
    unavailable = [line.product for line in matched.lines if line.sku == "UNKNOWN"]
    return Quote(customer, lines, _eur(total), unavailable)


def _eur(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def reply_problems(quote: Quote, reply: Reply) -> list[str]:
    problems = []
    if quote.total not in reply.body:
        problems.append(f"the total {quote.total} is not in the reply")
    for product in quote.unavailable:
        word = product.split()[-1].rstrip("s").lower()  # "10 hinges" -> "hinge"
        if word not in reply.body.lower():
            problems.append(f"the reply doesn't say we lack {product!r}")
    return problems


async def checked(step: Any, problems: Any, what: str) -> Any:
    """Run a step; when its output fails the checks, run it once more."""
    for attempt in (1, 2):
        out = await step()
        found = problems(out)
        if not found:
            print(f"ok: {what}")
            return out
        print(f"check failed (attempt {attempt}): {found}")
    expect(False, what)


# --- the pipeline ----------------------------------------------------------------

EMAIL = Email(
    sender="dana@kowalski-fab.example",
    body=(
        "Hi, please send us 200 M6 bolts and the same number of M6 nuts, plus 4 L-shaped "
        "brackets. Also 10 hinges if you have them. Thanks, Dana -- Kowalski Fabrication"
    ),
)


async def main() -> None:
    args = parse_args(__doc__)
    with Sandbox() as project:
        run = options(args, project)

        draft = await node("extract", EXTRACT, EMAIL, Email, OrderDraft, run)
        expect(
            {line.qty for line in draft.lines} >= {200, 4, 10},
            "the draft has the quantities (200, 200, 4, 10)",
        )

        # Node 1's output is node 2's input, as is.
        matched = await checked(
            lambda: node("match", MATCH, draft, OrderDraft, Matched, run),
            lambda m: match_problems(draft, m),
            "the match kept every line and quantity",
        )

        quote = price(draft.customer, matched)
        print(f"\n[price] {json.dumps(asdict(quote))}")
        expect(quote.total == "43.60", "200 bolts, 200 nuts, 4 brackets: EUR 43.60")
        expect(len(quote.unavailable) == 1, "one product we don't carry (the hinges)")

        reply = await checked(
            lambda: node("reply", REPLY, quote, Quote, Reply, run),
            lambda r: reply_problems(quote, r),
            "the reply states the total and what we don't carry",
        )
        print(f"\nSubject: {reply.subject}\n\n{reply.body}")


if __name__ == "__main__":
    asyncio.run(main())
