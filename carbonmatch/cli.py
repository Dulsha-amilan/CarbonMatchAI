"""Command-line IFC import and review interface."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from carbonmatch.ifc import ElementRecord, import_ifc

app = typer.Typer(help="CarbonMatchAI: Agentic AI for upfront carbon assessment from BIM models.")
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
    app()
