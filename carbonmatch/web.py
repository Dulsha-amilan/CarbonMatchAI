"""Interactive FastAPI Demo UI for CarbonMatchAI (Section 8.1)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from carbonmatch.config import cfg
from carbonmatch.orchestrate import run_assessment


def api_run_sample(request: Request) -> JSONResponse:
    sample_path = cfg.fixtures_dir / "sydney_office_sample.ifc"
    summary = run_assessment(sample_path, db_path=cfg.db_path)
    return JSONResponse(content=summary.model_dump())


async def api_assess_upload(request: Request) -> JSONResponse:
    form = await request.form()
    file = form.get("file")
    if file is None or not hasattr(file, "read"):
        return JSONResponse(status_code=400, content={"error": "No file uploaded."})
    suffix = Path(getattr(file, "filename", None) or "model.ifc").suffix or ".ifc"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        summary = run_assessment(tmp_path, db_path=cfg.db_path)
        return JSONResponse(content=summary.model_dump())
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    finally:
        tmp_path.unlink(missing_ok=True)


def index(request: Request) -> HTMLResponse:
    return HTMLResponse(INDEX_HTML)


app = Starlette(
    routes=[
        Route("/", index, methods=["GET"]),
        Route("/api/sample", api_run_sample, methods=["GET"]),
        Route("/api/assess", api_assess_upload, methods=["POST"]),
    ]
)

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>CarbonMatchAI — Agentic BIM Upfront Carbon Demo</title>
  <style>
    :root {
      --bg: #0f172a; --card: #1e293b; --border: #334155;
      --text: #f1f5f9; --muted: #94a3b8; --accent: #10b981;
      --blue: #38bdf8; --amber: #f59e0b; --red: #ef4444; --purple: #a78bfa;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: 'Segoe UI', system-ui, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }
    header { padding: 20px 32px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; background: #0b1120; }
    header h1 { margin: 0; font-size: 1.4rem; display: flex; align-items: center; gap: 10px; }
    .badge { font-size: 0.72rem; padding: 3px 8px; border-radius: 999px; background: rgba(16,185,129,0.15); color: var(--accent); border: 1px solid rgba(16,185,129,0.4); }
    main { max-width: 1320px; margin: 0 auto; padding: 24px 32px; }
    .controls { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 24px; background: var(--card); padding: 16px 20px; border-radius: 12px; border: 1px solid var(--border); }
    button { background: var(--accent); color: #052e16; font-weight: 600; border: none; padding: 10px 18px; border-radius: 8px; cursor: pointer; font-size: 0.92rem; }
    button:hover { filter: brightness(1.1); }
    button.secondary { background: #334155; color: var(--text); }
    input[type=file] { color: var(--muted); font-size: 0.88rem; }
    .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-bottom: 24px; }
    .kpi { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 20px; }
    .kpi .label { font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }
    .kpi .val { font-size: 1.65rem; font-weight: 700; margin-top: 4px; }
    .kpi .sub { font-size: 0.8rem; color: var(--muted); margin-top: 4px; }
    .panel { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 20px; margin-bottom: 24px; }
    .panel h2 { margin: 0 0 14px 0; font-size: 1.05rem; color: var(--blue); }
    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
    th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }
    th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }
    .tier { padding: 2px 8px; border-radius: 6px; font-weight: 600; font-size: 0.75rem; display: inline-block; }
    .t1 { background: rgba(16,185,129,0.2); color: #34d399; }
    .t2 { background: rgba(56,189,248,0.2); color: #38bdf8; }
    .t3 { background: rgba(167,139,250,0.2); color: #c4b5fd; }
    .t4 { background: rgba(245,158,11,0.2); color: #fbbf24; }
    .tu { background: rgba(239,68,68,0.2); color: #f87171; }
    .flag { color: var(--amber); font-weight: 600; font-size: 0.78rem; }
    .step-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px; }
    .step { padding: 10px 12px; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.82rem; }
    .step.pass { border-left: 3px solid var(--accent); }
    .step.warn { border-left: 3px solid var(--amber); }
    .step.fail { border-left: 3px solid var(--red); }
    .hidden { display: none; }
    .mono { font-family: ui-monospace, Consolas, monospace; font-size: 0.8rem; }
  </style>
</head>
<body>
  <header>
    <h1>CarbonMatchAI <span class="badge">v3.0 Spec Demo · Determinism Boundary (TC17)</span></h1>
    <div class="mono" style="color:var(--muted)">Hub-and-Spoke Agentic LCA · EN 15804+A2</div>
  </header>
  <main>
    <div class="controls">
      <button onclick="runSample()">▶ Run Sample Australian Office IFC</button>
      <span style="color:var(--muted)">or upload IFC:</span>
      <input type="file" id="ifcFile" accept=".ifc,.ifczip,.ifcxml" />
      <button class="secondary" onclick="uploadIFC()">Upload &amp; Assess</button>
      <span id="status" style="color:var(--blue); font-size:0.88rem;"></span>
    </div>

    <div id="results" class="hidden">
      <div class="grid-4">
        <div class="kpi">
          <div class="label">Total Upfront Carbon (A1–A5)</div>
          <div class="val" id="k-gwp">—</div>
          <div class="sub" id="k-tco2">—</div>
        </div>
        <div class="kpi">
          <div class="label">Elements &amp; Material Portions</div>
          <div class="val" id="k-portions">—</div>
          <div class="sub" id="k-model">—</div>
        </div>
        <div class="kpi">
          <div class="label">Data Quality Tier Mix</div>
          <div class="val" id="k-tiers" style="font-size:1.1rem; margin-top:8px;">—</div>
          <div class="sub" id="k-cache">—</div>
        </div>
        <div class="kpi">
          <div class="label">Inference Usage &amp; Cost</div>
          <div class="val" id="k-cost">—</div>
          <div class="sub" id="k-tokens">—</div>
        </div>
      </div>

      <div class="panel">
        <h2>1. BIM Intake &amp; 8-Step Validation Ladder (Section 6.1)</h2>
        <div class="step-list" id="intake-steps"></div>
        <div id="failure-modes" style="margin-top:12px; font-size:0.84rem; color:var(--muted);"></div>
      </div>

      <div class="panel">
        <h2>2. Element &amp; Layer-Apportioned Material Portions (Section 6.5 &amp; 5.5)</h2>
        <div style="overflow-x:auto;">
          <table>
            <thead>
              <tr>
                <th>Element</th>
                <th>Material (Declared → Resolved)</th>
                <th>Quantity (SI)</th>
                <th>Tier</th>
                <th>Factor &amp; Basis / Evidence</th>
                <th>GWP (kgCO₂e)</th>
                <th>Review (UC6)</th>
              </tr>
            </thead>
            <tbody id="portions-body"></tbody>
          </table>
        </div>
      </div>

      <div class="panel">
        <h2>3. Complete Append-Only Audit Trail (Section 9.7)</h2>
        <div style="overflow-x:auto; max-height:360px;">
          <table>
            <thead>
              <tr>
                <th>Element</th>
                <th>Agent</th>
                <th>Model &amp; Prompt</th>
                <th>Evidence Ref</th>
                <th>Cache</th>
                <th>Tokens / Cost</th>
              </tr>
            </thead>
            <tbody id="audit-body"></tbody>
          </table>
        </div>
      </div>
    </div>
  </main>

  <script>
    async function runSample() {
      document.getElementById('status').textContent = 'Running agentic pipeline...';
      const res = await fetch('/api/sample');
      const data = await res.json();
      render(data);
      document.getElementById('status').textContent = 'Completed: ' + data.assessment_id;
    }

    async function uploadIFC() {
      const f = document.getElementById('ifcFile').files[0];
      if (!f) { alert('Please select an .ifc file first.'); return; }
      document.getElementById('status').textContent = 'Uploading & assessing...';
      const fd = new FormData();
      fd.append('file', f);
      const res = await fetch('/api/assess', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) {
        document.getElementById('status').textContent = 'Error: ' + data.error;
        return;
      }
      render(data);
      document.getElementById('status').textContent = 'Completed: ' + data.assessment_id;
    }

    function tierBadge(tier) {
      if (tier === 1) return '<span class="tier t1">Tier 1 · Product EPD</span>';
      if (tier === 2) return '<span class="tier t2">Tier 2 · Industry EPD</span>';
      if (tier === 3) return '<span class="tier t3">Tier 3 · AI Estimated</span>';
      if (tier === 4) return '<span class="tier t4">Tier 4 · NABERS Default</span>';
      return '<span class="tier tu">Unresolved</span>';
    }

    function render(d) {
      document.getElementById('results').classList.remove('hidden');
      document.getElementById('k-gwp').textContent = d.total_gwp_kgco2e.toLocaleString() + ' kgCO₂e';
      document.getElementById('k-tco2').textContent = (d.total_gwp_kgco2e / 1000).toFixed(2) + ' tCO₂e';
      document.getElementById('k-portions').textContent = d.total_elements + ' / ' + d.total_portions;
      document.getElementById('k-model').textContent = d.file_name + ' (' + d.schema_version + ')';
      document.getElementById('k-tiers').textContent =
        `T1:${d.tier_counts['1']}  T2:${d.tier_counts['2']}  T3:${d.tier_counts['3']}  T4:${d.tier_counts['4']}`;
      document.getElementById('k-cache').textContent =
        `Cache hits: ${d.cache_stats.hits} · misses: ${d.cache_stats.misses}`;
      document.getElementById('k-cost').textContent = '$' + d.total_cost_usd.toFixed(5);
      document.getElementById('k-tokens').textContent = `${d.total_tokens_in.toLocaleString()} in / ${d.total_tokens_out.toLocaleString()} out`;

      document.getElementById('intake-steps').innerHTML = d.intake_steps.map(s =>
        `<div class="step ${s.status}"><strong>${s.order}. ${s.check}</strong> (${s.status.toUpperCase()})<br><span style="color:var(--muted)">${s.detail}</span></div>`
      ).join('');
      document.getElementById('failure-modes').textContent =
        'Excluded: ' + JSON.stringify(d.excluded_counts) + ' | Import Failure Modes: ' + JSON.stringify(d.failure_modes);

      document.getElementById('portions-body').innerHTML = d.portions.map((p, idx) => {
        const af = p.assigned_factor;
        const factorHtml = af
          ? `<strong>${af.value} kgCO₂e/${af.unit}</strong>` +
            (af.interval ? ` <span class="mono">[${af.interval[0]}–${af.interval[1]}]</span>` : '') +
            `<br><span style="color:var(--muted);font-size:0.78rem">${af.basis.epd_id || af.basis.source} — ${af.basis.rationale}</span>`
          : '<span style="color:var(--red)">No admissible factor</span>';
        const revHtml = p.flagged
          ? `<span class="flag">⚠ FLAGGED</span><br><span style="font-size:0.76rem;color:var(--muted)">${p.flag_reason || ''}</span><br><button class="secondary" style="padding:3px 8px;font-size:0.74rem;margin-top:4px;" onclick="approveRow(${idx})">Approve</button>`
          : '<span style="color:var(--accent);font-size:0.8rem">✓ Accepted</span>';
        return `<tr id="row-${idx}">
          <td><strong>${p.ifc_class}</strong><br><span style="color:var(--muted)">${p.name || p.global_id}</span><br><span class="mono" style="color:var(--muted)">${p.container || ''} · #${p.portion_index}</span></td>
          <td>${p.declared_material || '<em style="color:var(--amber)">Missing</em>'} → <strong>${p.resolved_material}</strong><br><span class="mono" style="color:var(--muted)">basis: ${p.material_basis}${p.cache_hit ? ' · CACHED' : ''}</span></td>
          <td class="mono">${p.quantity_display}</td>
          <td>${tierBadge(af ? af.tier : null)}</td>
          <td>${factorHtml}</td>
          <td class="mono"><strong>${p.gwp_kgco2e !== null ? p.gwp_kgco2e.toLocaleString() : '—'}</strong></td>
          <td id="rev-${idx}">${revHtml}</td>
        </tr>`;
      }).join('');

      document.getElementById('audit-body').innerHTML = d.audit_records.map(r => `
        <tr>
          <td class="mono">${r.global_id}#${r.portion_index}</td>
          <td><strong>${r.agent}</strong></td>
          <td class="mono">${r.model_id}<br><span style="color:var(--muted)">${r.prompt_version}</span></td>
          <td style="font-size:0.78rem">${r.evidence_ref}</td>
          <td>${r.cache_hit ? '<span style="color:var(--accent)">HIT</span>' : 'MISS'}</td>
          <td class="mono">${r.tokens_in}/${r.tokens_out} ($${r.cost_usd.toFixed(5)})</td>
        </tr>
      `).join('');
    }

    function approveRow(idx) {
      document.getElementById('rev-' + idx).innerHTML = '<span style="color:var(--accent);font-size:0.8rem">✓ Approved by Reviewer</span>';
    }
  </script>
</body>
</html>"""
