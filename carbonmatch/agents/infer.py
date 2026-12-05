"""Presentation placeholder for the Factor Estimation Agent."""

from __future__ import annotations

from carbonmatch.epd.index import EPDIndex
from .loop import AgentRunResult


def infer_factor(
    material_class: str,
    element_quantities: dict,
    epd_index: EPDIndex,
) -> AgentRunResult | None:
    """Placeholder: no analogue factor estimation is performed."""
    return None
