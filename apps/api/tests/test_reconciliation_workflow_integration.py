"""A deterministic HTTP-to-PostgreSQL acceptance and baseline workflow."""

import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.db.models import (
    DocumentParseRunRecord,
    TenderStateRecord,
)
from app.db.models import (
    RequirementRevision as RequirementRevisionRecord,
)
from app.db.repositories import (
    AmendmentRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
)
from app.documents.storage import LocalBlobStorage
from app.domain.models import (
    EvidenceSpan,
    OperationKind,
    Tender,
    TenderState,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.normalization import normalize_extraction
from app.extraction.service import ExtractionRun, _json_value
from app.main import create_app
from app.parsing.models import ParsingStatus
from app.reconciliation import (
    AcceptedAmendmentOperation,
    ApplicationPreconditions,
    CoverageStatus,
    DocumentProcessingEvidence,
    ReconstructionInputs,
    RevisionMembership,
    StateReference,
    TargetExpectation,
    UnresolvedOperation,
    reconstruct_state,
)
from app.reconciliation import (
    RequirementRevision as ReplayRevision,
)
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    AmendmentReviewKind,
    proposal_fingerprint,
)
from app.verification.models import (
    CandidateReference,
    ParseArtifactReference,
    VerificationInputs,
)

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def test_verified_competing_source_values_require_explicit_baseline_selection(
    migrated_schema, monkeypatch, pdf_factory, tmp_path
):
    engine, _ = migrated_schema
    tender_id = uuid4()
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(Tender(id=tender_id, title="Workflow", created_at=now))

    storage = LocalBlobStorage(tmp_path)
    monkeypatch.setattr(document_api, "_storage", lambda: storage)
    monkeypatch.setattr(reconciliation_api, "_storage", lambda: storage)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    client = TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )
    headers = {"host": "localhost:8000"}

    source_bytes = pdf_factory(text="Minimum quantity is 10 units. Alternate is 11 units.")
    upload = client.post(
        f"/api/tenders/{tender_id}/documents",
        headers=headers,
        files={"file": ("original.pdf", source_bytes, "application/pdf")},
        data={"kind": "original"},
    )
    assert upload.status_code == 201
    source = upload.json()
    parsed = client.post(f"/api/documents/{source['id']}/parse-runs", headers=headers)
    assert parsed.status_code == 201
    assert parsed.json()["outcome"] == "success"
    parse_artifact = client.get(f"/api/parse-runs/{parsed.json()['id']}/artifact", headers=headers)
    assert parse_artifact.status_code == 200
    with storage.open(parsed.json()["artifact_sha256"]) as stored:
        assert parse_artifact.content == stored.read()

    candidates = tuple(
        InformationCandidate(
            category=ProcurementCategory.MANDATORY_REQUIREMENT,
            name="minimum quantity",
            status=CandidateStatus.EXTRACTED,
            extracted_value=value,
            evidence=(CandidateEvidenceReference(page_number=1, quote=value),),
        )
        for value in ("10 units", "11 units")
    )
    output = OriginalDocumentExtraction(requirements=candidates)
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
    artifact_bytes = canonical_artifact_bytes(artifact)
    published = storage.store(BytesIO(artifact_bytes), max_bytes=len(artifact_bytes))
    with storage.open(published.sha256) as stored:
        assert stored.read() == canonical_artifact_bytes(artifact)
    run = ExtractionRun(
        id=uuid4(),
        source_document_id=source["id"],
        source_sha256=source["content_sha256"],
        configuration={
            "document_kind": "original",
            "strategy": "native_pdf",
            "input_fingerprint": source["content_sha256"],
            "normalization_version": normalized.version,
            "artifact_sha256": published.sha256,
            "artifact_size_bytes": published.size_bytes,
        },
        outcome="success",
        result_artifact=artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    with factory.begin() as session:
        ExtractionRunRepository(session).add(run)

    acceptances = []
    for index in range(2):
        inputs = {
            "extraction_run_id": str(run.id),
            "extraction_artifact_sha256": published.sha256,
            "document_kind": "original",
            "candidate": {
                "collection": "requirements",
                "candidate_index": index,
                "evidence_index": 0,
            },
            "source_document_id": source["id"],
            "source_sha256": source["content_sha256"],
            "parse_artifact": {
                "run_id": parsed.json()["id"],
                "artifact_sha256": parsed.json()["artifact_sha256"],
            },
        }
        verification = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers=headers,
            json={"inputs": inputs},
        )
        assert verification.status_code == 201, verification.text
        reviewed = client.post(
            f"/api/tenders/{tender_id}/verification-executions/{verification.json()['id']}/decisions",
            headers=headers,
            json={
                "decision": "accept",
                "rationale": "The quoted value was reviewed against the source.",
                "decided_at": now.isoformat(),
            },
        )
        assert reviewed.status_code == 201, (
            reviewed.text,
            verification.json().get("policy", {}).get("status"),
            verification.json().get("policy", {}).get("reason"),
            verification.json().get("verification", {}).get("source_match"),
            verification.json().get("verification", {}).get("semantic"),
        )
        acceptances.append(
            {
                "verification": inputs,
                "verification_id": verification.json()["id"],
                "decision_id": reviewed.json()["id"],
            }
        )

    request = {
        "tender_id": str(tender_id),
        "source_document_id": source["id"],
        "source_sha256": source["content_sha256"],
        "extraction_run_id": str(run.id),
        "extraction_artifact_sha256": published.sha256,
        "acceptances": acceptances,
    }
    base = f"/api/tenders/{tender_id}"
    conflict = client.post(f"{base}/baseline", headers=headers, json={"request": request})
    assert conflict.status_code == 201, conflict.text
    assert conflict.json()["status"] == "conflict"
    item = conflict.json()["conflicts"][0]
    selected = item["inputs"][0]["input_id"]
    decision = client.post(
        f"{base}/conflicts/{item['identity']}/decisions",
        headers=headers,
        json={
            "review": {
                "conflict_id": item["identity"],
                "action": "accept",
                "selected_input_id": selected,
                "rationale": "Selected the first supported source value.",
                "decided_at": now.isoformat(),
            }
        },
    )
    assert decision.status_code == 200, decision.text
    initialized = client.post(
        f"{base}/baseline",
        headers=headers,
        json={"request": request, "conflict_ids": [item["identity"]]},
    )
    assert initialized.status_code == 201, initialized.text
    assert initialized.json()["status"] == "initialized"
    state = client.get(f"{base}/state", headers=headers)
    history = client.get(f"{base}/history", headers=headers)
    coverage = client.get(f"{base}/coverage", headers=headers)
    assert state.status_code == history.status_code == coverage.status_code == 200
    assert state.json()["version"] == 1
    assert state.json()["requirements"][0]["value"]["value"] == "10 units"
    assert len(history.json()) == 1
    assert [row["status"] for row in coverage.json()] == ["unknown"]
    with Session(engine) as session:
        state_record = session.scalar(
            select(TenderStateRecord).where(TenderStateRecord.tender_id == tender_id)
        )
        assert state_record is not None
        revisions = TenderStateRepository(session).revision_map(tender_id, state_record.id)
        requirement_id = UUID(state.json()["requirements"][0]["id"])
        revision = session.get(RequirementRevisionRecord, revisions[requirement_id])
        assert revision is not None and revision.source_document_id == UUID(source["id"])


