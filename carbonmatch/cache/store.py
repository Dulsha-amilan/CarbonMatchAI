"""Content-hashed cache excluding global_id so identical elements share one decision (Section 9.8)."""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from carbonmatch.ifc.evidence import ElementRecord


def round_quantities(quantities: dict) -> tuple:
    return tuple(sorted((k, round(v.value, 4), v.unit) for k, v in quantities.items()))


def cache_key(record: ElementRecord, agent_name: str, prompt_version: str, model_id: str) -> str:
    signature = (
        record.ifc_class,
        record.predefined_type,
        record.declared_material,
        record.material_basis,
        round_quantities(record.quantities),
        record.evidence.stable_part(),
    )
    return sha256(repr((agent_name, signature, prompt_version, model_id)).encode()).hexdigest()


class DecisionCache:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> Any | None:
        if key in self._store:
            self.hits += 1
            return self._store[key]
        self.misses += 1
        return None

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value
