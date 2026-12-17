from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_gui_renders_primary_workflow_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("CARBONMATCH_DB_PATH", str(tmp_path / "carbonmatch.db"))
    gui_path = Path(__file__).resolve().parents[2] / "carbonmatch" / "gui.py"
    app = AppTest.from_file(gui_path).run(timeout=30)
    assert not app.exception
    assert app.title[0].value == "New assessment"

    for label, title in (
        ("Review queue", "Review queue"),
        ("Results", "Assessment results"),
        ("EPD Library", "EPD Library"),
        ("Execution history", "Execution history"),
        ("Assessment", "New assessment"),
    ):
        button = next(
            button
            for button in app.sidebar.button
            if button.label.endswith(label)
        )
        button.click().run(timeout=30)
        assert not app.exception
        assert app.title[0].value == title


def test_gui_renders_populated_results_and_review_queue(tmp_path, monkeypatch):
    from carbonmatch.agents.schemas import AssignedFactor, DeclaredBasis
    from carbonmatch.orchestrate import (
        AssessmentSummary,
        PortionAssessment,
        ReviewRequest,
    )

    monkeypatch.setenv("CARBONMATCH_DB_PATH", str(tmp_path / "carbonmatch.db"))
    gui_path = Path(__file__).resolve().parents[2] / "carbonmatch" / "gui.py"
    app = AppTest.from_file(gui_path).run(timeout=30)
    assert not app.exception

    summary = AssessmentSummary(
        assessment_id="test-run",
        model_hash="abc123",
        file_name="sample.ifc",
        schema_version="IFC4",
        epd_corpus_path="epd_corpus.json",
        epd_record_count=12,
        total_elements=1,
        total_portions=1,
        total_gwp_kgco2e=1250.5,
        tier_counts={"1": 1},
        tier_gwp={"1": 1250.5},
        cache_stats={"hits": 1, "misses": 0},
        total_tokens_in=100,
        total_tokens_out=50,
        total_cost_usd=0.0012,
        intake_steps=[{"step": "parse", "status": "ok"}],
        intake_warnings=[],
        excluded_counts={},
        failure_modes={},
        portions=[
            PortionAssessment(
                global_id="1ABC",
                portion_index=0,
                ifc_class="IfcWall",
                name="Wall-01",
                container="Level 1",
                declared_material="Concrete",
                resolved_material="concrete",
                material_basis="declared",
                quantity_display="5.0 m3 (net)",
                assigned_factor=AssignedFactor(
                    value=250.1,
                    unit="m3",
                    tier=1,
                    basis=DeclaredBasis(
                        kind="declared",
                        epd_id="EPD-1",
                        source="EPD Australasia",
                        rationale="Matched concrete EPD",
                    ),
                ),
                gwp_kgco2e=1250.5,
            )
        ],
        audit_records=[],
    )

    app.session_state["assessment_summary"] = summary
    app.session_state["current_page"] = "Results"
    app.run(timeout=30)
    assert not app.exception
    assert app.title[0].value == "Assessment results"

    app.session_state["pending_reviews"] = {
        "2DEF#0|material_class": ReviewRequest(
            kind="material_class",
            target="2DEF#0",
            suggested_value="steel",
            reason="Low confidence material classification",
            confidence=0.45,
        )
    }
    app.session_state["current_page"] = "Review queue"
    app.run(timeout=30)
    assert not app.exception
    assert app.title[0].value == "Review queue"
