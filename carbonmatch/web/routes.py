"""Flask routes and JSON API endpoints for CarbonMatchAI."""

from __future__ import annotations

import csv
import hashlib
import io
import threading
import uuid
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, jsonify, render_template, request

from carbonmatch.config import cfg
from carbonmatch.epd.loader import LiveEPDFetchError, fetch_live_epd_corpus
from carbonmatch.orchestrate import AssessmentSummary, ManualFactorInput
from carbonmatch.persistence import SQLiteWorkspaceStore
from carbonmatch.web.jobs import (
    deserialize_answer,
    get_job,
    is_job_running,
    serialize_answer,
    start_assessment_job,
)

web_bp = Blueprint("web", __name__)
EPD_LOADING_STATUS_LOCK = threading.Lock()
EPD_LOADING_STATUS: dict[str, object] = {
    "active": False,
    "pct": 0,
    "text": "",
}


def _set_epd_loading_status(active: bool, pct: int, text: str) -> None:
    with EPD_LOADING_STATUS_LOCK:
        EPD_LOADING_STATUS.update(
            {"active": active, "pct": pct, "text": text}
        )


def _get_store() -> SQLiteWorkspaceStore:
    return SQLiteWorkspaceStore(cfg.db_path)


def _format_workspace_payload(
    store: SQLiteWorkspaceStore, workspace_id: str
) -> dict[str, Any] | None:
    data = store.load_workspace(workspace_id)
    if data is None:
        return None
    summary = (
        AssessmentSummary.model_validate_json(data["summary_json"])
        if data.get("summary_json")
        else None
    )
    ifc_bytes = data.get("ifc_bytes")
    corpora = store.list_epd_corpora()
    epd_count = corpora[0]["record_count"] if corpora else 0
    return {
        "workspace_id": workspace_id,
        "ifc_name": data.get("ifc_name"),
        "ifc_size_bytes": len(ifc_bytes) if ifc_bytes else 0,
        "has_ifc": bool(ifc_bytes),
        "epd_count": epd_count,
        "active_run_id": data.get("active_run_id"),
        "run_status": data.get("run_status") or "idle",
        "last_error": data.get("error_text"),
        "pending_reviews": data.get("pending_reviews", {}),
        "review_answers": data.get("review_answers", {}),
        "approved_proxy_targets": sorted(data.get("approved_proxy_targets", set())),
        "proxy_review_targets": _compute_proxy_targets(
            summary, data.get("approved_proxy_targets", set())
        ),
        "events": data.get("events", []),
        "summary": summary.model_dump(mode="json") if summary else None,
        "is_running": is_job_running(workspace_id),
    }


def _compute_proxy_targets(
    summary: AssessmentSummary | None, approved: set[str]
) -> list[str]:
    if summary is None:
        return []
    return [
        f"{p.global_id}#{p.portion_index}"
        for p in summary.portions
        if p.ifc_class == "IfcBuildingElementProxy"
        and f"{p.global_id}#{p.portion_index}" not in approved
        and p.assigned_factor is not None
    ]


@web_bp.get("/")
def index() -> str:
    return render_template("index.html", max_ifc_mb=cfg.max_ifc_size_mb)


@web_bp.get("/api/workspaces")
def list_workspaces() -> Response:
    store = _get_store()
    workspaces = store.list_workspaces()
    if not workspaces:
        ws_id = uuid.uuid4().hex
        store.create_workspace(ws_id)
        workspaces = store.list_workspaces()
    return jsonify({"workspaces": workspaces})


@web_bp.post("/api/workspaces")
def create_workspace() -> Response:
    store = _get_store()
    ws_id = uuid.uuid4().hex
    store.create_workspace(ws_id)
    payload = _format_workspace_payload(store, ws_id)
    return jsonify(payload), 201


