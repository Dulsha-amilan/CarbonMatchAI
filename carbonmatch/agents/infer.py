"""Factor Estimation (Inference) Agent (Section 5.2, UC4)."""

from __future__ import annotations

import json
from typing import Any

from carbonmatch.config import cfg
from carbonmatch.epd.index import EPDIndex
from carbonmatch.rules import check_admissibility
from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import EstimateDecision


def infer_factor(
    material_class: str,
    element_quantities: dict,
    epd_index: EPDIndex,
) -> AgentRunResult | None:
    """Propose analogue EPDs and derivation method when no admissible EPD exists."""
    prompt, pver = load_prompt("infer")
    system = AgentSystem(name="infer", prompt=prompt, prompt_version=pver)

    # Find admissible analogues in the wider pool (e.g., EC3 analogues)
    candidates = epd_index.search(f"{material_class} analogue", top_k=6)
    admissible_analogues = []
    for c in candidates:
        res = check_admissibility(c, element_quantities, cfg.default_modules_required)
        if res["admissible"]:
            admissible_analogues.append(c)

    if not admissible_analogues:
        return None

    def simulate(_tools: dict[str, Any]) -> dict[str, Any]:
        ids = [a.epd_id for a in admissible_analogues[:4]]
        return {
            "analogue_ids": ids,
            "method": "mass_weighted_mean",
            "adjustments": ["regional_mix_analogue"],
            "rationale": f"Selected {len(ids)} admissible analogue EPDs for '{material_class}' from EC3/corpus.",
        }

    messages = [
        {
            "role": "user",
            "content": json.dumps({"material_class": material_class}),
        }
    ]
    return run_agent(
        system=system,
        messages=messages,
        tools=[],
        tool_fns={},
        response_model=EstimateDecision,
        simulated_fn=simulate,
    )
