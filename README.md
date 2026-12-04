# CarbonMatchAI (v3.0 Implementation & Demo)

An agentic AI system for upfront carbon assessment (Modules A1–A5, EN 15804+A2) from BIM (IFC) models, built to `CarbonMatchAI_Technical_Specification_v3.docx`.

## Quickstart Demo

### 1. Run the CLI Assessment
```powershell
.\.venv\Scripts\python.exe -m carbonmatch.cli assess tests\fixtures\sydney_office_sample.ifc --out data\sample_report.json
```

### 2. Launch the Interactive Web Demo
```powershell
.\.venv\Scripts\python.exe -m carbonmatch.cli serve --port 8000
```
Open `http://127.0.0.1:8000` in your browser and click **Run Sample Australian Office IFC** (or upload any `.ifc` file).

### 3. Run the Test Suite
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Architecture Highlights
- **Hub-and-Spoke Agents** (`carbonmatch/agents/`): `interpret`, `match`, `infer`, `verify` mediated by `orchestrate.py`.
- **Determinism Boundary (TC17)**: Agents never output numeric carbon values; `validate_response` rejects any numeric impact keys (`gwp`, `co2e`, `value`). All arithmetic is executed deterministically in `carbonmatch/calc/` and `carbonmatch/rules/` using `Pint`.
- **Layer Apportionment**: Multi-layer walls/slabs (`IfcMaterialLayerSetUsage`) are apportioned by layer thickness into individual `MaterialPortion` records.
- **Data Quality Tiers**: Tier 1 (Product-specific EPD), Tier 2 (Industry-average EPD), Tier 3 (Analogue Estimation + Confidence Interval), Tier 4 (NABERS National Default), and Unresolved (Human Review Queue).
