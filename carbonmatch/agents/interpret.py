"""Presentation placeholder for the Material Interpretation Agent."""

from __future__ import annotations

from carbonmatch.ifc.evidence import ElementRecord
from .loop import AgentRunResult, load_prompt
from .schemas import InterpretedElement


def interpret_element(record: ElementRecord) -> AgentRunResult:
    _, pver = load_prompt("interpret")
    decision = InterpretedElement(
        material_class="unknown_material",
        confidence=0.0,
        evidence_basis="Presentation placeholder: agent interpretation not implemented",
    )
    return AgentRunResult(
        decision=decision,
        model_id="placeholder",
        prompt_version=pver,
        tool_calls=[],
        tokens_in=0,
        tokens_out=0,
    )
