"""Watch a session and everything it launches; report who waits on a prompt.

    uv run python examples/monitor_unit.py SESSION_ID
"""

from __future__ import annotations

import asyncio
import sys

from minimal_sdk import MinimalClient


async def main(root: str) -> None:
    async with MinimalClient() as client:
        async for status in client.watch_status(root_session_id=root):
            line = ", ".join(f"{m.session_id[:8]}:{m.live_state}" for m in status.members)
            print(line)
            for member in status.waiting():
                print(f"  {member.session_id} waits on a {member.pending_prompt_kind} prompt")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
