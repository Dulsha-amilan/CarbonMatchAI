"""Loaders for EPD corpus and NABERS national factors."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx

from carbonmatch.config import cfg
from scripts.fetch_epd_australasia import (
    extract_downloads_from_product_html,
    extract_product_links_from_search_html,
    extract_product_name_from_html,
    parse_epd_pdf,
)
from scripts.fetch_oekobaudat import (
    fetch_detail,
    fetch_processes,
    parse_oekobaudat_record,
)

from .schema import EPDRecord, NABERSFactor
from .sources import EPDSource, get_enabled_sources


class LiveEPDFetchError(RuntimeError):
    """Raised when no enabled live EPD source returns usable records."""


AUSTRALASIA_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def resolve_epd_corpus_path(path: Path | None = None) -> Path:
    """Prefer a refreshed local corpus, falling back to bundled demo data."""
    if path is not None:
        return path
    if cfg.epd_index_path.is_file():
        return cfg.epd_index_path
    return cfg.fixtures_dir / "epd_corpus.json"


def load_epd_corpus(path: Path | None = None) -> list[EPDRecord]:
    target = resolve_epd_corpus_path(path)
    raw = json.loads(target.read_text(encoding="utf-8"))
    return [EPDRecord.model_validate(item) for item in raw]


def _fetch_live_oekobaudat(
    source: EPDSource,
    name: str,
    limit: int,
    progress_callback: Callable[[int, str], None] | None = None,
) -> tuple[list[EPDRecord], str | None]:
    records: list[EPDRecord] = []
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            if progress_callback:
                progress_callback(20, f"{source.name}: requesting process list...")
            summaries = fetch_processes(client, name=name, limit=limit)
            if progress_callback:
                progress_callback(
                    35,
                    f"{source.name}: found {len(summaries)} process records",
                )
            total = max(1, len(summaries))
            for index, summary in enumerate(summaries, start=1):
                process_uuid = str(summary.get("uuid") or "")
                if not process_uuid:
                    continue
                try:
                    if progress_callback:
                        pct = 35 + int(index * 55 / total)
                        progress_callback(
                            pct,
                            f"{source.name}: loading process {index}/{len(summaries)}",
                        )
                    detail = fetch_detail(
                        client,
                        process_uuid,
                        cache_dir=None,
                        delay_s=0.0,
                    )
                    record = parse_oekobaudat_record(
                        summary,
                        detail,
                        target_module="A1-A3",
                    )
                    if record is not None:
                        records.append(record)
                        if progress_callback:
                            progress_callback(
                                pct,
                                f"{source.name}: parsed {len(records)} usable record(s)",
                            )
                except (httpx.HTTPError, ValueError, KeyError, OSError):
                    continue
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return records, f"{source.name}: {exc}"

    if not records:
        return records, f"{source.name}: no usable records"
    return records, None


def _fetch_live_australasia(
    source: EPDSource,
    limit: int,
    progress_callback: Callable[[int, str], None] | None = None,
) -> tuple[list[EPDRecord], str | None]:
    records: list[EPDRecord] = []
    search_url = f"{source.base_url.rstrip('/')}/epd-search/"
    try:
        with tempfile.TemporaryDirectory(prefix="carbonmatch-australasia-") as directory:
            pdf_dir = Path(directory)
            with httpx.Client(
                timeout=30.0,
                follow_redirects=True,
                headers=AUSTRALASIA_HEADERS,
            ) as client:
                if progress_callback:
                    progress_callback(20, f"{source.name}: requesting search page...")
                response = client.get(search_url)
                response.raise_for_status()
                product_urls = extract_product_links_from_search_html(
                    response.text,
                    base_url=search_url,
                )[:limit]
                if progress_callback:
                    progress_callback(
                        30,
                        f"{source.name}: discovered {len(product_urls)} EPD pages",
                    )

                for index, url in enumerate(product_urls):
                    try:
                        if progress_callback:
                            pct = 30 + int((index + 1) * 45 / max(1, len(product_urls)))
                            progress_callback(
                                pct,
                                f"{source.name}: loading EPD page {index + 1}/{len(product_urls)}",
                            )
                        product_response = client.get(url)
                        product_response.raise_for_status()
                        product_name = extract_product_name_from_html(
                            product_response.text
                        )
                        downloads = extract_downloads_from_product_html(
                            product_response.text,
                            base_url=url,
                        )
                        if progress_callback:
                            progress_callback(
                                pct,
                                f"{source.name}: found {len(downloads)} PDF(s) on page {index + 1}",
                            )
                        for download_index, item in enumerate(downloads):
                            try:
                                if progress_callback:
                                    progress_callback(
                                        min(78, pct + 1),
                                        f"{source.name}: downloading PDF "
                                        f"{download_index + 1}/{len(downloads)}",
                                    )
                                pdf_response = client.get(item["url"])
                                pdf_response.raise_for_status()
                                filename = re.sub(
                                    r"[^A-Za-z0-9._-]+",
                                    "_",
                                    item["epd_id"] or f"{index}-{download_index}",
                                )
                                pdf_path = pdf_dir / f"{filename}.pdf"
                                pdf_path.write_bytes(pdf_response.content)
                                if progress_callback:
                                    progress_callback(
                                        min(82, pct + 2),
                                        f"{source.name}: parsing PDF "
                                        f"{download_index + 1}/{len(downloads)}",
                                    )
                                record, _ = parse_epd_pdf(
                                    pdf_path,
                                    epd_id_hint=item["epd_id"],
                                    product_name_hint=product_name,
                                )
                                if record is not None:
                                    records.append(record)
                                    if progress_callback:
                                        progress_callback(
                                            min(85, pct + 3),
                                            f"{source.name}: parsed {len(records)} usable record(s)",
                                        )
                            except (httpx.HTTPError, OSError, ValueError, RuntimeError):
                                continue
                    except (httpx.HTTPError, OSError, ValueError):
                        continue
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return records, f"{source.name}: {exc}"

    if not records:
        return records, f"{source.name}: no usable records"
    return records, None


def fetch_live_epd_corpus(
    *,
    sources: Iterable[EPDSource] | None = None,
    name: str = "Transportbeton",
    limit: int = 25,
    australasia_limit: int = 10,
    progress_callback: Callable[[int, str], None] | None = None,
) -> list[EPDRecord]:
    """Fetch live records from the enabled sources in sources.py."""
    enabled_sources = (
        get_enabled_sources()
        if sources is None
        else get_enabled_sources(tuple(sources))
    )
    records: list[EPDRecord] = []
    source_errors: list[str] = []

    total_sources = max(1, len(enabled_sources))
    for source_index, source in enumerate(enabled_sources, start=1):
        source_start = 15 + int((source_index - 1) * 75 / total_sources)
        source_end = 15 + int(source_index * 75 / total_sources)

        def report_source_progress(
            pct: int,
            text: str,
            *,
            start: int = source_start,
            end: int = source_end,
        ) -> None:
            if progress_callback is not None:
                progress_callback(
                    min(end, start + int(pct * 0.75)),
                    text,
                )

        if progress_callback is not None:
            progress_callback(
                source_start,
                f"Connecting to {source.name}...",
            )
        if source.name == "oekobaudat":
            source_records, error = _fetch_live_oekobaudat(
                source,
                name,
                limit,
                report_source_progress,
            )
        elif source.name == "epd-australasia":
            source_records, error = _fetch_live_australasia(
                source,
                australasia_limit,
                report_source_progress,
            )
        else:
            continue

        records.extend(source_records)
        if error:
            source_errors.append(error)
        if progress_callback is not None:
            progress_callback(
                15 + int(source_index * 75 / total_sources),
                f"{source.name}: loaded {len(source_records)} records",
            )

    if not records:
        detail = "; ".join(source_errors) or "no enabled live EPD sources"
        raise LiveEPDFetchError(
            f"Unable to retrieve usable live EPD data: {detail}"
        )

    by_id: dict[str, EPDRecord] = {}
    for record in records:
        by_id[record.epd_id] = record
    return list(by_id.values())


def load_nabers_factors(path: Path | None = None) -> dict[str, NABERSFactor]:
    target = path or (cfg.fixtures_dir / "nabers_factors.json")
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {
        k: NABERSFactor(material_class=k, **v) for k, v in raw.items()
    }
