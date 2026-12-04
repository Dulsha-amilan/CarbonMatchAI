"""Deterministic factor derivation and confidence intervals from analogue EPDs (Section 5.7, 9.3)."""

from __future__ import annotations

import statistics
from typing import Literal


def derive_estimated_factor(
    analogue_values: list[float],
    method: Literal["mass_weighted_mean", "median", "nearest_by_composition"],
    weights: list[float] | None = None,
) -> tuple[float, tuple[float, float], float]:
    """Derive point estimate, 95%-like interval, and confidence score from analogues.

    Returns (estimated_value, (low, high), confidence).
    """
    if not analogue_values:
        raise ValueError("At least one analogue value is required")

    if method == "median":
        est = float(statistics.median(analogue_values))
    elif method == "nearest_by_composition":
        est = float(analogue_values[0])
    else:  # mass_weighted_mean
        if weights and len(weights) == len(analogue_values) and sum(weights) > 0:
            est = sum(v * w for v, w in zip(analogue_values, weights)) / sum(weights)
        else:
            est = float(statistics.mean(analogue_values))

    if len(analogue_values) == 1:
        spread = est * 0.18
        conf = 0.72
    else:
        stdev = statistics.stdev(analogue_values)
        spread = max(stdev * 1.5, est * 0.08)
        cv = stdev / est if est > 0 else 1.0
        # Tighter agreement across analogues -> higher confidence
        conf = max(0.40, min(0.92, 0.90 - cv * 0.8))

    low = round(max(0.0, est - spread), 3)
    high = round(est + spread, 3)
    return round(est, 3), (low, high), round(conf, 3)
