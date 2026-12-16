"""Shared normalization helpers for external EPD data sources."""

from __future__ import annotations

import re
from typing import Literal

_UNIT_MAP: dict[str, str] = {
    "m3": "m3",
    "m³": "m3",
    "m^3": "m3",
    "cubic metre": "m3",
    "cubic meter": "m3",
    "cubic metres": "m3",
    "cubic meters": "m3",
    "m2": "m2",
    "m²": "m2",
    "m^2": "m2",
    "square metre": "m2",
    "square meter": "m2",
    "m": "m",
    "metre": "m",
    "meter": "m",
    "linear metre": "m",
    "linear meter": "m",
    "kg": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "t": "t",
    "tonne": "t",
    "tonnes": "t",
    "metric ton": "t",
    "metric tonne": "t",
    "each": "each",
    "piece": "each",
    "pieces": "each",
    "pcs": "each",
    "item": "each",
    "unit": "each",
}

_MODULE_ORDER = [
    "A1", "A2", "A3", "A4", "A5",
    "B1", "B2", "B3", "B4", "B5", "B6", "B7",
    "C1", "C2", "C3", "C4",
    "D",
]


def expand_modules(modules: list[str]) -> list[str]:
    """Expand module ranges such as 'A1-A3' into individual codes ['A1', 'A2', 'A3']."""
    expanded: set[str] = set()
    for raw in modules:
        token = raw.strip().upper().replace("–", "-").replace("—", "-")
        if not token:
            continue
        m = re.fullmatch(r"([A-D])(\d)-([A-D])(\d)", token)
        if m and m.group(1) == m.group(3):
            stage = m.group(1)
            start, end = int(m.group(2)), int(m.group(4))
            if start <= end:
                for i in range(start, end + 1):
                    expanded.add(f"{stage}{i}")
                continue
        expanded.add(token)

    ordered = [mod for mod in _MODULE_ORDER if mod in expanded]
    extras = sorted(expanded - set(_MODULE_ORDER))
    return ordered + extras


def normalize_valid_until(raw: str | int | None, fallback: str = "2099-12-31") -> str:
    """Normalize a date or 4-digit year into ISO YYYY-MM-DD format."""
    if raw is None:
        return fallback
    text = str(raw).strip()
    if not text:
        return fallback
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    m_year = re.fullmatch(r"(\d{4})", text)
    if m_year:
        return f"{m_year.group(1)}-12-31"
    m_iso = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if m_iso:
        return m_iso.group(1)
    # DD/MM/YYYY or DD.MM.YYYY
    m_dmy = re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", text)
    if m_dmy:
        day, month, year = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        return f"{year:04d}-{month:02d}-{day:02d}"
    return fallback


def normalize_unit(raw: str | None) -> str:
    """Map unit text variants into canonical CarbonMatchAI units."""
    if not raw:
        return "m3"
    cleaned = re.sub(r"\s+", " ", raw.strip().lower())
    # Strip leading quantities like "1 m3" or "per m³"
    cleaned = re.sub(r"^(?:per|1(?:\.0+)?)\s+", "", cleaned)
    if cleaned in _UNIT_MAP:
        return _UNIT_MAP[cleaned]
    for key, val in _UNIT_MAP.items():
        if re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", cleaned):
            return val
    return cleaned


def tier_from_subtype(subtype: str | None) -> Literal["product_specific", "industry_average"]:
    """Map ÖKOBAUDAT/EPD subtype strings into CarbonMatchAI tier_type."""
    low = (subtype or "").strip().lower()
    if "generic" in low or "average" in low or "industry" in low or "sector" in low:
        return "industry_average"
    return "product_specific"


def classify_material(name: str, category: str = "") -> str:
    """Deterministically assign a snake_case material_class from name/category text."""
    text = f"{name} {category}".lower()

    if "concrete" in text or "beton" in text or "futurecrete" in text:
        m_mpa = re.search(r"\b(\d{2})\s*mpa\b", text)
        if m_mpa:
            return f"concrete_{m_mpa.group(1)}mpa"
        m_c = re.search(r"\bc\s*(\d{2})\s*/\s*(\d{2})\b", text)
        if m_c:
            return f"concrete_c{m_c.group(1)}_{m_c.group(2)}"
        return "concrete"
    if "steel" in text or "stahl" in text:
        return "structural_steel"
    if "brick" in text or "ziegel" in text:
        return "clay_brick"
    if "plasterboard" in text or "gipskarton" in text or "gyprock" in text:
        return "plasterboard"
    if "insulation" in text or "dämm" in text or "glasswool" in text:
        return "glasswool_insulation"
    if "timber" in text or "holz" in text or "wood" in text:
        return "timber"
    if "aluminium" in text or "aluminum" in text:
        return "aluminium"
    if "glass" in text or "glas" in text:
        return "glass"
    return "construction_material"
