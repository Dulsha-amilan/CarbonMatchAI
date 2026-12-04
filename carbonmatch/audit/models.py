"""Audit record schema (Table 31)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class AuditRecord(BaseModel):
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    )
    assessment_id: str
    model_hash: str
    global_id: str
    portion_index: int
    agent: str
    model_id: str
    prompt_version: str
    tool_calls: list[dict[str, Any]] = []
    decision: dict[str, Any] = {}
    evidence_ref: str
    tier: int | None = None  # 1, 2, 3, 4, or None for Unresolved
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    cache_hit: bool = False
