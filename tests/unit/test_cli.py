import json

from typer.testing import CliRunner

from carbonmatch.cli import app
from carbonmatch.config import cfg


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
