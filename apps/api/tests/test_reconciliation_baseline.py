import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_persistence_integration import _create_verification_case

from app.db.repositories import (
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedReviewDecision,
    PersistedVerificationExecution,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.models import DocumentKind, EvidenceLocation, SourceDocument, TextValue
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.service import ExtractionRun
from app.parsing.models import GeometryMapping
from app.reconciliation.baseline import (
    BaselineCoverage,
    BaselineError,
    BaselineRequest,
    build_baseline,
)
from app.reconciliation.models import OriginalCandidateAcceptance
from app.verification.models import (
    CandidateReference,
    EvidenceResolution,
    EvidenceResolutionStatus,
    EvidenceVerification,
    ParseArtifactReference,
    SemanticAssessment,
    SemanticStatus,
    SourceMatch,
    SourceMatchStatus,
    VerificationInputs,
    VerifiedLocation,
)
from app.verification.policy import (
    AcceptancePolicyResult,
    AcceptancePolicyStatus,
    HumanDecisionKind,
    HumanReviewDecision,
)

pytest_plugins = ("test_persistence_integration",)


def case(monkeypatch, *, second=True):
    tender_id, source_id, run_id, parse_id = (uuid4() for _ in range(4))
    sha = "a" * 64
    source = SourceDocument(
        id=source_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="original.pdf",
        content_sha256=sha,
    )
    requirement = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="deadline",
        status=CandidateStatus.EXTRACTED,
        extracted_value="June 1",
        evidence=({"page_number": 1, "quote": "June 1"},),
    )
    metadata = InformationCandidate(
        category=ProcurementCategory.TENDER_METADATA,
        name="buyer",
        status=CandidateStatus.EXTRACTED,
        extracted_value="City",
        evidence=({"page_number": 1, "quote": "City"},),
    )
    output = OriginalDocumentExtraction(
        requirements=(requirement,), metadata=(metadata,) if second else ()
    )
    normalization = {
        "document_kind": "original",
        "source_document_id": str(source_id),
        "source_sha256": sha,
        "version": "procurement-values-v1",
        "requirements": [
            {"candidate": requirement.model_dump(mode="json"), "value": {"status": "normalized"}}
        ],
        "metadata": [
            {"candidate": metadata.model_dump(mode="json"), "value": {"status": "normalized"}}
        ]
        if second
        else [],
    }
    artifact = {
        "schema_version": "1",
        "output": output.model_dump(mode="json"),
        "normalization": normalization,
    }
    content = canonical_artifact_bytes(artifact)
    digest = hashlib.sha256(content).hexdigest()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    run = ExtractionRun(
        id=run_id,
        source_document_id=source_id,
        source_sha256=sha,
        configuration={
            "document_kind": "original",
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
        outcome="success",
        result_artifact=artifact,
        failure=None,
        started_at=now,
        finished_at=now,
    )
    executions = {}
    decisions = {}
    acceptances = []
    for collection, candidate in (("requirements", requirement), ("metadata", metadata)):
        if collection == "metadata" and not second:
            continue
        inputs = VerificationInputs(
            extraction_run_id=run_id,
            extraction_artifact_sha256=digest,
            document_kind="original",
            candidate=CandidateReference(
                collection=collection, candidate_index=0, evidence_index=0
            ),
            source_document_id=source_id,
            source_sha256=sha,
            parse_artifact=ParseArtifactReference(run_id=parse_id, artifact_sha256="b" * 64),
        )
        verification = EvidenceVerification(
            policy_version="test-v1",
            implementation_version="test-v1",
            inputs=inputs,
            resolution=EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
            source_match=SourceMatch(
                status=SourceMatchStatus.UNIQUE,
                locations=(
                    VerifiedLocation(
                        source_document_id=source_id,
                        parse_run_id=parse_id,
                        parse_artifact_sha256="b" * 64,
                        location=EvidenceLocation(
                            page=1, start_offset=0, end_offset=len(candidate.evidence[0].quote)
                        ),
                        geometry_mapping=GeometryMapping.UNAVAILABLE,
                    ),
                ),
            ),
            semantic=SemanticAssessment(status=SemanticStatus.SUPPORTED, rule_id="test-v1"),
        )
        policy = AcceptancePolicyResult(
            status=AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
            reason="supported_unique_evidence",
            inputs=inputs,
            verification_schema_version=verification.schema_version,
            verification_policy_version=verification.policy_version,
            verification_implementation_version=verification.implementation_version,
        )
        execution = PersistedVerificationExecution(uuid4(), tender_id, verification, policy)
        decision_id = uuid4()
        review = HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Reviewed",
            decided_at=now,
            verification=verification,
            policy=policy,
        )
        decision = PersistedReviewDecision(decision_id, tender_id, source_id, execution.id, review)
        executions[execution.id] = execution
        decisions[decision_id] = decision
        acceptances.append(
            OriginalCandidateAcceptance(
                verification=inputs, verification_id=execution.id, decision_id=decision_id
            )
        )
    monkeypatch.setattr(
        SourceDocumentRepository,
        "get",
        lambda self, tender, document: (
            source if tender == tender_id and document == source_id else None
        ),
    )
    monkeypatch.setattr(
        ExtractionRunRepository, "get", lambda self, selected: run if selected == run_id else None
    )
    monkeypatch.setattr(
        VerificationExecutionRepository,
        "get",
        lambda self, tender, selected: executions.get(selected) if tender == tender_id else None,
    )
    monkeypatch.setattr(
        ReviewDecisionRepository,
        "get",
        lambda self, tender, selected: decisions.get(selected) if tender == tender_id else None,
    )
    request = BaselineRequest(
        tender_id=tender_id,
        source_document_id=source_id,
        source_sha256=sha,
        extraction_run_id=run_id,
        extraction_artifact_sha256=digest,
        acceptances=tuple(acceptances),
    )
    return request, source, run, executions, decisions


