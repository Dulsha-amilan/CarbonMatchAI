"""Streamlit review-first interface for CarbonMatchAI."""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import math
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from carbonmatch.agents.loop import reset_stream_listener, set_stream_listener
from carbonmatch.config import cfg
from carbonmatch.epd.loader import load_epd_corpus, resolve_epd_corpus_path
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.orchestrate import (
    AssessmentSummary,
    ManualFactorInput,
    ReviewRequest,
    WorkflowProgress,
    run_assessment,
)
from carbonmatch.persistence import SQLiteWorkspaceStore
from carbonmatch.ui_theme import (
    LOGO_PATH,
    badge_html,
    inject_global_styles,
    paginate_items,
    render_empty_state,
    render_page_header,
    render_sidebar_brand,
)

PAGES = (
    ("Assessment", "1"),
    ("Review queue", "2"),
    ("Results", "3"),
    ("EPD Library", "4"),
    ("Execution history", "5"),
)


STAGE_LABELS = {
    "IFC_IMPORT": "Importing the IFC model",
    "EPD_LOAD": "Loading the EPD library",
    "INTERPRET": "Understanding materials",
    "MATCH": "Finding matching EPDs",
    "INFER": "Estimating missing factors",
    "HUMAN_REVIEW": "Review requested",
    "CALCULATE": "Calculating carbon",
}

TIER_LABELS = {
    1: "Tier 1 · Product EPD",
    2: "Tier 2 · Industry / Generic",
    3: "Tier 3 · Analogue / Estimated",
    4: "Tier 4 · Manual / Fallback",
}


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _badge_html(text: str, tone: str = "neutral") -> str:
    return badge_html(text, tone)


