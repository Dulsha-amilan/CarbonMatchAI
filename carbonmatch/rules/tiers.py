"""Data quality tiering rules (Table 12)."""

from __future__ import annotations

from typing import Literal


def assign_tier_from_epd(tier_type: Literal["product_specific", "industry_average"]) -> Literal[1, 2]:
    return 1 if tier_type == "product_specific" else 2