def test_baseline_materializes_reviewed_requirement_and_metadata(monkeypatch):
    request, source, _, _, _ = case(monkeypatch)
    result = build_baseline(None, request)
    assert result.state.version == 1 and result.state.as_of_order == 0
    assert len(result.state.requirements) == len(result.state.accepted_facts) == 1
    assert result.state.requirements[0].value == TextValue(value="June 1")
    assert result.state.accepted_facts[0].value == TextValue(value="City")
    assert result.coverage == BaselineCoverage.UNKNOWN
    assert len(result.evidence) == len(result.lineage) == 2
    assert result.revision_sources == {result.state.requirements[0].id: source.id}
    assert build_baseline(None, request, existing=result) == result
    reordered = request.model_copy(update={"acceptances": tuple(reversed(request.acceptances))})
    assert build_baseline(None, reordered).state == result.state
    assert build_baseline(None, reordered).evidence == result.evidence


def test_baseline_does_not_silently_complete_unselected_candidates(monkeypatch):
    request, _, _, _, _ = case(monkeypatch)
    partial = request.model_copy(update={"acceptances": request.acceptances[:1]})
    result = build_baseline(None, partial)
    assert result.coverage == BaselineCoverage.INCOMPLETE
    assert result.unresolved_candidates == (
        CandidateReference(collection="metadata", candidate_index=0),
    )
    assert len(result.state.accepted_facts) == 0
    with pytest.raises(BaselineError, match="existing_baseline_conflict"):
        build_baseline(None, partial, existing=build_baseline(None, request))


def test_baseline_rejects_missing_or_unaccepted_decision(monkeypatch):
    request, _, _, _, decisions = case(monkeypatch, second=False)
    selected = request.acceptances[0]
    decision = decisions[selected.decision_id]
    decisions[selected.decision_id] = PersistedReviewDecision(
        decision.id,
        decision.tender_id,
        decision.source_document_id,
        decision.verification_execution_id,
        decision.decision.model_copy(update={"decision": HumanDecisionKind.DEFER}),
    )
    with pytest.raises(BaselineError, match="acceptance_invalid"):
        build_baseline(None, request)
    decisions.clear()
    with pytest.raises(BaselineError, match="acceptance_missing"):
        build_baseline(None, request)


def test_baseline_rejects_digest_and_candidate_path_mismatch(monkeypatch):
    request, _, _, _, _ = case(monkeypatch, second=False)
    with pytest.raises(BaselineError, match="extraction_artifact_mismatch"):
        build_baseline(None, request.model_copy(update={"extraction_artifact_sha256": "c" * 64}))
    accepted = request.acceptances[0]
    bad_inputs = accepted.verification.model_copy(
        update={
            "candidate": CandidateReference(
                collection="requirements", candidate_index=9, evidence_index=0
            )
        }
    )
    bad = request.model_copy(
        update={"acceptances": (accepted.model_copy(update={"verification": bad_inputs}),)}
    )
    with pytest.raises(BaselineError, match="candidate_unavailable"):
        build_baseline(None, bad)