def _init_state() -> None:
    defaults: dict[str, Any] = {
        "ifc_bytes": None,
        "ifc_name": None,
        "epd_bytes": None,
        "epd_name": None,
        "use_uploaded_epd": False,
        "input_fingerprint": None,
        "review_answers": {},
        "pending_reviews": {},
        "approved_proxy_targets": set(),
        "proxy_review_targets": [],
        "execution_events": [],
        "assessment_summary": None,
        "last_error": None,
        "workspace_id": None,
        "active_run_id": None,
        "run_status": None,
        "current_page": "Assessment",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _review_key(request: ReviewRequest) -> str:
    return f"{request.target}|{request.kind}"


def _request_widget_key(request: ReviewRequest) -> str:
    token = "|".join(
        (
            _review_key(request),
            request.suggested_value,
            ",".join(candidate.epd_id for candidate in request.candidates),
            ",".join(request.available_units),
            ",".join(request.available_quantities),
        )
    )
    return hashlib.sha1(token.encode("utf-8")).hexdigest()[:12]


def _clear_assessment_state() -> None:
    st.session_state.review_answers = {}
    st.session_state.pending_reviews = {}
    st.session_state.approved_proxy_targets = set()
    st.session_state.proxy_review_targets = []
    st.session_state.execution_events = []
    st.session_state.assessment_summary = None
    st.session_state.last_error = None
    st.session_state.active_run_id = None
    st.session_state.run_status = None
    for key in list(st.session_state.keys()):
        if key.startswith(("material-", "epds-", "unit-", "factor-", "source-", "confirm-")):
            del st.session_state[key]


def _serialize_request(request: ReviewRequest) -> dict[str, Any]:
    return {
        "kind": request.kind,
        "target": request.target,
        "suggested_value": request.suggested_value,
        "reason": request.reason,
        "confidence": request.confidence,
        "candidates": [
            candidate.model_dump(mode="json") for candidate in request.candidates
        ],
        "available_units": request.available_units,
        "available_quantities": request.available_quantities,
    }


def _deserialize_request(payload: dict[str, Any]) -> ReviewRequest:
    return ReviewRequest(
        kind=payload["kind"],
        target=payload["target"],
        suggested_value=payload["suggested_value"],
        reason=payload["reason"],
        confidence=payload["confidence"],
        candidates=tuple(
            EPDRecord.model_validate(candidate)
            for candidate in payload["candidates"]
        ),
        available_units=tuple(payload["available_units"]),
        available_quantities=tuple(payload["available_quantities"]),
    )


def _serialize_answer(answer: str | ManualFactorInput) -> dict[str, Any]:
    if isinstance(answer, ManualFactorInput):
        return {
            "type": "manual_factor",
            "value": answer.value,
            "unit": answer.unit,
            "source": answer.source,
        }
    return {"type": "text", "value": answer}


def _deserialize_answer(payload: dict[str, Any]) -> str | ManualFactorInput:
    if payload["type"] == "manual_factor":
        return ManualFactorInput(
            value=payload["value"],
            unit=payload["unit"],
            source=payload["source"],
        )
    return str(payload["value"])


def _persist_review_state(
    store: SQLiteWorkspaceStore,
    pending: dict[str, ReviewRequest] | None = None,
) -> None:
    store.save_review_state(
        st.session_state.workspace_id,
        pending={
            key: _serialize_request(request)
            for key, request in (
                pending if pending is not None else st.session_state.pending_reviews
            ).items()
        },
        answers={
            key: _serialize_answer(answer)
            for key, answer in st.session_state.review_answers.items()
        },
        approved_proxy_targets=st.session_state.approved_proxy_targets,
    )


def _load_workspace(store: SQLiteWorkspaceStore, workspace_id: str) -> None:
    workspace = store.load_workspace(workspace_id)
    if workspace is None:
        raise ValueError(f"Unknown SQLite workspace: {workspace_id}")
    for key in list(st.session_state.keys()):
        if key in ("ifc_upload", "epd_upload") or key.startswith(
            ("material-", "epds-", "unit-", "factor-", "source-", "confirm-", "approve-")
        ):
            del st.session_state[key]
    st.session_state.workspace_id = workspace_id
    st.session_state.ifc_name = workspace["ifc_name"]
    st.session_state.ifc_bytes = workspace["ifc_bytes"]
    st.session_state.epd_name = workspace["epd_name"]
    st.session_state.epd_bytes = workspace["epd_bytes"]
    st.session_state.use_uploaded_epd = False
    st.session_state.input_fingerprint = workspace["input_fingerprint"]
    st.session_state.review_answers = {
        key: _deserialize_answer(value)
        for key, value in workspace["review_answers"].items()
    }
    st.session_state.pending_reviews = {
        key: _deserialize_request(value)
        for key, value in workspace["pending_reviews"].items()
    }
    st.session_state.approved_proxy_targets = workspace[
        "approved_proxy_targets"
    ]
    st.session_state.execution_events = workspace["execution_events"]
    st.session_state.active_run_id = workspace["current_run_id"]
    st.session_state.run_status = workspace["run_status"]
    st.session_state.last_error = workspace["last_error"]
    st.session_state.assessment_summary = (
        AssessmentSummary.model_validate_json(workspace["summary_json"])
        if workspace["summary_json"]
        else None
    )
    st.session_state.proxy_review_targets = [
        f"{portion.global_id}#{portion.portion_index}"
        for portion in (
            st.session_state.assessment_summary.portions
            if st.session_state.assessment_summary
            else []
        )
        if portion.ifc_class == "IfcBuildingElementProxy"
        and portion.flagged
        and f"{portion.global_id}#{portion.portion_index}"
        not in st.session_state.approved_proxy_targets
    ]


def _ensure_workspace(store: SQLiteWorkspaceStore) -> None:
    workspace_id = st.query_params.get("workspace")
    if not workspace_id or not store.workspace_exists(workspace_id):
        workspace_id = uuid.uuid4().hex
        store.create_workspace(workspace_id)
        st.query_params["workspace"] = workspace_id
    if st.session_state.workspace_id != workspace_id:
        _load_workspace(store, workspace_id)


def _update_input_fingerprint(store: SQLiteWorkspaceStore) -> None:
    ifc_bytes = st.session_state.ifc_bytes or b""
    corpus_path = resolve_epd_corpus_path()
    corpus_source = str(corpus_path.resolve()).encode("utf-8")
    corpus_bytes = corpus_path.read_bytes()
    fingerprint = hashlib.sha256(
        ifc_bytes
        + b"\0"
        + corpus_source
        + b"\0"
        + hashlib.sha256(corpus_bytes).digest()
    ).hexdigest()
    changed = store.save_inputs(
        st.session_state.workspace_id,
        fingerprint=fingerprint,
        ifc_name=st.session_state.ifc_name or "",
        ifc_bytes=ifc_bytes,
        use_uploaded_epd=st.session_state.use_uploaded_epd,
        epd_name=st.session_state.epd_name,
        epd_bytes=st.session_state.epd_bytes,
    )
    source_name = str(corpus_path)
    try:
        records = [
            record.model_dump(mode="json")
            for record in load_epd_corpus(corpus_path)
        ]
    except (OSError, json.JSONDecodeError, ValueError):
        records = []
    if records:
        store.save_epd_corpus(
            st.session_state.workspace_id,
            source_name=source_name,
            records=records,
        )
    if changed:
        _clear_assessment_state()
    st.session_state.input_fingerprint = fingerprint


def _progress_label(event: WorkflowProgress) -> str:
    if event.stage == "HUMAN_REVIEW" and event.phase == "started":
        status = "FLAGGED HUMAN_REVIEW_NEEDED"
    else:
        status = {
            "started": "START",
            "completed": "DONE",
            "blocked": "BLOCKED",
        }.get(event.phase, event.phase.upper())
        status = f"{status} {event.stage}"
    model = f" | {event.model_id}" if event.model_id else ""
    return (
        f"{datetime.now().strftime('%H:%M:%S')} | {status}{model} | "
        f"{event.target} | {event.detail}"
    )


def _friendly_stage(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.replace("_", " ").title())


def _render_current_execution(events: list[dict[str, str]]) -> None:
    if not events:
        return
    event = events[-1]
    phase = str(event.get("phase", "")).lower()
    stage = _friendly_stage(str(event.get("stage", "")))
    detail = str(event.get("detail", ""))
    timestamp = str(event.get("time", ""))

    if phase == "started":
        accent, bg, state = "#d97706", "#fffbeb", "In progress"
    elif phase == "completed":
        accent, bg, state = "#16794c", "#f0fdf4", "Complete"
    elif phase == "blocked":
        accent, bg, state = "#b42318", "#fef2f2", "Blocked"
    else:
        accent, bg, state = "#475569", "#f8fafc", phase.title() or "Event"

    meta = " · ".join(_esc(p) for p in (f"Step {len(events)}", timestamp) if p)
    st.markdown(
        f"""
        <div style="display:flex;align-items:center;gap:12px;margin:6px 0;padding:10px 14px;border:1px solid #e2e8f0;border-left:4px solid {accent};border-radius:10px;background:#ffffff;">
            <span style="padding:2px 8px;border-radius:6px;background:{bg};color:{accent};font-size:11px;font-weight:700;text-transform:uppercase;white-space:nowrap;">{_esc(state)}</span>
            <div style="flex:1;min-width:0;">
                <div style="font-size:13.5px;font-weight:700;color:#0f172a;">{_esc(stage)} <span style="font-weight:400;color:#475569;">— {_esc(detail)}</span></div>
                <div style="font-size:11.5px;color:#64748b;margin-top:2px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">{meta}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_live_progress(events: list[dict[str, str]], limit: int = 8) -> None:
    if not events:
        return

    recent = events[-limit:]
    for event in recent:
        phase = str(event.get("phase", "")).lower()
        stage = _friendly_stage(str(event.get("stage", "")))
        detail = str(event.get("detail", ""))
        timestamp = str(event.get("time", ""))
        model = str(event.get("model", ""))

        if phase == "started":
            accent = "#d97706"
            bg = "#fffbeb"
            state = "In progress"
        elif phase == "completed":
            accent = "#16794c"
            bg = "#f0fdf4"
            state = "Complete"
        elif phase == "blocked":
            accent = "#b42318"
            bg = "#fef2f2"
            state = "Blocked"
        else:
            accent = "#475569"
            bg = "#f8fafc"
            state = phase.title() or "Event"

        meta_parts = [part for part in (timestamp, model) if part]
        meta_html = " · ".join(_esc(part) for part in meta_parts)
        st.markdown(
            f"""
            <div style="display:flex;align-items:flex-start;gap:14px;margin:8px 0;padding:12px 16px;border:1px solid #e2e8f0;border-left:4px solid {accent};border-radius:10px;background:#ffffff;">
                <div style="min-width:108px;">
                    <span style="display:inline-block;padding:2px 8px;border-radius:6px;background:{bg};color:{accent};font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.03em;">{_esc(state)}</span>
                </div>
                <div style="flex:1;min-width:0;">
                    <div style="font-size:14px;font-weight:700;color:#0f172a;">{_esc(stage)}</div>
                    <div style="font-size:13px;color:#334155;margin-top:3px;line-height:1.45;">{_esc(detail)}</div>
                    <div style="font-size:11.5px;color:#64748b;margin-top:5px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">{meta_html}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _render_workflow_stepper() -> None:
    has_ifc = bool(st.session_state.ifc_bytes)
    summary: AssessmentSummary | None = st.session_state.assessment_summary
    open_reviews = len(st.session_state.pending_reviews) + len(
        st.session_state.proxy_review_targets
    )
    has_gwp = bool(summary and summary.total_gwp_kgco2e is not None)

    step1_state = "done" if summary is not None else ("active" if has_ifc else "pending")
    step2_state = (
        "done"
        if (summary is not None and open_reviews == 0)
        else ("active" if open_reviews > 0 else "pending")
    )
    step3_state = "done" if has_gwp else ("active" if summary is not None else "pending")

    steps = [
        ("1", "Upload & Run", "IFC model & AI matching", step1_state),
        (
            "2",
            "Human Review",
            f"{open_reviews} open item(s)" if open_reviews else "Verify flagged items",
            step2_state,
        ),
        (
            "3",
            "Carbon Results",
            f"{summary.total_gwp_kgco2e:,.1f} kgCO2e" if has_gwp and summary else "Breakdown & export",
            step3_state,
        ),
    ]

    cols = st.columns(3, gap="small")
    for col, (num, title, subtitle, state) in zip(cols, steps):
        if state == "done":
            border = "#86EFAC"
            bg = "linear-gradient(135deg,#F0FDF4 0%,#ECFDF5 100%)"
            num_bg = "#059669"
            num_fg = "#FFFFFF"
            shadow = "0 2px 8px rgba(5,150,105,0.10)"
            badge_text = "✓"
        elif state == "active":
            border = "#FCD34D"
            bg = "linear-gradient(135deg,#FFFBEB 0%,#FEF3C7 100%)"
            num_bg = "#D97706"
            num_fg = "#FFFFFF"
            shadow = "0 4px 12px rgba(217,119,6,0.14)"
            badge_text = num
        else:
            border = "#E2E8F0"
            bg = "#F8FAFC"
            num_bg = "#CBD5E1"
            num_fg = "#334155"
            shadow = "none"
            badge_text = num

        col.markdown(
            f"""
            <div style="display:flex;align-items:center;gap:12px;padding:12px 14px;border:1px solid {border};background:{bg};border-radius:12px;margin-bottom:14px;box-shadow:{shadow};">
                <div style="width:28px;height:28px;border-radius:999px;background:{num_bg};color:{num_fg};display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:800;flex-shrink:0;">{badge_text}</div>
                <div style="min-width:0;">
                    <div style="font-size:13.5px;font-weight:700;color:#0F172A;line-height:1.2;">{_esc(title)}</div>
                    <div style="font-size:12px;color:#475569;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{_esc(subtitle)}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


@dataclass
class _AssessmentJob:
    workspace_id: str
    run_id: str
    status: Literal["running", "completed", "error"] = "running"
    events: list[dict[str, str]] = field(default_factory=list)
    pct: float = 0.02
    progress_text: str = "Starting assessment..."
    total_portions: int | None = None
    seen_targets: set[str] = field(default_factory=set)
    done_targets: set[str] = field(default_factory=set)
    pending_reviews: dict[str, ReviewRequest] = field(default_factory=dict)
    proxy_review_targets: list[str] = field(default_factory=list)
    review_answers: dict[str, str | ManualFactorInput] = field(default_factory=dict)
    summary: AssessmentSummary | None = None
    error: str | None = None
    synced: bool = False
    active_agent: str = ""
    active_model: str = ""
    active_is_llm: bool = False
    thinking_text: str = ""
    stream_text: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock)


@st.cache_resource
def _job_registry() -> dict[str, _AssessmentJob]:
    return {}


def _get_job(workspace_id: str | None) -> _AssessmentJob | None:
    if not workspace_id:
        return None
    return _job_registry().get(workspace_id)


def _is_job_running(workspace_id: str | None) -> bool:
    job = _get_job(workspace_id)
    if job is None:
        return False
    with job.lock:
        return job.status == "running"


def _sync_background_job() -> None:
    workspace_id = st.session_state.workspace_id
    job = _get_job(workspace_id)
    if job is None:
        return
    with job.lock:
        st.session_state.execution_events = list(job.events)
        st.session_state.active_run_id = job.run_id
        if job.status == "running":
            st.session_state.run_status = "running"
            return
        if job.synced:
            return
        if job.status == "completed":
            st.session_state.review_answers = dict(job.review_answers)
            st.session_state.pending_reviews = dict(job.pending_reviews)
            st.session_state.proxy_review_targets = list(job.proxy_review_targets)
            st.session_state.assessment_summary = job.summary
            st.session_state.last_error = None
            st.session_state.run_status = "completed"
        elif job.status == "error":
            st.session_state.last_error = job.error
            st.session_state.run_status = "error"
        job.synced = True


@st.fragment(run_every=0.5)
def _render_running_job_fragment(workspace_id: str) -> None:
    job = _get_job(workspace_id)
    if job is None:
        return
    with job.lock:
        status = job.status
        pct = job.pct
        text = job.progress_text
        events_snapshot = list(job.events)
        synced = job.synced
        agent = job.active_agent
        model = job.active_model
        is_llm = job.active_is_llm
        thinking = job.thinking_text
        stream = job.stream_text

    if status == "running":
        pct_clamped = min(1.0, max(0.0, pct))
        pct_display = round(pct_clamped * 100, 1)
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:6px;">
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span class="cm-live-dot"></span>
                        <span style="font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#059669;">Live Assessment Running</span>
                    </div>
                    <span style="font-size:12px;font-weight:700;color:#065F46;background:#ECFDF5;border:1px solid #A7F3D0;padding:2px 9px;border-radius:999px;">{pct_display:.0f}%</span>
                </div>
                <div style="font-size:13px;font-weight:500;color:#0F172A;margin-bottom:8px;">{_esc(text[:140])}</div>
                <div style="width:100%;height:9px;background:#E2E8F0;border-radius:999px;overflow:hidden;margin-bottom:10px;">
                    <div style="width:{pct_display:.1f}%;height:100%;background:linear-gradient(90deg,#059669 0%,#10B981 100%);border-radius:999px;transition:width 0.3s ease;"></div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if events_snapshot:
                _render_current_execution(events_snapshot)
            if agent:
                if thinking:
                    kind_label = "Thinking"
                    body_text = thinking
                elif stream:
                    kind_label = "Streaming output" if is_llm else "Result"
                    body_text = stream
                elif is_llm:
                    kind_label = "Calling"
                    body_text = "Waiting for agent response..."
                elif model == "deterministic-rules-v1":
                    kind_label = "Rules"
                    body_text = "Evaluating deterministic EPD admissibility rules..."
                else:
                    kind_label = "Processing"
                    body_text = "Checking cache and IFC evidence..."
                header_badge = _badge_html(
                    f"Agent: {agent}" if is_llm else f"Stage: {agent}",
                    "info" if is_llm else "neutral",
                )
                model_pill = _badge_html(model, "neutral") if model else ""
                st.markdown(
                    f"""
                    <div style="margin:8px 0 2px 0;padding:12px 14px;border:1px solid #1E293B;border-radius:10px;background:#0F172A;">
                        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
                            <div style="display:flex;align-items:center;gap:8px;">
                                {header_badge}
                                <span style="font-size:12px;font-weight:600;color:#CBD5E1;">{_esc(kind_label)}</span>
                            </div>
                            {model_pill}
                        </div>
                        <div style="max-height:130px;overflow-y:auto;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;line-height:1.5;color:#E2E8F0;white-space:pre-wrap;word-break:break-word;">{_esc(body_text[-1500:])}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    elif not synced:
        st.rerun(scope="app")


def _run_assessment_pass(store: SQLiteWorkspaceStore) -> None:
    ifc_bytes = st.session_state.ifc_bytes
    if not ifc_bytes or not st.session_state.ifc_name:
        st.error("Upload an IFC file before starting the assessment.")
        return
    if len(ifc_bytes) > cfg.max_ifc_size_mb * 1024 * 1024:
        st.error(f"The IFC file exceeds the {cfg.max_ifc_size_mb} MB size limit.")
        return
    workspace_id = st.session_state.workspace_id
    if _is_job_running(workspace_id):
        return

    run_id = uuid.uuid4().hex
    store.start_run(workspace_id, run_id)
    st.session_state.active_run_id = run_id
    st.session_state.run_status = "running"
    st.session_state.execution_events = []
    st.session_state.last_error = None

    ifc_name = Path(st.session_state.ifc_name).name
    review_answers = dict(st.session_state.review_answers)
    approved_proxy_targets = set(st.session_state.approved_proxy_targets)
    db_path = cfg.db_path

    job = _AssessmentJob(
        workspace_id=workspace_id,
        run_id=run_id,
        review_answers=review_answers,
    )
    _job_registry()[workspace_id] = job

    def _update_job_progress(event: WorkflowProgress) -> None:
        stage = event.stage
        phase = event.phase
        if stage == "IFC_IMPORT":
            if phase == "started":
                job.pct = max(job.pct, 0.05)
                label = "Importing IFC model..."
            else:
                match = re.search(r"(\d+)\s+material portions", event.detail)
                if match:
                    job.total_portions = max(1, int(match.group(1)))
                job.pct = max(job.pct, 0.12)
                label = f"IFC imported — {event.detail}"
        elif stage == "EPD_LOAD":
            job.pct = max(job.pct, 0.15 if phase == "started" else 0.20)
            label = f"{_friendly_stage(stage)} — {event.detail}"
        elif stage in ("INTERPRET", "MATCH", "INFER", "HUMAN_REVIEW"):
            if event.target and event.target != "assessment-wide":
                job.seen_targets.add(event.target)
                if (
                    (stage in ("MATCH", "INFER") and phase == "completed")
                    or stage == "HUMAN_REVIEW"
                ):
                    job.done_targets.add(event.target)
            total = job.total_portions
            seen = len(job.seen_targets)
            done = len(job.done_targets)
            if total:
                frac = min(1.0, (done + 0.5 * max(0, seen - done)) / total)
                job.pct = max(job.pct, 0.20 + 0.70 * frac)
                counter = f" ({min(seen, total)}/{total})"
            else:
                job.pct = min(0.88, job.pct + 0.02)
                counter = ""
            label = f"{_friendly_stage(stage)}{counter} — {event.detail}"
        elif stage == "CALCULATE":
            job.pct = 0.93 if phase == "started" else 1.0
            label = "Calculating carbon..." if phase == "started" else "Assessment complete"
        else:
            label = f"{_friendly_stage(stage)} — {event.detail}"
        job.progress_text = label[:140]

    def _worker() -> None:
        thread_store = SQLiteWorkspaceStore(db_path)
        pending: dict[str, ReviewRequest] = {}
        requests_seen: dict[str, ReviewRequest] = {}

        def progress_callback(event: WorkflowProgress) -> None:
            line = _progress_label(event)
            event_record = {
                "time": line.split(" | ", 1)[0],
                "phase": event.phase,
                "stage": event.stage,
                "model": event.model_id or "",
                "target": event.target,
                "detail": event.detail,
                "line": line,
            }
            thread_store.append_event(workspace_id, run_id, event_record)
            with job.lock:
                job.events.append(event_record)
                if event.phase == "started" and event.stage in (
                    "INTERPRET",
                    "MATCH",
                    "INFER",
                    "CALCULATE",
                ):
                    job.active_agent = event.stage
                    job.active_model = event.model_id or ""
                    job.active_is_llm = False
                    job.thinking_text = ""
                    job.stream_text = ""
                elif (
                    event.phase == "completed"
                    and event.stage in ("INTERPRET", "MATCH", "INFER", "CALCULATE")
                    and not job.thinking_text
                    and not job.stream_text
                ):
                    cache_note = " (cached)" if event.cache_hit else ""
                    job.stream_text = f"{event.detail}{cache_note}"
                _update_job_progress(event)

        def stream_listener(
            agent_name: str, model_id: str, kind: str, chunk: str
        ) -> None:
            with job.lock:
                if kind == "start":
                    job.active_agent = agent_name.upper()
                    job.active_model = model_id
                    job.active_is_llm = True
                    job.thinking_text = ""
                    job.stream_text = ""
                elif kind == "thinking":
                    job.thinking_text += chunk
                elif kind == "text":
                    job.stream_text += chunk

        def human_review_callback(
            request: ReviewRequest,
        ) -> str | ManualFactorInput | None:
            key = _review_key(request)
            requests_seen[key] = request
            if key in review_answers:
                return review_answers[key]
            pending[key] = request
            thread_store.save_review_state(
                workspace_id,
                pending={k: _serialize_request(v) for k, v in pending.items()},
                answers={k: _serialize_answer(v) for k, v in review_answers.items()},
                approved_proxy_targets=approved_proxy_targets,
            )
            return None

        token = set_stream_listener(stream_listener)
        try:
            with tempfile.TemporaryDirectory(prefix="carbonmatch-gui-") as directory:
                root = Path(directory)
                ifc_path = root / ifc_name
                ifc_path.write_bytes(ifc_bytes)
                summary = run_assessment(
                    ifc_path,
                    epd_path=None,
                    db_path=db_path,
                    agents_enabled=True,
                    progress_callback=progress_callback,
                    human_review_callback=human_review_callback,
                    defer_gwp_until_resolved=True,
                    reviewed_targets=approved_proxy_targets,
                )
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            thread_store.finish_run(
                workspace_id,
                run_id,
                status="error",
                error_text=str(exc),
            )
            with job.lock:
                job.error = str(exc)
                job.status = "error"
            return
        finally:
            reset_stream_listener(token)

        portions_by_target = {
            f"{portion.global_id}#{portion.portion_index}": portion
            for portion in summary.portions
        }
        for key, request in requests_seen.items():
            portion = portions_by_target.get(request.target)
            if request.kind == "material_class":
                resolved = bool(
                    portion
                    and portion.resolved_material != "unknown_material"
                    and portion.material_basis != "unresolved"
                )
            elif request.kind == "analogue_epds":
                resolved = bool(
                    portion
                    and portion.assigned_factor
                    and portion.assigned_factor.tier == 3
                )
            else:
                resolved = bool(
                    portion
                    and portion.assigned_factor
                    and portion.assigned_factor.basis.kind == "user_supplied"
                )
            if key in review_answers and not resolved:
                review_answers.pop(key, None)
                pending[key] = request

        proxy_targets = [
            f"{portion.global_id}#{portion.portion_index}"
            for portion in summary.portions
            if portion.ifc_class == "IfcBuildingElementProxy"
            and portion.flagged
            and f"{portion.global_id}#{portion.portion_index}"
            not in approved_proxy_targets
        ]
        thread_store.finish_run(
            workspace_id,
            run_id,
            status="completed",
            summary_json=summary.model_dump_json(),
        )
        thread_store.save_review_state(
            workspace_id,
            pending={k: _serialize_request(v) for k, v in pending.items()},
            answers={k: _serialize_answer(v) for k, v in review_answers.items()},
            approved_proxy_targets=approved_proxy_targets,
        )
        with job.lock:
            job.pending_reviews = pending
            job.proxy_review_targets = proxy_targets
            job.review_answers = review_answers
            job.summary = summary
            job.pct = 1.0
            job.progress_text = "Assessment complete"
            job.status = "completed"

    threading.Thread(target=_worker, daemon=True).start()
    st.rerun()


def _render_assessment_page(store: SQLiteWorkspaceStore) -> None:
    ws_short = (st.session_state.workspace_id or "")[:8]
    render_page_header(
        "Workflow · Step 1",
        "New assessment",
        "Upload an IFC building model and run an evidence-backed embodied carbon assessment.",
        right_badge=f"Workspace · {ws_short}" if ws_short else None,
    )
    _render_workflow_stepper()
    if _is_job_running(st.session_state.workspace_id):
        _render_running_job_fragment(st.session_state.workspace_id)

    upload_col, action_col = st.columns([1.25, 1.0], gap="large")

    with upload_col, st.container(border=True):
            st.subheader("1. IFC model")
            st.caption("Upload an Industry Foundation Classes (.ifc) file up to the configured size limit.")
            ifc_upload = st.file_uploader(
                "Choose an IFC file",
                type=["ifc"],
                key="ifc_upload",
                max_upload_size=cfg.max_ifc_size_mb,
            )
            if ifc_upload is not None:
                st.session_state.ifc_bytes = ifc_upload.getvalue()
                st.session_state.ifc_name = Path(ifc_upload.name).name
            if st.session_state.ifc_name and st.session_state.ifc_bytes is not None:
                size_label = _format_bytes(len(st.session_state.ifc_bytes))
                st.success(f"Loaded: {st.session_state.ifc_name} ({size_label})")
            else:
                render_empty_state(
                    "model",
                    "No IFC model loaded",
                    "Upload a .ifc building model above to begin your embodied carbon assessment.",
                )
            _update_input_fingerprint(store)

    with action_col, st.container(border=True):
            st.subheader("2. Readiness & execution")
            has_ifc = bool(st.session_state.ifc_bytes)
            corpora = store.list_epd_corpora()
            epd_count = corpora[0]["record_count"] if corpora else 0
            open_reviews = len(st.session_state.pending_reviews) + len(
                st.session_state.proxy_review_targets
            )

            st.markdown(
                f"""
                <div style="display:flex;flex-direction:column;gap:8px;margin:6px 0 14px 0;">
                    <div style="display:flex;justify-content:space-between;align-items:center;font-size:13px;">
                        <span style="color:#475569;">IFC Model</span>
                        {_badge_html("Ready" if has_ifc else "Required", "success" if has_ifc else "warning")}
                    </div>
                    <div style="display:flex;justify-content:space-between;align-items:center;font-size:13px;">
                        <span style="color:#475569;">EPD Corpus (SQLite)</span>
                        {_badge_html(f"{epd_count} records" if epd_count else "Empty", "info" if epd_count else "neutral")}
                    </div>
                    <div style="display:flex;justify-content:space-between;align-items:center;font-size:13px;">
                        <span style="color:#475569;">Open Review Items</span>
                        {_badge_html(f"{open_reviews} pending" if open_reviews else "None", "warning" if open_reviews else "neutral")}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            st.caption(
                "GWP calculation waits until every required material and factor review is resolved."
            )
            running = _is_job_running(st.session_state.workspace_id)
            if st.button(
                "Assessment running..." if running else "Start assessment",
                type="primary",
                disabled=(not has_ifc) or running,
                use_container_width=True,
            ):
                _run_assessment_pass(store)

    summary: AssessmentSummary | None = st.session_state.assessment_summary
    open_reviews = len(st.session_state.pending_reviews) + len(
        st.session_state.proxy_review_targets
    )
    if summary is not None:
        nav_col1, nav_col2 = st.columns([3, 1], vertical_alignment="center")
        if summary.total_gwp_kgco2e is not None:
            nav_col1.success(
                f"Assessment complete — Total GWP: {summary.total_gwp_kgco2e:,.3f} kgCO2e "
                f"across {summary.total_portions} material portions."
            )
            if nav_col2.button("Open Results →", use_container_width=True):
                st.session_state.current_page = "Results"
                st.rerun()
        elif open_reviews > 0:
            nav_col1.warning(
                f"Assessment paused for human review: {open_reviews} item(s) require confirmation before GWP is released."
            )
            if nav_col2.button("Open Review queue →", use_container_width=True):
                st.session_state.current_page = "Review queue"
                st.rerun()

    if st.session_state.last_error:
        st.error(st.session_state.last_error)
    if st.session_state.execution_events and not _is_job_running(st.session_state.workspace_id):
        st.subheader("Current execution")
        _render_current_execution(st.session_state.execution_events)


def _refresh_epd_corpus(store: SQLiteWorkspaceStore) -> bool:
    with st.status("Refreshing supported EPD sources...", expanded=True) as status:
        st.write("Fetching EPD Australasia")
        st.write("Fetching ÖKOBAUDAT")
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "refresh_epds.py"),
                ],
                cwd=PROJECT_ROOT,
                capture_output=True,
                text=True,
                timeout=900,
                check=True,
            )
            corpus_path = resolve_epd_corpus_path()
            records = [
                record.model_dump(mode="json")
                for record in load_epd_corpus(corpus_path)
            ]
            store.save_epd_corpus(
                st.session_state.workspace_id,
                source_name=str(corpus_path),
                records=records,
            )
            status.update(
                label=f"EPD refresh complete: {len(records)} records",
                state="complete",
            )
            if completed.stdout:
                st.caption(completed.stdout[-2000:])
            return True
        except subprocess.CalledProcessError as exc:
            status.update(label="EPD refresh failed", state="error")
            details = (exc.stderr or exc.stdout or "").strip()
            st.error(f"{exc}\n\n{details[-2000:]}" if details else str(exc))
            return False
        except (
            subprocess.TimeoutExpired,
            OSError,
            ValueError,
            json.JSONDecodeError,
        ) as exc:
            status.update(label="EPD refresh failed", state="error")
            st.error(str(exc))
            return False


def _render_epd_library_page(store: SQLiteWorkspaceStore) -> None:
    render_page_header(
        "Reference Data",
        "EPD Library",
        "Browse stored Environmental Product Declarations and refresh supported public sources.",
        right_badge="Public EPD Sources",
    )

    corpora = store.list_epd_corpora()
    if not corpora:
        corpus_path = resolve_epd_corpus_path()
        try:
            records = [
                record.model_dump(mode="json")
                for record in load_epd_corpus(corpus_path)
            ]
            if records:
                store.save_epd_corpus(
                    st.session_state.workspace_id,
                    source_name=str(corpus_path),
                    records=records,
                )
                corpora = store.list_epd_corpora()
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    with st.container(border=True):
        source_col, refresh_col = st.columns([3, 1], gap="large", vertical_alignment="center")
        with source_col:
            st.markdown(
                f"""
                <div style="font-size:14px;font-weight:700;color:#0f172a;margin-bottom:6px;">Supported live sources</div>
                <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
                    {_badge_html("EPD Australasia", "success")}
                    {_badge_html("ÖKOBAUDAT", "success")}
                    {_badge_html("EC3 (Roadmap)", "neutral")}
                </div>
                """,
                unsafe_allow_html=True,
            )
        with refresh_col:
            refresh_requested = st.button(
                "Refresh EPD sources",
                type="primary",
                use_container_width=True,
            )
            if refresh_requested:
                refreshed = _refresh_epd_corpus(store)
                if refreshed:
                    st.session_state.epd_bytes = None
                    st.session_state.epd_name = None
                    st.session_state.use_uploaded_epd = False
                    st.rerun()

    corpora = store.list_epd_corpora()
    if not corpora:
        st.info(
            "No EPD corpora have been saved in SQLite yet. Refresh the supported "
            "sources above or run an assessment."
        )
        return

    corpus_labels = {
        corpus["corpus_hash"]: (
            f"{corpus['source_name']} · {corpus['record_count']} records"
        )
        for corpus in corpora
    }
    selected_hash = st.selectbox(
        "Corpus",
        options=[corpus["corpus_hash"] for corpus in corpora],
        format_func=lambda corpus_hash: corpus_labels[corpus_hash],
    )
    records = store.list_epd_records(selected_hash)

    search, material, country, tier_col = st.columns([2, 1, 1, 1], gap="small")
    with search:
        search_text = st.text_input(
            "Search",
            placeholder="EPD ID, product name, or source",
        )
    with material:
        material_options = sorted(
            {record["material_class"] for record in records}
        )
        material_filter = st.selectbox(
            "Material",
            options=["All"] + material_options,
        )
    with country:
        country_options = sorted(
            {record.get("country", "AU") for record in records}
        )
        country_filter = st.selectbox(
            "Country",
            options=["All"] + country_options,
        )
    with tier_col:
        tier_options = sorted(
            {record["tier_type"].replace("_", " ").title() for record in records}
        )
        tier_filter = st.selectbox(
            "Type",
            options=["All"] + tier_options,
        )

    query = search_text.strip().lower()
    filtered = [
        record
        for record in records
        if (
            not query
            or query
            in " ".join(
                (
                    record["epd_id"],
                    record["name"],
                    record["material_class"],
                    record.get("source", ""),
                )
            ).lower()
        )
        and (
            material_filter == "All"
            or record["material_class"] == material_filter
        )
        and (
            country_filter == "All"
            or record.get("country", "AU") == country_filter
        )
        and (
            tier_filter == "All"
            or record["tier_type"].replace("_", " ").title() == tier_filter
        )
    ]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Corpus records", len(records))
    k2.metric("Records shown", len(filtered))
    k3.metric("Material classes", len(material_options))
    k4.metric("Countries", len(country_options))

    paged_epds, _ = paginate_items(
        filtered,
        "epd_library",
        default_page_size=25,
        item_label="EPDs",
    )
    st.dataframe(
        [
            {
                "EPD ID": record["epd_id"],
                "Product": record["name"],
                "Material": record["material_class"],
                "Type": record["tier_type"].replace("_", " ").title(),
                "Unit": record["declared_unit"],
                "GWP (A1-A3)": record["gwp_total"],
                "Valid until": record["valid_until"],
                "Country": record.get("country", "AU"),
                "Source": record.get("source", ""),
            }
            for record in paged_epds
        ],
        column_config={
            "GWP (A1-A3)": st.column_config.NumberColumn(
                "GWP (A1-A3)", format="%.3f"
            ),
        },
        use_container_width=True,
        hide_index=True,
        height=520,
    )


def _render_execution_page(store: SQLiteWorkspaceStore) -> None:
    render_page_header(
        "Audit & Telemetry",
        "Execution history",
        "Inspect stage-by-stage execution timelines, AI agent decisions, and token usage.",
        right_badge="SQLite Audit Log",
    )
    runs = store.list_runs(st.session_state.workspace_id)
    if not runs:
        render_empty_state(
            "history",
            "No execution runs yet",
            "Run an assessment to inspect IFC import, EPD loading, AI agent, review, and calculation stages.",
        )
        return
    run_ids = [run["run_id"] for run in runs]
    current_run_id = st.session_state.active_run_id
    selected_run_id = st.selectbox(
        "Assessment pass",
        options=run_ids,
        index=run_ids.index(current_run_id)
        if current_run_id in run_ids
        else 0,
        format_func=lambda run_id: next(
            f"{run['started_at']} · {run['status']}"
            for run in runs
            if run["run_id"] == run_id
        ),
    )
    run = store.load_run(st.session_state.workspace_id, selected_run_id)
    if run is None:
        st.error("The selected execution pass could not be loaded from SQLite.")
        return

    status_raw = str(run["status"])
    status_label = status_raw.replace("_", " ").title()
    events = run["events"]
    summary = (
        AssessmentSummary.model_validate_json(run["summary_json"])
        if run["summary_json"]
        else None
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Run status", status_label)
    k2.metric("Recorded events", len(events))
    if summary:
        k3.metric(
            "Tokens (in / out)",
            f"{summary.total_tokens_in:,} / {summary.total_tokens_out:,}",
        )
        cache_hits = summary.cache_stats.get("hits", 0)
        k4.metric(
            "Estimated cost",
            f"${summary.total_cost_usd:.4f}",
            delta=f"{cache_hits} cache hits",
        )
    else:
        k3.metric("Tokens (in / out)", "—")
        k4.metric("Estimated cost", "—")

    tab_timeline, tab_decisions = st.tabs(["Stage timeline", "Agent & rule decisions"])

    with tab_timeline:
        if not events:
            st.info("No execution events were recorded for this pass.")
        else:
            paged_events, _ = paginate_items(
                events,
                "exec_timeline",
                default_page_size=15,
                item_label="events",
            )
            _render_live_progress(paged_events, limit=len(paged_events))

    with tab_decisions:
        if not summary or not summary.audit_records:
            st.info("No agent or rule audit records were saved for this pass.")
        else:
            agents = sorted({str(r["agent"]).upper() for r in summary.audit_records})
            f1, f2 = st.columns([2, 1])
            agent_filter = f1.multiselect("Filter by agent", options=agents, default=agents)
            cache_filter = f2.selectbox("Cache status", options=["All", "Cache hits only", "Fresh calls only"])

            filtered_records = [
                record
                for record in summary.audit_records
                if str(record["agent"]).upper() in agent_filter
                and (
                    cache_filter == "All"
                    or (cache_filter == "Cache hits only" and record["cache_hit"])
                    or (cache_filter == "Fresh calls only" and not record["cache_hit"])
                )
            ]
            target_labels = {
                f"{p.global_id}#{p.portion_index}": (
                    f"{p.name or p.ifc_class}"
                    + (f" ({p.container})" if p.container else "")
                )
                for p in summary.portions
            }
            paged_records, start_idx = paginate_items(
                filtered_records,
                "exec_decisions",
                default_page_size=15,
                item_label="decisions",
            )
            for index, record in enumerate(paged_records, start=start_idx + 1):
                cache_tag = " · cached" if record["cache_hit"] else ""
                target_key = f"{record['global_id']}#{record['portion_index']}"
                target_label = target_labels.get(target_key, target_key)
                title = (
                    f"{index}. {record['agent'].upper()} | {record['model_id']} | "
                    f"{target_label}{cache_tag}"
                )
                with st.expander(title):
                    st.json(record["decision"])
                    st.caption(
                        f"Prompt version: {record['prompt_version']} · "
                        f"tokens in/out: {record['tokens_in']}/{record['tokens_out']} · "
                        f"cache hit: {record['cache_hit']}"
                    )


def _render_review_request(
    store: SQLiteWorkspaceStore,
    key: str,
    request: ReviewRequest,
    display_label: str | None = None,
) -> None:
    widget_key = _request_widget_key(request)
    existing = st.session_state.review_answers.get(key)
    is_saved = key in st.session_state.review_answers
    heading = display_label or request.target
    kind_label = request.kind.replace("_", " ").title()
    conf_badge = (
        f" {_badge_html(f'Conf {request.confidence:.0%}', 'neutral')}"
        if request.confidence is not None
        else ""
    )
    status_badge = _badge_html(
        "Saved" if is_saved else "Needs decision",
        "success" if is_saved else "warning",
    )

    with st.form(f"review-{widget_key}", border=True):
        st.markdown(
            f"""
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px;">
                <div style="font-size:14.5px;font-weight:700;color:#0f172a;">{_esc(heading)} <span style="font-weight:500;color:#64748b;font-size:13px;">· {_esc(kind_label)}</span></div>
                <div style="display:flex;gap:6px;align-items:center;flex-shrink:0;">{conf_badge}{status_badge}</div>
            </div>
            <div style="font-size:12.5px;color:#475569;margin-bottom:8px;line-height:1.4;">{_esc(request.reason)}</div>
            """,
            unsafe_allow_html=True,
        )

        result: Any = None
        validation_message = ""
        if request.kind == "material_class":
            default_material = (
                existing if isinstance(existing, str) else request.suggested_value
            )
            in_col, btn_col = st.columns([4, 1], vertical_alignment="bottom")
            with in_col:
                result = st.text_input(
                    "Material class",
                    value=default_material,
                    key=f"material-{widget_key}",
                    label_visibility="collapsed",
                    placeholder="Enter material class...",
                )
            with btn_col:
                submitted = st.form_submit_button(
                    "Save",
                    use_container_width=True,
                )
        elif request.kind == "analogue_epds":
            if request.candidates:
                st.dataframe(
                    [
                        {
                            "EPD ID": candidate.epd_id,
                            "Product": candidate.name,
                            "Material": candidate.material_class,
                            "Unit": candidate.declared_unit,
                            "GWP": candidate.gwp_total,
                            "Country": candidate.country,
                        }
                        for candidate in request.candidates
                    ],
                    column_config={
                        "GWP": st.column_config.NumberColumn("GWP", format="%.3f"),
                    },
                    use_container_width=True,
                    hide_index=True,
                    height=min(180, 38 + 35 * len(request.candidates)),
                )
                candidate_ids = [
                    candidate.epd_id for candidate in request.candidates
                ]
                existing_ids = (
                    existing.split(",")
                    if isinstance(existing, str)
                    else request.suggested_value.split(",")
                )
                defaults = [
                    epd_id.strip()
                    for epd_id in existing_ids
                    if epd_id.strip() in candidate_ids
                ]
                sel_col, btn_col = st.columns([4, 1], vertical_alignment="bottom")
                with sel_col:
                    result = st.multiselect(
                        "Select up to 8 EPDs",
                        options=candidate_ids,
                        default=defaults,
                        key=f"epds-{widget_key}",
                    )
                with btn_col:
                    submitted = st.form_submit_button(
                        "Save",
                        use_container_width=True,
                    )
            else:
                st.warning("There are no admissible EPD candidates to select.")
                submitted = st.form_submit_button("Save", disabled=True)
        else:
            if request.available_quantities:
                st.markdown(
                    " ".join(_badge_html(q, "info") for q in request.available_quantities),
                    unsafe_allow_html=True,
                )
            if not request.available_units:
                st.warning(
                    "No usable IFC quantity is available, so a manual factor "
                    "cannot be applied."
                )
                submitted = st.form_submit_button("Save", disabled=True)
            else:
                existing_factor = (
                    existing if isinstance(existing, ManualFactorInput) else None
                )
                u_col, v_col, s_col = st.columns([1, 1.2, 1.5])
                with u_col:
                    unit = st.selectbox(
                        "Unit",
                        options=list(request.available_units),
                        index=(
                            request.available_units.index(existing_factor.unit)
                            if existing_factor
                            and existing_factor.unit in request.available_units
                            else 0
                        ),
                        key=f"unit-{widget_key}",
                    )
                with v_col:
                    value = st.number_input(
                        f"GWP (kgCO2e/{unit})",
                        value=existing_factor.value if existing_factor else 0.0,
                        format="%.6f",
                        key=f"factor-{widget_key}",
                    )
                with s_col:
                    source = st.text_input(
                        "Source (optional)",
                        value=(
                            existing_factor.source or ""
                            if existing_factor
                            else ""
                        ),
                        key=f"source-{widget_key}",
                    )
                chk_col, btn_col = st.columns([4, 1], vertical_alignment="center")
                with chk_col:
                    confirmed = st.checkbox(
                        "Confirm factor for calculation",
                        value=False,
                        key=f"confirm-{widget_key}",
                    )
                with btn_col:
                    submitted = st.form_submit_button(
                        "Save",
                        use_container_width=True,
                    )
                result = ManualFactorInput(
                    value=value,
                    unit=unit,
                    source=source.strip() or None,
                )
                if not confirmed:
                    validation_message = (
                        "Confirm the user-supplied factor before saving."
                    )

        if submitted:
            if request.kind == "material_class":
                material = str(result).strip()
                if material:
                    st.session_state.review_answers[key] = material
                    for downstream_kind in ("analogue_epds", "manual_factor"):
                        st.session_state.review_answers.pop(
                            f"{request.target}|{downstream_kind}", None
                        )
                    _persist_review_state(store)
                    st.success("Material decision saved.")
                else:
                    st.error("Enter a material class before saving.")
            elif request.kind == "analogue_epds":
                selected = result or []
                if not selected or len(selected) > 8:
                    st.error("Select between 1 and 8 admissible EPDs.")
                else:
                    st.session_state.review_answers[key] = ", ".join(selected)
                    _persist_review_state(store)
                    st.success("EPD selection saved; confidence will be checked again.")
            elif validation_message:
                st.error(validation_message)
            elif isinstance(result, ManualFactorInput) and math.isfinite(result.value):
                st.session_state.review_answers[key] = result
                _persist_review_state(store)
                st.success("Manual factor saved; it will remain marked User-supplied.")
            else:
                st.error("Enter a finite numeric factor.")


def _render_review_page(store: SQLiteWorkspaceStore) -> None:
    pending: dict[str, ReviewRequest] = st.session_state.pending_reviews
    proxy_targets: list[str] = st.session_state.proxy_review_targets
    open_total = len(pending) + len(proxy_targets)
    render_page_header(
        "Workflow · Step 2",
        "Review queue",
        "Resolve flagged materials, low-confidence EPD analogues, and proxy elements.",
        right_badge=f"{open_total} open item(s)" if open_total else "All clear",
    )
    if not pending and not proxy_targets:
        summary: AssessmentSummary | None = st.session_state.assessment_summary
        if summary and summary.total_gwp_kgco2e is not None:
            st.success("No open review items. GWP calculation is complete.")
            if st.button("View assessment results →", type="primary"):
                st.session_state.current_page = "Results"
                st.rerun()
        elif summary:
            st.warning(
                "No interactive item is currently available, but one or more "
                "materials or factors remain unresolved. Check the execution log."
            )
        else:
            render_empty_state(
                "review",
                "Review queue is empty",
                "Run an assessment to populate flagged materials, analogues, and proxy elements for review.",
            )
        return

    saved_pending_count = sum(
        1 for key in pending if key in st.session_state.review_answers
    )
    saved_proxy_count = sum(
        1 for target in proxy_targets if target in st.session_state.approved_proxy_targets
    )
    total_open = len(pending) + len(proxy_targets)
    total_saved = saved_pending_count + saved_proxy_count

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Open items", total_open)
    k2.metric("Saved & ready", total_saved)
    k3.metric("Remaining", total_open - total_saved)
    k4.metric("Proxy reviews", len(proxy_targets))

    st.write(
        "Resolve each item below. The application reruns the assessment with your "
        "decisions; if a selected EPD set is still below the confidence threshold, "
        "it returns to this queue."
    )
    summary_for_labels: AssessmentSummary | None = st.session_state.assessment_summary
    portions_map = (
        {
            f"{portion.global_id}#{portion.portion_index}": portion
            for portion in summary_for_labels.portions
        }
        if summary_for_labels
        else {}
    )

    def _portion_label(target: str) -> str | None:
        portion = portions_map.get(target)
        if portion is None:
            return None
        return (
            f"{portion.name or portion.ifc_class}"
            + (f" ({portion.container})" if portion.container else "")
        )

    material_items = [
        (key, request)
        for key, request in pending.items()
        if request.kind == "material_class"
    ]
    other_items = [
        (key, request)
        for key, request in pending.items()
        if request.kind != "material_class"
    ]
    other_total = len(other_items) + len(proxy_targets)

    tab_material, tab_other = st.tabs(
        [
            f"Material ({len(material_items)})",
            f"EPD, Factor & Proxy ({other_total})",
        ]
    )

    with tab_material:
        if not material_items:
            st.info("No material classification items require review.")
        else:
            paged_material, _ = paginate_items(
                material_items,
                "review_material",
                default_page_size=10,
                page_sizes=(5, 10, 20, 50),
                item_label="material items",
            )
            for key, request in paged_material:
                _render_review_request(
                    store,
                    key,
                    request,
                    display_label=_portion_label(request.target),
                )

    with tab_other:
        if not other_items and not proxy_targets:
            st.info("No EPD, manual factor, or proxy-element items require review.")
        if other_items:
            paged_other, _ = paginate_items(
                other_items,
                "review_other",
                default_page_size=10,
                page_sizes=(5, 10, 20, 50),
                item_label="factor items",
            )
            for key, request in paged_other:
                _render_review_request(
                    store,
                    key,
                    request,
                    display_label=_portion_label(request.target),
                )

        if proxy_targets:
            st.subheader("Proxy-element technical review")
            for target in proxy_targets:
                portion = portions_map.get(target)
                if portion is None:
                    continue
                with st.form(f"proxy-review-{hashlib.sha1(target.encode()).hexdigest()[:12]}"):
                    st.write(
                        f"**{portion.name or portion.ifc_class}** · "
                        f"{portion.resolved_material} · "
                        f"{portion.assigned_factor.basis.kind if portion.assigned_factor else 'unresolved'}"
                    )
                    if portion.assigned_factor:
                        st.write(
                            f"Factor: {portion.assigned_factor.value:g} "
                            f"kgCO2e/{portion.assigned_factor.unit}"
                        )
                    approved = st.checkbox(
                        "I reviewed this proxy assignment and approve using it",
                        key=f"approve-{hashlib.sha1(target.encode()).hexdigest()[:12]}",
                    )
                    submitted = st.form_submit_button("Save proxy review")
                if submitted:
                    if approved:
                        st.session_state.approved_proxy_targets.add(target)
                        _persist_review_state(store)
                        st.success("Proxy assignment approved.")
                    else:
                        st.error("Approve the assignment or leave it in the review queue.")

    has_saved_decisions = total_saved > 0
    running = _is_job_running(st.session_state.workspace_id)
    st.divider()
    if st.button(
        "Assessment running..."
        if running
        else f"Apply saved decisions and continue ({total_saved} ready)",
        type="primary",
        disabled=(not has_saved_decisions) or running,
        use_container_width=True,
    ):
        _run_assessment_pass(store)


def _portions_to_csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _render_results_page() -> None:
    summary: AssessmentSummary | None = st.session_state.assessment_summary
    badge = None
    if summary and summary.total_gwp_kgco2e is not None:
        badge = f"{summary.total_gwp_kgco2e:,.1f} kgCO2e"
    render_page_header(
        "Workflow · Step 3",
        "Assessment results",
        "Review embodied carbon totals, material breakdowns, and exportable reports.",
        right_badge=badge,
    )
    if summary is None:
        render_empty_state(
            "results",
            "No assessment results yet",
            "Upload an IFC model and run an assessment to view embodied carbon breakdowns and exports.",
        )
        return

    if summary.total_gwp_kgco2e is None:
        warn_col, btn_col = st.columns([3, 1], vertical_alignment="center")
        warn_col.warning(
            "GWP has not been calculated. Resolve the open material and factor "
            "reviews first; no partial GWP values are shown."
        )
        if btn_col.button("Go to Review queue →", type="primary", use_container_width=True):
            st.session_state.current_page = "Review queue"
            st.rerun()

        resolved_count = sum(1 for p in summary.portions if p.assigned_factor is not None)
        unresolved_count = len(summary.portions) - resolved_count
        k1, k2, k3 = st.columns(3)
        k1.metric("Review queue items", len(st.session_state.pending_reviews))
        k2.metric("Portions resolved", resolved_count)
        k3.metric("Portions needing review", unresolved_count)

        paged_unresolved, _ = paginate_items(
            summary.portions,
            "results_unresolved",
            default_page_size=25,
            item_label="portions",
        )
        st.dataframe(
            [
                {
                    "Element": portion.name or portion.global_id,
                    "IFC Class": portion.ifc_class,
                    "Portion": portion.portion_index,
                    "Material": portion.resolved_material,
                    "Quantity": portion.quantity_display,
                    "Factor status": (
                        "Resolved"
                        if portion.assigned_factor is not None
                        else "Needs review"
                    ),
                    "Review flag": portion.flag_reason or "",
                }
                for portion in paged_unresolved
            ],
            use_container_width=True,
            hide_index=True,
        )
        return

    total_tco2e = summary.total_gwp_kgco2e / 1000.0
    cache_hits = summary.cache_stats.get("hits", 0)
    cache_misses = summary.cache_stats.get("misses", 0)
    cache_total = cache_hits + cache_misses
    hit_rate = (cache_hits / cache_total * 100.0) if cache_total else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Total GWP (kgCO2e)",
        f"{summary.total_gwp_kgco2e:,.3f}",
        delta=f"{total_tco2e:,.2f} tCO2e",
        delta_color="off",
    )
    k2.metric(
        "Elements / Portions",
        f"{summary.total_elements} / {summary.total_portions}",
    )
    k3.metric(
        "EPD Corpus",
        f"{summary.epd_record_count} records",
        delta=summary.schema_version,
        delta_color="off",
    )
    k4.metric(
        "AI Cost & Cache",
        f"${summary.total_cost_usd:.4f}",
        delta=f"{hit_rate:.0f}% cache hit ({cache_hits}/{cache_total})" if cache_total else "No AI calls",
        delta_color="off",
    )

    st.caption(f"Model: {summary.file_name} · EPD corpus: SQLite ({summary.epd_record_count} records)")

    tab_overview, tab_portions, tab_diagnostics = st.tabs(
        ["Overview & Breakdown", "Element & Portion Table", "IFC Intake & Diagnostics"]
    )

    with tab_overview:
        mat_gwp: dict[str, float] = defaultdict(float)
        mat_count: dict[str, int] = defaultdict(int)
        storey_gwp: dict[str, float] = defaultdict(float)
        storey_count: dict[str, int] = defaultdict(int)
        class_gwp: dict[str, float] = defaultdict(float)

        for p in summary.portions:
            gwp = float(p.gwp_kgco2e or 0.0)
            mat_gwp[p.resolved_material] += gwp
            mat_count[p.resolved_material] += 1
            storey_key = p.container or "Unassigned"
            storey_gwp[storey_key] += gwp
            storey_count[storey_key] += 1
            class_gwp[p.ifc_class] += gwp

        total_gwp = summary.total_gwp_kgco2e or 1.0
        chart_col1, chart_col2 = st.columns(2, gap="large")

        with chart_col1:
            st.subheader("GWP by material")
            mat_rows = sorted(
                (
                    {
                        "Material": mat,
                        "Portions": mat_count[mat],
                        "GWP (kgCO2e)": round(val, 3),
                        "Share (%)": round(val / total_gwp * 100.0, 1),
                    }
                    for mat, val in mat_gwp.items()
                ),
                key=lambda r: r["GWP (kgCO2e)"],
                reverse=True,
            )
            if mat_rows:
                st.bar_chart(
                    {row["Material"]: row["GWP (kgCO2e)"] for row in mat_rows[:10]},
                    color="#16794c",
                    horizontal=True,
                )
                st.dataframe(
                    mat_rows,
                    column_config={
                        "GWP (kgCO2e)": st.column_config.NumberColumn(format="%.2f"),
                        "Share (%)": st.column_config.ProgressColumn(
                            "Share (%)", min_value=0, max_value=100, format="%.1f%%"
                        ),
                    },
                    use_container_width=True,
                    hide_index=True,
                )

        with chart_col2:
            st.subheader("GWP by data quality tier")
            tier_rows = []
            for tier_key, gwp_val in sorted(summary.tier_gwp.items()):
                count = summary.tier_counts.get(tier_key, 0)
                numeric_gwp = float(gwp_val or 0.0)
                if count == 0 and numeric_gwp == 0.0:
                    continue
                try:
                    label = TIER_LABELS.get(int(tier_key), f"Tier {tier_key}")
                except ValueError:
                    label = str(tier_key)
                tier_rows.append(
                    {
                        "Tier": label,
                        "Portions": count,
                        "GWP (kgCO2e)": round(numeric_gwp, 3),
                        "Share (%)": round(numeric_gwp / total_gwp * 100.0, 1),
                    }
                )
            if tier_rows:
                st.bar_chart(
                    {row["Tier"]: row["GWP (kgCO2e)"] for row in tier_rows},
                    color="#0ea5e9",
                )
                st.dataframe(
                    tier_rows,
                    column_config={
                        "GWP (kgCO2e)": st.column_config.NumberColumn(format="%.2f"),
                        "Share (%)": st.column_config.NumberColumn(format="%.1f%%"),
                    },
                    use_container_width=True,
                    hide_index=True,
                )

        st.subheader("GWP by building storey / container & IFC class")
        s_col, c_col = st.columns(2, gap="large")
        with s_col:
            storey_rows = sorted(
                (
                    {
                        "Container": k,
                        "Portions": storey_count[k],
                        "GWP (kgCO2e)": round(v, 3),
                    }
                    for k, v in storey_gwp.items()
                ),
                key=lambda r: r["GWP (kgCO2e)"],
                reverse=True,
            )
            st.dataframe(
                storey_rows,
                column_config={"GWP (kgCO2e)": st.column_config.NumberColumn(format="%.2f")},
                use_container_width=True,
                hide_index=True,
            )
        with c_col:
            class_rows = sorted(
                (
                    {"IFC Class": k, "GWP (kgCO2e)": round(v, 3)}
                    for k, v in class_gwp.items()
                ),
                key=lambda r: r["GWP (kgCO2e)"],
                reverse=True,
            )
            st.dataframe(
                class_rows,
                column_config={"GWP (kgCO2e)": st.column_config.NumberColumn(format="%.2f")},
                use_container_width=True,
                hide_index=True,
            )

    with tab_portions:
        f1, f2, f3, f4 = st.columns([2, 1, 1, 1], gap="small")
        query = f1.text_input("Search portions", placeholder="Element name, ID, or material").strip().lower()
        mat_filter = f2.selectbox(
            "Material",
            options=["All"] + sorted({p.resolved_material for p in summary.portions}),
            key="res-mat-filter",
        )
        cls_filter = f3.selectbox(
            "IFC Class",
            options=["All"] + sorted({p.ifc_class for p in summary.portions}),
            key="res-cls-filter",
        )
        tier_filter = f4.selectbox(
            "Tier",
            options=["All"] + sorted(
                {str(p.assigned_factor.tier) for p in summary.portions if p.assigned_factor}
            ),
            key="res-tier-filter",
        )

        rows = []
        for portion in summary.portions:
            tier_str = str(portion.assigned_factor.tier) if portion.assigned_factor else ""
            if mat_filter != "All" and portion.resolved_material != mat_filter:
                continue
            if cls_filter != "All" and portion.ifc_class != cls_filter:
                continue
            if tier_filter != "All" and tier_str != tier_filter:
                continue
            if query and query not in " ".join(
                (
                    portion.name or "",
                    portion.global_id,
                    portion.resolved_material,
                    portion.ifc_class,
                    portion.container or "",
                )
            ).lower():
                continue

            review_status = (
                "Acknowledged"
                if (
                    portion.ifc_class == "IfcBuildingElementProxy"
                    and f"{portion.global_id}#{portion.portion_index}"
                    in st.session_state.approved_proxy_targets
                )
                else "Required"
                if portion.flagged
                else "Complete"
            )
            rows.append(
                {
                    "Element": portion.name or portion.global_id,
                    "IFC Class": portion.ifc_class,
                    "Container": portion.container or "",
                    "Portion": portion.portion_index,
                    "Material": portion.resolved_material,
                    "Quantity": portion.quantity_display,
                    "Factor basis": (
                        portion.assigned_factor.basis.kind
                        if portion.assigned_factor
                        else "Unresolved"
                    ),
                    "Factor": (
                        portion.assigned_factor.value
                        if portion.assigned_factor
                        else None
                    ),
                    "Unit": (
                        portion.assigned_factor.unit
                        if portion.assigned_factor
                        else ""
                    ),
                    "Tier": (
                        portion.assigned_factor.tier
                        if portion.assigned_factor
                        else None
                    ),
                    "GWP (kgCO2e)": portion.gwp_kgco2e,
                    "Review": review_status,
                }
            )

        paged_rows, _ = paginate_items(
            rows,
            "results_portions",
            default_page_size=25,
            item_label="portions",
        )
        st.dataframe(
            paged_rows,
            column_config={
                "Factor": st.column_config.NumberColumn(format="%.4f"),
                "GWP (kgCO2e)": st.column_config.NumberColumn(format="%.3f"),
            },
            use_container_width=True,
            hide_index=True,
        )

        dl1, dl2, _ = st.columns([1, 1, 2])
        dl1.download_button(
            "Download JSON report",
            data=summary.model_dump_json(indent=2),
            file_name="carbonmatch-assessment.json",
            mime="application/json",
            use_container_width=True,
        )
        dl2.download_button(
            "Download CSV table",
            data=_portions_to_csv(rows),
            file_name="carbonmatch-portions.csv",
            mime="text/csv",
            disabled=not rows,
            use_container_width=True,
        )

    with tab_diagnostics:
        if summary.intake_warnings:
            st.subheader("Intake warnings")
            for warning in summary.intake_warnings:
                st.warning(warning)

        if summary.intake_steps:
            st.subheader("IFC validation ladder")
            st.dataframe(summary.intake_steps, use_container_width=True, hide_index=True)

        d_col1, d_col2 = st.columns(2, gap="large")
        with d_col1:
            st.subheader("Excluded entities")
            if summary.excluded_counts:
                st.dataframe(
                    [{"Entity": k, "Count": v} for k, v in summary.excluded_counts.items()],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("No entities were excluded.")
        with d_col2:
            st.subheader("Import failure modes")
            if summary.failure_modes:
                st.dataframe(
                    [{"Failure mode": k, "Count": v} for k, v in summary.failure_modes.items()],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("No import failure modes recorded.")


def main() -> None:
    st.set_page_config(
        page_title="CarbonMatchAI",
        page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🌱",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_styles()
    _init_state()
    store = SQLiteWorkspaceStore(cfg.db_path)
    _ensure_workspace(store)
    _sync_background_job()

    render_sidebar_brand()

    workspaces = store.list_workspaces()
    labels = {
        workspace["workspace_id"]: (
            workspace["ifc_name"]
            or f"New assessment · {workspace['workspace_id'][:8]}"
        )
        for workspace in workspaces
    }
    workspace_ids = list(labels)
    current_workspace = st.session_state.workspace_id
    st.sidebar.markdown(
        '<div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#64748B;padding:8px 0 10px 2px;margin-bottom:6px;display:block;">Workspace</div>',
        unsafe_allow_html=True,
    )
    if st.sidebar.button(
        "New workspace",
        key="new-workspace-btn",
        icon=":material/add_circle_outline:",
        use_container_width=True,
    ):
        workspace_id = uuid.uuid4().hex
        store.create_workspace(workspace_id)
        st.query_params["workspace"] = workspace_id
        _load_workspace(store, workspace_id)
        st.rerun()
    selected_workspace = st.sidebar.selectbox(
        "Saved workspaces",
        options=workspace_ids,
        index=workspace_ids.index(current_workspace),
        format_func=lambda workspace_id: labels[workspace_id],
    )
    if selected_workspace != current_workspace:
        st.query_params["workspace"] = selected_workspace
        _load_workspace(store, selected_workspace)
        st.rerun()

    st.sidebar.markdown('<hr style="margin:0.65rem 0 0.45rem 0;border:none;border-top:1px solid #E2E8F0;">', unsafe_allow_html=True)
    st.sidebar.markdown(
        '<div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#64748B;padding:6px 0 10px 2px;margin-bottom:6px;display:block;">Workflow</div>',
        unsafe_allow_html=True,
    )
    for label, step in PAGES:
        badge = ""
        if label == "Review queue":
            open_count = len(st.session_state.pending_reviews) + len(
                st.session_state.proxy_review_targets
            )
            if open_count:
                badge = f" ({open_count})"
        icon = {
            "Assessment": ":material/upload_file:",
            "Review queue": ":material/fact_check:",
            "Results": ":material/bar_chart:",
            "EPD Library": ":material/library_books:",
            "Execution history": ":material/history:",
        }[label]
        if st.sidebar.button(
            f"{step}.  {label}{badge}",
            key=f"nav-{step}",
            icon=icon,
            type="primary" if st.session_state.current_page == label else "secondary",
            use_container_width=True,
        ):
            st.session_state.current_page = label
            st.rerun()

    page = st.session_state.current_page
    if page == "Assessment":
        _render_assessment_page(store)
    elif page == "Review queue":
        _render_review_page(store)
    elif page == "Results":
        _render_results_page()
    elif page == "EPD Library":
        _render_epd_library_page(store)
    else:
        _render_execution_page(store)


main()
