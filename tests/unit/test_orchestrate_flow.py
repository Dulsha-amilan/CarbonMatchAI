import json

import pytest

from carbonmatch.agents.infer import admissible_analogue_candidates
from carbonmatch.agents.loop import AgentRunResult
from carbonmatch.agents.schemas import EstimateDecision, InterpretedElement
from carbonmatch.config import cfg
from carbonmatch.ifc.evidence import ElementRecord, EvidenceBundle, ImportReport
from carbonmatch.ifc.quantities import Quantity
from carbonmatch.orchestrate import ManualFactorInput, ReviewRequest, run_assessment


def _epd(epd_id: str, gwp_total: float) -> dict:
    return {
        "epd_id": epd_id,
        "name": f"Rare concrete analogue {epd_id}",
        "material_class": "rare_concrete_analogue",
        "tier_type": "product_specific",
        "pcr": "EN 15804+A2",
        "declared_unit": "m3",
        "density_kg_m3": 2400.0,
        "modules": ["A1", "A2", "A3"],
        "gwp_total": gwp_total,
        "valid_until": "2031-12-31",
        "country": "AU",
        "source": "Test corpus",
    }


def _single_element_report(*, always_flag: bool = False) -> ImportReport:
    record = ElementRecord(
        model_hash="model-hash",
        global_id="wall-1",
        ifc_class="IfcBuildingElementProxy" if always_flag else "IfcWall",
        predefined_type="STANDARD",
        portion_index=0,
        declared_material=None,
        material_basis="none",
        quantities={
            "volume": Quantity(
                value=4.0,
                unit="m3",
                source="geometry",
                net_or_gross="unknown",
            )
        },
        evidence=EvidenceBundle(
            ifc_class="IfcBuildingElementProxy" if always_flag else "IfcWall",
            name="Test wall",
        ),
        container="Level 1",
        warnings=[],
        always_flag=always_flag,
    )
    return ImportReport(
        intake={
            "model_hash": "model-hash",
            "file_name": "model.ifc",
            "schema": "IFC4",
            "steps": [],
            "warnings": [],
        },
        total_elements=1,
        total_portions=1,
        excluded_counts={},
        failure_modes={},
        records=[record],
    )


