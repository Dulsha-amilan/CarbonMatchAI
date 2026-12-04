"""Deterministic GWP calculation (Section 5.7, 9.1).

Agents never compute carbon numbers; only this module does.
"""

from __future__ import annotations


def compute_element_gwp(converted_quantity: float, factor_per_unit: float) -> float:
    """Compute kgCO2e = quantity * factor."""
    return round(converted_quantity * factor_per_unit, 3)
