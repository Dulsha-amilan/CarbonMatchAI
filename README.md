# CarbonMatchAI

CarbonMatchAI is a Python implementation of the technical specification for agent-assisted upfront embodied-carbon assessment of IFC/BIM models. It follows the determinism boundary in the specification:

- AI agents interpret evidence and make admissibility/analogue decisions.
- Deterministic code performs unit conversion, PCR/admissibility checks, GWP arithmetic, tier assignment, intervals, totals, and verification limits.
- Agent responses are validated so they cannot emit numeric carbon-impact fields.
- Results include a traceable audit record and data-quality tier for each material portion.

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

## Run an assessment

### CLI

Assess the included Australian office fixture:

```bash
.venv/bin/python -m carbonmatch.cli \
  tests/fixtures/sydney_office_sample.ifc \
  --out data/sample_report.json
```

The command writes the full JSON report when `--out` is supplied.

## Presentation placeholder mode

The Interpretation, Matching, Inference, and Verification agents are Python placeholders for the presentation build. They do not call an external model or search for real EPD matches.

- Interpretation returns `unknown_material` with confidence `0.0`.
- Matching returns no admissible EPD.
- Inference returns no analogue result.
- Verification flags assessed portions with a placeholder review reason.

IFC parsing and quantity/material display remain implemented. AI suggestions are disabled. The initial presentation reports all portions for reviewer material checking and does not calculate or display a total GWP.

## Configuration

Key environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `CARBONMATCH_MODEL_INTERPRET` | `claude-haiku-5-5` | Interpretation model |
| `CARBONMATCH_MODEL_MATCH` | `claude-sonnet-5-5` | Matching model |
| `CARBONMATCH_MODEL_INFER` | `claude-opus-5-5` | Estimation model |
| `CARBONMATCH_MODEL_VERIFY` | `claude-haiku-5-5` | Verification model |
| `CARBONMATCH_MAX_TURNS` | `8` | Maximum agent turns |
| `CARBONMATCH_MAX_PROJECT_TOKENS` | `500000` | Project token budget |
| `CARBONMATCH_MAX_TOOL_FAILURES` | `2` | Consecutive tool-failure limit |
| `CARBONMATCH_CONFIDENCE_THRESHOLD` | `0.70` | Tier 3 confidence threshold |
| `CARBONMATCH_INTERPRET_CONFIDENCE` | `0.65` | Material interpretation threshold |
| `CARBONMATCH_MAX_IFC_MB` | `500` | Maximum accepted IFC file size |
| `CARBONMATCH_DB_PATH` | `data/carbonmatch.db` | SQLite audit database path |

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

The implementation includes IFC intake and validation, STEP parsing, quantity/material evidence models, admissibility and tier rules, a cache, deterministic GWP calculation, audit logging, an agent tool loop, and a CLI.

If a real IFC contains constructs unsupported by the custom fixtures/parser, intake may fall back to warnings or unresolved quantities rather than inventing values. Technical review should be used for unresolved and low-confidence material portions.
