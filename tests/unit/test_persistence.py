from carbonmatch.cache.store import DecisionCache, cache_key
from carbonmatch.ifc.evidence import ElementRecord, EvidenceBundle
from carbonmatch.persistence import SQLiteWorkspaceStore


def test_workspace_persists_inputs_reviews_events_and_summary(tmp_path):
    database = tmp_path / "carbonmatch.db"
    store = SQLiteWorkspaceStore(database)
    store.create_workspace("workspace-1")
    store.save_inputs(
        "workspace-1",
        fingerprint="fingerprint",
        ifc_name="building.ifc",
        ifc_bytes=b"ifc-data",
        use_uploaded_epd=True,
        epd_name="epds.json",
        epd_bytes=b"[]",
    )
    store.start_run("workspace-1", "run-1")
    event = {"stage": "IFC_IMPORT", "line": "DONE IFC_IMPORT"}
    store.append_event("workspace-1", "run-1", event)
    store.save_review_state(
        "workspace-1",
        pending={"wall#0|material_class": {"kind": "material_class"}},
        answers={"wall#0|manual_factor": {"type": "manual_factor", "value": 42.0}},
        approved_proxy_targets={"proxy#0"},
    )
    store.finish_run(
        "workspace-1",
        "run-1",
        status="completed",
        summary_json='{"total_gwp_kgco2e":42.0}',
    )

    reopened = SQLiteWorkspaceStore(database)
    workspace = reopened.load_workspace("workspace-1")
    assert workspace is not None
    assert workspace["ifc_bytes"] == b"ifc-data"
    assert workspace["epd_bytes"] == b"[]"
    assert workspace["pending_reviews"] == {
        "wall#0|material_class": {"kind": "material_class"}
    }
    assert workspace["review_answers"]["wall#0|manual_factor"]["value"] == 42.0
    assert workspace["approved_proxy_targets"] == {"proxy#0"}
    assert workspace["summary_json"] == '{"total_gwp_kgco2e":42.0}'
    assert workspace["execution_events"] == [event]


def test_decision_cache_persists_entries_and_keys_include_context(tmp_path):
    database = tmp_path / "carbonmatch.db"
    record = ElementRecord(
        model_hash="model-hash",
        global_id="wall-1",
        ifc_class="IfcWall",
        predefined_type="STANDARD",
        portion_index=0,
        declared_material="concrete",
        material_basis="single",
        quantities={},
        evidence=EvidenceBundle(ifc_class="IfcWall"),
        container=None,
    )
    key = cache_key(record, "match", "prompt-v1", "rules-v1", context="corpus-a")
    other_corpus_key = cache_key(
        record, "match", "prompt-v1", "rules-v1", context="corpus-b"
    )
    first_cache = DecisionCache(database)
    first_cache.set(key, {"decision": {"epd_id": "EPD-1"}})

    second_cache = DecisionCache(database)
    assert second_cache.get(key) == {"decision": {"epd_id": "EPD-1"}}
    assert second_cache.get(other_corpus_key) is None


def test_epd_corpus_and_normalized_records_are_persisted(tmp_path):
    database = tmp_path / "carbonmatch.db"
    store = SQLiteWorkspaceStore(database)
    store.create_workspace("workspace-1")
    record = {
        "epd_id": "EPD-CONCRETE-1",
        "name": "Concrete product",
        "material_class": "concrete",
        "tier_type": "product_specific",
        "pcr": "EN 15804+A2",
        "declared_unit": "m3",
        "density_kg_m3": 2400.0,
        "thickness_m": None,
        "modules": ["A1", "A2", "A3"],
        "gwp_total": 320.5,
        "valid_until": "2030-12-31",
        "country": "AU",
        "source": "Test source",
    }

    corpus_hash = store.save_epd_corpus(
        "workspace-1",
        source_name="test-corpus.json",
        records=[record],
    )
    reopened = SQLiteWorkspaceStore(database)

    assert reopened.list_epd_records(corpus_hash) == [record]
