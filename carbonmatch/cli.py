"""Command-line IFC import and review interface."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from carbonmatch.config import cfg
from carbonmatch.ifc import ElementRecord, import_ifc
from carbonmatch.orchestrate import (
    ManualFactorInput,
    PortionAssessment,
    ReviewRequest,
    WorkflowProgress,
    run_assessment,
)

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
    epd_corpus: Path | None = typer.Option(  # noqa: B008
        None,
        "--epd-corpus",
        help="EPD corpus JSON to use; defaults to data/epd-index.json when present.",
    ),
    debug: bool = typer.Option(
        False,
        "--debug",
        help="Print live progress during analysis.",
    ),
) -> None:
    """Run material interpretation, EPD matching, inference, and verification."""
    if debug:
        typer.echo("=== Live analysis progress ===")
    try:
        summary = run_assessment(
            ifc_file,
            epd_path=epd_corpus,
            db_path=cfg.db_path,
            agents_enabled=True,
            progress_callback=_print_live_progress if debug else None,
            human_review_callback=_prompt_for_human_review,
        )
    except (RuntimeError, ValueError) as exc:
        typer.secho(f"Assessment failed: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc

    typer.secho(f"\n=== CarbonMatchAI Assessment: {summary.file_name} ===", fg=typer.colors.CYAN, bold=True)
    table = Table(title="Assessment Summary", show_header=True, header_style="bold cyan")
    table.add_column("Item")
    table.add_column("Value")
    table.add_row("Elements", str(summary.total_elements))
    table.add_row("Material portions", str(summary.total_portions))
    table.add_row("EPD records", str(summary.epd_record_count))
    table.add_row("EPD corpus", summary.epd_corpus_path)
    total_gwp = (
        str(summary.total_gwp_kgco2e)
        if summary.total_gwp_kgco2e is not None
        else "unavailable"
    )
    table.add_row("Resolved GWP (kgCO2e)", total_gwp)
    table.add_row("Unresolved portions", str(summary.tier_counts["unresolved"]))
    table.add_row("Review flags", str(sum(1 for portion in summary.portions if portion.flagged)))
    table.add_row(
        "User-supplied factors",
        str(summary.tier_counts.get("user_supplied", 0)),
    )
    table.add_row("Claude tokens (in / out)", f"{summary.total_tokens_in} / {summary.total_tokens_out}")
    table.add_row("Estimated API cost (USD)", f"{summary.total_cost_usd:.6f}")
    console.print(table)
    _print_workflow_summary(summary.audit_records)
    _print_agent_activity(summary.audit_records)
    _print_material_decisions(summary.portions)
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
        typer.echo(f"\nSaved assessment report to {out_json}")


def _print_live_progress(event: WorkflowProgress) -> None:
    if event.stage == "HUMAN_REVIEW" and event.phase == "started":
        label = "FLAGGED HUMAN_REVIEW_NEEDED"
    else:
        status = "START" if event.phase == "started" else "DONE"
        label = f"{status} {event.stage}"
    model = f" | {event.model_id}" if event.model_id else ""
    line = (
        f"{label}{model} | target: {event.target} | {event.detail}"
    )
    if event.phase == "completed" and event.model_id:
        line += (
            f" | tokens in/out: {event.tokens_in}/{event.tokens_out}"
            f" | cache hit: {event.cache_hit}"
        )
    typer.echo(line)


def _prompt_for_human_review(
    request: ReviewRequest,
) -> str | ManualFactorInput | None:
    if request.kind == "manual_factor":
        typer.echo("\n=== No admissible EPD found: enter a GWP factor ===")
        typer.echo(request.reason)
        if request.available_quantities:
            typer.echo(
                "Available IFC quantities: " + "; ".join(request.available_quantities)
            )
        if not request.available_units:
            typer.echo(
                "No usable IFC quantity is available, so a manual factor cannot "
                "be applied."
            )
            return None

        while True:
            if len(request.available_units) == 1:
                unit = request.available_units[0]
            else:
                typer.echo(
                    "Available factor units: " + ", ".join(request.available_units)
                )
                unit = typer.prompt(
                    "Factor unit (or 'skip' to leave unresolved)",
                    default=request.available_units[0],
                ).strip()
                if unit.casefold() == "skip":
                    return None
                if unit not in request.available_units:
                    typer.echo("Choose one of the available units.")
                    continue

            response = typer.prompt(
                f"GWP factor in kgCO2e per {unit} (or 'skip' to leave unresolved)"
            ).strip()
            if response.casefold() == "skip":
                return None
            try:
                value = float(response)
            except ValueError:
                typer.echo("Enter a numeric GWP factor or 'skip'.")
                continue
            if not math.isfinite(value):
                typer.echo("Enter a finite numeric GWP factor.")
                continue

            source = typer.prompt("Source/reference (optional)", default="").strip()
            if typer.confirm(
                f"Use {value:g} kgCO2e per {unit} for this calculation?",
                default=True,
            ):
                return ManualFactorInput(
                    value=value,
                    unit=unit,
                    source=source or None,
                )

    typer.echo(f"\n=== Reviewer input: {request.target} ===")
    typer.echo(request.reason)
    if request.confidence is not None:
        typer.echo(f"Confidence: {request.confidence:.2f}")

    if request.kind == "material_class":
        typer.echo(f"Suggested material class: {request.suggested_value}")
        suggested = request.suggested_value
        while True:
            response = typer.prompt(
                "Material class (press Enter to accept the suggestion, or type a correction; "
                "enter 'skip' to leave unresolved)",
                default=suggested,
            ).strip()
            if response.casefold() == "skip":
                return None
            if not response:
                typer.echo("Enter a material class or 'skip'.")
                continue
            if typer.confirm(f"Confirm material class '{response}'?", default=True):
                return response
            suggested = response

    if not request.candidates:
        typer.echo(
            "No admissible EPD records are available in the loaded corpus; "
            "this element will remain flagged for review."
        )
        return None

    allowed_ids = {candidate.epd_id for candidate in request.candidates}
    typer.echo(f"Suggested EPD IDs: {request.suggested_value}")
    typer.echo("Admissible EPD choices from the loaded corpus:")
    for candidate in request.candidates:
        typer.echo(
            f"  {candidate.epd_id}: {candidate.name} | {candidate.material_class} | "
            f"{candidate.tier_type} | {candidate.declared_unit} | "
            f"modules {', '.join(candidate.modules)} | valid until {candidate.valid_until} | "
            f"GWP {candidate.gwp_total:g} | {candidate.source} ({candidate.country})"
        )

    suggested = request.suggested_value
    while True:
        response = typer.prompt(
            "Choose comma-separated EPD IDs (Enter accepts the suggestion; 'skip' leaves "
            "the element unresolved)",
            default=suggested,
        ).strip()
        if response.casefold() == "skip":
            return None
        selected_ids = [epd_id.strip() for epd_id in response.split(",") if epd_id.strip()]
        if (
            not selected_ids
            or len(selected_ids) > 8
            or len(selected_ids) != len(set(selected_ids))
            or not set(selected_ids).issubset(allowed_ids)
        ):
            typer.echo("Choose 1-8 unique IDs from the admissible choices shown above.")
            suggested = response
            continue
        confirmed = ", ".join(selected_ids)
        if typer.confirm(f"Confirm EPD selection '{confirmed}'?", default=True):
            return confirmed
        suggested = confirmed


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
        "human_review": "Human review decisions",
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
            or (
                "User-supplied"
                if basis_data.get("kind") == "user_supplied"
                else "unresolved"
            )
        )
        table.add_row(
            portion.name or portion.global_id,
            str(portion.portion_index),
            portion.resolved_material,
            factor_basis,
            (
                str(factor.tier)
                if factor and factor.tier is not None
                else "User-supplied"
                if factor
                else "-"
            ),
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
