# CarbonMatchAI

CarbonMatchAI currently provides a command-line IFC import and review stage. It parses IFC data, reports validation results, extracts elements, materials and quantities, and highlights import failure modes. AI suggestions and carbon calculations are not part of this CLI workflow.

The source specification is [docs/CarbonMatchAI_Technical_Specification_v3.docx](docs/CarbonMatchAI_Technical_Specification_v3.docx).

## Technology

- Python 3.11+
- Pydantic 2
- Pint
- IfcOpenShell
- Typer

## Repository layout

```text
carbonmatch/
  ifc/          intake.py  parse.py  quantities.py  materials.py  evidence.py
  epd/          sources.py  schema.py  index.py  loader.py
  rules/        pcr.py  units.py  modules.py  validity.py  tiers.py
  agents/       loop.py  interpret.py  match.py  infer.py  verify.py  schemas.py
  calc/         gwp.py  intervals.py
  audit/        log.py  models.py
  cache/        store.py
  orchestrate.py
  config.py
  cli.py
tests/
  unit/
  agents/
  e2e/
  fixtures/
data/           generated locally and excluded from version control
scripts/
docs/
```

The `/data/` directory is ignored because it contains generated databases, reports, indexes, and runtime artifacts.

## Installation

Create a virtual environment and install the declared dependencies:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

For development and tests:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
```

Verify the installation:

```bash
.venv/bin/python -m pip check
.venv/bin/python - <<'PY'
import ifcopenshell
print(ifcopenshell.version)
PY
```

## Run IFC import and review

Parse the included Australian office fixture:

```bash
.venv/bin/python -m carbonmatch.cli \
  tests/fixtures/sydney_office_sample.ifc \
  --out data/sample_report.json
```

The terminal shows the IFC validation ladder, element counts by class, import failure-mode counts, excluded entities, and material portions with their quantity sources and warnings. Use `--out` to save the complete IFC import report as JSON. This command does not create an audit database or calculate GWP.

## Configuration

The IFC CLI reads `CARBONMATCH_MAX_IFC_MB` to set the maximum accepted input size (default: `500` MB). Other model, confidence, and database settings belong to later pipeline stages, not this CLI import flow.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CARBONMATCH_MAX_IFC_MB` | `500` | Maximum accepted IFC file size |

## Testing

Run the complete suite:

```bash
.venv/bin/python -m pytest -v
```

Run coverage:

```bash
.venv/bin/python -m pytest --cov=carbonmatch --cov-report=term-missing
```

Run lint:

```bash
.venv/bin/ruff check carbonmatch tests scripts
```

The test layout separates:

- `tests/unit/` for deterministic rules and calculations.
- `tests/agents/` for fixture-driven agent behavior.
- `tests/e2e/` for whole-model assessments.
- `tests/fixtures/` for the IFC, EPD, and NABERS test data.

## Scripts and generated data

Data fetch/build utilities are under `scripts/`:

- `scripts/fetch_epd_australasia.py`
- `scripts/fetch_ec3.py`
- `scripts/build_index.py`

Generated indexes, reports, SQLite databases, virtual environments, caches, and other runtime artifacts belong outside version control and under the ignored `/data/` directory.

## Implementation status

The current CLI implements IFC intake and validation, STEP parsing, quantity/material evidence extraction, and review-oriented terminal/JSON reporting. Matching, estimation, audit workflow, and carbon calculation are outside this IFC-only CLI stage.

If a real IFC contains constructs unsupported by the custom fixtures/parser, intake may fall back to warnings or unresolved quantities rather than inventing values. Technical review should be used for unresolved and low-confidence material portions.
