"""Command-line interface for CarbonMatchAI (Section 8.1: Typer first, then FastAPI)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.table import Table
from rich.console import Console

from carbonmatch.config import cfg
from carbonmatch.orchestrate import run_assessment

app = typer.Typer(help="CarbonMatchAI: Agentic AI for upfront carbon assessment from BIM models.")
console = Console()


@app.command()
def assess(
    ifc_file: Path = typer.Argument(
        ...,
        help="Path to the .ifc model file.",
    ),
    out_json: Optional[Path] = typer.Option(
        None,
        "--out",
        "-o",
        help="Optional path to write full JSON assessment report.",
    ),
) -> None:
    """Run an end-to-end upfront carbon assessment on an IFC file."""
    summary = run_assessment(ifc_file, db_path=cfg.db_path)

    typer.secho(f"\n=== CarbonMatchAI Assessment: {summary.assessment_id} ===", fg=typer.colors.CYAN, bold=True)
    summary_table = Table(title="Assessment Summary", show_header=True, header_style="bold cyan")
    summary_table.add_column("Item")
    summary_table.add_column("Value")
    summary_table.add_row("IFC model", f"{summary.file_name} ({summary.schema_version})")
    summary_table.add_row("In-scope elements", str(summary.total_elements))
    summary_table.add_row("Material portions", str(summary.total_portions))
    summary_table.add_row("AI suggestions", "Disabled")
    summary_table.add_row("GWP", "Not calculated - IFC review only")
    summary_table.add_row("Unresolved portions", str(summary.tier_counts["unresolved"]))
    console.print(summary_table)

    portions_table = Table(title="IFC Material Portions for Technical Review", show_header=True, header_style="bold yellow")
    portions_table.add_column("Element", style="cyan", no_wrap=True)
    portions_table.add_column("IFC name")
    portions_table.add_column("Declared material")
    portions_table.add_column("Quantity")
    portions_table.add_column("Review")
    for portion in summary.portions:
        portions_table.add_row(
            portion.ifc_class,
            portion.name or "-",
            portion.declared_material or "-",
            portion.quantity_display,
            portion.flag_reason or "-",
        )
    console.print(portions_table)

    if out_json:
        out_json.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
        typer.echo(f"\nSaved full report to {out_json}")

if __name__ == "__main__":
    app()
