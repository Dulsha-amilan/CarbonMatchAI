"""Deterministic LCA calculation engine (Section 9.1)."""

from .gwp import compute_element_gwp
from .intervals import derive_estimated_factor

__all__ = ["compute_element_gwp", "derive_estimated_factor"]
