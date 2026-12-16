"""Fetch and normalize EPD records from the ÖKOBAUDAT REST API (ILCD+EPD JSON)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

# Ensure repo root is importable when invoked as `python scripts/fetch_oekobaudat.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import httpx

from carbonmatch.epd.normalize import (
    classify_material,
    expand_modules,
    normalize_unit,
    normalize_valid_until,
    tier_from_subtype,
)
from carbonmatch.epd.schema import EPDRecord

BASE_URL = "https://oekobaudat.de/OEKOBAU.DAT/resource/processes"

_GWP_MATCHERS: dict[str, tuple[str, ...]] = {
    "gwp_total": ("gwp-total", "global warming potential - total"),
    "gwp_fossil": ("gwp-fossil", "global warming potential - fossil"),
    "gwp_biogenic": ("gwp-biogenic", "global warming potential - biogenic"),
    "gwp_luluc": ("gwp-luluc", "global warming potential - land use"),
}


def _extract_lcia_gwp(detail: dict[str, Any], target_module: str = "A1-A3") -> tuple[dict[str, float | None], list[str]]:
    """Extract GWP indicators and declared module list from ILCD+EPD LCIAResults."""
    gwp: dict[str, float | None] = {
        "gwp_total": None,
        "gwp_fossil": None,
        "gwp_biogenic": None,
        "gwp_luluc": None,
    }
    raw_modules: list[str] = []
    target_norm = target_module.strip().upper().replace("–", "-").replace("—", "-")

    results = (detail.get("LCIAResults") or {}).get("LCIAResult") or []
    for item in results:
        ref = item.get("referenceToLCIAMethodDataSet") or {}
        descs = ref.get("shortDescription") or []
        desc_text = " ".join(str(d.get("value", "")) for d in descs if isinstance(d, dict)).lower()

        matched_key: str | None = None
        for key, needles in _GWP_MATCHERS.items():
            if any(needle in desc_text for needle in needles):
                matched_key = key
                break
        if matched_key is None:
            continue

        anies = (item.get("other") or {}).get("anies") or []
        mod_values: dict[str, float] = {}
        for entry in anies:
            if not isinstance(entry, dict):
                continue
            mod = entry.get("module")
            val = entry.get("value")
            if not mod or val is None or isinstance(val, (dict, list)):
                continue
            mod_clean = str(mod).strip().upper().replace("–", "-").replace("—", "-")
            if matched_key == "gwp_total" and mod_clean not in raw_modules:
                raw_modules.append(mod_clean)
            try:
                num = float(val)
            except (TypeError, ValueError):
                continue
            # Prefer default (no scenario) value if the same module appears multiple times
            if mod_clean not in mod_values or not entry.get("scenario"):
                mod_values[mod_clean] = num

        if target_norm in mod_values:
            gwp[matched_key] = mod_values[target_norm]
        elif target_norm == "A1-A3" and all(m in mod_values for m in ("A1", "A2", "A3")):
            gwp[matched_key] = mod_values["A1"] + mod_values["A2"] + mod_values["A3"]

    return gwp, expand_modules(raw_modules or [target_norm])


def _extract_declared_unit_and_density(detail: dict[str, Any]) -> tuple[str, float | None]:
    """Extract declared unit and optional bulk density (kg/m3) from quantitative reference."""
    qref = (detail.get("processInformation") or {}).get("quantitativeReference") or {}
    ref_ids = qref.get("referenceToReferenceFlow") or []
    if isinstance(ref_ids, (int, str)):
        ref_ids = [str(ref_ids)]
    ref_set = {str(r) for r in ref_ids}

    exchanges = (detail.get("exchanges") or {}).get("exchange") or []
    unit_raw = ""
    density: float | None = None

    for ex in exchanges:
        if not isinstance(ex, dict):
            continue
        if ref_set and str(ex.get("dataSetInternalID", "")) not in ref_set:
            continue
        ref_flow = ex.get("referenceToFlowDataSet") or {}
        flow_descs = ref_flow.get("shortDescription") or []
        flow_text = " ".join(str(d.get("value", "")) for d in flow_descs if isinstance(d, dict))

        # Check exchange generalComment / unit annotations
        other_anies = (ex.get("other") or {}).get("anies") or []
        for entry in other_anies:
            if not isinstance(entry, dict):
                continue
            if entry.get("name") == "referenceToUnitGroupDataSet" or "flowProperties" in str(entry):
                val = entry.get("value")
                if isinstance(val, dict):
                    sdesc = val.get("shortDescription") or []
                    if sdesc and isinstance(sdesc[0], dict):
                        unit_raw = unit_raw or str(sdesc[0].get("value", ""))

        # Infer from flow name if unit not explicitly attached
        if not unit_raw:
            low = flow_text.lower()
            if "m3" in low or "m³" in low or "beton" in low or "concrete" in low:
                unit_raw = "m3"
            elif "kg" in low:
                unit_raw = "kg"
            elif "m2" in low or "m²" in low:
                unit_raw = "m2"
            elif "tonne" in low or " t " in low:
                unit_raw = "t"
        break

    # Try locating bulk density in material properties if present
    proc_str = json.dumps(detail.get("processInformation") or {})
    if "density" in proc_str.lower() or "rohdichte" in proc_str.lower():
        for ex in exchanges:
            for entry in ((ex.get("other") or {}).get("anies") or []):
                if not isinstance(entry, dict):
                    continue
                if "density" in str(entry).lower() or "rohdichte" in str(entry).lower():
                    try:
                        cand = float(entry.get("value"))
                        if 10 < cand < 20000:
                            density = cand
                            break
                    except (TypeError, ValueError):
                        pass

    return normalize_unit(unit_raw or "m3"), density


def parse_oekobaudat_record(
    summary: dict[str, Any],
    detail: dict[str, Any],
    target_module: str = "A1-A3",
) -> EPDRecord | None:
    """Convert one ÖKOBAUDAT list item + detail JSON into a validated EPDRecord."""
    gwp, modules = _extract_lcia_gwp(detail, target_module=target_module)
    if gwp["gwp_total"] is None:
        return None

    declared_unit, density = _extract_declared_unit_and_density(detail)
    name = str(summary.get("name") or "").strip()
    if not name:
        base_names = (
            ((detail.get("processInformation") or {}).get("dataSetInformation") or {})
            .get("name", {})
            .get("baseName", [])
        )
        if base_names and isinstance(base_names[0], dict):
            name = str(base_names[0].get("value", "")).strip()

    compliance = summary.get("compliance") or []
    pcr_parts = [str(c.get("name", "")).strip() for c in compliance if isinstance(c, dict) and c.get("name")]
    pcr = " / ".join(pcr_parts) if pcr_parts else "EN 15804+A2"

    epd_id = str(summary.get("regNo") or summary.get("uuid") or "").strip()
    if not epd_id:
        return None

    time_info = (detail.get("processInformation") or {}).get("time") or {}
    valid_raw = time_info.get("dataSetValidUntil") or summary.get("validUntil")

    return EPDRecord(
        epd_id=epd_id,
        name=name,
        material_class=classify_material(name, str(summary.get("classific") or "")),
        tier_type=tier_from_subtype(summary.get("subType")),
        pcr=pcr,
        declared_unit=declared_unit,
        density_kg_m3=density,
        thickness_m=None,
        modules=modules,
        gwp_total=round(gwp["gwp_total"], 4),
        gwp_fossil=round(gwp["gwp_fossil"], 4) if gwp["gwp_fossil"] is not None else None,
        gwp_biogenic=round(gwp["gwp_biogenic"], 4) if gwp["gwp_biogenic"] is not None else None,
        gwp_luluc=round(gwp["gwp_luluc"], 4) if gwp["gwp_luluc"] is not None else None,
        valid_until=normalize_valid_until(valid_raw),
        country=str(summary.get("geo") or "DE"),
        source="ÖKOBAUDAT",
    )


def fetch_processes(
    client: httpx.Client,
    name: str,
    page_size: int = 500,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch matching process summaries from ÖKOBAUDAT."""
    items: list[dict[str, Any]] = []
    start_index = 0
    while True:
        resp = client.get(
            BASE_URL,
            params={
                "search": "true",
                "name": name,
                "format": "json",
                "startIndex": start_index,
                "pageSize": page_size,
            },
        )
        resp.raise_for_status()
        payload = resp.json()
        batch = payload.get("data") or []
        if not batch:
            break
        items.extend(batch)
        if limit is not None and len(items) >= limit:
            return items[:limit]
        total = int(payload.get("totalCount") or 0)
        start_index += len(batch)
        if start_index >= total:
            break
    return items


