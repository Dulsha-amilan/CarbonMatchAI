"""Custom ~20-line agent loop and response validator (Section 9.4, 9.6).

No external agent framework (LangGraph/CrewAI) is used, keeping control
flow explicit and auditable.
"""

from __future__ import annotations

import contextvars
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from typing import Any, TypeVar
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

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

    def reject_numeric_keys(value: Any) -> None:
        if isinstance(value, dict):
            for key, nested in value.items():
                if key.lower() in FORBIDDEN_NUMERIC_KEYS:
                    raise NumericLeak(f"Forbidden numeric key '{key}' in agent response (TC17)")
                reject_numeric_keys(nested)
        elif isinstance(value, list):
            for nested in value:
                reject_numeric_keys(nested)

    reject_numeric_keys(payload)
    return model_cls.model_validate(payload)


_stream_listener: contextvars.ContextVar[
    Callable[[str, str, str, str], None] | None
] = contextvars.ContextVar("carbonmatch_stream_listener", default=None)


def set_stream_listener(
    listener: Callable[[str, str, str, str], None] | None,
) -> contextvars.Token[Callable[[str, str, str, str], None] | None]:
    """Register a callback receiving (agent_name, model_id, kind, chunk) stream events."""
    return _stream_listener.set(listener)


def reset_stream_listener(
    token: contextvars.Token[Callable[[str, str, str, str], None] | None],
) -> None:
    """Restore the previous stream listener."""
    _stream_listener.reset(token)


def _call_claude(
    system_prompt: str,
    messages: list[dict[str, Any]],
    model_id: str,
    on_chunk: Callable[[str, str], None] | None = None,
) -> tuple[str, int, int]:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not configured. Add a rotated key to the local .env file."
        )

    payload: dict[str, Any] = {
        "model": model_id,
        "max_tokens": 2048,
        "system": system_prompt,
        "messages": messages,
    }
    if on_chunk is not None:
        payload["stream"] = True

    body = json.dumps(payload).encode("utf-8")
    request = Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            if on_chunk is None:
                result = json.loads(response.read().decode("utf-8"))
            else:
                text_parts: list[str] = []
                tokens_in = 0
                tokens_out = 0
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        event = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    etype = event.get("type")
                    if etype == "message_start":
                        usage = event.get("message", {}).get("usage", {})
                        tokens_in = int(usage.get("input_tokens", tokens_in))
                    elif etype == "content_block_delta":
                        delta = event.get("delta", {})
                        dtype = delta.get("type")
                        if dtype == "thinking_delta":
                            chunk = delta.get("thinking", "")
                            if chunk:
                                on_chunk("thinking", chunk)
                        elif dtype == "text_delta":
                            chunk = delta.get("text", "")
                            if chunk:
                                text_parts.append(chunk)
                                on_chunk("text", chunk)
                    elif etype == "message_delta":
                        usage = event.get("usage", {})
                        tokens_out = int(usage.get("output_tokens", tokens_out))
                    elif etype == "error":
                        err = event.get("error", {})
                        raise RuntimeError(
                            f"Claude API stream error: {err.get('message', event)}"
                        )
                text = "".join(text_parts)
                if not text:
                    raise RuntimeError("Claude API returned no text content")
                return text, tokens_in, tokens_out
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Claude API request failed ({exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Claude API connection failed: {exc.reason}") from exc

    text = "\n".join(
        block["text"]
        for block in result.get("content", [])
        if block.get("type") == "text"
    )
    if not text:
        raise RuntimeError("Claude API returned no text content")
    usage = result.get("usage", {})
    return text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))


def _decode_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    payload = json.loads(cleaned)
    if not isinstance(payload, dict):
        raise TypeError("Agent response must be a JSON object")
    return payload


def run_agent(
    system: AgentSystem,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tool_fns: dict[str, Callable[..., Any]],
    response_model: type[T],
    simulated_fn: Callable[[dict[str, Callable[..., Any]]], dict[str, Any]] | None = None,
    max_turns: int | None = None,
) -> AgentRunResult:
    """Run an agent locally for tests or through Claude for CLI assessments."""
    model_id = cfg.model_for(system.name)
    recorded_tool_calls: list[dict[str, Any]] = []
    response_schema = json.dumps(response_model.model_json_schema())
    response_instructions = (
        "\n\nResponse format requirements: Return exactly one complete, valid JSON object "
        "matching this JSON Schema. Do not use markdown fences or surrounding prose. "
        "Escape quotes and newlines inside strings. Keep free-text fields concise. "
        f"Schema: {response_schema}"
    )

    def wrapped_tool(name: str, **kwargs: Any) -> Any:
        recorded_tool_calls.append({"tool": name, "input": kwargs})
        return tool_fns[name](**kwargs)

    def wrap_tool(name: str) -> Callable[..., Any]:
        def call(**kwargs: Any) -> Any:
            return wrapped_tool(name, **kwargs)

        return call

    wrapped_map = {name: wrap_tool(name) for name in tool_fns}
    if simulated_fn is not None:
        payload = simulated_fn(wrapped_map)
        obj = validate_response(payload, response_model)
        return AgentRunResult(
            decision=obj,
            model_id=f"{model_id} (local-sim)",
            prompt_version=system.prompt_version,
            tool_calls=recorded_tool_calls,
            tokens_in=0,
            tokens_out=0,
        )

    if tools or tool_fns:
        raise ValueError("Claude tool calls are not configured for this agent")

    max_calls = min(max_turns or cfg.max_turns_per_agent, 2)
    if max_calls < 1:
        raise BudgetExceeded("Agent call budget must be at least one")
    conversation = list(messages)
    tokens_in = 0
    tokens_out = 0
    last_error: Exception | None = None
    listener = _stream_listener.get()
    on_chunk = (
        (lambda kind, chunk: listener(system.name, model_id, kind, chunk))
        if listener is not None
        else None
    )
    for attempt in range(max_calls):
        if listener is not None:
            listener(system.name, model_id, "start", "")
        if on_chunk is not None:
            text, input_count, output_count = _call_claude(
                system.prompt + response_instructions,
                conversation,
                model_id,
                on_chunk=on_chunk,
            )
        else:
            text, input_count, output_count = _call_claude(
                system.prompt + response_instructions,
                conversation,
                model_id,
            )
        if listener is not None:
            listener(system.name, model_id, "done", "")
        tokens_in += input_count
        tokens_out += output_count
        try:
            obj = validate_response(_decode_json(text), response_model)
            break
        except (json.JSONDecodeError, ValueError, TypeError, ValidationError, NumericLeak) as exc:
            last_error = exc
            if attempt + 1 == max_calls:
                raise ValueError(f"Invalid response from {system.name} agent: {exc}") from exc
            retry_message = (
                "The previous response was not valid for the required schema "
                f"({exc}). Generate a fresh, complete response. Do not repeat or "
                "repair the previous text; follow the JSON response requirements "
                "in the system instructions."
            )
            conversation = [*messages, {"role": "user", "content": retry_message}]
    else:
        raise ValueError(f"Invalid response from {system.name} agent: {last_error}")

    return AgentRunResult(
        decision=obj,
        model_id=model_id,
        prompt_version=system.prompt_version,
        tool_calls=recorded_tool_calls,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
    )
