"""A deterministic HTTP-to-PostgreSQL acceptance and baseline workflow."""

import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.db.models import (
    AcceptedFactEvidence,
    AcceptedFactRecord,
    AmendmentAcceptanceRecord,
    AmendmentOperationEvidence,
    AmendmentOperationRecord,
    ChangeEvidence,
    ChangeRecordORM,
    DocumentParseRunRecord,
    EvidenceSpanRecord,
    ExtractionRunRecord,
    RequirementIdentity,
    RequirementRevisionEvidence,
    ReviewDecisionRecord,
    SourceDocumentRecord,
    TenderStateChange,
    TenderStateRecord,
    TenderStateRequirement,
    VerificationExecutionRecord,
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
from app.domain.metadata import (
    MetadataApproval,
    MetadataChoice,
    NormalizationChoice,
    NormalizedSemantics,
    RequirementMetadata,
)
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
    ReconstructionIntegrityError,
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
    resolve_amendment_operation,
)
from app.verification.models import (
    CandidateReference,
    ParseArtifactReference,
    VerificationInputs,
)

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def _tender_write_inventory(session: Session, tender_id: UUID) -> dict[str, tuple[tuple, ...]]:
    """Capture transaction-owned state plus its preexisting authorization lineage."""
    models = (
        TenderStateRecord,
        TenderStateRequirement,
        TenderStateChange,
        RequirementIdentity,
        RequirementRevisionRecord,
        RequirementRevisionEvidence,
        AmendmentOperationRecord,
        AmendmentOperationEvidence,
        AmendmentAcceptanceRecord,
        ChangeRecordORM,
        ChangeEvidence,
        EvidenceSpanRecord,
        AcceptedFactRecord,
        AcceptedFactEvidence,
        SourceDocumentRecord,
        ExtractionRunRecord,
        VerificationExecutionRecord,
        ReviewDecisionRecord,
    )
    inventory = {}
    for model in models:
        columns = tuple(model.__table__.columns)
        tender_filter = (
            model.tender_id == tender_id
            if hasattr(model, "tender_id")
            else model.source_document_id.in_(
                select(SourceDocumentRecord.id).where(SourceDocumentRecord.tender_id == tender_id)
            )
        )
        rows = session.execute(
            select(*columns).where(tender_filter).order_by(*model.__table__.primary_key.columns)
        ).all()
        inventory[model.__tablename__] = tuple(tuple(row) for row in rows)
    return inventory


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
                **(
                    {
                        "metadata_approval": MetadataApproval(
                            category=MetadataChoice(
                                action="approved",
                                value=ProcurementCategory.DATE,
                            ),
                            normalized=NormalizationChoice(
                                action="approved",
                                value=NormalizedSemantics(
                                    status="normalized",
                                    version="procurement-values-v1",
                                    kind="date",
                                    value="2026-06-30",
                                    operator="equal",
                                ),
                            ),
                        ).model_dump(mode="json")
                    }
                    if candidate_index == 1
                    else {}
                ),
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
    baseline_delivery = next(
        item for item in baseline.requirements if item.name == "delivery terms"
    )
    with Session(engine) as session:
        baseline_delivery_metadata = TenderStateRepository(session).revision_metadata_map(
            tender_id, baseline.id
        )[baseline_delivery.id]
    assert baseline_delivery_metadata.category == ProcurementCategory.DATE
    assert baseline_delivery_metadata.normalized == NormalizedSemantics(
        status="normalized",
        version="procurement-values-v1",
        kind="date",
        value="2026-06-30",
        operator="equal",
    )
    baseline_normalization_choice = NormalizationChoice(
        action="approved", value=baseline_delivery_metadata.normalized
    )
    assert baseline_delivery_metadata.normalized_decision_id == UUID(
        baseline_acceptances[1]["decision_id"]
    )
    assert (
        baseline_delivery_metadata.normalized_content_sha256
        == hashlib.sha256(
            canonical_artifact_bytes(baseline_normalization_choice.model_dump(mode="json"))
        ).hexdigest()
    )
    assert (
        baseline_delivery_metadata.category_decision_id
        == baseline_delivery_metadata.normalized_decision_id
    )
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
                "14 units",
                None,
                "The minimum quantity requirement is removed.",
            ),
        ),
        start=1,
    ):
        if order == 2:
            page_text = "A new requirement is 5 projects. Minimum quantity is now 14 units."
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
        if order == 2:
            proposals = (
                proposal,
                AmendmentProposal(
                    intent=OperationKind.UPDATE,
                    category=ProcurementCategory.MANDATORY_REQUIREMENT,
                    target_description="minimum quantity",
                    previous_value="12 units",
                    proposed_value="14 units",
                    evidence=(CandidateEvidenceReference(page_number=1, quote=quote),),
                ),
                AmendmentProposal(
                    intent=OperationKind.UPDATE,
                    category=ProcurementCategory.MANDATORY_REQUIREMENT,
                    target_description="minimum quantity",
                    previous_value="12 units",
                    proposed_value="12 units",
                    evidence=(CandidateEvidenceReference(page_number=1, quote=quote),),
                ),
            )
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
        approved_name = "new requirement" if intent == OperationKind.ADD else None
        reviews = tuple(
            AmendmentReviewDecision(
                version=(
                    "amendment-review-v2"
                    if (order == 1 and index == 0) or (order == 2 and index in {0, 2})
                    else "amendment-review-v1"
                ),
                id=uuid4(),
                decision=AmendmentReviewKind.ACCEPT,
                tender_id=tender_id,
                source_document_id=verification_inputs[index].source_document_id,
                source_sha256=verification_inputs[index].source_sha256,
                verification_execution_id=execution_ids[index],
                verification_inputs=verification_inputs[index],
                proposal_sha256=proposal_fingerprint(candidate_proposal),
                prior_state=prior_state,
                selected_target_id=(
                    current_req.id if candidate_proposal.intent != OperationKind.ADD else None
                ),
                approved_addition_name=(
                    approved_name if candidate_proposal.intent == OperationKind.ADD else None
                ),
                rationale="Reviewed proposed change against source.",
                reviewed_at=now,
                metadata_approval=(
                    MetadataApproval(
                        category=(
                            MetadataChoice(action="unknown")
                            if order == 1 and index == 0
                            else MetadataChoice(action="inherit")
                            if order == 2 and index == 2
                            else MetadataChoice(
                                action="approved",
                                value=ProcurementCategory.MANDATORY_REQUIREMENT,
                            )
                        ),
                        normalized=NormalizationChoice(
                            action="inherit" if order == 2 and index == 2 else "unknown"
                        ),
                    )
                    if (order == 1 and index == 0) or (order == 2 and index in {0, 2})
                    else None
                ),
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
        if order == 2:
            inherited = RequirementMetadata.model_validate_json(
                json.dumps(resolved_items[2]["accepted"]["metadata"])
            )
            with Session(engine) as session:
                prior_revision_id = TenderStateRepository(session).revision_map(
                    tender_id, prior_state.id
                )[current_req.id]
                prior_metadata = TenderStateRepository(session).revision_metadata_map(
                    tender_id, prior_state.id
                )[current_req.id]
            assert inherited.inherited_from_revision_id == prior_revision_id
            assert inherited.category_decision_id == prior_metadata.category_decision_id
            assert inherited.normalized_decision_id == prior_metadata.normalized_decision_id
            assert inherited.normalized == prior_metadata.normalized
        if order == 1:
            unresolved_history.append(
                UnresolvedOperation(
                    operation=AcceptedAmendmentOperation.model_validate_json(
                        json.dumps(resolved_items[1]["accepted"])
                    ).operation,
                    reason="competing proposal not selected",
                )
            )
        accepted_history.extend(
            AcceptedAmendmentOperation.model_validate_json(json.dumps(item["accepted"]))
            for index, item in enumerate(resolved_items)
            if order != 2 or index == 0
        )
        with Session(engine) as session:
            revision_id = TenderStateRepository(session).revision_map(tender_id, prior_state.id)[
                current_req.id
            ]
            if order == 3:
                removed_revision_id = revision_id
                removed_revision_metadata = TenderStateRepository(session).revision_metadata_map(
                    tender_id, prior_state.id
                )[current_req.id]
        preconditions = tuple(
            ApplicationPreconditions(
                prior_state=prior_state,
                operation_id=UUID(item["accepted"]["operation"]["id"]),
                source_document_id=verification_inputs[index].source_document_id,
                source_sha256=verification_inputs[index].source_sha256,
                operation_sha256=item["accepted"]["operation_sha256"],
                operation_version=item["accepted"]["operation_version"],
                target=(
                    TargetExpectation(requirement_id=current_req.id, revision_id=revision_id)
                    if item["accepted"]["operation"]["kind"] != OperationKind.ADD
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
        if order == 2:
            wrong_inputs = reviews[1].verification_inputs.model_copy(
                update={"extraction_artifact_sha256": "f" * 64}
            )
            invalid_decisions = (
                reviews[1].model_copy(
                    update={
                        "prior_state": StateReference(
                            id=prior_state.id,
                            version=prior_state.version - 1,
                            as_of_order=prior_state.as_of_order,
                        )
                    }
                ),
                reviews[1].model_copy(
                    update={
                        "source_sha256": "f" * 64,
                        "verification_inputs": reviews[1].verification_inputs.model_copy(
                            update={"source_sha256": "f" * 64}
                        ),
                    }
                ),
                reviews[1].model_copy(update={"verification_inputs": wrong_inputs}),
                reviews[1].model_copy(update={"proposal_sha256": "f" * 64}),
                reviews[1].model_copy(update={"verification_execution_id": uuid4()}),
            )
            for invalid_decision in invalid_decisions:
                invalid = client.post(
                    f"/api/tenders/{tender_id}/amendments/resolve",
                    headers=headers,
                    json={
                        "prior_state": state_ref,
                        "source_document_ids": ordered_sources,
                        "decision": invalid_decision.model_dump(mode="json"),
                    },
                )
                assert invalid.status_code == 409, invalid.text

            with Session(engine) as session:
                before_state = TenderStateRepository(session).get(tender_id)
                before_membership = TenderStateRepository(session).revision_map(
                    tender_id, prior_state.id
                )
                before_metadata = TenderStateRepository(session).revision_metadata_map(
                    tender_id, prior_state.id
                )
                count_models = (
                    TenderStateRecord,
                    TenderStateRequirement,
                    RequirementRevisionRecord,
                    AmendmentOperationRecord,
                    AmendmentAcceptanceRecord,
                    EvidenceSpanRecord,
                    RequirementRevisionEvidence,
                    ChangeRecordORM,
                )
                before_counts = tuple(
                    session.scalar(
                        select(func.count()).select_from(model).where(model.tender_id == tender_id)
                    )
                    for model in count_models
                )
            rejected = client.post(
                f"/api/tenders/{tender_id}/amendments/apply",
                headers=headers,
                json={
                    "expected": state_ref,
                    "decisions": [reviews[1].model_dump(mode="json")],
                    "preconditions": [
                        preconditions[1]
                        .model_copy(update={"operation_sha256": "f" * 64})
                        .model_dump(mode="json")
                    ],
                },
            )
            assert rejected.status_code == 409, rejected.text
            assert rejected.json()["reason_code"] == "operation_identity_mismatch", rejected.text
            rejected = client.post(
                f"/api/tenders/{tender_id}/amendments/apply",
                headers=headers,
                json={
                    "expected": state_ref,
                    "decisions": [reviews[1].model_dump(mode="json")],
                    "preconditions": [preconditions[1].model_dump(mode="json")],
                },
            )
            assert rejected.status_code == 409, rejected.text
            assert rejected.json()["status"] == "precondition_failed", rejected.text
            assert rejected.json()["reason_code"] == "metadata_decision_required", rejected.text
            with Session(engine) as session:
                state_repository = TenderStateRepository(session)
                after_state = state_repository.get(tender_id)
                assert after_state == before_state
                assert state_repository.revision_map(tender_id, prior_state.id) == before_membership
                assert (
                    state_repository.revision_metadata_map(tender_id, prior_state.id)
                    == before_metadata
                )
                after_counts = tuple(
                    session.scalar(
                        select(func.count()).select_from(model).where(model.tender_id == tender_id)
                    )
                    for model in count_models
                )
                assert after_counts == before_counts

            stale_normalization = reviews[1].model_copy(
                update={
                    "id": uuid4(),
                    "version": "amendment-review-v2",
                    "metadata_approval": MetadataApproval(
                        category=MetadataChoice(
                            action="approved",
                            value=ProcurementCategory.MANDATORY_REQUIREMENT,
                        ),
                        normalized=NormalizationChoice(action="inherit"),
                    ),
                }
            )
            stale = client.post(
                f"/api/tenders/{tender_id}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": state_ref,
                    "source_document_ids": ordered_sources,
                    "decision": stale_normalization.model_dump(mode="json"),
                },
            )
            assert stale.status_code == 409, stale.text

            corrected_review = reviews[1].model_copy(
                update={
                    "id": uuid4(),
                    "version": "amendment-review-v2",
                    "metadata_approval": MetadataApproval(
                        category=MetadataChoice(
                            action="approved",
                            value=ProcurementCategory.MANDATORY_REQUIREMENT,
                        ),
                        normalized=NormalizationChoice(
                            action="approved",
                            value=NormalizedSemantics(
                                status="normalized",
                                version="procurement-values-v1",
                                kind="quantity",
                                value="14",
                                operator="equal",
                                unit="units",
                            ),
                        ),
                    ),
                }
            )
            corrected = client.post(
                f"/api/tenders/{tender_id}/amendments/resolve",
                headers=headers,
                json={
                    "prior_state": state_ref,
                    "source_document_ids": ordered_sources,
                    "decision": corrected_review.model_dump(mode="json"),
                },
            )
            assert corrected.status_code == 200, corrected.text
            assert corrected.json()["status"] == "resolved", corrected.text
            corrected_accepted = AcceptedAmendmentOperation.model_validate_json(
                json.dumps(corrected.json()["accepted"])
            )
            metadata_decision_mismatches = (
                corrected_review.model_copy(
                    update={
                        "source_sha256": "f" * 64,
                        "verification_inputs": corrected_review.verification_inputs.model_copy(
                            update={"source_sha256": "f" * 64}
                        ),
                    }
                ),
                corrected_review.model_copy(
                    update={
                        "verification_inputs": corrected_review.verification_inputs.model_copy(
                            update={"extraction_artifact_sha256": "e" * 64}
                        )
                    }
                ),
                corrected_review.model_copy(
                    update={
                        "verification_inputs": corrected_review.verification_inputs.model_copy(
                            update={
                                "candidate": (
                                    corrected_review.verification_inputs.candidate.model_copy(
                                        update={"candidate_index": 0}
                                    )
                                )
                            }
                        )
                    }
                ),
                corrected_review.model_copy(update={"proposal_sha256": "d" * 64}),
                corrected_review.model_copy(update={"tender_id": uuid4()}),
            )
            with Session(engine) as session:
                before_resolve_mismatches = _tender_write_inventory(session, tender_id)
            for mismatched_review in metadata_decision_mismatches:
                mismatch_response = client.post(
                    f"/api/tenders/{tender_id}/amendments/resolve",
                    headers=headers,
                    json={
                        "prior_state": state_ref,
                        "source_document_ids": ordered_sources,
                        "decision": mismatched_review.model_dump(mode="json"),
                    },
                )
                assert mismatch_response.status_code == 409, mismatch_response.text
            with Session(engine) as session:
                assert _tender_write_inventory(session, tender_id) == before_resolve_mismatches
            accepted_history.append(corrected_accepted)
            evidence_history.append(
                EvidenceSpan.model_validate_json(json.dumps(corrected.json()["evidence"]))
            )
            corrected_precondition = ApplicationPreconditions(
                prior_state=prior_state,
                operation_id=corrected_accepted.operation.id,
                source_document_id=corrected_accepted.operation.source_document_id,
                source_sha256=corrected_accepted.source_sha256,
                operation_sha256=corrected_accepted.operation_sha256,
                operation_version=corrected_accepted.operation_version,
                target=preconditions[1].target,
            )
            changed_normalized_review = corrected_review.model_copy(
                update={
                    "id": uuid4(),
                    "metadata_approval": MetadataApproval(
                        category=corrected_review.metadata_approval.category,
                        normalized=NormalizationChoice(
                            action="approved",
                            value=NormalizedSemantics(
                                status="normalized",
                                version="procurement-values-v1",
                                kind="quantity",
                                value="15",
                                operator="equal",
                                unit="units",
                            ),
                        ),
                    ),
                }
            )
            with Session(engine) as session:
                before_changed_decision = _tender_write_inventory(session, tender_id)
            changed_decision_response = client.post(
                f"/api/tenders/{tender_id}/amendments/apply",
                headers=headers,
                json={
                    "expected": state_ref,
                    "decisions": [changed_normalized_review.model_dump(mode="json")],
                    "preconditions": [corrected_precondition.model_dump(mode="json")],
                },
            )
            assert changed_decision_response.status_code == 409, changed_decision_response.text
            with Session(engine) as session:
                assert _tender_write_inventory(session, tender_id) == before_changed_decision
            changed_content_approval = corrected_review.metadata_approval.model_copy(
                update={
                    "normalized": NormalizationChoice(
                        action="approved",
                        value=corrected_review.metadata_approval.normalized.value.model_copy(
                            update={"value": "16"}
                        ),
                    )
                }
            )
            changed_content_same_decision = corrected_review.model_copy(
                update={"metadata_approval": changed_content_approval}
            )
            assert changed_content_same_decision.id == corrected_review.id
            assert (
                changed_content_same_decision.verification_inputs
                == corrected_review.verification_inputs
            )
            assert changed_content_same_decision.proposal_sha256 == corrected_review.proposal_sha256
            assert (
                changed_content_same_decision.model_copy(
                    update={"metadata_approval": corrected_review.metadata_approval}
                )
                == corrected_review
            )
            with Session(engine) as session:
                before_changed_content = _tender_write_inventory(session, tender_id)
            changed_content_response = client.post(
                f"/api/tenders/{tender_id}/amendments/apply",
                headers=headers,
                json={
                    "expected": state_ref,
                    "decisions": [changed_content_same_decision.model_dump(mode="json")],
                    "preconditions": [corrected_precondition.model_dump(mode="json")],
                },
            )
            assert changed_content_response.status_code == 409, changed_content_response.text
            assert changed_content_response.json()["reason_code"] == "operation_identity_mismatch"
            with Session(engine) as session:
                assert _tender_write_inventory(session, tender_id) == before_changed_content
            apply_body = {
                "expected": state_ref,
                "decisions": [
                    reviews[0].model_dump(mode="json"),
                    corrected_review.model_dump(mode="json"),
                ],
                "preconditions": [
                    preconditions[0].model_dump(mode="json"),
                    corrected_precondition.model_dump(mode="json"),
                ],
            }
        if order == 1:
            original_append = TenderStateRepository.append
            with Session(engine) as session:
                before_failed_append = _tender_write_inventory(session, tender_id)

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
                assert _tender_write_inventory(session, tender_id) == before_failed_append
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
            if accepted["operation_version"] == "2":
                changed_requirement_id = UUID(
                    accepted["operation"].get("target_requirement_id")
                    or accepted["operation"]["requirement"]["id"]
                )
                revision_id = TenderStateRepository(session).revision_map(
                    tender_id, applied_state.id
                )[changed_requirement_id]
                revision = session.get(RequirementRevisionRecord, revision_id)
                assert revision is not None and revision.approved_metadata is not None
                metadata = RequirementMetadata.model_validate_json(
                    json.dumps(revision.approved_metadata)
                )
                assert metadata.category == (
                    ProcurementCategory.MANDATORY_REQUIREMENT
                    if accepted["operation"]["kind"] == OperationKind.ADD
                    else None
                )
                assert metadata.normalized.status == "unknown"
                assert metadata.category_decision_id == review.id
                assert metadata.normalized_decision_id == review.id
            if order == 2:
                corrected_revision_id = TenderStateRepository(session).revision_map(
                    tender_id, applied_state.id
                )[baseline_req.id]
                corrected_revision = session.get(RequirementRevisionRecord, corrected_revision_id)
                assert corrected_revision is not None
                corrected_metadata = RequirementMetadata.model_validate_json(
                    json.dumps(corrected_revision.approved_metadata)
                )
                assert corrected_metadata == corrected_accepted.metadata
                assert corrected_metadata.normalized == NormalizedSemantics(
                    status="normalized",
                    version="procurement-values-v1",
                    kind="quantity",
                    value="14",
                    operator="equal",
                    unit="units",
                )
                assert corrected_metadata.normalized_decision_id == corrected_review.id
                assert (
                    corrected_metadata.normalized_content_sha256
                    == hashlib.sha256(
                        canonical_artifact_bytes(
                            corrected_review.metadata_approval.normalized.model_dump(mode="json")
                        )
                    ).hexdigest()
                )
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
    # Exercise inheritance as an isolated persisted operation after the existing
    # conflict/replay sequence. The new requirement from order 2 keeps its raw value.
    inherited_requirement = next(
        item for item in baseline.requirements if item.name == "new requirement"
    )
    inherited_prior_state_id = prior_state.id
    with Session(engine) as session:
        state_repository = TenderStateRepository(session)
        inherited_prior_revision_id = state_repository.revision_map(tender_id, prior_state.id)[
            inherited_requirement.id
        ]
        inherited_prior_metadata = state_repository.revision_metadata_map(
            tender_id, prior_state.id
        )[inherited_requirement.id]
        prior_revision_before = session.get(RequirementRevisionRecord, inherited_prior_revision_id)
        assert prior_revision_before is not None
        prior_revision_identity = (
            prior_revision_before.requirement_id,
            prior_revision_before.introduced_in_state_id,
            prior_revision_before.source_document_id,
            prior_revision_before.name,
            prior_revision_before.value,
            prior_revision_before.approved_metadata,
        )
        prior_revision_evidence_ids = tuple(
            session.scalars(
                select(RequirementRevisionEvidence.evidence_id).where(
                    RequirementRevisionEvidence.revision_id == inherited_prior_revision_id
                )
            )
        )
    inheritance_text = "The new requirement remains 5 projects."
    inheritance_upload = client.post(
        f"/api/tenders/{tender_id}/documents",
        headers=headers,
        files={
            "file": (
                "amendment-4.pdf",
                pdf_factory(text=inheritance_text),
                "application/pdf",
            )
        },
        data={"kind": "amendment", "amendment_order": "4"},
    )
    assert inheritance_upload.status_code == 201, inheritance_upload.text
    inheritance_source = inheritance_upload.json()
    ordered_sources.append(inheritance_source["id"])
    inheritance_parse = client.post(
        f"/api/documents/{inheritance_source['id']}/parse-runs", headers=headers
    )
    assert inheritance_parse.status_code == 201, inheritance_parse.text
    parse_runs[UUID(inheritance_source["id"])] = inheritance_parse.json()
    from app.extraction.models import AmendmentDocumentExtraction, AmendmentProposal

    inheritance_proposal = AmendmentProposal(
        intent=OperationKind.UPDATE,
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        target_description="new requirement",
        previous_value="5 projects",
        proposed_value="5 projects",
        evidence=(CandidateEvidenceReference(page_number=1, quote=inheritance_text),),
    )
    inheritance_output = AmendmentDocumentExtraction(proposals=(inheritance_proposal,))
    inheritance_normalized = normalize_extraction(
        inheritance_output,
        source_document_id=UUID(inheritance_source["id"]),
        source_sha256=inheritance_source["content_sha256"],
    )
    inheritance_artifact = {
        "schema_version": "1",
        "output": inheritance_output.model_dump(mode="json"),
        "normalization": json.loads(json.dumps(inheritance_normalized, default=_json_value)),
    }
    inheritance_artifact_bytes = canonical_artifact_bytes(inheritance_artifact)
    inheritance_blob = storage.store(
        BytesIO(inheritance_artifact_bytes), max_bytes=len(inheritance_artifact_bytes)
    )
    inheritance_run = ExtractionRun(
        id=uuid4(),
        source_document_id=UUID(inheritance_source["id"]),
        source_sha256=inheritance_source["content_sha256"],
        configuration={
            "document_kind": "amendment",
            "strategy": "native_pdf",
            "input_fingerprint": inheritance_source["content_sha256"],
            "normalization_version": inheritance_normalized.version,
            "artifact_sha256": inheritance_blob.sha256,
            "artifact_size_bytes": inheritance_blob.size_bytes,
        },
        outcome="success",
        result_artifact=inheritance_artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    with factory.begin() as session:
        ExtractionRunRepository(session).add(inheritance_run)
    inheritance_inputs = VerificationInputs(
        extraction_run_id=inheritance_run.id,
        extraction_artifact_sha256=inheritance_blob.sha256,
        document_kind="amendment",
        candidate=CandidateReference(collection="proposals", candidate_index=0, evidence_index=0),
        source_document_id=UUID(inheritance_source["id"]),
        source_sha256=inheritance_source["content_sha256"],
        parse_artifact=ParseArtifactReference(
            run_id=UUID(inheritance_parse.json()["id"]),
            artifact_sha256=inheritance_parse.json()["artifact_sha256"],
        ),
    )
    inheritance_verified = client.post(
        f"/api/tenders/{tender_id}/verification-executions",
        headers=headers,
        json={"inputs": inheritance_inputs.model_dump(mode="json")},
    )
    assert inheritance_verified.status_code == 201, inheritance_verified.text
    inheritance_review = AmendmentReviewDecision(
        version="amendment-review-v2",
        id=uuid4(),
        decision=AmendmentReviewKind.ACCEPT,
        tender_id=tender_id,
        source_document_id=inheritance_inputs.source_document_id,
        source_sha256=inheritance_inputs.source_sha256,
        verification_execution_id=UUID(inheritance_verified.json()["id"]),
        verification_inputs=inheritance_inputs,
        proposal_sha256=proposal_fingerprint(inheritance_proposal),
        prior_state=prior_state,
        selected_target_id=inherited_requirement.id,
        rationale="Confirmed unchanged requirement and inherited its prior metadata approval.",
        reviewed_at=now,
        metadata_approval=MetadataApproval(
            category=MetadataChoice(action="inherit"),
            normalized=NormalizationChoice(action="inherit"),
        ),
    )
    inheritance_resolved = client.post(
        f"/api/tenders/{tender_id}/amendments/resolve",
        headers=headers,
        json={
            "prior_state": prior_state.model_dump(mode="json"),
            "source_document_ids": ordered_sources,
            "decision": inheritance_review.model_dump(mode="json"),
        },
    )
    assert inheritance_resolved.status_code == 200, inheritance_resolved.text
    inheritance_accepted = AcceptedAmendmentOperation.model_validate_json(
        json.dumps(inheritance_resolved.json()["accepted"])
    )
    assert inheritance_accepted.metadata is not None
    assert inheritance_accepted.metadata.inherited_from_revision_id == inherited_prior_revision_id
    assert inheritance_accepted.metadata.category == inherited_prior_metadata.category
    assert inheritance_accepted.metadata.normalized == inherited_prior_metadata.normalized
    assert (
        inheritance_accepted.metadata.category_decision_id
        == inherited_prior_metadata.category_decision_id
    )
    assert (
        inheritance_accepted.metadata.normalized_decision_id
        == inherited_prior_metadata.normalized_decision_id
    )
    inheritance_operation = inheritance_accepted.operation
    inheritance_precondition = ApplicationPreconditions(
        prior_state=prior_state,
        operation_id=inheritance_operation.id,
        source_document_id=inheritance_inputs.source_document_id,
        source_sha256=inheritance_inputs.source_sha256,
        operation_sha256=inheritance_accepted.operation_sha256,
        operation_version=inheritance_accepted.operation_version,
        target=TargetExpectation(
            requirement_id=inherited_requirement.id,
            revision_id=inherited_prior_revision_id,
        ),
    )
    inheritance_apply_body = {
        "expected": prior_state.model_dump(mode="json"),
        "decisions": [inheritance_review.model_dump(mode="json")],
        "preconditions": [inheritance_precondition.model_dump(mode="json")],
    }
    inheritance_applied = client.post(
        f"/api/tenders/{tender_id}/amendments/apply",
        headers=headers,
        json=inheritance_apply_body,
    )
    assert inheritance_applied.status_code == 200, inheritance_applied.text
    assert inheritance_applied.json()["status"] == "applied"
    inheritance_replay = client.post(
        f"/api/tenders/{tender_id}/amendments/apply",
        headers=headers,
        json=inheritance_apply_body,
    )
    assert inheritance_replay.status_code == 200, inheritance_replay.text
    assert inheritance_replay.json()["status"] == "already_applied"
    inheritance_state_response = client.get(f"/api/tenders/{tender_id}/state", headers=headers)
    assert inheritance_state_response.status_code == 200
    baseline = TenderState.model_validate_json(inheritance_state_response.content)
    prior_state = StateReference(id=baseline.id, version=baseline.version, as_of_order=4)
    accepted_history.append(inheritance_accepted)
    evidence_history.append(
        EvidenceSpan.model_validate_json(json.dumps(inheritance_resolved.json()["evidence"]))
    )
    with Session(engine) as session:
        repository = TenderStateRepository(session)
        persisted_revision_id = repository.revision_map(tender_id, baseline.id)[
            inherited_requirement.id
        ]
        persisted_metadata = repository.revision_metadata_map(tender_id, baseline.id)[
            inherited_requirement.id
        ]
        prior_revision_after = session.get(RequirementRevisionRecord, inherited_prior_revision_id)
        assert persisted_revision_id != inherited_prior_revision_id
        assert persisted_metadata == inheritance_accepted.metadata
        assert prior_revision_after is not None
        assert (
            prior_revision_after.requirement_id,
            prior_revision_after.introduced_in_state_id,
            prior_revision_after.source_document_id,
            prior_revision_after.name,
            prior_revision_after.value,
            prior_revision_after.approved_metadata,
        ) == prior_revision_identity
        assert prior_revision_after.approved_metadata == inherited_prior_metadata.model_dump(
            mode="json"
        )
        persisted_requirement = next(
            item for item in baseline.requirements if item.id == inherited_requirement.id
        )
        assert persisted_requirement.value == inherited_requirement.value
        assert (
            repository.revision_map(tender_id, inherited_prior_state_id)[inherited_requirement.id]
            == inherited_prior_revision_id
        )
        assert (
            tuple(
                session.scalars(
                    select(RequirementRevisionEvidence.evidence_id).where(
                        RequirementRevisionEvidence.revision_id == inherited_prior_revision_id
                    )
                )
            )
            == prior_revision_evidence_ids
        )
    correction_prior_state = prior_state
    correction_prior_requirement = next(
        item for item in baseline.requirements if item.id == inherited_requirement.id
    )
    correction_prior_revision_id = persisted_revision_id
    correction_prior_metadata = persisted_metadata
    with Session(engine) as session:
        correction_prior_revision = session.get(
            RequirementRevisionRecord, correction_prior_revision_id
        )
        assert correction_prior_revision is not None
        correction_prior_revision_identity = (
            correction_prior_revision.requirement_id,
            correction_prior_revision.introduced_in_state_id,
            correction_prior_revision.source_document_id,
            correction_prior_revision.name,
            correction_prior_revision.value,
            correction_prior_revision.approved_metadata,
        )
        correction_prior_evidence_ids = tuple(
            session.scalars(
                select(RequirementRevisionEvidence.evidence_id).where(
                    RequirementRevisionEvidence.revision_id == correction_prior_revision_id
                )
            )
        )

    correction_text = "The new requirement is an eligibility requirement; it remains 5 projects."
    correction_upload = client.post(
        f"/api/tenders/{tender_id}/documents",
        headers=headers,
        files={
            "file": (
                "amendment-5.pdf",
                pdf_factory(text=correction_text),
                "application/pdf",
            )
        },
        data={"kind": "amendment", "amendment_order": "5"},
    )
    assert correction_upload.status_code == 201, correction_upload.text
    correction_source = correction_upload.json()
    ordered_sources.append(correction_source["id"])
    correction_parse = client.post(
        f"/api/documents/{correction_source['id']}/parse-runs", headers=headers
    )
    assert correction_parse.status_code == 201, correction_parse.text
    parse_runs[UUID(correction_source["id"])] = correction_parse.json()
    correction_proposal = AmendmentProposal(
        intent=OperationKind.UPDATE,
        category=ProcurementCategory.ELIGIBILITY,
        target_description="new requirement",
        previous_value="5 projects",
        proposed_value="5 projects",
        evidence=(CandidateEvidenceReference(page_number=1, quote=correction_text),),
    )
    correction_output = AmendmentDocumentExtraction(proposals=(correction_proposal,))
    correction_normalized = normalize_extraction(
        correction_output,
        source_document_id=UUID(correction_source["id"]),
        source_sha256=correction_source["content_sha256"],
    )
    correction_artifact = {
        "schema_version": "1",
        "output": correction_output.model_dump(mode="json"),
        "normalization": json.loads(json.dumps(correction_normalized, default=_json_value)),
    }
    correction_artifact_bytes = canonical_artifact_bytes(correction_artifact)
    correction_blob = storage.store(
        BytesIO(correction_artifact_bytes), max_bytes=len(correction_artifact_bytes)
    )
    correction_run = ExtractionRun(
        id=uuid4(),
        source_document_id=UUID(correction_source["id"]),
        source_sha256=correction_source["content_sha256"],
        configuration={
            "document_kind": "amendment",
            "strategy": "native_pdf",
            "input_fingerprint": correction_source["content_sha256"],
            "normalization_version": correction_normalized.version,
            "artifact_sha256": correction_blob.sha256,
            "artifact_size_bytes": correction_blob.size_bytes,
        },
        outcome="success",
        result_artifact=correction_artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    with factory.begin() as session:
        ExtractionRunRepository(session).add(correction_run)
    correction_inputs = VerificationInputs(
        extraction_run_id=correction_run.id,
        extraction_artifact_sha256=correction_blob.sha256,
        document_kind="amendment",
        candidate=CandidateReference(collection="proposals", candidate_index=0, evidence_index=0),
        source_document_id=UUID(correction_source["id"]),
        source_sha256=correction_source["content_sha256"],
        parse_artifact=ParseArtifactReference(
            run_id=UUID(correction_parse.json()["id"]),
            artifact_sha256=correction_parse.json()["artifact_sha256"],
        ),
    )
    correction_verified = client.post(
        f"/api/tenders/{tender_id}/verification-executions",
        headers=headers,
        json={"inputs": correction_inputs.model_dump(mode="json")},
    )
    assert correction_verified.status_code == 201, correction_verified.text
    correction_review = AmendmentReviewDecision(
        version="amendment-review-v2",
        id=uuid4(),
        decision=AmendmentReviewKind.ACCEPT,
        tender_id=tender_id,
        source_document_id=correction_inputs.source_document_id,
        source_sha256=correction_inputs.source_sha256,
        verification_execution_id=UUID(correction_verified.json()["id"]),
        verification_inputs=correction_inputs,
        proposal_sha256=proposal_fingerprint(correction_proposal),
        prior_state=correction_prior_state,
        selected_target_id=inherited_requirement.id,
        rationale="Corrected the category while explicitly inheriting normalized semantics.",
        reviewed_at=now,
        metadata_approval=MetadataApproval(
            category=MetadataChoice(action="approved", value=ProcurementCategory.ELIGIBILITY),
            normalized=NormalizationChoice(action="inherit"),
        ),
    )
    correction_resolved = client.post(
        f"/api/tenders/{tender_id}/amendments/resolve",
        headers=headers,
        json={
            "prior_state": correction_prior_state.model_dump(mode="json"),
            "source_document_ids": ordered_sources,
            "decision": correction_review.model_dump(mode="json"),
        },
    )
    assert correction_resolved.status_code == 200, correction_resolved.text
    correction_accepted = AcceptedAmendmentOperation.model_validate_json(
        json.dumps(correction_resolved.json()["accepted"])
    )
    correction_metadata = correction_accepted.metadata
    assert correction_metadata is not None
    assert correction_metadata.category == ProcurementCategory.ELIGIBILITY
    assert correction_metadata.category_decision_id == correction_review.id
    assert (
        correction_metadata.category_content_sha256
        == hashlib.sha256(
            canonical_artifact_bytes(
                correction_review.metadata_approval.category.model_dump(mode="json")
            )
        ).hexdigest()
    )
    assert correction_metadata.normalized == correction_prior_metadata.normalized
    assert correction_metadata.normalized_decision_id == (
        correction_prior_metadata.normalized_decision_id
    )
    assert correction_metadata.normalized_content_sha256 == (
        correction_prior_metadata.normalized_content_sha256
    )
    assert correction_metadata.inherited_from_revision_id == correction_prior_revision_id
    assert correction_metadata.category_content_sha256 is not None
    correction_precondition = ApplicationPreconditions(
        prior_state=correction_prior_state,
        operation_id=correction_accepted.operation.id,
        source_document_id=correction_accepted.operation.source_document_id,
        source_sha256=correction_accepted.source_sha256,
        operation_sha256=correction_accepted.operation_sha256,
        operation_version=correction_accepted.operation_version,
        target=TargetExpectation(
            requirement_id=inherited_requirement.id,
            revision_id=correction_prior_revision_id,
        ),
    )
    correction_apply_body = {
        "expected": correction_prior_state.model_dump(mode="json"),
        "decisions": [correction_review.model_dump(mode="json")],
        "preconditions": [correction_precondition.model_dump(mode="json")],
    }
    correction_applied = client.post(
        f"/api/tenders/{tender_id}/amendments/apply",
        headers=headers,
        json=correction_apply_body,
    )
    assert correction_applied.status_code == 200, correction_applied.text
    assert correction_applied.json()["status"] == "applied"
    correction_state_response = client.get(f"/api/tenders/{tender_id}/state", headers=headers)
    assert correction_state_response.status_code == 200
    baseline = TenderState.model_validate_json(correction_state_response.content)
    prior_state = StateReference(id=baseline.id, version=baseline.version, as_of_order=5)
    accepted_history.append(correction_accepted)
    evidence_history.append(
        EvidenceSpan.model_validate_json(json.dumps(correction_resolved.json()["evidence"]))
    )
    with Session(engine) as session:
        repository = TenderStateRepository(session)
        corrected_revision_id = repository.revision_map(tender_id, baseline.id)[
            inherited_requirement.id
        ]
        corrected_metadata = repository.revision_metadata_map(tender_id, baseline.id)[
            inherited_requirement.id
        ]
        old_revision_after = session.get(RequirementRevisionRecord, correction_prior_revision_id)
        assert corrected_revision_id != correction_prior_revision_id
        assert corrected_metadata == correction_metadata
        assert old_revision_after is not None
        assert (
            old_revision_after.requirement_id,
            old_revision_after.introduced_in_state_id,
            old_revision_after.source_document_id,
            old_revision_after.name,
            old_revision_after.value,
            old_revision_after.approved_metadata,
        ) == correction_prior_revision_identity
        assert (
            tuple(
                session.scalars(
                    select(RequirementRevisionEvidence.evidence_id).where(
                        RequirementRevisionEvidence.revision_id == correction_prior_revision_id
                    )
                )
            )
            == correction_prior_evidence_ids
        )
        corrected_requirement = next(
            item for item in baseline.requirements if item.id == inherited_requirement.id
        )
        assert corrected_requirement.value == correction_prior_requirement.value
        persisted_operation = AmendmentRepository(session).get_operation(
            tender_id, correction_accepted.operation.id
        )
        acceptance = session.scalar(
            select(AmendmentAcceptanceRecord).where(
                AmendmentAcceptanceRecord.tender_id == tender_id,
                AmendmentAcceptanceRecord.operation_id == correction_accepted.operation.id,
            )
        )
        assert persisted_operation == correction_accepted.operation
        assert acceptance is not None
        assert acceptance.operation_sha256 == correction_accepted.operation_sha256
        assert acceptance.decision_id == correction_review.id
        assert acceptance.decision_snapshot["metadata_approval"]["category"]["value"] == (
            ProcurementCategory.ELIGIBILITY.value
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
        data={"kind": "amendment", "amendment_order": "6"},
    )
    assert unprocessed_upload.status_code == 201, unprocessed_upload.text
    unprocessed_source = unprocessed_upload.json()
    coverage = client.get(f"/api/tenders/{tender_id}/coverage", headers=headers)
    history = client.get(f"/api/tenders/{tender_id}/history", headers=headers)
    replayed_history = client.get(f"/api/tenders/{tender_id}/history", headers=headers)
    assert replayed_history.json() == history.json()
    assert [item["version"] for item in history.json()] == [1, 2, 3, 4, 5, 6]
    assert history.json()[-1]["as_of_order"] == 5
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
    assert {item["name"] for item in history.json()[4]["requirements"]} == {
        "new requirement",
        "delivery terms",
    }
    assert {item["name"] for item in history.json()[5]["requirements"]} == {
        "new requirement",
        "delivery terms",
    }
    assert len(coverage.json()) == 7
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
        snapshots = tuple(state_repository.get(tender_id, version) for version in range(1, 7))
        assert all(snapshot is not None for snapshot in snapshots)
        sources = SourceDocumentRepository(session).list_for_tender(tender_id, limit=100)
        changes = tuple(
            AmendmentRepository(session).get_change(tender_id, change_id)
            for snapshot in snapshots[1:]
            for change_id in snapshot.applied_change_ids
        )
        acceptance_rows = {
            row.operation_id: row
            for row in session.scalars(
                select(AmendmentAcceptanceRecord).where(
                    AmendmentAcceptanceRecord.tender_id == tender_id
                )
            )
        }
        replayed_history = []
        available_sources = SourceDocumentRepository(session).list_for_tender(tender_id, limit=100)
        for change in changes:
            acceptance = acceptance_rows[change.operation_id]
            decision = AmendmentReviewDecision.model_validate_json(
                json.dumps(acceptance.decision_snapshot)
            )
            assert decision.version == acceptance.decision_version
            assert decision.id == acceptance.decision_id
            assert decision.source_document_id == acceptance.source_document_id
            assert decision.source_sha256 == acceptance.source_sha256
            assert decision.verification_execution_id == acceptance.verification_execution_id
            persisted_operation = AmendmentRepository(session).get_operation(
                tender_id, acceptance.operation_id
            )
            assert persisted_operation is not None
            prior_snapshot = state_repository.get(tender_id, decision.prior_state.version)
            assert prior_snapshot is not None
            assert prior_snapshot.id == decision.prior_state.id
            resolution = resolve_amendment_operation(
                session,
                decision=decision,
                prior_state=prior_snapshot,
                sources=available_sources,
            )
            assert resolution.status.value == "resolved", resolution.reason
            regenerated = resolution.accepted
            assert regenerated is not None
            assert regenerated.operation == persisted_operation
            assert regenerated.operation_sha256 == acceptance.operation_sha256
            assert regenerated.operation_version == (
                "2" if decision.metadata_approval is not None else "1"
            )
            replayed_history.append(regenerated)
        revision_rows = tuple(
            session.scalars(
                select(RequirementRevisionRecord).where(
                    RequirementRevisionRecord.tender_id == tender_id
                )
            )
        )
        removed_revision_record = session.get(RequirementRevisionRecord, removed_revision_id)
        assert removed_revision_record is not None
        assert removed_revision_record.approved_metadata == removed_revision_metadata.model_dump(
            mode="json"
        )
        assert removed_revision_metadata.normalized.status == "normalized"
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
                metadata=(
                    RequirementMetadata.model_validate_json(json.dumps(row.approved_metadata))
                    if row.approved_metadata is not None
                    else None
                ),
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
            operations=tuple(replayed_history),
            unresolved_operations=tuple(unresolved_history),
            changes=changes,
            revisions=revisions,
            memberships=memberships,
            evidence=evidence_items,
            processing=processing,
        )
    )
    assert replay.current_state == snapshots[-1]
    replayed_inheritance_revision = next(
        item for item in revisions if item.id == persisted_revision_id
    )
    assert replayed_inheritance_revision.metadata == inheritance_accepted.metadata
    assert (
        replayed_inheritance_revision.metadata.inherited_from_revision_id
        == inherited_prior_revision_id
    )
    replayed_category_correction = next(
        item for item in revisions if item.id == corrected_revision_id
    )
    assert replayed_category_correction.metadata == correction_metadata
    assert replayed_category_correction.requirement.value == correction_prior_requirement.value
    assert replayed_category_correction.metadata.category_decision_id == correction_review.id
    assert replayed_category_correction.metadata.normalized_decision_id == (
        correction_prior_metadata.normalized_decision_id
    )
    v2_revision = next(item for item in revisions if item.id == persisted_revision_id)
    tampered_metadata = v2_revision.metadata.model_copy(update={"normalized_decision_id": uuid4()})
    tampered_revisions = tuple(
        item.model_copy(update={"metadata": tampered_metadata})
        if item.id == v2_revision.id
        else item
        for item in revisions
    )
    with pytest.raises(ReconstructionIntegrityError, match="revision_metadata_mismatch"):
        reconstruct_state(
            ReconstructionInputs(
                tender_id=tender_id,
                original_source_document_id=UUID(original["id"]),
                sources=sources,
                snapshots=snapshots,
                operations=tuple(replayed_history),
                unresolved_operations=tuple(unresolved_history),
                changes=changes,
                revisions=tampered_revisions,
                memberships=memberships,
                evidence=evidence_items,
                processing=processing,
            )
        )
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
