import json

from typer.testing import CliRunner

from carbonmatch.cli import (
    _prompt_for_human_review,
    analysis_app,
    app,
)
from carbonmatch.config import cfg
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.orchestrate import (
    AssessmentSummary,
    ManualFactorInput,
    PortionAssessment,
    ReviewRequest,
    WorkflowProgress,
)


def test_cli_displays_ifc_import_tables_and_exports_report(tmp_path):
    output_path = tmp_path / "import-report.json"
    result = CliRunner().invoke(
        app,
        [str(cfg.fixtures_dir / "sydney_office_sample.ifc"), "--out", str(output_path)],
    )

    assert result.exit_code == 0, result.output
    assert "IFC Validation Ladder" in result.output
    assert "In-Scope Elements by IFC Class" in result.output
    assert "Import Failure Modes" in result.output
    assert "Material Portions for IFC Review" in result.output
    assert "GWP" not in result.output

    report = json.loads(output_path.read_text(encoding="utf-8"))
    assert report["failure_modes"]["missing_material"] == 2
    assert len(report["records"]) == 12


def test_cli_reports_rejected_ifc_without_traceback(tmp_path):
    invalid_file = tmp_path / "invalid.txt"
    invalid_file.write_text("not an IFC model", encoding="utf-8")

    result = CliRunner().invoke(app, [str(invalid_file)])

    assert result.exit_code == 1
    assert "IFC import failed:" in result.output


def test_analyze_cli_reports_missing_api_configuration(monkeypatch, tmp_path):
    def fail_assessment(*args, **kwargs):
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")

    monkeypatch.setattr("carbonmatch.cli.run_assessment", fail_assessment)
    result = CliRunner().invoke(analysis_app, [str(tmp_path / "model.ifc")])

    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY is not configured" in result.output


def test_analyze_cli_displays_agent_activity(monkeypatch, tmp_path):
    summary = AssessmentSummary(
        assessment_id="ASM-TEST",
        model_hash="fixture",
        file_name="model.ifc",
        schema_version="IFC4",
        epd_corpus_path="data/epd-index.json",
        epd_record_count=25,
        total_elements=1,
        total_portions=1,
        total_gwp_kgco2e=0.0,
        tier_counts={"1": 0, "2": 0, "3": 0, "4": 0, "unresolved": 1},
        tier_gwp={"1": None, "2": None, "3": None, "4": None},
        cache_stats={"hits": 0, "misses": 1},
        total_tokens_in=120,
        total_tokens_out=30,
        total_cost_usd=0.001,
        intake_steps=[],
        intake_warnings=[],
        excluded_counts={},
        failure_modes={},
        portions=[
            PortionAssessment(
                global_id="element-1",
                portion_index=0,
                ifc_class="IfcWall",
                name="Brick wall",
                container="Ground Floor",
                declared_material="Clay Brick",
                resolved_material="clay_brick",
                material_basis="single",
                quantity_display="1 m3",
                flagged=False,
            )
        ],
        audit_records=[
            {
                "agent": "infer",
                "global_id": "element-1",
                "portion_index": 0,
                "model_id": "claude-opus-5-5",
                "prompt_version": "v1-test",
                "tokens_in": 120,
                "tokens_out": 30,
                "cache_hit": False,
                "decision": {
                    "analogue_ids": ["EPD-TEST-1"],
                    "method": "median",
                    "rationale": "Similar material composition.",
                },
            },
            {
                "agent": "match",
                "global_id": "element-1",
                "portion_index": 0,
                "model_id": "deterministic-rules-v1",
                "prompt_version": "v1-test",
                "tokens_in": 0,
                "tokens_out": 0,
                "cache_hit": False,
                "decision": {
                    "reason": "No exact class match.",
                    "rejected_candidates": [],
                },
            },
        ],
    )
    def fake_assessment(*args, progress_callback, **kwargs):
        assert progress_callback is not None
        progress_callback(
            WorkflowProgress(
                phase="started",
                stage="MATCH",
                target="element-1#0",
                detail="Checking EPD admissibility",
                model_id="deterministic-rules-v1",
            )
        )
        progress_callback(
            WorkflowProgress(
                phase="completed",
                stage="MATCH",
                target="element-1#0",
                detail="Accepted EPD-TEST-1",
                model_id="deterministic-rules-v1",
            )
        )
        progress_callback(
            WorkflowProgress(
                phase="started",
                stage="HUMAN_REVIEW",
                target="element-1#0",
                detail="No admissible analogue EPDs are available",
                model_id="interactive-cli",
            )
        )
        return summary

    monkeypatch.setattr("carbonmatch.cli.run_assessment", fake_assessment)

    result = CliRunner().invoke(
        analysis_app, [str(tmp_path / "model.ifc"), "--debug"]
    )

    assert result.exit_code == 0, result.output
    assert "=== Live analysis progress ===" in result.output
    assert "START MATCH | deterministic-rules-v1" in result.output
    assert "DONE MATCH | deterministic-rules-v1" in result.output
    assert "FLAGGED HUMAN_REVIEW_NEEDED | interactive-cli" in result.output
    assert "START HUMAN_REVIEW" not in result.output
    assert result.output.index("DONE MATCH") < result.output.index("=== CarbonMatchAI Assessment")
    assert "Agent Workflow" in result.output
    assert "Claude inference 1 call(s) [claude-opus-5-5]" in result.output
    assert "deterministic EPD match 1 evaluation(s)" in result.output
    assert "Material Decisions" in result.output
    assert "Debug: Ordered agent and rule trace" not in result.output


