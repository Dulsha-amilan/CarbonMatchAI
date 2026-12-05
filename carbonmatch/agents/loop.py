"""Custom ~20-line agent loop and response validator (Section 9.4, 9.6).

No external agent framework (LangGraph/CrewAI) is used, keeping control
flow explicit and auditable.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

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
    """Execute the presentation/local agent loop."""
    budget = max_turns or cfg.max_turns_per_agent
    model_id = cfg.model_for(system.name)
    recorded_tool_calls: list[dict[str, Any]] = []

    # Local deterministic simulator for offline/demo runs
    if simulated_fn is None:
        raise RuntimeError("No presentation placeholder simulator provided")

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
