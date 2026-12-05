"""Presentation placeholder for the Verification Agent."""

from __future__ import annotations

from typing import Any

from .loop import AgentRunResult, load_prompt
from .schemas import VerificationResult


def verify_results(assessed_portions: list[dict[str, Any]]) -> AgentRunResult:
    _, pver = load_prompt("verify")
    flagged: list[str] = []
    reasons: dict[str, str] = {}
    for item in assessed_portions:
        key = f"{item['global_id']}#{item['portion_index']}"
        flagged.append(key)
        declared_material = item.get("declared_material")
        resolved_material = item.get("resolved_material")
        if declared_material or (resolved_material and resolved_material != "unknown_material"):
            reasons[key] = "AI suggestions disabled: reviewer to verify the IFC material"
        else:
            reasons[key] = "AI suggestions disabled: reviewer to assign the missing material"
    decision = VerificationResult(
        accepted_ids=[],
        flagged_ids=flagged,
        reasons=reasons,
    )
    return AgentRunResult(
        decision=decision,
        model_id="placeholder",
        prompt_version=pver,
        tool_calls=[],
        tokens_in=0,
        tokens_out=0,
    )
