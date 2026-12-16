"""Streamlit review-first interface for CarbonMatchAI."""

from __future__ import annotations

import hashlib
import math
import sqlite3
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from carbonmatch.config import cfg
from carbonmatch.epd.loader import resolve_epd_corpus_path
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.orchestrate import (
    AssessmentSummary,
    ManualFactorInput,
    ReviewRequest,
    WorkflowProgress,
    run_assessment,
)
from carbonmatch.persistence import SQLiteWorkspaceStore

PAGES = ("Assessment", "Execution log", "Review queue", "Results")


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
    st.session_state.use_uploaded_epd = bool(workspace["use_uploaded_epd"])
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
    epd_bytes = (
        st.session_state.epd_bytes or b""
        if st.session_state.use_uploaded_epd
        else b""
    )
    if st.session_state.use_uploaded_epd:
        corpus_source = b"uploaded"
        corpus_bytes = epd_bytes
    else:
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


def _run_assessment_pass(store: SQLiteWorkspaceStore) -> None:
    ifc_bytes = st.session_state.ifc_bytes
    if not ifc_bytes or not st.session_state.ifc_name:
        st.error("Upload an IFC file before starting the assessment.")
        return
    if len(ifc_bytes) > cfg.max_ifc_size_mb * 1024 * 1024:
        st.error(f"The IFC file exceeds the {cfg.max_ifc_size_mb} MB size limit.")
        return
    if st.session_state.use_uploaded_epd and not st.session_state.epd_bytes:
        st.error("Upload an EPD corpus JSON file or switch back to the configured corpus.")
        return

    workspace_id = st.session_state.workspace_id
    run_id = uuid.uuid4().hex
    store.start_run(workspace_id, run_id)
    st.session_state.active_run_id = run_id
    st.session_state.run_status = "running"
    st.session_state.execution_events = []
    pending: dict[str, ReviewRequest] = {}
    requests_seen: dict[str, ReviewRequest] = {}
    event_display = st.empty()
    status = st.status("Running assessment stages...", expanded=True)
    events: list[dict[str, str]] = st.session_state.execution_events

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
        events.append(event_record)
        store.append_event(workspace_id, run_id, event_record)
        event_display.code(
            "\n".join(item["line"] for item in events[-150:]),
            language=None,
        )

    def human_review_callback(
        request: ReviewRequest,
    ) -> str | ManualFactorInput | None:
        key = _review_key(request)
        requests_seen[key] = request
        if key in st.session_state.review_answers:
            return st.session_state.review_answers[key]
        pending[key] = request
        _persist_review_state(store, pending)
        return None

    try:
        with tempfile.TemporaryDirectory(prefix="carbonmatch-gui-") as directory:
            root = Path(directory)
            ifc_path = root / Path(st.session_state.ifc_name).name
            ifc_path.write_bytes(ifc_bytes)
            epd_path = None
            if st.session_state.use_uploaded_epd:
                epd_path = root / Path(st.session_state.epd_name or "epds.json").name
                epd_path.write_bytes(st.session_state.epd_bytes)
            summary = run_assessment(
                ifc_path,
                epd_path=epd_path,
                db_path=cfg.db_path,
                agents_enabled=True,
                progress_callback=progress_callback,
                human_review_callback=human_review_callback,
                defer_gwp_until_resolved=True,
                reviewed_targets=st.session_state.approved_proxy_targets,
            )
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        st.session_state.last_error = str(exc)
        st.session_state.run_status = "error"
        store.finish_run(
            workspace_id,
            run_id,
            status="error",
            error_text=str(exc),
        )
        status.update(label="Assessment pass failed", state="error")
        st.error(f"Assessment failed: {exc}")
        return

    portions_by_target = {
        f"{portion.global_id}#{portion.portion_index}": portion
        for portion in summary.portions
    }
    answers = st.session_state.review_answers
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
        if key in answers and not resolved:
            answers.pop(key, None)
            pending[key] = request

    st.session_state.pending_reviews = pending
    st.session_state.proxy_review_targets = [
        f"{portion.global_id}#{portion.portion_index}"
        for portion in summary.portions
        if portion.ifc_class == "IfcBuildingElementProxy"
        and portion.flagged
        and f"{portion.global_id}#{portion.portion_index}"
        not in st.session_state.approved_proxy_targets
    ]
    st.session_state.assessment_summary = summary
    st.session_state.last_error = None
    st.session_state.run_status = "completed"
    store.finish_run(
        workspace_id,
        run_id,
        status="completed",
        summary_json=summary.model_dump_json(),
    )
    _persist_review_state(store, pending)
    if summary.total_gwp_kgco2e is None:
        status.update(
            label="Review pass complete; GWP is withheld pending resolution",
            state="complete",
        )
    else:
        status.update(label="Assessment and GWP calculation complete", state="complete")
    st.rerun()


