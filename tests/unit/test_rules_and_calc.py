"""Unit tests for deterministic rules, calculation, and no-numeric validator (TC03-TC06, TC17)."""

import pytest

from carbonmatch.agents.loop import NumericLeak, validate_response
from carbonmatch.agents.schemas import MatchDecision
from carbonmatch.calc import compute_element_gwp, derive_estimated_factor
from carbonmatch.config import cfg
from carbonmatch.epd import load_epd_corpus
from carbonmatch.ifc.quantities import Quantity
from carbonmatch.rules import check_admissibility


def test_tc03_unit_conversion_m3_to_tonnes():
    corpus = {
        e.epd_id: e for e in load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")
    }
    brick_epd = corpus["EPD-AU-00201"]  # declared per 't', density 1900 kg/m3
    quantities = {"volume": Quantity(value=10.0, unit="m3", source="base_qto", net_or_gross="net")}
    res = check_admissibility(brick_epd, quantities, ("A1", "A2", "A3"))
    assert res["admissible"] is True
    assert "unit" in res["checks_passed"]
    # 10 m3 * 1900 kg/m3 = 19,000 kg = 19 t; 19 t * 215 kgCO2e/t = 4085.0 kgCO2e
    gwp = compute_element_gwp(19.0, brick_epd.gwp_total)
    assert gwp == 4085.0


def test_tc04_pcr_incompatibility_rejected():
    corpus = {
        e.epd_id: e for e in load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")
    }
    bad_epd = corpus["EPD-BAD-00801"]
    quantities = {"count": Quantity(value=1.0, unit="each", source="base_qto", net_or_gross="unknown")}
    res = check_admissibility(bad_epd, quantities, ("A1", "A2", "A3"))
    assert res["admissible"] is False
    assert "pcr" in res["failures"]


def test_tc05_expired_epd_rejected():
    corpus = {
        e.epd_id: e for e in load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")
    }
    exp_epd = corpus["EPD-AU-00102-EXP"]
    quantities = {"volume": Quantity(value=5.0, unit="m3", source="base_qto", net_or_gross="net")}
    res = check_admissibility(exp_epd, quantities, ("A1", "A2", "A3"), reference_date="2026-12-04")
    assert res["admissible"] is False
    assert "validity" in res["failures"]


def test_tc06_module_coverage_shortfall():
    corpus = {
        e.epd_id: e for e in load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")
    }
    partial_epd = corpus["EPD-BAD-00801"]  # only A1, A2
    quantities = {"count": Quantity(value=1.0, unit="each", source="base_qto", net_or_gross="unknown")}
    res = check_admissibility(partial_epd, quantities, ("A1", "A2", "A3"))
    assert res["admissible"] is False
    assert "modules" in res["failures"]


def test_tc17_no_numeric_rule_enforced():
    with pytest.raises(NumericLeak):
        validate_response({"gwp": 412.5, "epd_id": "EPD-AU-00101"}, MatchDecision)

    ok = validate_response(
        {
            "epd_id": "EPD-AU-00101",
            "checks_passed": ["pcr", "unit", "modules", "validity"],
            "rationale": "Valid product-specific EPD.",
        },
        MatchDecision,
    )
    assert ok.epd_id == "EPD-AU-00101"


def test_derive_estimated_factor_interval():
    est, (low, high), conf = derive_estimated_factor([312.0, 288.0], "mass_weighted_mean")
    assert est == 300.0
    assert low < est < high
    assert 0.7 <= conf <= 0.95
