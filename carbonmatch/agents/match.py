"""Deterministic EPD admissibility checks for a resolved material class."""

from __future__ import annotations

from carbonmatch.config import cfg
from carbonmatch.epd.index import EPDIndex
from carbonmatch.ifc.evidence import ElementRecord
from carbonmatch.rules import (
    check_modules,
    check_pcr,
    check_validity,
    convert_quantity_to_declared_unit,
)

from .loop import AgentRunResult, load_prompt
from .schemas import MatchDecision, NoAdmissibleEPD


def match_element(
    record: ElementRecord,
    material_class: str,
    epd_index: EPDIndex,
) -> tuple[AgentRunResult, list[dict]]:
    """Return a match only when class, PCR, modules, validity, and units pass."""
    _, prompt_version = load_prompt("match")
    candidates = [
        epd
        for epd in epd_index.search(material_class, top_k=len(epd_index.records))
        if epd.material_class.lower() == material_class.lower()
    ]
    rejected: list[dict] = []
    for epd in candidates:
        checks: list[str] = []
        failures: list[str] = []
        pcr_ok, pcr_note = check_pcr(epd.pcr)
        if pcr_ok:
            checks.append("pcr")
        else:
            failures.append(pcr_note)

        modules_ok, modules_note = check_modules(epd.modules, cfg.default_modules_required)
        if modules_ok:
            checks.append("modules")
        else:
            failures.append(modules_note)

        valid, validity_note = check_validity(epd.valid_until)
        if valid:
            checks.append("validity")
        else:
            failures.append(validity_note)

        unit_ok, unit_note, _ = convert_quantity_to_declared_unit(
            record.quantities, epd.declared_unit, epd.density_kg_m3, epd.thickness_m
        )
        if unit_ok:
            checks.append("unit")
        else:
            failures.append(unit_note)

        if not failures:
            decision = MatchDecision(
                epd_id=epd.epd_id,
                checks_passed=checks,
                rationale="Exact material-class match passed all deterministic admissibility checks.",
            )
            return (
                AgentRunResult(decision, "deterministic-rules-v1", prompt_version, [], 0, 0),
                rejected,
            )
        rejected.append({"epd_id": epd.epd_id, "reasons": failures})

    reason = (
        "No EPDs found for this material class."
        if not candidates
        else "All exact material-class EPD candidates failed admissibility checks."
    )
    decision = NoAdmissibleEPD(
        reason=reason,
        rejected_candidates=[item["epd_id"] for item in rejected],
    )
    return (
        AgentRunResult(decision, "deterministic-rules-v1", prompt_version, [], 0, 0),
        rejected,
    )
