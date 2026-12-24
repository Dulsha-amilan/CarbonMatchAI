"""Hub-and-spoke assessment orchestrator (Section 5.4-5.7, 9.1)."""

from __future__ import annotations

import json
import math
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from carbonmatch.agents.infer import admissible_analogue_candidates, infer_factor
from carbonmatch.agents.interpret import interpret_element
from carbonmatch.agents.loop import AgentRunResult, load_prompt
from carbonmatch.agents.match import match_element
from carbonmatch.agents.schemas import (
    AssignedFactor,
    DeclaredBasis,
    EstimatedBasis,
    EstimateDecision,
    InterpretedElement,
    MatchDecision,
    NoAdmissibleEPD,
    UserSuppliedBasis,
)
from carbonmatch.agents.verify import verify_results
from carbonmatch.audit import AuditLog, AuditRecord
from carbonmatch.audit.log import estimate_cost_usd
from carbonmatch.cache import DecisionCache, cache_key
from carbonmatch.calc import compute_element_gwp, derive_estimated_factor
from carbonmatch.config import cfg
from carbonmatch.epd import (
    EPDIndex,
    EPDRecord,
    load_epd_corpus,
    resolve_epd_corpus_path,
)
from carbonmatch.ifc import ElementRecord, ImportReport, import_ifc
from carbonmatch.persistence import SQLiteWorkspaceStore
from carbonmatch.rules import assign_tier_from_epd, convert_quantity_to_declared_unit


@dataclass(frozen=True)
class WorkflowProgress:
    phase: str
    stage: str
    target: str
    detail: str
    model_id: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cache_hit: bool = False


@dataclass(frozen=True)
class ManualFactorInput:
    value: float
    unit: str
    source: str | None = None


@dataclass(frozen=True)
class ReviewRequest:
    kind: Literal["material_class", "analogue_epds", "manual_factor"]
    target: str
    suggested_value: str
    reason: str
    confidence: float | None = None
    candidates: tuple[EPDRecord, ...] = ()
    available_units: tuple[str, ...] = ()
    available_quantities: tuple[str, ...] = ()


class PortionAssessment(BaseModel):
    global_id: str
    portion_index: int
    ifc_class: str
    name: str | None
    container: str | None
    declared_material: str | None
    resolved_material: str
    material_basis: str
    quantity_display: str
    assigned_factor: AssignedFactor | None = None
    gwp_kgco2e: float | None = None
    flagged: bool = False
    flag_reason: str | None = None
    rejected_epds: list[dict[str, Any]] = []
    cache_hit: bool = False


class AssessmentSummary(BaseModel):
    assessment_id: str
    model_hash: str
    file_name: str
    schema_version: str
    epd_corpus_path: str = "unknown"
    epd_record_count: int = 0
    total_elements: int
    total_portions: int
    total_gwp_kgco2e: float | None
    tier_counts: dict[str, int]
    tier_gwp: dict[str, float | None]
    cache_stats: dict[str, int]
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    intake_steps: list[dict[str, Any]]
    intake_warnings: list[str]
    excluded_counts: dict[str, int]
    failure_modes: dict[str, int]
    portions: list[PortionAssessment]
    audit_records: list[dict[str, Any]]


def _normalize_material_key(name: str) -> str:
    normalized = (
        name.lower()
        .strip()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("13mm", "")
        .strip("_")
    )
    return re.sub(r"(?<=\d)_(?=(?:mpa|mm)\b)", "", normalized)


def _format_qty(record: ElementRecord) -> str:
    if "volume" in record.quantities:
        q = record.quantities["volume"]
        return f"{q.value:.3g} {q.unit} ({q.net_or_gross})"
    if "area" in record.quantities:
        q = record.quantities["area"]
        return f"{q.value:.3g} {q.unit} ({q.net_or_gross})"
    if "count" in record.quantities:
        q = record.quantities["count"]
        return f"{q.value:.3g} {q.unit}"
    return "none"


def _record_human_review(
    audit_log: AuditLog,
    assessment_id: str,
    record: ElementRecord,
    decision: dict[str, Any],
    evidence_ref: str,
) -> None:
    audit_log.append(
        AuditRecord(
            assessment_id=assessment_id,
            model_hash=record.model_hash,
            global_id=record.global_id,
            portion_index=record.portion_index,
            agent="human_review",
            model_id="interactive-cli",
            prompt_version="manual-v1",
            decision=decision,
            evidence_ref=evidence_ref,
        )
    )


