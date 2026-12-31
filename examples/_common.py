"""Shared plumbing for the examples: arguments, a sandbox project, printing.

Every example takes:

  --model PROVIDER/MODEL   the model to run (each example has a sensible default)
  --server TARGET          a server socket/address (default: the local one, started if needed)
  --keep                   keep the sessions (retention "keep"; default "scratch" -- purged at end)

and runs in a throwaway sandbox project (a temp dir with a few files), so
nothing an agent does touches your own work. Each example checks its own
outcome and exits non-zero when that check fails, which is what
examples/run_all.py relies on.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from minimal_sdk import AssistantMessage, Options, ResultMessage, ToolExecution

SINGLE_AGENT_MODEL = "mistral-nemo-chonk-nano@high"
CONCURRENT_MODEL = "deepseek-v4.1-flash-1214@high"

SANDBOX_FILES = {
    "README.md": "# Inventory service\n\nTracks parts in the warehouse. See inventory.py.\n",
    "inventory.py": (
        "STOCK = {'bolt': 120, 'nut': 300, 'washer': 0}\n\n\n"
        "def restock(part, amount):\n"
        "    # TODO: reject negative amounts\n"
        "    STOCK[part] = STOCK.get(part, 0) + amount\n\n\n"
        "def take(part, amount):\n"
        "    STOCK[part] -= amount  # TODO: may go negative\n"
        "    return STOCK[part]\n"
    ),
    "notes.txt": "Deploy window: Thursdays 14:00-16:00 UTC.\nOwner: platform team.\n",
}


def parse_args(description: str, default_model: str = SINGLE_AGENT_MODEL,
               extra: Callable[[argparse.ArgumentParser], None] | None = None
               ) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--model", default=default_model)
    parser.add_argument("--server", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the sessions afterwards")
    if extra is not None:
        extra(parser)
    return parser.parse_args()


class Sandbox:
    """A temp project directory with SANDBOX_FILES, removed on exit."""

    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix="minimal-sdk-example-")).resolve()
        for name, text in SANDBOX_FILES.items():
            (self.path / name).write_text(text)
        return self.path

    def __exit__(self, *exc: object) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def options(args: argparse.Namespace, cwd: Path, **overrides: Any) -> Options:
    """Options for an example run: its model, the sandbox, scratch (or keep) retention."""
    base: dict[str, Any] = dict(model=args.model, server=args.server, cwd=cwd,
                                retention="keep" if args.keep else "scratch")
    base.update(overrides)
    return Options(**base)


def show(message: Any, *, indent: str = "") -> None:
    """Print the interesting parts of a stream, compactly."""
    if isinstance(message, AssistantMessage) and message.text.strip():
        who = "" if not indent else f"[{message.session_id[:8]}] "
        print(f"{indent}{who}assistant: {message.text.strip()}")
    elif isinstance(message, ToolExecution) and message.started:
        print(f"{indent}  -> {message.tool_name} {message.summary or message.input or ''}".rstrip())
    elif isinstance(message, ToolExecution) and message.is_error:
        print(f"{indent}  <- {message.tool_name} failed")
    elif isinstance(message, ResultMessage):
        stop = f", stopped by {message.stop}" if message.stop else ""
        errors = f", errors: {message.errors}" if message.errors else ""
        print(f"{indent}[{message.stop_reason}; {message.usage.input_tokens} in / "
              f"{message.usage.output_tokens} out{stop}{errors}]")


def expect(condition: bool, what: str) -> None:
    """An example's own check: say what failed and exit non-zero."""
    if condition:
        print(f"ok: {what}")
        return
    print(f"FAILED: {what}", file=sys.stderr)
    raise SystemExit(1)
