"""Quantity extraction and SI normalisation (Section 6.4, Tables 19-20)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from .parse import ParsedModel, StepEntity


class Quantity(BaseModel):
    value: float
    unit: str  # SI explicit: m3, m2, m, kg, each
    source: Literal["base_qto", "other_qto", "geometry"]
    net_or_gross: Literal["net", "gross", "unknown"]


UNIT_MAP = {
    "NetVolume": ("volume", "m3", "net"),
    "GrossVolume": ("volume", "m3", "gross"),
    "NetArea": ("area", "m2", "net"),
    "GrossArea": ("area", "m2", "gross"),
    "Area": ("area", "m2", "unknown"),
    "Length": ("length", "m", "unknown"),
    "Count": ("count", "each", "unknown"),
}


def _extract_qto_quantities(model: ParsedModel, qto_entity: StepEntity) -> dict[str, Quantity]:
    """Extract quantities from an IfcElementQuantity entity."""
    out: dict[str, Quantity] = {}
    qto_name = str(qto_entity.args[2] or "") if len(qto_entity.args) > 2 else ""
    source: Literal["base_qto", "other_qto"] = (
        "base_qto" if "BaseQuantities" in qto_name else "other_qto"
    )
    qty_refs = qto_entity.args[5] if len(qto_entity.args) > 5 and isinstance(qto_entity.args[5], list) else []
    for ref in qty_refs:
        qent = model.get(ref)
        if not qent or not qent.args:
            continue
        qname = str(qent.args[0] or "")
        # Standard IFC quantity value is at index 3
        val = qent.args[3] if len(qent.args) > 3 else None
        if not isinstance(val, (int, float)):
            continue
        if qname in UNIT_MAP:
            kind, unit, net_gross = UNIT_MAP[qname]
            # Prefer net over gross if already present
            if kind in out and out[kind].net_or_gross == "net" and net_gross != "net":
                continue
            out[kind] = Quantity(
                value=float(val),
                unit=unit,
                source=source,
                net_or_gross=net_gross,  # type: ignore[arg-type]
            )
    return out


def extract_quantities(model: ParsedModel, element: StepEntity) -> dict[str, Quantity]:
    """Resolve quantities for an element following Table 19 preference order."""
    quantities: dict[str, Quantity] = {}
    eid_ref = f"#{element.eid}"

    for rel in model.by_type("IfcRelDefinesByProperties"):
        related = rel.args[4] if len(rel.args) > 4 and isinstance(rel.args[4], list) else []
        if eid_ref not in related:
            continue
        prop_def = model.get(rel.args[5] if len(rel.args) > 5 else None)
        if prop_def and prop_def.ifc_type == "IFCELEMENTQUANTITY":
            extracted = _extract_qto_quantities(model, prop_def)
            for k, v in extracted.items():
                if k not in quantities or (v.source == "base_qto" and quantities[k].source != "base_qto"):
                    quantities[k] = v

    # Fallback: IfcWindow / IfcDoor count = 1.0 if not explicitly in Qto
    if element.ifc_type in ("IFCWINDOW", "IFCDOOR") and "count" not in quantities:
        quantities["count"] = Quantity(
            value=1.0,
            unit="each",
            source="geometry",
            net_or_gross="unknown",
        )

    return quantities
