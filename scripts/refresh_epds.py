"""Refresh supported EPD sources and build the corpus used by assessments."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = REPO_ROOT / "data" / "epd-index.json"
DEFAULT_SOURCES = ("epd-australasia", "oekobaudat")


def _read_records(path: Path) -> list[dict]:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise TypeError(f"Expected a JSON array of EPD records in {path}")
    return records


def refresh(
    sources: list[str],
    out: Path,
    australasia_limit: int,
    australasia_product_urls: list[str],
    oekobaudat_name: str,
    oekobaudat_limit: int,
    include_fixtures: bool,
) -> int:
    out = out.resolve()
    generated: list[Path] = []

    if "epd-australasia" in sources:
        target = REPO_ROOT / "data" / "epd-australasia.json"
        command = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "fetch_epd_australasia.py"),
            "--out",
            str(target),
            "--limit",
            str(australasia_limit),
        ]
        if australasia_product_urls:
            for url in australasia_product_urls:
                command.extend(["--product-url", url])
        else:
            command.extend(["--search-url", "https://epd-australasia.com/epd-search/"])
        subprocess.run(command, cwd=REPO_ROOT, check=True)
        if not _read_records(target):
            raise ValueError(
                f"EPD Australasia returned no usable records; see its warnings report next to {target}"
            )
        generated.append(target)

    if "oekobaudat" in sources:
        target = REPO_ROOT / "data" / "oekobaudat.json"
        command = [
            sys.executable,
            str(REPO_ROOT / "scripts" / "fetch_oekobaudat.py"),
            "--name",
            oekobaudat_name,
            "--limit",
            str(oekobaudat_limit),
            "--valid-only",
            "--out",
            str(target),
        ]
        subprocess.run(command, cwd=REPO_ROOT, check=True)
        if not _read_records(target):
            raise ValueError(
                f"ÖKOBAUDAT returned no usable records; see its errors report next to {target}"
            )
        generated.append(target)

    if include_fixtures:
        generated.append(REPO_ROOT / "tests" / "fixtures" / "epd_corpus.json")
    if not generated:
        raise ValueError("Select at least one source or --include-fixtures")

    command = [
        sys.executable,
        str(REPO_ROOT / "scripts" / "build_index.py"),
        *(str(path) for path in generated),
        "--out",
        str(out),
    ]
    subprocess.run(command, cwd=REPO_ROOT, check=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch EPD Australasia and/or ÖKOBAUDAT records and build the "
            "local corpus consumed by `carbonmatch.cli analyze`."
        )
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=DEFAULT_SOURCES,
        default=list(DEFAULT_SOURCES),
        help="Live sources to refresh (default: both supported sources).",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_INDEX)
    parser.add_argument(
        "--australasia-limit",
        type=int,
        default=10,
        help="Maximum number of search-page product URLs to crawl.",
    )
    parser.add_argument(
        "--product-url",
        action="append",
        default=[],
        help="Specific EPD Australasia product URL; repeatable.",
    )
    parser.add_argument(
        "--oekobaudat-name",
        default="Transportbeton",
        help="ÖKOBAUDAT process-name search query.",
    )
    parser.add_argument(
        "--oekobaudat-limit",
        type=int,
        default=25,
        help="Maximum number of ÖKOBAUDAT process records to fetch.",
    )
    parser.add_argument(
        "--include-fixtures",
        action="store_true",
        help="Also merge the bundled demo corpus into the live index.",
    )
    args = parser.parse_args()

    if args.australasia_limit < 1 or args.oekobaudat_limit < 1:
        parser.error("source limits must be positive integers")
    try:
        return refresh(
            sources=args.sources,
            out=args.out,
            australasia_limit=args.australasia_limit,
            australasia_product_urls=args.product_url,
            oekobaudat_name=args.oekobaudat_name,
            oekobaudat_limit=args.oekobaudat_limit,
            include_fixtures=args.include_fixtures,
        )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"EPD refresh failed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
