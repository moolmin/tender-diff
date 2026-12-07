import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_persistence_integration import _create_verification_case

from app.db.repositories import (
    DocumentParseRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedReviewDecision,
    PersistedVerificationExecution,
    ReviewDecisionRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.metadata import MetadataApproval, MetadataChoice, NormalizationChoice
from app.domain.models import (
    DocumentKind,
    EvidenceLocation,
    ParseRun,
    SourceDocument,
    Tender,
    TextValue,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.service import ExtractionRun
from app.parsing.config import ParsingConfig
from app.parsing.models import BoundingBox, GeometryMapping, ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation.baseline import (
    BaselineConflictError,
    BaselineCoverage,
    BaselineError,
    BaselineRequest,
    build_baseline,
    build_baseline_from_conflict,
    build_baseline_from_conflicts,
    build_or_record_baseline_conflict,
    build_or_record_baseline_conflicts,
)
from app.reconciliation.conflicts import ConflictReview, ResolutionAction, resolve_conflict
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
    TableCellLocation,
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


def case(
    monkeypatch,
    *,
    second=True,
    conflict=False,
    two_conflicts=False,
    textual=False,
    table_cell_evidence=False,
    scalar=False,
):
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
        extracted_value=("Supplier will provide a staffed help desk" if textual else "June 1"),
        evidence=(
            {
                "page_number": 1,
                "quote": "Supplier will provide a staffed help desk"
                if textual
                else "The deadline is June 1."
                if scalar
                else "June 1",
            },
        ),
    )
    metadata = InformationCandidate(
        category=ProcurementCategory.TENDER_METADATA,
        name="buyer",
        status=CandidateStatus.EXTRACTED,
        extracted_value="City",
        evidence=({"page_number": 1, "quote": "City"},),
    )
    competing = requirement.model_copy(
        update={
            "extracted_value": "July 1",
            "evidence": (requirement.evidence[0].model_copy(update={"quote": "July 1"}),),
        }
    )
    competing_metadata = metadata.model_copy(
        update={
            "extracted_value": "County",
            "evidence": (metadata.evidence[0].model_copy(update={"quote": "County"}),),
        }
    )
    output = OriginalDocumentExtraction(
        requirements=(requirement, competing) if conflict else (requirement,),
        metadata=(metadata, competing_metadata) if two_conflicts else (metadata,) if second else (),
    )
    normalization = {
        "document_kind": "original",
        "source_document_id": str(source_id),
        "source_sha256": sha,
        "version": "procurement-values-v1",
        "requirements": [
            {
                "candidate": item.model_dump(mode="json"),
                "value": {
                    "status": "unsupported" if textual and item is requirement else "normalized"
                },
            }
            for item in output.requirements
        ],
        "metadata": [
            {"candidate": item.model_dump(mode="json"), "value": {"status": "normalized"}}
            for item in output.metadata
        ],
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
    for collection, index, candidate in (
        *(("requirements", index, item) for index, item in enumerate(output.requirements)),
        *(("metadata", index, item) for index, item in enumerate(output.metadata)),
    ):
        inputs = VerificationInputs(
            extraction_run_id=run_id,
            extraction_artifact_sha256=digest,
            document_kind="original",
            candidate=CandidateReference(
                collection=collection,
                candidate_index=index,
                evidence_index=0,
            ),
            source_document_id=source_id,
            source_sha256=sha,
            parse_artifact=ParseArtifactReference(run_id=parse_id, artifact_sha256="b" * 64),
        )
        verification = EvidenceVerification(
            policy_version="human-review-readiness-v2"
            if textual and collection == "requirements"
            else "test-v1",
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
                        location=(
                            EvidenceLocation(page=1)
                            if table_cell_evidence and collection == "requirements"
                            else EvidenceLocation(
                                page=1, start_offset=0, end_offset=len(candidate.evidence[0].quote)
                            )
                        ),
                        geometry_mapping=GeometryMapping.UNAVAILABLE,
                        representation=(
                            "table_cell"
                            if table_cell_evidence and collection == "requirements"
                            else "page_text"
                        ),
                        table_cell=(
                            TableCellLocation(
                                table_index=0,
                                row_index=1,
                                column_index=2,
                                start_offset=0,
                                end_offset=len(candidate.evidence[0].quote),
                                cell_bounding_box=BoundingBox(x0=1, top=2, x1=3, bottom=4),
                            )
                            if table_cell_evidence and collection == "requirements"
                            else None
                        ),
                    ),
                ),
            ),
            semantic=(
                SemanticAssessment(
                    status=SemanticStatus.UNSUPPORTED,
                    diagnostic="candidate_value_not_normalized",
                )
                if textual and collection == "requirements"
                else SemanticAssessment(
                    status=SemanticStatus.UNSUPPORTED,
                    diagnostic="quote_value_not_safely_normalized",
                )
                if scalar and collection == "requirements"
                else SemanticAssessment(status=SemanticStatus.SUPPORTED, rule_id="test-v1")
            ),
        )
        policy = AcceptancePolicyResult(
            status=AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
            reason=(
                "source_matched_text_requires_human_judgment"
                if textual and collection == "requirements"
                else "source_matched_scalar_requires_human_judgment"
                if scalar and collection == "requirements"
                else "supported_unique_evidence"
            ),
            policy_version=(
                "human-review-readiness-v2"
                if textual and collection == "requirements"
                else "human-review-readiness-v3"
                if scalar and collection == "requirements"
                else "human-review-readiness-v1"
            ),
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
    monkeypatch.setattr(
        ReviewDecisionRepository,
        "require_effective_acceptance",
        lambda self, tender, execution_id, selected: decisions.get(selected),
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


def test_baseline_table_cell_acceptance_keeps_lineage_and_page_only_evidence(monkeypatch):
    request, _, _, _, _ = case(monkeypatch, second=False, textual=True, table_cell_evidence=True)
    result = build_baseline(None, request)
    assert len(result.evidence) == 1
    assert result.evidence[0].location == EvidenceLocation(page=1)
    assert result.lineage[0].evidence_id == result.evidence[0].id
    assert result.lineage[0].verification_id
    assert result.lineage[0].decision_id


def test_baseline_rejects_metadata_approval_on_non_requirement_candidate(monkeypatch):
    request, _, _, _, decisions = case(monkeypatch)
    selected = next(
        item for item in request.acceptances if item.verification.candidate.collection == "metadata"
    )
    stored = decisions[selected.decision_id]
    decisions[selected.decision_id] = replace(
        stored,
        decision=stored.decision.model_copy(
            update={
                "metadata_approval": MetadataApproval(
                    category=MetadataChoice(
                        action="approved", value=ProcurementCategory.TENDER_METADATA
                    )
                )
            }
        ),
    )
    with pytest.raises(BaselineError, match="metadata_approval_not_applicable"):
        build_baseline(None, request)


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


def persist_case(engine, request, source, run, executions, decisions):
    parse_ref = request.acceptances[0].verification.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=source.id,
        source_sha256=source.content_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=request.tender_id, title="Baseline conflict", created_at=run.started_at)
        )
        SourceDocumentRepository(session).add(source)
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        for execution in executions.values():
            VerificationExecutionRepository(session).add(execution)
        for decision in decisions.values():
            ReviewDecisionRepository(session).append(
                request.tender_id,
                decision.verification_execution_id,
                decision.decision,
                decision_id=decision.id,
            )


