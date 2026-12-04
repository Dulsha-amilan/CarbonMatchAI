"""EPD validity / expiry date checking (TC05)."""

from __future__ import annotations

from datetime import date


def check_validity(valid_until: str, reference_date: str | None = None) -> tuple[bool, str]:
    ref = date.fromisoformat(reference_date) if reference_date else date(2026, 12, 4)
    exp = date.fromisoformat(valid_until)
    if exp < ref:
        return False, f"Expired declaration: valid_until {valid_until} is before {ref.isoformat()}"
    return True, f"Valid until {valid_until}"
