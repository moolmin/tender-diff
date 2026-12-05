from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from threading import Event
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_reconciliation_operations import case as amendment_case

from app.analysis import context as analysis_context
from app.analysis.context import AnalysisContextError, load_analysis_context
from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.db.models import ChangeRecordORM, SourceDocumentRecord, TenderStateRecord
from app.db.repositories import (
    AmendmentRepository,
    DocumentParseRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    PersistedVerificationExecution,
    ReviewDecisionRepository,
    ReviewIssueRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateChange,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.domain.models import (
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    OperationKind,
    ParseRun,
    ReviewIssue,
    SourceDocument,
    Tender,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    ProcurementCategory,
)
from app.extraction.service import ExtractionRun
from app.main import create_app
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation import ApplicationPreconditions
from app.reconciliation.application import BatchStatus, apply_amendment
from app.reconciliation.models import CoverageStatus, TargetExpectation
from app.reconciliation.operations import (
    AmendmentReviewKind,
    OperationResolutionStatus,
    proposal_fingerprint,
    resolve_amendment_operation,
)
from app.reconciliation.reconstruction import DocumentCoverage
from app.verification.models import CandidateReference
from app.verification.policy import HumanDecisionKind, HumanReviewDecision

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def _client(monkeypatch, engine):
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr(analysis_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(reconciliation_api, "get_session_factory", lambda: factory)
    monkeypatch.setattr(document_api, "get_session_factory", lambda: factory)
    return TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
    )


def _seed_case(monkeypatch, engine, *, no_op=False, apply_first=True, second_update=False):
    decision, baseline, sources, requirement, run, execution = amendment_case(
        monkeypatch, records=True
    )
    monkeypatch.undo()
    first_proposal = AmendmentDocumentExtraction.model_validate_json(
        canonical_artifact_bytes(run.result_artifact["output"])
    ).proposals[0]
    if no_op:
        first_proposal = first_proposal.model_copy(
            update={
                "proposed_value": first_proposal.previous_value,
                "evidence": (
                    first_proposal.evidence[0].model_copy(
                        update={"quote": "The deadline remains May"}
                    ),
                ),
            }
        )
    second_proposal = (
        first_proposal.model_copy(
            update={
                "previous_value": "June",
                "proposed_value": "July",
                "evidence": (
                    first_proposal.evidence[0].model_copy(update={"quote": "Deadline is July"}),
                ),
            }
        )
        if second_update
        else AmendmentProposal(
            intent=OperationKind.ADD,
            category=ProcurementCategory.DATE,
            target_description="Site visit date",
            previous_value=None,
            proposed_value="July",
            evidence=(
                first_proposal.evidence[0].model_copy(update={"quote": "Site visit is July"}),
            ),
        )
    )
    artifact = {
        **run.result_artifact,
        "output": AmendmentDocumentExtraction(
            proposals=(first_proposal, second_proposal)
        ).model_dump(mode="json"),
    }
    digest_bytes = canonical_artifact_bytes(artifact)
    digest = sha256(digest_bytes).hexdigest()
    run = replace(
        run,
        result_artifact=artifact,
        configuration={
            **run.configuration,
            "artifact_sha256": digest,
            "artifact_size_bytes": len(digest_bytes),
        },
    )
    inputs_one = decision.verification_inputs.model_copy(
        update={"extraction_artifact_sha256": digest}
    )
    inputs_two = inputs_one.model_copy(
        update={
            "candidate": CandidateReference(
                collection="proposals", candidate_index=1, evidence_index=0
            )
        }
    )
    verification_one = execution.verification.model_copy(update={"inputs": inputs_one})
    policy_one = execution.policy.model_copy(update={"inputs": inputs_one})
    execution_one = replace(execution, verification=verification_one, policy=policy_one)
    execution_two = PersistedVerificationExecution(
        id=uuid4(),
        tender_id=decision.tender_id,
        verification=verification_one.model_copy(update={"inputs": inputs_two}),
        policy=policy_one.model_copy(update={"inputs": inputs_two}),
    )
    decision_one = decision.model_copy(
        update={
            "verification_inputs": inputs_one,
            "proposal_sha256": proposal_fingerprint(first_proposal),
        }
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=decision.tender_id, title="Analysis API", created_at=datetime.now(UTC))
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
        parse_ref = inputs_one.parse_artifact
        DocumentParseRunRepository(session).add(
            ParseRun(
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
        )
        VerificationExecutionRepository(session).add(execution_one)
        VerificationExecutionRepository(session).add(execution_two)

    with Session(engine) as session:
        first = resolve_amendment_operation(
            session, decision=decision_one, prior_state=baseline, sources=sources
        )
        assert first.accepted is not None
        revision_id = TenderStateRepository(session).revision_map(decision.tender_id, baseline.id)[
            requirement.id
        ]
    precondition_one = ApplicationPreconditions(
        prior_state=decision_one.prior_state,
        operation_id=first.accepted.operation.id,
        source_document_id=decision_one.source_document_id,
        source_sha256=decision_one.source_sha256,
        operation_sha256=first.accepted.operation_sha256,
        target=TargetExpectation(requirement_id=requirement.id, revision_id=revision_id),
    )
    if apply_first:
        with Session(engine) as session:
            first_result = apply_amendment(
                session,
                tender_id=decision.tender_id,
                expected=decision_one.prior_state,
                decisions=(decision_one,),
                preconditions=(precondition_one,),
            )
        assert first_result.status == BatchStatus.APPLIED
        assert first_result.resulting_state is not None
        target_two = first_result.resulting_state
    else:
        target_two = baseline
    issue = ReviewIssue(
        tender_id=decision.tender_id,
        kind="ambiguity",
        description="A current review issue for the selected source scope.",
        source_document_ids=(sources[0].id,),
    )
    with Session(engine) as session, session.begin():
        ReviewIssueRepository(session).add(issue)
    decision_two = decision.model_copy(
        update={
            "id": uuid4(),
            "decision": AmendmentReviewKind.ACCEPT,
            "verification_execution_id": execution_two.id,
            "verification_inputs": inputs_two,
            "proposal_sha256": proposal_fingerprint(second_proposal),
            "prior_state": target_two if apply_first else decision_one.prior_state,
            "selected_target_id": requirement.id if second_update else None,
            "approved_addition_name": None if second_update else "Site visit date",
            "rationale": "Explicit local review of the second proposal",
        }
    )
    return {
        "tender_id": decision.tender_id,
        "baseline": baseline,
        "target_two": target_two,
        "sources": sources,
        "run": run,
        "execution": execution_one,
        "decision_one": decision_one,
        "decision_two": decision_two,
        "requirement": requirement,
    }


def _append_decision(engine, tender_id, execution):
    with Session(engine) as session, session.begin():
        return ReviewDecisionRepository(session).append(
            tender_id,
            execution.id,
            HumanReviewDecision(
                decision=HumanDecisionKind.DEFER,
                rationale="Hold for later review.",
                decided_at=datetime.now(UTC),
                policy=execution.policy,
                verification=execution.verification,
            ),
        )


def _apply_seed_second_decision(engine, data):
    decision = data["decision_two"]
    with Session(engine) as session:
        state = TenderStateRepository(session).get(data["tender_id"], decision.prior_state.version)
        assert state is not None
        resolution = resolve_amendment_operation(
            session, decision=decision, prior_state=state, sources=data["sources"]
        )
        assert resolution.accepted is not None
        accepted = resolution.accepted
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(
                ApplicationPreconditions(
                    prior_state=decision.prior_state,
                    operation_id=accepted.operation.id,
                    source_document_id=decision.source_document_id,
                    source_sha256=decision.source_sha256,
                    operation_sha256=accepted.operation_sha256,
                ),
            ),
        )
    assert result.status == BatchStatus.APPLIED, result.reason_code
    return result


def _assert_finding_lineage(findings, records):
    by_id = {record.id: record for record in records}
    finding_ids = {UUID(item["finding_id"]) for item in findings}
    assert finding_ids <= set(by_id)
    for item in findings:
        record = by_id[UUID(item["finding_id"])]
        assert UUID(item["operation_id"]) == record.operation_id
        assert UUID(item["source_document_id"]) == record.source_document_id
        assert UUID(item["from_state_id"]) == record.from_state_id
        assert UUID(item["to_state_id"]) == record.to_state_id


def test_analysis_api_uses_explicit_snapshots_and_proposal_unknown_statuses(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    with Session(engine) as session:
        before_state_count = session.scalar(
            select(func.count())
            .select_from(TenderStateRecord)
            .where(TenderStateRecord.tender_id == data["tender_id"])
        )
        before_change_count = session.scalar(
            select(func.count())
            .select_from(ChangeRecordORM)
            .where(ChangeRecordORM.tender_id == data["tender_id"])
        )
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{data['tender_id']}/analysis"
        headers = {"host": "localhost:8000"}
        body = {
            "baseline_state_id": str(data["baseline"].id),
            "target_state_id": str(data["target_two"].id),
            "proposal_artifact_run_ids": [str(data["run"].id)],
        }
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert len(result["findings"]) == 1
        assert len(result["applied_revision_events"]) == 1
        assert len(result["actions"]) == 2
        assert len(result["current_issues"]) == 1
        assert result["current_coverage"][0]["status"] == "unknown"
        assert result["historical_issue_coverage"]["status"] == "unknown"
        assert result["historical_document_coverage"]["status"] == "unknown"
        proposals = result["proposal_selection"]["items"]
        assert [item["proposal_index"] for item in proposals] == [0, 1]
        assert {item["application_status"] for item in proposals} == {"unknown"}
        assert {item["review_status"] for item in proposals} == {"unknown"}
        assert len({item["identity"] for item in proposals}) == 2
        assert [item["identity"] for item in proposals] == [
            f"{data['run'].id}:{data['sources'][1].id}:0",
            f"{data['run'].id}:{data['sources'][1].id}:1",
        ]
        assert result["proposal_selection"]["status"] == "selected"

        with Session(engine) as session:
            in_range_changes = session.scalars(
                select(ChangeRecordORM).where(
                    ChangeRecordORM.tender_id == data["tender_id"],
                    ChangeRecordORM.to_state_id == data["target_two"].id,
                )
            ).all()
        assert {UUID(item["finding_id"]) for item in result["findings"]} == {
            change.id for change in in_range_changes
        }
        _assert_finding_lineage(result["findings"], in_range_changes)
        event = result["applied_revision_events"][0]
        assert UUID(event["change_id"]) == in_range_changes[0].id
        assert UUID(event["operation_id"]) == in_range_changes[0].operation_id
        assert UUID(event["source_document_id"]) == in_range_changes[0].source_document_id
        assert UUID(event["requirement_id"]) == in_range_changes[0].requirement_id
        assert UUID(event["from_state_id"]) == in_range_changes[0].from_state_id
        assert UUID(event["to_state_id"]) == in_range_changes[0].to_state_id
        with Session(engine) as session:
            persisted_change = AmendmentRepository(session).get_change(
                data["tender_id"], in_range_changes[0].id
            )
        assert tuple(UUID(item) for item in event["evidence_ids"]) == (
            persisted_change.evidence_ids
        )

        empty = client.post(
            url,
            headers=headers,
            json={
                "baseline_state_id": str(data["baseline"].id),
                "target_state_id": str(data["target_two"].id),
            },
        )
        assert empty.status_code == 200
        assert empty.json()["proposal_selection"] == {"status": "not_requested", "items": []}

    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(TenderStateRecord)
                .where(TenderStateRecord.tender_id == data["tender_id"])
            )
            == before_state_count
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(ChangeRecordORM)
                .where(ChangeRecordORM.tender_id == data["tender_id"])
            )
            == before_change_count
        )


