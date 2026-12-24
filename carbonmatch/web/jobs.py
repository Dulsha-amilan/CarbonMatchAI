"""Thread-safe background assessment job manager for the Flask web interface."""

from __future__ import annotations

import re
import sqlite3
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from carbonmatch.agents.loop import reset_stream_listener, set_stream_listener
from carbonmatch.config import cfg
from carbonmatch.epd.loader import LiveEPDFetchError, fetch_live_epd_corpus
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.orchestrate import (
    AssessmentSummary,
    ManualFactorInput,
    ReviewRequest,
    WorkflowProgress,
    run_assessment,
)
from carbonmatch.persistence import SQLiteWorkspaceStore

STAGE_LABELS = {
    "IFC_IMPORT": "Importing the IFC model",
    "EPD_LOAD": "Loading the EPD library",
    "INTERPRET": "Understanding materials",
    "MATCH": "Finding matching EPDs",
    "INFER": "Estimating missing factors",
    "HUMAN_REVIEW": "Review requested",
    "CALCULATE": "Calculating carbon",
}


def review_key(request: ReviewRequest) -> str:
    return f"{request.kind}:{request.target}"


def serialize_request(request: ReviewRequest) -> dict[str, Any]:
    return {
        "kind": request.kind,
        "target": request.target,
        "reason": request.reason,
        "suggested_value": request.suggested_value,
        "confidence": request.confidence,
        "available_units": list(request.available_units),
        "available_quantities": list(request.available_quantities),
        "candidates": [c.model_dump(mode="json") for c in request.candidates],
    }


def deserialize_request(payload: dict[str, Any]) -> ReviewRequest:
    return ReviewRequest(
        kind=payload["kind"],
        target=payload["target"],
        reason=payload["reason"],
        suggested_value=payload.get("suggested_value", ""),
        confidence=payload.get("confidence"),
        available_units=tuple(payload.get("available_units", ())),
        available_quantities=tuple(payload.get("available_quantities", ())),
        candidates=tuple(
            EPDRecord.model_validate(item) for item in payload.get("candidates", ())
        ),
    )


def serialize_answer(answer: str | ManualFactorInput) -> dict[str, Any]:
    if isinstance(answer, ManualFactorInput):
        return {
            "type": "manual_factor",
            "value": answer.value,
            "unit": answer.unit,
            "source": answer.source,
        }
    return {"type": "string", "value": answer}


def deserialize_answer(payload: dict[str, Any]) -> str | ManualFactorInput:
    if payload.get("type") == "manual_factor":
        return ManualFactorInput(
            value=float(payload["value"]),
            unit=str(payload["unit"]),
            source=payload.get("source"),
        )
    return str(payload.get("value", ""))


def friendly_stage(stage: str) -> str:
    return STAGE_LABELS.get(stage, stage.replace("_", " ").title())


def progress_label(event: WorkflowProgress) -> str:
    timestamp = datetime.now().strftime("%H:%M:%S")
    stage = friendly_stage(event.stage)
    model_part = f" | {event.model_id}" if event.model_id else ""
    target_part = f" | {event.target}" if event.target else ""
    return (
        f"{timestamp} | {event.phase.upper()} | {stage}"
        f"{model_part}{target_part} | {event.detail}"
    )


@dataclass
class AssessmentJob:
    workspace_id: str
    run_id: str
    review_answers: dict[str, str | ManualFactorInput]
    status: str = "running"
    pct: float = 0.04
    progress_text: str = "Starting assessment..."
    total_portions: int = 0
    seen_targets: set[str] = field(default_factory=set)
    done_targets: set[str] = field(default_factory=set)
    events: list[dict[str, str]] = field(default_factory=list)
    active_agent: str = ""
    active_model: str = ""
    active_is_llm: bool = False
    thinking_text: str = ""
    stream_text: str = ""
    summary: AssessmentSummary | None = None
    pending_reviews: dict[str, dict[str, Any]] = field(default_factory=dict)
    proxy_review_targets: list[str] = field(default_factory=list)
    error: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, AssessmentJob] = {}


def get_job(workspace_id: str) -> AssessmentJob | None:
    with _JOBS_LOCK:
        return _JOBS.get(workspace_id)


