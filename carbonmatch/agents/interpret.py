"""Material interpretation agent for incomplete or generic IFC material evidence."""

from __future__ import annotations

import json

from carbonmatch.ifc.evidence import ElementRecord

from .loop import AgentRunResult, AgentSystem, load_prompt, run_agent
from .schemas import InterpretedElement


def interpret_element(record: ElementRecord) -> AgentRunResult:
    prompt, prompt_version = load_prompt("interpret")
    return run_agent(
        AgentSystem("interpret", prompt, prompt_version),
        [
            {
                "role": "user",
                "content": json.dumps(record.evidence.model_dump(mode="json")),
            }
        ],
        tools=[],
        tool_fns={},
        response_model=InterpretedElement,
    )
