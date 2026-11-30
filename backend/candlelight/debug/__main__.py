"""Debug console (D2): ``uv run python -m candlelight.debug [command args...]``.

With a command, runs it once; without, starts an interactive prompt. Every command lives in
``candlelight.debug.commands``.
"""

from __future__ import annotations

import shlex
import sys

from candlelight import paths
from candlelight.data.loader import DataError, repo_store
from candlelight.debug.commands import DebugCommandError, DebugContext, run_command
from candlelight.store.cost_log import CostLog


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        ctx = DebugContext(repo_store(), CostLog(paths.var_dir() / "candlelight.db"), paths.library_dir())
    except DataError as e:
        print("Data is invalid:\n  " + "\n  ".join(e.errors), file=sys.stderr)
        return 1
    if argv:
        try:
            print(run_command(ctx, *argv))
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
            print(run_command(ctx, *shlex.split(line)))
        except DebugCommandError as e:
            print(e)


if __name__ == "__main__":
    sys.exit(main())
