"""Command-line interface for CarbonMatchAI (Section 8.1: Typer first, then FastAPI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from carbonmatch.config import cfg
from carbonmatch.orchestrate import run_assessment

app = typer.Typer(help="CarbonMatchAI: Agentic AI for upfront carbon assessment from BIM models.")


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
    typer.echo(f"Model:      {summary.file_name} ({summary.schema_version})")
    typer.echo(f"Elements:   {summary.total_elements} -> Material Portions: {summary.total_portions}")
    typer.secho(f"Total GWP:  {summary.total_gwp_kgco2e:,.2f} kgCO2e ({summary.total_gwp_kgco2e / 1000:,.2f} tCO2e)", fg=typer.colors.GREEN, bold=True)
    typer.echo(f"Tiers:      {summary.tier_counts}")
    typer.echo(f"Cache:      hits={summary.cache_stats['hits']}, misses={summary.cache_stats['misses']}")
    typer.echo(f"Tokens/Cost:{summary.total_tokens_in} in / {summary.total_tokens_out} out (${summary.total_cost_usd:.5f} USD)")

    flagged = [p for p in summary.portions if p.flagged]
    if flagged:
        typer.secho(f"\nFlagged for Technical Review ({len(flagged)}):", fg=typer.colors.YELLOW, bold=True)
        for p in flagged:
            typer.echo(f"  - [{p.ifc_class}] {p.name} ({p.resolved_material}): {p.flag_reason}")

    if out_json:
        out_json.write_text(summary.model_dump_json(indent=2), encoding="utf-8")
        typer.echo(f"\nSaved full report to {out_json}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind host"),
    port: int = typer.Option(8000, help="Bind port"),
) -> None:
    """Launch the CarbonMatchAI interactive web demo."""
    import uvicorn

    uvicorn.run("carbonmatch.web:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
