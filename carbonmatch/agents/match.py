"""EPD Matching Agent (Section 5.2, UC3)."""

from __future__ import annotations

import json
from typing import Any

from carbonmatch.config import cfg
from carbonmatch.epd.index import EPDIndex
from carbonmatch.ifc.evidence import ElementRecord
from carbonmatch.rules import check_admissibility
from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import MatchDecision, NoAdmissibleEPD


def match_element(
    record: ElementRecord,
    material_class: str,
    epd_index: EPDIndex,
) -> tuple[AgentRunResult, list[dict[str, Any]]]:
    """Run Matching Agent with search_epds and check_admissibility tools."""
    prompt, pver = load_prompt("match")
    system = AgentSystem(name="match", prompt=prompt, prompt_version=pver)
    rejected: list[dict[str, Any]] = []

    def search_epds(query: str) -> list[dict[str, Any]]:
        hits = epd_index.search(query, top_k=5)
        return [
            {
                "epd_id": r.epd_id,
                "name": r.name,
                "material_class": r.material_class,
                "tier_type": r.tier_type,
                "declared_unit": r.declared_unit,
                "valid_until": r.valid_until,
            }
            for r in hits
        ]

    def tool_check_admissibility(epd_id: str) -> dict[str, Any]:
        epd = epd_index.get(epd_id)
        if not epd:
            return {"epd_id": epd_id, "admissible": False, "failures": {"lookup": "Not found"}}
        return check_admissibility(epd, record.quantities, cfg.default_modules_required)

    tool_fns = {
        "search_epds": search_epds,
        "check_admissibility": tool_check_admissibility,
    }

    def simulate(tools: dict[str, Any]) -> dict[str, Any]:
        candidates = tools["search_epds"](query=material_class)
        # Filter to matching material_class first (exact or close)
        exact_or_close = [
            c for c in candidates
            if c["material_class"] == material_class
            or material_class in c["material_class"]
        ]
        for cand in exact_or_close:
            res = tools["check_admissibility"](epd_id=cand["epd_id"])
            if res["admissible"]:
                note = res.get("conversion_note") or "Direct unit match"
                return {
                    "epd_id": cand["epd_id"],
                    "checks_passed": res["checks_passed"],
                    "rationale": f"Selected {cand['tier_type']} EPD '{cand['name']}'. {note}.",
                }
            else:
                rejected.append({"epd_id": cand["epd_id"], "failures": res["failures"]})
        return {
            "reason": f"No admissible EPD found for '{material_class}'",
            "rejected_candidates": [r["epd_id"] for r in rejected],
        }

    # Determine response model dynamically in simulator based on whether an admissible match exists
    # First run simulator or live loop
    messages = [
        {
            "role": "user",
            "content": json.dumps(
                {
                    "material_class": material_class,
                    "ifc_class": record.ifc_class,
                    "quantities": {k: v.model_dump() for k, v in record.quantities.items()},
                }
            ),
        }
    ]

    # Pre-check in simulator so response_model aligns cleanly
    # (In live mode, a Union[MatchDecision, NoAdmissibleEPD] wrapper would be used)
    class MatchOrNone(MatchDecision):
        pass

    # Run with a simple wrapper check
    def _run() -> AgentRunResult:
        # Check if admissible exists via simulate when in mock mode
        recorded: list[dict[str, Any]] = []

        def sim_wrapper(tools: dict[str, Any]) -> dict[str, Any]:
            out = simulate(tools)
            return out

        # Try MatchDecision first; if 'epd_id' not in payload, validate as NoAdmissibleEPD
        if cfg.use_mock_llm_if_no_key or not cfg.anthropic_api_key:
            def wrap(name: str, **kw: Any) -> Any:
                recorded.append({"tool": name, "input": kw})
                return tool_fns[name](**kw)

            wmap = {k: (lambda n=k: (lambda **kw: wrap(n, **kw)))() for k in tool_fns}
            payload = sim_wrapper(wmap)
            model_cls = MatchDecision if "epd_id" in payload else NoAdmissibleEPD
            from .loop import validate_response
            obj = validate_response(payload, model_cls)
            return AgentRunResult(
                decision=obj,
                model_id=f"{cfg.model_for('match')} (local-sim)",
                prompt_version=system.prompt_version,
                tool_calls=recorded,
                tokens_in=920,
                tokens_out=160,
            )
        return run_agent(
            system=system,
            messages=messages,
            tools=[],
            tool_fns=tool_fns,
            response_model=MatchDecision,
        )

    return _run(), rejected
