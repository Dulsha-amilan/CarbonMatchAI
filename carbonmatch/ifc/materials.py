"""Material resolution including layer apportionment (Section 6.5, Table 21)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from carbonmatch.config import cfg
from .parse import ParsedModel, StepEntity
from .quantities import Quantity


@dataclass
class ResolvedPortion:
    portion_index: int
    declared_material: str | None
    material_basis: Literal[
        "single", "layer_set", "profile_set", "constituent_set", "list", "none"
    ]
    quantities: dict[str, Quantity]
    warnings: list[str]


def _normalize_material_name(name: str | None) -> tuple[str | None, bool]:
    """Treat generic material names ('Default', 'Finish', etc.) as None (Section 6.8)."""
    if not name:
        return None, False
    cleaned = name.strip()
    if cleaned.lower() in cfg.generic_material_names:
        return None, True
    return cleaned, False


def _scale_quantities(
    quantities: dict[str, Quantity], fraction: float, layer_thickness: float | None = None
) -> dict[str, Quantity]:
    scaled: dict[str, Quantity] = {}
    for k, q in quantities.items():
        if k == "volume":
            scaled[k] = Quantity(
                value=round(q.value * fraction, 6),
                unit=q.unit,
                source=q.source,
                net_or_gross=q.net_or_gross,
            )
        else:
            scaled[k] = q
    # If volume wasn't present but area + layer_thickness are known, derive volume
    if "volume" not in scaled and "area" in scaled and layer_thickness is not None:
        scaled["volume"] = Quantity(
            value=round(scaled["area"].value * layer_thickness, 6),
            unit="m3",
            source="geometry",
            net_or_gross=scaled["area"].net_or_gross,
        )
    return scaled


def resolve_materials(
    model: ParsedModel, element: StepEntity, quantities: dict[str, Quantity]
) -> list[ResolvedPortion]:
    """Resolve IfcRelAssociatesMaterial into one or more material portions."""
    eid_ref = f"#{element.eid}"
    mat_obj: StepEntity | None = None

    for rel in model.by_type("IfcRelAssociatesMaterial"):
        related = rel.args[4] if len(rel.args) > 4 and isinstance(rel.args[4], list) else []
        if eid_ref in related:
            mat_obj = model.get(rel.args[5] if len(rel.args) > 5 else None)
            break

    if mat_obj is None:
        return [
            ResolvedPortion(
                portion_index=0,
                declared_material=None,
                material_basis="none",
                quantities=quantities,
                warnings=[],
            )
        ]

    # Single IfcMaterial
    if mat_obj.ifc_type == "IFCMATERIAL":
        raw_name = str(mat_obj.args[0]) if mat_obj.args else None
        mat_name, was_generic = _normalize_material_name(raw_name)
        warns = [f"Generic material name '{raw_name}' treated as missing"] if was_generic else []
        return [
            ResolvedPortion(
                portion_index=0,
                declared_material=mat_name,
                material_basis="single" if mat_name else "none",
                quantities=quantities,
                warnings=warns,
            )
        ]

    # IfcMaterialLayerSetUsage -> unwrap to IfcMaterialLayerSet
    if mat_obj.ifc_type == "IFCMATERIALLAYERSETUSAGE":
        mat_obj = model.get(mat_obj.args[0] if mat_obj.args else None)

    if mat_obj and mat_obj.ifc_type == "IFCMATERIALLAYERSET":
        layer_refs = mat_obj.args[0] if mat_obj.args and isinstance(mat_obj.args[0], list) else []
        layers: list[tuple[str | None, float]] = []
        for lref in layer_refs:
            lent = model.get(lref)
            if not lent:
                continue
            mat_ent = model.get(lent.args[0] if lent.args else None)
            mat_name_raw = str(mat_ent.args[0]) if mat_ent and mat_ent.args else None
            thickness = float(lent.args[1]) if len(lent.args) > 1 and isinstance(lent.args[1], (int, float)) else 0.0
            layers.append((mat_name_raw, thickness))

        total_thickness = sum(t for _, t in layers)
        if total_thickness <= 0:
            return [
                ResolvedPortion(
                    portion_index=i,
                    declared_material=_normalize_material_name(name)[0],
                    material_basis="layer_set",
                    quantities={},
                    warnings=["Layer set with zero or missing thicknesses; apportionment impossible"],
                )
                for i, (name, _) in enumerate(layers)
            ]

        portions: list[ResolvedPortion] = []
        for idx, (raw_name, thick) in enumerate(layers):
            norm_name, was_generic = _normalize_material_name(raw_name)
            frac = thick / total_thickness
            warns = [f"Generic layer material '{raw_name}'"] if was_generic else []
            portions.append(
                ResolvedPortion(
                    portion_index=idx,
                    declared_material=norm_name,
                    material_basis="layer_set",
                    quantities=_scale_quantities(quantities, frac, thick),
                    warnings=warns,
                )
            )
        return portions

    # Fallback for unhandled association types
    return [
        ResolvedPortion(
            portion_index=0,
            declared_material=None,
            material_basis="none",
            quantities=quantities,
            warnings=[f"Unsupported material association type: {mat_obj.ifc_type}"],
        )
    ]
