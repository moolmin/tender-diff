import hashlib
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.orm import Session
from test_reconciliation_operations import case

from app.db.repositories import (
    AmendmentRepository,
    DocumentParseRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedVerificationExecution,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.models import (
    AcceptedFact,
    EvidenceLocation,
    EvidenceSpan,
    OperationKind,
    ParseRun,
    Tender,
    TextValue,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import AmendmentProposal
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsedPage, ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation.application import BatchStatus, _id, apply_amendment
from app.reconciliation.conflicts import ConflictReview, ResolutionAction, resolve_conflict
from app.reconciliation.models import ApplicationPreconditions, StateReference, TargetExpectation
from app.reconciliation.operations import proposal_fingerprint, resolve_amendment_operation
from app.verification import match_evidence
from app.verification.models import CandidateReference
from app.verification.resolution import ResolvedEvidence

pytest_plugins = ("test_persistence_integration",)


@pytest.mark.integration
@pytest.mark.parametrize("kind", [OperationKind.ADD, OperationKind.UPDATE, OperationKind.REMOVE])
def test_amendment_applies_once_and_preserves_history(monkeypatch, migrated_schema, kind):
    engine, _ = migrated_schema
    decision, baseline, sources, requirement, run, execution = case(
        monkeypatch, intent=kind, records=True
    )
    monkeypatch.undo()
    operation_id = _id("operation", str(decision.id), decision.proposal_sha256)
    next_state_id = _id("state", str(baseline.id), str(operation_id))
    fact_ids = [UUID(int=index) for index in range(1, 100)]
    fact_pair = next(
        (left, right)
        for index, left in enumerate(fact_ids)
        for right in fact_ids[index + 1 :]
        if _id("fact", str(next_state_id), str(left)) > _id("fact", str(next_state_id), str(right))
    )
    facts = tuple(
        AcceptedFact(
            id=fact_id,
            tender_id=decision.tender_id,
            field_name=field_name,
            value=TextValue(value=value),
            evidence_ids=requirement.evidence_ids,
        )
        for fact_id, field_name, value in zip(
            fact_pair,
            ("buyer", "agency"),
            ("Agency", "Public Works"),
            strict=True,
        )
    )
    baseline = baseline.model_copy(update={"accepted_facts": facts})
    parse_ref = decision.verification_inputs.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=decision.tender_id, title="Application test", created_at=datetime.now(UTC))
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=decision.tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(execution)
    with Session(engine) as session:
        resolution = resolve_amendment_operation(
            session, decision=decision, prior_state=baseline, sources=sources
        )
        accepted = resolution.accepted
        revisions = TenderStateRepository(session).revision_map(decision.tender_id, baseline.id)
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    target = None
    if kind != OperationKind.ADD:
        target = TargetExpectation(
            requirement_id=requirement.id, revision_id=revisions[requirement.id]
        )
    precondition = ApplicationPreconditions(
        prior_state=expected,
        operation_id=accepted.operation.id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        operation_sha256=accepted.operation_sha256,
        target=target,
    )
    with Session(engine) as session:
        failed = apply_amendment(
            session,
            tender_id=decision.tender_id,
            expected=expected,
            decisions=(decision,),
            preconditions=(precondition.model_copy(update={"source_sha256": "c" * 64}),),
        )
    assert failed.status == BatchStatus.PRECONDITION_FAILED
    altered_decision = decision.model_copy(update={"source_sha256": "d" * 64})
    with Session(engine) as session:
        rejected = apply_amendment(
            session,
            tender_id=decision.tender_id,
            expected=expected,
            decisions=(altered_decision,),
            preconditions=(precondition,),
        )
    assert rejected.status == BatchStatus.UNRESOLVED
    with monkeypatch.context() as patcher:

        def fail_append(*args, **kwargs):
            raise RuntimeError("injected append failure")

        patcher.setattr(TenderStateRepository, "append", fail_append)
        with Session(engine) as session, pytest.raises(RuntimeError, match="injected append"):
            apply_amendment(
                session,
                tender_id=decision.tender_id,
                expected=expected,
                decisions=(decision,),
                preconditions=(precondition,),
            )
    with Session(engine) as session:
        assert TenderStateRepository(session).get(decision.tender_id) == baseline
        assert (
            AmendmentRepository(session).get_operation(decision.tender_id, accepted.operation.id)
            is None
        )

    appended_states = []
    original_append = TenderStateRepository.append

    def capture_append(self, state, *args, **kwargs):
        if state.version == 2:
            appended_states.append(state)
        return original_append(self, state, *args, **kwargs)

    monkeypatch.setattr(TenderStateRepository, "append", capture_append)

    def attempt():
        with Session(engine) as session:
            return apply_amendment(
                session,
                tender_id=decision.tender_id,
                expected=expected,
                decisions=(decision,),
                preconditions=(precondition,),
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = tuple(executor.map(lambda _: attempt(), range(2)))
    assert {item.status for item in outcomes} == {BatchStatus.APPLIED, BatchStatus.ALREADY_APPLIED}
    result = next(item for item in outcomes if item.status == BatchStatus.APPLIED)
    assert result.status == BatchStatus.APPLIED
    with Session(engine) as session:
        next_state = TenderStateRepository(session).get(decision.tender_id)
        next_revisions = TenderStateRepository(session).revision_map(
            decision.tender_id, next_state.id
        )
        assert next_state.id == result.resulting_state.id
        assert next_state.version == 2 and next_state.as_of_order == 1
        assert len(next_state.accepted_facts) == 2
        assert len(appended_states) == 1
        assert appended_states[0].accepted_facts == next_state.accepted_facts
        assert tuple(fact.id for fact in next_state.accepted_facts) == tuple(
            sorted(fact.id for fact in next_state.accepted_facts)
        )
        assert next_state.accepted_facts == tuple(
            sorted(
                (
                    fact.model_copy(update={"id": _id("fact", str(next_state.id), str(fact.id))})
                    for fact in facts
                ),
                key=lambda item: item.id,
            )
        )
        if kind == OperationKind.REMOVE:
            assert requirement.id not in next_revisions
        elif kind == OperationKind.UPDATE:
            assert next_revisions[requirement.id] != revisions[requirement.id]
        else:
            assert next_revisions[requirement.id] == revisions[requirement.id]
    with Session(engine) as session:
        retry = apply_amendment(
            session,
            tender_id=decision.tender_id,
            expected=expected,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert retry.status == BatchStatus.ALREADY_APPLIED


@pytest.mark.integration
def test_whitespace_normalized_amendment_application_preserves_quote_offsets_and_state(
    monkeypatch, migrated_schema
):
    engine, _ = migrated_schema
    decision, baseline, sources, requirement, run, execution = case(
        monkeypatch, intent=OperationKind.ADD, records=True
    )
    monkeypatch.undo()
    quote = "Deadline now June"
    source_match = match_evidence(
        ResolvedEvidence(
            inputs=execution.verification.inputs,
            resolution=execution.verification.resolution,
            evidence={"quote": quote},
            page=ParsedPage(
                page_number=1,
                text="Deadline\nnow June",
                status=ParsingStatus.SUCCESS,
            ),
        )
    )
    verification = execution.verification.model_copy(update={"source_match": source_match})
    execution = replace(execution, verification=verification)
    assert execution.verification.source_match.status.value == "unique"
    assert execution.verification.source_match.method == "whitespace_normalized"

    parse_ref = decision.verification_inputs.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(
                id=decision.tender_id, title="Whitespace amendment", created_at=datetime.now(UTC)
            )
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=decision.tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(execution)

    with Session(engine) as session:
        resolved = resolve_amendment_operation(
            session, decision=decision, prior_state=baseline, sources=sources
        )
        assert resolved.accepted is not None
        accepted = resolved.accepted
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    precondition = ApplicationPreconditions(
        prior_state=expected,
        operation_id=accepted.operation.id,
        source_document_id=decision.source_document_id,
        source_sha256=decision.source_sha256,
        operation_sha256=accepted.operation_sha256,
    )
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=decision.tender_id,
            expected=expected,
            decisions=(decision,),
            preconditions=(precondition,),
        )
    assert result.status == BatchStatus.APPLIED
    with Session(engine) as session:
        state = TenderStateRepository(session).get(decision.tender_id)
        assert state is not None
        assert len(state.requirements) == 2
        assert next(item for item in state.requirements if item.id == requirement.id) == requirement
        added = next(item for item in state.requirements if item.id != requirement.id)
        evidence = EvidenceRepository(session).list_by_ids(decision.tender_id, added.evidence_ids)
        assert len(evidence) == 1
        assert evidence[0].quote == quote
        assert (evidence[0].location.start_offset, evidence[0].location.end_offset) == (0, 17)


@pytest.mark.integration
@pytest.mark.parametrize("collision", [False, True])
def test_independent_proposals_share_one_ordered_snapshot(monkeypatch, migrated_schema, collision):
    engine, _ = migrated_schema
    first, baseline, sources, requirement, run, execution = case(
        monkeypatch,
        intent=OperationKind.UPDATE if collision else OperationKind.ADD,
        records=True,
    )
    monkeypatch.undo()
    artifact = deepcopy(run.result_artifact)
    second_proposal = deepcopy(artifact["output"]["proposals"][0])
    second_proposal["target_description"] = "second field"
    artifact["output"]["proposals"].append(second_proposal)
    content = canonical_artifact_bytes(artifact)
    digest = hashlib.sha256(content).hexdigest()
    run = replace(
        run,
        result_artifact=artifact,
        configuration={
            **run.configuration,
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
    )
    first_inputs = first.verification_inputs.model_copy(
        update={"extraction_artifact_sha256": digest}
    )
    second_inputs = first_inputs.model_copy(
        update={
            "candidate": CandidateReference(
                collection="proposals", candidate_index=1, evidence_index=0
            )
        }
    )
    first_execution = PersistedVerificationExecution(
        execution.id,
        first.tender_id,
        execution.verification.model_copy(update={"inputs": first_inputs}),
        execution.policy.model_copy(update={"inputs": first_inputs}),
    )
    second_execution = PersistedVerificationExecution(
        uuid4(),
        first.tender_id,
        execution.verification.model_copy(update={"inputs": second_inputs}),
        execution.policy.model_copy(update={"inputs": second_inputs}),
    )
    first = first.model_copy(update={"verification_inputs": first_inputs})
    second = first.model_copy(
        update={
            "id": uuid4(),
            "verification_inputs": second_inputs,
            "verification_execution_id": second_execution.id,
            "proposal_sha256": proposal_fingerprint(
                AmendmentProposal.model_validate_json(canonical_artifact_bytes(second_proposal))
            ),
            "approved_addition_name": None if collision else "second requirement",
        }
    )
    parse_ref = first_inputs.parse_artifact
    parse = ParseRun(
        id=parse_ref.run_id,
        source_document_id=first.source_document_id,
        source_sha256=first.source_sha256,
        metadata=parser_metadata(ParsingConfig()),
        outcome=ParsingStatus.SUCCESS,
        artifact_sha256=parse_ref.artifact_sha256,
        artifact_size_bytes=1,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=first.tender_id, title="Batch application", created_at=datetime.now(UTC))
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        EvidenceRepository(session).add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=first.tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        DocumentParseRunRepository(session).add(parse)
        VerificationExecutionRepository(session).add(first_execution)
        VerificationExecutionRepository(session).add(second_execution)
    expected = StateReference(
        id=baseline.id, version=baseline.version, as_of_order=baseline.as_of_order
    )
    duplicate_path = second.model_copy(
        update={
            "verification_inputs": first_inputs,
            "verification_execution_id": first_execution.id,
            "proposal_sha256": first.proposal_sha256,
        }
    )
    with Session(engine) as session:
        duplicate_result = apply_amendment(
            session,
            tender_id=first.tender_id,
            expected=expected,
            decisions=(first, duplicate_path),
            preconditions=(),
        )
    assert duplicate_result.status == BatchStatus.CONFLICT
    with Session(engine) as session:
        accepted = [
            resolve_amendment_operation(
                session, decision=decision, prior_state=baseline, sources=sources
            ).accepted
            for decision in (first, second)
        ]
        original_revision = TenderStateRepository(session).revision_map(
            first.tender_id, baseline.id
        )[requirement.id]
    conditions = tuple(
        ApplicationPreconditions(
            prior_state=expected,
            operation_id=item.operation.id,
            source_document_id=first.source_document_id,
            source_sha256=first.source_sha256,
            operation_sha256=item.operation_sha256,
            target=(
                TargetExpectation(
                    requirement_id=requirement.id,
                    revision_id=original_revision,
                )
                if collision
                else None
            ),
        )
        for item in accepted
    )
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=first.tender_id,
            expected=expected,
            decisions=(second, first),
            preconditions=tuple(reversed(conditions)),
        )
    if collision:
        assert result.status == BatchStatus.CONFLICT
        assert len(result.conflict_ids) == 1
        with Session(engine) as session:
            subset = apply_amendment(
                session,
                tender_id=first.tender_id,
                expected=expected,
                decisions=(first,),
                preconditions=(conditions[0],),
            )
        assert subset.status == BatchStatus.CONFLICT
        assert subset.conflict_ids == result.conflict_ids
        with Session(engine) as session:
            assert (
                resolve_conflict(
                    session,
                    tender_id=first.tender_id,
                    review=ConflictReview(
                        conflict_id=result.conflict_ids[0],
                        action=ResolutionAction.ACCEPT,
                        selected_input_id=accepted[0].operation.id,
                        rationale="Selected the first supported update",
                        decided_at=datetime.now(UTC),
                    ),
                )
                == "recorded"
            )
        with Session(engine) as session:
            selected = apply_amendment(
                session,
                tender_id=first.tender_id,
                expected=expected,
                decisions=(first,),
                preconditions=(conditions[0],),
            )
        assert selected.status == BatchStatus.APPLIED
        with Session(engine) as session:
            assert TenderStateRepository(session).get(first.tender_id).version == 2
        return
    assert result.status == BatchStatus.APPLIED
    assert len(result.change_ids) == 2
    with Session(engine) as session:
        state = TenderStateRepository(session).get(first.tender_id)
        revisions = TenderStateRepository(session).revision_map(first.tender_id, state.id)
    assert len(state.requirements) == 3
    assert revisions[requirement.id] == original_revision
    assert state.as_of_order == 1 and state.version == 2
