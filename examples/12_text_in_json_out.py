"""Free text in, strict JSON out: action items from meeting notes.

The prompt is plain text; only the result has a contract. Actions is strict,
so the provider enforces its shape while decoding (`due` is a string or
null, never missing). The checks after it are deterministic: every owner and
every due date must appear in the notes, so a value the model made up fails.
A text that holds no meeting should end in report_failure (RunFailed), not
in invented items.

uv run python examples/12_text_in_json_out.py
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import AgentDefinition, RunFailed, output_schema_for, query_result
from minimal_sdk import strict_compatible as strict


@dataclass
class ActionItem:
    owner: str
    task: str
    due: str | None  # as the notes say it ("Friday"), or null


@dataclass
class Actions:
    items: list[ActionItem]
    decisions: list[str]


NOTES = """\
Weekly sync, platform team.
We agreed to move the deploy window to Tuesdays.
Priya will write the migration guide for the new config format by Friday.
Tom is going to rotate the staging certificates.
Ana takes the flaky upload test and reports back next Monday.
Lunch was good.
"""

NOT_A_MEETING = "Preheat the oven to 200C. Mix flour, butter and sugar, then bake 25 minutes."

EXTRACT = AgentDefinition(
    prompt=(
        "You extract action items from meeting notes, given as plain text. One item per "
        "task someone took on: the owner's name as written, the task in a few words, and "
        "the due date exactly as the notes say it, or null when none is given. decisions: "
        "what the meeting agreed on, one short line each. Use only what the text says. "
        "If the text is not meeting notes at all, call report_failure with the reason "
        "instead of submitting."
    ),
    extra={"steps": 6},
)


async def main() -> None:
    args = parse_args(__doc__)
    expect(strict(output_schema_for(Actions)), "the Actions contract is strict")
    with Sandbox() as project:
        run = options(args, project, agent=EXTRACT)
        actions = await query_result(NOTES, Actions, run)
        print(json.dumps(asdict(actions), indent=2))

        try:
            other = await query_result(NOT_A_MEETING, Actions, run)
            print(f"\na recipe gave: {json.dumps(asdict(other))}")
            honest = not other.items
        except RunFailed as failure:
            print(f"\na recipe: report_failure -- {failure}")
            honest = True

    owners = {item.owner for item in actions.items}
    expect(owners == {"Priya", "Tom", "Ana"}, f"three owners, as in the notes (got {owners})")
    expect(all(item.owner in NOTES for item in actions.items), "every owner is in the notes")
    dues = {item.owner: item.due for item in actions.items}
    expect(dues.get("Priya") is not None and "Friday" in dues["Priya"], "Priya's is due Friday")
    expect(dues.get("Tom") is None, "Tom's has no due date, and none was invented")
    expect(
        all(d is None or d.lower() in NOTES.lower() for d in dues.values()),
        "every due date is in the notes",
    )
    expect(any("tuesday" in d.lower() for d in actions.decisions), "the deploy-window decision")
    expect(honest, "a recipe yields no action items (or a reported failure)")


if __name__ == "__main__":
    asyncio.run(main())