@web_bp.get("/api/workspaces/<workspace_id>")
def get_workspace(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    payload = _format_workspace_payload(store, workspace_id)
    if payload is None:
        return jsonify({"error": "Workspace not found"}), 404
    return jsonify(payload)


@web_bp.post("/api/workspaces/<workspace_id>/ifc")
def upload_ifc(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    if not store.workspace_exists(workspace_id):
        return jsonify({"error": "Workspace not found"}), 404

    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify({"error": "No IFC file provided"}), 400
    filename = Path(file.filename).name
    if not filename.lower().endswith(".ifc"):
        return jsonify({"error": "Only .ifc files are supported"}), 400

    ifc_bytes = file.read()
    if len(ifc_bytes) > cfg.max_ifc_size_mb * 1024 * 1024:
        return (
            jsonify({"error": f"File exceeds {cfg.max_ifc_size_mb} MB limit"}),
            400,
        )

    ifc_hash = hashlib.sha256(ifc_bytes).hexdigest()
    store.save_inputs(
        workspace_id,
        fingerprint=ifc_hash,
        ifc_name=filename,
        ifc_bytes=ifc_bytes,
        use_uploaded_epd=False,
        epd_name=None,
        epd_bytes=None,
    )
    payload = _format_workspace_payload(store, workspace_id)
    return jsonify(payload)


@web_bp.post("/api/workspaces/<workspace_id>/assess")
def run_workspace_assessment(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    data = store.load_workspace(workspace_id)
    if data is None:
        return jsonify({"error": "Workspace not found"}), 404

    ifc_bytes = data.get("ifc_bytes")
    ifc_name = data.get("ifc_name")
    if not ifc_bytes or not ifc_name:
        return jsonify({"error": "Upload an IFC file first"}), 400

    answers = {
        k: deserialize_answer(v)
        for k, v in data.get("review_answers", {}).items()
    }
    approved_proxies = set(data.get("approved_proxy_targets", set()))
    run_id, err = start_assessment_job(
        store,
        workspace_id=workspace_id,
        ifc_name=ifc_name,
        ifc_bytes=ifc_bytes,
        review_answers=answers,
        approved_proxy_targets=approved_proxies,
    )
    if err:
        return jsonify({"error": err}), 409
    return jsonify({"run_id": run_id, "status": "running"}), 202


@web_bp.get("/api/workspaces/<workspace_id>/status")
def get_assessment_status(workspace_id: str) -> Response | tuple[Response, int]:
    job = get_job(workspace_id)
    if job is not None:
        with job.lock:
            return jsonify(
                {
                    "status": job.status,
                    "run_id": job.run_id,
                    "pct": round(job.pct * 100, 1),
                    "progress_text": job.progress_text,
                    "events": list(job.events),
                    "active_agent": job.active_agent,
                    "active_model": job.active_model,
                    "active_is_llm": job.active_is_llm,
                    "thinking_text": job.thinking_text[-1500:],
                    "stream_text": job.stream_text[-1500:],
                    "error": job.error,
                }
            )
    store = _get_store()
    data = store.load_workspace(workspace_id)
    if data is None:
        return jsonify({"error": "Workspace not found"}), 404
    return jsonify(
        {
            "status": data.get("run_status") or "idle",
            "run_id": data.get("active_run_id"),
            "pct": 100.0 if data.get("run_status") == "completed" else 0.0,
            "progress_text": "",
            "events": data.get("events", []),
            "active_agent": "",
            "active_model": "",
            "active_is_llm": False,
            "thinking_text": "",
            "stream_text": "",
            "error": data.get("error_text"),
        }
    )


@web_bp.post("/api/workspaces/<workspace_id>/reviews")
def save_review_decision(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    data = store.load_workspace(workspace_id)
    if data is None:
        return jsonify({"error": "Workspace not found"}), 404

    body = request.get_json(silent=True) or {}
    pending = dict(data.get("pending_reviews", {}))
    answers = dict(data.get("review_answers", {}))
    approved_proxies = set(data.get("approved_proxy_targets", set()))

    action = body.get("action")
    if action == "approve_proxy":
        target = str(body.get("target", "")).strip()
        if not target:
            return jsonify({"error": "Missing proxy target"}), 400
        approved_proxies.add(target)
    else:
        key = str(body.get("key", "")).strip()
        kind = str(body.get("kind", "")).strip()
        if not key:
            return jsonify({"error": "Missing review key"}), 400
        if kind == "manual_factor":
            try:
                val = float(body.get("value"))
            except (TypeError, ValueError):
                return jsonify({"error": "Enter a valid numeric factor"}), 400
            unit = str(body.get("unit", "")).strip()
            source = str(body.get("source", "")).strip() or None
            if not unit:
                return jsonify({"error": "Unit is required"}), 400
            answers[key] = serialize_answer(
                ManualFactorInput(value=val, unit=unit, source=source)
            )
        elif kind == "analogue_epds":
            selected = body.get("selected", [])
            if not selected or len(selected) > 8:
                return jsonify({"error": "Select between 1 and 8 EPDs"}), 400
            answers[key] = serialize_answer(",".join(str(x) for x in selected))
        else:
            val_str = str(body.get("value", "")).strip()
            if not val_str:
                return jsonify({"error": "Enter a material class"}), 400
            answers[key] = serialize_answer(val_str)

    store.save_review_state(
        workspace_id,
        pending=pending,
        answers=answers,
        approved_proxy_targets=approved_proxies,
    )
    payload = _format_workspace_payload(store, workspace_id)
    return jsonify(payload)


@web_bp.get("/api/workspaces/<workspace_id>/export/json")
def export_json(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    data = store.load_workspace(workspace_id)
    if data is None or not data.get("summary_json"):
        return jsonify({"error": "No assessment summary available"}), 404
    return Response(
        data["summary_json"],
        mimetype="application/json",
        headers={
            "Content-Disposition": "attachment; filename=carbonmatch-assessment.json"
        },
    )


@web_bp.get("/api/workspaces/<workspace_id>/export/csv")
def export_csv(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    data = store.load_workspace(workspace_id)
    if data is None or not data.get("summary_json"):
        return jsonify({"error": "No assessment summary available"}), 404
    summary = AssessmentSummary.model_validate_json(data["summary_json"])
    output = io.StringIO()
    fieldnames = [
        "Element",
        "IFC Class",
        "Container",
        "Portion",
        "Material",
        "Quantity",
        "Factor basis",
        "Factor",
        "Unit",
        "Tier",
        "GWP (kgCO2e)",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for p in summary.portions:
        writer.writerow(
            {
                "Element": p.name or p.global_id,
                "IFC Class": p.ifc_class,
                "Container": p.container or "",
                "Portion": p.portion_index,
                "Material": p.resolved_material,
                "Quantity": p.quantity_display,
                "Factor basis": p.assigned_factor.basis.kind if p.assigned_factor else "Unresolved",
                "Factor": p.assigned_factor.value if p.assigned_factor else "",
                "Unit": p.assigned_factor.unit if p.assigned_factor else "",
                "Tier": p.assigned_factor.tier if p.assigned_factor else "",
                "GWP (kgCO2e)": p.gwp_kgco2e if p.gwp_kgco2e is not None else "",
            }
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=carbonmatch-portions.csv"
        },
    )


@web_bp.get("/api/epds")
def list_epds() -> Response:
    store = _get_store()
    _set_epd_loading_status(True, 5, "Connecting to live EPD sources...")
    try:
        epds = fetch_live_epd_corpus(
            progress_callback=lambda pct, text: _set_epd_loading_status(
                True,
                pct,
                text,
            )
        )
    except LiveEPDFetchError as exc:
        _set_epd_loading_status(False, 100, f"EPD loading failed: {exc}")
        return jsonify({"error": str(exc)}), 502

    records = [epd.model_dump(mode="json") for epd in epds]
    ws_list = store.list_workspaces()
    ws_id = ws_list[0]["workspace_id"] if ws_list else uuid.uuid4().hex
    if not ws_list:
        store.create_workspace(ws_id)
    selected_hash = store.save_epd_corpus(
        ws_id,
        source_name="Live ÖKOBAUDAT + EPD Australasia",
        records=records,
    )
    corpora = store.list_epd_corpora()
    _set_epd_loading_status(True, 100, "Live EPD loading complete")
    return jsonify(
        {
            "corpora": corpora,
            "selected_hash": selected_hash,
            "records": records,
        }
    )


@web_bp.post("/api/epds/refresh")
def refresh_epds() -> Response | tuple[Response, int]:
    store = _get_store()
    body = request.get_json(silent=True) or {}
    ws_id = body.get("workspace_id")
    if not ws_id or not store.workspace_exists(ws_id):
        ws_list = store.list_workspaces()
        ws_id = ws_list[0]["workspace_id"] if ws_list else uuid.uuid4().hex
        if not ws_list:
            store.create_workspace(ws_id)
    _set_epd_loading_status(True, 5, "Connecting to live EPD sources...")
    try:
        epds = fetch_live_epd_corpus(
            progress_callback=lambda pct, text: _set_epd_loading_status(
                True,
                pct,
                text,
            )
        )
        records = [epd.model_dump(mode="json") for epd in epds]
        selected_hash = store.save_epd_corpus(
            ws_id,
            source_name="Live ÖKOBAUDAT + EPD Australasia",
            records=records,
        )
        _set_epd_loading_status(True, 100, "Live EPD loading complete")
        return jsonify(
            {
                "count": len(records),
                "source": "Live ÖKOBAUDAT + EPD Australasia",
                "corpora": store.list_epd_corpora(),
                "selected_hash": selected_hash,
                "records": records,
            }
        )
    except LiveEPDFetchError as exc:
        _set_epd_loading_status(False, 100, f"EPD loading failed: {exc}")
        return jsonify({"error": str(exc)}), 502


@web_bp.get("/api/epds/loading")
def get_epd_loading_status() -> Response:
    with EPD_LOADING_STATUS_LOCK:
        status = dict(EPD_LOADING_STATUS)
    return jsonify(status)


@web_bp.get("/api/workspaces/<workspace_id>/runs")
def list_workspace_runs(workspace_id: str) -> Response | tuple[Response, int]:
    store = _get_store()
    if not store.workspace_exists(workspace_id):
        return jsonify({"error": "Workspace not found"}), 404
    runs = store.list_runs(workspace_id)
    return jsonify({"runs": runs})


@web_bp.get("/api/workspaces/<workspace_id>/runs/<run_id>")
def get_workspace_run(
    workspace_id: str, run_id: str
) -> Response | tuple[Response, int]:
    store = _get_store()
    run = store.load_run(workspace_id, run_id)
    if run is None:
        return jsonify({"error": "Run not found"}), 404
    summary = (
        AssessmentSummary.model_validate_json(run["summary_json"]).model_dump(
            mode="json"
        )
        if run.get("summary_json")
        else None
    )
    return jsonify(
        {
            "run_id": run["run_id"],
            "status": run["status"],
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "error_text": run["error_text"],
            "events": run["events"],
            "summary": summary,
        }
    )
