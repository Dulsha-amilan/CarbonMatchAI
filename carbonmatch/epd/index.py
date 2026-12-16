"""Deterministic candidate retrieval over the EPD corpus."""

from __future__ import annotations

from .schema import EPDRecord


class EPDIndex:
    """Token-overlap retrieval that prioritizes product-specific records."""

    def __init__(self, records: list[EPDRecord]) -> None:
        self.records = {r.epd_id: r for r in records}

    def get(self, epd_id: str) -> EPDRecord | None:
        return self.records.get(epd_id)

    def search(self, query: str, top_k: int = 5) -> list[EPDRecord]:
        q_tokens = set(query.lower().replace("_", " ").replace("-", " ").split())
        scored: list[tuple[int, EPDRecord]] = []
        for rec in self.records.values():
            haystack = f"{rec.epd_id} {rec.name} {rec.material_class}".lower().replace("_", " ")
            h_tokens = set(haystack.split())
            overlap = len(q_tokens & h_tokens)
            # Bonus for exact substring match on material_class
            if rec.material_class.replace("_", " ") in query.lower():
                overlap += 3
            if overlap > 0:
                scored.append((overlap, rec))
        scored.sort(
            key=lambda item: (
                0 if item[1].tier_type == "product_specific" else 1,
                -item[0],
            )
        )
        return [rec for _, rec in scored[:top_k]]
