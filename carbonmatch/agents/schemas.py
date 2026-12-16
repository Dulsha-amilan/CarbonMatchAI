"""Core Pydantic data contracts for agent decisions (Section 9.3).

Every agent response schema deliberately omits numeric impact values
to mechanically enforce the Determinism Boundary (Section 5.7, TC17).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class InterpretedElement(BaseModel):
    material_class: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_basis: str = Field(max_length=400)


class MatchDecision(BaseModel):
    epd_id: str
    checks_passed: list[Literal["pcr", "unit", "modules", "validity"]]
    rationale: str = Field(max_length=600)
    # Deliberately NO numeric impact field.


class NoAdmissibleEPD(BaseModel):
    reason: str = Field(max_length=400)
    rejected_candidates: list[str] = []


class EstimateDecision(BaseModel):
    analogue_ids: list[str] = Field(min_length=1, max_length=8)
    method: Literal["mass_weighted_mean", "median", "nearest_by_composition"]
    adjustments: list[str] = []
    rationale: str = Field(max_length=600)


class VerificationResult(BaseModel):
    accepted_ids: list[str] = []
    flagged_ids: list[str] = []
    reasons: dict[str, str] = {}


class DeclaredBasis(BaseModel):
    kind: Literal["declared"]
    epd_id: str | None = None
    source: str
    checks_passed: list[str] = []
    conversion_note: str | None = None
    rationale: str


class EstimatedBasis(BaseModel):
    kind: Literal["estimated"] = "estimated"
    analogue_ids: list[str]
    method: str
    adjustments: list[str] = []
    confidence: float
    rationale: str


class UserSuppliedBasis(BaseModel):
    kind: Literal["user_supplied"] = "user_supplied"
    source: str | None = None
    rationale: str


class AssignedFactor(BaseModel):
    indicator: Literal["GWP_total"] = "GWP_total"
    value: float
    unit: str
    tier: Literal[1, 2, 3] | None
    basis: DeclaredBasis | EstimatedBasis | UserSuppliedBasis
    interval: tuple[float, float] | None = None
