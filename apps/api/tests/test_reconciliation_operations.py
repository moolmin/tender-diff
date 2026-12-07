import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.db.repositories import (
    DocumentParseRunRepository,
    ExtractionRunRepository,
    PersistedVerificationExecution,
    SourceDocumentRepository,
    TenderRepository,
    VerificationExecutionRepository,
)
from app.domain.models import (
    DocumentKind,
    EvidenceLocation,
    OperationKind,
    ParseRun,
    Requirement,
    SourceDocument,
    Tender,
    TenderState,
    TextValue,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    ProcurementCategory,
)
from app.extraction.service import ExtractionRun
from app.parsing.config import ParsingConfig
from app.parsing.models import GeometryMapping, ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation.models import StateReference
from app.reconciliation.operations import (
    AmendmentReviewDecision,
    AmendmentReviewKind,
    OperationResolutionError,
    OperationResolutionStatus,
    proposal_fingerprint,
    resolve_amendment_operation,
)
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
from app.verification.policy import AcceptancePolicyResult, AcceptancePolicyStatus

pytest_plugins = ("test_persistence_integration",)


def case(
    monkeypatch,
    intent=OperationKind.UPDATE,
    *,
    target=True,
    name="deadline",
    previous="May",
    order=1,
    records=False,
):
    tender_id, original_id, amendment_id, parse_id = (uuid4() for _ in range(4))
    sha = "a" * 64
    original = SourceDocument(
        id=original_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="original.pdf",
        content_sha256="b" * 64,
    )
    amendment = SourceDocument(
        id=amendment_id,
        tender_id=tender_id,
        kind=DocumentKind.AMENDMENT,
        filename="amendment.pdf",
        content_sha256=sha,
        amendment_order=order,
    )
    requirement = Requirement(
        id=uuid4(),
        tender_id=tender_id,
        name="deadline",
        value=TextValue(value="May"),
        evidence_ids=(uuid4(),),
    )
    state = TenderState(
        id=uuid4(), tender_id=tender_id, version=1, as_of_order=0, requirements=(requirement,)
    )
    proposal = AmendmentProposal(
        intent=intent,
        category=ProcurementCategory.DATE,
        target_description=name,
        previous_value=previous,
        proposed_value="June" if intent in {OperationKind.ADD, OperationKind.UPDATE} else None,
        evidence=({"page_number": 1, "quote": "Deadline now June"},),
        issue="Needs review" if intent in {"clarify", "unresolved"} else None,
    )
    artifact = {
        "schema_version": "1",
        "output": AmendmentDocumentExtraction(proposals=(proposal,)).model_dump(mode="json"),
        "normalization": {
            "document_kind": "amendment",
            "source_document_id": str(amendment_id),
            "source_sha256": sha,
            "version": "procurement-values-v1",
        },
    }
    content = canonical_artifact_bytes(artifact)
    digest = hashlib.sha256(content).hexdigest()
    run = ExtractionRun(
        id=uuid4(),
        source_document_id=amendment_id,
        source_sha256=sha,
        configuration={
            "document_kind": "amendment",
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
        outcome="success",
        result_artifact=artifact,
        failure=None,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        finished_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    inputs = VerificationInputs(
        extraction_run_id=run.id,
        extraction_artifact_sha256=digest,
        document_kind="amendment",
        candidate=CandidateReference(collection="proposals", candidate_index=0, evidence_index=0),
        source_document_id=amendment_id,
        source_sha256=sha,
        parse_artifact=ParseArtifactReference(run_id=parse_id, artifact_sha256="c" * 64),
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
                    source_document_id=amendment_id,
                    parse_run_id=parse_id,
                    parse_artifact_sha256="c" * 64,
                    location=EvidenceLocation(page=1, start_offset=0, end_offset=17),
                    geometry_mapping=GeometryMapping.UNAVAILABLE,
                ),
            ),
        ),
        semantic=SemanticAssessment(
            status=SemanticStatus.UNSUPPORTED, diagnostic="Amendment semantics require human review"
        ),
    )
    policy = AcceptancePolicyResult(
        status=AcceptancePolicyStatus.REJECTED_FOR_POLICY,
        reason="amendment_proposal_disallowed",
        inputs=inputs,
        verification_schema_version=verification.schema_version,
        verification_policy_version=verification.policy_version,
        verification_implementation_version=verification.implementation_version,
    )
    execution = PersistedVerificationExecution(uuid4(), tender_id, verification, policy)
    decision = AmendmentReviewDecision(
        id=uuid4(),
        decision=AmendmentReviewKind.ACCEPT,
        tender_id=tender_id,
        source_document_id=amendment_id,
        source_sha256=sha,
        verification_execution_id=execution.id,
        verification_inputs=inputs,
        proposal_sha256=proposal_fingerprint(proposal),
        prior_state=StateReference(
            id=state.id, version=state.version, as_of_order=state.as_of_order
        ),
        selected_target_id=requirement.id if target and intent != OperationKind.ADD else None,
        approved_addition_name="new requirement" if intent == OperationKind.ADD else None,
        rationale="Explicit local review",
        reviewed_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    monkeypatch.setattr(
        SourceDocumentRepository,
        "get",
        lambda self, tender, source: next(
            (item for item in (original, amendment) if tender == tender_id and item.id == source),
            None,
        ),
    )
    monkeypatch.setattr(
        SourceDocumentRepository,
        "list_for_tender",
        lambda self, tender, limit=20, offset=0: (
            (original, amendment)[offset : offset + limit] if tender == tender_id else ()
        ),
    )
    monkeypatch.setattr(
        ExtractionRunRepository, "get", lambda self, selected: run if selected == run.id else None
    )
    monkeypatch.setattr(
        VerificationExecutionRepository,
        "get",
        lambda self, tender, selected: (
            execution if tender == tender_id and selected == execution.id else None
        ),
    )
    result = (decision, state, (original, amendment), requirement)
    return (*result, run, execution) if records else result


def test_amendment_supersession_contract_round_trips_legacy_and_requires_sorted_accept_ids(
    monkeypatch,
):
    decision, *_ = case(monkeypatch)
    snapshot = decision.model_dump(mode="json")
    assert "supersedes_review_decision_ids" not in snapshot
    serialized = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    round_trip = AmendmentReviewDecision.model_validate_json(serialized).model_dump(mode="json")
    assert json.dumps(round_trip, sort_keys=True, separators=(",", ":")) == serialized

    ids = tuple(sorted((uuid4(), uuid4())))
    accepted = decision.model_dump(mode="json") | {
        "supersedes_review_decision_ids": [str(item) for item in ids]
    }
    nonempty_snapshot = decision.model_copy(
        update={"supersedes_review_decision_ids": ids}
    ).model_dump(mode="json")
    assert nonempty_snapshot["supersedes_review_decision_ids"] == [str(item) for item in ids]
    AmendmentReviewDecision.model_validate_json(json.dumps(accepted))
    for kind in ("reject", "defer"):
        with pytest.raises(ValueError):
            AmendmentReviewDecision.model_validate_json(json.dumps(accepted | {"decision": kind}))
    with pytest.raises(ValueError):
        AmendmentReviewDecision.model_validate_json(
            json.dumps(accepted | {"supersedes_review_decision_ids": [str(ids[1]), str(ids[0])]})
        )
    with pytest.raises(ValueError):
        AmendmentReviewDecision.model_validate_json(
            json.dumps(accepted | {"supersedes_review_decision_ids": [str(ids[0]), str(ids[0])]})
        )


@pytest.mark.parametrize("intent", [OperationKind.ADD, OperationKind.UPDATE, OperationKind.REMOVE])
def test_reviewed_add_update_remove_are_deterministic(monkeypatch, intent):
    decision, state, sources, requirement = case(monkeypatch, intent)
    before = state.model_dump_json()
    first = resolve_amendment_operation(None, decision=decision, prior_state=state, sources=sources)
    second = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=tuple(reversed(sources))
    )
    assert first == second
    assert first.status == OperationResolutionStatus.RESOLVED
    assert first.accepted.operation.kind == intent
    assert first.evidence.source_document_id == decision.source_document_id
    assert first.accepted.operation.evidence_ids == (first.evidence.id,)
    if intent == OperationKind.ADD:
        assert first.accepted.operation.requirement.id != requirement.id
        assert first.accepted.operation.requirement.evidence_ids == (first.evidence.id,)
    else:
        assert first.accepted.operation.target_requirement_id == requirement.id
    assert state.model_dump_json() == before


