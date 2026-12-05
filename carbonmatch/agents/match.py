"""Presentation placeholder for the EPD Matching Agent."""

from __future__ import annotations

from carbonmatch.ifc.evidence import ElementRecord
from carbonmatch.epd.index import EPDIndex
from .loop import AgentRunResult, load_prompt
from .schemas import NoAdmissibleEPD


def match_element(
    record: ElementRecord,
    material_class: str,
    epd_index: EPDIndex,
) -> tuple[AgentRunResult, list[dict]]:
    """Return a placeholder no-match result without contacting an agent."""
    _, pver = load_prompt("match")
    decision = NoAdmissibleEPD(
        reason="Presentation placeholder: EPD matching not implemented",
        rejected_candidates=[],
    )
    return (
        AgentRunResult(
            decision=decision,
            model_id="placeholder",
            prompt_version=pver,
            tool_calls=[],
            tokens_in=0,
            tokens_out=0,
        ),
        [],
    )
