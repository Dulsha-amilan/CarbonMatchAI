"""Offline unit tests for EPD normalization, extractors, and index merging."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import carbonmatch.epd.loader as live_epd
from carbonmatch.config import cfg
from carbonmatch.epd.loader import load_epd_corpus
from carbonmatch.epd.normalize import (
    classify_material,
    expand_modules,
    normalize_unit,
    normalize_valid_until,
    tier_from_subtype,
)
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.rules.modules import check_modules
from carbonmatch.rules.pcr import check_pcr
from carbonmatch.rules.validity import check_validity
from scripts import refresh_epds
from scripts.fetch_epd_australasia import (
    extract_downloads_from_product_html,
    extract_product_links_from_search_html,
    extract_product_name_from_html,
    parse_epd_pdf,
)
from scripts.fetch_oekobaudat import parse_oekobaudat_record


def test_expand_modules() -> None:
    assert expand_modules(["A1-A3", "A4", "C1-C4", "D"]) == [
        "A1", "A2", "A3", "A4", "C1", "C2", "C3", "C4", "D"
    ]
    assert expand_modules(["a1–a3", "A1"]) == ["A1", "A2", "A3"]


def test_normalize_valid_until() -> None:
    assert normalize_valid_until(2029) == "2029-12-31"
    assert normalize_valid_until("2028-06-15") == "2028-06-15"
    assert normalize_valid_until("30/06/2030") == "2030-06-30"
    assert normalize_valid_until(None, fallback="2099-12-31") == "2099-12-31"


def test_normalize_unit_and_subtype_and_class() -> None:
    assert normalize_unit("1 m³") == "m3"
    assert normalize_unit("per tonne") == "t"
    assert normalize_unit("m²") == "m2"
    assert tier_from_subtype("specific dataset") == "product_specific"
    assert tier_from_subtype("generic dataset") == "industry_average"
    assert classify_material("ADBRI Futurecrete Zero 32 MPa") == "concrete_32mpa"
    assert classify_material("Transportbeton C30/37") == "concrete_c30_37"


def test_parse_oekobaudat_record_passes_rules() -> None:
    summary = {
        "uuid": "4bcaab52-0a78-48d6-9a28-2f748744c2f6",
        "name": "Beton C12/15 ECOPact, Transportbetonwerk Mülheim",
        "classific": "Mineralische Baustoffe / Mörtel und Beton / Beton",
        "geo": "DE",
        "validUntil": 2029,
        "subType": "specific dataset",
        "regNo": "IBU-CEI-HOL-2024-DE",
        "compliance": [{"name": "EN 15804+A2"}, {"name": "ISO 14025"}],
    }
    detail = {
        "processInformation": {
            "quantitativeReference": {"referenceToReferenceFlow": ["0"]},
        },
        "exchanges": {
            "exchange": [
                {
                    "dataSetInternalID": "0",
                    "referenceToFlowDataSet": {
                        "shortDescription": [{"value": "1 m3 Beton C12/15", "lang": "de"}]
                    },
                }
            ]
        },
        "LCIAResults": {
            "LCIAResult": [
                {
                    "referenceToLCIAMethodDataSet": {
                        "shortDescription": [{"value": "Global Warming Potential - total (GWP-total)"}]
                    },
                    "other": {
                        "anies": [
                            {"module": "A1-A3", "value": 117.9934},
                            {"module": "A4", "value": 4.7731},
                        ]
                    },
                },
                {
                    "referenceToLCIAMethodDataSet": {
                        "shortDescription": [{"value": "Global Warming Potential - fossil fuels (GWP-fossil)"}]
                    },
                    "other": {"anies": [{"module": "A1-A3", "value": 117.9806}]},
                },
                {
                    "referenceToLCIAMethodDataSet": {
                        "shortDescription": [{"value": "Global Warming Potential - biogenic (GWP-biogenic)"}]
                    },
                    "other": {"anies": [{"module": "A1-A3", "value": 0.0736}]},
                },
                {
                    "referenceToLCIAMethodDataSet": {
                        "shortDescription": [{"value": "Global Warming Potential - land use (GWP-luluc)"}]
                    },
                    "other": {"anies": [{"module": "A1-A3", "value": 0.0549}]},
                },
            ]
        },
    }

    rec = parse_oekobaudat_record(summary, detail, target_module="A1-A3")
    assert rec is not None
    assert rec.epd_id == "IBU-CEI-HOL-2024-DE"
    assert rec.declared_unit == "m3"
    assert rec.gwp_total == 117.9934
    assert rec.valid_until == "2029-12-31"
    assert rec.material_class == "concrete_c12_15"
    assert check_modules(rec.modules, ["A1", "A2", "A3"])[0] is True
    assert check_pcr(rec.pcr)[0] is True
    assert check_validity(rec.valid_until, reference_date="2026-12-16")[0] is True


def test_epd_australasia_html_extractors() -> None:
    search_html = """
    <html><body>
      <a href="/epd/adbri-futurecrete-zero/">Futurecrete Zero</a>
      <a href="https://epd-australasia.com/epd/adbri-futurecrete-zero/">Duplicate</a>
      <a href="https://epd-australasia.com/epd/boral-envirocrete/">Boral</a>
      <a href="/about/">About</a>
    </body></html>
    """
    links = extract_product_links_from_search_html(search_html)
    assert links == [
        "https://epd-australasia.com/epd/adbri-futurecrete-zero/",
        "https://epd-australasia.com/epd/boral-envirocrete/",
    ]

    product_html = """
    <html><body>
      <h1>ADBRI Futurecrete Zero</h1>
      <a href="/wp-content/uploads/EPD-IES-0033227-001.pdf">EPD-IES-0033227:001</a>
      <a href="/contact/">Contact Us</a>
    </body></html>
    """
    downloads = extract_downloads_from_product_html(
        product_html,
        base_url="https://epd-australasia.com/epd/adbri-futurecrete-zero/",
    )
    assert len(downloads) == 1
    assert downloads[0]["epd_id"] == "EPD-IES-0033227:001"
    assert downloads[0]["url"].endswith("EPD-IES-0033227-001.pdf")
    assert extract_product_name_from_html(product_html) == "ADBRI Futurecrete Zero"


def test_epd_australasia_rejects_pdf_with_missing_required_metadata(
    tmp_path: Path, monkeypatch
) -> None:
    page = SimpleNamespace(extract_text=lambda: "GWP-total: 120 kg CO2e")

    class FakePdf:
        def __init__(self):
            self.pages = [page]

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    pdfplumber = SimpleNamespace(open=lambda _path: FakePdf())
    monkeypatch.setitem(sys.modules, "pdfplumber", pdfplumber)

    record, warnings = parse_epd_pdf(tmp_path / "incomplete.pdf", epd_id_hint="EPD-TEST")

    assert record is None
    assert any("valid_until not found" in warning for warning in warnings)
    assert any("PCR not found" in warning for warning in warnings)
    assert any("declared_unit not explicitly matched" in warning for warning in warnings)


def test_build_index_merges_multiple_files(tmp_path: Path) -> None:
    base_item = {
        "epd_id": "EPD-TEST-1",
        "name": "Test Concrete A",
        "material_class": "concrete",
        "tier_type": "product_specific",
        "pcr": "EN 15804+A2",
        "declared_unit": "m3",
        "modules": ["A1", "A2", "A3"],
        "gwp_total": 200.0,
        "valid_until": "2029-12-31",
        "country": "AU",
        "source": "EPD Australasia",
    }
    second_item = {**base_item, "epd_id": "EPD-TEST-2", "source": "ÖKOBAUDAT", "country": "DE"}

    f1 = tmp_path / "a.json"
    f2 = tmp_path / "b.json"
    out = tmp_path / "merged.json"
    f1.write_text(json.dumps([base_item]), encoding="utf-8")
    f2.write_text(json.dumps([base_item, second_item]), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "scripts/build_index.py", str(f1), str(f2), "--out", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "2 unique records" in result.stdout
    merged = json.loads(out.read_text(encoding="utf-8"))
    assert len(merged) == 2


def test_default_loader_prefers_built_index_when_present(tmp_path: Path, monkeypatch) -> None:
    record = {
        "epd_id": "EPD-LIVE-1",
        "name": "Live concrete",
        "material_class": "concrete",
        "tier_type": "product_specific",
        "pcr": "EN 15804+A2",
        "declared_unit": "m3",
        "modules": ["A1", "A2", "A3"],
        "gwp_total": 123.0,
        "valid_until": "2029-12-31",
        "source": "Test source",
    }
    index_path = tmp_path / "epd-index.json"
    index_path.write_text(json.dumps([record]), encoding="utf-8")
    monkeypatch.setattr(cfg, "epd_index_path", index_path)

    loaded = load_epd_corpus()

    assert [epd.epd_id for epd in loaded] == ["EPD-LIVE-1"]


def test_live_epd_corpus_combines_australia_and_oekobaudat(monkeypatch) -> None:
    australian_record = EPDRecord(
        epd_id="EPD-AU-1",
        name="Australian steel",
        material_class="steel",
        tier_type="product_specific",
        pcr="EN 15804+A2",
        declared_unit="kg",
        modules=["A1", "A2", "A3"],
        gwp_total=2.5,
        valid_until="2029-12-31",
        country="AU",
        source="EPD Australasia",
    )
    monkeypatch.setattr(
        live_epd,
        "_fetch_live_oekobaudat",
        lambda source, name, limit, progress_callback=None: (
            [],
            "ÖKOBAUDAT unavailable",
        ),
    )
    monkeypatch.setattr(
        live_epd,
        "_fetch_live_australasia",
        lambda source, limit, progress_callback=None: (
            [australian_record],
            None,
        ),
    )

    records = live_epd.fetch_live_epd_corpus()

    assert [record.epd_id for record in records] == ["EPD-AU-1"]


def test_live_epd_corpus_errors_when_both_sources_return_nothing(monkeypatch) -> None:
    monkeypatch.setattr(
        live_epd,
        "_fetch_live_oekobaudat",
        lambda source, name, limit, progress_callback=None: (
            [],
            "ÖKOBAUDAT unavailable",
        ),
    )
    monkeypatch.setattr(
        live_epd,
        "_fetch_live_australasia",
        lambda source, limit, progress_callback=None: (
            [],
            "EPD Australasia unavailable",
        ),
    )

    with pytest.raises(live_epd.LiveEPDFetchError):
        live_epd.fetch_live_epd_corpus()


def test_refresh_builds_one_corpus_from_selected_live_sources(tmp_path: Path, monkeypatch) -> None:
    fake_root = tmp_path / "repo"
    monkeypatch.setattr(refresh_epds, "REPO_ROOT", fake_root)
    calls: list[list[str]] = []

    def fake_run(command: list[str], cwd: Path, check: bool) -> None:
        calls.append(command)
        if command[1].endswith("build_index.py"):
            input_paths = [
                Path(path)
                for path in command[2 : command.index("--out")]
            ]
            merged = [
                record
                for path in input_paths
                for record in json.loads(path.read_text(encoding="utf-8"))
            ]
            output_path = Path(command[command.index("--out") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(merged), encoding="utf-8")
            return

        output_path = Path(command[command.index("--out") + 1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        source = "ÖKOBAUDAT" if command[1].endswith("fetch_oekobaudat.py") else "EPD Australasia"
        record = {
            "epd_id": f"EPD-{len(calls)}",
            "source": source,
        }
        output_path.write_text(json.dumps([record]), encoding="utf-8")

    monkeypatch.setattr(refresh_epds.subprocess, "run", fake_run)
    output = tmp_path / "epd-index.json"

    result = refresh_epds.refresh(
        sources=["epd-australasia", "oekobaudat"],
        out=output,
        australasia_limit=3,
        australasia_product_urls=["https://epd-australasia.com/epd/adbri-futurecrete-zero/"],
        oekobaudat_name="Transportbeton",
        oekobaudat_limit=4,
        include_fixtures=False,
    )

    assert result == 0
    records = json.loads(output.read_text(encoding="utf-8"))
    assert {record["source"] for record in records} == {"EPD Australasia", "ÖKOBAUDAT"}
    assert len(calls) == 3
    assert calls[-1][1].endswith("build_index.py")
