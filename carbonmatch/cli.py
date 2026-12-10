"""Command-line IFC import and review interface."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from carbonmatch.ifc import ElementRecord, import_ifc
from carbonmatch.orchestrate import PortionAssessment, run_assessment

app = typer.Typer(help="CarbonMatchAI: Agentic AI for upfront carbon assessment from BIM models.")
analysis_app = typer.Typer(help="Run an agent-assisted material assessment.")
console = Console()


@app.command()
def assess(
    ifc_file: Path = typer.Argument(  # noqa: B008
        ...,
        help="Path to the .ifc model file.",
    ),
    out_json: Path | None = typer.Option(  # noqa: B008
        None,
        "--out",
        "-o",
        help="Optional path to write full JSON assessment report.",
    ),
) -> None:
    """Parse an IFC file and display its contents for technical review."""
    try:
        report = import_ifc(ifc_file)
    except ValueError as exc:
        typer.secho(f"IFC import failed: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    intake = report.intake
    typer.secho(f"\n=== CarbonMatchAI IFC Import: {intake['file_name']} ===", fg=typer.colors.CYAN, bold=True)
    summary_table = Table(title="IFC Import Summary", show_header=True, header_style="bold cyan")
    summary_table.add_column("Item")
    summary_table.add_column("Value")
    summary_table.add_row("Schema", str(intake["schema"]))
    summary_table.add_row("File size", f"{intake['file_size_bytes']:,} bytes")
    summary_table.add_row("SHA-256", str(intake["model_hash"]))
    summary_table.add_row("In-scope elements", str(report.total_elements))
    summary_table.add_row("Material portions", str(report.total_portions))
    summary_table.add_row("AI suggestions", "Disabled")
    console.print(summary_table)

    validation_table = Table(title="IFC Validation Ladder", show_header=True, header_style="bold cyan")
    validation_table.add_column("#", justify="right")
    validation_table.add_column("Check")
    validation_table.add_column("Status")
    validation_table.add_column("Details")
    for step in intake["steps"]:
        status = str(step["status"]).upper()
        style = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}.get(status, "white")
        validation_table.add_row(str(step["order"]), step["check"], f"[{style}]{status}[/{style}]", step["detail"])
    console.print(validation_table)

    class_elements: dict[str, set[str]] = {}
    for record in report.records:
        class_elements.setdefault(record.ifc_class, set()).add(record.global_id)
    class_table = Table(title="In-Scope Elements by IFC Class", show_header=True, header_style="bold cyan")
    class_table.add_column("IFC class")
    class_table.add_column("Element count", justify="right")
    for ifc_class, element_ids in sorted(class_elements.items()):
        class_table.add_row(ifc_class, str(len(element_ids)))
    console.print(class_table)

    failure_table = Table(title="Import Failure Modes", show_header=True, header_style="bold yellow")
    failure_table.add_column("Failure mode")
    failure_table.add_column("Count", justify="right")
    for failure, count in sorted(report.failure_modes.items()):
        failure_table.add_row(failure.replace("_", " ").capitalize(), str(count))
    console.print(failure_table)

    excluded_table = Table(title="Excluded IFC Entities", show_header=True, header_style="bold")
    excluded_table.add_column("IFC class")
    excluded_table.add_column("Count", justify="right")
    for ifc_class, count in sorted(report.excluded_counts.items()):
        excluded_table.add_row(ifc_class, str(count))
    console.print(excluded_table)

    portions_table = Table(title="Material Portions for IFC Review", show_header=True, header_style="bold yellow")
    portions_table.add_column("Global ID", style="cyan", no_wrap=True)
    portions_table.add_column("Portion", justify="right")
    portions_table.add_column("IFC class")
    portions_table.add_column("Name")
    portions_table.add_column("Declared material")
    portions_table.add_column("Material basis")
    portions_table.add_column("Quantities (source; net/gross)")
    portions_table.add_column("IFC warnings / review")
    for record in report.records:
        portions_table.add_row(
            record.global_id,
            str(record.portion_index),
            record.ifc_class,
            record.evidence.name or "-",
            record.declared_material or "-",
            record.material_basis,
            _format_quantities(record),
            "\n".join(record.warnings) or _material_review_note(record),
        )
    console.print(portions_table)

    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        typer.echo(f"\nSaved full report to {out_json}")


@analysis_app.command()
def analyze(
    ifc_file: Path = typer.Argument(  # noqa: B008
        ...,
        help="Path to the .ifc model file.",
    ),
    out_json: Path | None = typer.Option(  # noqa: B008
        None,
        "--out",
        "-o",
        help="Optional path to write the assessment report.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Print ordered agent purposes, results, model metadata, and token usage.",
    ),
) -> None:
    """Run material interpretation, EPD matching, inference, and verification."""
    try:
        summary = run_assessment(ifc_file, agents_enabled=True)
    except (RuntimeError, ValueError) as exc:
        typer.secho(f"Assessment failed: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.secho(f"\n=== CarbonMatchAI Assessment: {summary.file_name} ===", fg=typer.colors.CYAN, bold=True)
    table = Table(title="Assessment Summary", show_header=True, header_style="bold cyan")
    table.add_column("Item")
    table.add_column("Value")
    table.add_row("Elements", str(summary.total_elements))
    table.add_row("Material portions", str(summary.total_portions))
    total_gwp = (
        str(summary.total_gwp_kgco2e)
        if summary.total_gwp_kgco2e is not None
        else "unavailable"
    )
    table.add_row("Resolved GWP (kgCO2e)", total_gwp)
    table.add_row("Unresolved portions", str(summary.tier_counts["unresolved"]))
    table.add_row("Review flags", str(sum(1 for portion in summary.portions if portion.flagged)))
    table.add_row("Claude tokens (in / out)", f"{summary.total_tokens_in} / {summary.total_tokens_out}")
    table.add_row("Estimated API cost (USD)", f"{summary.total_cost_usd:.6f}")
    console.print(table)
    _print_workflow_summary(summary.audit_records)
    _print_agent_activity(summary.audit_records)
    _print_material_decisions(summary.portions)
    if debug:
        _print_debug_trace(summary.audit_records, summary.portions)

    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
        typer.echo(f"\nSaved assessment report to {out_json}")


def _print_debug_trace(
    audit_records: list[dict[str, Any]],
    portions: list[PortionAssessment],
) -> None:
    purposes = {
        "interpret": (
            "Infer a material class from IFC evidence when the declared material is "
            "missing or generic."
        ),
        "match": (
            "Apply deterministic PCR, unit, module, and validity checks to exact-class "
            "EPDs; do not make a language-model call."
        ),
        "infer": (
            "Select admissible analogue EPD IDs and a derivation method after no exact "
            "admissible EPD is found."
        ),
        "orchestrator": (
            "Assign a deterministic national default when no admissible EPD or reliable "
            "analogue produced a factor."
        ),
        "verify": (
            "Review final assignments and flag unresolved, Tier 4, or proxy elements."
        ),
    }
    portions_by_key = {
        (portion.global_id, portion.portion_index): portion for portion in portions
    }
    interpretations_by_key = {
        (record["global_id"], record["portion_index"]): record["decision"]
        for record in audit_records
        if record["agent"] == "interpret"
    }
    typer.echo("\n=== Debug: Ordered agent and rule trace ===")
    for index, record in enumerate(audit_records, start=1):
        agent = record["agent"]
        global_id = record["global_id"]
        target = (
            "assessment-wide"
            if global_id == "*"
            else f"{global_id}#{record['portion_index']}"
        )
        typer.echo(
            f"\n[{index}] {agent.upper()} | {record['model_id']} | target: {target}"
        )
        typer.echo(f"Purpose: {purposes.get(agent, 'Record an assessment decision.')}")
        typer.echo(
            f"Prompt: {record['prompt_version']} | "
            f"tokens in/out: {record['tokens_in']}/{record['tokens_out']} | "
            f"cache hit: {record['cache_hit']}"
        )
        if agent in {"match", "infer"}:
            portion = portions_by_key.get((global_id, record["portion_index"]))
            if portion:
                if portion.declared_material:
                    origin = (
                        f"normalized from declared IFC material "
                        f"{portion.declared_material!r}"
                    )
                else:
                    interpretation = interpretations_by_key.get(
                        (global_id, record["portion_index"])
                    )
                    confidence = (
                        f", confidence {interpretation['confidence']:.2f}"
                        if interpretation
                        else ""
                    )
                    origin = f"from material interpretation{confidence}"
                typer.echo(
                    f"Material class: {portion.resolved_material} ({origin})"
                )
        typer.echo("Decision:")
        typer.echo(json.dumps(record["decision"], indent=2, ensure_ascii=False))


def _print_workflow_summary(audit_records: list[dict[str, Any]]) -> None:
    counts: dict[str, int] = {}
    calls: dict[str, int] = {}
    models: dict[str, set[str]] = {}
    for record in audit_records:
        agent = record["agent"]
        counts[agent] = counts.get(agent, 0) + 1
        if record["model_id"].startswith("claude-"):
            models.setdefault(agent, set()).add(record["model_id"])
        if record["tokens_in"] or record["tokens_out"]:
            calls[agent] = calls.get(agent, 0) + 1
    interpret_models = ", ".join(sorted(models.get("interpret", set())))
    infer_models = ", ".join(sorted(models.get("infer", set())))
    typer.echo(
        "Workflow complete: "
        f"Claude interpretation {calls.get('interpret', 0)} call(s)"
        f"{f' [{interpret_models}]' if interpret_models else ''}; "
        f"deterministic EPD match {counts.get('match', 0)} evaluation(s); "
        f"Claude inference {calls.get('infer', 0)} call(s)"
        f"{f' [{infer_models}]' if infer_models else ''}; "
        f"deterministic verification {counts.get('verify', 0)} run(s)."
    )


def _print_agent_activity(audit_records: list[dict[str, Any]]) -> None:
    labels = {
        "interpret": "Material interpretation",
        "match": "EPD admissibility checks",
        "infer": "Analogue inference",
        "verify": "Assessment verification",
    }
    table = Table(title="Agent Workflow", show_header=True, header_style="bold cyan")
    table.add_column("Step")
    table.add_column("Evaluations", justify="right")
    table.add_column("Claude calls", justify="right")
    table.add_column("Tokens in / out", justify="right")
    table.add_column("Engine / rules")

    for agent, label in labels.items():
        records = [record for record in audit_records if record["agent"] == agent]
        if not records:
            continue
        api_calls = sum(
            1 for record in records if record["tokens_in"] or record["tokens_out"]
        )
        tokens_in = sum(record["tokens_in"] for record in records)
        tokens_out = sum(record["tokens_out"] for record in records)
        engines = ", ".join(dict.fromkeys(record["model_id"] for record in records))
        table.add_row(
            label,
            str(len(records)),
            str(api_calls),
            f"{tokens_in:,} / {tokens_out:,}",
            engines,
        )
    console.print(table)


def _print_material_decisions(portions: list[PortionAssessment]) -> None:
    table = Table(title="Material Decisions", show_header=True, header_style="bold cyan")
    table.add_column("Element")
    table.add_column("Portion", justify="right")
    table.add_column("Resolved material")
    table.add_column("Factor basis")
    table.add_column("Tier", justify="right")
    table.add_column("GWP kgCO2e", justify="right")
    table.add_column("Review")
    for portion in portions:
        factor = portion.assigned_factor
        basis_data = factor.basis.model_dump() if factor else {}
        factor_basis = (
            basis_data.get("epd_id")
            or ", ".join(basis_data.get("analogue_ids", []))
            or basis_data.get("source")
            or "unresolved"
        )
        table.add_row(
            portion.name or portion.global_id,
            str(portion.portion_index),
            portion.resolved_material,
            factor_basis,
            str(factor.tier) if factor else "-",
            f"{portion.gwp_kgco2e:,.3f}" if portion.gwp_kgco2e is not None else "-",
            "REVIEW" if portion.flagged else "ok",
        )
    console.print(table)


def _format_quantities(record: ElementRecord) -> str:
    if not record.quantities:
        return "No usable quantity"
    return "; ".join(
        f"{kind}: {quantity.value:.3g} {quantity.unit} "
        f"({quantity.source}; {quantity.net_or_gross})"
        for kind, quantity in sorted(record.quantities.items())
    )


def _material_review_note(record: ElementRecord) -> str:
    if record.declared_material:
        return "Declared IFC material; AI suggestions disabled"
    return "Material missing or generic; AI suggestions disabled, reviewer check"


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "analyze":
        sys.argv.pop(1)
        analysis_app()
    else:
        app()
