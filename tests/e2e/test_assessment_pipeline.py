"""End-to-end assessment pipeline test on sydney_office_sample.ifc (TC01-TC16)."""

from carbonmatch.config import cfg
from carbonmatch.orchestrate import run_assessment


def test_e2e_sydney_office_assessment():
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    summary = run_assessment(sample_ifc)

    # 8 in-scope elements (Wall, Slab, Column, Beam, 3 Doors, Window, Proxy = 9 elements; Wall splits into 4 layers = 12 portions)
    assert summary.total_elements == 9
    assert summary.total_portions == 12
    assert summary.total_gwp_kgco2e > 0

    # Excluded entities (IfcSpace, IfcOpeningElement)
    assert summary.excluded_counts.get("IFCSPACE") == 1
    assert summary.excluded_counts.get("IFCOPENINGELEMENT") == 1

    # Tier mix: Tier 1, Tier 2, Tier 3, Tier 4 all exercised
    assert summary.tier_counts["1"] >= 1
    assert summary.tier_counts["2"] >= 1
    assert summary.tier_counts["3"] >= 1
    assert summary.tier_counts["4"] >= 1

    # TC14: 3 identical doors -> cache hits >= 2
    assert summary.cache_stats["hits"] >= 2

    # TC16: Audit trail completeness
    assert len(summary.audit_records) > 0
    for rec in summary.audit_records:
        assert rec["evidence_ref"]
