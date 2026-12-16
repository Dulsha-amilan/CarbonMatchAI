"""Deterministic verification and human-review flagging."""

from __future__ import annotations

from typing import Any

from .loop import AgentRunResult, load_prompt
from .schemas import VerificationResult


def verify_results(assessed_portions: list[dict[str, Any]]) -> AgentRunResult:
    _, pver = load_prompt("verify")
    accepted: list[str] = []
    flagged: list[str] = []
    reasons: dict[str, str] = {}
    for item in assessed_portions:
        key = f"{item['global_id']}#{item['portion_index']}"
        if item.get("always_flag"):
            flagged.append(key)
            reasons[key] = "IfcBuildingElementProxy requires technical review"
        elif item.get("factor_basis_kind") == "user_supplied":
            flagged.append(key)
            reasons[key] = "User-supplied factor requires technical review"
        elif item.get("tier") is None:
            flagged.append(key)
            if item.get("resolved_material") == "unknown_material":
                reasons[key] = "Material is unresolved; assign or verify it before assessment"
            else:
                reasons[key] = "No admissible factor was assigned; technical review required"
        else:
            accepted.append(key)
    decision = VerificationResult(
        accepted_ids=accepted,
        flagged_ids=flagged,
        reasons=reasons,
    )
    return AgentRunResult(
        decision=decision,
        model_id="deterministic-rules-v1",
        prompt_version=pver,
        tool_calls=[],
        tokens_in=0,
        tokens_out=0,
    )