def _derive_analogue_estimate(
    record: ElementRecord,
    analogues: list[EPDRecord],
    method: Literal["mass_weighted_mean", "median", "nearest_by_composition"],
) -> tuple[float, tuple[float, float], float, float] | None:
    if not analogues:
        return None
    target = analogues[0]
    ok, _, converted_quantity = convert_quantity_to_declared_unit(
        record.quantities,
        target.declared_unit,
        target.density_kg_m3,
        target.thickness_m,
    )
    if not ok or converted_quantity is None:
        return None
    weights = [
        (
            analogue.density_kg_m3 or 1.0
            if analogue.declared_unit == "m3"
            else (analogue.density_kg_m3 or 1.0)
            * (analogue.thickness_m or 1.0)
            if analogue.declared_unit == "m2"
            else 1.0
        )
        for analogue in analogues
    ]
    estimate, interval, confidence = derive_estimated_factor(
        [analogue.gwp_total for analogue in analogues],
        method,
        weights=weights,
    )
    return estimate, interval, confidence, converted_quantity


def run_assessment(
    ifc_path: Path,
    epd_path: Path | None = None,
    db_path: Path | None = None,
    agents_enabled: bool = False,
    progress_callback: Callable[[WorkflowProgress], None] | None = None,
    human_review_callback: (
        Callable[[ReviewRequest], str | ManualFactorInput | None] | None
    ) = None,
    defer_gwp_until_resolved: bool = False,
    reviewed_targets: set[str] | None = None,
    epd_records: list[EPDRecord] | None = None,
) -> AssessmentSummary:
    """Assess an IFC model; optional callbacks report progress and request review."""
    def report_progress(
        phase: str,
        stage: str,
        target: str,
        detail: str,
        model_id: str | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cache_hit: bool = False,
    ) -> None:
        if progress_callback is not None:
            progress_callback(
                WorkflowProgress(
                    phase=phase,
                    stage=stage,
                    target=target,
                    detail=detail,
                    model_id=model_id,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cache_hit=cache_hit,
                )
            )

    assessment_id = f"ASM-{uuid.uuid4().hex[:8].upper()}"
    report_progress(
        "started",
        "IFC_IMPORT",
        "assessment-wide",
        f"Parsing {ifc_path.name}",
    )
    import_report: ImportReport = import_ifc(ifc_path)
    report_progress(
        "completed",
        "IFC_IMPORT",
        "assessment-wide",
        f"{import_report.total_elements} elements, {import_report.total_portions} material portions",
    )
    if epd_records is not None:
        corpus_label = "Live ÖKOBAUDAT + EPD Australasia"
        report_progress(
            "started",
            "EPD_LOAD",
            "assessment-wide",
            f"Loading {corpus_label}",
        )
        epd_corpus = list(epd_records)
    else:
        corpus_path = resolve_epd_corpus_path(epd_path)
        report_progress(
            "started",
            "EPD_LOAD",
            "assessment-wide",
            f"Loading {corpus_path}",
        )
        epd_corpus = load_epd_corpus(corpus_path)
        corpus_label = str(corpus_path)
    if db_path is not None:
        SQLiteWorkspaceStore(db_path).save_epd_corpus(
            None,
            source_name=corpus_label,
            records=[
                record.model_dump(mode="json")
                for record in epd_corpus
            ],
        )
    corpus_fingerprint = sha256(
        json.dumps(
            [record.model_dump(mode="json") for record in epd_corpus],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    report_progress(
        "completed",
        "EPD_LOAD",
        "assessment-wide",
        f"Loaded {len(epd_corpus)} EPD records",
    )
    epd_index = EPDIndex(epd_corpus)

    audit_log = AuditLog(db_path=db_path)
    cache = DecisionCache(db_path=db_path)

    portions_out: list[PortionAssessment] = []
    tier_counts: dict[str, int] = {
        "1": 0,
        "2": 0,
        "3": 0,
        "4": 0,
        "user_supplied": 0,
        "unresolved": 0,
    }
    tier_gwp: dict[str, float | None] = {
        "1": None,
        "2": None,
        "3": None,
        "4": None,
        "user_supplied": None,
    }

    for rec in import_report.records:
        any_cache_hit = False
        rejected_epds: list[dict[str, Any]] = []

        # Step 1: Interpret every element, including declared material evidence.
        interp_conf = 0.0
        material_basis = rec.material_basis
        if agents_enabled:
            _, interpret_prompt_version = load_prompt("interpret")
            interpret_model_id = cfg.model_for("interpret")
            target = f"{rec.global_id}#{rec.portion_index}"
            elem_label = rec.evidence.name or rec.ifc_class
            mat_hint = f" · declared: {rec.declared_material}" if rec.declared_material else ""
            report_progress(
                "started",
                "INTERPRET",
                target,
                f"Identifying material for {elem_label} ({rec.ifc_class}{mat_hint})",
                model_id=interpret_model_id,
            )
            interpret_key = cache_key(
                rec, "interpret", interpret_prompt_version, interpret_model_id
            )
            cached_interpretation = cache.get(interpret_key)
            if cached_interpretation is not None:
                interpreted = InterpretedElement.model_validate(
                    cached_interpretation["decision"]
                )
                any_cache_hit = True
                model_id = cached_interpretation["model_id"]
                prompt_version = cached_interpretation["prompt_version"]
                tokens_in = tokens_out = 0
                cache_hit = True
            else:
                interpretation_result = interpret_element(rec)
                interpreted = interpretation_result.decision
                model_id = interpretation_result.model_id
                prompt_version = interpretation_result.prompt_version
                tokens_in = interpretation_result.tokens_in
                tokens_out = interpretation_result.tokens_out
                cache_hit = False
                cache.set(
                    interpret_key,
                    {
                        "decision": interpreted.model_dump(mode="json"),
                        "model_id": model_id,
                        "prompt_version": prompt_version,
                    },
                )
            resolved_mat = _normalize_material_key(interpreted.material_class)
            interp_conf = interpreted.confidence
            material_basis = "ai_interpreted"
            audit_log.append(
                AuditRecord(
                    assessment_id=assessment_id,
                    model_hash=rec.model_hash,
                    global_id=rec.global_id,
                    portion_index=rec.portion_index,
                    agent="interpret",
                    model_id=model_id,
                    prompt_version=prompt_version,
                    decision=interpreted.model_dump(),
                    evidence_ref=interpreted.evidence_basis or "IFC evidence bundle",
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=estimate_cost_usd(
                        cfg.model_for("interpret"), tokens_in, tokens_out
                    ),
                    cache_hit=cache_hit,
                )
            )
            report_progress(
                "completed",
                "INTERPRET",
                target,
                f"{interpreted.material_class} (confidence {interpreted.confidence:.2f})",
                model_id=model_id,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cache_hit=cache_hit,
            )
            generic_materials = {
                _normalize_material_key(name) for name in cfg.generic_material_names
            }
            generic_materials.add("unknown_material")
            needs_material_review = (
                interp_conf < cfg.interpretation_confidence_threshold
                or resolved_mat in generic_materials
            )
            if (
                needs_material_review
                and human_review_callback is not None
            ):
                interpretation_confidence = interp_conf
                report_progress(
                    "started",
                    "HUMAN_REVIEW",
                    target,
                    "Material confidence is below the required threshold",
                    model_id="interactive-cli",
                )
                reviewed_material = human_review_callback(
                    ReviewRequest(
                        kind="material_class",
                        target=target,
                        suggested_value=interpreted.material_class,
                        confidence=interpretation_confidence,
                        reason=(
                            "Material interpretation is low-confidence or returned a "
                            "generic material."
                        ),
                    )
                )
                if isinstance(reviewed_material, ManualFactorInput):
                    raise ValueError(
                        "Material-class review must return a material class or defer."
                    )
                normalized_review = (
                    _normalize_material_key(reviewed_material)
                    if reviewed_material and reviewed_material.strip()
                    else ""
                )
                if normalized_review and normalized_review not in generic_materials:
                    resolved_mat = normalized_review
                    interp_conf = 1.0
                    material_basis = "human_review"
                    review_decision = {
                        "kind": "material_class",
                        "status": "confirmed",
                        "material_class": resolved_mat,
                    }
                    review_detail = f"Confirmed material class {resolved_mat}"
                else:
                    resolved_mat = "unknown_material"
                    material_basis = "unresolved"
                    review_decision = {
                        "kind": "material_class",
                        "status": "deferred",
                        "suggested_material_class": interpreted.material_class,
                        "confidence": interpretation_confidence,
                    }
                    review_detail = "Deferred to reviewer; material remains unresolved"
                _record_human_review(
                    audit_log,
                    assessment_id,
                    rec,
                    review_decision,
                    "material_class_review",
                )
                report_progress(
                    "completed",
                    "HUMAN_REVIEW",
                    target,
                    review_detail,
                    model_id="interactive-cli",
                )
            elif needs_material_review:
                resolved_mat = "unknown_material"
                interp_conf = 0.0
                material_basis = "unresolved"
        else:
            resolved_mat = (
                _normalize_material_key(rec.declared_material)
                if rec.declared_material
                else "unknown_material"
            )

        # Low-confidence or quantity-free portions stay unresolved for human review.
        assigned: AssignedFactor | None = None
        gwp_val: float | None = None

        if (
            agents_enabled
            and interp_conf >= cfg.interpretation_confidence_threshold
            and rec.quantities
        ):
            # Step 2: EPD Matching (with cache)
            _, match_prompt_version = load_prompt("match")
            match_model_id = "deterministic-rules-v1"
            target = f"{rec.global_id}#{rec.portion_index}"
            report_progress(
                "started",
                "MATCH",
                target,
                f"Searching EPD for {resolved_mat} ({_format_qty(rec)})",
                model_id=match_model_id,
            )
            mkey = cache_key(
                rec,
                "match",
                match_prompt_version,
                match_model_id,
                context=corpus_fingerprint,
            )
            mcached = cache.get(mkey)
            if mcached is not None:
                match_payload = mcached["decision"]
                match_dec = (
                    MatchDecision.model_validate(match_payload)
                    if "epd_id" in match_payload
                    else NoAdmissibleEPD.model_validate(match_payload)
                )
                match_model_id = mcached["model_id"]
                rejected_epds = mcached["rejected"]
                match_tokens_in = match_tokens_out = 0
                any_cache_hit = True
                audit_log.append(
                    AuditRecord(
                        assessment_id=assessment_id,
                        model_hash=rec.model_hash,
                        global_id=rec.global_id,
                        portion_index=rec.portion_index,
                        agent="match",
                        model_id=mcached["model_id"],
                        prompt_version=mcached["prompt_version"],
                        decision=match_dec.model_dump(),
                        evidence_ref=getattr(match_dec, "epd_id", "none"),
                        cache_hit=True,
                    )
                )
            else:
                mres, rejected_epds = match_element(rec, resolved_mat, epd_index)
                match_dec = mres.decision
                match_model_id = mres.model_id
                match_tokens_in = mres.tokens_in
                match_tokens_out = mres.tokens_out
                cache.set(
                    mkey,
                    {
                        "decision": match_dec.model_dump(mode="json"),
                        "rejected": rejected_epds,
                        "model_id": mres.model_id,
                        "prompt_version": mres.prompt_version,
                    },
                )
                audit_log.append(
                    AuditRecord(
                        assessment_id=assessment_id,
                        model_hash=rec.model_hash,
                        global_id=rec.global_id,
                        portion_index=rec.portion_index,
                        agent="match",
                        model_id=mres.model_id,
                        prompt_version=mres.prompt_version,
                        tool_calls=mres.tool_calls,
                        decision=match_dec.model_dump(),
                        evidence_ref=getattr(match_dec, "epd_id", "none"),
                        tokens_in=mres.tokens_in,
                        tokens_out=mres.tokens_out,
                        cost_usd=0.0,
                        cache_hit=False,
                    )
                )
            match_id = getattr(match_dec, "epd_id", None)
            match_detail = (
                f"Accepted {match_id}"
                if match_id
                else getattr(match_dec, "reason", "No admissible exact-class EPD")
            )
            report_progress(
                "completed",
                "MATCH",
                target,
                match_detail,
                model_id=match_model_id,
                tokens_in=match_tokens_in,
                tokens_out=match_tokens_out,
                cache_hit=mcached is not None,
            )

            if isinstance(match_dec, MatchDecision):
                epd = epd_index.get(match_dec.epd_id)
                if epd:
                    ok, conv_note, conv_qty = convert_quantity_to_declared_unit(
                        rec.quantities, epd.declared_unit, epd.density_kg_m3, epd.thickness_m
                    )
                    if ok and conv_qty is not None:
                        tier = assign_tier_from_epd(epd.tier_type)
                        if not defer_gwp_until_resolved:
                            gwp_val = compute_element_gwp(conv_qty, epd.gwp_total)
                        assigned = AssignedFactor(
                            value=epd.gwp_total,
                            unit=epd.declared_unit,
                            tier=tier,
                            basis=DeclaredBasis(
                                kind="declared",
                                epd_id=epd.epd_id,
                                source=epd.source,
                                checks_passed=match_dec.checks_passed,
                                conversion_note=conv_note,
                                rationale=match_dec.rationale,
                            ),
                        )

            # Step 3: Factor Estimation (UC4) if no admissible EPD
            if assigned is None:
                _, infer_prompt_version = load_prompt("infer")
                infer_model_id = cfg.model_for("infer")
                target = f"{rec.global_id}#{rec.portion_index}"
                report_progress(
                    "started",
                    "INFER",
                    target,
                    f"Searching analogue EPDs for {resolved_mat} ({_format_qty(rec)})",
                    model_id=infer_model_id,
                )
                candidate_records = admissible_analogue_candidates(
                    resolved_mat, rec.quantities, epd_index
                )
                infer_key = cache_key(
                    rec,
                    "infer",
                    infer_prompt_version,
                    infer_model_id,
                    context=corpus_fingerprint,
                )
                cached_inference = cache.get(infer_key)
                if cached_inference is not None:
                    ires = AgentRunResult(
                        decision=EstimateDecision.model_validate(
                            cached_inference["decision"]
                        ),
                        model_id=cached_inference["model_id"],
                        prompt_version=cached_inference["prompt_version"],
                        tool_calls=cached_inference["tool_calls"],
                        tokens_in=cached_inference["tokens_in"],
                        tokens_out=cached_inference["tokens_out"],
                    )
                    any_cache_hit = True
                    inference_cache_hit = True
                else:
                    ires = infer_factor(resolved_mat, rec.quantities, epd_index)
                    inference_cache_hit = False
                    if ires is not None:
                        cache.set(
                            infer_key,
                            {
                                "decision": ires.decision.model_dump(mode="json"),
                                "model_id": ires.model_id,
                                "prompt_version": ires.prompt_version,
                                "tool_calls": ires.tool_calls,
                                "tokens_in": ires.tokens_in,
                                "tokens_out": ires.tokens_out,
                            },
                        )
                estimate_quantity: float | None = None
                estimate_confidence: float | None = None
                if ires is None:
                    infer_detail = "No admissible analogue estimate found"
                    if human_review_callback is not None and not candidate_records:
                        report_progress(
                            "started",
                            "HUMAN_REVIEW",
                            target,
                            "No admissible EPDs; requesting a user-supplied GWP factor",
                            model_id="interactive-cli",
                        )
                        review_input = human_review_callback(
                            ReviewRequest(
                                kind="manual_factor",
                                target=target,
                                suggested_value="",
                                reason=(
                                    "No admissible EPDs or analogue estimate are "
                                    "available. Enter a GWP factor and unit to use for "
                                    "this calculation, or skip."
                                ),
                                available_units=tuple(
                                    dict.fromkeys(
                                        quantity.unit
                                        for quantity in rec.quantities.values()
                                    )
                                ),
                                available_quantities=tuple(
                                    f"{kind}: {quantity.value:g} {quantity.unit} "
                                    f"({quantity.source}, {quantity.net_or_gross})"
                                    for kind, quantity in rec.quantities.items()
                                ),
                            )
                        )
                        if isinstance(review_input, ManualFactorInput):
                            if (
                                not math.isfinite(review_input.value)
                                or review_input.unit
                                not in {
                                    quantity.unit
                                    for quantity in rec.quantities.values()
                                }
                            ):
                                raise ValueError(
                                    "Manual GWP factor must be finite and use a unit "
                                    "available in the element quantities."
                                )
                            ok, conversion_note, manual_quantity = (
                                convert_quantity_to_declared_unit(
                                    rec.quantities, review_input.unit
                                )
                            )
                            if not ok or manual_quantity is None:
                                raise ValueError(
                                    "Could not convert the element quantity to the "
                                    f"user-supplied factor unit '{review_input.unit}': "
                                    f"{conversion_note}"
                                )
                            assigned = AssignedFactor(
                                value=review_input.value,
                                unit=review_input.unit,
                                tier=None,
                                basis=UserSuppliedBasis(
                                    source=review_input.source,
                                    rationale=(
                                        "User-supplied factor used because no "
                                        "admissible EPD was available."
                                    ),
                                ),
                            )
                            if not defer_gwp_until_resolved:
                                gwp_val = compute_element_gwp(
                                    manual_quantity, review_input.value
                                )
                            infer_detail = (
                                f"Used user-supplied factor {review_input.value:g} "
                                f"kgCO2e/{review_input.unit}"
                            )
                            review_decision = {
                                "kind": "manual_factor",
                                "status": "used",
                                "value": review_input.value,
                                "unit": review_input.unit,
                                "source": review_input.source,
                                "conversion_note": conversion_note,
                            }
                            review_detail = "User-supplied factor applied; flagged for review"
                        elif review_input is None:
                            review_decision = {
                                "kind": "manual_factor",
                                "status": "deferred",
                                "reason": "No user-supplied factor entered.",
                            }
                            review_detail = "No factor entered; element left unresolved"
                        else:
                            raise ValueError(
                                "Manual factor review must return a ManualFactorInput "
                                "or defer the element."
                            )
                        _record_human_review(
                            audit_log,
                            assessment_id,
                            rec,
                            review_decision,
                            "analogue_epd_review",
                        )
                        report_progress(
                            "completed",
                            "HUMAN_REVIEW",
                            target,
                            review_detail,
                            model_id="interactive-cli",
                        )
                    elif candidate_records:
                        infer_detail = (
                            "No analogue estimate could be produced from the "
                            "admissible EPD candidates"
                        )
                else:
                    est_dec: EstimateDecision = ires.decision
                    candidate_by_id = {
                        candidate.epd_id: candidate for candidate in candidate_records
                    }
                    unknown_ids = set(est_dec.analogue_ids) - set(candidate_by_id)
                    if unknown_ids:
                        raise ValueError(
                            "Inference selected analogue EPDs outside the admissible "
                            f"corpus candidates: {sorted(unknown_ids)}"
                        )
                    analogue_ids = est_dec.analogue_ids
                    analogues = [candidate_by_id[epd_id] for epd_id in analogue_ids]
                    estimate = _derive_analogue_estimate(
                        rec, analogues, est_dec.method
                    )
                    if estimate is not None:
                        _, _, estimate_confidence, _ = estimate

                    if (
                        estimate_confidence is not None
                        and estimate_confidence < cfg.confidence_threshold
                        and human_review_callback is not None
                    ):
                        report_progress(
                            "started",
                            "HUMAN_REVIEW",
                            target,
                            "Analogue estimate is below the confidence threshold",
                            model_id="interactive-cli",
                        )
                        review_input = human_review_callback(
                            ReviewRequest(
                                kind="analogue_epds",
                                target=target,
                                suggested_value=", ".join(analogue_ids),
                                reason=(
                                    "The deterministic confidence score is below the "
                                    "required threshold. Select only admissible corpus "
                                    "records or defer to a reviewer."
                                ),
                                confidence=estimate_confidence,
                                candidates=tuple(candidate_records),
                            )
                        )
                        if isinstance(review_input, ManualFactorInput):
                            raise ValueError(
                                "Analogue EPD review must return EPD IDs or defer."
                            )
                        if review_input and review_input.strip():
                            selected_ids = [
                                epd_id.strip()
                                for epd_id in review_input.split(",")
                                if epd_id.strip()
                            ]
                            if (
                                not selected_ids
                                or len(selected_ids) > 8
                                or len(selected_ids) != len(set(selected_ids))
                                or not set(selected_ids).issubset(candidate_by_id)
                            ):
                                raise ValueError(
                                    "Human review selected EPD IDs that are not unique "
                                    "admissible candidates from the loaded corpus."
                                )
                            est_dec = est_dec.model_copy(
                                update={"analogue_ids": selected_ids}
                            )
                            analogue_ids = selected_ids
                            analogues = [
                                candidate_by_id[epd_id] for epd_id in analogue_ids
                            ]
                            estimate = _derive_analogue_estimate(
                                rec, analogues, est_dec.method
                            )
                            estimate_confidence = (
                                estimate[2] if estimate is not None else None
                            )
                            review_status = "confirmed"
                        else:
                            review_status = "deferred"
                        _record_human_review(
                            audit_log,
                            assessment_id,
                            rec,
                            {
                                "kind": "analogue_epds",
                                "status": review_status,
                                "analogue_ids": analogue_ids,
                                "confidence": estimate_confidence,
                            },
                            "analogue_epd_review",
                        )
                        report_progress(
                            "completed",
                            "HUMAN_REVIEW",
                            target,
                            (
                                f"Confirmed analogue IDs: {', '.join(analogue_ids)}"
                                if review_status == "confirmed"
                                else "Deferred to reviewer"
                            ),
                            model_id="interactive-cli",
                        )

                    if estimate is not None:
                        est_val, interval, estimate_confidence, estimate_quantity = estimate
                        if estimate_confidence >= cfg.confidence_threshold:
                            assigned = AssignedFactor(
                                value=est_val,
                                unit=analogues[0].declared_unit,
                                tier=3,
                                interval=interval,
                                basis=EstimatedBasis(
                                    analogue_ids=analogue_ids,
                                    method=est_dec.method,
                                    adjustments=est_dec.adjustments,
                                    confidence=estimate_confidence,
                                    rationale=est_dec.rationale,
                                ),
                            )

                    infer_detail = (
                        f"Assigned Tier 3 from {', '.join(analogue_ids)} "
                        f"(confidence {estimate_confidence:.2f})"
                        if assigned is not None and estimate_confidence is not None
                        else (
                            f"Confidence {estimate_confidence:.2f} below threshold; "
                            "left for review"
                            if estimate_confidence is not None
                            else "No valid deterministic estimate; left for review"
                        )
                    )
                    audit_log.append(
                        AuditRecord(
                            assessment_id=assessment_id,
                            model_hash=rec.model_hash,
                            global_id=rec.global_id,
                            portion_index=rec.portion_index,
                            agent="infer",
                            model_id=ires.model_id,
                            prompt_version=ires.prompt_version,
                            decision=est_dec.model_dump(),
                            evidence_ref=", ".join(est_dec.analogue_ids),
                            tier=3 if assigned is not None else None,
                            tokens_in=0 if inference_cache_hit else ires.tokens_in,
                            tokens_out=0 if inference_cache_hit else ires.tokens_out,
                            cost_usd=(
                                0.0
                                if inference_cache_hit
                                else estimate_cost_usd(
                                    cfg.model_for("infer"), ires.tokens_in, ires.tokens_out
                                )
                            ),
                            cache_hit=inference_cache_hit,
                        )
                    )
                    if (
                        assigned is not None
                        and estimate_quantity is not None
                        and not defer_gwp_until_resolved
                    ):
                        gwp_val = compute_element_gwp(
                            estimate_quantity, assigned.value
                        )
                report_progress(
                    "completed",
                    "INFER",
                    target,
                    infer_detail,
                    model_id=ires.model_id if ires is not None else infer_model_id,
                    tokens_in=(
                        0 if inference_cache_hit or ires is None else ires.tokens_in
                    ),
                    tokens_out=(
                        0 if inference_cache_hit or ires is None else ires.tokens_out
                    ),
                    cache_hit=inference_cache_hit,
                )

        # Accumulate totals
        if assigned is not None:
            tkey = (
                str(assigned.tier)
                if assigned.tier is not None
                else "user_supplied"
            )
            tier_counts[tkey] += 1
            if gwp_val is not None:
                if tier_gwp[tkey] is None:
                    tier_gwp[tkey] = 0.0
                tier_gwp[tkey] = round(tier_gwp[tkey] + gwp_val, 3)
        else:
            tier_counts["unresolved"] += 1

        portions_out.append(
            PortionAssessment(
                global_id=rec.global_id,
                portion_index=rec.portion_index,
                ifc_class=rec.ifc_class,
                name=rec.evidence.name,
                container=rec.container,
                declared_material=rec.declared_material,
                resolved_material=resolved_mat,
                material_basis=material_basis,
                quantity_display=_format_qty(rec),
                assigned_factor=assigned,
                gwp_kgco2e=gwp_val,
                flagged=rec.always_flag or (assigned is None) or (assigned.tier == 4),
                flag_reason=(
                    "Material interpretation confidence is below the required threshold"
                    if agents_enabled
                    and interp_conf < cfg.interpretation_confidence_threshold
                    else None
                ),
                rejected_epds=rejected_epds,
                cache_hit=any_cache_hit,
            )
        )

    # Step 5: Verification Agent
    verify_payload = [
        {
            "global_id": p.global_id,
            "portion_index": p.portion_index,
            "always_flag": p.flagged and p.ifc_class == "IfcBuildingElementProxy",
            "tier": p.assigned_factor.tier if p.assigned_factor else None,
            "factor_basis_kind": (
                p.assigned_factor.basis.kind if p.assigned_factor else None
            ),
            "gwp_kgco2e": p.gwp_kgco2e or 0.0,
            "declared_material": p.declared_material,
            "resolved_material": p.resolved_material,
        }
        for p in portions_out
    ]
    report_progress(
        "started",
        "VERIFY",
        "assessment-wide",
        "Reviewing assignments and review flags",
        model_id="deterministic-rules-v1",
    )
    vres = verify_results(verify_payload)
    reasons = vres.decision.reasons
    flagged_set = set(vres.decision.flagged_ids)
    audit_log.append(
        AuditRecord(
            assessment_id=assessment_id,
            model_hash=import_report.intake["model_hash"],
            global_id="*",
            portion_index=-1,
            agent="verify",
            model_id=vres.model_id,
            prompt_version=vres.prompt_version,
            tool_calls=vres.tool_calls,
            decision=vres.decision.model_dump(),
            evidence_ref="assessment_verification",
            tokens_in=vres.tokens_in,
            tokens_out=vres.tokens_out,
            cost_usd=0.0,
            cache_hit=False,
        )
    )
    report_progress(
        "completed",
        "VERIFY",
        "assessment-wide",
        f"{len(vres.decision.accepted_ids)} accepted, {len(vres.decision.flagged_ids)} flagged",
        model_id=vres.model_id,
        tokens_in=vres.tokens_in,
        tokens_out=vres.tokens_out,
        cache_hit=False,
    )
    for p in portions_out:
        key = f"{p.global_id}#{p.portion_index}"
        if key in flagged_set:
            p.flagged = True
            p.flag_reason = reasons.get(key, "Flagged by Verification Agent")

    if defer_gwp_until_resolved:
        all_factors_resolved = all(
            portion.assigned_factor is not None
            and portion.resolved_material != "unknown_material"
            and portion.material_basis != "unresolved"
            and (
                portion.ifc_class != "IfcBuildingElementProxy"
                or not portion.flagged
                or f"{portion.global_id}#{portion.portion_index}"
                in (reviewed_targets or set())
            )
            for portion in portions_out
        )
        if all_factors_resolved:
            report_progress(
                "started",
                "CALCULATE",
                "assessment-wide",
                "All material and factor review decisions are resolved",
                model_id="deterministic-rules-v1",
            )
            tier_gwp = {key: None for key in tier_gwp}
            for record, portion in zip(import_report.records, portions_out):
                factor = portion.assigned_factor
                if factor is None:
                    raise ValueError(
                        "Calculation gate passed with an unresolved factor."
                    )
                density = None
                thickness = None
                reference_id: str | None = None
                if isinstance(factor.basis, DeclaredBasis):
                    reference_id = factor.basis.epd_id
                elif isinstance(factor.basis, EstimatedBasis):
                    reference_id = (
                        factor.basis.analogue_ids[0]
                        if factor.basis.analogue_ids
                        else None
                    )
                reference_epd = epd_index.get(reference_id) if reference_id else None
                if reference_epd is not None:
                    density = reference_epd.density_kg_m3
                    thickness = reference_epd.thickness_m
                ok, conversion_note, converted_quantity = (
                    convert_quantity_to_declared_unit(
                        record.quantities,
                        factor.unit,
                        density,
                        thickness,
                    )
                )
                if not ok or converted_quantity is None:
                    raise ValueError(
                        f"Could not convert {record.global_id}#{record.portion_index} "
                        f"quantity for final GWP calculation: {conversion_note}"
                    )
                portion.gwp_kgco2e = compute_element_gwp(
                    converted_quantity, factor.value
                )
                tier_key = (
                    str(factor.tier)
                    if factor.tier is not None
                    else "user_supplied"
                )
                current_gwp = tier_gwp[tier_key] or 0.0
                tier_gwp[tier_key] = round(
                    current_gwp + portion.gwp_kgco2e, 3
                )
            report_progress(
                "completed",
                "CALCULATE",
                "assessment-wide",
                "Calculated GWP for all resolved portions",
                model_id="deterministic-rules-v1",
            )
        else:
            report_progress(
                "blocked",
                "CALCULATE",
                "assessment-wide",
                "GWP held until all materials and factors are resolved",
                model_id="deterministic-rules-v1",
            )

    total_gwp = (
        round(sum(value or 0.0 for value in tier_gwp.values()), 3)
        if any(value is not None for value in tier_gwp.values())
        else None
    )
    tok_in, tok_out = audit_log.total_tokens()

    return AssessmentSummary(
        assessment_id=assessment_id,
        model_hash=import_report.intake["model_hash"],
        file_name=import_report.intake["file_name"],
        schema_version=import_report.intake["schema"],
        epd_corpus_path=str(corpus_path),
        epd_record_count=len(epd_corpus),
        total_elements=import_report.total_elements,
        total_portions=import_report.total_portions,
        total_gwp_kgco2e=total_gwp,
        tier_counts=tier_counts,
        tier_gwp=tier_gwp,
        cache_stats={"hits": cache.hits, "misses": cache.misses},
        total_tokens_in=tok_in,
        total_tokens_out=tok_out,
        total_cost_usd=audit_log.total_cost_usd(),
        intake_steps=import_report.intake["steps"],
        intake_warnings=import_report.intake["warnings"],
        excluded_counts=import_report.excluded_counts,
        failure_modes=import_report.failure_modes,
        portions=portions_out,
        audit_records=[r.model_dump() for r in audit_log.records],
    )