def _render_assessment_page(store: SQLiteWorkspaceStore) -> None:
    st.title("CarbonMatchAI")
    st.caption("Assess an IFC model, review uncertain assignments, then calculate GWP.")
    ifc_upload = st.file_uploader(
        "IFC model",
        type=["ifc"],
        key="ifc_upload",
        max_upload_size=cfg.max_ifc_size_mb,
    )
    if ifc_upload is not None:
        st.session_state.ifc_bytes = ifc_upload.getvalue()
        st.session_state.ifc_name = Path(ifc_upload.name).name

    st.checkbox(
        "Use an uploaded EPD corpus instead of the configured corpus",
        key="use_uploaded_epd",
    )
    if st.session_state.use_uploaded_epd:
        epd_upload = st.file_uploader(
            "EPD corpus (JSON)", type=["json"], key="epd_upload"
        )
        if epd_upload is not None:
            st.session_state.epd_bytes = epd_upload.getvalue()
            st.session_state.epd_name = Path(epd_upload.name).name
    else:
        st.caption(f"Configured EPD corpus: `{cfg.epd_index_path}`")
    _update_input_fingerprint(store)

    if st.session_state.ifc_name:
        st.success(f"Loaded IFC: {st.session_state.ifc_name}")
    st.info(
        "Execution stages are shown live below. GWP is held back until every "
        "required material and factor review is resolved."
    )
    if st.button(
        "Run assessment",
        type="primary",
        disabled=not bool(st.session_state.ifc_bytes),
    ):
        _run_assessment_pass(store)

    if st.session_state.last_error:
        st.error(st.session_state.last_error)
    if st.session_state.execution_events:
        st.subheader("Latest execution events")
        st.code(
            "\n".join(
                event["line"]
                for event in st.session_state.execution_events[-30:]
            ),
            language=None,
        )


def _render_execution_page(store: SQLiteWorkspaceStore) -> None:
    st.title("Execution log")
    runs = store.list_runs(st.session_state.workspace_id)
    if not runs:
        st.info("Run an assessment to see IFC import, EPD loading, agent, review, and calculation stages.")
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
    st.caption(f"Run status: {run['status']}")
    events = run["events"]
    if not events:
        st.info("No execution events were recorded for this pass.")
    st.dataframe(
        [
            {
                "Time": event["time"],
                "Phase": event["phase"].upper(),
                "Stage": event["stage"],
                "Model / engine": event["model"],
                "Target": event["target"],
                "Detail": event["detail"],
            }
            for event in events
        ],
        use_container_width=True,
        hide_index=True,
    )

    summary = (
        AssessmentSummary.model_validate_json(run["summary_json"])
        if run["summary_json"]
        else None
    )
    if summary and summary.audit_records:
        st.subheader("Agent and rule decisions")
        for index, record in enumerate(summary.audit_records, start=1):
            title = (
                f"{index}. {record['agent'].upper()} | {record['model_id']} | "
                f"{record['global_id']}#{record['portion_index']}"
            )
            with st.expander(title):
                st.json(record["decision"])
                st.caption(
                    f"Prompt version: {record['prompt_version']} · "
                    f"tokens in/out: {record['tokens_in']}/{record['tokens_out']} · "
                    f"cache hit: {record['cache_hit']}"
                )