def test_review_target_is_required_even_with_one_exact_hint(monkeypatch):
    decision, state, sources, requirement = case(monkeypatch, target=False)
    result = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=sources
    )
    assert result.status == OperationResolutionStatus.UNRESOLVED_TARGET
    assert result.candidate_target_ids == (requirement.id,)
    assert result.accepted is None and result.issue is not None


def test_invalid_selected_target_and_previous_value_preserve_conflict(monkeypatch):
    decision, state, sources, _ = case(monkeypatch)
    missing = decision.model_copy(update={"selected_target_id": uuid4()})
    assert (
        resolve_amendment_operation(
            None, decision=missing, prior_state=state, sources=sources
        ).status
        == OperationResolutionStatus.UNRESOLVED_TARGET
    )
    mismatch, state, sources, _ = case(monkeypatch, previous="April")
    result = resolve_amendment_operation(
        None, decision=mismatch, prior_state=state, sources=sources
    )
    assert result.status == OperationResolutionStatus.CONFLICT
    assert result.accepted is None


@pytest.mark.parametrize("order", [None, 2])
def test_unknown_or_gapped_order_remains_unresolved(monkeypatch, order):
    decision, state, sources, _ = case(monkeypatch, order=order)
    assert (
        resolve_amendment_operation(
            None, decision=decision, prior_state=state, sources=sources
        ).status
        == OperationResolutionStatus.UNRESOLVED_ORDER
    )