@pytest.mark.integration
@pytest.mark.parametrize("terminal_action", [ResolutionAction.ACCEPT, ResolutionAction.REJECT])
def test_baseline_conflict_requires_exact_durable_selection(
    monkeypatch, migrated_schema, terminal_action
):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = case(monkeypatch, conflict=True)
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    with Session(engine) as session:
        conflict = build_or_record_baseline_conflict(session, request=request)
    assert len(conflict.inputs) == 2
    assert {item.candidate.candidate_index for item in conflict.inputs} == {0, 1}
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_missing_or_stale"),
    ):
        build_baseline_from_conflict(session, request, conflict_id=conflict.identity)
    deferred = ConflictReview(
        conflict_id=conflict.identity,
        action=ResolutionAction.DEFER,
        rationale="Check competing dates",
        decided_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    with Session(engine) as session:
        assert resolve_conflict(session, tender_id=request.tender_id, review=deferred) == "recorded"
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_missing_or_stale"),
    ):
        build_baseline_from_conflict(session, request, conflict_id=conflict.identity)
    selected = conflict.inputs[0]
    with Session(engine) as session, pytest.raises(ValueError, match="Selected input"):
        resolve_conflict(
            session,
            tender_id=request.tender_id,
            review=ConflictReview(
                conflict_id=conflict.identity,
                action=ResolutionAction.ACCEPT,
                selected_input_id=uuid4(),
                rationale="Unrelated candidate",
                decided_at=datetime(2026, 1, 3, tzinfo=UTC),
            ),
        )
    accepted = ConflictReview(
        conflict_id=conflict.identity,
        action=terminal_action,
        selected_input_id=selected.input_id if terminal_action == ResolutionAction.ACCEPT else None,
        rationale="Selected the supported deadline",
        decided_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    with Session(engine) as session:
        assert resolve_conflict(session, tender_id=request.tender_id, review=accepted) == "recorded"
    if terminal_action == ResolutionAction.REJECT:
        with (
            Session(engine) as session,
            pytest.raises(BaselineError, match="resolution_not_accepted"),
        ):
            build_baseline_from_conflict(session, request, conflict_id=conflict.identity)
        return
    with Session(engine) as session:
        result = build_baseline_from_conflict(session, request, conflict_id=conflict.identity)
    assert len(result.state.requirements) == 1
    assert result.state.requirements[0].id == selected.input_id
    assert len(result.state.accepted_facts) == 1
    assert result.coverage == BaselineCoverage.INCOMPLETE
    assert result.resolved_conflict_id == conflict.identity
    assert result.selected_conflict_input_id == selected.input_id
    assert {item.candidate_index for item in result.unresolved_candidates} == {
        1 - selected.candidate.candidate_index
    }
    with Session(engine) as session, pytest.raises(BaselineConflictError):
        build_baseline(session, request)
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_conflict_mismatch"),
    ):
        build_baseline_from_conflict(
            session,
            request.model_copy(update={"acceptances": request.acceptances[:2]}),
            conflict_id=conflict.identity,
        )
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_conflict_mismatch"),
    ):
        build_baseline_from_conflict(
            session,
            request,
            conflict_id="f" * 64,
        )