@pytest.mark.parametrize("reviewed_material", ["clay_brick", None])
def test_assessment_interprets_all_elements_and_handles_material_review(
    tmp_path, monkeypatch, reviewed_material
):
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    empty_corpus = tmp_path / "empty-corpus.json"
    empty_corpus.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cfg, "interpretation_confidence_threshold", 0.65)
    interpreted_records = []
    review_requests: list[ReviewRequest] = []

    def fake_interpret(record):
        interpreted_records.append(record)
        return AgentRunResult(
            InterpretedElement(
                material_class="unknown_material",
                confidence=0.4,
                evidence_basis="Insufficient IFC evidence",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    def reviewer(request: ReviewRequest) -> str | None:
        review_requests.append(request)
        return reviewed_material if request.kind == "material_class" else None

    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    summary = run_assessment(
        sample_ifc,
        epd_path=empty_corpus,
        agents_enabled=True,
        human_review_callback=reviewer,
    )

    interpreted_audit = [
        record for record in summary.audit_records if record["agent"] == "interpret"
    ]
    material_reviews = [
        record
        for record in summary.audit_records
        if record["agent"] == "human_review"
        and record["decision"].get("kind") == "material_class"
    ]
    material_requests = [
        request for request in review_requests if request.kind == "material_class"
    ]
    assert 0 < len(interpreted_records) <= summary.total_portions
    assert len(interpreted_audit) == summary.total_portions
    assert len(material_reviews) == summary.total_portions
    assert len(material_requests) == summary.total_portions
    expected_material = reviewed_material or "unknown_material"
    assert all(
        portion.resolved_material == expected_material for portion in summary.portions
    )
    expected_status = "confirmed" if reviewed_material else "deferred"
    assert all(
        record["decision"]["status"] == expected_status for record in material_reviews
    )
    assert summary.tier_counts["4"] == 0
    assert summary.tier_counts["unresolved"] == summary.total_portions


@pytest.mark.parametrize(
    ("selection_count", "should_assign"),
    [(1, False), (2, True)],
)
def test_low_confidence_analogue_choice_can_be_corrected_but_rechecks_threshold(
    tmp_path, monkeypatch, selection_count, should_assign
):
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    corpus_path = tmp_path / "epds.json"
    corpus_path.write_text(
        json.dumps(
            [
                _epd("EPD-CLOSE-1", 100.0),
                _epd("EPD-CLOSE-2", 110.0),
                _epd("EPD-OUTLIER", 10000.0),
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg, "confidence_threshold", 0.8)
    review_requests: list[ReviewRequest] = []

    def fake_interpret(record):
        return AgentRunResult(
            InterpretedElement(
                material_class="rare_concrete",
                confidence=0.95,
                evidence_basis="Test interpretation",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    def fake_infer(material_class, quantities, epd_index):
        candidates = admissible_analogue_candidates(
            material_class, quantities, epd_index
        )
        if len(candidates) < 2:
            return None
        return AgentRunResult(
            EstimateDecision(
                analogue_ids=[candidates[0].epd_id, candidates[-1].epd_id],
                method="median",
                rationale="Initial selection includes a high-variance analogue.",
            ),
            "test-infer",
            "test-prompt",
            [],
            0,
            0,
        )

    def reviewer(request: ReviewRequest) -> str | None:
        if request.kind != "analogue_epds" or len(request.candidates) < 2:
            return None
        review_requests.append(request)
        return ", ".join(
            candidate.epd_id
            for candidate in request.candidates[:selection_count]
        )

    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    monkeypatch.setattr("carbonmatch.orchestrate.infer_factor", fake_infer)
    summary = run_assessment(
        sample_ifc,
        epd_path=corpus_path,
        agents_enabled=True,
        human_review_callback=reviewer,
    )

    assigned = [
        portion
        for portion in summary.portions
        if portion.assigned_factor is not None
    ]
    assert review_requests
    assert bool(assigned) is should_assign
    assert all(portion.assigned_factor.tier == 3 for portion in assigned)
    assert all(
        portion.assigned_factor.basis.confidence >= cfg.confidence_threshold
        for portion in assigned
    )
    assert summary.tier_counts["4"] == 0
    assert any(
        record["agent"] == "human_review"
        and record["decision"].get("kind") == "analogue_epds"
        and record["decision"].get("status") == "confirmed"
        for record in summary.audit_records
    )


def test_missing_epds_can_use_a_separately_classified_manual_factor(
    tmp_path, monkeypatch
):
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"
    empty_corpus = tmp_path / "empty-corpus.json"
    empty_corpus.write_text("[]", encoding="utf-8")
    review_requests: list[ReviewRequest] = []

    def fake_interpret(record):
        return AgentRunResult(
            InterpretedElement(
                material_class="clay_brick",
                confidence=0.95,
                evidence_basis="Test interpretation",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    def reviewer(request: ReviewRequest) -> ManualFactorInput | None:
        review_requests.append(request)
        if request.kind != "manual_factor" or not request.available_units:
            return None
        return ManualFactorInput(
            value=12.5,
            unit=request.available_units[0],
            source="Reviewer-provided reference",
        )

    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    summary = run_assessment(
        sample_ifc,
        epd_path=empty_corpus,
        agents_enabled=True,
        human_review_callback=reviewer,
    )

    manually_assigned = [
        portion
        for portion in summary.portions
        if portion.assigned_factor
        and portion.assigned_factor.basis.kind == "user_supplied"
    ]
    assert review_requests
    assert all(request.kind == "manual_factor" for request in review_requests)
    assert manually_assigned
    assert summary.tier_counts["user_supplied"] == len(manually_assigned)
    assert summary.tier_counts["3"] == 0
    assert all(portion.assigned_factor.tier is None for portion in manually_assigned)
    assert all(portion.flagged for portion in manually_assigned)
    assert summary.tier_gwp["user_supplied"] == pytest.approx(
        sum(portion.gwp_kgco2e for portion in manually_assigned)
    )


@pytest.mark.parametrize(
    ("manual_factor", "expected_gwp"),
    [(ManualFactorInput(value=12.5, unit="m3"), 50.0), (None, None)],
)
def test_deferred_gwp_runs_only_after_every_factor_is_resolved(
    tmp_path, monkeypatch, manual_factor, expected_gwp
):
    empty_corpus = tmp_path / "empty-corpus.json"
    empty_corpus.write_text("[]", encoding="utf-8")
    progress_events = []

    def fake_interpret(record):
        return AgentRunResult(
            InterpretedElement(
                material_class="rare_concrete",
                confidence=0.95,
                evidence_basis="Test interpretation",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    monkeypatch.setattr("carbonmatch.orchestrate.import_ifc", lambda _path: _single_element_report())
    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    summary = run_assessment(
        cfg.fixtures_dir / "sydney_office_sample.ifc",
        epd_path=empty_corpus,
        agents_enabled=True,
        progress_callback=progress_events.append,
        human_review_callback=lambda request: manual_factor,
        defer_gwp_until_resolved=True,
    )

    portion = summary.portions[0]
    assert portion.gwp_kgco2e == expected_gwp
    assert summary.total_gwp_kgco2e == expected_gwp
    calculation_events = [
        event for event in progress_events if event.stage == "CALCULATE"
    ]
    assert calculation_events
    assert calculation_events[-1].phase == (
        "completed" if expected_gwp is not None else "blocked"
    )


def test_deferred_gwp_withholds_even_resolved_portions_when_one_is_pending(
    tmp_path, monkeypatch
):
    empty_corpus = tmp_path / "empty-corpus.json"
    empty_corpus.write_text("[]", encoding="utf-8")
    sample_ifc = cfg.fixtures_dir / "sydney_office_sample.ifc"

    def fake_interpret(record):
        return AgentRunResult(
            InterpretedElement(
                material_class="clay_brick",
                confidence=0.95,
                evidence_basis="Test interpretation",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    review_count = 0

    def reviewer(request: ReviewRequest) -> ManualFactorInput | None:
        nonlocal review_count
        review_count += 1
        if review_count == 1 and request.available_units:
            return ManualFactorInput(value=5.0, unit=request.available_units[0])
        return None

    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    summary = run_assessment(
        sample_ifc,
        epd_path=empty_corpus,
        agents_enabled=True,
        human_review_callback=reviewer,
        defer_gwp_until_resolved=True,
    )

    assert review_count > 1
    assert any(portion.assigned_factor is not None for portion in summary.portions)
    assert any(portion.assigned_factor is None for portion in summary.portions)
    assert all(portion.gwp_kgco2e is None for portion in summary.portions)
    assert summary.total_gwp_kgco2e is None


@pytest.mark.parametrize(
    ("reviewed_targets", "expected_gwp"),
    [(set(), None), ({"wall-1#0"}, 50.0)],
)
def test_proxy_review_is_required_before_deferred_gwp(
    tmp_path, monkeypatch, reviewed_targets, expected_gwp
):
    empty_corpus = tmp_path / "empty-corpus.json"
    empty_corpus.write_text("[]", encoding="utf-8")

    def fake_interpret(record):
        return AgentRunResult(
            InterpretedElement(
                material_class="rare_concrete",
                confidence=0.95,
                evidence_basis="Test interpretation",
            ),
            "test-interpreter",
            "test-prompt",
            [],
            0,
            0,
        )

    monkeypatch.setattr(
        "carbonmatch.orchestrate.import_ifc",
        lambda _path: _single_element_report(always_flag=True),
    )
    monkeypatch.setattr("carbonmatch.orchestrate.interpret_element", fake_interpret)
    summary = run_assessment(
        cfg.fixtures_dir / "sydney_office_sample.ifc",
        epd_path=empty_corpus,
        agents_enabled=True,
        human_review_callback=lambda _request: ManualFactorInput(
            value=12.5,
            unit="m3",
        ),
        defer_gwp_until_resolved=True,
        reviewed_targets=reviewed_targets,
    )

    assert summary.total_gwp_kgco2e == expected_gwp