def test_analysis_range_survives_later_registrations_and_reports_current_observations(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    _apply_seed_second_decision(engine, data)
    body = {
        "baseline_state_id": str(data["baseline"].id),
        "target_state_id": str(data["target_two"].id),
    }
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{data['tender_id']}/analysis"
        headers = {"host": "localhost:8000"}
        baseline = client.post(url, headers=headers, json=body)
        assert baseline.status_code == 200, baseline.text
        captured = baseline.json()
        next_source = SourceDocument(
            id=uuid4(),
            tender_id=data["tender_id"],
            kind=DocumentKind.AMENDMENT,
            filename="next.pdf",
            content_sha256="c" * 64,
            amendment_order=2,
        )
        later_source = SourceDocument(
            id=uuid4(),
            tender_id=data["tender_id"],
            kind=DocumentKind.AMENDMENT,
            filename="later.pdf",
            content_sha256="f" * 64,
            amendment_order=3,
        )
        unordered_source = SourceDocument(
            id=uuid4(),
            tender_id=data["tender_id"],
            kind=DocumentKind.AMENDMENT,
            filename="unordered.pdf",
            content_sha256="d" * 64,
        )
        next_issue = ReviewIssue(
            id=uuid4(),
            tender_id=data["tender_id"],
            kind="ambiguity",
            description="Review next amendment",
            source_document_ids=(next_source.id,),
            evidence_ids=(uuid4(),),
        )
        unordered_issue = ReviewIssue(
            id=uuid4(),
            tender_id=data["tender_id"],
            kind="ambiguity",
            description="Review unordered amendment",
            source_document_ids=(unordered_source.id,),
        )
        with Session(engine) as session, session.begin():
            SourceDocumentRepository(session).add(next_source)
            SourceDocumentRepository(session).add(later_source)
            SourceDocumentRepository(session).add(unordered_source)
            EvidenceRepository(session).add(
                EvidenceSpan(
                    id=next_issue.evidence_ids[0],
                    tender_id=data["tender_id"],
                    source_document_id=next_source.id,
                    quote="Next amendment evidence",
                    location=EvidenceLocation(page=1),
                )
            )
            ReviewIssueRepository(session).add(next_issue)
            ReviewIssueRepository(session).add(unordered_issue)
        with Session(engine) as session:
            applied_state = TenderStateRepository(session).get(
                data["tender_id"], data["target_two"].version
            )
            assert applied_state is not None
            strict_resolution = resolve_amendment_operation(
                session,
                decision=data["decision_two"],
                prior_state=applied_state,
                sources=data["sources"],
            )
            assert strict_resolution.status == OperationResolutionStatus.UNRESOLVED_ORDER
            assert strict_resolution.reason == "source_sequence_incomplete"
        updated = client.post(url, headers=headers, json=body)
        assert updated.status_code == 200, updated.text
        result = updated.json()
        assert result["finding_scope"] == "historical"
        for key in (
            "findings",
            "applied_revision_events",
            "baseline_state_id",
            "baseline_version",
            "target_state_id",
            "target_version",
        ):
            assert result[key] == captured[key]
        coverage = {item["source_document_id"]: item for item in result["current_coverage"]}
        assert len(coverage) == len(data["sources"]) + 3
        assert coverage[str(next_source.id)]["status"] == "unknown"
        assert coverage[str(later_source.id)]["status"] == "unknown"
        assert coverage[str(unordered_source.id)]["status"] == "unknown"
        assert coverage[str(unordered_source.id)]["reason"] == "amendment_order_missing"
        issue_actions = [item for item in result["actions"] if item["reference"]["issue_ids"]]
        current_issue_ids = {item["id"] for item in result["current_issues"]}
        assert all(item["scope"] == "current" for item in issue_actions)
        cited_issue_ids = {
            issue_id for action in issue_actions for issue_id in action["reference"]["issue_ids"]
        }
        assert cited_issue_ids >= {str(next_issue.id), str(unordered_issue.id)}
        assert cited_issue_ids <= current_issue_ids
        assert {item["id"] for item in result["current_issues"]} >= {
            str(next_issue.id),
            str(unordered_issue.id),
        }


def test_analysis_keeps_broken_applied_order_as_a_409_after_positive_replay(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    unordered = SourceDocument(
        id=uuid4(),
        tender_id=data["tender_id"],
        kind=DocumentKind.AMENDMENT,
        filename="unordered-positive-control.pdf",
        content_sha256="e" * 64,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(unordered)
    body = {
        "baseline_state_id": str(data["baseline"].id),
        "target_state_id": str(data["target_two"].id),
    }
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{data['tender_id']}/analysis"
        headers = {"host": "localhost:8000"}
        positive = client.post(url, headers=headers, json=body)
        assert positive.status_code == 200, positive.text
        with Session(engine) as session, session.begin():
            session.execute(
                update(SourceDocumentRecord)
                .where(SourceDocumentRecord.id == data["sources"][1].id)
                .values(amendment_order=None)
            )
        damaged = client.post(url, headers=headers, json=body)
        assert damaged.status_code == 409, damaged.text
        assert damaged.json()["error"]["code"] == "broken_history"
    with Session(engine) as session:
        with pytest.raises(
            AnalysisContextError, match="broken_history:operation_resolution_failed"
        ):
            # Null order omits the source from replay inputs, wrapping resolver validation.
            load_analysis_context(
                session,
                tender_id=data["tender_id"],
                baseline_state_id=data["baseline"].id,
                target_state_id=data["target_two"].id,
            )


def test_apply_path_rejects_unordered_registration_without_writing_state(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    decision = data["decision_two"]
    unordered = SourceDocument(
        id=uuid4(),
        tender_id=data["tender_id"],
        kind=DocumentKind.AMENDMENT,
        filename="unordered-application.pdf",
        content_sha256="9" * 64,
    )
    with Session(engine) as session, session.begin():
        SourceDocumentRepository(session).add(unordered)
    with Session(engine) as session:
        before = session.scalar(
            select(func.count())
            .select_from(TenderStateRecord)
            .where(TenderStateRecord.tender_id == data["tender_id"])
        )
    # Strict resolution detects the unordered registration despite the selected order-1 source.
    with Session(engine) as session:
        result = apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=decision.prior_state,
            decisions=(decision,),
            preconditions=(
                ApplicationPreconditions(
                    prior_state=decision.prior_state,
                    operation_id=uuid4(),
                    source_document_id=decision.source_document_id,
                    source_sha256=decision.source_sha256,
                    operation_sha256="0" * 64,
                ),
            ),
        )
    assert result.status == BatchStatus.UNRESOLVED
    assert result.reason_code == "amendment_review_unresolved"
    with Session(engine) as session:
        after = session.scalar(
            select(func.count())
            .select_from(TenderStateRecord)
            .where(TenderStateRecord.tender_id == data["tender_id"])
        )
    assert after == before


def test_analysis_api_preserves_incomplete_current_coverage(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    original_observations = analysis_api.assemble_observations
    source_id = data["sources"][0].id

    def incomplete_observations(session, context, **kwargs):
        observations = original_observations(session, context, **kwargs)
        return replace(
            observations,
            current_coverage=(
                DocumentCoverage(
                    source_document_id=source_id,
                    status=CoverageStatus.INCOMPLETE,
                    reason="parsing_failed",
                ),
            ),
        )

    monkeypatch.setattr(analysis_api, "assemble_observations", incomplete_observations)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{data['tender_id']}/analysis",
            headers={"host": "localhost:8000"},
            json={
                "baseline_state_id": str(data["baseline"].id),
                "target_state_id": str(data["target_two"].id),
            },
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["current_coverage"] == [
        {
            "source_document_id": str(data["sources"][0].id),
            "status": "incomplete",
            "reason": "parsing_failed",
            "unresolved_reference_ids": [],
        }
    ]
    assert result["summary"]["coverage"] == {
        "status": "incomplete",
        "reasons": ["incomplete:parsing_failed"],
    }


def test_analysis_api_distinguishes_valid_no_finding_range_from_missing_baseline(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine, no_op=True)
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{data['tender_id']}/analysis"
        headers = {"host": "localhost:8000"}
        valid = client.post(
            url,
            headers=headers,
            json={
                "baseline_state_id": str(data["baseline"].id),
                "target_state_id": str(data["target_two"].id),
            },
        )
        assert valid.status_code == 200, valid.text
        assert valid.json()["findings"] == []
        assert len(valid.json()["applied_revision_events"]) == 1
        assert valid.json()["applied_revision_events"][0]["comparison_reason"] == "identical"
        assert valid.json()["actions"] == [
            action for action in valid.json()["actions"] if action["reference"]["issue_ids"]
        ]
        assert valid.json()["summary"]["finding_count"] == 0
        assert valid.json()["summary"]["coverage"]["status"] == "unknown"
        with Session(engine) as session:
            no_op_change = session.scalar(
                select(ChangeRecordORM).where(
                    ChangeRecordORM.tender_id == data["tender_id"],
                    ChangeRecordORM.to_state_id == data["target_two"].id,
                )
            )
        assert no_op_change is not None
        assert no_op_change.id not in {
            UUID(item["finding_id"]) for item in valid.json()["findings"]
        }

        missing = client.post(
            url,
            headers=headers,
            json={
                "baseline_state_id": str(uuid4()),
                "target_state_id": str(data["target_two"].id),
            },
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "snapshot_not_found"


def test_analysis_api_rejects_invalid_selectors_and_sanitizes_history(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    other = _seed_case(monkeypatch, engine)
    base_url = f"/api/tenders/{data['tender_id']}/analysis"
    headers = {"host": "localhost:8000"}

    with Session(engine) as session, session.begin():
        invalid_digest_artifact = {
            **data["run"].result_artifact,
            "normalization": {
                **data["run"].result_artifact["normalization"],
                "source_sha256": "f" * 64,
            },
        }
        invalid_digest_run = ExtractionRun(
            id=uuid4(),
            source_document_id=data["run"].source_document_id,
            source_sha256=data["run"].source_sha256,
            configuration=data["run"].configuration,
            outcome="success",
            result_artifact=invalid_digest_artifact,
            failure=None,
            started_at=data["run"].started_at,
            finished_at=data["run"].finished_at,
        )
        ExtractionRunRepository(session).add(invalid_digest_run)
        failed_run = ExtractionRun(
            id=uuid4(),
            source_document_id=data["run"].source_document_id,
            source_sha256=data["run"].source_sha256,
            configuration=data["run"].configuration,
            outcome="failed",
            result_artifact=None,
            failure={"details": "private extraction contents"},
            started_at=data["run"].started_at,
            finished_at=data["run"].finished_at,
        )
        ExtractionRunRepository(session).add(failed_run)

    with _client(monkeypatch, engine) as client:
        valid_range = {
            "baseline_state_id": str(data["baseline"].id),
            "target_state_id": str(data["target_two"].id),
        }
        missing_baseline = client.post(
            base_url,
            headers=headers,
            json={"target_state_id": valid_range["target_state_id"]},
        )
        assert missing_baseline.status_code == 422
        assert missing_baseline.json()["error"] == {
            "code": "validation_error",
            "message": "Request is invalid",
        }

        equal = client.post(
            base_url,
            headers=headers,
            json={
                "baseline_state_id": str(data["target_two"].id),
                "target_state_id": str(data["target_two"].id),
            },
        )
        assert equal.status_code == 422
        assert equal.json()["error"]["code"] == "validation_error"

        reversed_range = client.post(
            base_url,
            headers=headers,
            json={
                "baseline_state_id": str(data["target_two"].id),
                "target_state_id": str(data["baseline"].id),
            },
        )
        assert reversed_range.status_code == 422
        assert reversed_range.json()["error"]["code"] == "invalid_snapshot_range"

        cross_tender = client.post(
            base_url,
            headers=headers,
            json={
                **valid_range,
                "target_state_id": str(other["target_two"].id),
            },
        )
        assert cross_tender.status_code == 404
        assert cross_tender.json()["error"]["code"] == "snapshot_not_found"

        missing_run = client.post(
            base_url,
            headers=headers,
            json={
                **valid_range,
                "proposal_artifact_run_ids": [str(uuid4())],
            },
        )
        assert missing_run.status_code == 404
        assert missing_run.json()["error"]["code"] == "proposal_artifact_not_found"
        foreign_run = client.post(
            base_url,
            headers=headers,
            json={
                **valid_range,
                "proposal_artifact_run_ids": [str(other["run"].id)],
            },
        )
        assert foreign_run.status_code == 404
        assert foreign_run.json()["error"]["code"] == "proposal_artifact_not_found"
        invalid_provenance = client.post(
            base_url,
            headers=headers,
            json={
                **valid_range,
                "proposal_artifact_run_ids": [str(invalid_digest_run.id)],
            },
        )
        assert invalid_provenance.status_code == 409
        assert invalid_provenance.json()["error"]["code"] == "proposal_artifact_unavailable"
        failed = client.post(
            base_url,
            headers=headers,
            json={**valid_range, "proposal_artifact_run_ids": [str(failed_run.id)]},
        )
        assert failed.status_code == 409
        assert failed.json()["error"]["code"] == "proposal_artifact_unavailable"
        assert "private extraction contents" not in failed.text
        assert "source_sha256" not in invalid_provenance.text

        with Session(engine) as session, session.begin():
            session.execute(
                delete(TenderStateChange).where(TenderStateChange.state_id == data["target_two"].id)
            )
        broken = client.post(base_url, headers=headers, json=valid_range)
        assert broken.status_code == 409
        assert broken.json() == {
            "error": {
                "code": "broken_history",
                "message": "The selected tender history is incomplete",
            }
        }


def test_analysis_deleted_middle_state_reports_version_gap_as_broken_history(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    tender_id = uuid4()
    state_ids = (uuid4(), uuid4(), uuid4())
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="State gap test", created_at=datetime.now(UTC))
        )
        session.add_all(
            TenderStateRecord(id=state_id, tender_id=tender_id, version=version, as_of_order=0)
            for version, state_id in enumerate(state_ids, start=1)
        )
    with Session(engine) as session, session.begin():
        session.execute(delete(TenderStateRecord).where(TenderStateRecord.id == state_ids[1]))

    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{tender_id}/analysis",
            headers={"host": "localhost:8000"},
            json={"baseline_state_id": str(state_ids[0]), "target_state_id": str(state_ids[2])},
        )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "broken_history"


def test_analysis_missing_loaded_snapshot_maps_to_broken_history(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    original_get = TenderStateRepository.get

    def get_with_missing_snapshot(self, tender_id, version=None):
        if tender_id == data["tender_id"] and version == data["baseline"].version:
            return None
        return original_get(self, tender_id, version)

    monkeypatch.setattr(analysis_context.TenderStateRepository, "get", get_with_missing_snapshot)
    with _client(monkeypatch, engine) as client:
        response = client.post(
            f"/api/tenders/{data['tender_id']}/analysis",
            headers={"host": "localhost:8000"},
            json={
                "baseline_state_id": str(data["baseline"].id),
                "target_state_id": str(data["target_two"].id),
            },
        )

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "broken_history",
            "message": "The selected tender history is incomplete",
        }
    }


def test_analysis_api_snapshot_overlaps_supported_writes_and_fresh_request_sees_batch(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed_case(monkeypatch, engine)
    with Session(engine) as session:
        first_change_ids = {
            change.id
            for change in session.scalars(
                select(ChangeRecordORM).where(
                    ChangeRecordORM.tender_id == data["tender_id"],
                    ChangeRecordORM.to_state_id == data["target_two"].id,
                )
            ).all()
        }
    assert first_change_ids
    ready = Event()
    release = Event()
    snapshot_ready = Event()
    release_snapshot = Event()
    original_loader = analysis_api.load_analysis_context
    phase = {"mode": "before_first_select", "expected_decisions": ()}

    def coordinated_loader(session, **kwargs):
        if phase["mode"] == "before_first_select":
            ready.set()
            assert release.wait(timeout=10)
        context = original_loader(session, **kwargs)
        if phase["mode"] == "after_snapshot":
            snapshot_ready.set()
            assert release_snapshot.wait(timeout=10)
        return context

    original_observations = analysis_api.assemble_observations

    def same_snapshot_decisions(session, context, **kwargs):
        history = ReviewDecisionRepository(session).history(data["tender_id"], data["execution"].id)
        assert tuple(item.id for item in history) == phase["expected_decisions"]
        return original_observations(session, context, **kwargs)

    monkeypatch.setattr(analysis_api, "load_analysis_context", coordinated_loader)
    monkeypatch.setattr(analysis_api, "assemble_observations", same_snapshot_decisions)
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{data['tender_id']}/analysis"
        headers = {"host": "localhost:8000"}
        body = {
            "baseline_state_id": str(data["baseline"].id),
            "target_state_id": str(data["target_two"].id),
            "proposal_artifact_run_ids": [str(data["run"].id)],
        }
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(client.post, url, headers=headers, json=body)
            assert ready.wait(timeout=10)
            before_id = _append_decision(engine, data["tender_id"], data["execution"])
            phase["expected_decisions"] = (before_id,)
            phase["mode"] = "after_snapshot"
            release.set()
            assert snapshot_ready.wait(timeout=10)
            after_id = _append_decision(engine, data["tender_id"], data["execution"])

            with Session(engine) as session:
                prior_state = TenderStateRepository(session).get(
                    data["tender_id"], data["target_two"].version
                )
                assert prior_state is not None
                operation = resolve_amendment_operation(
                    session,
                    decision=data["decision_two"],
                    prior_state=prior_state,
                    sources=data["sources"],
                )
            assert operation.accepted is not None
            precondition = ApplicationPreconditions(
                prior_state=data["target_two"],
                operation_id=operation.accepted.operation.id,
                source_document_id=data["decision_two"].source_document_id,
                source_sha256=data["decision_two"].source_sha256,
                operation_sha256=operation.accepted.operation_sha256,
                target=None,
            )
            with Session(engine) as writer:
                applied = apply_amendment(
                    writer,
                    tender_id=data["tender_id"],
                    expected=data["target_two"],
                    decisions=(data["decision_two"],),
                    preconditions=(precondition,),
                )
            assert applied.status == BatchStatus.APPLIED
            release_snapshot.set()
            response = request.result(timeout=20)
            assert response.status_code == 200, response.text
            snapshot = response.json()
            assert snapshot["target_state_id"] == str(data["target_two"].id)
            assert snapshot["target_version"] == 2
            assert snapshot["finding_scope"] == "current"
            assert len(snapshot["findings"]) == 1
            assert {UUID(item["finding_id"]) for item in snapshot["findings"]} == (first_change_ids)
            assert len(snapshot["actions"]) == 2
            assert len(snapshot["current_issues"]) == 1
            application_statuses = {
                item["application_status"] for item in snapshot["proposal_selection"]["items"]
            }
            assert application_statuses == {"unknown"}
        assert {item["review_status"] for item in snapshot["proposal_selection"]["items"]} == {
            "unknown"
        }

        phase["expected_decisions"] = (before_id, after_id)
        historical = client.post(url, headers=headers, json=body)
        assert historical.status_code == 200
        assert historical.json()["finding_scope"] == "historical"
        historical_actions = historical.json()["actions"]
        finding_actions = [
            action for action in historical_actions if action["reference"]["findings"]
        ]
        issue_actions = [
            action for action in historical_actions if action["reference"]["issue_ids"]
        ]
        assert len(finding_actions) == 1
        assert finding_actions[0]["scope"] == "historical"
        assert len(issue_actions) == 1
        assert issue_actions[0]["scope"] == "current"
        fresh = client.post(
            url,
            headers=headers,
            json={**body, "target_state_id": str(applied.resulting_state.id)},
        )
        assert fresh.status_code == 200, fresh.text
        assert fresh.json()["target_version"] == 3
        assert len(fresh.json()["findings"]) == 2
        assert len(fresh.json()["actions"]) == 3
        assert len(fresh.json()["current_issues"]) == 1
        with Session(engine) as session:
            persisted_changes = session.scalars(
                select(ChangeRecordORM).where(
                    ChangeRecordORM.tender_id == data["tender_id"],
                )
            ).all()
        expected_fresh_ids = first_change_ids | set(applied.change_ids)
        assert {UUID(item["finding_id"]) for item in fresh.json()["findings"]} == (
            expected_fresh_ids
        )
        assert {UUID(item["finding_id"]) for item in snapshot["findings"]} == set(first_change_ids)
        _assert_finding_lineage(snapshot["findings"], persisted_changes)
        _assert_finding_lineage(fresh.json()["findings"], persisted_changes)
        assert (
            fresh.json()["proposal_selection"]["items"] == snapshot["proposal_selection"]["items"]
        )
        with Session(engine) as session:
            history = ReviewDecisionRepository(session).history(
                data["tender_id"], data["execution"].id
            )
        assert tuple(item.id for item in history) == (before_id, after_id)
