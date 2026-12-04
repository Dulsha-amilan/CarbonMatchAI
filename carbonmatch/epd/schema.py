"""Pydantic schemas for EPD records and NABERS fallback factors."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class EPDRecord(BaseModel):
    epd_id: str
    name: str
    material_class: str
    tier_type: Literal["product_specific", "industry_average"]
    pcr: str
    declared_unit: str  # m3, m2, t, kg, m, each
    density_kg_m3: float | None = None
    thickness_m: float | None = None
    modules: list[str]
    gwp_total: float
    gwp_fossil: float | None = None
    gwp_biogenic: float | None = None
    gwp_luluc: float | None = None
    valid_until: str  # ISO date YYYY-MM-DD
    country: str = "AU"
    source: str = "EPD Australasia"


class NABERSFactor(BaseModel):
    material_class: str
    value: float
    unit: str
    density_kg_m3: float | None = None
    thickness_m: float | None = None
    source: str = "NABERS Embodied Carbon v2025 Default"
