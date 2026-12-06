"""Evidence bundle assembly and full IFC import orchestrator (Section 6.6-6.8)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from .intake import IntakeResult, validate_ifc_file
from .materials import resolve_materials
from .parse import CANONICAL_CLASS_NAMES, ParsedModel, StepEntity
from .quantities import Quantity, extract_quantities


class EvidenceBundle(BaseModel):
    ifc_class: str
    predefined_type: str | None = None
    name: str | None = None
    object_type: str | None = None
    type_name: str | None = None
    classification_refs: list[str] = []
    property_hints: dict[str, str] = {}
    dimensions_summary: str | None = None
    container: str | None = None

    def stable_part(self) -> tuple:
        return (
            self.ifc_class,
            self.predefined_type,
            self.name,
            self.object_type,
            self.type_name,
            tuple(self.classification_refs),
            self.container,
        )


class ElementRecord(BaseModel):
    model_hash: str
    global_id: str
    ifc_class: str
    predefined_type: str | None
    portion_index: int
    declared_material: str | None
    material_basis: Literal[
        "single", "layer_set", "profile_set", "constituent_set", "list", "none"
    ]
    quantities: dict[str, Quantity]
    evidence: EvidenceBundle
    container: str | None
    warnings: list[str] = []
    always_flag: bool = False


class ImportReport(BaseModel):
    intake: dict
    total_elements: int
    total_portions: int
    excluded_counts: dict[str, int]
    failure_modes: dict[str, int]
    records: list[ElementRecord]


def _find_spatial_container(model: ParsedModel, element: StepEntity) -> str | None:
    eid_ref = f"#{element.eid}"
    for rel in model.by_type("IfcRelContainedInSpatialStructure"):
        related = rel.args[4] if len(rel.args) > 4 and isinstance(rel.args[4], list) else []
        if eid_ref in related:
            container = model.get(rel.args[5] if len(rel.args) > 5 else None)
            if container and len(container.args) > 2:
                return str(container.args[2])
    return None


def _build_evidence(
    model: ParsedModel, element: StepEntity, quantities: dict[str, Quantity], container: str | None
) -> EvidenceBundle:
    ifc_class = CANONICAL_CLASS_NAMES.get(element.ifc_type, element.ifc_type)
    name = str(element.args[2]) if len(element.args) > 2 and element.args[2] else None
    object_type = str(element.args[4]) if len(element.args) > 4 and element.args[4] else None
    predefined = str(element.args[-1]) if element.args and isinstance(element.args[-1], str) else None

    dims = ", ".join(f"{k}={v.value:.3g} {v.unit}" for k, v in quantities.items())
    return EvidenceBundle(
        ifc_class=ifc_class,
        predefined_type=predefined,
        name=name,
        object_type=object_type,
        dimensions_summary=dims or None,
        container=container,
    )


def import_ifc(path: Path) -> ImportReport:
    """Validate, parse, quantify, resolve materials, and emit ElementRecords."""
    intake: IntakeResult = validate_ifc_file(path)
    if not intake.accepted:
        raise ValueError(intake.rejection_reason or "IFC validation failed")

    model = ParsedModel(path)
    elements = model.get_in_scope_elements()
    excluded = model.get_excluded_counts()

    records: list[ElementRecord] = []
    failure_modes: dict[str, int] = {
        "missing_material": 0,
        "generic_material": 0,
        "no_quantities": 0,
        "proxy_element": 0,
        "layer_zero_thickness": 0,
    }

    for el in elements:
        global_id = str(el.args[0]) if el.args else f"EID-{el.eid}"
        ifc_class = CANONICAL_CLASS_NAMES.get(el.ifc_type, el.ifc_type)
        container = _find_spatial_container(model, el)
        quantities = extract_quantities(model, el)
        evidence = _build_evidence(model, el, quantities, container)
        portions = resolve_materials(model, el, quantities)

        is_proxy = el.ifc_type == "IFCBUILDINGELEMENTPROXY"
        if is_proxy:
            failure_modes["proxy_element"] += 1
        if not quantities:
            failure_modes["no_quantities"] += 1

        for p in portions:
            if p.declared_material is None:
                if any("Generic" in w for w in p.warnings):
                    failure_modes["generic_material"] += 1
                else:
                    failure_modes["missing_material"] += 1
            if any("zero or missing thicknesses" in w for w in p.warnings):
                failure_modes["layer_zero_thickness"] += 1

            warns = list(intake.warnings) + list(p.warnings)
            if is_proxy:
                warns.append("IfcBuildingElementProxy: always flagged for technical review (Section 6.3)")

            records.append(
                ElementRecord(
                    model_hash=intake.model_hash,
                    global_id=global_id,
                    ifc_class=ifc_class,
                    predefined_type=evidence.predefined_type,
                    portion_index=p.portion_index,
                    declared_material=p.declared_material,
                    material_basis=p.material_basis,
                    quantities=p.quantities,
                    evidence=evidence,
                    container=container,
                    warnings=warns,
                    always_flag=is_proxy,
                )
            )

    return ImportReport(
        intake={
            "file_name": intake.file_name,
            "file_size_bytes": intake.file_size_bytes,
            "model_hash": intake.model_hash,
            "schema": intake.schema,
            "warnings": intake.warnings,
            "steps": [s.__dict__ for s in intake.steps],
        },
        total_elements=len(elements),
        total_portions=len(records),
        excluded_counts=excluded,
        failure_modes=failure_modes,
        records=records,
    )
