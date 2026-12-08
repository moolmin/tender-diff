"""Amendment updates that target an explicitly selected accepted fact (real PostgreSQL)."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_reconciliation_operations import case as amendment_case

from app.analysis.context import AnalysisContextError, load_analysis_context
from app.api import analysis as analysis_api
from app.api import reconciliation as reconciliation_api
from app.api import router as document_api
from app.api.config import DocumentAPISettings
from app.db.models import (
    AmendmentAcceptanceRecord,
    ChangeRecordORM,
    ReconciliationConflictRecord,
    TenderStateRecord,
)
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
    UpdateAcceptedFact,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    ProcurementCategory,
)
from app.main import create_app
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsingStatus
from app.parsing.pdfplumber_adapter import parser_metadata
from app.reconciliation.application import (
    BatchStatus,
    apply_amendment,
    build_application_preconditions,
)
from app.reconciliation.models import StateReference
from app.reconciliation.operations import (
    OperationResolutionError,
    OperationResolutionStatus,
    proposal_fingerprint,
    resolve_amendment_operation,
)
from app.verification.models import CandidateReference

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration

CLOSING = "2:00:00 p.m. local time, April 3 2025"
INQUIRY = "March 31, 2:00:00pm"


def _proposal(intent, quote, *, proposed=None, previous=None, target="RFP submission deadline"):
    return AmendmentProposal(
        intent=intent,
        category=ProcurementCategory.DATE,
        target_description=target,
        previous_value=previous,
        proposed_value=proposed,
        evidence=({"page_number": 1, "quote": quote},),
        issue="Needs review" if intent == "clarify" else None,
    )


PROPOSALS = (
    _proposal(OperationKind.UPDATE, "Deadline extended to April 22", proposed="April 22"),
    _proposal(OperationKind.UPDATE, "Deadline extended to May 6", proposed="May 6"),
    _proposal(
        OperationKind.UPDATE,
        "Deadline now June",
        proposed="June",
        previous="May",
        target="deadline",
    ),
)


def _ref(state) -> StateReference:
    return StateReference(id=state.id, version=state.version, as_of_order=state.as_of_order)


def _seed(monkeypatch, engine):
    decision, baseline, sources, requirement, run, execution = amendment_case(
        monkeypatch, records=True
    )
    monkeypatch.undo()
    tender_id = decision.tender_id
    artifact = {
        **run.result_artifact,
        "output": AmendmentDocumentExtraction(proposals=PROPOSALS).model_dump(mode="json"),
    }
    content = canonical_artifact_bytes(artifact)
    digest = sha256(content).hexdigest()
    run = replace(
        run,
        result_artifact=artifact,
        configuration={
            **run.configuration,
            "artifact_sha256": digest,
            "artifact_size_bytes": len(content),
        },
    )
    executions = []
    for index in range(len(PROPOSALS)):
        inputs = decision.verification_inputs.model_copy(
            update={
                "extraction_artifact_sha256": digest,
                "candidate": CandidateReference(
                    collection="proposals", candidate_index=index, evidence_index=0
                ),
            }
        )
        executions.append(
            PersistedVerificationExecution(
                id=uuid4(),
                tender_id=tender_id,
                verification=execution.verification.model_copy(update={"inputs": inputs}),
                policy=execution.policy.model_copy(update={"inputs": inputs}),
            )
        )
    original_evidence = tuple(
        EvidenceSpan(
            id=uuid4(),
            tender_id=tender_id,
            source_document_id=sources[0].id,
            quote=quote,
            location=EvidenceLocation(page=4),
        )
        for quote in ("prior to 2:00:00 p.m. local time, April 3 2025", "Deadline for inquiries")
    )
    facts = tuple(
        AcceptedFact(
            id=uuid4(),
            tender_id=tender_id,
            field_name=name,
            value=TextValue(value=value),
            evidence_ids=(span.id,),
        )
        for name, value, span in zip(
            ("Proposal closing", "Inquiry deadline"),
            (CLOSING, INQUIRY),
            original_evidence,
            strict=True,
        )
    )
    baseline = baseline.model_copy(update={"accepted_facts": facts})
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Fact updates", created_at=datetime.now(UTC))
        )
        for source in sources:
            SourceDocumentRepository(session).add(source)
        evidence = EvidenceRepository(session)
        evidence.add(
            EvidenceSpan(
                id=requirement.evidence_ids[0],
                tender_id=tender_id,
                source_document_id=sources[0].id,
                quote="Original deadline",
                location=EvidenceLocation(page=1),
            )
        )
        for span in original_evidence:
            evidence.add(span)
        TenderStateRepository(session).append(
            baseline,
            {requirement.id: requirement.evidence_ids[0]},
            {requirement.id: sources[0].id},
        )
        ExtractionRunRepository(session).add(run)
        parse_ref = decision.verification_inputs.parse_artifact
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
        for item in executions:
            VerificationExecutionRepository(session).add(item)
    return {
        "tender_id": tender_id,
        "template": decision,
        "baseline": baseline,
        "sources": sources,
        "requirement": requirement,
        "executions": executions,
        "closing": facts[0],
        "inquiry": facts[1],
    }


def _decision(data, index, prior, **update):
    execution = data["executions"][index]
    return data["template"].model_copy(
        update={
            "id": uuid4(),
            "verification_execution_id": execution.id,
            "verification_inputs": execution.verification.inputs,
            "proposal_sha256": proposal_fingerprint(PROPOSALS[index]),
            "prior_state": _ref(prior),
            "selected_target_id": None,
            **update,
        }
    )


def _resolve(engine, data, decision, prior, **kwargs):
    with Session(engine) as session:
        return resolve_amendment_operation(
            session, decision=decision, prior_state=prior, sources=data["sources"], **kwargs
        )


def _preconditions(engine, decisions, prior, data):
    result = []
    with Session(engine) as session:
        for decision in decisions:
            resolution = resolve_amendment_operation(
                session, decision=decision, prior_state=prior, sources=data["sources"]
            )
            assert resolution.accepted is not None, resolution.reason
            result.append(build_application_preconditions(session, prior, resolution.accepted))
    return tuple(result)


def _apply(engine, data, decisions, prior, preconditions=None):
    preconditions = preconditions or _preconditions(engine, decisions, prior, data)
    with Session(engine) as session:
        return apply_amendment(
            session,
            tender_id=data["tender_id"],
            expected=_ref(prior),
            decisions=tuple(decisions),
            preconditions=preconditions,
        )


def _state(engine, tender_id, version=None):
    with Session(engine) as session:
        return TenderStateRepository(session).get(tender_id, version)


def _counts(engine, tender_id):
    with Session(engine) as session:
        return tuple(
            session.scalar(
                select(func.count()).select_from(model).where(model.tender_id == tender_id)
            )
            for model in (TenderStateRecord, ChangeRecordORM)
        )


def _fact(state, name):
    (fact,) = (item for item in state.accepted_facts if item.field_name == name)
    return fact


def _client(monkeypatch, engine):
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    for module in (analysis_api, reconciliation_api, document_api):
        monkeypatch.setattr(module, "get_session_factory", lambda: factory)
    return TestClient(create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000))


def test_fact_update_migration_downgrade_refuses_existing_fact_updates(
    migrated_schema, monkeypatch
):
    # Defined first so the shared schema holds no fact updates before the clean round trip.
    engine, _ = migrated_schema
    config = Config("alembic.ini")
    command.downgrade(config, "c8d4f1a2b670")
    command.upgrade(config, "head")
    data = _seed(monkeypatch, engine)
    v1 = data["baseline"]
    result = _apply(
        engine, data, (_decision(data, 0, v1, selected_fact_id=data["closing"].id),), v1
    )
    assert result.status == BatchStatus.APPLIED
    with pytest.raises(Exception, match="accepted fact amendment updates exist"):
        command.downgrade(config, "c8d4f1a2b670")
    with engine.connect() as connection:
        assert (
            connection.execute(
                select(func.count())
                .select_from(ChangeRecordORM)
                .where(ChangeRecordORM.accepted_fact_id.is_not(None))
            ).scalar_one()
            == 1
        )


def test_fact_update_chain_is_recorded_replayed_and_analysed(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed(monkeypatch, engine)
    tender_id, v1 = data["tender_id"], data["baseline"]
    with Session(engine) as session:
        v1_revisions = TenderStateRepository(session).revision_map(tender_id, v1.id)

    # A1: the selected v1 fact row is updated; everything else is carried unchanged.
    first = _decision(data, 0, v1, selected_fact_id=data["closing"].id)
    resolution = _resolve(engine, data, first, v1)
    assert resolution.status == OperationResolutionStatus.RESOLVED
    assert resolution.candidate_target_ids == ()
    result = _apply(engine, data, (first,), v1)
    assert result.status == BatchStatus.APPLIED, result.reason_code
    v2 = _state(engine, tender_id)
    assert v2.version == 2 and len(result.change_ids) == 1
    closing_v2 = _fact(v2, "Proposal closing")
    assert closing_v2.value == TextValue(value="April 22")
    assert closing_v2.evidence_ids == (resolution.evidence.id,)
    with Session(engine) as session:
        span = EvidenceRepository(session).list_by_ids(tender_id, closing_v2.evidence_ids)
        change = AmendmentRepository(session).get_change(tender_id, result.change_ids[0])
        v2_revisions = TenderStateRepository(session).revision_map(tender_id, v2.id)
    assert span[0].source_document_id == data["sources"][1].id
    inquiry_v2 = _fact(v2, "Inquiry deadline")
    assert (inquiry_v2.value, inquiry_v2.evidence_ids) == (
        data["inquiry"].value,
        data["inquiry"].evidence_ids,
    )
    assert v2_revisions == v1_revisions and v2.requirements == v1.requirements
    assert change.requirement_id is None and change.accepted_fact_id == data["closing"].id
    assert change.previous_value == TextValue(value=CLOSING)
    assert change.new_value == TextValue(value="April 22")

    # N1: a fact row of an earlier snapshot is not a fact of the prior state.
    stale_row = _decision(data, 1, v2, selected_fact_id=data["closing"].id)
    outcome = _resolve(engine, data, stale_row, v2)
    assert (outcome.status, outcome.reason) == (
        OperationResolutionStatus.UNRESOLVED_TARGET,
        "selected_fact_unavailable",
    )
    before = _counts(engine, tender_id)
    with Session(engine) as session:
        refused = apply_amendment(
            session,
            tender_id=tender_id,
            expected=_ref(v2),
            decisions=(stale_row,),
            preconditions=(),
        )
    assert refused.status == BatchStatus.UNRESOLVED
    assert _counts(engine, tender_id) == before

    # N2: a decision bound to v1 cannot resolve or apply against v2.
    second = _decision(data, 1, v2, selected_fact_id=closing_v2.id)
    stale_decision = second.model_copy(update={"prior_state": _ref(v1)})
    with pytest.raises(OperationResolutionError) as stale:
        _resolve(engine, data, stale_decision, v2)
    assert stale.value.code == "stale_prior_state"
    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{tender_id}/amendments/resolve"
        headers = {"host": "localhost:8000"}
        body = {
            "prior_state": _ref(v2).model_dump(mode="json"),
            "source_document_ids": [str(item.id) for item in data["sources"]],
            "decision": stale_decision.model_dump(mode="json"),
        }
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "amendment_unresolved"
        missing = body | {"prior_state": {**body["prior_state"], "id": str(uuid4())}}
        response = client.post(url, headers=headers, json=missing)
        assert (response.status_code, response.json()["error"]["code"]) == (409, "stale_state")
        resolved = client.post(
            url, headers=headers, json=body | {"decision": second.model_dump(mode="json")}
        )
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["preconditions"]["target"] == {
            "requirement_id": None,
            "current_value_sha256": sha256(
                json.dumps({"kind": "text", "value": "April 22"}, separators=(",", ":")).encode()
            ).hexdigest(),
            "revision_id": None,
            "accepted_fact_id": str(closing_v2.id),
        }
    with Session(engine) as session:
        stale = apply_amendment(
            session,
            tender_id=tender_id,
            expected=_ref(v1),
            decisions=(stale_decision,),
            preconditions=(),
        )
    assert (stale.status, stale.reason_code) == (BatchStatus.STALE_STATE, "expected_state_mismatch")
    assert _counts(engine, tender_id) == before

    # A2: the next amendment targets the v2 row of the same fact.
    result = _apply(engine, data, (second,), v2)
    assert result.status == BatchStatus.APPLIED, result.reason_code
    v3 = _state(engine, tender_id)
    assert _fact(v3, "Proposal closing").value == TextValue(value="May 6")
    assert _fact(v3, "Inquiry deadline").evidence_ids == data["inquiry"].evidence_ids

    with _client(monkeypatch, engine) as client:
        url = f"/api/tenders/{tender_id}/analysis"
        headers = {"host": "localhost:8000"}
        body = {"baseline_state_id": str(v1.id), "target_state_id": str(v3.id)}
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 200, response.text
        analysis = response.json()
        # A3: deterministic replay gives identical analysis.
        assert client.post(url, headers=headers, json=body).json() == analysis
    events = analysis["applied_revision_events"]
    findings = sorted(analysis["findings"], key=lambda item: item["from_state_id"] == str(v2.id))
    lineage = str(data["closing"].id)
    assert [event["fact_lineage_id"] for event in events] == [lineage, lineage]
    assert [event["requirement_id"] for event in events] == [None, None]
    assert [event["previous_revision_id"] for event in events] == [
        str(data["closing"].id),
        str(closing_v2.id),
    ]
    assert [event["revision_id"] for event in events] == [
        str(closing_v2.id),
        str(_fact(v3, "Proposal closing").id),
    ]
    assert [item["fact_lineage_id"] for item in findings] == [lineage, lineage]
    assert findings[0]["superseded_by_finding_id"] == findings[1]["finding_id"]
    assert findings[1]["superseded_by_finding_id"] is None
    for finding in findings:
        assert finding["requirement_id"] is None
        assert finding["category"] is None
        assert (finding["materiality"], finding["materiality_reason"]) == (
            "undetermined",
            "prerequisite_unknown",
        )
        assert finding["comparison_reason"] == "normalization_unknown"

    # A3: both persisted operations re-resolve byte-for-byte; reconstruction validates v3.
    with Session(engine) as session:
        for decision, prior in ((first, v1), (second, v2)):
            replayed = resolve_amendment_operation(
                session,
                decision=decision,
                prior_state=prior,
                sources=data["sources"],
                historical_replay=True,
            ).accepted
            persisted = AmendmentRepository(session).get_operation(tender_id, replayed.operation.id)
            assert isinstance(persisted, UpdateAcceptedFact)
            assert persisted == replayed.operation
            assert (
                session.get(AmendmentAcceptanceRecord, persisted.id).operation_sha256
                == replayed.operation_sha256
            )
    with Session(engine) as session:
        context = load_analysis_context(
            session, tender_id=tender_id, baseline_state_id=v1.id, target_state_id=v3.id
        )
        assert context.reconstruction.current_state == v3
        assert context.fact_lineage[_fact(v3, "Proposal closing").id] == data["closing"].id
    before = _counts(engine, tender_id)
    with Session(engine) as session:
        again = apply_amendment(
            session,
            tender_id=tender_id,
            expected=_ref(v1),
            decisions=(first,),
            preconditions=(),
        )
    assert again.status == BatchStatus.ALREADY_APPLIED
    assert _counts(engine, tender_id) == before

    # N11: a tampered carried-over fact breaks replay.
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE accepted_facts SET value = :value WHERE id = :id AND state_id = :state"),
            {
                "value": json.dumps({"kind": "text", "value": "tampered"}),
                "id": _fact(v2, "Inquiry deadline").id,
                "state": v2.id,
            },
        )
    with Session(engine) as session, pytest.raises(AnalysisContextError) as error:
        load_analysis_context(
            session, tender_id=tender_id, baseline_state_id=v1.id, target_state_id=v3.id
        )
    assert str(error.value) == "broken_history:accepted_facts_replay_mismatch"


def test_fact_and_requirement_updates_share_one_snapshot(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed(monkeypatch, engine)
    tender_id, v1, requirement = data["tender_id"], data["baseline"], data["requirement"]
    with Session(engine) as session:
        v1_revisions = TenderStateRepository(session).revision_map(tender_id, v1.id)
    fact = _decision(data, 0, v1, selected_fact_id=data["closing"].id)
    update = _decision(data, 2, v1, selected_target_id=requirement.id)
    result = _apply(engine, data, (fact, update), v1)
    assert result.status == BatchStatus.APPLIED, result.reason_code
    v2 = _state(engine, tender_id)
    assert len(v2.applied_change_ids) == 2
    with Session(engine) as session:
        changes = [
            AmendmentRepository(session).get_change(tender_id, change_id)
            for change_id in v2.applied_change_ids
        ]
        v2_revisions = TenderStateRepository(session).revision_map(tender_id, v2.id)
    by_kind = {change.accepted_fact_id is None: change for change in changes}
    assert by_kind[True].requirement_id == requirement.id
    assert by_kind[True].new_value == TextValue(value="June")
    assert by_kind[False].accepted_fact_id == data["closing"].id
    assert v2_revisions[requirement.id] != v1_revisions[requirement.id]
    assert v2.requirements[0].value == TextValue(value="June")
    assert _fact(v2, "Proposal closing").value == TextValue(value="April 22")
    with Session(engine) as session:
        context = load_analysis_context(
            session, tender_id=tender_id, baseline_state_id=v1.id, target_state_id=v2.id
        )
    assert [item.requirement_id for item in context.net_changes] == [requirement.id]


def test_competing_fact_updates_record_a_fact_conflict(migrated_schema, monkeypatch):
    engine, _ = migrated_schema
    data = _seed(monkeypatch, engine)
    tender_id, v1 = data["tender_id"], data["baseline"]
    decisions = tuple(
        _decision(data, index, v1, selected_fact_id=data["closing"].id) for index in (0, 1)
    )
    before = _counts(engine, tender_id)
    result = _apply(engine, data, decisions, v1)
    assert (result.status, result.reason_code) == (BatchStatus.CONFLICT, "competing_values")
    assert _counts(engine, tender_id) == before
    with Session(engine) as session:
        conflict = session.get(ReconciliationConflictRecord, result.conflict_ids[0])
    reference = conflict.snapshot["reference"]
    assert reference["target_fact_id"] == str(data["closing"].id)
    assert reference["target_requirement_id"] is None
    assert all(item["value_sha256"] for item in conflict.snapshot["inputs"])


@pytest.mark.parametrize(
    ("change", "reason"),
    [("fact", "target_missing"), ("value", "target_value_mismatch")],
)
def test_fact_preconditions_must_match_the_current_fact(
    migrated_schema, monkeypatch, change, reason
):
    engine, _ = migrated_schema
    data = _seed(monkeypatch, engine)
    tender_id, v1 = data["tender_id"], data["baseline"]
    decision = _decision(data, 0, v1, selected_fact_id=data["closing"].id)
    (precondition,) = _preconditions(engine, (decision,), v1, data)
    target = precondition.target.model_copy(
        update=(
            {"accepted_fact_id": data["inquiry"].id}
            if change == "fact"
            else {"current_value_sha256": "0" * 64}
        )
    )
    before = _counts(engine, tender_id)
    result = _apply(
        engine, data, (decision,), v1, (precondition.model_copy(update={"target": target}),)
    )
    assert (result.status, result.reason_code) == (BatchStatus.PRECONDITION_FAILED, reason)
    assert _counts(engine, tender_id) == before


def test_database_binds_fact_changes_to_their_operation_and_from_state(
    migrated_schema, monkeypatch
):
    engine, _ = migrated_schema
    data = _seed(monkeypatch, engine)
    tender_id, v1 = data["tender_id"], data["baseline"]
    result = _apply(
        engine, data, (_decision(data, 0, v1, selected_fact_id=data["closing"].id),), v1
    )
    assert result.status == BatchStatus.APPLIED
    v2 = _state(engine, tender_id)
    source_id = data["sources"][1].id
    value = json.dumps({"kind": "text", "value": "x"})
    operation_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO amendment_operations "
                "(id, tender_id, source_document_id, kind, accepted_fact_id, proposed_value) "
                "VALUES (:id, :tender, :source, 'update', :fact, :value)"
            ),
            {
                "id": operation_id,
                "tender": tender_id,
                "source": source_id,
                "fact": data["closing"].id,
                "value": value,
            },
        )

    def rejected(constraint, statement, **parameters):
        with pytest.raises(IntegrityError) as error, engine.begin() as connection:
            connection.execute(text(statement), parameters)
        assert error.value.orig.diag.constraint_name == constraint

    change = (
        "INSERT INTO change_records (id, tender_id, source_document_id, operation_id, "
        "requirement_id, accepted_fact_id, kind, previous_value, new_value, from_state_id, "
        "to_state_id) VALUES (:id, :tender, :source, :operation, :requirement, :fact, "
        "'update', :value, :value, :from_state, :to_state)"
    )
    valid = {
        "id": uuid4(),
        "tender": tender_id,
        "source": source_id,
        "operation": operation_id,
        "requirement": None,
        "fact": data["closing"].id,
        "value": value,
        "from_state": v1.id,
        "to_state": v2.id,
    }
    rejected(
        "ck_change_records_one_target",
        change,
        **valid | {"requirement": data["requirement"].id},
    )
    rejected("ck_change_records_one_target", change, **valid | {"fact": None})
    later_operation = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO amendment_operations "
                "(id, tender_id, source_document_id, kind, accepted_fact_id, proposed_value) "
                "VALUES (:id, :tender, :source, 'update', :fact, :value)"
            ),
            {
                "id": later_operation,
                "tender": tender_id,
                "source": source_id,
                "fact": _fact(v2, "Proposal closing").id,
                "value": value,
            },
        )
    rejected(
        "fk_change_records_from_state_fact",
        change,
        **valid | {"operation": later_operation, "fact": _fact(v2, "Proposal closing").id},
    )
    rejected("fk_change_records_fact_operation", change, **valid | {"fact": data["inquiry"].id})
    for kind in ("add", "remove"):
        rejected(
            "ck_amendment_operations_fact_target_is_update",
            "INSERT INTO amendment_operations "
            "(id, tender_id, source_document_id, kind, requirement_id, accepted_fact_id, "
            "proposed_name, proposed_value) VALUES (:id, :tender, :source, :kind, "
            ":requirement, :fact, :name, :value)",
            id=uuid4(),
            tender=tender_id,
            source=source_id,
            kind=kind,
            requirement=data["requirement"].id if kind == "add" else None,
            fact=data["closing"].id,
            name="New" if kind == "add" else None,
            value=value if kind == "add" else None,
        )
    # The positive control: the same row with its matching operation and from-state fact.
    with engine.begin() as connection:
        connection.execute(text(change), valid)
