import json

from typer.testing import CliRunner

from carbonmatch.cli import analysis_app, app
from carbonmatch.config import cfg
from carbonmatch.orchestrate import AssessmentSummary, PortionAssessment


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
    monkeypatch.setattr("carbonmatch.cli.run_assessment", lambda *args, **kwargs: summary)

    result = CliRunner().invoke(
        analysis_app, [str(tmp_path / "model.ifc"), "--debug"]
    )

    assert result.exit_code == 0, result.output
    assert "Agent Workflow" in result.output
    assert "Claude inference 1 call(s) [claude-opus-5-5]" in result.output
    assert "deterministic EPD match 1 evaluation(s)" in result.output
    assert "Material Decisions" in result.output
    assert "Debug: Ordered agent and rule trace" in result.output
    assert "Purpose: Select admissible analogue EPD IDs" in result.output
    assert '"EPD-TEST-1"' in result.output
    assert "cache hit: False" in result.output
    assert "Material class: clay_brick" in result.output
    assert "normalized from declared IFC material 'Clay Brick'" in result.output
