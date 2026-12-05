"""Fixture-driven tests for presentation placeholder agent behaviour."""

from carbonmatch.agents.interpret import interpret_element
from carbonmatch.agents.infer import infer_factor
from carbonmatch.agents.match import match_element
from carbonmatch.agents.verify import verify_results
from carbonmatch.ifc.evidence import EvidenceBundle, ElementRecord
from carbonmatch.epd.index import EPDIndex


def test_interpret_and_infer_are_placeholders() -> None:
    record = ElementRecord(
        model_hash="fixture",
        global_id="element-1",
        ifc_class="IfcWall",
        predefined_type=None,
        portion_index=0,
        declared_material=None,
        material_basis="none",
        quantities={},
        evidence=EvidenceBundle(ifc_class="IfcWall"),
        container=None,
    )
    interpreted = interpret_element(record)
    assert interpreted.decision.material_class == "unknown_material"
    assert interpreted.decision.confidence == 0.0
    assert infer_factor("unknown_material", {}, EPDIndex([])) is None

    matched, rejected = match_element(record, "unknown_material", EPDIndex([]))
    assert "placeholder" in matched.decision.reason
    assert rejected == []

    verified = verify_results([
        {
            "global_id": "element-1",
            "portion_index": 0,
            "tier": None,
            "gwp_kgco2e": 0.0,
            "declared_material": "clay_brick",
            "resolved_material": "clay_brick",
        }
    ])
    assert verified.decision.flagged_ids == ["element-1#0"]
    assert "verify the IFC material" in verified.decision.reasons["element-1#0"]
