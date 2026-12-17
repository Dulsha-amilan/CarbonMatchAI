# CarbonMatchAI

CarbonMatchAI provides CLI workflows and a Streamlit review interface. `assess`
parses and reviews IFC data without AI suggestions; `analyze` and the GUI run
agent-assisted material interpretation, EPD matching, and carbon assessment.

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

## Refresh the EPD corpus

The assessment uses `data/epd-index.json` automatically when it exists; otherwise
it uses the bundled demo corpus. Refresh supported public sources and build the
local index with:

```powershell
.\.venv\Scripts\python.exe scripts\refresh_epds.py
```

By default this crawls up to 10 EPD Australasia search results and fetches up to 25
valid ÖKOBAUDAT records for `Transportbeton`. To fetch a specific EPD Australasia
product page instead of crawling search results:

```powershell
.\.venv\Scripts\python.exe scripts\refresh_epds.py `
  --sources epd-australasia `
  --product-url https://epd-australasia.com/epd/adbri-futurecrete-zero/
```

The refresh command normalizes fetched records and merges them into
`data/epd-index.json`. You can also pass a corpus explicitly using
`analyze --epd-corpus path\to\corpus.json`. The bundled fixture is only included
when explicitly requested with `--include-fixtures`. Review each source's license
and data-use terms before bulk retrieval or production use. EPD Australasia
extraction is based on public product-page PDFs and may omit records whose
required fields cannot be parsed; review the generated warnings/errors report.
EC3 ingestion is not enabled yet.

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

## Run the Streamlit GUI

Set `ANTHROPIC_API_KEY` in the local `.env`, then launch:

```bash
streamlit run carbonmatch/gui.py
```

The GUI separates IFC assessment, execution logs, reviewer queues, and results.
It withholds all element and total GWP calculations until each required material
and factor decision is resolved. Exact admissible matches count as resolved;
low-confidence and missing-factor cases must be completed in the review queue.
If any required review is deferred, no partial GWP values are shown.

The **EPD Library** page browses records stored in SQLite by corpus, EPD ID,
product name, material class, country, and source. It provides a live refresh
action for the currently supported EPD Australasia and ÖKOBAUDAT sources.
Refresh output builds `data/epd-index.json` and saves its normalized records to
SQLite. EC3 refresh is not available until API credentials and request rules are
configured.

GUI workspaces, uploaded IFC files, review decisions, proxy approvals,
execution events, agent audit records, and decision-cache entries are persisted
in SQLite. The default database is `data/carbonmatch.db`; set
`CARBONMATCH_DB_PATH` to use another location. Workspace IDs in the page URL
allow reopening a saved workspace, and the sidebar lists existing workspaces.
EPD corpora are stored as complete JSON plus normalized queryable records in
`epd_corpora` and `epd_records`; GUI workspaces link their active corpus through
`workspace_epd_corpora`. CLI assessments also persist the loaded corpus when
`db_path` is enabled.
The database is local but not encrypted; protect it with normal filesystem
permissions and include it in backups as appropriate.

Every material is interpreted from its IFC evidence, including declared materials.
EPD admissibility checks are deterministic; analogue EPD selection runs only when
no admissible exact-class EPD exists. Claude receives IFC evidence and candidate
EPD metadata, but not EPD GWP values. Factor derivation,
confidence intervals, and element calculations remain deterministic. Low-confidence
or unresolved portions are flagged for technical review.

During `analyze`, every element is interpreted. If material confidence is below the
configured threshold, the CLI asks for a material confirmation or correction, or
lets the user defer the element for review. If an analogue estimate is below its
confidence threshold, the CLI permits choosing only from admissible EPDs in the
loaded corpus; it recalculates confidence and leaves the element flagged if the
threshold still is not met. These prompts are part of `analyze` and require an
interactive terminal when a review decision is needed.
If no admissible EPD or analogue exists, `analyze` asks for a separate
user-supplied GWP factor and unit (with an optional source). The supplied factor
is included in the calculation and total, reported outside the EPD tiers, and
flagged for technical review. Skipping it, or having no usable IFC quantity,
leaves the portion unresolved.
Use `--debug` to print concise progress lines as stages run; human-review needs
are labeled `FLAGGED HUMAN_REVIEW_NEEDED`. Raw prompts, detailed agent traces,
and API keys are not printed.
The assessment summary displays the corpus path and number of EPD records loaded,
so you can verify that the refreshed data is being used.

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
- `scripts/fetch_oekobaudat.py`
- `scripts/refresh_epds.py`
- `scripts/build_index.py`

Generated indexes, reports, SQLite databases, virtual environments, caches, and other runtime artifacts belong outside version control and under the ignored `/data/` directory.

## Implementation status

The CLI provides both IFC-only import/review (`assess`) and agent-assisted assessment
(`analyze`). Assessment reports include material decisions, deterministic factor
calculations, audit records, cache statistics, and review flags.

If a real IFC contains constructs unsupported by the custom fixtures/parser, intake may fall back to warnings or unresolved quantities rather than inventing values. Technical review should be used for unresolved and low-confidence material portions.
