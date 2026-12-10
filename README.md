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

## Run a CLI assessment

The assessment command enables Claude-backed interpretation and analogue selection.
Before using it, revoke the API key shared in chat and create a replacement. Copy
`.env.example` to `.env`, then set the replacement as `ANTHROPIC_API_KEY`. The local
`.env` file is excluded from Git; it is not encrypted, so protect the file and machine.

```bash
python -m carbonmatch.cli analyze \
  tests/fixtures/sydney_office_sample.ifc \
  --out data/assessment_report.json \
  --debug
```

Declared materials go through deterministic EPD admissibility checks. Missing or
generic material evidence is sent to Claude for interpretation; analogue EPD
selection runs only when no admissible exact-class EPD exists. Claude receives
IFC evidence and candidate EPD metadata, but not EPD GWP values. Factor derivation,
confidence intervals, and element calculations remain deterministic. Low-confidence
or unresolved portions are flagged for technical review.
Use `--debug` to print the ordered audit trace, including why each agent or rule
ran, the decision returned, model and prompt identifiers, token usage, and cache
status. Raw prompts and API keys are never printed.

## Configuration

The import command reads `CARBONMATCH_MAX_IFC_MB` to set the maximum accepted input size.
The assessment command also reads model and confidence settings from the environment.

| Variable | Default | Purpose |
| --- | --- | --- |
| `CARBONMATCH_MAX_IFC_MB` | `500` | Maximum accepted IFC file size |
| `ANTHROPIC_API_KEY` | unset | Required for `analyze`; load from local `.env` |
| `CARBONMATCH_MODEL_INTERPRET` | `claude-haiku-5-5` | Material interpretation model |
| `CARBONMATCH_MODEL_INFER` | `claude-opus-5-5` | Analogue selection model |
| `CARBONMATCH_INTERPRET_CONFIDENCE` | `0.65` | Minimum material interpretation confidence |
| `CARBONMATCH_CONFIDENCE_THRESHOLD` | `0.70` | Minimum factor estimation confidence |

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

The CLI provides both IFC-only import/review (`assess`) and agent-assisted assessment
(`analyze`). Assessment reports include material decisions, deterministic factor
calculations, audit records, cache statistics, and review flags.

If a real IFC contains constructs unsupported by the custom fixtures/parser, intake may fall back to warnings or unresolved quantities rather than inventing values. Technical review should be used for unresolved and low-confidence material portions.
