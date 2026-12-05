"""Build the local EPD index from a JSON corpus."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from carbonmatch.epd import EPDIndex, EPDRecord


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a local EPD index")
    parser.add_argument("corpus", nargs="?", type=Path, default=Path("tests/fixtures/epd_corpus.json"))
    parser.add_argument("--out", type=Path, default=Path("data/epd-index.json"))
    args = parser.parse_args()

    raw = json.loads(args.corpus.read_text(encoding="utf-8"))
    records = [EPDRecord.model_validate(item) for item in raw]
    EPDIndex(records)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
