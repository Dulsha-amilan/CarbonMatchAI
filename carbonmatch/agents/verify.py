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
        reasons[key] = "Presentation placeholder: verification not implemented"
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