def test_duplicate_order_anywhere_in_supplied_sequence_is_unresolved(monkeypatch):
    decision, state, sources, _ = case(monkeypatch)
    duplicate = sources[1].model_copy(update={"id": uuid4()})
    result = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=(*sources, duplicate)
    )
    assert result.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert result.accepted is None


def test_fabricated_gap_filler_cannot_resolve_registered_order_two(monkeypatch):
    decision, state, sources, _ = case(monkeypatch, order=2)
    fake_first = sources[1].model_copy(update={"id": uuid4(), "amendment_order": 1})
    result = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=(sources[0], fake_first, sources[1])
    )
    assert result.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert result.reason == "source_sequence_unverified"


def test_omitted_registered_predecessor_cannot_resolve_order_two(monkeypatch):
    decision, state, sources, _ = case(monkeypatch, order=2)
    registered_first = sources[1].model_copy(update={"id": uuid4(), "amendment_order": 1})
    monkeypatch.setattr(
        SourceDocumentRepository,
        "list_for_tender",
        lambda self, tender, limit=20, offset=0: (
            (sources[0], registered_first, sources[1])[offset : offset + limit]
            if tender == decision.tender_id
            else ()
        ),
    )
    result = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=sources
    )
    assert result.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert result.reason == "source_sequence_incomplete"


def test_historical_replay_ignores_later_unordered_registration_but_default_stays_strict(
    monkeypatch,
):
    decision, state, sources, _ = case(monkeypatch)
    unordered = sources[1].model_copy(
        update={"id": uuid4(), "filename": "later.pdf", "amendment_order": None}
    )
    monkeypatch.setattr(
        SourceDocumentRepository,
        "list_for_tender",
        lambda self, tender, limit=20, offset=0: (sources + (unordered,))[offset : offset + limit],
    )
    strict = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=sources
    )
    replay = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=sources, historical_replay=True
    )
    assert strict.status == OperationResolutionStatus.UNRESOLVED_ORDER
    assert strict.reason == "source_sequence_incomplete"
    assert replay.status == OperationResolutionStatus.RESOLVED


