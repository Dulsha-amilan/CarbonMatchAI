"""Deterministic admissibility and tiering rules (Section 9.1, 9.5)."""

from .modules import check_modules
from .pcr import check_pcr
from .tiers import assign_tier_from_epd
from .units import convert_quantity_to_declared_unit
from .validity import check_validity

__all__ = [
    "assign_tier_from_epd",
    "check_admissibility",
    "check_modules",
    "check_pcr",
    "check_validity",
    "convert_quantity_to_declared_unit",
]


def check_admissibility(
    epd,
    element_quantities: dict,
    modules_required: list[str] | tuple[str, ...] = ("A1", "A2", "A3"),
    reference_date: str | None = None,
) -> dict:
    """Deterministic admissibility gate (Section 5.7 & 9.5).

    Returns which checks passed and why any failed.
    """
    pcr_ok, pcr_reason = check_pcr(epd.pcr)
    unit_ok, unit_reason, conversion_note = convert_quantity_to_declared_unit(
        element_quantities, epd.declared_unit, epd.density_kg_m3, epd.thickness_m
    )
    mod_ok, mod_reason = check_modules(epd.modules, modules_required)
    val_ok, val_reason = check_validity(epd.valid_until, reference_date)

    checks_passed = []
    reasons = {}
    for name, ok, reason in [
        ("pcr", pcr_ok, pcr_reason),
        ("unit", unit_ok, unit_reason),
        ("modules", mod_ok, mod_reason),
        ("validity", val_ok, val_reason),
    ]:
        if ok:
            checks_passed.append(name)
        else:
            reasons[name] = reason

    return {
        "epd_id": epd.epd_id,
        "admissible": len(reasons) == 0,
        "checks_passed": checks_passed,
        "failures": reasons,
        "conversion_note": conversion_note,
    }
