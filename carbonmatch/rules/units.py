"""Deterministic unit conversion using Pint (Section 6.4, 8.1, TC03)."""

from __future__ import annotations

import pint

ureg = pint.UnitRegistry()

UNIT_ALIASES = {
    "m3": "meter ** 3",
    "m2": "meter ** 2",
    "m": "meter",
    "kg": "kilogram",
    "t": "metric_ton",
    "each": "dimensionless",
}


def convert_quantity_to_declared_unit(
    element_quantities: dict,
    declared_unit: str,
    density_kg_m3: float | None = None,
    thickness_m: float | None = None,
) -> tuple[bool, str, float | None]:
    """Check if element quantities can convert to the EPD's declared unit.

    Returns (ok, reason_or_note, converted_numeric_value).
    """
    # Direct match by dimension
    dim_to_unit = {
        "volume": "m3",
        "area": "m2",
        "length": "m",
        "mass": "kg",
        "count": "each",
    }

    # 1. Exact unit match
    for kind, q in element_quantities.items():
        if q.unit == declared_unit:
            return True, f"Direct {q.unit} match ({q.value:.4g} {q.unit})", float(q.value)

    # 2. Volume (m3) -> Mass (t or kg) using declared density (TC03)
    if declared_unit in ("t", "kg") and "volume" in element_quantities:
        if density_kg_m3 and density_kg_m3 > 0:
            vol_m3 = element_quantities["volume"].value
            mass_kg = (vol_m3 * ureg.meter**3) * (density_kg_m3 * ureg.kilogram / ureg.meter**3)
            if declared_unit == "t":
                val = mass_kg.to(ureg.metric_ton).magnitude
                return True, f"Converted {vol_m3:.4g} m3 to {val:.4g} t via density {density_kg_m3} kg/m3", float(val)
            else:
                val = mass_kg.to(ureg.kilogram).magnitude
                return True, f"Converted {vol_m3:.4g} m3 to {val:.4g} kg via density {density_kg_m3} kg/m3", float(val)
        return False, f"Cannot convert m3 to {declared_unit}: missing declared density", None

    # 3. Volume (m3) -> Area (m2) using declared thickness (e.g., 13mm plasterboard)
    if declared_unit == "m2" and "volume" in element_quantities and thickness_m and thickness_m > 0:
        vol_m3 = element_quantities["volume"].value
        area_m2 = vol_m3 / thickness_m
        return True, f"Converted {vol_m3:.4g} m3 to {area_m2:.4g} m2 via thickness {thickness_m} m", float(area_m2)

    # 4. Area (m2) -> Volume (m3) using declared thickness
    if declared_unit == "m3" and "area" in element_quantities and thickness_m and thickness_m > 0:
        area_m2 = element_quantities["area"].value
        vol_m3 = area_m2 * thickness_m
        return True, f"Converted {area_m2:.4g} m2 to {vol_m3:.4g} m3 via thickness {thickness_m} m", float(vol_m3)

    # 5. Pint compatible unit fallback
    for kind, q in element_quantities.items():
        src_u = UNIT_ALIASES.get(q.unit)
        dst_u = UNIT_ALIASES.get(declared_unit)
        if src_u and dst_u and q.unit != "each" and declared_unit != "each":
            try:
                converted = (q.value * ureg(src_u)).to(ureg(dst_u)).magnitude
                return True, f"Pint conversion {q.value:.4g} {q.unit} -> {converted:.4g} {declared_unit}", float(converted)
            except pint.DimensionalityError:
                pass

    avail = [f"{k}:{q.unit}" for k, q in element_quantities.items()]
    return False, f"Unit mismatch: element has {avail}, EPD declares '{declared_unit}'", None
