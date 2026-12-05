"""Fetch EC3 data into the ignored data directory."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch EC3 records")
    parser.add_argument("--out", type=Path, default=Path("data/ec3.json"))
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    parser.exit(2, "Not implemented: configure EC3 credentials and API parameters before fetching.\n")


if __name__ == "__main__":
    raise SystemExit(main())