@pytest.mark.integration
def test_baseline_reads_exact_persisted_review_and_owner(migrated_schema):
    engine, _ = migrated_schema
    tender_id, source_id, previous_run, parse_run, _ = _create_verification_case(engine)
    candidate = OriginalDocumentExtraction.model_validate_json(
        canonical_artifact_bytes(previous_run.result_artifact["output"])
    ).requirements[0]
    artifact = {
        "schema_version": "1",
        "output": OriginalDocumentExtraction(requirements=(candidate,)).model_dump(mode="json"),
        "normalization": {
            "document_kind": "original",
            "source_document_id": str(source_id),
            "source_sha256": previous_run.source_sha256,
            "version": "procurement-values-v1",
            "requirements": [
                {"candidate": candidate.model_dump(mode="json"), "value": {"status": "normalized"}}
            ],
            "metadata": [],
        },
    }
    content = canonical_artifact_bytes(artifact)
    digest = hashlib.sha256(content).hexdigest()
    run = ExtractionRun(
        id=uuid4(),
        source_document_id=source_id,
        source_sha256=previous_run.source_sha256,
        configuration={
            "document_kind": "original",
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
        outcome="success",
        result_artifact=artifact,
        failure=None,
        started_at=previous_run.started_at,
        finished_at=previous_run.finished_at,
    )
    inputs = VerificationInputs(
        extraction_run_id=run.id,
        extraction_artifact_sha256=digest,
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements",
            candidate_index=0,
            evidence_index=0,
        ),
        source_document_id=source_id,
        source_sha256=run.source_sha256,
        parse_artifact=ParseArtifactReference(
            run_id=parse_run.id, artifact_sha256=parse_run.artifact_sha256
        ),
    )
    verification = EvidenceVerification(
        policy_version="test-v1",
        implementation_version="test-v1",
        inputs=inputs,
        resolution=EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
        source_match=SourceMatch(
            status=SourceMatchStatus.UNIQUE,
            locations=(
                VerifiedLocation(
                    source_document_id=source_id,
                    parse_run_id=parse_run.id,
                    parse_artifact_sha256=parse_run.artifact_sha256,
                    location=EvidenceLocation(page=1, start_offset=0, end_offset=8),
                    geometry_mapping=GeometryMapping.UNAVAILABLE,
                ),
            ),
        ),
        semantic=SemanticAssessment(status=SemanticStatus.SUPPORTED, rule_id="test-v1"),
    )
    policy = AcceptancePolicyResult(
        status=AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
        reason="supported_unique_evidence",
        inputs=inputs,
        verification_schema_version=verification.schema_version,
        verification_policy_version=verification.policy_version,
        verification_implementation_version=verification.implementation_version,
    )
    execution = PersistedVerificationExecution(uuid4(), tender_id, verification, policy)
    decision = HumanReviewDecision(
        decision=HumanDecisionKind.ACCEPT,
        rationale="Reviewed",
        decided_at=datetime.now(UTC),
        verification=verification,
        policy=policy,
    )
    with Session(engine) as session, session.begin():
        ExtractionRunRepository(session).add(run)
        VerificationExecutionRepository(session).add(execution)
        decision_id = ReviewDecisionRepository(session).append(tender_id, execution.id, decision)
    request = BaselineRequest(
        tender_id=tender_id,
        source_document_id=source_id,
        source_sha256=run.source_sha256,
        extraction_run_id=run.id,
        extraction_artifact_sha256=digest,
        acceptances=(
            OriginalCandidateAcceptance(
                verification=inputs,
                verification_id=execution.id,
                decision_id=decision_id,
            ),
        ),
    )
    with Session(engine) as session:
        result = build_baseline(session, request)
        assert result.state.requirements[0].value == TextValue(value="10 units")
        assert result.coverage == BaselineCoverage.UNKNOWN
        with pytest.raises(BaselineError, match="original_source_mismatch"):
            build_baseline(session, request.model_copy(update={"tender_id": uuid4()}))
    with Session(engine) as session, session.begin():
        for item in result.evidence:
            EvidenceRepository(session).add(item)
        TenderStateRepository(session).append(
            result.state, result.revision_ids, result.revision_sources
        )
        assert TenderStateRepository(session).get(tender_id, 1) == result.state
