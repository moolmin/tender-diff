"""Public demo snapshot safety and contract checks (no database required)."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import make_pdf
from pydantic import TypeAdapter

from app.extraction.models import ExtractionOutput
from app.extraction.provider import FakeExtractionProvider
from scripts import demo_snapshot
from scripts.demo_snapshot import ATTRIBUTION, SCHEMA, normalize_url, validate_snapshot
from scripts.lifecycle_fixture import OUTPUTS


def test_normalize_url_sorts_pairs_and_drops_fragment():
    assert normalize_url("/api/x?z=2&a=3&a=1#page=4") == "/api/x?a=1&a=3&z=2"


def test_evidence_references_include_tender_and_analysis_but_not_evaluations():
    references = demo_snapshot.evidence_references(
        {
            "/api/tenders/t/history": [{"evidence_ids": ["state"]}],
            "/api/tenders/t/issues": [{"nested": {"evidence_id": "issue"}}],
            "/api/evaluations/runs/x": {"evidence_ids": ["other-dataset"]},
        },
        [{"response": {"tender_id": "t", "findings": [{"evidence_ids": ["analysis"]}]}}],
    )
    assert references == {
        "state": "/api/tenders/t/history",
        "issue": "/api/tenders/t/issues",
        "analysis": "/api/tenders/t/analysis",
    }


def test_missing_evidence_reports_referring_url():
    client = SimpleNamespace(
        request=lambda *_args, **_kwargs: SimpleNamespace(
            status_code=200, json=lambda: {"evidence": [], "missing_ids": ["gone"]}
        )
    )
    with pytest.raises(ValueError, match=r"Evidence gone referenced by /api/tenders/t/issues"):
        demo_snapshot._record_evidence(
            client, "/api/tenders/t", {"/api/tenders/t/issues": {"evidence_ids": ["gone"]}}, []
        )


@pytest.mark.parametrize(
    ("document_kind", "collection", "expected"),
    [
        ("amendment", "proposals", True),
        ("amendment", "instructions", False),
        ("original", "proposals", False),
    ],
)
def test_only_amendment_proposals_use_reconciliation_endpoints(document_kind, collection, expected):
    execution = {
        "verification": {
            "inputs": {"document_kind": document_kind, "candidate": {"collection": collection}}
        }
    }
    assert demo_snapshot._is_amendment_proposal(execution) is expected


def test_amendment_acceptance_uses_unique_evidence_not_generic_policy_status():
    execution = {
        "verification": {"source_match": {"status": "unique"}},
        "policy": {"status": "rejected_for_policy"},
    }
    assert demo_snapshot._has_unique_amendment_evidence(execution)
    execution["verification"]["source_match"]["status"] = "ambiguous"
    assert not demo_snapshot._has_unique_amendment_evidence(execution)


def test_review_tables_define_scripted_amendment_decisions():
    sources = []
    for path in sorted(demo_snapshot.SOURCES.glob("*/source.json")):
        source = json.loads(path.read_text())
        if all((path.parent / doc["filename"]).is_file() for doc in source["documents"]):
            sources.append((path.parent, source))
    tables = {
        directory.name: demo_snapshot.load_review_decisions(directory, source)
        for directory, source in sources
    }
    assert (
        sum(
            row["decision"] == "accept"
            for decisions in tables.values()
            for rows in decisions.values()
            for row in rows.values()
        )
        == 20
    )
    assert tables["lunenburg-tol2025017"]["amendment-1"][0]["resolved_intent"] == "add"
    # The insurance answer updates the named requirement chosen by the decision table.
    assert tables["lunenburg-tol2026005"]["amendment-4"][0]["target"] == (
        "Insurance coverage and certificate"
    )
    assert tables["lunenburg-tol2026005"]["amendment-3"][0]["approve_category"] is True
    # Closing-date extensions update the explicitly named accepted fact.
    assert [
        (row["decision"], row["target_fact"])
        for rows in tables["lunenburg-tol2025006"].values()
        for row in rows.values()
    ] == [("accept", "Proposal closing")] * 2
    assert tables["iqaluit-2024-rfp-o34"]["amendment-2"][6]["decision"] == "defer"


def test_new_source_manifests_match_user_inputs_and_preserve_unknown_dates():
    for slug, local_dir, solicitation, expected_count in (
        ("lunenburg-tol2026005", "3", "TOL2026005", 5),
        ("lunenburg-tol2025006", "4", "TOL2025006", 3),
    ):
        path = demo_snapshot.SOURCES / slug / "source.json"
        source = json.loads(path.read_text())
        assert source["solicitation_number"] == solicitation
        assert source["issuer"] == "Town of Lunenburg"
        assert source["primary"] is False
        assert source["local_source_dir"] == local_dir
        assert len(source["documents"]) == expected_count
        for document in source["documents"]:
            pdf = path.parent / document["filename"]
            assert hashlib.sha256(pdf.read_bytes()).hexdigest() == document["sha256"]
        if solicitation == "TOL2026005":
            assert source["documents"][0]["published_at"] == "2026-01-26"
            assert all(doc["published_at"] is None for doc in source["documents"][1:])
        else:
            assert all(doc["published_at"] is None for doc in source["documents"])


def test_review_decisions_support_updates_targets_and_category_approval(tmp_path):
    directory = tmp_path / "sample"
    directory.mkdir()
    (directory / "review-decisions.json").write_text(
        json.dumps(
            {
                "amendment-1": {
                    "0": {
                        "decision": "accept",
                        "resolved_intent": "update",
                        "target": "Submission deadline",
                        "approve_category": True,
                        "rationale": "Scripted decision.",
                    },
                    "1": {"decision": "accept", "rationale": "Already an add."},
                    "2": {"decision": "accept", "rationale": "Already a remove."},
                    "3": {
                        "decision": "accept",
                        "target": "Submission deadline",
                        "rationale": "Already an update.",
                    },
                }
            }
        )
    )
    source = {"documents": [{"key": "amendment-1", "kind": "amendment"}]}
    decisions = demo_snapshot.load_review_decisions(directory, source)["amendment-1"]
    assert decisions[0]["target"] == "Submission deadline"
    assert decisions[0]["approve_category"] is True
    assert "resolved_intent" not in decisions[1]
    assert "resolved_intent" not in decisions[3]
    approval = demo_snapshot._category_approval(
        {"intent": "update", "category": "date"}, decisions[0]
    )
    assert approval == {
        "category": {"action": "approved", "value": "date"},
        "normalized": {"action": "unknown"},
    }
    assert (
        demo_snapshot._category_approval({"intent": "add", "category": "date"}, decisions[1])
        is None
    )
    with pytest.raises(ValueError, match="unavailable for removal"):
        demo_snapshot._category_approval(
            {"intent": "remove", "category": "date"}, {"approve_category": True}
        )
    requirements = [{"id": "r1", "name": "Submission deadline"}, {"id": "r2", "name": "Closing"}]
    assert demo_snapshot._select_target_id(requirements, "Submission deadline") == "r1"
    for rows in ([], [*requirements, {"id": "r3", "name": "Submission deadline"}]):
        with pytest.raises(ValueError, match="Target key"):
            demo_snapshot._select_target_id(rows, "Submission deadline")


def test_verification_results_filters_match_ui_controls():
    filters = list(demo_snapshot._verification_result_filters())
    assert len(filters) == 20
    assert {row.get("current_state") for row in filters} == {
        None,
        "current",
        "unordered",
        "none",
    }
    assert {row.get("source_match") for row in filters} == {
        None,
        "unique",
        "ambiguous",
        "not_matched",
        "unassessed",
    }
    assert all("reverification_eligible" not in row for row in filters)


def test_parse_artifact_is_needed_only_for_table_cell_executions():
    execution = {
        "verification": {
            "inputs": {"parse_artifact": {"run_id": "table-run"}},
            "source_match": {
                "locations": [{"representation": "table_cell"}],
            },
        }
    }
    assert demo_snapshot._parse_artifact_needed("table-run", [execution])
    assert not demo_snapshot._parse_artifact_needed("other-run", [execution])
    execution["verification"]["source_match"]["locations"][0]["representation"] = "page_text"
    assert not demo_snapshot._parse_artifact_needed("table-run", [execution])


def test_analysis_requests_cover_all_pairs_and_selectable_run_subsets():
    history = [{"id": f"state-{index}"} for index in range(1, 5)]
    requests = list(demo_snapshot._analysis_requests(history, ["run-a", "run-b", "run-c"]))
    assert len(requests) == 6 * 8
    assert {(row["baseline_state_id"], row["target_state_id"]) for row in requests} == {
        (f"state-{first}", f"state-{later}")
        for first in range(1, 5)
        for later in range(first + 1, 5)
    }
    assert {len(row.get("proposal_artifact_run_ids", [])) for row in requests} == {0, 1, 2, 3}
    assert (
        len(list(demo_snapshot._analysis_requests([{"id": str(i)} for i in range(3)], ["a", "b"])))
        + len(requests)
        == 60
    )


def test_database_name_and_empty_tenders_guards(monkeypatch, tmp_path):
    monkeypatch.setattr(
        demo_snapshot, "get_database_settings", lambda: SimpleNamespace(name="tenderdiff")
    )
    with pytest.raises(ValueError, match="Refusing database"):
        demo_snapshot.generate(tmp_path / "demo", engine=object())

    class ExistingTenderSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def scalar(self, _query):
            return "existing-tender"

    monkeypatch.setattr(
        demo_snapshot, "get_database_settings", lambda: SimpleNamespace(name="tenderdiff_demo")
    )
    monkeypatch.setattr(
        demo_snapshot, "sessionmaker", lambda *_args, **_kwargs: ExistingTenderSession
    )
    with pytest.raises(ValueError, match="tenders table must be empty"):
        demo_snapshot.generate(tmp_path / "demo", engine=object())


def test_snapshot_validation_rejects_unsafe_content_and_bad_references(tmp_path):
    document_id = "document-1"
    pdf = b"%PDF-demo"
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / f"{document_id}.pdf").write_bytes(pdf)
    snapshot = {
        "schema_version": SCHEMA,
        "provenance": {
            "tenders": [
                {
                    "primary": True,
                    "dataset_classification": "real_world_public_document",
                    "extraction": {"classification": "live_model_recorded"},
                    "review_decisions": "scripted",
                    "attribution": ATTRIBUTION,
                    "documents": [
                        {"document_id": document_id, "sha256": hashlib.sha256(pdf).hexdigest()}
                    ],
                }
            ],
        },
        "documents": {document_id: f"documents/{document_id}.pdf"},
        "responses": {"/api/tenders/tender-1/history": [{"id": "state-1"}]},
        "analysis": [],
        "evidence_by_id": {},
        "excerpts_by_id": {},
    }
    validate_snapshot(snapshot, tmp_path, allowed_emails=set())
    snapshot["responses"]["/api/tenders/tender-1/state"] = {"source_document_id": "missing"}
    with pytest.raises(ValueError, match="Unresolved source_document_id"):
        validate_snapshot(snapshot, tmp_path, allowed_emails=set())
    del snapshot["responses"]["/api/tenders/tender-1/state"]
    snapshot["provenance"]["generated_at"] = "/Users/private-data"
    with pytest.raises(ValueError, match="Unsafe demo content"):
        validate_snapshot(snapshot, tmp_path, allowed_emails=set())
    del snapshot["provenance"]["generated_at"]
    (tmp_path / "documents" / f"{document_id}.pdf").write_bytes(b"changed")
    with pytest.raises(ValueError, match="PDF digest mismatch"):
        validate_snapshot(snapshot, tmp_path, allowed_emails=set())


def test_email_allowlist_comes_from_source_pdf_text(tmp_path):
    sources = []
    for path in sorted(demo_snapshot.SOURCES.glob("*/source.json")):
        source = json.loads(path.read_text())
        if all((path.parent / doc["filename"]).is_file() for doc in source["documents"]):
            sources.append((path.parent, source))
    allowed = demo_snapshot._source_emails(sources)
    assert "j.jones@iqaluit.ca" in allowed
    assert "purchasing@townoflunenburg.ca" in allowed
    pdf = b"%PDF-demo"
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "d.pdf").write_bytes(pdf)
    snapshot = {
        "schema_version": SCHEMA,
        "provenance": {
            "tenders": [
                {
                    "primary": True,
                    "dataset_classification": "real_world_public_document",
                    "extraction": {"classification": "live_model_recorded"},
                    "review_decisions": "scripted",
                    "attribution": ATTRIBUTION,
                    "documents": [{"document_id": "d", "sha256": hashlib.sha256(pdf).hexdigest()}],
                }
            ]
        },
        "documents": {"d": "documents/d.pdf"},
        "responses": {"/api/tenders/t/history": [{"id": "state", "contact": "j.jones@iqaluit.ca"}]},
        "analysis": [],
        "evidence_by_id": {},
        "excerpts_by_id": {},
    }
    validate_snapshot(snapshot, tmp_path, allowed_emails=allowed)
    snapshot["responses"]["/api/tenders/t/history"][0]["contact"] = "unlisted@example.com"
    with pytest.raises(ValueError, match="Unsafe demo email"):
        validate_snapshot(snapshot, tmp_path, allowed_emails=allowed)


def test_record_guards_copy_and_replay(tmp_path):
    pdf = make_pdf(1, page_texts=["Demo procurement contact purchasing@example.com."])
    digest = hashlib.sha256(pdf).hexdigest()
    source_dir = tmp_path / "sources" / "sample"
    local_dir = tmp_path / "local" / "1"
    source_dir.mkdir(parents=True)
    local_dir.mkdir(parents=True)
    (local_dir / "original.pdf").write_bytes(pdf)
    source = {
        "title": "Sample",
        "issuer": "Sample",
        "solicitation_number": "S-1",
        "official_urls": [],
        "attribution": ATTRIBUTION,
        "primary": True,
        "local_source_dir": "1",
        "documents": [
            {
                "key": "original",
                "filename": "original.pdf",
                "kind": "original",
                "amendment_order": None,
                "published_at": None,
                "official_url": None,
                "sha256": digest,
            }
        ],
    }
    (source_dir / "source.json").write_text(json.dumps(source))
    output = TypeAdapter(ExtractionOutput).validate_json(json.dumps(OUTPUTS["original"][1]))

    class Provider:
        calls = 0
        provider_kind = "openai"

        def extract(self, request):
            self.calls += 1
            result = FakeExtractionProvider(output).extract(request)
            return replace(
                result,
                metadata=replace(
                    result.metadata,
                    provider="openai",
                    requested_model="stub-model",
                    actual_model="stub-model",
                    retry_limit=0,
                ),
            )

    provider = Provider()
    kwargs = {
        "sources_root": source_dir.parent,
        "local_root": local_dir.parent,
        "provider": provider,
    }
    with pytest.raises(ValueError, match="--allow-live"):
        demo_snapshot.record(allow_live=False, max_calls=1, **kwargs)
    assert not (source_dir / "original.pdf").exists()
    with pytest.raises(ValueError, match="--max-calls"):
        demo_snapshot.record(allow_live=True, max_calls=0, **kwargs)
    with pytest.raises(ValueError, match="zero or greater"):
        demo_snapshot.record(allow_live=True, max_calls=-1, **kwargs)
    assert provider.calls == 0
    marker = source_dir / "extractions/original.pending"
    marker.parent.mkdir()
    marker.touch()
    with pytest.raises(ValueError, match="Previous live call may have occurred"):
        demo_snapshot.record(allow_live=True, max_calls=1, **kwargs)
    assert provider.calls == 0
    marker.unlink()
    assert demo_snapshot.record(allow_live=True, max_calls=8, **kwargs) == 1
    assert (source_dir / "original.pdf").read_bytes() == pdf
    assert not marker.exists()
    recording_path = source_dir / "extractions/original.json"
    original = recording_path.read_bytes()
    assert demo_snapshot.record(allow_live=True, max_calls=0, **kwargs) == 0
    assert provider.calls == 1
    assert recording_path.read_bytes() == original
    assert (
        demo_snapshot.load_recordings(demo_snapshot.load_sources(source_dir.parent))[digest].output
        == output
    )


def test_committed_snapshot_contract():
    output = Path(__file__).resolve().parents[2] / "web/src/demo"
    path = output / "snapshot.json"
    if not path.exists():
        pytest.skip("Supervisor must generate and commit the snapshot using isolated PostgreSQL")
    snapshot = json.loads(path.read_text())
    if "tenders" not in snapshot["provenance"]:
        pytest.skip("Supervisor must regenerate the real-document snapshot")
    assert snapshot["schema_version"] == SCHEMA
    assert snapshot["provenance"]["generator"] == "apps/api/scripts/demo_snapshot.py"
    assert len(snapshot["provenance"]["tenders"]) == 4
    assert len(snapshot["documents"]) == 15
    limitations = " ".join(snapshot["provenance"]["limitations"])
    for term in ("recorded live model", "scripted", "synthetic-sequences-v1", "vary"):
        assert term in limitations
    validate_snapshot(snapshot, output)


def test_fact_targets_are_explicit_and_unique(tmp_path):
    # N12
    facts = [
        {"id": "f1", "field_name": "Proposal closing"},
        {"id": "f2", "field_name": "Inquiry deadline"},
    ]
    assert demo_snapshot._select_fact_id(facts, "Proposal closing") == "f1"
    for rows in ([], [*facts, {"id": "f3", "field_name": "Proposal closing"}]):
        with pytest.raises(ValueError, match="Fact target"):
            demo_snapshot._select_fact_id(rows, "Proposal closing")
    with pytest.raises(ValueError, match="Fact target"):
        demo_snapshot._select_fact_id(facts, "proposal closing")

    directory = tmp_path / "sample"
    directory.mkdir()
    source = {"documents": [{"key": "amendment-1", "kind": "amendment"}]}
    accepted = {"decision": "accept", "target_fact": "Proposal closing", "rationale": "Scripted."}

    def load(row):
        (directory / "review-decisions.json").write_text(json.dumps({"amendment-1": {"0": row}}))
        return demo_snapshot.load_review_decisions(directory, source)["amendment-1"][0]

    assert load(accepted)["target_fact"] == "Proposal closing"
    for invalid in (
        accepted | {"target": "deadline"},
        accepted | {"approve_category": True},
        {"decision": "defer", "target_fact": "Proposal closing", "rationale": "Scripted."},
        accepted | {"target_fact": " "},
    ):
        with pytest.raises(ValueError, match="Invalid review decision"):
            load(invalid)
