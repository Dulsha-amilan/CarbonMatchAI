"""Custom ~20-line agent loop and response validator (Section 9.4, 9.6).

No external agent framework (LangGraph/CrewAI) is used, keeping control
flow explicit and auditable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError

from carbonmatch.config import cfg

T = TypeVar("T", bound=BaseModel)

FORBIDDEN_NUMERIC_KEYS = frozenset({"gwp", "co2e", "kgco2e", "impact", "value"})


class NumericLeak(Exception):
    """Raised when an agent response attempts to emit a numeric carbon value (TC17)."""


class BudgetExceeded(Exception):
    """Raised when an agent exceeds max_turns or tool failure budget (TC18)."""


@dataclass
class AgentSystem:
    name: str
    prompt: str
    prompt_version: str


@dataclass
class AgentRunResult:
    decision: Any
    model_id: str
    prompt_version: str
    tool_calls: list[dict[str, Any]]
    tokens_in: int
    tokens_out: int


def load_prompt(agent_name: str, version: str = "v1") -> tuple[str, str]:
    path = cfg.prompts_dir / f"{agent_name}_{version}.txt"
    text = path.read_text(encoding="utf-8")
    h = sha256(text.encode("utf-8")).hexdigest()[:10]
    return text, f"{version}-{h}"


def validate_response(payload: dict[str, Any], model_cls: type[T]) -> T:
    """Enforce the no-numeric rule (Section 9.6, TC17) before Pydantic validation."""
    for key in FORBIDDEN_NUMERIC_KEYS:
        if key in payload:
            raise NumericLeak(f"Forbidden numeric key '{key}' in agent response (TC17)")
    return model_cls.model_validate(payload)


def run_agent(
    system: AgentSystem,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_fns: dict[str, Callable[..., Any]],
    response_model: type[T],
    simulated_fn: Callable[[dict[str, Callable[..., Any]]], dict[str, Any]] | None = None,
    max_turns: int | None = None,
) -> AgentRunResult:
    """Execute the tool-use loop (Section 9.4) with Anthropic SDK or local simulator."""
    budget = max_turns or cfg.max_turns_per_agent
    model_id = cfg.model_for(system.name)
    recorded_tool_calls: list[dict[str, Any]] = []

    # Use live Anthropic API only if key is set and mock mode is disabled
    if cfg.anthropic_api_key and not cfg.use_mock_llm_if_no_key:
        import anthropic

        client = anthropic.Anthropic(api_key=cfg.anthropic_api_key)
        total_in = 0
        total_out = 0
        consecutive_failures: dict[str, int] = {}

        for _turn in range(budget):
            resp = client.messages.create(
                model=model_id,
                system=system.prompt,
                messages=messages,
                tools=tools,
                max_tokens=2048,
                temperature=0.0,
            )
            total_in += getattr(resp.usage, "input_tokens", 0)
            total_out += getattr(resp.usage, "output_tokens", 0)
            messages.append({"role": "assistant", "content": resp.content})

            calls = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            if not calls:
                text_blocks = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
                raw_text = "\n".join(text_blocks).strip()
                payload = json.loads(raw_text)
                try:
                    obj = validate_response(payload, response_model)
                    return AgentRunResult(
                        decision=obj,
                        model_id=model_id,
                        prompt_version=system.prompt_version,
                        tool_calls=recorded_tool_calls,
                        tokens_in=total_in,
                        tokens_out=total_out,
                    )
                except (NumericLeak, ValidationError) as exc:
                    # One retry with validation error returned to the agent (Table 15)
                    messages.append(
                        {"role": "user", "content": f"Validation error: {exc}. Fix and retry without numeric impact fields."}
                    )
                    continue

            results = []
            for call_block in calls:
                tname = call_block.name
                tinput = call_block.input
                try:
                    out = tool_fns[tname](**tinput)
                    consecutive_failures[tname] = 0
                except Exception as exc:
                    consecutive_failures[tname] = consecutive_failures.get(tname, 0) + 1
                    if consecutive_failures[tname] >= cfg.max_consecutive_tool_failures:
                        raise BudgetExceeded(f"Tool '{tname}' failed consecutively: {exc}") from exc
                    out = {"error": str(exc)}
                recorded_tool_calls.append({"tool": tname, "input": tinput})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call_block.id,
                        "content": json.dumps(out),
                    }
                )
            messages.append({"role": "user", "content": results})

        raise BudgetExceeded(f"Agent '{system.name}' exceeded turn budget ({budget})")

    # Local deterministic simulator for offline/demo runs
    if simulated_fn is None:
        raise RuntimeError("No ANTHROPIC_API_KEY configured and no simulated_fn provided")

    def wrapped_tool(name: str, **kwargs: Any) -> Any:
        recorded_tool_calls.append({"tool": name, "input": kwargs})
        return tool_fns[name](**kwargs)

    wrapped_map = {k: (lambda name=k: (lambda **kw: wrapped_tool(name, **kw)))() for k in tool_fns}
    payload = simulated_fn(wrapped_map)
    obj = validate_response(payload, response_model)
    return AgentRunResult(
        decision=obj,
        model_id=f"{model_id} (local-sim)",
        prompt_version=system.prompt_version,
        tool_calls=recorded_tool_calls,
        tokens_in=850,
        tokens_out=140,
    )
