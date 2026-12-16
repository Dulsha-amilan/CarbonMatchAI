"""End-to-end assessment pipeline test on sydney_office_sample.ifc (TC01-TC16)."""

from carbonmatch.config import cfg
from carbonmatch.orchestrate import run_assessment


def test_e2e_sydney_office_assessment():
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    summary = run_assessment(sample_ifc)

    # 8 in-scope elements (Wall, Slab, Column, Beam, 3 Doors, Window, Proxy = 9 elements; Wall splits into 4 layers = 12 portions)
    assert summary.total_elements == 9
    assert summary.total_portions == 12
    assert summary.total_gwp_kgco2e is None

    # Excluded entities (IfcSpace, IfcOpeningElement)
    assert summary.excluded_counts.get("IFCSPACE") == 1
    assert summary.excluded_counts.get("IFCOPENINGELEMENT") == 1

    # Presentation placeholder mode: no agent suggestions or carbon values are produced.
    assert summary.tier_counts["1"] == 0
    assert summary.tier_counts["2"] == 0
    assert summary.tier_counts["3"] == 0
    assert summary.tier_counts["4"] == 0
    assert summary.tier_counts["unresolved"] == summary.total_portions
    assert summary.cache_stats["hits"] >= 0

    # TC16: Audit trail completeness
    assert len(summary.audit_records) > 0
    for rec in summary.audit_records:
        assert rec["evidence_ref"]

    # TC18: repeated assessment is stable for deterministic core decisions
    repeated = run_assessment(sample_ifc)
    assert repeated.total_gwp_kgco2e == summary.total_gwp_kgco2e
    assert repeated.tier_counts == summary.tier_counts
    assert any(rec["agent"] == "verify" for rec in repeated.audit_records)


def test_assessment_emits_live_progress_for_shared_pipeline_stages():
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    events = []

    run_assessment(sample_ifc, progress_callback=events.append)

    assert [(event.phase, event.stage) for event in events] == [
        ("started", "IFC_IMPORT"),
        ("completed", "IFC_IMPORT"),
        ("started", "EPD_LOAD"),
        ("completed", "EPD_LOAD"),
        ("started", "VERIFY"),
        ("completed", "VERIFY"),
    ]
