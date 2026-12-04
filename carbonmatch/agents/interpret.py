"""Material Interpretation Agent (Section 5.2, Table 11, UC for F3)."""

from __future__ import annotations

import json
from typing import Any

from carbonmatch.ifc.evidence import ElementRecord
from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import InterpretedElement


def _simulate_interpret(record: ElementRecord) -> dict[str, Any]:
    ev = record.evidence
    text = f"{ev.ifc_class} {ev.name or ''} {ev.object_type or ''} {ev.type_name or ''}".lower()

    if "steel" in text or "250uc" in text or "ub/uc" in text:
        return {
            "material_class": "structural_steel",
            "confidence": 0.91,
            "evidence_basis": f"Inferred structural_steel from name='{ev.name}', object_type='{ev.object_type}'",
        }
    if "32" in text and "concrete" in text:
        return {
            "material_class": "concrete_32mpa",
            "confidence": 0.90,
            "evidence_basis": f"Inferred concrete_32mpa from name='{ev.name}'",
        }
    if "40" in text and "concrete" in text:
        return {
            "material_class": "concrete_40mpa",
            "confidence": 0.90,
            "evidence_basis": f"Inferred concrete_40mpa from name='{ev.name}'",
        }
    if "window" in text or "glazed" in text:
        # Generic material "Default" on window -> low confidence per TC12
        return {
            "material_class": "aluminium_window",
            "confidence": 0.52,
            "evidence_basis": f"Generic material on {ev.ifc_class}; low confidence inference from '{ev.object_type}'",
        }
    if "baffle" in text or "proxy" in ev.ifc_class.lower():
        return {
            "material_class": "acoustic_baffle",
            "confidence": 0.45,
            "evidence_basis": f"IfcBuildingElementProxy '{ev.name}' lacks material; low confidence",
        }
    return {
        "material_class": "unknown_material",
        "confidence": 0.30,
        "evidence_basis": "Insufficient evidence in EvidenceBundle",
    }


def interpret_element(record: ElementRecord) -> AgentRunResult:
    prompt, pver = load_prompt("interpret")
    system = AgentSystem(name="interpret", prompt=prompt, prompt_version=pver)
    messages = [{"role": "user", "content": json.dumps(record.evidence.model_dump())}]
    return run_agent(
        system=system,
        messages=messages,
        tools=[],
        tool_fns={},
        response_model=InterpretedElement,
        simulated_fn=lambda _tools: _simulate_interpret(record),
    )
