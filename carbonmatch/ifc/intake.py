"""IFC intake and 8-step validation ladder (Section 6.1, Table 16)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from carbonmatch.config import cfg

ALLOWED_EXTENSIONS = {".ifc", ".ifczip", ".ifcxml"}
SUPPORTED_SCHEMAS = {"IFC2X3", "IFC4", "IFC4X3"}
IN_SCOPE_CLASSES = (
    "IFCWALL",
    "IFCWALLSTANDARDCASE",
    "IFCSLAB",
    "IFCCOLUMN",
    "IFCBEAM",
    "IFCROOF",
    "IFCCOVERING",
    "IFCPLATE",
    "IFCMEMBER",
    "IFCFOOTING",
    "IFCPILE",
    "IFCCURTAINWALL",
    "IFCWINDOW",
    "IFCDOOR",
    "IFCSTAIR",
    "IFCRAILING",
    "IFCBUILDINGELEMENTPROXY",
)


@dataclass
class ValidationStep:
    order: int
    check: str
    status: str  # "pass", "warn", "fail"
    detail: str


@dataclass
class IntakeResult:
    accepted: bool
    model_hash: str
    file_name: str
    file_size_bytes: int
    schema: str | None = None
    warnings: list[str] = field(default_factory=list)
    rejection_reason: str | None = None
    steps: list[ValidationStep] = field(default_factory=list)


def compute_file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_ifc_file(path: Path) -> IntakeResult:
    """Run the 8-step validation ladder from Table 16."""
    steps: list[ValidationStep] = []
    warnings: list[str] = []

    if not path.exists():
        return IntakeResult(
            accepted=False,
            model_hash="",
            file_name=path.name,
            file_size_bytes=0,
            rejection_reason=f"File not found: {path}",
        )

    size_bytes = path.stat().st_size
    model_hash = compute_file_hash(path)

    # 1. File extension
    ext = path.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        steps.append(ValidationStep(1, "File extension", "fail", f"Unsupported extension {ext}"))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            rejection_reason=f"Unsupported file extension '{ext}'. Accepted formats: .ifc, .ifczip, .ifcxml.",
            steps=steps,
        )
    steps.append(ValidationStep(1, "File extension", "pass", f"Accepted format: {ext}"))

    # 2. File size
    max_bytes = cfg.max_ifc_size_mb * 1024 * 1024
    if size_bytes == 0 or size_bytes > max_bytes:
        steps.append(ValidationStep(2, "File size", "fail", f"Size {size_bytes} bytes out of bounds"))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            rejection_reason=f"File size ({size_bytes} bytes) exceeds limit or is empty.",
            steps=steps,
        )
    steps.append(ValidationStep(2, "File size", "pass", f"{size_bytes:,} bytes within limit"))

    # Read text for header/schema checks
    text = path.read_text(encoding="utf-8", errors="replace")

    # 3. ISO-10303-21 header and FILE_SCHEMA
    if "ISO-10303-21;" not in text or "FILE_SCHEMA" not in text:
        steps.append(ValidationStep(3, "ISO-10303-21 header", "fail", "Missing STEP header or FILE_SCHEMA"))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            rejection_reason="Not a valid IFC file: ISO-10303-21 header or FILE_SCHEMA missing.",
            steps=steps,
        )
    steps.append(ValidationStep(3, "ISO-10303-21 header", "pass", "STEP header and FILE_SCHEMA readable"))

    # 4. Schema identifier
    m = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", text, re.IGNORECASE)
    schema = m.group(1).upper() if m else "UNKNOWN"
    if schema not in SUPPORTED_SCHEMAS:
        steps.append(ValidationStep(4, "Schema identifier", "fail", f"Detected schema: {schema}"))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            schema=schema,
            rejection_reason=f"Unsupported IFC schema '{schema}'. Supported: IFC2X3, IFC4, IFC4X3.",
            steps=steps,
        )
    steps.append(ValidationStep(4, "Schema identifier", "pass", f"Supported schema: {schema}"))

    # 5. Parser check (IfcOpenShell if available, else STEP DATA section check)
    parser_detail = "STEP DATA section fallback"
    try:
        import ifcopenshell

        ifcopenshell.open(str(path))
        parser_detail = f"IfcOpenShell {getattr(ifcopenshell, 'version', 'unknown')} parsed successfully"
    except ImportError:
        if "DATA;" not in text or "ENDSEC;" not in text:
            steps.append(ValidationStep(5, "IFC parser check", "fail", "Missing DATA section"))
            return IntakeResult(
                accepted=False,
                model_hash=model_hash,
                file_name=path.name,
                file_size_bytes=size_bytes,
                schema=schema,
                rejection_reason="IFC parser failed: missing DATA section.",
                steps=steps,
            )
    except Exception as exc:
        steps.append(ValidationStep(5, "IFC parser check", "fail", str(exc)))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            schema=schema,
            rejection_reason=f"IfcOpenShell rejected the model: {exc}",
            steps=steps,
        )
    steps.append(ValidationStep(5, "IFC parser check", "pass", parser_detail))

    upper_text = text.upper()

    # 6. IfcProject and IfcUnitAssignment
    has_project = "=IFCPROJECT(" in upper_text or "= IFCPROJECT(" in upper_text
    has_units = "=IFCUNITASSIGNMENT(" in upper_text or "= IFCUNITASSIGNMENT(" in upper_text
    if has_project and has_units:
        steps.append(ValidationStep(6, "Project & Units", "pass", "IfcProject and IfcUnitAssignment present"))
    else:
        msg = "Missing IfcProject or IfcUnitAssignment; assumed SI units, flagged on results."
        warnings.append(msg)
        steps.append(ValidationStep(6, "Project & Units", "warn", msg))

    # 7. Spatial structure
    has_spatial = any(
        tok in upper_text for tok in ("IFCSITE(", "IFCBUILDING(", "IFCBUILDINGSTOREY(")
    )
    if has_spatial:
        steps.append(ValidationStep(7, "Spatial structure", "pass", "Spatial hierarchy present"))
    else:
        msg = "No spatial structure (IfcSite/IfcBuilding/IfcBuildingStorey); storey breakdown unavailable."
        warnings.append(msg)
        steps.append(ValidationStep(7, "Spatial structure", "warn", msg))

    # 8. At least one in-scope element
    has_element = any(f"{cls}(" in upper_text for cls in IN_SCOPE_CLASSES)
    if not has_element:
        steps.append(ValidationStep(8, "In-scope elements", "fail", "No physical building elements found"))
        return IntakeResult(
            accepted=False,
            model_hash=model_hash,
            file_name=path.name,
            file_size_bytes=size_bytes,
            schema=schema,
            warnings=warnings,
            rejection_reason="Empty or non-building model: no in-scope physical elements found.",
            steps=steps,
        )
    steps.append(ValidationStep(8, "In-scope elements", "pass", "In-scope building elements present"))

    return IntakeResult(
        accepted=True,
        model_hash=model_hash,
        file_name=path.name,
        file_size_bytes=size_bytes,
        schema=schema,
        warnings=warnings,
        steps=steps,
    )