def is_job_running(workspace_id: str) -> bool:
    job = get_job(workspace_id)
    if job is None:
        return False
    with job.lock:
        return job.status == "running"


def start_assessment_job(
    store: SQLiteWorkspaceStore,
    workspace_id: str,
    ifc_name: str,
    ifc_bytes: bytes,
    review_answers: dict[str, str | ManualFactorInput],
    approved_proxy_targets: set[str],
) -> tuple[str | None, str | None]:
    """Start a background assessment thread. Returns (run_id, error_message)."""
    if is_job_running(workspace_id):
        return None, "An assessment is already running for this workspace."

    run_id = uuid.uuid4().hex
    store.start_run(workspace_id, run_id)
    db_path = cfg.db_path

    job = AssessmentJob(
        workspace_id=workspace_id,
        run_id=run_id,
        review_answers=dict(review_answers),
    )
    with _JOBS_LOCK:
        _JOBS[workspace_id] = job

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
            label = f"{friendly_stage(stage)} — {event.detail}"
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
            label = f"{friendly_stage(stage)}{counter} — {event.detail}"
        elif stage == "CALCULATE":
            job.pct = 0.93 if phase == "started" else 1.0
            label = "Calculating carbon..." if phase == "started" else "Assessment complete"
        else:
            label = f"{friendly_stage(stage)} — {event.detail}"
        job.progress_text = label[:140]

    def _worker() -> None:
        thread_store = SQLiteWorkspaceStore(db_path)
        pending: dict[str, ReviewRequest] = {}

        def progress_callback(event: WorkflowProgress) -> None:
            line = progress_label(event)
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
            key = review_key(request)
            if key in review_answers:
                return review_answers[key]
            pending[key] = request
            thread_store.save_review_state(
                workspace_id,
                pending={k: serialize_request(v) for k, v in pending.items()},
                answers={k: serialize_answer(v) for k, v in review_answers.items()},
                approved_proxy_targets=approved_proxy_targets,
            )
            return None

        token = set_stream_listener(stream_listener)
        try:
            with tempfile.TemporaryDirectory(prefix="carbonmatch-web-") as directory:
                root = Path(directory)
                ifc_path = root / ifc_name
                ifc_path.write_bytes(ifc_bytes)
                progress_callback(
                    WorkflowProgress(
                        phase="started",
                        stage="EPD_LOAD",
                        target="assessment-wide",
                        detail="Fetching live ÖKOBAUDAT and EPD Australasia sources",
                    )
                )
                live_epds = fetch_live_epd_corpus()
                progress_callback(
                    WorkflowProgress(
                        phase="completed",
                        stage="EPD_LOAD",
                        target="assessment-wide",
                        detail=f"Loaded {len(live_epds)} live EPD records",
                    )
                )
                summary = run_assessment(
                    ifc_path,
                    epd_path=None,
                    db_path=db_path,
                    agents_enabled=True,
                    progress_callback=progress_callback,
                    human_review_callback=human_review_callback,
                    defer_gwp_until_resolved=True,
                    reviewed_targets=approved_proxy_targets,
                    epd_records=live_epds,
                )
        except (OSError, RuntimeError, ValueError, sqlite3.Error, LiveEPDFetchError) as exc:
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

        proxy_targets = [
            f"{portion.global_id}#{portion.portion_index}"
            for portion in summary.portions
            if portion.ifc_class == "IfcBuildingElementProxy"
            and f"{portion.global_id}#{portion.portion_index}" not in approved_proxy_targets
            and portion.assigned_factor is not None
        ]
        pending_serialized = {k: serialize_request(v) for k, v in pending.items()}
        final_status = (
            "completed"
            if summary.total_gwp_kgco2e is not None
            else ("needs_review" if pending or proxy_targets else "unresolved")
        )
        thread_store.save_review_state(
            workspace_id,
            pending=pending_serialized,
            answers={k: serialize_answer(v) for k, v in review_answers.items()},
            approved_proxy_targets=approved_proxy_targets,
        )
        thread_store.finish_run(
            workspace_id,
            run_id,
            status=final_status,
            summary_json=summary.model_dump_json(),
        )
        with job.lock:
            job.summary = summary
            job.pending_reviews = pending_serialized
            job.proxy_review_targets = proxy_targets
            job.pct = 1.0
            job.status = final_status

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    return run_id, None
