"""PCR compatibility rules (EN 15804+A2 / construction products)."""

from __future__ import annotations

COMPATIBLE_PCR_KEYWORDS = ("en 15804", "construction products", "pcr 2019:14")


def check_pcr(pcr_name: str) -> tuple[bool, str]:
    low = pcr_name.lower()
    if any(k in low for k in COMPATIBLE_PCR_KEYWORDS):
        return True, "Compatible construction PCR"
    return False, f"Incompatible PCR: '{pcr_name}' (requires EN 15804 construction PCR)"
