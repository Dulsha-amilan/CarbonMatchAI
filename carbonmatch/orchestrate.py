"""Hub-and-spoke assessment orchestrator (Section 5.4-5.7, 9.1)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from carbonmatch.agents.infer import infer_factor
from carbonmatch.agents.interpret import interpret_element
from carbonmatch.agents.match import match_element
from carbonmatch.agents.schemas import (
    AssignedFactor,
    DeclaredBasis,
    EstimateDecision,
    EstimatedBasis,
    InterpretedElement,
    MatchDecision,
)
from carbonmatch.agents.verify import verify_results
from carbonmatch.audit import AuditLog, AuditRecord
from carbonmatch.audit.log import estimate_cost_usd
from carbonmatch.cache import DecisionCache, cache_key
from carbonmatch.calc import compute_element_gwp, derive_estimated_factor
from carbonmatch.config import cfg
from carbonmatch.epd import EPDIndex, load_epd_corpus, load_nabers_factors
from carbonmatch.ifc import ElementRecord, ImportReport, import_ifc
from carbonmatch.rules import assign_tier_from_epd, convert_quantity_to_declared_unit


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
    total_elements: int
    total_portions: int
    total_gwp_kgco2e: float
    tier_counts: dict[str, int]
    tier_gwp: dict[str, float]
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
    return (
        name.lower()
        .strip()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("13mm", "")
        .strip("_")
    )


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


def run_assessment(
    ifc_path: Path,
    epd_path: Path | None = None,
    nabers_path: Path | None = None,
    db_path: Path | None = None,
) -> AssessmentSummary:
    """Execute a complete end-to-end CarbonMatchAI assessment."""
    assessment_id = f"ASM-{uuid.uuid4().hex[:8].upper()}"
    import_report: ImportReport = import_ifc(ifc_path)
    epd_corpus = load_epd_corpus(epd_path)
    epd_index = EPDIndex(epd_corpus)
    nabers = load_nabers_factors(nabers_path)

    audit_log = AuditLog(db_path=db_path)
    cache = DecisionCache()

    portions_out: list[PortionAssessment] = []
    tier_counts: dict[str, int] = {"1": 0, "2": 0, "3": 0, "4": 0, "unresolved": 0}
    tier_gwp: dict[str, float] = {"1": 0.0, "2": 0.0, "3": 0.0, "4": 0.0}

    for rec in import_report.records:
        any_cache_hit = False
        rejected_epds: list[dict[str, Any]] = []

        # Step 1: Material Interpretation (if missing or generic)
        if rec.declared_material is not None:
            resolved_mat = _normalize_material_key(rec.declared_material)
            interp_conf = 1.0
        else:
            ckey = cache_key(rec, "interpret", "v1", cfg.model_for("interpret"))
            cached = cache.get(ckey)
            if cached is not None:
                interp_dec: InterpretedElement = cached["decision"]
                any_cache_hit = True
                audit_log.append(
                    AuditRecord(
                        assessment_id=assessment_id,
                        model_hash=rec.model_hash,
                        global_id=rec.global_id,
                        portion_index=rec.portion_index,
                        agent="interpret",
                        model_id=cached["model_id"],
                        prompt_version=cached["prompt_version"],
                        decision=interp_dec.model_dump(),
                        evidence_ref=interp_dec.evidence_basis,
                        cache_hit=True,
                    )
                )
            else:
                res = interpret_element(rec)
                interp_dec = res.decision
                cache.set(ckey, {"decision": interp_dec, "model_id": res.model_id, "prompt_version": res.prompt_version})
                audit_log.append(
                    AuditRecord(
                        assessment_id=assessment_id,
                        model_hash=rec.model_hash,
                        global_id=rec.global_id,
                        portion_index=rec.portion_index,
                        agent="interpret",
                        model_id=res.model_id,
                        prompt_version=res.prompt_version,
                        tool_calls=res.tool_calls,
                        decision=interp_dec.model_dump(),
                        evidence_ref=interp_dec.evidence_basis,
                        tokens_in=res.tokens_in,
                        tokens_out=res.tokens_out,
                        cost_usd=estimate_cost_usd(cfg.model_for("interpret"), res.tokens_in, res.tokens_out),
                        cache_hit=False,
                    )
                )
            resolved_mat = interp_dec.material_class
            interp_conf = interp_dec.confidence

        # If interpretation confidence is below threshold, skip EPD matching and fall through to Tier 4 / review
        assigned: AssignedFactor | None = None
        gwp_val: float | None = None

        if interp_conf >= cfg.interpretation_confidence_threshold and rec.quantities:
            # Step 2: EPD Matching (with cache)
            mkey = cache_key(rec, "match", "v1", cfg.model_for("match"))
            mcached = cache.get(mkey)
            if mcached is not None:
                match_dec = mcached["decision"]
                rejected_epds = mcached["rejected"]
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
                cache.set(
                    mkey,
                    {
                        "decision": match_dec,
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
                        cost_usd=estimate_cost_usd(cfg.model_for("match"), mres.tokens_in, mres.tokens_out),
                        cache_hit=False,
                    )
                )

            if isinstance(match_dec, MatchDecision):
                epd = epd_index.get(match_dec.epd_id)
                if epd:
                    ok, conv_note, conv_qty = convert_quantity_to_declared_unit(
                        rec.quantities, epd.declared_unit, epd.density_kg_m3, epd.thickness_m
                    )
                    if ok and conv_qty is not None:
                        tier = assign_tier_from_epd(epd.tier_type)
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
                ires = infer_factor(resolved_mat, rec.quantities, epd_index)
                if ires is not None:
                    est_dec: EstimateDecision = ires.decision
                    analogues = [epd_index.get(aid) for aid in est_dec.analogue_ids if epd_index.get(aid)]
                    if analogues:
                        target_unit = analogues[0].declared_unit
                        ok, conv_note, conv_qty = convert_quantity_to_declared_unit(
                            rec.quantities, target_unit, analogues[0].density_kg_m3, analogues[0].thickness_m
                        )
                        if ok and conv_qty is not None:
                            est_val, interval, conf = derive_estimated_factor(
                                [a.gwp_total for a in analogues], est_dec.method
                            )
                            if conf >= cfg.confidence_threshold:
                                gwp_val = compute_element_gwp(conv_qty, est_val)
                                assigned = AssignedFactor(
                                    value=est_val,
                                    unit=target_unit,
                                    tier=3,
                                    interval=interval,
                                    basis=EstimatedBasis(
                                        analogue_ids=est_dec.analogue_ids,
                                        method=est_dec.method,
                                        adjustments=est_dec.adjustments,
                                        confidence=conf,
                                        rationale=est_dec.rationale,
                                    ),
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
                                        tier=3,
                                        tokens_in=ires.tokens_in,
                                        tokens_out=ires.tokens_out,
                                        cost_usd=estimate_cost_usd(cfg.model_for("infer"), ires.tokens_in, ires.tokens_out),
                                        cache_hit=False,
                                    )
                                )

        # Step 4: Tier 4 National Default Fallback (NABERS)
        if assigned is None and rec.quantities and resolved_mat in nabers:
            nf = nabers[resolved_mat]
            ok, conv_note, conv_qty = convert_quantity_to_declared_unit(
                rec.quantities, nf.unit, nf.density_kg_m3, nf.thickness_m
            )
            if ok and conv_qty is not None:
                gwp_val = compute_element_gwp(conv_qty, nf.value)
                assigned = AssignedFactor(
                    value=nf.value,
                    unit=nf.unit,
                    tier=4,
                    basis=DeclaredBasis(
                        kind="national_default",
                        source=nf.source,
                        conversion_note=conv_note,
                        rationale=f"Fallback to NABERS national default factor for '{resolved_mat}'.",
                    ),
                )

        # Accumulate totals
        if assigned is not None and gwp_val is not None:
            tkey = str(assigned.tier)
            tier_counts[tkey] += 1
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
                material_basis=rec.material_basis,
                quantity_display=_format_qty(rec),
                assigned_factor=assigned,
                gwp_kgco2e=gwp_val,
                flagged=rec.always_flag or (assigned is None) or (assigned.tier == 4),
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
            "gwp_kgco2e": p.gwp_kgco2e or 0.0,
        }
        for p in portions_out
    ]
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
            cost_usd=estimate_cost_usd(cfg.model_for("verify"), vres.tokens_in, vres.tokens_out),
            cache_hit=False,
        )
    )
    for p in portions_out:
        key = f"{p.global_id}#{p.portion_index}"
        if key in flagged_set:
            p.flagged = True
            p.flag_reason = reasons.get(key, "Flagged by Verification Agent")

    total_gwp = round(sum(p.gwp_kgco2e for p in portions_out if p.gwp_kgco2e is not None), 3)
    tok_in, tok_out = audit_log.total_tokens()

    return AssessmentSummary(
        assessment_id=assessment_id,
        model_hash=import_report.intake["model_hash"],
        file_name=import_report.intake["file_name"],
        schema_version=import_report.intake["schema"],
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
