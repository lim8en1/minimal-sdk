"""Run every example against a real server and report which passed.

    uv run python examples/run_all.py                       # all, default models
    uv run python examples/run_all.py 03 07                 # some
    uv run python examples/run_all.py --model P/M           # one model for all
    uv run python examples/run_all.py --keep                # keep their sessions

Single-agent examples default to a small fast model; the concurrent ones
(07 subagents, 08 fan-out) to one that handles parallel requests -- see
_common.py. Each example checks its own outcome and exits non-zero on failure.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
TIMEOUT = 600


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("only", nargs="*", help="example number prefixes, e.g. 03 07")
    parser.add_argument("--model", help="override every example's model")
    parser.add_argument("--server")
    parser.add_argument("--keep", action="store_true", help="keep the examples' sessions")
    args = parser.parse_args()
    available = sorted(HERE.glob("[0-9][0-9]_*.py"))
    unknown = [n for n in args.only if n not in {p.name[:2] for p in available}]
    if unknown:
        print(f"no example numbered {', '.join(unknown)} "
              f"(have {', '.join(p.name[:2] for p in available)})", file=sys.stderr)
        return 2
    examples = [p for p in available if not args.only or p.name[:2] in args.only]
    passed, failed = [], []
    for example in examples:
        cmd = [sys.executable, str(example)]
        if args.model:
            cmd += ["--model", args.model]
        if args.server:
            cmd += ["--server", args.server]
        if args.keep:
            cmd.append("--keep")
        print(f"=== {example.name}", flush=True)
        start = time.monotonic()
        try:
            run = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
            ok, output = run.returncode == 0, run.stdout + run.stderr
        except subprocess.TimeoutExpired as timeout:
            ok, output = False, f"timed out after {TIMEOUT}s\n{timeout.stdout or ''}"
        checks = [line for line in output.splitlines() if line.startswith(("ok:", "FAILED:"))]
        print("\n".join(f"    {line}" for line in checks) or output[-2000:])
        print(f"    {'PASS' if ok else 'FAIL'} in {time.monotonic() - start:.0f}s", flush=True)
        (passed if ok else failed).append(example.name)
    print(f"\n{len(passed)} passed, {len(failed)} failed" + (f": {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
