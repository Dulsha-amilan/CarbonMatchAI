import json

import pytest

from carbonmatch.agents import loop
from carbonmatch.agents.infer import infer_factor
from carbonmatch.agents.interpret import interpret_element
from carbonmatch.agents.loop import AgentRunResult, NumericLeak, validate_response
from carbonmatch.agents.match import match_element
from carbonmatch.agents.schemas import EstimateDecision, InterpretedElement
from carbonmatch.agents.verify import verify_results
from carbonmatch.config import cfg
from carbonmatch.epd.index import EPDIndex
from carbonmatch.epd.loader import load_epd_corpus
from carbonmatch.ifc.evidence import ElementRecord, EvidenceBundle
from carbonmatch.ifc.quantities import Quantity
from carbonmatch.orchestrate import _normalize_material_key


def _record(
    *,
    material: str | None = None,
    quantities: dict[str, Quantity] | None = None,
) -> ElementRecord:
    return ElementRecord(
        model_hash="fixture",
        global_id="element-1",
        ifc_class="IfcWall",
        predefined_type=None,
        portion_index=0,
        declared_material=material,
        material_basis="none" if material is None else "single",
        quantities=quantities or {},
        evidence=EvidenceBundle(
            ifc_class="IfcWall",
            name="external wall",
            object_type="masonry",
            dimensions_summary="volume=1 m3",
        ),
        container="Level 1",
    )


def test_interpret_agent_sends_ifc_evidence_and_returns_typed_decision(monkeypatch):
    expected = InterpretedElement(
        material_class="clay_brick",
        confidence=0.91,
        evidence_basis="IfcWall object type masonry",
    )

    def fake_run_agent(system, messages, tools, tool_fns, response_model):
        assert system.name == "interpret"
        assert json.loads(messages[0]["content"])["object_type"] == "masonry"
        return AgentRunResult(expected, "test-model", system.prompt_version, [], 10, 4)

    monkeypatch.setattr("carbonmatch.agents.interpret.run_agent", fake_run_agent)
    result = interpret_element(_record())

    assert result.decision == expected


def test_inference_only_exposes_admissible_epd_metadata_and_checks_selected_ids(monkeypatch):
    quantity = Quantity(value=1.0, unit="m3", source="geometry", net_or_gross="net")
    index = EPDIndex(load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json"))
    expected = EstimateDecision(
        analogue_ids=["EPD-EC3-00701"],
        method="nearest_by_composition",
        rationale="Closest concrete strength and production route.",
    )

    def fake_run_agent(system, messages, tools, tool_fns, response_model):
        user_data = json.loads(messages[0]["content"])
        candidates = user_data["candidate_epds"]
        assert candidates
        assert all("gwp_total" not in candidate for candidate in candidates)
        assert "312.0" not in messages[0]["content"]
        return AgentRunResult(expected, "test-model", system.prompt_version, [], 20, 5)

    monkeypatch.setattr("carbonmatch.agents.infer.run_agent", fake_run_agent)
    result = infer_factor(
        "concrete_40mpa",
        {"volume": quantity},
        index,
    )

    assert result is not None
    assert result.decision == expected


def test_inference_rejects_epd_ids_outside_candidate_set(monkeypatch):
    quantity = Quantity(value=1.0, unit="m3", source="geometry", net_or_gross="net")
    decision = EstimateDecision(
        analogue_ids=["not-in-corpus"],
        method="median",
        rationale="Invalid fixture selection.",
    )

    def fake_run_agent(system, messages, tools, tool_fns, response_model):
        return AgentRunResult(decision, "test-model", system.prompt_version, [], 0, 0)

    monkeypatch.setattr("carbonmatch.agents.infer.run_agent", fake_run_agent)
    with pytest.raises(ValueError, match="unknown EPD IDs"):
        infer_factor(        "concrete_40mpa",
        {"volume": quantity},
        EPDIndex(load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")),)


def test_match_uses_deterministic_admissibility_rules():
    record = _record(
        material="concrete_32mpa",
        quantities={
            "volume": Quantity(value=1.0, unit="m3", source="geometry", net_or_gross="net")
        },
    )

    normalized_material = _normalize_material_key("Concrete 32 MPa")
    result, rejected = match_element(
        record,
        normalized_material,
        EPDIndex(load_epd_corpus(cfg.fixtures_dir / "epd_corpus.json")),
    )

    assert normalized_material == "concrete_32mpa"
    assert result.decision.epd_id == "EPD-AU-00101"
    assert result.decision.checks_passed == ["pcr", "modules", "validity", "unit"]
    assert result.model_id == "deterministic-rules-v1"
    assert rejected == []


def test_agent_response_rejects_nested_numeric_gwp_fields():
    with pytest.raises(NumericLeak):
        validate_response(
            {
                "material_class": "concrete",
                "confidence": 0.9,
                "evidence_basis": "nested payload",
                "metadata": {"GWP": 123.4},
            },
            InterpretedElement,
        )


def test_agent_loop_retries_one_schema_failure(monkeypatch):
    responses = iter(
        [
            ("not json", 10, 2),
            (
                ('{"material_class":"clay_brick","confidence":0.9,'
                 '"evidence_basis":"IFC type and name"}'),
                12,
                6,
            ),
        ]
    )
    calls = []

    def fake_call(system_prompt, messages, model_id):
        calls.append((system_prompt, messages))
        return next(responses)

    monkeypatch.setattr(loop, "_call_claude", fake_call)
    result = loop.run_agent(
        loop.AgentSystem("interpret", "Interpret evidence.", "test-v1"),
        [{"role": "user", "content": "{}"}],
        tools=[],
        tool_fns={},
        response_model=InterpretedElement,
    )

    assert result.decision.material_class == "clay_brick"
    assert len(calls) == 2
    assert "JSON Schema" in calls[0][0]
    assert "Generate a fresh" in calls[1][1][-1]["content"]
    assert all(message["content"] != "not json" for message in calls[1][1])
    assert result.tokens_in == 22
    assert result.tokens_out == 8


def test_verifier_accepts_assigned_and_flags_unresolved():
    result = verify_results(
        [
            {"global_id": "assigned", "portion_index": 0, "tier": 1},
            {
                "global_id": "unresolved",
                "portion_index": 0,
                "tier": None,
                "resolved_material": "unknown_material",
            },
        ]
    )

    assert result.decision.accepted_ids == ["assigned#0"]
    assert result.decision.flagged_ids == ["unresolved#0"]
    assert "assign or verify" in result.decision.reasons["unresolved#0"]
