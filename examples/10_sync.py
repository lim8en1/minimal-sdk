"""The blocking API, for scripts and notebooks: no asyncio in sight.

uv run python examples/10_sync.py
"""

from __future__ import annotations

from _common import Sandbox, expect, options, parse_args

from minimal_sdk import AssistantMessage, SyncClient, query_sync


def main() -> None:
    args = parse_args(__doc__)
    with Sandbox() as project:
        run = options(args, project)
        one_shot = "".join(
            m.text
            for m in query_sync("Say hello in French, one word.", run)
            if isinstance(m, AssistantMessage)
        )
        print("one-shot:", one_shot)

        def text(messages) -> str:
            return "".join(m.text for m in messages if isinstance(m, AssistantMessage))

        with SyncClient(run) as client, client.create_session() as session:
            first = text(session.run("Pick a number between 1 and 9; say only it."))
            second = text(session.run("Double the number you picked; only the result."))
            print(f"picked {first.strip()!r}, doubled {second.strip()!r}")
        expect("bonjour" in one_shot.lower() or "salut" in one_shot.lower(), "query_sync answered")
        digits = "".join(c for c in first if c.isdigit())
        expect(bool(digits) and str(int(digits) * 2) in second, "the session kept its context")


if __name__ == "__main__":
    main()
