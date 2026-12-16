"""Fetch and parse EPD Australasia records from search pages, product pages, or local PDFs."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import httpx
from bs4 import BeautifulSoup

from carbonmatch.epd.normalize import (
    classify_material,
    expand_modules,
    normalize_unit,
    normalize_valid_until,
)
from carbonmatch.epd.schema import EPDRecord

DEFAULT_SEARCH_URL = "https://epd-australasia.com/epd-search/"
_REG_NO_RE = re.compile(r"\b(EPD-[A-Z]{2,5}-\d{5,9}(?::\d{3})?)\b", re.IGNORECASE)
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def extract_product_links_from_search_html(html: str, base_url: str = DEFAULT_SEARCH_URL) -> list[str]:
    """Extract unique /epd/<slug>/ product page URLs from the EPD Australasia search HTML."""
    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    urls: list[str] = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        abs_url = urljoin(base_url, href)
        if re.search(r"epd-australasia\.com/epd/[a-z0-9-]+/?$", abs_url, re.IGNORECASE):
            normalized = abs_url if abs_url.endswith("/") else f"{abs_url}/"
            if normalized not in seen:
                seen.add(normalized)
                urls.append(normalized)
    return urls


def extract_downloads_from_product_html(html: str, base_url: str) -> list[dict[str, str]]:
    """Extract registration numbers and PDF download links from an EPD product page."""
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        label = " ".join(a.get_text(" ", strip=True).split())
        abs_url = urljoin(base_url, href)
        match = _REG_NO_RE.search(label) or _REG_NO_RE.search(href)
        is_pdf = ".pdf" in href.lower() or "download" in href.lower() or bool(match)
        if not is_pdf:
            continue
        if abs_url in seen_urls:
            continue
        seen_urls.add(abs_url)
        results.append(
            {
                "epd_id": match.group(1).upper() if match else "",
                "label": label,
                "url": abs_url,
            }
        )
    return results


def extract_product_name_from_html(html: str) -> str:
    """Extract the product heading without mistaking a registration link for its name."""
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    return " ".join(heading.get_text(" ", strip=True).split()) if heading else ""


def parse_epd_pdf(pdf_path: Path, epd_id_hint: str = "", product_name_hint: str = "") -> tuple[EPDRecord | None, list[str]]:
    """Parse an EPD Australasia PDF into an EPDRecord using pdfplumber.

    Returns (record_or_none, warnings).
    """
    import pdfplumber

    warnings: list[str] = []
    text_parts: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            if page_text:
                text_parts.append(page_text)
    full_text = "\n".join(text_parts)

    if not full_text.strip():
        return None, [f"{pdf_path.name}: no extractable text found"]

    # Registration number
    m_id = _REG_NO_RE.search(full_text)
    epd_id = (m_id.group(1).upper() if m_id else epd_id_hint or pdf_path.stem).strip()

    # Valid until
    m_valid = re.search(
        r"valid\s+until[:\s]+(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{4})",
        full_text,
        re.IGNORECASE,
    )
    if m_valid:
        valid_until = normalize_valid_until(m_valid.group(1))
    else:
        warnings.append(f"{epd_id}: valid_until not found in PDF text")

    # PCR
    m_pcr = re.search(r"(PCR\s*\d{4}:\d+[^\n]{0,60}|EN\s*15804\+A2[^\n]{0,60})", full_text, re.IGNORECASE)
    pcr = m_pcr.group(1).strip() if m_pcr else ""
    if not m_pcr:
        warnings.append(f"{epd_id}: PCR not found in PDF text")

    # Declared unit
    m_unit = re.search(
        r"declared\s+unit[:\s]+(?:1(?:\.0+)?\s*)?(m³|m3|m²|m2|kg|tonnes?|t|each|m)\b",
        full_text,
        re.IGNORECASE,
    )
    declared_unit = normalize_unit(m_unit.group(1)) if m_unit else ""
    if not m_unit:
        warnings.append(f"{epd_id}: declared_unit not explicitly matched")

    if not (m_valid and m_pcr and m_unit):
        return None, warnings

    # GWP values (look for GWP-total / GWP-fossil / GWP-biogenic / GWP-luluc lines)
    def _find_gwp(pattern: str) -> float | None:
        m = re.search(pattern, full_text, re.IGNORECASE)
        if not m:
            return None
        raw_num = m.group(1).replace(",", "").replace("−", "-")
        try:
            return float(raw_num)
        except ValueError:
            return None

    num_pat = r"(-?\d+(?:[.,]\d+)?)"
    gwp_total = _find_gwp(rf"GWP[\s\-]*total[^\n\d\-]{{0,40}}{num_pat}")
    gwp_fossil = _find_gwp(rf"GWP[\s\-]*fossil[^\n\d\-]{{0,40}}{num_pat}")
    gwp_biogenic = _find_gwp(rf"GWP[\s\-]*biogenic[^\n\d\-]{{0,40}}{num_pat}")
    gwp_luluc = _find_gwp(rf"GWP[\s\-]*luluc[^\n\d\-]{{0,40}}{num_pat}")

    if gwp_total is None:
        warnings.append(f"{epd_id}: GWP-total not confidently extracted from PDF")
        return None, warnings

    # Product name fallback
    name = product_name_hint.strip()
    if not name:
        first_lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()][:5]
        name = " - ".join(first_lines[:2]) if first_lines else epd_id

    # Density fallback
    m_density = re.search(r"density[^\d]{0,20}(\d{2,5}(?:\.\d+)?)\s*kg\s*/\s*m", full_text, re.IGNORECASE)
    density = float(m_density.group(1)) if m_density else None

    modules = expand_modules(["A1-A3"])
    record = EPDRecord(
        epd_id=epd_id,
        name=name,
        material_class=classify_material(name),
        tier_type="product_specific",
        pcr=pcr,
        declared_unit=declared_unit,
        density_kg_m3=density,
        thickness_m=None,
        modules=modules,
        gwp_total=round(gwp_total, 4),
        gwp_fossil=round(gwp_fossil, 4) if gwp_fossil is not None else None,
        gwp_biogenic=round(gwp_biogenic, 4) if gwp_biogenic is not None else None,
        gwp_luluc=round(gwp_luluc, 4) if gwp_luluc is not None else None,
        valid_until=valid_until,
        country="AU",
        source="EPD Australasia",
    )
    return record, warnings


def _download_pdf(client: httpx.Client, url: str, dest_dir: Path, fallback_name: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", fallback_name) or "epd"
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"
    dest = dest_dir / safe_name
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    resp = client.get(url)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and parse EPD Australasia records")
    parser.add_argument("--search-url", default=None, help="EPD Australasia search page URL to crawl")
    parser.add_argument("--product-url", action="append", default=[], help="Specific EPD product page URL (repeatable)")
    parser.add_argument("--from-pdf", action="append", default=[], type=Path, help="Parse a local EPD PDF (repeatable)")
    parser.add_argument("--from-dir", type=Path, default=None, help="Parse all PDFs in a local directory")
    parser.add_argument("--limit", type=int, default=10, help="Max product pages to crawl from --search-url")
    parser.add_argument("--pdf-dir", type=Path, default=Path("data/raw/epd-australasia/pdfs"))
    parser.add_argument("--out", type=Path, default=Path("data/epd-australasia.json"))
    args = parser.parse_args()

    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[dict[str, str]] = []

    # 1. Offline PDF parsing mode
    pdf_inputs: list[Path] = list(args.from_pdf)
    if args.from_dir and args.from_dir.is_dir():
        pdf_inputs.extend(sorted(args.from_dir.glob("*.pdf")))

    for pdf_path in pdf_inputs:
        try:
            rec, pdf_warnings = parse_epd_pdf(pdf_path)
            warnings.extend(pdf_warnings)
            if rec is not None:
                records.append(rec.model_dump())
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append({"pdf": str(pdf_path), "error": str(exc)})

    # 2. Online scraping mode
    product_urls = list(args.product_url)
    if args.search_url or product_urls:
        with httpx.Client(timeout=30.0, follow_redirects=True, headers=_HEADERS) as client:
            if args.search_url:
                try:
                    resp = client.get(args.search_url)
                    resp.raise_for_status()
                    found = extract_product_links_from_search_html(resp.text, base_url=args.search_url)
                    product_urls.extend(found[: args.limit])
                    print(f"Discovered {len(found)} product URLs (using {min(len(found), args.limit)})")
                except (httpx.HTTPError, ValueError) as exc:
                    errors.append({"url": args.search_url, "error": str(exc)})

            for url in dict.fromkeys(product_urls):
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    product_name = extract_product_name_from_html(resp.text)
                    downloads = extract_downloads_from_product_html(resp.text, base_url=url)
                    if not downloads:
                        warnings.append(f"{url}: no PDF download links found")
                        continue
                    for item in downloads:
                        fname = item["epd_id"] or Path(item["url"]).name or "epd"
                        try:
                            pdf_path = _download_pdf(client, item["url"], args.pdf_dir, fname)
                            rec, pdf_warnings = parse_epd_pdf(
                                pdf_path,
                                epd_id_hint=item["epd_id"],
                                product_name_hint=product_name,
                            )
                            warnings.extend(pdf_warnings)
                            if rec is not None:
                                records.append(rec.model_dump())
                        except (httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
                            errors.append({"url": item["url"], "error": str(exc)})
                except (httpx.HTTPError, ValueError) as exc:
                    errors.append({"url": url, "error": str(exc)})

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(records)} records to {args.out} (warnings={len(warnings)}, errors={len(errors)})")

    if warnings or errors:
        report_path = args.out.with_name(f"{args.out.stem}-errors.json")
        report_path.write_text(
            json.dumps({"warnings": warnings, "errors": errors}, indent=2),
            encoding="utf-8",
        )
        print(f"Wrote warnings/errors to {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