def test_missing_epd_uses_a_distinct_manual_factor_prompt(monkeypatch, capsys):
    responses = iter(["m3", "12.5", "Reviewer reference"])
    monkeypatch.setattr(
        "carbonmatch.cli.typer.prompt",
        lambda *args, **kwargs: next(responses),
    )
    monkeypatch.setattr("carbonmatch.cli.typer.confirm", lambda *args, **kwargs: True)

    answer = _prompt_for_human_review(
        ReviewRequest(
            kind="manual_factor",
            target="wall-1#0",
            suggested_value="",
            reason="No admissible EPDs are available.",
            available_units=("m3", "m2"),
        )
    )
    output = capsys.readouterr().out

    assert answer == ManualFactorInput(
        value=12.5,
        unit="m3",
        source="Reviewer reference",
    )
    assert "No admissible EPD found: enter a GWP factor" in output
    assert "Reviewer input" not in output


def test_analyze_cli_passes_selected_epd_corpus(monkeypatch, tmp_path):
    observed = {}

    def fake_assessment(
        ifc_path,
        *,
        epd_path,
        db_path,
        agents_enabled,
        progress_callback,
        human_review_callback,
    ):
        observed["epd_path"] = epd_path
        observed["db_path"] = db_path
        observed["agents_enabled"] = agents_enabled
        observed["progress_callback"] = progress_callback
        observed["human_review_callback"] = human_review_callback is not None
        return AssessmentSummary(
            assessment_id="ASM-TEST",
            model_hash="fixture",
            file_name="model.ifc",
            schema_version="IFC4",
            epd_corpus_path=str(epd_path),
            epd_record_count=1,
            total_elements=0,
            total_portions=0,
            total_gwp_kgco2e=None,
            tier_counts={"1": 0, "2": 0, "3": 0, "4": 0, "unresolved": 0},
            tier_gwp={"1": None, "2": None, "3": None, "4": None},
            cache_stats={"hits": 0, "misses": 0},
            total_tokens_in=0,
            total_tokens_out=0,
            total_cost_usd=0.0,
            intake_steps=[],
            intake_warnings=[],
            excluded_counts={},
            failure_modes={},
            portions=[],
            audit_records=[],
        )

    monkeypatch.setattr("carbonmatch.cli.run_assessment", fake_assessment)
    corpus = tmp_path / "live-corpus.json"
    result = CliRunner().invoke(
        analysis_app,
        [str(tmp_path / "model.ifc"), "--epd-corpus", str(corpus)],
    )

    assert result.exit_code == 0, result.output
    assert observed == {
        "epd_path": corpus,
        "db_path": cfg.db_path,
        "agents_enabled": True,
        "progress_callback": None,
        "human_review_callback": not None,
    }


def test_analyze_cli_prompts_for_low_confidence_material_correction(monkeypatch, tmp_path):
    observed = {}

    def fake_assessment(*args, human_review_callback, **kwargs):
        observed["material"] = human_review_callback(
            ReviewRequest(
                kind="material_class",
                target="wall-1#0",
                suggested_value="unknown_material",
                confidence=0.3,
                reason="Material confidence is below the required threshold.",
            )
        )
        raise RuntimeError("stop after review")

    monkeypatch.setattr("carbonmatch.cli.run_assessment", fake_assessment)
    result = CliRunner().invoke(
        analysis_app,
        [str(tmp_path / "model.ifc")],
        input="concrete_32mpa\ny\n",
    )

    assert result.exit_code == 1
    assert observed["material"] == "concrete_32mpa"
    assert "Confirm material class 'concrete_32mpa'?" in result.output


def test_analyze_cli_reprompts_for_invalid_or_unconfirmed_epd_choice(
    monkeypatch, tmp_path
):
    candidate_ids = ("EPD-1", "EPD-2")
    candidates = tuple(
        EPDRecord(
            epd_id=epd_id,
            name=f"Concrete product {epd_id}",
            material_class="concrete",
            tier_type="product_specific",
            pcr="EN 15804+A2",
            declared_unit="m3",
            modules=["A1", "A2", "A3"],
            gwp_total=100.0,
            valid_until="2030-01-01",
            source="Test source",
        )
        for epd_id in candidate_ids
    )
    observed = {}

    def fake_assessment(*args, human_review_callback, **kwargs):
        observed["selection"] = human_review_callback(
            ReviewRequest(
                kind="analogue_epds",
                target="beam-1#0",
                suggested_value="EPD-1, EPD-2",
                reason="The estimate is below the confidence threshold.",
                confidence=0.4,
                candidates=candidates,
            )
        )
        raise RuntimeError("stop after review")

    monkeypatch.setattr("carbonmatch.cli.run_assessment", fake_assessment)
    result = CliRunner().invoke(
        analysis_app,
        [str(tmp_path / "model.ifc")],
        input="INVALID\nEPD-2\nn\nEPD-1\ny\n",
    )

    assert result.exit_code == 1
    assert observed["selection"] == "EPD-1"
    assert "Choose 1-8 unique IDs from the admissible choices" in result.output
    assert "Confirm EPD selection 'EPD-2'?" in result.output