def test_stale_state_and_unaccepted_review_never_produce_operation(monkeypatch):
    decision, state, sources, _ = case(monkeypatch)
    with pytest.raises(OperationResolutionError, match="stale_prior_state"):
        resolve_amendment_operation(
            None,
            decision=decision,
            prior_state=state.model_copy(update={"version": 2}),
            sources=sources,
        )
    rejected = decision.model_copy(
        update={"decision": AmendmentReviewKind.REJECT, "selected_target_id": None}
    )
    assert (
        resolve_amendment_operation(
            None, decision=rejected, prior_state=state, sources=sources
        ).status
        == OperationResolutionStatus.REJECTED
    )


@pytest.mark.integration
def test_operation_resolution_reads_persisted_verification_owner(monkeypatch, migrated_schema):
    engine, _ = migrated_schema
    decision, state, sources, _, run, execution = case(monkeypatch, records=True)
    monkeypatch.undo()
    parse_reference = decision.verification_inputs.parse_artifact
    parse = ParseRun(
        id=parse_reference.run_id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_reference.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=decision.tender_id, title="Amendment review", created_at=run.started_at)
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(execution)
    with Session(engine) as session:
        result = resolve_amendment_operation(
            session, decision=decision, prior_state=state, sources=sources
        )
        assert result.status == OperationResolutionStatus.RESOLVED
        assert result.accepted.authorization.verification_id == execution.id
        with pytest.raises(OperationResolutionError, match="stale_prior_state"):
            resolve_amendment_operation(
                session,
                decision=decision,
                prior_state=state.model_copy(update={"version": 2}),
                sources=sources,
            )


@pytest.mark.parametrize("intent", ["unresolved", "clarify"])
def test_human_resolved_intent_applies_the_verified_quote_to_unresolved_proposals(
    monkeypatch, intent
):
    decision, state, sources, requirement = case(monkeypatch, intent, previous=None)
    assert "resolved_intent" not in decision.model_dump(mode="json")

    unresolved = resolve_amendment_operation(
        None, decision=decision, prior_state=state, sources=sources
    )
    assert unresolved.status == OperationResolutionStatus.UNSUPPORTED
    assert unresolved.reason == "operation_intent_unsupported"

    update = decision.model_copy(update={"resolved_intent": OperationKind.UPDATE})
    resolved = resolve_amendment_operation(
        None, decision=update, prior_state=state, sources=sources
    )
    assert resolved.status == OperationResolutionStatus.RESOLVED
    assert resolved.accepted.operation.target_requirement_id == requirement.id
    assert resolved.accepted.operation.new_value == TextValue(value="Deadline now June")
    assert update.model_dump(mode="json")["resolved_intent"] == "update"

    add = decision.model_copy(
        update={
            "resolved_intent": OperationKind.ADD,
            "selected_target_id": None,
            "approved_addition_name": "Holiday patrols",
        }
    )
    added = resolve_amendment_operation(None, decision=add, prior_state=state, sources=sources)
    assert added.status == OperationResolutionStatus.RESOLVED
    assert added.accepted.operation.requirement.value == TextValue(value="Deadline now June")


def test_resolved_intent_is_only_for_accepted_unresolved_proposals(monkeypatch):
    decision, state, sources, _ = case(monkeypatch)
    classified = decision.model_copy(update={"resolved_intent": OperationKind.UPDATE})
    with pytest.raises(OperationResolutionError) as error:
        resolve_amendment_operation(None, decision=classified, prior_state=state, sources=sources)
    assert error.value.code == "resolved_intent_not_applicable"

    deferred = decision.model_dump(mode="json") | {
        "decision": "defer",
        "selected_target_id": None,
        "resolved_intent": "update",
    }
    with pytest.raises(ValueError):
        AmendmentReviewDecision.model_validate_json(json.dumps(deferred))
