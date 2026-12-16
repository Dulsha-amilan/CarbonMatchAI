"""Analogue selection agent for factor estimation."""

from __future__ import annotations

import json

from carbonmatch.epd.index import EPDIndex
from carbonmatch.epd.schema import EPDRecord
from carbonmatch.rules import check_admissibility

from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import EstimateDecision


def admissible_analogue_candidates(
    material_class: str,
    element_quantities: dict,
    epd_index: EPDIndex,
    top_k: int = 8,
) -> list[EPDRecord]:
    candidates = [
        candidate
        for candidate in epd_index.search(
            material_class, top_k=len(epd_index.records)
        )
        if check_admissibility(candidate, element_quantities)["admissible"]
    ]
    if not candidates:
        return []
    target_unit = candidates[0].declared_unit
    return [
        candidate
        for candidate in candidates
        if candidate.declared_unit == target_unit
    ][:top_k]


def infer_factor(
    material_class: str,
    element_quantities: dict,
    epd_index: EPDIndex,
) -> AgentRunResult | None:
    """Select analogue EPDs; numeric factors remain in deterministic calculation code."""
    candidates = admissible_analogue_candidates(
        material_class, element_quantities, epd_index
    )
    if not candidates:
        return None

    prompt, prompt_version = load_prompt("infer")
    candidate_data = [
        {
            "epd_id": epd.epd_id,
            "name": epd.name,
            "material_class": epd.material_class,
            "tier_type": epd.tier_type,
            "pcr": epd.pcr,
            "declared_unit": epd.declared_unit,
            "modules": epd.modules,
            "valid_until": epd.valid_until,
            "country": epd.country,
        }
        for epd in candidates
    ]
    result = run_agent(
        AgentSystem("infer", prompt, prompt_version),
        [
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "material_class": material_class,
                        "quantities": {
                            key: quantity.model_dump(mode="json")
                            for key, quantity in element_quantities.items()
                        },
                        "candidate_epds": candidate_data,
                    }
                ),
            }
        ],
        tools=[],
        tool_fns={},
        response_model=EstimateDecision,
    )
    candidate_ids = {candidate.epd_id for candidate in candidates}
    unknown_ids = set(result.decision.analogue_ids) - candidate_ids
    if unknown_ids:
        raise ValueError(f"Inference agent selected unknown EPD IDs: {sorted(unknown_ids)}")
    return result