@pytest.mark.integration
def test_two_baseline_conflicts_require_two_independent_accepts(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    request, source, run, executions, decisions = case(
        monkeypatch, conflict=True, two_conflicts=True
    )
    monkeypatch.undo()
    persist_case(engine, request, source, run, executions, decisions)
    with Session(engine) as session:
        conflicts = build_or_record_baseline_conflicts(session, request=request)
    assert len(conflicts) == 2
    ids = tuple(case.identity for case in conflicts)
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_conflict_mismatch"),
    ):
        build_baseline_from_conflicts(session, request, conflict_ids=ids[:1])
    first = conflicts[0]
    with Session(engine) as session:
        resolve_conflict(
            session,
            tender_id=request.tender_id,
            review=ConflictReview(
                conflict_id=first.identity,
                action=ResolutionAction.ACCEPT,
                selected_input_id=first.inputs[0].input_id,
                rationale="First field reviewed",
                decided_at=datetime(2026, 1, 2, tzinfo=UTC),
            ),
        )
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_missing_or_stale"),
    ):
        build_baseline_from_conflicts(session, request, conflict_ids=ids)
    second = conflicts[1]
    with Session(engine) as session:
        resolve_conflict(
            session,
            tender_id=request.tender_id,
            review=ConflictReview(
                conflict_id=second.identity,
                action=ResolutionAction.ACCEPT,
                selected_input_id=second.inputs[0].input_id,
                rationale="Second field reviewed",
                decided_at=datetime(2026, 1, 3, tzinfo=UTC),
            ),
        )
    with Session(engine) as session:
        result = build_baseline_from_conflicts(session, request, conflict_ids=tuple(reversed(ids)))
    assert len(result.state.requirements) == len(result.state.accepted_facts) == 1
    assert result.coverage == BaselineCoverage.INCOMPLETE
    assert len(result.unresolved_candidates) == 2
    assert result.resolved_conflict_ids == tuple(sorted(ids))
    assert set(result.selected_conflict_input_ids) == {
        first.inputs[0].input_id,
        second.inputs[0].input_id,
    }
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_conflict_mismatch"),
    ):
        build_baseline_from_conflicts(
            session,
            request.model_copy(update={"acceptances": request.acceptances[:-1]}),
            conflict_ids=ids,
        )
    with (
        Session(engine) as session,
        pytest.raises(BaselineError, match="resolution_conflict_mismatch"),
    ):
        build_baseline_from_conflicts(session, request, conflict_ids=(ids[0], "f" * 64))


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
        metadata_approval=MetadataApproval(
            category=MetadataChoice(
                action="approved", value=ProcurementCategory.MANDATORY_REQUIREMENT
            ),
            normalized=NormalizationChoice(action="unknown"),
        ),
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
        approved = result.revision_metadata[result.state.requirements[0].id]
        assert approved.category == ProcurementCategory.MANDATORY_REQUIREMENT
        assert approved.category_decision_id == decision_id
        assert approved.normalized.status == "unknown"
        assert approved.normalized_decision_id == decision_id
        assert result.coverage == BaselineCoverage.UNKNOWN
        with pytest.raises(BaselineError, match="original_source_mismatch"):
            build_baseline(session, request.model_copy(update={"tender_id": uuid4()}))
    with Session(engine) as session, session.begin():
        for item in result.evidence:
            EvidenceRepository(session).add(item)
        TenderStateRepository(session).append(
            result.state,
            result.revision_ids,
            result.revision_sources,
            revision_metadata=result.revision_metadata,
        )
        assert TenderStateRepository(session).get(tender_id, 1) == result.state
        assert (
            TenderStateRepository(session).revision_metadata_map(tender_id, result.state.id)
            == result.revision_metadata
        )