def _render_review_request(
    store: SQLiteWorkspaceStore, key: str, request: ReviewRequest
) -> None:
    widget_key = _request_widget_key(request)
    existing = st.session_state.review_answers.get(key)
    with st.container(border=True):
        st.subheader(f"{request.target} · {request.kind.replace('_', ' ').title()}")
        st.write(request.reason)
        if request.confidence is not None:
            st.metric("Confidence", f"{request.confidence:.2f}")

        with st.form(f"review-{widget_key}"):
            result: Any = None
            validation_message = ""
            if request.kind == "material_class":
                default_material = (
                    existing if isinstance(existing, str) else request.suggested_value
                )
                result = st.text_input(
                    "Material class to use",
                    value=default_material,
                    key=f"material-{widget_key}",
                )
            elif request.kind == "analogue_epds":
                if request.candidates:
                    st.write("Admissible EPD candidates")
                    st.dataframe(
                        [
                            {
                                "EPD ID": candidate.epd_id,
                                "Product": candidate.name,
                                "Material": candidate.material_class,
                                "Unit": candidate.declared_unit,
                                "GWP factor": candidate.gwp_total,
                                "Source": candidate.source,
                                "Country": candidate.country,
                            }
                            for candidate in request.candidates
                        ],
                        use_container_width=True,
                        hide_index=True,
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
                    result = st.multiselect(
                        "Select up to 8 EPDs",
                        options=candidate_ids,
                        default=defaults,
                        key=f"epds-{widget_key}",
                    )
                else:
                    st.warning("There are no admissible EPD candidates to select.")
            else:
                if request.available_quantities:
                    st.write("Available IFC quantities")
                    for quantity in request.available_quantities:
                        st.write(f"- {quantity}")
                if not request.available_units:
                    st.warning(
                        "No usable IFC quantity is available, so a manual factor "
                        "cannot be applied."
                    )
                else:
                    existing_factor = (
                        existing if isinstance(existing, ManualFactorInput) else None
                    )
                    unit = st.selectbox(
                        "Factor unit",
                        options=list(request.available_units),
                        index=(
                            request.available_units.index(existing_factor.unit)
                            if existing_factor
                            and existing_factor.unit in request.available_units
                            else 0
                        ),
                        key=f"unit-{widget_key}",
                    )
                    value = st.number_input(
                        f"GWP factor (kgCO2e per {unit})",
                        value=existing_factor.value if existing_factor else 0.0,
                        format="%.6f",
                        key=f"factor-{widget_key}",
                    )
                    source = st.text_input(
                        "Source or reference (optional)",
                        value=(
                            existing_factor.source or ""
                            if existing_factor
                            else ""
                        ),
                        key=f"source-{widget_key}",
                    )
                    confirmed = st.checkbox(
                        "I confirm this factor should be used in the calculation",
                        value=False,
                        key=f"confirm-{widget_key}",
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

            submitted = st.form_submit_button(
                "Save review decision",
                disabled=(
                    request.kind == "manual_factor"
                    and not request.available_units
                ),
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

        if key in st.session_state.review_answers:
            st.caption("Decision saved. Apply it from the button below to continue.")


def _render_review_page(store: SQLiteWorkspaceStore) -> None:
    st.title("Review queue")
    pending: dict[str, ReviewRequest] = st.session_state.pending_reviews
    proxy_targets: list[str] = st.session_state.proxy_review_targets
    if not pending and not proxy_targets:
        summary: AssessmentSummary | None = st.session_state.assessment_summary
        if summary and summary.total_gwp_kgco2e is not None:
            st.success("No open review items. GWP calculation is complete.")
        elif summary:
            st.warning(
                "No interactive item is currently available, but one or more "
                "materials or factors remain unresolved. Check the execution log."
            )
        else:
            st.info("Run an assessment to populate the review queue.")
        return

    st.write(
        "Resolve each item below. The application reruns the assessment with your "
        "decisions; if a selected EPD set is still below the confidence threshold, "
        "it returns to this queue."
    )
    for key, request in pending.items():
        _render_review_request(store, key, request)

    if proxy_targets:
        summary = st.session_state.assessment_summary
        portions_by_target = (
            {
                f"{portion.global_id}#{portion.portion_index}": portion
                for portion in summary.portions
            }
            if summary
            else {}
        )
        st.subheader("Proxy-element technical review")
        for target in proxy_targets:
            portion = portions_by_target.get(target)
            if portion is None:
                continue
            with st.form(f"proxy-review-{hashlib.sha1(target.encode()).hexdigest()[:12]}"):
                st.write(
                    f"**{portion.name or target}** · "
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

    has_saved_decisions = any(
        key in st.session_state.review_answers for key in pending
    ) or any(
        target in st.session_state.approved_proxy_targets
        for target in proxy_targets
    )
    if st.button(
        "Apply saved decisions and continue",
        type="primary",
        disabled=not has_saved_decisions,
    ):
        _run_assessment_pass(store)


def _render_results_page() -> None:
    st.title("Assessment results")
    summary: AssessmentSummary | None = st.session_state.assessment_summary
    if summary is None:
        st.info("Run an assessment to see results.")
        return
    if summary.total_gwp_kgco2e is None:
        st.warning(
            "GWP has not been calculated. Resolve the open material and factor "
            "reviews first; no partial GWP values are shown."
        )
        st.metric("Review queue items", len(st.session_state.pending_reviews))
        st.dataframe(
            [
                {
                    "Element": portion.name or portion.global_id,
                    "Portion": portion.portion_index,
                    "Material": portion.resolved_material,
                    "Factor status": (
                        "Resolved"
                        if portion.assigned_factor is not None
                        else "Needs review"
                    ),
                    "Review flag": portion.flag_reason or "",
                }
                for portion in summary.portions
            ],
            use_container_width=True,
            hide_index=True,
        )
        return

    st.metric("Total GWP (kgCO2e)", f"{summary.total_gwp_kgco2e:,.3f}")
    st.caption(
        f"{summary.total_elements} elements · {summary.total_portions} material "
        f"portions · EPD corpus: {summary.epd_corpus_path}"
    )
    st.dataframe(
        [
            {
                "Element": portion.name or portion.global_id,
                "Portion": portion.portion_index,
                "Material": portion.resolved_material,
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
                "Review": (
                    "Acknowledged"
                    if (
                        portion.ifc_class == "IfcBuildingElementProxy"
                        and f"{portion.global_id}#{portion.portion_index}"
                        in st.session_state.approved_proxy_targets
                    )
                    else "Required"
                    if portion.flagged
                    else "Complete"
                ),
            }
            for portion in summary.portions
        ],
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "Download assessment report",
        data=summary.model_dump_json(indent=2),
        file_name="carbonmatch-assessment.json",
        mime="application/json",
    )


def main() -> None:
    st.set_page_config(
        page_title="CarbonMatchAI",
        page_icon="🌱",
        layout="wide",
    )
    _init_state()
    store = SQLiteWorkspaceStore(cfg.db_path)
    _ensure_workspace(store)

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
    if st.sidebar.button("New assessment workspace"):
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
    st.sidebar.caption(f"SQLite database: `{cfg.db_path}`")
    page = st.sidebar.radio("Workflow", PAGES)
    if page == "Assessment":
        _render_assessment_page(store)
    elif page == "Execution log":
        _render_execution_page(store)
    elif page == "Review queue":
        _render_review_page(store)
    else:
        _render_results_page()


main()
