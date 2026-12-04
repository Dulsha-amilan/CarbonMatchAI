"""Append-only audit log with SQLite persistence (Section 9.7)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .models import AuditRecord

# USD per 1M tokens (Table 28)
MODEL_PRICING = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}


def estimate_cost_usd(model_id: str, tokens_in: int, tokens_out: int) -> float:
    in_rate, out_rate = MODEL_PRICING.get(model_id, (0.10, 0.50))
    return round((tokens_in * in_rate + tokens_out * out_rate) / 1_000_000, 6)


class AuditLog:
    def __init__(self, db_path: Path | None = None) -> None:
        self.records: list[AuditRecord] = []
        self.db_path = db_path
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT,
                        assessment_id TEXT,
                        model_hash TEXT,
                        global_id TEXT,
                        portion_index INTEGER,
                        agent TEXT,
                        model_id TEXT,
                        prompt_version TEXT,
                        tool_calls_json TEXT,
                        decision_json TEXT,
                        evidence_ref TEXT,
                        tier INTEGER,
                        tokens_in INTEGER,
                        tokens_out INTEGER,
                        cost_usd REAL,
                        cache_hit INTEGER
                    )
                    """
                )

    def append(self, record: AuditRecord) -> None:
        self.records.append(record)
        if self.db_path is not None:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO audit_log (
                        timestamp, assessment_id, model_hash, global_id, portion_index,
                        agent, model_id, prompt_version, tool_calls_json, decision_json,
                        evidence_ref, tier, tokens_in, tokens_out, cost_usd, cache_hit
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.timestamp,
                        record.assessment_id,
                        record.model_hash,
                        record.global_id,
                        record.portion_index,
                        record.agent,
                        record.model_id,
                        record.prompt_version,
                        json.dumps(record.tool_calls),
                        json.dumps(record.decision),
                        record.evidence_ref,
                        record.tier,
                        record.tokens_in,
                        record.tokens_out,
                        record.cost_usd,
                        int(record.cache_hit),
                    ),
                )

    def total_tokens(self) -> tuple[int, int]:
        return (
            sum(r.tokens_in for r in self.records),
            sum(r.tokens_out for r in self.records),
        )

    def total_cost_usd(self) -> float:
        return round(sum(r.cost_usd for r in self.records), 6)
