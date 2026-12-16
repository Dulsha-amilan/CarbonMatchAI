"""Content-hashed cache excluding global_id so identical elements share one decision (Section 9.8)."""

from __future__ import annotations

import json
import sqlite3
from hashlib import sha256
from pathlib import Path
from typing import Any

from carbonmatch.ifc.evidence import ElementRecord


def round_quantities(quantities: dict) -> tuple:
    return tuple(sorted((k, round(v.value, 4), v.unit) for k, v in quantities.items()))


def cache_key(
    record: ElementRecord,
    agent_name: str,
    prompt_version: str,
    model_id: str,
    context: str = "",
) -> str:
    signature = (
        record.ifc_class,
        record.predefined_type,
        record.declared_material,
        record.material_basis,
        round_quantities(record.quantities),
        record.evidence.stable_part(),
    )
    return sha256(
        repr((agent_name, signature, prompt_version, model_id, context)).encode()
    ).hexdigest()


class DecisionCache:
    def __init__(self, db_path: Path | None = None) -> None:
        self._store: dict[str, Any] = {}
        self.db_path = db_path
        self.hits = 0
        self.misses = 0
        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS decision_cache (
                        cache_key TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )

    def get(self, key: str) -> Any | None:
        if key in self._store:
            self.hits += 1
            return self._store[key]
        if self.db_path is not None:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute(
                    "SELECT payload_json FROM decision_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
            if row is not None:
                value = json.loads(row[0])
                self._store[key] = value
                self.hits += 1
                return value
        self.misses += 1
        return None

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value
        if self.db_path is not None:
            payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO decision_cache (cache_key, payload_json, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, payload),
                )
