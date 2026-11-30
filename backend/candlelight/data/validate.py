"""``python -m candlelight.data.validate``: load all data and mods; exit 1 listing every error."""

from __future__ import annotations

import sys

from candlelight.data.loader import DataError, load_repo_definitions


def main() -> int:
    try:
        defs = load_repo_definitions()
    except DataError as e:
        print("Data is invalid:", file=sys.stderr)
        for line in e.errors:
            print("  " + line, file=sys.stderr)
        return 1
    counts = ", ".join(
        f"{len(getattr(defs, t))} {t}"
        for t in ("tiers", "agents", "dial_presets", "themes", "style_bibles", "scenarios", "sources")
    )
    print(f"Data OK: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
