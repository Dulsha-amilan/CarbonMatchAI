"""Build the local EPD index from one or more JSON corpus files."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from carbonmatch.epd import EPDIndex, EPDRecord


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a local EPD index")
    parser.add_argument(
        "corpora",
        nargs="*",
        type=Path,
        default=[Path("tests/fixtures/epd_corpus.json")],
        help="One or more JSON corpus files to validate and merge",
    )
    parser.add_argument("--out", type=Path, default=Path("data/epd-index.json"))
    args = parser.parse_args()

    by_id: dict[str, EPDRecord] = {}
    for corpus_path in args.corpora:
        raw = json.loads(corpus_path.read_text(encoding="utf-8"))
        for item in raw:
            rec = EPDRecord.model_validate(item)
            by_id[rec.epd_id] = rec

    merged = list(by_id.values())
    EPDIndex(merged)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps([r.model_dump() for r in merged], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Built index with {len(merged)} unique records at {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
