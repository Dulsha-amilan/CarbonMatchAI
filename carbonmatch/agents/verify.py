"""Verification Agent (Section 5.2, Table 11)."""

from __future__ import annotations

from typing import Any

from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import VerificationResult


def verify_results(assessed_portions: list[dict[str, Any]]) -> AgentRunResult:
    prompt, pver = load_prompt("verify")
    system = AgentSystem(name="verify", prompt=prompt, prompt_version=pver)

    def simulate(_tools: dict[str, Any]) -> dict[str, Any]:
        accepted: list[str] = []
        flagged: list[str] = []
        reasons: dict[str, str] = {}

        for item in assessed_portions:
            key = f"{item['global_id']}#{item['portion_index']}"
            if item.get("always_flag"):
                flagged.append(key)
                reasons[key] = "IfcBuildingElementProxy: always flagged for human verification"
            elif item.get("tier") is None:
                flagged.append(key)
                reasons[key] = "Unresolved: no admissible EPD, analogue, or fallback factor"
            elif item.get("tier") == 4:
                flagged.append(key)
                reasons[key] = "Tier 4 national default fallback (low interpretation confidence or no EPD)"
            elif item.get("gwp_kgco2e", 0.0) < 0:
                flagged.append(key)
                reasons[key] = "Negative net GWP requires assessor verification"
            else:
                accepted.append(key)

        return {
            "accepted_ids": accepted,
            "flagged_ids": flagged,
            "reasons": reasons,
        }

    return run_agent(
        system=system,
        messages=[{"role": "user", "content": "Verify assessment results."}],
        tools=[],
        tool_fns={},
        response_model=VerificationResult,
        simulated_fn=simulate,
    )
