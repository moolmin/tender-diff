"""Chained HTTP workflow from source upload through historical analysis."""

import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.db.repositories import ExtractionRunRepository, TenderRepository
from app.documents.storage import LocalBlobStorage
from app.domain.models import OperationKind, Tender
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.normalization import normalize_extraction
from app.extraction.service import ExtractionRun, _json_value
from app.main import create_app
from app.reconciliation.models import ApplicationPreconditions, TargetExpectation
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    AmendmentReviewKind,
    proposal_fingerprint,
)
from app.verification.models import CandidateReference, ParseArtifactReference, VerificationInputs

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def _persist_offline_run(factory, storage, source, output, kind, now):
    normalized = normalize_extraction(
        output,
        source_document_id=UUID(source["id"]),
        source_sha256=source["content_sha256"],
    )
    artifact = {
        "schema_version": "1",
        "output": output.model_dump(mode="json"),
        "normalization": json.loads(json.dumps(normalized, default=_json_value)),
    }
    payload = canonical_artifact_bytes(artifact)
    blob = storage.store(BytesIO(payload), max_bytes=len(payload))
    run = ExtractionRun(
        id=uuid4(),
        source_document_id=UUID(source["id"]),
        source_sha256=source["content_sha256"],
        configuration={
            "document_kind": kind,
            "strategy": "native_pdf",
            "input_fingerprint": source["content_sha256"],
            "normalization_version": normalized.version,
            "artifact_sha256": blob.sha256,
            "artifact_size_bytes": blob.size_bytes,
        },
        outcome="success",
        result_artifact=artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    with factory.begin() as session:
        ExtractionRunRepository(session).add(run)
    return run, blob


def test_backend_workflow_chains_http_and_preserves_historical_analysis(
    migrated_schema, monkeypatch, pdf_factory, tmp_path
):
    engine, _ = migrated_schema
    tender_id = uuid4()
    now = datetime(2026, 1, 2, tzinfo=UTC)
    storage = LocalBlobStorage(tmp_path)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    for module in (document_api, reconciliation_api):
        monkeypatch.setattr(module, "_storage", lambda: storage)
    for module in (document_api, reconciliation_api, analysis_api):
        monkeypatch.setattr(module, "get_session_factory", lambda: factory)
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(Tender(id=tender_id, title="E2E tender", created_at=now))

    headers = {"host": "localhost:8000"}
    base = f"/api/tenders/{tender_id}"
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as client:
        original_upload = client.post(
            f"{base}/documents",
            headers=headers,
            files={
                "file": (
                    "original.pdf",
                    pdf_factory(text="Minimum quantity is 10 units."),
                    "application/pdf",
                )
            },
            data={"kind": "original"},
        )
        assert original_upload.status_code == 201, original_upload.text
        original = original_upload.json()
        original_parse = client.post(f"/api/documents/{original['id']}/parse-runs", headers=headers)
        assert original_parse.status_code == 201, original_parse.text

        original_output = OriginalDocumentExtraction(
            requirements=(
                InformationCandidate(
                    category=ProcurementCategory.MANDATORY_REQUIREMENT,
                    name="minimum quantity",
                    status=CandidateStatus.EXTRACTED,
                    extracted_value="10 units",
                    evidence=(CandidateEvidenceReference(page_number=1, quote="10 units"),),
                ),
            )
        )
        original_run, original_blob = _persist_offline_run(
            factory, storage, original, original_output, "original", now
        )
        original_inputs = {
            "extraction_run_id": str(original_run.id),
            "extraction_artifact_sha256": original_blob.sha256,
            "document_kind": "original",
            "candidate": {"collection": "requirements", "candidate_index": 0, "evidence_index": 0},
            "source_document_id": original["id"],
            "source_sha256": original["content_sha256"],
            "parse_artifact": {
                "run_id": original_parse.json()["id"],
                "artifact_sha256": original_parse.json()["artifact_sha256"],
            },
        }
        verified_original = client.post(
            f"{base}/verification-executions", headers=headers, json={"inputs": original_inputs}
        )
        assert verified_original.status_code == 201, verified_original.text
        accepted_original = client.post(
            f"{base}/verification-executions/{verified_original.json()['id']}/decisions",
            headers=headers,
            json={
                "decision": "accept",
                "rationale": "Confirmed against original source.",
                "decided_at": now.isoformat(),
            },
        )
        assert accepted_original.status_code == 201, accepted_original.text
        baseline = client.post(
            f"{base}/baseline",
            headers=headers,
            json={
                "request": {
                    "tender_id": str(tender_id),
                    "source_document_id": original["id"],
                    "source_sha256": original["content_sha256"],
                    "extraction_run_id": str(original_run.id),
                    "extraction_artifact_sha256": original_blob.sha256,
                    "acceptances": [
                        {
                            "verification": original_inputs,
                            "verification_id": verified_original.json()["id"],
                            "decision_id": accepted_original.json()["id"],
                        }
                    ],
                }
            },
        )
        assert baseline.status_code == 201, baseline.text
        state_v1 = client.get(f"{base}/state", headers=headers).json()
        requirement = state_v1["requirements"][0]

        amendment_upload = client.post(
            f"{base}/documents",
            headers=headers,
            files={
                "file": (
                    "amendment.pdf",
                    pdf_factory(text="Minimum quantity is now 12 units."),
                    "application/pdf",
                )
            },
            data={"kind": "amendment"},
        )
        assert amendment_upload.status_code == 201, amendment_upload.text
        amendment = amendment_upload.json()
        assert amendment["amendment_order"] is None
        amendment_parse = client.post(
            f"/api/documents/{amendment['id']}/parse-runs", headers=headers
        )
        assert amendment_parse.status_code == 201, amendment_parse.text
        proposal = AmendmentProposal(
            intent=OperationKind.UPDATE,
            category=ProcurementCategory.MANDATORY_REQUIREMENT,
            target_description="minimum quantity",
            previous_value="10 units",
            proposed_value="12 units",
            evidence=(
                CandidateEvidenceReference(
                    page_number=1, quote="Minimum quantity is now 12 units."
                ),
            ),
        )
        amendment_output = AmendmentDocumentExtraction(proposals=(proposal,))
        amendment_run, amendment_blob = _persist_offline_run(
            factory, storage, amendment, amendment_output, "amendment", now
        )
        ordered = client.put(
            f"{base}/documents/{amendment['id']}/amendment-order",
            headers=headers,
            json={"amendment_order": 1},
        )
        assert ordered.status_code == 200, ordered.text
        repeated_order = client.put(
            f"{base}/documents/{amendment['id']}/amendment-order",
            headers=headers,
            json={"amendment_order": 1},
        )
        assert repeated_order.status_code == 200, repeated_order.text
        inputs = VerificationInputs(
            extraction_run_id=amendment_run.id,
            extraction_artifact_sha256=amendment_blob.sha256,
            document_kind="amendment",
            candidate=CandidateReference(
                collection="proposals", candidate_index=0, evidence_index=0
            ),
            source_document_id=UUID(amendment["id"]),
            source_sha256=amendment["content_sha256"],
            parse_artifact=ParseArtifactReference(
                run_id=UUID(amendment_parse.json()["id"]),
                artifact_sha256=amendment_parse.json()["artifact_sha256"],
            ),
        )
        verified = client.post(
            f"{base}/verification-executions",
            headers=headers,
            json={"inputs": inputs.model_dump(mode="json")},
        )
        assert verified.status_code == 201, verified.text
        execution_id = UUID(verified.json()["id"])
        deferred = client.post(
            f"{base}/verification-executions/{execution_id}/decisions",
            headers=headers,
            json={"decision": "defer", "rationale": "Needs review.", "decided_at": now.isoformat()},
        )
        assert deferred.status_code == 201, deferred.text
        deferred_id = UUID(deferred.json()["id"])

        def review(decision, supersedes=()):
            return AmendmentReviewDecision(
                id=uuid4(),
                decision=decision,
                tender_id=tender_id,
                source_document_id=UUID(amendment["id"]),
                source_sha256=amendment["content_sha256"],
                verification_execution_id=execution_id,
                verification_inputs=inputs,
                proposal_sha256=proposal_fingerprint(proposal),
                prior_state={"id": UUID(state_v1["id"]), "version": 1, "as_of_order": 0},
                selected_target_id=UUID(requirement["id"])
                if decision == AmendmentReviewKind.ACCEPT
                else None,
                rationale="Reviewed amendment source.",
                reviewed_at=now,
                supersedes_review_decision_ids=tuple(sorted(supersedes)),
            )

        def resolve(decision):
            return client.post(
                f"{base}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": decision.prior_state.model_dump(mode="json"),
                    "source_document_ids": [original["id"], amendment["id"]],
                    "decision": decision.model_dump(mode="json"),
                },
            )

        accept = review(AmendmentReviewKind.ACCEPT)
        resolved = resolve(accept)
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["status"] == "resolved"
        accepted = resolved.json()["accepted"]
        precondition = ApplicationPreconditions(
            prior_state=accept.prior_state,
            operation_id=UUID(accepted["operation"]["id"]),
            source_document_id=UUID(amendment["id"]),
            source_sha256=amendment["content_sha256"],
            operation_sha256=accepted["operation_sha256"],
            operation_version=accepted["operation_version"],
            target=TargetExpectation(
                requirement_id=UUID(requirement["id"]),
                current_value_sha256=hashlib.sha256(
                    json.dumps(requirement["value"], sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest(),
            ),
        )
        apply_body = {
            "expected": accept.prior_state.model_dump(mode="json"),
            "decisions": [accept.model_dump(mode="json")],
            "preconditions": [precondition.model_dump(mode="json")],
        }
        blocked = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert blocked.status_code == 409
        assert blocked.json()["reason_code"] == "review_decision_blocks_acceptance"
        assert client.get(f"{base}/state", headers=headers).json()["version"] == 1

        superseding = review(AmendmentReviewKind.ACCEPT, (deferred_id,))
        resolved = resolve(superseding)
        assert resolved.status_code == 200, resolved.text
        accepted = resolved.json()["accepted"]
        precondition = precondition.model_copy(
            update={
                "operation_id": UUID(accepted["operation"]["id"]),
                "operation_sha256": accepted["operation_sha256"],
                "operation_version": accepted["operation_version"],
            }
        )
        apply_body = {
            "expected": superseding.prior_state.model_dump(mode="json"),
            "decisions": [superseding.model_dump(mode="json")],
            "preconditions": [precondition.model_dump(mode="json")],
        }
        applied = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert applied.status_code == 200, applied.text
        state_v2_response = client.get(f"{base}/state", headers=headers)
        assert state_v2_response.status_code == 200
        state_v2 = state_v2_response.json()
        assert state_v2["version"] == 2 and state_v2["as_of_order"] == 1
        history_response = client.get(f"{base}/history", headers=headers)
        issues = client.get(f"{base}/issues", headers=headers)
        coverage = client.get(f"{base}/coverage", headers=headers)
        assert history_response.status_code == issues.status_code == coverage.status_code == 200
        history = history_response.json()
        assert len(history) == 2 and [item["version"] for item in history] == [1, 2]
        requirement_v2 = state_v2["requirements"][0]
        assert requirement_v2["id"] == requirement["id"]
        assert requirement_v2["value"]["value"] == "12 units"
        assert requirement_v2["evidence_ids"]

        analysis_body = {
            "baseline_state_id": state_v1["id"],
            "target_state_id": state_v2["id"],
        }
        analysis_response = client.post(f"{base}/analysis", headers=headers, json=analysis_body)
        assert analysis_response.status_code == 200, analysis_response.text
        analysis = analysis_response.json()
        assert analysis["findings"]
        assert analysis["applied_revision_events"]
        assert analysis["summary"]
        assert analysis["actions"]
        assert analysis["finding_scope"] == "current"
        assert "current_issues" in analysis and "current_coverage" in analysis
        historical_keys = (
            "findings",
            "applied_revision_events",
            "historical_issue_coverage",
            "historical_document_coverage",
            "baseline_state_id",
            "target_state_id",
            "baseline_version",
            "target_version",
            "proposal_selection",
        )
        historical = {key: analysis[key] for key in historical_keys}

        unordered_upload = client.post(
            f"{base}/documents",
            headers=headers,
            files={
                "file": ("later.pdf", pdf_factory(text="Clarification pending."), "application/pdf")
            },
            data={"kind": "amendment"},
        )
        assert unordered_upload.status_code == 201, unordered_upload.text
        assert unordered_upload.json()["amendment_order"] is None
        later_defer = client.post(
            f"{base}/verification-executions/{execution_id}/decisions",
            headers=headers,
            json={
                "decision": "defer",
                "rationale": "Additional review note.",
                "decided_at": now.isoformat(),
            },
        )
        assert later_defer.status_code == 201, later_defer.text
        repeated_analysis = client.post(f"{base}/analysis", headers=headers, json=analysis_body)
        assert repeated_analysis.status_code == 200, repeated_analysis.text
        assert {key: repeated_analysis.json()[key] for key in historical_keys} == historical
        assert client.get(f"{base}/history", headers=headers).json() == history
        repeated_apply = client.post(f"{base}/amendments/apply", headers=headers, json=apply_body)
        assert repeated_apply.status_code == 200, repeated_apply.text
        assert repeated_apply.json()["status"] == "already_applied"
        assert client.get(f"{base}/state", headers=headers).json()["version"] == 2