def fetch_detail(client: httpx.Client, uuid: str, cache_dir: Path | None, delay_s: float) -> dict[str, Any]:
    """Fetch a single process detail JSON, using disk cache when available."""
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path = cache_dir / f"{uuid}.json"
        if cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

    if delay_s > 0:
        time.sleep(delay_s)
    resp = client.get(f"{BASE_URL}/{uuid}", params={"format": "json"})
    resp.raise_for_status()
    detail = resp.json()

    if cache_dir is not None:
        (cache_dir / f"{uuid}.json").write_text(json.dumps(detail, indent=2), encoding="utf-8")
    return detail


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch ÖKOBAUDAT EPD records")
    parser.add_argument("--name", default="Transportbeton", help="Process name search query")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of processes to fetch")
    parser.add_argument("--page-size", type=int, default=500, help="API page size")
    parser.add_argument("--module", default="A1-A3", help="Module for GWP extraction (default: A1-A3)")
    parser.add_argument("--valid-only", action="store_true", help="Skip expired records")
    parser.add_argument("--delay", type=float, default=0.1, help="Delay between detail API calls (seconds)")
    parser.add_argument("--cache-dir", type=Path, default=Path("data/raw/oekobaudat"))
    parser.add_argument("--out", type=Path, default=Path("data/oekobaudat.json"))
    args = parser.parse_args()

    today_iso = date.today().isoformat()
    records: list[dict[str, Any]] = []
    skipped = 0
    errors: list[dict[str, str]] = []

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        summaries = fetch_processes(client, name=args.name, page_size=args.page_size, limit=args.limit)
        print(f"Found {len(summaries)} process summaries for '{args.name}'")

        for summary in summaries:
            uuid = str(summary.get("uuid") or "")
            if not uuid:
                skipped += 1
                continue
            try:
                detail = fetch_detail(client, uuid, cache_dir=args.cache_dir, delay_s=args.delay)
                rec = parse_oekobaudat_record(summary, detail, target_module=args.module)
                if rec is None:
                    skipped += 1
                    continue
                if args.valid_only and rec.valid_until < today_iso:
                    skipped += 1
                    continue
                records.append(rec.model_dump())
            except (httpx.HTTPError, ValueError, KeyError, OSError) as exc:
                errors.append({"uuid": uuid, "error": str(exc)})

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(records)} records to {args.out} (skipped={skipped}, errors={len(errors)})")
    if errors:
        err_path = args.out.with_name(f"{args.out.stem}-errors.json")
        err_path.write_text(json.dumps(errors, indent=2), encoding="utf-8")
        print(f"Wrote error report to {err_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
