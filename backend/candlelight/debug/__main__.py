"""Debug console (D2): ``uv run python -m candlelight.debug [command args...]``.

With a command, runs it once; without, starts an interactive prompt. Every command lives in
``candlelight.debug.commands``.
"""

from __future__ import annotations

import asyncio
import inspect
import shlex
import sys

from candlelight.data.loader import DataError
from candlelight.debug.commands import DebugCommandError, DebugContext, run_command
from candlelight.runtime import build_runtime


def _run(ctx: DebugContext, *args: str) -> str:
    result = run_command(ctx, *args)
    return asyncio.run(result) if inspect.isawaitable(result) else result


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        rt = build_runtime()
        ctx = DebugContext(rt.data, rt.cost_log, rt.library, rt.harness)
    except DataError as e:
        print("Data is invalid:\n  " + "\n  ".join(e.errors), file=sys.stderr)
        return 1
    if argv:
        try:
            print(_run(ctx, *argv))
            return 0
        except DebugCommandError as e:
            print(e, file=sys.stderr)
            return 1
    print("Candlelight debug console. 'help' lists commands, 'quit' exits.")
    while True:
        try:
            line = input("debug> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line in ("quit", "exit"):
            return 0
        if not line:
            continue
        try:
            print(_run(ctx, *shlex.split(line)))
        except DebugCommandError as e:
            print(e)


if __name__ == "__main__":
    sys.exit(main())