@pytest.mark.integration
def test_sequential_amendments_are_atomic_idempotent_and_reconstructable(
    migrated_schema, monkeypatch, pdf_factory, tmp_path
):
    engine, _ = migrated_schema
    tender_id = uuid4()
    now = datetime.now(UTC)
    storage = LocalBlobStorage(tmp_path)
    monkeypatch.setattr(document_api, "_storage", lambda: storage)
    monkeypatch.setattr(reconciliation_api, "_storage", lambda: storage)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    client = TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )
    headers = {"host": "localhost:8000"}

    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Sequential workflow", created_at=now)
        )
    original_bytes = pdf_factory(
        text="Minimum quantity is 10 units. Delivery is required by 2026-06-30."
    )
    original_upload = client.post(
        f"/api/tenders/{tender_id}/documents",
        headers=headers,
        files={"file": ("original.pdf", original_bytes, "application/pdf")},
        data={"kind": "original"},
    )
    assert original_upload.status_code == 201
    original = original_upload.json()
    original_parse = client.post(f"/api/documents/{original['id']}/parse-runs", headers=headers)
    assert original_parse.status_code == 201
    original_candidates = tuple(
        InformationCandidate(
            category=(
                ProcurementCategory.DATE
                if name == "delivery terms"
                else ProcurementCategory.MANDATORY_REQUIREMENT
            ),
            name=name,
            status=CandidateStatus.EXTRACTED,
            extracted_value=value,
            evidence=(CandidateEvidenceReference(page_number=1, quote=value),),
        )
        for name, value in (
            ("minimum quantity", "10 units"),
            ("delivery terms", "2026-06-30"),
        )
    )
    original_output = OriginalDocumentExtraction(requirements=original_candidates)
    original_normalized = normalize_extraction(
        original_output,
        source_document_id=UUID(original["id"]),
        source_sha256=original["content_sha256"],
    )
    original_artifact = {
        "schema_version": "1",
        "output": original_output.model_dump(mode="json"),
        "normalization": json.loads(json.dumps(original_normalized, default=_json_value)),
    }
    original_artifact_bytes = canonical_artifact_bytes(original_artifact)
    original_blob = storage.store(
        BytesIO(original_artifact_bytes), max_bytes=len(original_artifact_bytes)
    )
    original_run = ExtractionRun(
        id=uuid4(),
        source_document_id=UUID(original["id"]),
        source_sha256=original["content_sha256"],
        configuration={
            "document_kind": "original",
            "strategy": "native_pdf",
            "input_fingerprint": original["content_sha256"],
            "normalization_version": original_normalized.version,
            "artifact_sha256": original_blob.sha256,
            "artifact_size_bytes": original_blob.size_bytes,
        },
        outcome="success",
        result_artifact=original_artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    with factory.begin() as session:
        ExtractionRunRepository(session).add(original_run)
    baseline_acceptances = []
    for candidate_index in range(len(original_candidates)):
        verification_inputs = {
            "extraction_run_id": str(original_run.id),
            "extraction_artifact_sha256": original_blob.sha256,
            "document_kind": "original",
            "candidate": {
                "collection": "requirements",
                "candidate_index": candidate_index,
                "evidence_index": 0,
            },
            "source_document_id": original["id"],
            "source_sha256": original["content_sha256"],
            "parse_artifact": {
                "run_id": original_parse.json()["id"],
                "artifact_sha256": original_parse.json()["artifact_sha256"],
            },
        }
        verified = client.post(
            f"/api/tenders/{tender_id}/verification-executions",
            headers=headers,
            json={"inputs": verification_inputs},
        )
        assert verified.status_code == 201, verified.text
        decision = client.post(
            f"/api/tenders/{tender_id}/verification-executions/{verified.json()['id']}/decisions",
            headers=headers,
            json={
                "decision": "accept",
                "rationale": "Confirmed original requirement against the parsed source.",
                "decided_at": now.isoformat(),
            },
        )
        assert decision.status_code == 201, (
            f"{decision.text}; policy={verified.json().get('policy')}; "
            f"source_match={verified.json().get('verification', {}).get('source_match')}; "
            f"semantic={verified.json().get('verification', {}).get('semantic')}"
        )
        baseline_acceptances.append(
            {
                "verification": verification_inputs,
                "verification_id": verified.json()["id"],
                "decision_id": decision.json()["id"],
            }
        )
    baseline_request = {
        "tender_id": str(tender_id),
        "source_document_id": original["id"],
        "source_sha256": original["content_sha256"],
        "extraction_run_id": str(original_run.id),
        "extraction_artifact_sha256": original_blob.sha256,
        "acceptances": baseline_acceptances,
    }
    initialized = client.post(
        f"/api/tenders/{tender_id}/baseline",
        headers=headers,
        json={"request": baseline_request},
    )
    assert initialized.status_code == 201, initialized.text
    assert initialized.json()["status"] == "initialized"
    baseline_response = client.get(f"/api/tenders/{tender_id}/state", headers=headers)
    assert baseline_response.status_code == 200
    baseline = TenderState.model_validate_json(baseline_response.content)
    assert {item.name for item in baseline.requirements} == {
        "minimum quantity",
        "delivery terms",
    }
    baseline_req = next(item for item in baseline.requirements if item.name == "minimum quantity")
    with Session(engine) as session:
        original_evidence = EvidenceRepository(session).list_by_ids(
            tender_id, baseline_req.evidence_ids
        )
    evidence = original_evidence[0]
    prior_state = StateReference(id=baseline.id, version=1, as_of_order=0)
    ordered_sources = [original["id"]]
    parse_runs = {UUID(original["id"]): original_parse.json()}
    accepted_history = []
    unresolved_history = []
    evidence_history = [evidence]
    for order, (intent, old, new, page_text) in enumerate(
        (
            (OperationKind.UPDATE, "10 units", "12 units", "Minimum quantity is now 12 units."),
            (OperationKind.ADD, None, "5 projects", "A new requirement is 5 projects."),
            (
                OperationKind.REMOVE,
                "12 units",
                None,
                "The minimum quantity requirement is removed.",
            ),
        ),
        start=1,
    ):
        source_pdf = pdf_factory(text=page_text)
        upload = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": (f"amendment-{order}.pdf", source_pdf, "application/pdf")},
            data={"kind": "amendment", "amendment_order": str(order)},
        )
        assert upload.status_code == 201
        amendment = upload.json()
        ordered_sources.append(amendment["id"])
        parsed = client.post(f"/api/documents/{amendment['id']}/parse-runs", headers=headers)
        assert parsed.status_code == 201 and parsed.json()["outcome"] == "success"
        parse_runs[UUID(amendment["id"])] = parsed.json()
        quote = page_text
        from app.extraction.models import AmendmentDocumentExtraction, AmendmentProposal

        proposal = AmendmentProposal(
            intent=intent,
            category=ProcurementCategory.MANDATORY_REQUIREMENT,
            target_description="minimum quantity"
            if intent != OperationKind.ADD
            else "new requirement",
            previous_value=old,
            proposed_value=new,
            evidence=(CandidateEvidenceReference(page_number=1, quote=quote),),
        )
        proposals = (proposal,)
        if order == 1:
            # Two independently reviewed values for the same target exercise the
            # explicit operation-conflict decision path.
            proposals = (
                proposal,
                proposal.model_copy(update={"proposed_value": "13 units"}),
            )
        output = AmendmentDocumentExtraction(proposals=proposals)
        normalized_amendment = normalize_extraction(
            output,
            source_document_id=UUID(amendment["id"]),
            source_sha256=amendment["content_sha256"],
        )
        artifact = {
            "schema_version": "1",
            "output": output.model_dump(mode="json"),
            "normalization": json.loads(json.dumps(normalized_amendment, default=_json_value)),
        }
        artifact_bytes = canonical_artifact_bytes(artifact)
        digest = hashlib.sha256(artifact_bytes).hexdigest()
        published = storage.store(BytesIO(artifact_bytes), max_bytes=len(artifact_bytes))
        assert published.sha256 == digest
        extraction_run = ExtractionRun(
            id=uuid4(),
            source_document_id=UUID(amendment["id"]),
            source_sha256=amendment["content_sha256"],
            configuration={
                "document_kind": "amendment",
                "strategy": "native_pdf",
                "input_fingerprint": amendment["content_sha256"],
                "normalization_version": normalized_amendment.version,
                "artifact_sha256": digest,
                "artifact_size_bytes": len(artifact_bytes),
            },
            outcome="success",
            result_artifact=artifact,
            failure=None,
            started_at=now,
            finished_at=now,
        )
        verification_inputs = tuple(
            VerificationInputs(
                extraction_run_id=extraction_run.id,
                extraction_artifact_sha256=digest,
                document_kind="amendment",
                candidate=CandidateReference(
                    collection="proposals", candidate_index=index, evidence_index=0
                ),
                source_document_id=UUID(amendment["id"]),
                source_sha256=amendment["content_sha256"],
                parse_artifact=ParseArtifactReference(
                    run_id=UUID(parsed.json()["id"]),
                    artifact_sha256=parsed.json()["artifact_sha256"],
                ),
            )
            for index in range(len(proposals))
        )
        with factory.begin() as session:
            ExtractionRunRepository(session).add(extraction_run)
        execution_ids = []
        for inputs in verification_inputs:
            verified = client.post(
                f"/api/tenders/{tender_id}/verification-executions",
                headers=headers,
                json={"inputs": inputs.model_dump(mode="json")},
            )
            assert verified.status_code == 201, verified.text
            assert verified.json()["verification"]["resolution"]["status"] == "resolved"
            assert verified.json()["verification"]["source_match"]["status"] == "unique"
            assert verified.json()["policy"]["reason"] == "amendment_proposal_disallowed", (
                "Amendments require the dedicated explicit resolution decision below."
            )
            execution_id = UUID(verified.json()["id"])
            execution_ids.append(execution_id)
        current_req = next(
            item for item in baseline.requirements if item.name == "minimum quantity"
        )
        if intent == OperationKind.ADD:
            target_id, approved_name = None, "new requirement"
        else:
            target_id, approved_name = current_req.id, None
        reviews = tuple(
            AmendmentReviewDecision(
                id=uuid4(),
                decision=AmendmentReviewKind.ACCEPT,
                tender_id=tender_id,
                source_document_id=verification_inputs[index].source_document_id,
                source_sha256=verification_inputs[index].source_sha256,
                verification_execution_id=execution_ids[index],
                verification_inputs=verification_inputs[index],
                proposal_sha256=proposal_fingerprint(candidate_proposal),
                prior_state=prior_state,
                selected_target_id=target_id,
                approved_addition_name=approved_name,
                rationale="Reviewed proposed change against source.",
                reviewed_at=now,
            )
            for index, candidate_proposal in enumerate(proposals)
        )
        review = reviews[0]
        state_ref = prior_state.model_dump(mode="json")
        if intent != OperationKind.ADD:
            ambiguous = review.model_copy(update={"selected_target_id": uuid4()})
            unresolved = client.post(
                f"/api/tenders/{tender_id}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": state_ref,
                    "source_document_ids": ordered_sources,
                    "decision": ambiguous.model_dump(mode="json"),
                },
            )
            assert unresolved.status_code == 200
            assert unresolved.json()["status"] == "unresolved_target"
        resolved_items = []
        for candidate_review in reviews:
            resolved = client.post(
                f"/api/tenders/{tender_id}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": state_ref,
                    "source_document_ids": ordered_sources,
                    "decision": candidate_review.model_dump(mode="json"),
                },
            )
            assert resolved.status_code == 200, resolved.text
            assert resolved.json()["status"] == "resolved", resolved.text
            resolved_items.append(resolved.json())
            evidence_history.append(
                EvidenceSpan.model_validate_json(json.dumps(resolved.json()["evidence"]))
            )
        accepted = resolved_items[0]["accepted"]
        if order == 1:
            unresolved_history.append(
                UnresolvedOperation(
                    operation=AcceptedAmendmentOperation.model_validate_json(
                        json.dumps(resolved_items[1]["accepted"])
                    ).operation,
                    reason="competing proposal not selected",
                )
            )
        accepted_history.append(
            AcceptedAmendmentOperation.model_validate_json(json.dumps(accepted))
        )
        with Session(engine) as session:
            revision_id = TenderStateRepository(session).revision_map(tender_id, baseline.id)[
                current_req.id
            ]
        preconditions = tuple(
            ApplicationPreconditions(
                prior_state=prior_state,
                operation_id=UUID(item["accepted"]["operation"]["id"]),
                source_document_id=verification_inputs[index].source_document_id,
                source_sha256=verification_inputs[index].source_sha256,
                operation_sha256=item["accepted"]["operation_sha256"],
                target=(
                    TargetExpectation(requirement_id=current_req.id, revision_id=revision_id)
                    if intent != OperationKind.ADD
                    else None
                ),
            )
            for index, item in enumerate(resolved_items)
        )
        apply_body = {
            "expected": state_ref,
            "decisions": [item.model_dump(mode="json") for item in reviews],
            "preconditions": [item.model_dump(mode="json") for item in preconditions],
        }
        if order == 1:
            conflicted = client.post(
                f"/api/tenders/{tender_id}/amendments/apply",
                headers=headers,
                json=apply_body,
            )
            assert conflicted.status_code == 409, conflicted.text
            assert conflicted.json()["status"] == "conflict", conflicted.text
            assert conflicted.json()["conflict_ids"]
            persisted_conflicts = client.get(f"/api/tenders/{tender_id}/conflicts", headers=headers)
            assert persisted_conflicts.status_code == 200
            conflict_id = conflicted.json()["conflict_ids"][0]
            persisted = next(row for row in persisted_conflicts.json() if row["id"] == conflict_id)
            competing_ids = {UUID(item["input_id"]) for item in persisted["snapshot"]["inputs"]}
            expected_ids = {
                UUID(item["operation"]["id"]) for item in (x["accepted"] for x in resolved_items)
            }
            assert competing_ids == expected_ids
            explicit = client.post(
                f"/api/tenders/{tender_id}/conflicts/{conflict_id}/decisions",
                headers=headers,
                json={
                    "review": {
                        "version": "conflict-review-v1",
                        "conflict_id": conflict_id,
                        "action": "accept",
                        "selected_input_id": str(UUID(accepted["operation"]["id"])),
                        "rationale": "Selected the reviewed 12 unit amendment.",
                        "decided_at": now.isoformat(),
                    }
                },
            )
            assert explicit.status_code == 200 and explicit.json()["status"] == "recorded"
            # The conflict decision is explicit and the selected operation is the
            # only one submitted for application after the gate is recorded.
            apply_body = {
                "expected": state_ref,
                "decisions": [reviews[0].model_dump(mode="json")],
                "preconditions": [preconditions[0].model_dump(mode="json")],
            }
        if order == 1:
            original_append = TenderStateRepository.append

            def fail_append(*args, **kwargs):
                raise RuntimeError("injected append failure")

            monkeypatch.setattr(TenderStateRepository, "append", fail_append)
            failed = client.post(
                f"/api/tenders/{tender_id}/amendments/apply", headers=headers, json=apply_body
            )
            monkeypatch.setattr(TenderStateRepository, "append", original_append)
            assert failed.status_code == 500
            unchanged = client.get(f"/api/tenders/{tender_id}/state", headers=headers)
            assert unchanged.json()["version"] == order
            with Session(engine) as session:
                assert (
                    AmendmentRepository(session).get_operation(
                        tender_id, UUID(accepted["operation"]["id"])
                    )
                    is None
                )
        applied = client.post(
            f"/api/tenders/{tender_id}/amendments/apply", headers=headers, json=apply_body
        )
        assert applied.status_code == 200 and applied.json()["status"] == "applied"
        assert accepted["operation"]["source_document_id"] == amendment["id"]
        with Session(engine) as session:
            applied_state = TenderStateRepository(session).get(tender_id)
            assert applied_state is not None
            change = AmendmentRepository(session).get_change(
                tender_id, applied_state.applied_change_ids[0]
            )
            operation = AmendmentRepository(session).get_operation(
                tender_id, UUID(accepted["operation"]["id"])
            )
            assert change is not None and change.source_document_id == UUID(amendment["id"])
            assert operation is not None and operation.source_document_id == UUID(amendment["id"])
        replay = client.post(
            f"/api/tenders/{tender_id}/amendments/apply", headers=headers, json=apply_body
        )
        assert replay.status_code == 200 and replay.json()["status"] == "already_applied"
        state = client.get(f"/api/tenders/{tender_id}/state", headers=headers)
        assert state.status_code == 200
        baseline = TenderState.model_validate_json(state.content)
        prior_state = StateReference(
            id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
        )
    unaffected_requirement = next(
        item for item in baseline.requirements if item.name == "delivery terms"
    )
    with Session(engine) as session:
        unaffected_revision_id = TenderStateRepository(session).revision_map(
            tender_id, baseline.id
        )[unaffected_requirement.id]
    unprocessed_upload = client.post(
        f"/api/tenders/{tender_id}/documents",
        headers=headers,
        files={
            "file": (
                "unprocessed-amendment.pdf",
                pdf_factory(text="Clarification awaiting review."),
                "application/pdf",
            )
        },
        data={"kind": "amendment", "amendment_order": "4"},
    )
    assert unprocessed_upload.status_code == 201, unprocessed_upload.text
    unprocessed_source = unprocessed_upload.json()
    coverage = client.get(f"/api/tenders/{tender_id}/coverage", headers=headers)
    history = client.get(f"/api/tenders/{tender_id}/history", headers=headers)
    replayed_history = client.get(f"/api/tenders/{tender_id}/history", headers=headers)
    assert replayed_history.json() == history.json()
    assert [item["version"] for item in history.json()] == [1, 2, 3, 4]
    assert history.json()[-1]["as_of_order"] == 3
    assert {item["id"] for item in history.json()[1]["requirements"]} == {
        str(baseline_req.id),
        str(unaffected_requirement.id),
    }
    assert (
        next(
            item for item in history.json()[1]["requirements"] if item["id"] == str(baseline_req.id)
        )["value"]["value"]
        == "12 units"
    )
    assert {item["name"] for item in history.json()[2]["requirements"]} == {
        "minimum quantity",
        "new requirement",
        "delivery terms",
    }
    assert {item["name"] for item in history.json()[3]["requirements"]} == {
        "new requirement",
        "delivery terms",
    }
    assert len(coverage.json()) == 5
    assert {item["status"] for item in coverage.json()} == {"unknown"}
    unaffected_value = next(
        item
        for item in history.json()[0]["requirements"]
        if item["id"] == str(unaffected_requirement.id)
    )["value"]
    assert all(
        next(item for item in row["requirements"] if item["id"] == str(unaffected_requirement.id))[
            "value"
        ]
        == unaffected_value
        for row in history.json()
    )

    with Session(engine) as session:
        state_repository = TenderStateRepository(session)
        snapshots = tuple(state_repository.get(tender_id, version) for version in range(1, 5))
        assert all(snapshot is not None for snapshot in snapshots)
        sources = SourceDocumentRepository(session).list_for_tender(tender_id, limit=100)
        changes = tuple(
            AmendmentRepository(session).get_change(tender_id, change_id)
            for snapshot in snapshots[1:]
            for change_id in snapshot.applied_change_ids
        )
        revision_rows = tuple(
            session.scalars(
                select(RequirementRevisionRecord).where(
                    RequirementRevisionRecord.tender_id == tender_id
                )
            )
        )
        revisions = tuple(
            ReplayRevision(
                id=row.id,
                requirement=next(
                    requirement
                    for snapshot in snapshots
                    if snapshot.id == row.introduced_in_state_id
                    for requirement in snapshot.requirements
                    if requirement.id == row.requirement_id
                ),
                introduced_in_state_id=row.introduced_in_state_id,
                source_document_id=row.source_document_id,
            )
            for row in revision_rows
        )
        memberships = tuple(
            RevisionMembership(
                state_id=snapshot.id, requirement_id=requirement_id, revision_id=revision_id
            )
            for snapshot in snapshots
            for requirement_id, revision_id in state_repository.revision_map(
                tender_id, snapshot.id
            ).items()
        )
        evidence_ids = tuple(
            {
                evidence_id
                for snapshot in snapshots
                for requirement in snapshot.requirements
                for evidence_id in requirement.evidence_ids
            }
            | {evidence_id for change in changes for evidence_id in change.evidence_ids}
            | {item.id for item in evidence_history}
        )
        evidence_items = EvidenceRepository(session).list_by_ids(tender_id, evidence_ids)
        parse_rows = tuple(
            session.scalars(
                select(DocumentParseRunRecord).where(
                    DocumentParseRunRecord.source_document_id.in_(parse_runs)
                )
            )
        )
        parse_by_source = {row.source_document_id: row for row in parse_rows}
        processing = tuple(
            DocumentProcessingEvidence(
                source_document_id=source.id,
                processed=source.id in parse_by_source,
                parse_run_id=(
                    parse_by_source[source.id].id if source.id in parse_by_source else None
                ),
                artifact_sha256=(
                    parse_by_source[source.id].artifact_sha256
                    if source.id in parse_by_source
                    else None
                ),
                outcome=(
                    ParsingStatus(parse_by_source[source.id].outcome)
                    if source.id in parse_by_source
                    else None
                ),
                extraction_coverage=(
                    CoverageStatus.INCOMPLETE
                    if source.id == UUID(ordered_sources[1])
                    else CoverageStatus.UNKNOWN
                ),
            )
            for source in sources
        )
    replay = reconstruct_state(
        ReconstructionInputs(
            tender_id=tender_id,
            original_source_document_id=UUID(original["id"]),
            sources=sources,
            snapshots=snapshots,
            operations=tuple(accepted_history),
            unresolved_operations=tuple(unresolved_history),
            changes=changes,
            revisions=revisions,
            memberships=memberships,
            evidence=evidence_items,
            processing=processing,
        )
    )
    assert replay.current_state == snapshots[-1]
    assert replay.complete is False
    replay_coverage = {item.source_document_id: item for item in replay.coverage}
    assert replay_coverage[UUID(unprocessed_source["id"])].status == CoverageStatus.UNKNOWN
    assert replay_coverage[UUID(ordered_sources[1])].status == CoverageStatus.INCOMPLETE
    with Session(engine) as session:
        assert all(
            TenderStateRepository(session).revision_map(tender_id, snapshot.id)[
                unaffected_requirement.id
            ]
            == unaffected_revision_id
            for snapshot in snapshots
        )
