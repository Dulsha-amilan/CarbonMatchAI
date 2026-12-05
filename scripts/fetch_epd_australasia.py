"""Fetch EPD Australasia data into the ignored data directory."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch EPD Australasia records")
    parser.add_argument("--out", type=Path, default=Path("data/epd-australasia.json"))
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    parser.exit(2, "Not implemented: configure the EPD Australasia source API before fetching.\n")


if __name__ == "__main__":
    raise SystemExit(main())
