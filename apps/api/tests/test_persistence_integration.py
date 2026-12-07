import hashlib
import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.api import tenders as tender_api
from app.api.config import DocumentAPISettings
from app.db.config import get_database_settings
from app.db.models import (
    AcceptedFactEvidence,
    AcceptedFactRecord,
    AmendmentOperationEvidence,
    AmendmentOperationRecord,
    ChangeEvidence,
    ChangeRecordORM,
    DocumentParseRunRecord,
    EvaluationRunRecord,
    EvidenceSpanRecord,
    ExtractedFactEvidence,
    ExtractedFactRecord,
    ExtractionRunRecord,
    ReconciliationConflictRecord,
    RequirementIdentity,
    RequirementRevision,
    RequirementRevisionEvidence,
    ReviewDecisionRecord,
    ReviewIssueEvidence,
    ReviewIssueRecord,
    ReviewIssueSourceDocument,
    SourceDocumentRecord,
    TenderRecord,
    TenderStateChange,
    TenderStateRecord,
    TenderStateRequirement,
    VerificationExecutionRecord,
)
from app.db.repositories import (
    AmendmentRepository,
    DocumentParseRunRepository,
    EvaluationRunRepository,
    EvidenceRepository,
    ExtractionRunRepository,
    FactRepository,
    PersistedReviewDecision,
    PersistedVerificationExecution,
    RepositoryIntegrityError,
    ReviewDecisionRepository,
    ReviewIssueRepository,
    SourceDocumentRepository,
    TenderRepository,
    TenderStateRepository,
    VerificationExecutionRepository,
)
from app.documents.config import DocumentStorageSettings
from app.documents.ingestion import (
    DocumentIngestionService,
    DocumentIngestionStorageError,
    LogicalDocumentConflictError,
    TenderNotFoundError,
)
from app.documents.storage import BlobNotFoundError, BlobStorageError, LocalBlobStorage
from app.documents.validation import InvalidPDFError
from app.domain.models import (
    AcceptedFact,
    ChangeRecord,
    DateValue,
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    ExtractedFact,
    OperationKind,
    ParseRun,
    Requirement,
    ReviewIssue,
    SourceDocument,
    Tender,
    TenderState,
    UpdateRequirement,
    VerificationResult,
)
from app.evaluation.__main__ import _export_artifact, _rescore_artifact
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.extraction_mode import run_extraction_mode
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import (
    AmendmentDocumentExtraction,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.provider import ExtractionConfigurationError, FakeExtractionProvider
from app.extraction.service import ExtractionRun, ProcurementExtractionService
from app.main import create_app
from app.parsing.config import ParsingConfig
from app.parsing.models import (
    ParsedDocument,
    ParsedPage,
    ParsingStatus,
    ParsingWarning,
)
from app.parsing.pdfplumber_adapter import parse_pdf, parser_metadata
from app.parsing.service import DocumentParsingService, ParseArtifactIntegrityError
from app.verification.models import (
    CandidateReference,
    EvidenceResolution,
    EvidenceResolutionStatus,
    EvidenceVerification,
    GeometryMapping,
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

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def migrated_schema():
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    url = make_url(test_url)
    if (
        url.drivername != "postgresql+psycopg"
        or url.database != "tenderdiff_test"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or not url.username
        or url.password is None
    ):
        pytest.fail("TEST_DATABASE_URL must point to local PostgreSQL database tenderdiff_test")

    schema = f"td_test_{uuid4().hex}"
    original_environment = {
        key: os.environ.get(key)
        for key in ("PGOPTIONS", "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
    }
    admin_engine = create_engine(url)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))

    engine = create_engine(url, connect_args={"options": f"-c search_path={schema}"})
    try:
        os.environ["PGOPTIONS"] = f"-c search_path={schema}"
        os.environ["DB_HOST"] = url.host or "127.0.0.1"
        os.environ["DB_PORT"] = str(url.port or 5432)
        os.environ["DB_NAME"] = url.database
        os.environ["DB_USER"] = url.username
        os.environ["DB_PASSWORD"] = url.password
        get_database_settings.cache_clear()
        command.upgrade(Config("alembic.ini"), "head")
        yield engine, schema
    finally:
        get_database_settings.cache_clear()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
        admin_engine.dispose()
        for key, value in original_environment.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _create_verification_case(engine, *, include_parse: bool = True):
    tender_id, document_id = uuid4(), uuid4()
    source_sha = hashlib.sha256(uuid4().bytes).hexdigest()
    candidate = InformationCandidate(
        category=ProcurementCategory.MANDATORY_REQUIREMENT,
        name="minimum quantity",
        status=CandidateStatus.EXTRACTED,
        extracted_value="10 units",
        evidence=({"page_number": 1, "quote": "10 units"},),
    )
    output = OriginalDocumentExtraction(requirements=(candidate,)).model_dump(mode="json")
    normalization = {
        "document_kind": "original",
        "source_document_id": str(document_id),
        "source_sha256": source_sha,
        "version": "procurement-values-v1",
    }
    artifact = {"schema_version": "1", "output": output, "normalization": normalization}
    artifact_bytes = canonical_artifact_bytes(artifact)
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Verification persistence", created_at=now)
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="verification.pdf",
                content_sha256=source_sha,
            )
        )
        extraction = ExtractionRun(
            id=uuid4(),
            source_document_id=document_id,
            source_sha256=source_sha,
            configuration={
                "document_kind": "original",
                "artifact_sha256": artifact_sha,
                "artifact_size_bytes": len(artifact_bytes),
            },
            outcome="success",
            result_artifact=artifact,
            failure=None,
            started_at=now,
            finished_at=now,
        )
        ExtractionRunRepository(session).add(extraction)
        parse_run = None
        if include_parse:
            parse_run = ParseRun(
                id=uuid4(),
                source_document_id=document_id,
                source_sha256=source_sha,
                metadata=parser_metadata(ParsingConfig()),
                outcome=ParsingStatus.SUCCESS,
                artifact_sha256="d" * 64,
                artifact_size_bytes=1,
                started_at=now,
                finished_at=now,
            )
            DocumentParseRunRepository(session).add(parse_run)

    inputs = VerificationInputs(
        extraction_run_id=extraction.id,
        extraction_artifact_sha256=artifact_sha,
        document_kind="original",
        candidate=CandidateReference(
            collection="requirements", candidate_index=0, evidence_index=0
        ),
        source_document_id=document_id,
        source_sha256=source_sha,
        parse_artifact=(
            ParseArtifactReference(run_id=parse_run.id, artifact_sha256="d" * 64)
            if parse_run
            else None
        ),
    )
    verification = EvidenceVerification(
        policy_version="evidence-verification-test-v1",
        implementation_version="verification-implementation-test-v1",
        inputs=inputs,
        resolution=EvidenceResolution(
            status=(
                EvidenceResolutionStatus.RESOLVED
                if parse_run
                else EvidenceResolutionStatus.ARTIFACT_UNAVAILABLE
            ),
            diagnostic=None if parse_run else "parse_unavailable",
        ),
        source_match=SourceMatch(status=SourceMatchStatus.UNASSESSED),
        semantic=SemanticAssessment(status=SemanticStatus.UNASSESSED, diagnostic="not_assessed"),
    )
    policy = AcceptancePolicyResult(
        status=AcceptancePolicyStatus.REVIEW_REQUIRED,
        reason="verification_not_decisive",
        inputs=inputs,
        verification_schema_version=verification.schema_version,
        verification_policy_version=verification.policy_version,
        verification_implementation_version=verification.implementation_version,
    )
    execution = PersistedVerificationExecution(
        id=uuid4(), tender_id=tender_id, verification=verification, policy=policy
    )
    return tender_id, document_id, extraction, parse_run, execution


def _verification_record_values(execution, *, record_id=None):
    inputs = execution.verification.inputs
    return {
        "id": record_id or execution.id,
        "tender_id": execution.tender_id,
        "source_document_id": inputs.source_document_id,
        "source_sha256": inputs.source_sha256,
        "document_kind": inputs.document_kind,
        "extraction_run_id": inputs.extraction_run_id,
        "extraction_artifact_sha256": inputs.extraction_artifact_sha256,
        "candidate_collection": inputs.candidate.collection,
        "candidate_index": inputs.candidate.candidate_index,
        "candidate_evidence_index": inputs.candidate.evidence_index,
        "parse_run_id": inputs.parse_artifact.run_id if inputs.parse_artifact else None,
        "parse_artifact_sha256": (
            inputs.parse_artifact.artifact_sha256 if inputs.parse_artifact else None
        ),
        "verification": execution.verification.model_dump(mode="json"),
        "policy": execution.policy.model_dump(mode="json"),
    }


def _insert_invalid(engine, statement: str, parameters: dict[str, object]) -> None:
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(text(statement), parameters)


def test_parse_run_migration_upgrade_downgrade(migrated_schema) -> None:
    engine, _ = migrated_schema
    config = Config("alembic.ini")
    assert inspect(engine).has_table("document_parse_runs")
    command.downgrade(config, "4a9301c8b4a2")
    assert not inspect(engine).has_table("document_parse_runs")
    command.upgrade(config, "head")
    assert inspect(engine).has_table("document_parse_runs")


def test_extraction_run_migration_upgrade_downgrade(migrated_schema) -> None:
    engine, _ = migrated_schema
    config = Config("alembic.ini")
    assert inspect(engine).has_table("extraction_runs")
    command.downgrade(config, "9d7e4c2a1b60")
    assert not inspect(engine).has_table("extraction_runs")
    command.upgrade(config, "head")
    assert inspect(engine).has_table("extraction_runs")


def test_verification_migration_upgrade_downgrade(migrated_schema) -> None:
    engine, _ = migrated_schema
    config = Config("alembic.ini")
    assert inspect(engine).has_table("verification_executions")
    command.downgrade(config, "2e6bf141a7c9")
    assert not inspect(engine).has_table("verification_executions")
    assert not inspect(engine).has_table("verification_review_decisions")
    command.upgrade(config, "head")
    assert inspect(engine).has_table("verification_executions")
    assert inspect(engine).has_table("verification_review_decisions")


def test_verification_execution_order_migration_downgrade_upgrade(migrated_schema) -> None:
    engine, _ = migrated_schema
    config = Config("alembic.ini")
    columns = {column["name"] for column in inspect(engine).get_columns("verification_executions")}
    assert {"record_sequence", "recorded_at"} <= columns
    command.downgrade(config, "ab91c7d4e620")
    columns = {column["name"] for column in inspect(engine).get_columns("verification_executions")}
    assert "record_sequence" not in columns
    assert "recorded_at" not in columns
    command.upgrade(config, "head")
    columns = {column["name"] for column in inspect(engine).get_columns("verification_executions")}
    assert {"record_sequence", "recorded_at"} <= columns


def test_verification_execution_order_migration_preserves_legacy_nulls(migrated_schema) -> None:
    engine, _ = migrated_schema
    _, _, _, _, execution = _create_verification_case(engine)
    config = Config("alembic.ini")
    command.downgrade(config, "ab91c7d4e620")
    with engine.begin() as connection:
        connection.execute(
            VerificationExecutionRecord.__table__.insert().values(
                **_verification_record_values(execution)
            )
        )
        before = connection.execute(
            text("SELECT id, verification, policy FROM verification_executions WHERE id = :id"),
            {"id": execution.id},
        ).one()
    command.upgrade(config, "head")
    with engine.begin() as connection:
        after = connection.execute(
            text(
                "SELECT id, verification, policy, record_sequence, recorded_at "
                "FROM verification_executions WHERE id = :id"
            ),
            {"id": execution.id},
        ).one()
    assert (after.id, after.verification, after.policy) == (
        before.id,
        before.verification,
        before.policy,
    )
    assert after.record_sequence is None
    assert after.recorded_at is None
    with Session(engine) as session, session.begin():
        inserted = VerificationExecutionRepository(session).add(replace(execution, id=uuid4()))
    assert inserted.record_sequence is not None
    assert inserted.recorded_at is not None


def test_verification_and_policy_decisions_round_trip_as_append_only_history(
    migrated_schema,
) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine)
    with Session(engine) as session, session.begin():
        executions = VerificationExecutionRepository(session)
        executions.add(execution)
        stored = executions.get(tender_id, execution.id)
        assert stored is not None
        assert stored.verification == execution.verification
        assert stored.policy == execution.policy
        assert stored.record_sequence is not None
        assert stored.recorded_at is not None
        assert executions.list_for_inputs(tender_id, execution.verification.inputs) == (stored,)
        decisions = ReviewDecisionRepository(session)
        assert decisions.history(tender_id, execution.id) == ()
        deferred = HumanReviewDecision(
            decision=HumanDecisionKind.DEFER,
            rationale="The evidence needs another human review.",
            decided_at=datetime.now(UTC),
            policy=execution.policy,
            verification=execution.verification,
        )
        first_id = decisions.append(tender_id, execution.id, deferred)
        second_id = decisions.append(tender_id, execution.id, deferred)
        assert first_id != second_id
        assert decisions.get(tender_id, first_id) == PersistedReviewDecision(
            first_id,
            tender_id,
            execution.verification.inputs.source_document_id,
            execution.id,
            deferred,
        )
        history = decisions.history(tender_id, execution.id)
        assert {item.id for item in history} == {first_id, second_id}
        assert all(item.decision == deferred for item in history)
        assert session.scalar(select(AcceptedFactRecord.id)) is None
        assert session.scalar(select(EvidenceSpanRecord.id)) is None


def _eligible_verification_execution(execution, tender_id):
    verification = execution.verification.model_copy(
        update={
            "resolution": EvidenceResolution(status=EvidenceResolutionStatus.RESOLVED),
            "source_match": SourceMatch(
                status=SourceMatchStatus.UNIQUE,
                locations=(
                    VerifiedLocation(
                        source_document_id=execution.verification.inputs.source_document_id,
                        parse_run_id=execution.verification.inputs.parse_artifact.run_id,
                        parse_artifact_sha256=execution.verification.inputs.parse_artifact.artifact_sha256,
                        location=EvidenceLocation(page=1, start_offset=0, end_offset=8),
                        geometry_mapping=GeometryMapping.UNAVAILABLE,
                    ),
                ),
            ),
            "semantic": SemanticAssessment(status=SemanticStatus.SUPPORTED, rule_id="test-v1"),
        }
    )
    policy = AcceptancePolicyResult(
        status=AcceptancePolicyStatus.ELIGIBLE_FOR_HUMAN_DECISION,
        reason="supported_unique_evidence",
        inputs=verification.inputs,
        verification_schema_version=verification.schema_version,
        verification_policy_version=verification.policy_version,
        verification_implementation_version=verification.implementation_version,
    )
    return PersistedVerificationExecution(uuid4(), tender_id, verification, policy)


@pytest.mark.parametrize(
    "conflicting_decision", [HumanDecisionKind.REJECT, HumanDecisionKind.DEFER]
)
def test_review_decision_order_controls_effective_acceptance(
    migrated_schema, conflicting_decision
) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine)
    with Session(engine) as session, session.begin():
        execution = _eligible_verification_execution(execution, tender_id)
        VerificationExecutionRepository(session).add(execution)
        repository = ReviewDecisionRepository(session)
        accept = HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Evidence reviewed and accepted.",
            decided_at=datetime.now(UTC),
            policy=execution.policy,
            verification=execution.verification,
        )
        reject = accept.model_copy(
            update={
                "decision": conflicting_decision,
                "decided_at": datetime(2000, 1, 1, tzinfo=UTC),
            }
        )
        first_id = repository.append(tender_id, execution.id, accept)
        assert (
            repository.require_effective_acceptance(tender_id, execution.id, first_id).id
            == first_id
        )
        second_id = repository.append(tender_id, execution.id, reject)
        with pytest.raises(RepositoryIntegrityError, match="does not authorize"):
            repository.require_effective_acceptance(tender_id, execution.id, first_id)
        later_accept = accept.model_copy(update={"decided_at": datetime(1990, 1, 1, tzinfo=UTC)})
        third_id = repository.append(tender_id, execution.id, later_accept)
        assert (
            repository.require_effective_acceptance(tender_id, execution.id, third_id).id
            == third_id
        )
        with pytest.raises(RepositoryIntegrityError, match="does not authorize"):
            repository.require_effective_acceptance(tender_id, execution.id, first_id)
        assert tuple(item.id for item in repository.history(tender_id, execution.id)) == (
            first_id,
            second_id,
            third_id,
        )


def test_review_order_migration_backfills_only_singleton_histories(migrated_schema) -> None:
    engine, _ = migrated_schema
    singleton = _create_verification_case(engine)
    multiple = _create_verification_case(engine)
    singleton_id, singleton_execution = singleton[0], singleton[4]
    multiple_id = multiple[0]
    with Session(engine) as session, session.begin():
        executions = VerificationExecutionRepository(session)
        executions.add(singleton_execution)
        multiple_execution = _eligible_verification_execution(multiple[4], multiple_id)
        executions.add(multiple_execution)
        singleton_decision = HumanReviewDecision(
            decision=HumanDecisionKind.DEFER,
            rationale="Legacy decision.",
            decided_at=datetime.now(UTC),
            policy=singleton_execution.policy,
            verification=singleton_execution.verification,
        )
        multiple_decision = HumanReviewDecision(
            decision=HumanDecisionKind.ACCEPT,
            rationale="Legacy acceptance.",
            decided_at=datetime.now(UTC),
            policy=multiple_execution.policy,
            verification=multiple_execution.verification,
        )
        repo = ReviewDecisionRepository(session)
        only_id = repo.append(singleton_id, singleton_execution.id, singleton_decision)
        multiple_ids = (
            repo.append(multiple_id, multiple_execution.id, multiple_decision),
            repo.append(multiple_id, multiple_execution.id, multiple_decision),
        )

    alembic = Config("alembic.ini")
    command.downgrade(alembic, "a7c91d4e2f60")
    command.upgrade(alembic, "head")
    with Session(engine) as session:
        orders = {
            row.id: row.decision_order
            for row in session.scalars(
                select(ReviewDecisionRecord).where(
                    ReviewDecisionRecord.id.in_((only_id, *multiple_ids))
                )
            )
        }
        with pytest.raises(RepositoryIntegrityError, match="effective acceptance"):
            ReviewDecisionRepository(session).require_effective_acceptance(
                multiple_id, multiple_execution.id, multiple_ids[0]
            )
    assert orders == {only_id: 1, multiple_ids[0]: None, multiple_ids[1]: None}


def test_tender_api_round_trip_order_pagination_and_unknown_id(
    migrated_schema, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(bind=engine, class_=Session)
    monkeypatch.setattr(tender_api, "get_session_factory", lambda: factory)
    tied_at = datetime(2030, 1, 1, tzinfo=UTC)
    tied = [
        Tender(id=UUID(int=value), title=f"Tie {value}", created_at=tied_at)
        for value in (100, 200, 300)
    ]
    with factory() as session, session.begin():
        repository = TenderRepository(session)
        for tender in tied:
            repository.add(tender)

    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        created = client.post(
            "/api/tenders", headers={"host": "localhost:8000"}, json={"title": "API tender"}
        )
        assert created.status_code == 201
        tender_id = created.json()["id"]
        assert (
            client.get(f"/api/tenders/{tender_id}", headers={"host": "localhost:8000"}).json()
            == created.json()
        )
        ordered = client.get("/api/tenders?limit=3", headers={"host": "localhost:8000"}).json()
        assert [item["id"] for item in ordered] == [
            str(tied[2].id),
            str(tied[1].id),
            str(tied[0].id),
        ]
        page = client.get(
            "/api/tenders?limit=2&offset=1", headers={"host": "localhost:8000"}
        ).json()
        assert [item["id"] for item in page] == [str(tied[1].id), str(tied[0].id)]
        missing = client.get(
            "/api/tenders/00000000-0000-4000-8000-000000000001", headers={"host": "localhost:8000"}
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "tender_not_found"


def test_tender_untrusted_origin_leaves_database_count_unchanged(
    migrated_schema, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(bind=engine, class_=Session)
    monkeypatch.setattr(tender_api, "get_session_factory", lambda: factory)
    with engine.connect() as connection:
        before = connection.scalar(text("SELECT count(*) FROM tenders"))
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        response = client.post(
            "/api/tenders",
            headers={"host": "localhost:8000", "origin": "https://attacker.example"},
            json={"title": "Rejected tender"},
        )
    with engine.connect() as connection:
        after = connection.scalar(text("SELECT count(*) FROM tenders"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "untrusted_origin"
    assert after == before


def test_tender_list_derives_stage_and_solicitation_number_in_one_page_query(
    migrated_schema, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(bind=engine, class_=Session)
    monkeypatch.setattr(tender_api, "get_session_factory", lambda: factory)
    created_at = datetime(2040, 1, 1, tzinfo=UTC)
    ids = {
        stage: UUID(int=index + 1000)
        for index, stage in enumerate(
            ("no_documents", "baseline_pending", "open_issues", "open_conflict", "established")
        )
    }
    with factory() as session, session.begin():
        for stage, tender_id in ids.items():
            solicitation_number = "NT-2040-0001" if stage == "established" else None
            TenderRepository(session).add(
                Tender(
                    id=tender_id,
                    title=stage,
                    solicitation_number=solicitation_number,
                    created_at=created_at,
                )
            )
            if stage == "no_documents":
                continue
            session.add(
                SourceDocumentRecord(
                    id=uuid4(),
                    tender_id=tender_id,
                    kind="original",
                    filename="original.pdf",
                    content_sha256=hashlib.sha256(stage.encode()).hexdigest(),
                )
            )
            if stage == "baseline_pending":
                continue
            session.add(
                TenderStateRecord(id=uuid4(), tender_id=tender_id, version=1, as_of_order=0)
            )
            # A resolved issue must not count as open.
            session.add(
                ReviewIssueRecord(
                    id=uuid4(),
                    tender_id=tender_id,
                    kind="other",
                    description="Resolved",
                    resolved_at=created_at,
                )
            )
        session.flush()
        session.add(
            ReviewIssueRecord(
                id=uuid4(), tender_id=ids["open_issues"], kind="other", description="Open"
            )
        )
        issue_id = uuid4()
        session.add(
            ReviewIssueRecord(
                id=issue_id,
                tender_id=ids["open_conflict"],
                kind="conflict",
                description="Conflict",
                resolved_at=created_at,
            )
        )
        session.flush()
        session.add(
            ReconciliationConflictRecord(
                id="a" * 64,
                tender_id=ids["open_conflict"],
                issue_id=issue_id,
                kind="requirement",
                snapshot={},
                status="open",
            )
        )

    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        items = client.get("/api/tenders?limit=5", headers={"host": "localhost:8000"}).json()
    by_title = {item["title"]: item for item in items}
    assert {title: item["stage"] for title, item in by_title.items()} == {
        "no_documents": "no_documents",
        "baseline_pending": "baseline_pending",
        "open_issues": "open_issues",
        "open_conflict": "open_issues",
        "established": "baseline_established",
    }
    assert by_title["established"]["solicitation_number"] == "NT-2040-0001"
    assert by_title["no_documents"]["solicitation_number"] is None
    # The module shares one schema, and later tests downgrade past the solicitation number
    # column, which refuses while solicitation numbers exist.
    with engine.begin() as connection:
        connection.execute(text("UPDATE tenders SET solicitation_number = NULL"))


def test_verification_repository_rejects_tender_run_and_digest_mismatches(
    migrated_schema,
) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine)
    repository = VerificationExecutionRepository
    with Session(engine) as session:
        with pytest.raises(RepositoryIntegrityError, match="ownership"):
            repository(session).add(replace(execution, tender_id=uuid4()))

        changed_inputs = execution.verification.inputs.model_copy(
            update={"extraction_artifact_sha256": "e" * 64}
        )
        bad_verification = execution.verification.model_copy(update={"inputs": changed_inputs})
        bad_policy = execution.policy.model_copy(update={"inputs": changed_inputs})
        with pytest.raises(RepositoryIntegrityError, match="digest"):
            repository(session).add(
                replace(execution, verification=bad_verification, policy=bad_policy)
            )

        changed_inputs = execution.verification.inputs.model_copy(
            update={"source_sha256": "f" * 64}
        )
        bad_verification = execution.verification.model_copy(update={"inputs": changed_inputs})
        bad_policy = execution.policy.model_copy(update={"inputs": changed_inputs})
        with pytest.raises(RepositoryIntegrityError, match="source ownership"):
            repository(session).add(
                replace(execution, verification=bad_verification, policy=bad_policy)
            )

        changed_inputs = execution.verification.inputs.model_copy(
            update={
                "parse_artifact": ParseArtifactReference(run_id=uuid4(), artifact_sha256="d" * 64)
            }
        )
        bad_verification = execution.verification.model_copy(update={"inputs": changed_inputs})
        bad_policy = execution.policy.model_copy(update={"inputs": changed_inputs})
        with pytest.raises(RepositoryIntegrityError, match="parse run"):
            repository(session).add(
                replace(execution, verification=bad_verification, policy=bad_policy)
            )


def test_verification_repository_preserves_caller_rollback(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine)
    with Session(engine) as session:
        stored = VerificationExecutionRepository(session).add(execution)
        assert stored.record_sequence is not None
        assert stored.recorded_at is not None
        assert VerificationExecutionRepository(session).get(tender_id, execution.id) == stored
        with Session(engine) as other:
            assert VerificationExecutionRepository(other).get(tender_id, execution.id) is None
        session.rollback()
    with Session(engine) as session:
        assert VerificationExecutionRepository(session).get(tender_id, execution.id) is None


def test_verification_execution_order_is_server_assigned_and_constrained(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, first = _create_verification_case(engine)
    with Session(engine) as session, session.begin():
        repository = VerificationExecutionRepository(session)
        supplied = replace(
            first,
            record_sequence=999999,
            recorded_at=datetime(2000, 1, 1, tzinfo=UTC),
        )
        stored_first = repository.add(supplied)
        stored_second = repository.add(replace(first, id=uuid4()))
        assert stored_first.record_sequence is not None
        assert stored_second.record_sequence > stored_first.record_sequence
        assert stored_first.recorded_at != supplied.recorded_at
        assert stored_second.recorded_at is not None

        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(
                VerificationExecutionRecord.__table__.insert().values(
                    id=uuid4(),
                    tender_id=tender_id,
                    source_document_id=first.verification.inputs.source_document_id,
                    source_sha256=first.verification.inputs.source_sha256,
                    document_kind=first.verification.inputs.document_kind,
                    extraction_run_id=first.verification.inputs.extraction_run_id,
                    extraction_artifact_sha256=first.verification.inputs.extraction_artifact_sha256,
                    candidate_collection=first.verification.inputs.candidate.collection,
                    candidate_index=first.verification.inputs.candidate.candidate_index,
                    candidate_evidence_index=first.verification.inputs.candidate.evidence_index,
                    parse_run_id=None,
                    parse_artifact_sha256=None,
                    verification=first.verification.model_dump(mode="json"),
                    policy=first.policy.model_dump(mode="json"),
                    record_sequence=stored_first.record_sequence,
                    recorded_at=stored_first.recorded_at,
                )
            )


def test_verification_execution_order_lock_serializes_per_tender(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, first = _create_verification_case(engine, include_parse=False)
    other_tender_id, _, _, _, other = _create_verification_case(engine, include_parse=False)
    second = replace(first, id=uuid4())
    session_a, session_b = Session(engine), Session(engine)
    try:
        transaction_a = session_a.begin()
        assert session_a.scalar(text("SELECT pg_backend_pid()")) != session_b.scalar(
            text("SELECT pg_backend_pid()")
        )
        stored_first = VerificationExecutionRepository(session_a).add(first)

        session_b.execute(text("SET LOCAL lock_timeout = '150ms'"))
        stored_other = VerificationExecutionRepository(session_b).add(other)
        assert stored_other.tender_id == other_tender_id
        session_b.commit()

        session_b.execute(text("SET LOCAL lock_timeout = '150ms'"))
        with pytest.raises(OperationalError) as blocked:
            VerificationExecutionRepository(session_b).add(second)
        assert blocked.value.orig.sqlstate == "55P03"
        session_b.rollback()

        transaction_a.commit()
        with session_b.begin():
            stored_second = VerificationExecutionRepository(session_b).add(second)
        assert stored_second.tender_id == tender_id
        assert stored_second.record_sequence > stored_first.record_sequence
    finally:
        session_a.close()
        session_b.close()


def test_verification_execution_recording_pair_constraint(migrated_schema) -> None:
    engine, _ = migrated_schema
    _, _, _, _, execution = _create_verification_case(engine, include_parse=False)
    values = _verification_record_values(execution, record_id=uuid4())
    values.update(record_sequence=123456789, recorded_at=None)
    with Session(engine) as session, session.begin():
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(VerificationExecutionRecord.__table__.insert().values(**values))


def test_verification_execution_listing_orders_legacy_then_sequence_pages(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, _, _, _, execution = _create_verification_case(engine, include_parse=False)
    legacy_ids = sorted((uuid4(), uuid4()))
    with Session(engine) as session, session.begin():
        for legacy_id in legacy_ids:
            session.execute(
                VerificationExecutionRecord.__table__.insert().values(
                    **_verification_record_values(execution, record_id=legacy_id),
                    record_sequence=None,
                    recorded_at=None,
                )
            )
        repository = VerificationExecutionRepository(session)
        first = repository.add(execution)
        second = repository.add(replace(execution, id=uuid4()))
        page_one = repository.list_for_tender(tender_id, limit=2, offset=0)
        page_two = repository.list_for_tender(tender_id, limit=2, offset=2)
        complete = repository.list_for_tender(tender_id, limit=10, offset=0)
    expected_ids = [*legacy_ids, execution.id, second.id]
    assert [item.id for item in complete] == expected_ids
    assert [item.id for item in page_one + page_two] == expected_ids
    assert complete[0].record_sequence is None and complete[1].record_sequence is None
    assert complete[2].record_sequence == first.record_sequence
    assert complete[3].record_sequence == second.record_sequence


def test_review_decision_requires_the_exact_stored_verification(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id_a, _, _, _, execution_a = _create_verification_case(engine)
    tender_id_b, _, _, _, execution_b = _create_verification_case(engine)
    with Session(engine) as session, session.begin():
        executions = VerificationExecutionRepository(session)
        executions.add(execution_a)
        executions.add(execution_b)
        decision_b = HumanReviewDecision(
            decision=HumanDecisionKind.DEFER,
            rationale="Review remains incomplete.",
            decided_at=datetime.now(UTC),
            policy=execution_b.policy,
            verification=execution_b.verification,
        )
        with pytest.raises(RepositoryIntegrityError, match="does not match"):
            ReviewDecisionRepository(session).append(tender_id_a, execution_a.id, decision_b)
        assert ReviewDecisionRepository(session).history(tender_id_a, execution_a.id) == ()


def test_verification_owner_foreign_key_is_enforced_by_postgresql(migrated_schema) -> None:
    engine, _ = migrated_schema
    _, _, _, _, execution = _create_verification_case(engine)
    with Session(engine) as session:
        with pytest.raises(IntegrityError):
            session.add(
                VerificationExecutionRecord(
                    id=execution.id,
                    tender_id=uuid4(),
                    source_document_id=execution.verification.inputs.source_document_id,
                    source_sha256=execution.verification.inputs.source_sha256,
                    document_kind=execution.verification.inputs.document_kind,
                    extraction_run_id=execution.verification.inputs.extraction_run_id,
                    extraction_artifact_sha256=execution.verification.inputs.extraction_artifact_sha256,
                    candidate_collection=execution.verification.inputs.candidate.collection,
                    candidate_index=execution.verification.inputs.candidate.candidate_index,
                    candidate_evidence_index=execution.verification.inputs.candidate.evidence_index,
                    parse_run_id=None,
                    parse_artifact_sha256=None,
                    verification=execution.verification.model_dump(mode="json"),
                    policy=execution.policy.model_dump(mode="json"),
                )
            )
            session.flush()
        session.rollback()


def test_extraction_service_persists_artifacts_history_and_terminal_failure(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    source_bytes = pdf_factory(text="Closing date 2026-09-30")
    storage = LocalBlobStorage(tmp_path)
    blob = storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    tender_id, document_id = uuid4(), uuid4()
    source = SourceDocument(
        id=document_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="extraction.pdf",
        content_sha256=blob.sha256,
    )
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Extraction integration", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(source)

    output = OriginalDocumentExtraction(
        metadata=(
            InformationCandidate(
                category=ProcurementCategory.DATE,
                name="closing date",
                status=CandidateStatus.EXTRACTED,
                extracted_value="2026-09-30",
            ),
            InformationCandidate(
                category=ProcurementCategory.FINANCIAL_REQUIREMENT,
                name="minimum revenue",
                status=CandidateStatus.EXTRACTED,
                extracted_value="CAD 1,234.56",
            ),
        )
    )
    settings = DocumentStorageSettings(_env_file=None, root=tmp_path)
    service = ProcurementExtractionService(
        factory, storage, FakeExtractionProvider(output), settings
    )
    service.extract(document_id)
    service.extract(document_id)
    with factory() as session:
        repository = ExtractionRunRepository(session)
        history = repository.history(document_id)
        first_run = next(run for run in history if run.outcome == "success")
        assert repository.get(first_run.id) == first_run
        assert len(history) == 2
        assert (
            history[0].result_artifact["output"]["metadata"][0]["extracted_value"] == "2026-09-30"
        )
        assert history[0].result_artifact["normalization"]["source_sha256"] == blob.sha256
        assert history[0].configuration["prompt_fingerprint"]
        assert history[0].configuration["input_preparation_seconds"] is not None
        normalized = history[0].result_artifact["normalization"]["metadata"][0]
        assert normalized["candidate"]["name"] == "closing date"
        assert normalized["candidate"]["evidence"] == []
        assert normalized["value"]["value"]["value"] == "2026-09-30"
        money = history[0].result_artifact["output"]["metadata"][1]
        normalized_money = history[0].result_artifact["normalization"]["metadata"][1]
        assert money["extracted_value"] == "CAD 1,234.56"
        assert normalized_money["value"]["value"]["value"] == "1234.56"
        assert len({run.id for run in history}) == 2

    failing = ProcurementExtractionService(factory, storage, None, settings)
    with pytest.raises(Exception, match="provider_not_configured"):
        failing.extract(document_id)
    with factory() as session:
        history = ExtractionRunRepository(session).history(document_id)
        failed = next(run for run in history if run.outcome == "failed")
        assert failed.outcome == "failed"
        assert failed.failure == {
            "code": "provider_not_configured",
            "stage": "provider_configuration",
            "validation_errors": [],
        }
        assert failed.result_artifact is None
        assert len(history) == 3


def test_extraction_endpoints_execute_and_return_persisted_artifact(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setattr(
        "app.api.router.OpenAIExtractionProvider",
        lambda _: FakeExtractionProvider(OriginalDocumentExtraction()),
    )
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    source_bytes = pdf_factory(text="API extraction source")
    storage = LocalBlobStorage(tmp_path)
    blob = storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    tender_id, document_id = uuid4(), uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Extraction API", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="api-extraction.pdf",
                content_sha256=blob.sha256,
            )
        )
    app = create_app(
        DocumentAPISettings(enabled=True, extraction_enabled=True, artifact_limit_bytes=2_000_000)
    )
    headers = {"host": "localhost:8000"}
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        empty_history = client.get(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert empty_history.status_code == 200
        assert empty_history.json() == []
        started = client.post(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert started.status_code == 201
        run = started.json()
        assert run["outcome"] == "success"
        assert run["document_kind"] == "original"
        assert run["strategy"] == "native_pdf"
        assert run["normalization_version"] == "procurement-values-v1"
        assert run["artifact_available"] is True
        second = client.post(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert second.status_code == 201
        detail = client.get(f"/api/extraction-runs/{run['id']}", headers=headers)
        assert detail.status_code == 200
        history = client.get(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert [item["id"] for item in history.json()] == [second.json()["id"], run["id"]]
        artifact = client.get(f"/api/extraction-runs/{run['id']}/artifact", headers=headers)
        assert artifact.status_code == 200, artifact.json()
        assert artifact.headers["content-type"].startswith(
            "application/vnd.tenderdiff.extraction+json"
        )
        assert artifact.json()["schema_version"] == "1"
        assert artifact.json()["output"]["document_kind"] == "original"
        assert hashlib.sha256(artifact.content).hexdigest() == run["artifact_sha256"]
        assert len(artifact.content) == run["artifact_size_bytes"]
        limited_app = create_app(DocumentAPISettings(enabled=True, artifact_limit_bytes=1))
        with TestClient(limited_app, client=("127.0.0.1", 50000)) as limited_client:
            limited = limited_client.get(
                f"/api/extraction-runs/{run['id']}/artifact", headers=headers
            )
        assert limited.status_code == 409
        assert limited.json()["error"]["code"] == "artifact_unavailable"
    with factory() as session:
        assert (
            session.scalar(
                select(TenderStateRecord.id).where(TenderStateRecord.tender_id == tender_id)
            )
            is None
        )


def test_extraction_api_persists_failed_runs_and_rejects_corrupt_artifacts(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setattr(
        "app.api.router.OpenAIExtractionProvider",
        lambda _: (_ for _ in ()).throw(ExtractionConfigurationError("api_key_required")),
    )
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    source_bytes = pdf_factory(text="Provider configuration is intentionally absent")
    storage = LocalBlobStorage(tmp_path)
    blob = storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    tender_id, document_id = uuid4(), uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Failed extraction", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.AMENDMENT,
                filename="api-amendment.pdf",
                content_sha256=blob.sha256,
                amendment_order=1,
            )
        )
    app = create_app(DocumentAPISettings(enabled=True, extraction_enabled=True))
    headers = {"host": "localhost:8000"}
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        failed = client.post(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert failed.status_code == 201
        run = failed.json()
        assert run["outcome"] == "failed"
        assert run["document_kind"] == "amendment"
        assert run["failure_code"] == "provider_not_configured"
        assert run["artifact_available"] is False
        history = client.get(
            f"/api/documents/{document_id}/extraction-runs", headers=headers
        ).json()
        assert [item["id"] for item in history] == [run["id"]]
        unavailable = client.get(f"/api/extraction-runs/{run['id']}/artifact", headers=headers)
        assert unavailable.status_code == 409
        assert unavailable.json()["error"]["code"] == "artifact_unavailable"

        # A valid success fixture is inserted through the service, then corrupted in PostgreSQL.
        monkeypatch.setattr(
            "app.api.router.OpenAIExtractionProvider",
            lambda _: FakeExtractionProvider(AmendmentDocumentExtraction()),
        )
        succeeded = client.post(f"/api/documents/{document_id}/extraction-runs", headers=headers)
        assert succeeded.status_code == 201
        assert succeeded.json()["outcome"] == "success"
        run_id = UUID(succeeded.json()["id"])
        with factory.begin() as session:
            record = session.get(ExtractionRunRecord, run_id)
            record.result_artifact = record.result_artifact | {"schema_version": "999"}
        corrupt = client.get(f"/api/extraction-runs/{run_id}/artifact", headers=headers)
        assert corrupt.status_code == 409
        assert corrupt.json()["error"]["code"] == "artifact_unavailable"
        for malformed_artifact in ([], "corrupt"):
            with factory.begin() as session:
                record = session.get(ExtractionRunRecord, run_id)
                record.result_artifact = malformed_artifact
            malformed = client.get(f"/api/extraction-runs/{run_id}/artifact", headers=headers)
            assert malformed.status_code == 409
            assert malformed.json()["error"]["code"] == "artifact_unavailable"
    with factory() as session:
        assert (
            session.scalar(
                select(TenderStateRecord.id).where(TenderStateRecord.tender_id == tender_id)
            )
            is None
        )


def test_extraction_run_constraints_enforce_source_hash_and_terminal_shape(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id = uuid4(), uuid4()
    digest = "a" * 64
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Extraction constraints", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="constraint.pdf",
                content_sha256=digest,
            )
        )
    now = datetime.now(UTC)
    statement = (
        "INSERT INTO extraction_runs "
        "(id, source_document_id, source_sha256, configuration, outcome, result_artifact, "
        "failure, started_at, finished_at) VALUES (:id, :source, :sha, '{}'::jsonb, :outcome, "
        "CAST(:artifact AS jsonb), CAST(:failure AS jsonb), :started, :finished)"
    )
    base = {
        "source": str(document_id),
        "sha": digest,
        "outcome": "failed",
        "artifact": None,
        "failure": '{"code":"safe_failure"}',
        "started": now,
        "finished": now,
    }
    for invalid in (
        base | {"id": str(uuid4()), "sha": "b" * 64},
        base | {"id": str(uuid4()), "sha": "bad"},
        base | {"id": str(uuid4()), "outcome": "running"},
        base | {"id": str(uuid4()), "outcome": "success", "failure": None},
    ):
        _insert_invalid(engine, statement, invalid)


def test_parse_orchestration_persists_repeated_runs_and_reloads_artifact(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    source_bytes = pdf_factory(text="Café — procurement deadline")
    digest = hashlib.sha256(source_bytes).hexdigest()
    tender_id = uuid4()
    storage = LocalBlobStorage(tmp_path)
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Parse run tender", created_at=datetime.now(UTC))
        )
    with Session(engine) as session:
        ingested = DocumentIngestionService(session, storage).ingest(
            io.BytesIO(source_bytes),
            tender_id=tender_id,
            kind=DocumentKind.ORIGINAL,
            filename="source.pdf",
        )
        document_id = ingested.document.id
        session.commit()

    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(
        factory,
        storage,
        DocumentStorageSettings(
            root=tmp_path,
            max_file_size_bytes=1_000_000,
            max_artifact_size_bytes=2_000_000,
        ),
    )
    first = service.parse(document_id)
    second = service.parse(document_id)
    alternate = DocumentParsingService(
        factory,
        storage,
        DocumentStorageSettings(
            root=tmp_path,
            max_file_size_bytes=1_000_000,
            max_artifact_size_bytes=2_000_000,
        ),
        config=ParsingConfig(x_tolerance=4),
    ).parse(document_id)
    with ThreadPoolExecutor(max_workers=2) as executor:
        concurrent = list(executor.map(lambda _: service.parse(document_id), range(2)))
    assert first.run.outcome == ParsingStatus.SUCCESS
    assert first.run.artifact_sha256 == second.run.artifact_sha256
    assert alternate.run.artifact_sha256 != first.run.artifact_sha256
    assert len({run.run.id for run in concurrent}) == 2
    assert {run.run.artifact_sha256 for run in concurrent} == {first.run.artifact_sha256}
    assert first.run.id != second.run.id
    assert first.document is not None and first.document.pages[0].text
    assert service.load_run(first.run.id).document == first.document
    with storage.open(digest) as stored:
        assert stored.read() == source_bytes
    with factory() as session:
        history = DocumentParseRunRepository(session).history(document_id)
    assert [run.id for run in history[:3]] == [first.run.id, second.run.id, alternate.run.id]
    assert {run.id for run in history[3:]} == {run.run.id for run in concurrent}
    artifact_digest = first.run.artifact_sha256
    artifact_path = (
        tmp_path / "blobs" / artifact_digest[:2] / artifact_digest[2:4] / artifact_digest
    )
    artifact_path.chmod(0o644)
    artifact_path.write_bytes(b"corrupt")
    with pytest.raises(ParseArtifactIntegrityError):
        service.load_run(first.run.id)


def test_http_document_parse_history_and_verified_artifact_end_to_end(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    source_bytes = pdf_factory(text="HTTP procurement deadline")
    tender_id = uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="HTTP API tender", created_at=datetime.now(UTC))
        )

    application = create_app(DocumentAPISettings(enabled=True, artifact_limit_bytes=2_000_000))
    headers = {"host": "localhost:8000"}
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        missing_tender = client.post(
            f"/api/tenders/{uuid4()}/documents",
            headers=headers,
            files={"file": ("missing.pdf", source_bytes, "application/pdf")},
            data={"kind": "original"},
        )
        assert missing_tender.status_code == 404
        assert not (tmp_path / "blobs").exists()

        upload = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("original.pdf", source_bytes, "application/pdf")},
            data={"kind": "original"},
        )
        assert upload.status_code == 201
        document = upload.json()
        storage = LocalBlobStorage(tmp_path)
        with storage.open(document["content_sha256"]) as original:
            assert original.read() == source_bytes

        duplicate = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("renamed.pdf", source_bytes, "application/pdf")},
            data={"kind": "original"},
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["id"] == document["id"]

        conflict = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("conflict.pdf", source_bytes, "application/pdf")},
            data={"kind": "amendment", "amendment_order": "1"},
        )
        assert conflict.status_code == 409

        amendment_bytes = pdf_factory(text="Amended procurement deadline")
        amendment = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("amendment-1.pdf", amendment_bytes, "application/pdf")},
            data={"kind": "amendment", "amendment_order": "1"},
        )
        assert amendment.status_code == 201
        documents = client.get(f"/api/tenders/{tender_id}/documents", headers=headers)
        assert [row["id"] for row in documents.json()] == [document["id"], amendment.json()["id"]]

        first = client.post(f"/api/documents/{document['id']}/parse-runs", headers=headers)
        second = client.post(f"/api/documents/{document['id']}/parse-runs", headers=headers)
        assert first.status_code == second.status_code == 201
        assert first.json()["id"] != second.json()["id"]
        assert first.json()["outcome"] == "success"

        history = client.get(
            f"/api/documents/{document['id']}/parse-runs?limit=1&offset=0", headers=headers
        )
        assert history.status_code == 200
        assert len(history.json()) == 1
        assert history.json()[0]["id"] == first.json()["id"]
        details = client.get(f"/api/documents/{document['id']}", headers=headers)
        assert "pages" not in details.json()

        artifact = client.get(f"/api/parse-runs/{first.json()['id']}/artifact", headers=headers)
        assert artifact.status_code == 200
        assert artifact.headers["content-type"].startswith(
            "application/vnd.tenderdiff.parsed-document+json"
        )
        digest = first.json()["artifact_sha256"]
        with storage.open(digest) as stored:
            assert artifact.content == stored.read()
        assert second.json()["artifact_sha256"] == digest

        artifact_path = tmp_path / "blobs" / digest[:2] / digest[2:4] / digest
        artifact_path.chmod(0o644)
        artifact_path.write_bytes(b"corrupt")
        corrupted = client.get(f"/api/parse-runs/{second.json()['id']}/artifact", headers=headers)
        assert corrupted.status_code == 409
        assert corrupted.json()["error"]["code"] == "artifact_unavailable"

        missing_blob_document = SourceDocument(
            tender_id=tender_id,
            kind=DocumentKind.AMENDMENT,
            filename="missing-blob.pdf",
            content_sha256="a" * 64,
            amendment_order=2,
        )
        with factory.begin() as session:
            SourceDocumentRepository(session).add(missing_blob_document)
        failed = client.post(
            f"/api/documents/{missing_blob_document.id}/parse-runs", headers=headers
        )
        assert failed.status_code == 201
        assert failed.json()["outcome"] == "failed"
        assert failed.json()["failure_code"] == "source_blob_missing"
        unavailable = client.get(f"/api/parse-runs/{failed.json()['id']}/artifact", headers=headers)
        assert unavailable.status_code == 409


def test_http_upload_rejects_encrypted_and_oversized_without_publishing(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    exact_pdf = pdf_factory(text="Exact file boundary")
    encrypted_pdf = pdf_factory(password="secret")
    exact_pdf += b" " * max(0, len(encrypted_pdf) - len(exact_pdf))
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", str(len(exact_pdf)))
    tender_id, oversized_tender_id = uuid4(), uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Upload boundary tender", created_at=datetime.now(UTC))
        )
        TenderRepository(session).add(
            Tender(
                id=oversized_tender_id,
                title="Oversized upload tender",
                created_at=datetime.now(UTC),
            )
        )

    application = create_app(DocumentAPISettings(enabled=True))
    headers = {"host": "localhost:8000"}
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        accepted = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("exact.pdf", exact_pdf, "application/pdf")},
            data={"kind": "original"},
        )
        assert accepted.status_code == 201

        encrypted = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("encrypted.pdf", encrypted_pdf, "application/pdf")},
            data={"kind": "original"},
        )
        assert encrypted.status_code == 422
        assert encrypted.json()["error"]["code"] == "invalid_pdf"

        oversized_pdf = exact_pdf + b"x"
        oversized = client.post(
            f"/api/tenders/{oversized_tender_id}/documents",
            headers=headers,
            files={"file": ("oversized.pdf", oversized_pdf, "application/pdf")},
            data={"kind": "original"},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error"]["code"] == "file_too_large"

    storage = LocalBlobStorage(tmp_path)
    for invalid_pdf in (encrypted_pdf, oversized_pdf):
        digest = hashlib.sha256(invalid_pdf).hexdigest()
        with pytest.raises(BlobNotFoundError):
            storage.open(digest)
    with factory() as session:
        assert len(SourceDocumentRepository(session).list_for_tender(tender_id)) == 1
        assert SourceDocumentRepository(session).list_for_tender(oversized_tender_id) == ()


def test_http_image_only_pdf_is_accepted(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    tender_id = uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Image-only tender", created_at=datetime.now(UTC))
        )
    image_pdf = pdf_factory(image_only=True)
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        response = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers={"host": "localhost:8000"},
            files={"file": ("scan.pdf", image_pdf, "application/pdf")},
            data={"kind": "original"},
        )
    assert response.status_code == 201


def test_http_artifact_limit_includes_exact_size_and_rejects_one_byte_less(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    tender_id = uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Artifact limit tender", created_at=datetime.now(UTC))
        )
    with TestClient(
        create_app(DocumentAPISettings(enabled=True, artifact_limit_bytes=2_000_000)),
        client=("127.0.0.1", 50000),
    ) as client:
        upload = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers={"host": "localhost:8000"},
            files={
                "file": ("source.pdf", pdf_factory(text="Artifact boundary"), "application/pdf")
            },
            data={"kind": "original"},
        )
        run = client.post(
            f"/api/documents/{upload.json()['id']}/parse-runs",
            headers={"host": "localhost:8000"},
        )
        assert upload.status_code == run.status_code == 201
        run_id = run.json()["id"]
        artifact_size = run.json()["artifact_size_bytes"]

    exact_app = create_app(DocumentAPISettings(enabled=True, artifact_limit_bytes=artifact_size))
    with TestClient(exact_app, client=("127.0.0.1", 50000)) as client:
        exact = client.get(f"/api/parse-runs/{run_id}/artifact", headers={"host": "localhost:8000"})
    assert exact.status_code == 200
    assert len(exact.content) == artifact_size

    short_app = create_app(
        DocumentAPISettings(enabled=True, artifact_limit_bytes=artifact_size - 1)
    )
    with TestClient(short_app, client=("127.0.0.1", 50000)) as client:
        short = client.get(f"/api/parse-runs/{run_id}/artifact", headers={"host": "localhost:8000"})
    assert short.status_code == 409
    assert short.json()["error"]["code"] == "artifact_unavailable"


def test_http_artifact_rejects_unsupported_schema_and_inconsistent_metadata(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))
    tender_id = uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Artifact integrity tender", created_at=datetime.now(UTC))
        )
    storage = LocalBlobStorage(tmp_path)
    headers = {"host": "localhost:8000"}
    with TestClient(
        create_app(DocumentAPISettings(enabled=True, artifact_limit_bytes=2_000_000)),
        client=("127.0.0.1", 50000),
    ) as client:
        upload = client.post(
            f"/api/tenders/{tender_id}/documents",
            headers=headers,
            files={"file": ("source.pdf", pdf_factory(text="Integrity checks"), "application/pdf")},
            data={"kind": "original"},
        )
        run = client.post(f"/api/documents/{upload.json()['id']}/parse-runs", headers=headers)
        assert upload.status_code == run.status_code == 201
        run_id = UUID(run.json()["id"])

        artifact = client.get(f"/api/parse-runs/{run_id}/artifact", headers=headers)
        artifact_json = json.loads(artifact.content)

        def replace_recorded_artifact(content: bytes) -> None:
            stored = storage.store(io.BytesIO(content), max_bytes=2_000_000)
            with factory.begin() as session:
                record = session.get(DocumentParseRunRecord, run_id)
                assert record is not None
                record.artifact_sha256 = stored.sha256
                record.artifact_size_bytes = stored.size_bytes

        artifact_json["metadata"]["artifact_schema_version"] = "999"
        replace_recorded_artifact(
            json.dumps(artifact_json, separators=(",", ":"), sort_keys=True).encode()
        )
        unsupported = client.get(f"/api/parse-runs/{run_id}/artifact", headers=headers)
        assert unsupported.status_code == 409
        assert unsupported.json()["error"]["code"] == "artifact_unavailable"

        artifact_json["metadata"]["artifact_schema_version"] = "2"
        artifact_json["source_sha256"] = "f" * 64
        replace_recorded_artifact(
            json.dumps(artifact_json, separators=(",", ":"), sort_keys=True).encode()
        )
        inconsistent = client.get(f"/api/parse-runs/{run_id}/artifact", headers=headers)
        assert inconsistent.status_code == 409
        assert inconsistent.json()["error"]["code"] == "artifact_unavailable"


def test_http_exact_total_request_body_boundary(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    monkeypatch.setattr("app.api.router.get_session_factory", lambda: factory)
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))

    def multipart(pdf_bytes: bytes, boundary: str) -> bytes:
        return (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\n'
                "original\r\n"
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                'filename="source.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
            ).encode()
            + pdf_bytes
            + f"\r\n--{boundary}--\r\n".encode()
        )

    first_tender, second_tender = uuid4(), uuid4()
    with factory.begin() as session:
        TenderRepository(session).add(
            Tender(id=first_tender, title="Exact request tender", created_at=datetime.now(UTC))
        )
        TenderRepository(session).add(
            Tender(id=second_tender, title="Rejected request tender", created_at=datetime.now(UTC))
        )
    exact_pdf = pdf_factory(text="Exact request body")
    exact_body = multipart(exact_pdf, "exact-boundary")
    exact_app = create_app(
        DocumentAPISettings(enabled=True, request_body_limit_bytes=len(exact_body))
    )
    with TestClient(exact_app, client=("127.0.0.1", 50000)) as client:
        accepted = client.post(
            f"/api/tenders/{first_tender}/documents",
            headers={
                "host": "localhost:8000",
                "content-type": "multipart/form-data; boundary=exact-boundary",
            },
            content=exact_body,
        )
    assert accepted.status_code == 201

    rejected_pdf = pdf_factory(text="Over request body limit")
    rejected_body = multipart(rejected_pdf, "rejected-boundary")
    rejected_app = create_app(
        DocumentAPISettings(enabled=True, request_body_limit_bytes=len(rejected_body) - 1)
    )
    with TestClient(rejected_app, client=("127.0.0.1", 50000)) as client:
        rejected = client.post(
            f"/api/tenders/{second_tender}/documents",
            headers={
                "host": "localhost:8000",
                "content-type": "multipart/form-data; boundary=rejected-boundary",
            },
            content=rejected_body,
        )
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == "request_too_large"
    with pytest.raises(BlobNotFoundError):
        LocalBlobStorage(tmp_path).open(hashlib.sha256(rejected_pdf).hexdigest())
    with factory() as session:
        assert SourceDocumentRepository(session).list_for_tender(second_tender) == ()


def test_missing_original_blob_is_recorded_as_failed_run(migrated_schema, tmp_path) -> None:
    engine, _ = migrated_schema
    tender_id, document_id, malformed_document_id = uuid4(), uuid4(), uuid4()
    malformed_pdf = b"not a PDF"
    malformed_digest = hashlib.sha256(malformed_pdf).hexdigest()
    storage = LocalBlobStorage(tmp_path)
    storage.store(io.BytesIO(malformed_pdf), max_bytes=len(malformed_pdf))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Missing blob tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="missing.pdf",
                content_sha256="a" * 64,
            )
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=malformed_document_id,
                tender_id=tender_id,
                kind=DocumentKind.AMENDMENT,
                filename="malformed.pdf",
                content_sha256=malformed_digest,
                amendment_order=1,
            )
        )
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(factory, storage, DocumentStorageSettings(root=tmp_path))
    result = service.parse(document_id)
    assert result.run.outcome == ParsingStatus.FAILED
    assert result.run.failure_code == "source_blob_missing"
    assert result.run.artifact_sha256 is None
    malformed = service.parse(malformed_document_id)
    assert malformed.run.failure_code == "pdf_parsing_failed"
    assert malformed.run.artifact_sha256 is None


def test_parse_orchestration_persists_partial_and_failed_artifacts(
    migrated_schema, tmp_path, pdf_factory, monkeypatch
) -> None:
    engine, _ = migrated_schema
    partial_bytes = pdf_factory(page_count=2, text="Successful page")
    failed_bytes = pdf_factory(text="Parser failure")
    partial_digest = hashlib.sha256(partial_bytes).hexdigest()
    failed_digest = hashlib.sha256(failed_bytes).hexdigest()
    tender_id, partial_id, failed_id = uuid4(), uuid4(), uuid4()
    storage = LocalBlobStorage(tmp_path)
    storage.store(io.BytesIO(partial_bytes), max_bytes=len(partial_bytes))
    storage.store(io.BytesIO(failed_bytes), max_bytes=len(failed_bytes))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Partial parsing tender", created_at=datetime.now(UTC))
        )
        for document_id, digest, filename, order in (
            (partial_id, partial_digest, "partial.pdf", None),
            (failed_id, failed_digest, "failed.pdf", 1),
        ):
            SourceDocumentRepository(session).add(
                SourceDocument(
                    id=document_id,
                    tender_id=tender_id,
                    kind=DocumentKind.ORIGINAL if order is None else DocumentKind.AMENDMENT,
                    filename=filename,
                    content_sha256=digest,
                    amendment_order=order,
                )
            )

    real_parse_pdf = parse_pdf

    # Real PDFs are opened and parsed first; injected outcomes isolate orchestration handling.
    def controlled_parse(stream, **kwargs):
        parsed = real_parse_pdf(stream, **kwargs)
        if parsed.source_sha256 == partial_digest:
            failed_page = ParsedPage(
                page_number=1,
                status=ParsingStatus.FAILED,
                error_code="page_parse_failed",
                warnings=(ParsingWarning(code="page_parse_failed", message="simulated"),),
            )
            return ParsedDocument(
                source_sha256=parsed.source_sha256,
                metadata=parsed.metadata,
                status=ParsingStatus.PARTIAL,
                pages=(failed_page, parsed.pages[1]),
                warnings=(
                    ParsingWarning(code="page_parse_failed", message="simulated page failure"),
                ),
            )
        failed_page = ParsedPage(
            page_number=1,
            status=ParsingStatus.FAILED,
            error_code="page_parse_failed",
            warnings=(ParsingWarning(code="page_parse_failed", message="simulated"),),
        )
        return ParsedDocument(
            source_sha256=parsed.source_sha256,
            metadata=parsed.metadata,
            status=ParsingStatus.FAILED,
            pages=(failed_page,),
        )

    monkeypatch.setattr("app.parsing.service.parse_pdf", controlled_parse)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(
        factory,
        storage,
        DocumentStorageSettings(root=tmp_path, max_artifact_size_bytes=2_000_000),
    )
    partial = service.parse(partial_id)
    assert partial.run.outcome == ParsingStatus.PARTIAL
    assert partial.run.failure_code is None
    assert partial.run.artifact_sha256 and partial.run.artifact_size_bytes
    restored_partial = service.load_run(partial.run.id)
    assert restored_partial.document is not None
    assert restored_partial.document.pages[1].text == "Successful page"
    assert restored_partial.document.warnings[0].message == "simulated page failure"

    failed = service.parse(failed_id)
    assert failed.run.outcome == ParsingStatus.FAILED
    assert failed.run.failure_code == "document_parse_failed"
    assert failed.run.artifact_sha256 and failed.run.artifact_size_bytes
    restored_failed = service.load_run(failed.run.id)
    assert restored_failed.document is not None
    assert restored_failed.document.status == ParsingStatus.FAILED
    assert restored_failed.run.outcome == ParsingStatus.FAILED


def test_source_blob_integrity_mismatch_records_failure_without_replacing_blob(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    source_bytes = pdf_factory(text="Original immutable source")
    digest = hashlib.sha256(source_bytes).hexdigest()
    tender_id, document_id = uuid4(), uuid4()
    storage = LocalBlobStorage(tmp_path)
    storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    path = tmp_path / "blobs" / digest[:2] / digest[2:4] / digest
    corrupted_bytes = b"corrupted source bytes"
    path.chmod(0o644)
    path.write_bytes(corrupted_bytes)
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Corrupted source tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="source.pdf",
                content_sha256=digest,
            )
        )

    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(factory, storage, DocumentStorageSettings(root=tmp_path))
    result = service.parse(document_id)
    assert result.run.outcome == ParsingStatus.FAILED
    assert result.run.failure_code == "source_blob_integrity_failed"
    assert result.run.artifact_sha256 is None
    with factory() as session:
        assert DocumentParseRunRepository(session).get(result.run.id) == result.run
        assert DocumentParseRunRepository(session).history(document_id) == (result.run,)
    assert path.read_bytes() == corrupted_bytes


def test_oversized_serialized_artifact_is_rejected_before_publication(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    source_bytes = pdf_factory(text="Artifact exceeds deliberately small limit")
    digest = hashlib.sha256(source_bytes).hexdigest()
    tender_id, document_id = uuid4(), uuid4()
    storage = LocalBlobStorage(tmp_path)
    storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Artifact size limit tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="source.pdf",
                content_sha256=digest,
            )
        )
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(
        factory,
        storage,
        DocumentStorageSettings(root=tmp_path, max_artifact_size_bytes=1),
    )
    result = service.parse(document_id)
    assert result.run.outcome == ParsingStatus.FAILED
    assert result.run.failure_code == "artifact_size_limit_exceeded"
    assert result.run.artifact_sha256 is None
    assert result.document is None
    assert len([path for path in (tmp_path / "blobs").rglob("*") if path.is_file()]) == 1


def test_expected_document_parse_failure_has_no_artifact(migrated_schema, tmp_path) -> None:
    engine, _ = migrated_schema
    source_bytes = b"not a PDF"
    digest = hashlib.sha256(source_bytes).hexdigest()
    tender_id, document_id = uuid4(), uuid4()
    storage = LocalBlobStorage(tmp_path)
    storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(
                id=tender_id, title="Document parse failure tender", created_at=datetime.now(UTC)
            )
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="source.pdf",
                content_sha256=digest,
            )
        )
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    service = DocumentParsingService(factory, storage, DocumentStorageSettings(root=tmp_path))
    result = service.parse(document_id)
    assert result.run.outcome == ParsingStatus.FAILED
    assert result.run.failure_code == "pdf_parsing_failed"
    assert result.run.artifact_sha256 is None
    assert result.document is None
    assert service.load_run(result.run.id).document is None


def test_artifact_storage_and_database_failures_preserve_expected_state(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    source_bytes = pdf_factory(text="Storage and transaction failure handling")
    digest = hashlib.sha256(source_bytes).hexdigest()
    tender_id, document_id = uuid4(), uuid4()

    class ArtifactWriteFailureStorage(LocalBlobStorage):
        fail_artifact_write = False

        def store(self, source, *, max_bytes):
            if self.fail_artifact_write:
                raise BlobStorageError("simulated artifact publication failure")
            return super().store(source, max_bytes=max_bytes)

    storage = ArtifactWriteFailureStorage(tmp_path)
    storage.store(io.BytesIO(source_bytes), max_bytes=len(source_bytes))
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Failure handling tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="source.pdf",
                content_sha256=digest,
            )
        )

    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    settings = DocumentStorageSettings(root=tmp_path, max_artifact_size_bytes=2_000_000)
    storage.fail_artifact_write = True
    failed_storage = DocumentParsingService(factory, storage, settings).parse(document_id)
    assert failed_storage.run.failure_code == "artifact_storage_failed"
    assert failed_storage.run.artifact_sha256 is None

    class FailedRegistrationFactory:
        def __call__(self):
            return factory()

        def begin(self):
            raise RuntimeError("simulated database registration failure")

    with pytest.raises(RuntimeError, match="registration failure"):
        DocumentParsingService(
            FailedRegistrationFactory(), LocalBlobStorage(tmp_path), settings
        ).parse(document_id)
    blobs = [path for path in (tmp_path / "blobs").rglob("*") if path.is_file()]
    assert len(blobs) == 2
    with factory() as session:
        history = DocumentParseRunRepository(session).history(document_id)
    assert [run.failure_code for run in history] == ["artifact_storage_failed"]


def test_parse_run_repository_preserves_caller_transaction(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id = uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Transaction tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="transaction.pdf",
                content_sha256="b" * 64,
            )
        )
    with Session(engine) as session:
        repository = DocumentParseRunRepository(session)
        run = ParseRun(
            source_document_id=document_id,
            source_sha256="b" * 64,
            metadata=parser_metadata(ParsingConfig()),
            outcome=ParsingStatus.FAILED,
            failure_code="test_failure",
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        repository.add(run)
        with Session(engine) as other:
            assert DocumentParseRunRepository(other).get(run.id) is None
        session.rollback()
    with Session(engine) as session:
        assert DocumentParseRunRepository(session).get(run.id) is None


def test_parse_run_constraints_reject_invalid_outcome_and_source_hash(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id = uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(
            Tender(id=tender_id, title="Constraint tender", created_at=datetime.now(UTC))
        )
        SourceDocumentRepository(session).add(
            SourceDocument(
                id=document_id,
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="constraint.pdf",
                content_sha256="c" * 64,
            )
        )
    now = datetime.now(UTC)
    metadata = json.dumps(
        {
            "parser": "p",
            "parser_version": "1",
            "pdfminer_version": "1",
            "adapter_revision": "1",
            "configuration": [],
            "configuration_fingerprint": ParsingConfig().fingerprint(),
            "artifact_schema_version": "2",
        }
    )
    statement = (
        "INSERT INTO document_parse_runs "
        "(id, source_document_id, source_sha256, parser_metadata, outcome, artifact_sha256, "
        "artifact_size_bytes, started_at, finished_at, failure_code) "
        "VALUES (:id, :source, :sha, CAST(:metadata AS jsonb), :outcome, NULL, NULL, "
        ":started, :finished, NULL)"
    )
    _insert_invalid(
        engine,
        statement,
        {
            "id": str(uuid4()),
            "source": str(document_id),
            "sha": "d" * 64,
            "metadata": metadata,
            "outcome": "success",
            "started": now,
            "finished": now,
        },
    )
    _insert_invalid(
        engine,
        statement,
        {
            "id": str(uuid4()),
            "source": str(document_id),
            "sha": "c" * 64,
            "metadata": metadata,
            "outcome": "success",
            "started": now,
            "finished": now,
        },
    )
    _insert_invalid(
        engine,
        statement,
        {
            "id": str(uuid4()),
            "source": str(document_id),
            "sha": "c" * 64,
            "metadata": metadata,
            "outcome": "running",
            "started": now,
            "finished": now,
        },
    )


def test_procurement_schema_migration_constraints_and_history(migrated_schema) -> None:
    engine, schema = migrated_schema
    alembic = Config("alembic.ini")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "c8d4f1a2b670"
    command.check(alembic)

    with engine.connect() as connection:
        tables = set(
            connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = :s"), {"s": schema}
            )
        )
        assert "tenders" in tables
        assert "requirement_revisions" in tables
        assert "tender_state_requirements" in tables
        assert "evaluation_runs" in tables
        assert "alembic_version" in tables
        columns = {
            table: {
                column["name"]: column["type"] for column in inspect(connection).get_columns(table)
            }
            for table in ("tenders", "requirement_revisions")
        }
        assert type(columns["tenders"]["id"]).__name__ == "UUID"
        assert columns["tenders"]["created_at"].timezone is True
        assert type(columns["requirement_revisions"]["value"]).__name__ == "JSONB"
        assert type(columns["requirement_revisions"]["approved_metadata"]).__name__ == "JSONB"
        source_indexes = {
            index["name"] for index in inspect(connection).get_indexes("source_documents")
        }
        assert "uq_source_documents_one_original" in source_indexes
        assert "uq_source_documents_amendment_order" in source_indexes
        source_constraints = {
            constraint["name"]
            for constraint in inspect(connection).get_unique_constraints("source_documents")
        }
        assert "uq_source_documents_tender_content_sha256" in source_constraints

    tender_id, other_tender_id = uuid4(), uuid4()
    doc0, doc1, doc2 = uuid4(), uuid4(), uuid4()
    ev0, ev1, ev2 = uuid4(), uuid4(), uuid4()
    state1, state2, state3 = uuid4(), uuid4(), uuid4()
    req_deadline, req_eligibility, req_unaffected = uuid4(), uuid4(), uuid4()
    rev_deadline1, rev_deadline2, rev_eligibility1, rev_eligibility2, rev_unaffected = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    op1, op2, unresolved_op, add_op = uuid4(), uuid4(), uuid4(), uuid4()
    change1, change2 = uuid4(), uuid4()
    accepted_fact_id, candidate1, candidate2, issue_id = uuid4(), uuid4(), uuid4(), uuid4()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    sha = "a" * 64

    with Session(engine) as session, session.begin():
        session.add_all(
            [
                TenderRecord(id=tender_id, title="Sample procurement", buyer=None, created_at=now),
                TenderRecord(id=other_tender_id, title="Other tender", buyer=None, created_at=now),
            ]
        )
        session.flush()
        session.add_all(
            [
                SourceDocumentRecord(
                    id=doc0,
                    tender_id=tender_id,
                    kind="original",
                    filename="rfp.pdf",
                    content_sha256=sha,
                    published_at=date(2026, 1, 1),
                    amendment_order=None,
                ),
                SourceDocumentRecord(
                    id=doc1,
                    tender_id=tender_id,
                    kind="amendment",
                    filename="amendment-1.pdf",
                    content_sha256="b" * 64,
                    published_at=date(2026, 1, 10),
                    amendment_order=1,
                ),
                SourceDocumentRecord(
                    id=doc2,
                    tender_id=tender_id,
                    kind="amendment",
                    filename="amendment-2.pdf",
                    content_sha256="c" * 64,
                    published_at=date(2026, 1, 20),
                    amendment_order=2,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                TenderStateRecord(id=state1, tender_id=tender_id, version=1, as_of_order=0),
                TenderStateRecord(id=state2, tender_id=tender_id, version=2, as_of_order=1),
                TenderStateRecord(id=state3, tender_id=tender_id, version=3, as_of_order=2),
                RequirementIdentity(id=req_deadline, tender_id=tender_id),
                RequirementIdentity(id=req_eligibility, tender_id=tender_id),
                RequirementIdentity(id=req_unaffected, tender_id=tender_id),
                EvidenceSpanRecord(
                    id=ev0,
                    tender_id=tender_id,
                    source_document_id=doc0,
                    quote="Proposals are due February 1.",
                    page=3,
                    section="2.1",
                    paragraph=None,
                    start_offset=10,
                    end_offset=40,
                ),
                EvidenceSpanRecord(
                    id=ev1,
                    tender_id=tender_id,
                    source_document_id=doc1,
                    quote="The deadline is extended to February 15.",
                    page=1,
                    section=None,
                    paragraph=None,
                    start_offset=None,
                    end_offset=None,
                ),
                EvidenceSpanRecord(
                    id=ev2,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    quote="Certified startups are eligible.",
                    page=2,
                    section=None,
                    paragraph=None,
                    start_offset=None,
                    end_offset=None,
                ),
            ]
        )

    with Session(engine) as session, session.begin():
        values = [
            (
                rev_deadline1,
                req_deadline,
                state1,
                doc0,
                "submission_deadline",
                {"kind": "date", "value": "2026-02-01"},
            ),
            (
                rev_deadline2,
                req_deadline,
                state2,
                doc1,
                "submission_deadline",
                {"kind": "date", "value": "2026-02-15"},
            ),
            (
                rev_eligibility1,
                req_eligibility,
                state1,
                doc0,
                "eligibility",
                {"kind": "text", "value": "SME only"},
            ),
            (
                rev_eligibility2,
                req_eligibility,
                state3,
                doc2,
                "eligibility",
                {"kind": "text", "value": "SME or certified startup"},
            ),
            (
                rev_unaffected,
                req_unaffected,
                state1,
                doc0,
                "bid_validity_days",
                {"kind": "decimal", "value": str(Decimal("90"))},
            ),
        ]
        for revision_id, requirement_id, state_id, source_id, name, value in values:
            session.add(
                RequirementRevision(
                    id=revision_id,
                    tender_id=tender_id,
                    requirement_id=requirement_id,
                    introduced_in_state_id=state_id,
                    source_document_id=source_id,
                    name=name,
                    value=value,
                )
            )
        session.flush()
        session.add_all(
            [
                TenderStateRequirement(
                    state_id=state1,
                    requirement_id=req_deadline,
                    revision_id=rev_deadline1,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state1,
                    requirement_id=req_eligibility,
                    revision_id=rev_eligibility1,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state1,
                    requirement_id=req_unaffected,
                    revision_id=rev_unaffected,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state2,
                    requirement_id=req_deadline,
                    revision_id=rev_deadline2,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state2,
                    requirement_id=req_eligibility,
                    revision_id=rev_eligibility1,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state2,
                    requirement_id=req_unaffected,
                    revision_id=rev_unaffected,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state3,
                    requirement_id=req_deadline,
                    revision_id=rev_deadline2,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state3,
                    requirement_id=req_eligibility,
                    revision_id=rev_eligibility2,
                    tender_id=tender_id,
                ),
                TenderStateRequirement(
                    state_id=state3,
                    requirement_id=req_unaffected,
                    revision_id=rev_unaffected,
                    tender_id=tender_id,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                RequirementRevisionEvidence(
                    revision_id=rev_deadline1, evidence_id=ev0, tender_id=tender_id
                ),
                RequirementRevisionEvidence(
                    revision_id=rev_deadline2, evidence_id=ev1, tender_id=tender_id
                ),
                RequirementRevisionEvidence(
                    revision_id=rev_eligibility1, evidence_id=ev0, tender_id=tender_id
                ),
                RequirementRevisionEvidence(
                    revision_id=rev_eligibility2, evidence_id=ev2, tender_id=tender_id
                ),
                RequirementRevisionEvidence(
                    revision_id=rev_unaffected, evidence_id=ev0, tender_id=tender_id
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                AmendmentOperationRecord(
                    id=op1,
                    tender_id=tender_id,
                    source_document_id=doc1,
                    kind="update",
                    requirement_id=req_deadline,
                    proposed_value={"kind": "date", "value": "2026-02-15"},
                ),
                AmendmentOperationRecord(
                    id=op2,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    kind="update",
                    requirement_id=req_eligibility,
                    proposed_value={"kind": "text", "value": "SME or certified startup"},
                ),
                AmendmentOperationRecord(
                    id=unresolved_op,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    kind="update",
                    requirement_id=None,
                    proposed_value={"kind": "text", "value": "Unresolved proposed change"},
                ),
                AmendmentOperationRecord(
                    id=add_op,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    kind="add",
                    requirement_id=req_unaffected,
                    proposed_name="Proposed new requirement",
                    proposed_value={"kind": "boolean", "value": True},
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                AmendmentOperationEvidence(operation_id=op1, evidence_id=ev1, tender_id=tender_id),
                AmendmentOperationEvidence(operation_id=op2, evidence_id=ev2, tender_id=tender_id),
            ]
        )
        session.flush()
        session.add_all(
            [
                ChangeRecordORM(
                    id=change1,
                    tender_id=tender_id,
                    source_document_id=doc1,
                    operation_id=op1,
                    requirement_id=req_deadline,
                    kind="update",
                    previous_value={"kind": "date", "value": "2026-02-01"},
                    new_value={"kind": "date", "value": "2026-02-15"},
                    from_state_id=state1,
                    to_state_id=state2,
                ),
                ChangeRecordORM(
                    id=change2,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    operation_id=op2,
                    requirement_id=req_eligibility,
                    kind="update",
                    previous_value={"kind": "text", "value": "SME only"},
                    new_value={"kind": "text", "value": "SME or certified startup"},
                    from_state_id=state2,
                    to_state_id=state3,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                ChangeEvidence(change_id=change1, evidence_id=ev1, tender_id=tender_id),
                ChangeEvidence(change_id=change2, evidence_id=ev2, tender_id=tender_id),
                TenderStateChange(state_id=state2, change_id=change1, tender_id=tender_id),
                TenderStateChange(state_id=state3, change_id=change2, tender_id=tender_id),
            ]
        )
        session.flush()
        session.add_all(
            [
                AcceptedFactRecord(
                    id=accepted_fact_id,
                    state_id=state1,
                    tender_id=tender_id,
                    field_name="buyer",
                    value={"kind": "text", "value": "Agency"},
                ),
                AcceptedFactRecord(
                    id=accepted_fact_id,
                    state_id=state2,
                    tender_id=tender_id,
                    field_name="buyer",
                    value={"kind": "text", "value": "Agency"},
                ),
                ExtractedFactRecord(
                    id=candidate1,
                    tender_id=tender_id,
                    source_document_id=doc1,
                    field_name="submission_deadline",
                    value={"kind": "date", "value": "2026-02-15"},
                    source_match="matched",
                    structural_validation="valid",
                    semantic_status="uncertain",
                    verification_notes=None,
                ),
                ExtractedFactRecord(
                    id=candidate2,
                    tender_id=tender_id,
                    source_document_id=doc2,
                    field_name="submission_deadline",
                    value={"kind": "date", "value": "2026-02-16"},
                    source_match="matched",
                    structural_validation="valid",
                    semantic_status="uncertain",
                    verification_notes="Conflicts with the accepted candidate.",
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                ExtractedFactEvidence(
                    fact_id=candidate1,
                    evidence_id=ev1,
                    tender_id=tender_id,
                    source_document_id=doc1,
                ),
                ExtractedFactEvidence(
                    fact_id=candidate2,
                    evidence_id=ev2,
                    tender_id=tender_id,
                    source_document_id=doc2,
                ),
                AcceptedFactEvidence(
                    fact_id=accepted_fact_id,
                    state_id=state1,
                    evidence_id=ev0,
                    tender_id=tender_id,
                ),
                AcceptedFactEvidence(
                    fact_id=accepted_fact_id,
                    state_id=state2,
                    evidence_id=ev0,
                    tender_id=tender_id,
                ),
            ]
        )
        session.flush()
        session.add(
            ReviewIssueRecord(
                id=issue_id,
                tender_id=tender_id,
                kind="conflict",
                description="Two deadline candidates need review.",
                operation_id=unresolved_op,
                resolved_at=None,
            )
        )
        session.flush()
        session.add_all(
            [
                ReviewIssueSourceDocument(
                    issue_id=issue_id, source_document_id=doc2, tender_id=tender_id
                ),
                ReviewIssueEvidence(issue_id=issue_id, evidence_id=ev2, tender_id=tender_id),
            ]
        )

    with Session(engine) as session:
        deadline_states = session.scalars(
            select(TenderStateRequirement)
            .where(TenderStateRequirement.requirement_id == req_deadline)
            .order_by(TenderStateRequirement.state_id)
        ).all()
        assert len(deadline_states) == 3
        assert session.get(RequirementRevision, rev_deadline1).value == {
            "kind": "date",
            "value": "2026-02-01",
        }
        assert session.get(RequirementRevision, rev_deadline2).value == {
            "kind": "date",
            "value": "2026-02-15",
        }
        unaffected_states = session.scalars(
            select(TenderStateRequirement.revision_id).where(
                TenderStateRequirement.requirement_id == req_unaffected
            )
        ).all()
        assert unaffected_states == [rev_unaffected, rev_unaffected, rev_unaffected]
        candidates = session.scalars(
            select(ExtractedFactRecord).where(
                ExtractedFactRecord.field_name == "submission_deadline"
            )
        ).all()
        assert len(candidates) == 2
        assert session.get(ReviewIssueRecord, issue_id).resolved_at is None

    unresolved_doc_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO source_documents (id, tender_id, kind, filename, content_sha256) "
                "VALUES (:id, :tender, 'amendment', 'unresolved.pdf', :sha)"
            ),
            {"id": str(unresolved_doc_id), "tender": str(tender_id), "sha": "d" * 64},
        )

    bad_id = uuid4()
    _insert_invalid(
        engine,
        "INSERT INTO tender_states (id, tender_id, version, as_of_order) VALUES "
        "(:id, :tender, 1, 1)",
        {"id": str(bad_id), "tender": str(tender_id)},
    )
    _insert_invalid(
        engine,
        "INSERT INTO source_documents (id, tender_id, kind, filename, content_sha256) "
        "VALUES (:id, :tender, 'original', 'second-rfp.pdf', :sha)",
        {"id": str(uuid4()), "tender": str(tender_id), "sha": "e" * 64},
    )
    _insert_invalid(
        engine,
        "INSERT INTO source_documents (id, tender_id, kind, filename, "
        "content_sha256, amendment_order) "
        "VALUES (:id, :tender, 'amendment', 'duplicate-order.pdf', :sha, 1)",
        {"id": str(uuid4()), "tender": str(tender_id), "sha": "f" * 64},
    )
    _insert_invalid(
        engine,
        "INSERT INTO source_documents (id, tender_id, kind, filename, "
        "content_sha256, amendment_order) "
        "VALUES (:id, :tender, 'original', 'bad-order.pdf', :sha, 3)",
        {"id": str(uuid4()), "tender": str(tender_id), "sha": "1" * 64},
    )
    _insert_invalid(
        engine,
        "INSERT INTO evidence_spans (id, tender_id, source_document_id, quote, "
        "page, start_offset, end_offset) "
        "VALUES (:id, :tender, :doc, 'bad offset', 0, 8, 7)",
        {"id": str(uuid4()), "tender": str(tender_id), "doc": str(doc0)},
    )
    _insert_invalid(
        engine,
        "INSERT INTO evidence_spans (id, tender_id, source_document_id, quote) "
        "VALUES (:id, :tender, :doc, 'cross tenant')",
        {"id": str(uuid4()), "tender": str(other_tender_id), "doc": str(doc0)},
    )
    _insert_invalid(
        engine,
        "INSERT INTO tender_state_requirements (state_id, requirement_id, revision_id, tender_id) "
        "VALUES (:state, :requirement, :revision, :tender)",
        {
            "state": str(state3),
            "requirement": str(req_deadline),
            "revision": str(rev_eligibility2),
            "tender": str(tender_id),
        },
    )
    _insert_invalid(
        engine,
        "INSERT INTO amendment_operations (id, tender_id, source_document_id, kind) "
        "VALUES (:id, :tender, :doc, 'add')",
        {"id": str(uuid4()), "tender": str(tender_id), "doc": str(doc1)},
    )
    _insert_invalid(
        engine,
        "INSERT INTO change_records (id, tender_id, source_document_id, operation_id, "
        "requirement_id, kind, "
        "previous_value, new_value, from_state_id, to_state_id) "
        "VALUES (:id, :tender, :doc, :operation, :requirement, 'update', NULL, "
        '\'{"kind": "date", "value": "2026-03-01"}\'::jsonb, :from_state, :to_state)',
        {
            "id": str(uuid4()),
            "tender": str(tender_id),
            "doc": str(doc1),
            "operation": str(op1),
            "requirement": str(req_deadline),
            "from_state": str(state1),
            "to_state": str(state2),
        },
    )
    _insert_invalid(
        engine,
        "INSERT INTO extracted_facts (id, tender_id, source_document_id, field_name, "
        "value, source_match, structural_validation, semantic_status) "
        "VALUES (:id, :tender, :doc, 'bad', '{\"kind\":\"text\"}', "
        "'matched', 'valid', 'uncertain')",
        {"id": str(uuid4()), "tender": str(tender_id), "doc": str(doc1)},
    )
    _insert_invalid(
        engine,
        "INSERT INTO extracted_facts (id, tender_id, source_document_id, field_name, "
        "value, source_match, structural_validation, semantic_status) "
        "VALUES (:id, :tender, :doc, 'bad kind', CAST(:value AS jsonb), "
        "'matched', 'valid', 'uncertain')",
        {
            "id": str(uuid4()),
            "tender": str(tender_id),
            "doc": str(doc1),
            "value": '{"kind":null,"value":"x"}',
        },
    )
    _insert_invalid(
        engine,
        "INSERT INTO extracted_fact_evidence "
        "(fact_id, evidence_id, tender_id, source_document_id) "
        "VALUES (:fact, :evidence, :tender, :document)",
        {
            "fact": str(candidate1),
            "evidence": str(ev2),
            "tender": str(tender_id),
            "document": str(doc1),
        },
    )
    _insert_invalid(
        engine,
        "INSERT INTO amendment_operations "
        "(id, tender_id, source_document_id, kind, requirement_id) "
        "VALUES (:id, :tender, :doc, 'update', :requirement)",
        {
            "id": str(uuid4()),
            "tender": str(tender_id),
            "doc": str(doc1),
            "requirement": str(req_deadline),
        },
    )

    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT proposed_value FROM amendment_operations WHERE id = :id"),
            {"id": str(op1)},
        ).scalar_one() == {"kind": "date", "value": "2026-02-15"}
        assert connection.execute(
            text("SELECT proposed_value FROM amendment_operations WHERE id = :id"),
            {"id": str(unresolved_op)},
        ).scalar_one() == {"kind": "text", "value": "Unresolved proposed change"}
        proposed_add = connection.execute(
            text("SELECT proposed_name, proposed_value FROM amendment_operations WHERE id = :id"),
            {"id": str(add_op)},
        ).one()
        assert proposed_add == ("Proposed new requirement", {"kind": "boolean", "value": True})

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM source_documents WHERE id = :id"), {"id": str(doc0)}
            )

    with engine.connect() as connection:
        tender_count = connection.scalar(text("SELECT count(*) FROM tenders"))

    command.downgrade(alembic, "bd1d65cb6f27")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "bd1d65cb6f27"
        assert connection.scalar(text("SELECT count(*) FROM tenders")) == tender_count
    command.upgrade(alembic, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "c8d4f1a2b670"
        assert connection.scalar(text("SELECT count(*) FROM tenders")) == tender_count
    command.check(alembic)

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE requirement_revisions SET approved_metadata = '{}'::jsonb WHERE id = :id"),
            {"id": str(rev_deadline2)},
        )
    with pytest.raises(RuntimeError, match="approved requirement metadata exists"):
        command.downgrade(alembic, "7c2a91d4e6b8")
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE requirement_revisions SET approved_metadata = NULL WHERE id = :id"),
            {"id": str(rev_deadline2)},
        )

    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE tenders SET solicitation_number = 'NT-1' "
                "WHERE id IN (SELECT id FROM tenders LIMIT 1)"
            )
        )
    with pytest.raises(RuntimeError, match="tender solicitation numbers exist"):
        command.downgrade(alembic, "9f3a2b7c1d60")
    with engine.begin() as connection:
        connection.execute(text("UPDATE tenders SET solicitation_number = NULL"))

    command.downgrade(alembic, "base")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) is None
    command.upgrade(alembic, "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "c8d4f1a2b670"
    command.check(alembic)


def test_domain_repositories_persist_validated_tender_and_evidence_fact(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id, evidence_id, state_id = (uuid4() for _ in range(4))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    tender = Tender(id=tender_id, title="Repository test", created_at=now)
    document = SourceDocument(
        id=document_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="rfp.pdf",
        content_sha256="a" * 64,
    )
    evidence = EvidenceSpan(
        id=evidence_id,
        tender_id=tender_id,
        source_document_id=document_id,
        quote="Deadline is February 1.",
        location=EvidenceLocation(page=1),
    )
    accepted = AcceptedFact(
        tender_id=tender_id,
        field_name="deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(evidence_id,),
    )

    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
        SourceDocumentRepository(session).add(document)
        EvidenceRepository(session).add(evidence)
        state = TenderState(
            id=state_id,
            tender_id=tender_id,
            version=1,
            as_of_order=0,
            requirements=(),
            accepted_facts=(accepted,),
        )
        TenderStateRepository(session).append(state, revision_ids={})

    with Session(engine) as session:
        assert TenderRepository(session).get(tender_id) == tender
        restored = TenderStateRepository(session).get(tender_id)
        assert restored is not None
        assert restored.accepted_facts == (accepted,)


def test_candidate_persistence_deduplicates_repeated_evidence_ids(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id, evidence_id, candidate_id = (uuid4() for _ in range(4))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    tender = Tender(id=tender_id, title="Candidate", created_at=now)
    document = SourceDocument(
        id=document_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="rfp.pdf",
        content_sha256="a" * 64,
    )
    evidence = EvidenceSpan(
        id=evidence_id,
        tender_id=tender_id,
        source_document_id=document_id,
        quote="Deadline is February 1.",
        location=EvidenceLocation(page=1),
    )
    candidate = ExtractedFact(
        id=candidate_id,
        tender_id=tender_id,
        source_document_id=document_id,
        field_name="deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(evidence_id, evidence_id),
        verification=VerificationResult(
            source_match="matched",
            structural_validation="valid",
            semantic_status="uncertain",
        ),
    )
    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
        SourceDocumentRepository(session).add(document)
        EvidenceRepository(session).add(evidence)
        FactRepository(session).add_candidate(candidate)

    with Session(engine) as session:
        restored = FactRepository(session).get_candidate(tender_id, candidate_id)
        assert restored is not None
        assert restored.evidence_ids == (evidence_id,)


def test_state_append_persists_applied_changes_atomically(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, original_id, amendment_id, original_evidence_id, amendment_evidence_id = (
        uuid4() for _ in range(5)
    )
    state1_id, state2_id, requirement_id, revision1_id, revision2_id, operation_id, change_id = (
        uuid4() for _ in range(7)
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    tender = Tender(id=tender_id, title="Applied change", created_at=now)
    original = SourceDocument(
        id=original_id,
        tender_id=tender_id,
        kind=DocumentKind.ORIGINAL,
        filename="rfp.pdf",
        content_sha256="a" * 64,
    )
    amendment = SourceDocument(
        id=amendment_id,
        tender_id=tender_id,
        kind=DocumentKind.AMENDMENT,
        filename="amendment.pdf",
        content_sha256="b" * 64,
        amendment_order=1,
    )
    initial_evidence = EvidenceSpan(
        id=original_evidence_id,
        tender_id=tender_id,
        source_document_id=original_id,
        quote="Deadline is February 1.",
        location=EvidenceLocation(page=1),
    )
    change_evidence = EvidenceSpan(
        id=amendment_evidence_id,
        tender_id=tender_id,
        source_document_id=amendment_id,
        quote="Deadline is February 15.",
        location=EvidenceLocation(page=1),
    )
    initial = Requirement(
        id=requirement_id,
        tender_id=tender_id,
        name="deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(original_evidence_id,),
    )
    updated = initial.model_copy(
        update={
            "value": DateValue(value=date(2026, 2, 15)),
            "evidence_ids": (amendment_evidence_id,),
        }
    )
    state1 = TenderState(
        id=state1_id,
        tender_id=tender_id,
        version=1,
        as_of_order=0,
        requirements=(initial,),
    )
    state2 = TenderState(
        id=state2_id,
        tender_id=tender_id,
        version=2,
        as_of_order=1,
        requirements=(updated,),
        applied_change_ids=(change_id,),
    )
    operation = UpdateRequirement(
        id=operation_id,
        tender_id=tender_id,
        source_document_id=amendment_id,
        evidence_ids=(amendment_evidence_id,),
        kind=OperationKind.UPDATE,
        target_requirement_id=requirement_id,
        new_value=updated.value,
    )
    change = ChangeRecord(
        id=change_id,
        tender_id=tender_id,
        source_document_id=amendment_id,
        operation_id=operation_id,
        requirement_id=requirement_id,
        kind=OperationKind.UPDATE,
        previous_value=initial.value,
        new_value=updated.value,
        evidence_ids=(amendment_evidence_id,),
        from_state_id=state1_id,
        to_state_id=state2_id,
    )

    with Session(engine) as session, session.begin():
        TenderRepository(session).add(tender)
        SourceDocumentRepository(session).add(original)
        SourceDocumentRepository(session).add(amendment)
        EvidenceRepository(session).add(initial_evidence)
        EvidenceRepository(session).add(change_evidence)
        TenderStateRepository(session).append(
            state1,
            revision_ids={requirement_id: revision1_id},
            revision_sources={requirement_id: original_id},
        )
        AmendmentRepository(session).add_operation(operation)
        with pytest.raises(RepositoryIntegrityError, match="applied-change IDs"):
            TenderStateRepository(session).append(
                state2,
                revision_ids={requirement_id: revision2_id},
                revision_sources={requirement_id: amendment_id},
                changes=(change.model_copy(update={"id": uuid4()}),),
            )
        with pytest.raises(RepositoryIntegrityError, match="does not match"):
            TenderStateRepository(session).append(
                state2,
                revision_ids={requirement_id: revision1_id},
                changes=(change,),
            )
        assert session.get(TenderStateRecord, state2_id) is None
        TenderStateRepository(session).append(
            state2,
            revision_ids={requirement_id: revision2_id},
            revision_sources={requirement_id: amendment_id},
            changes=(change,),
        )

    with Session(engine) as session:
        assert TenderStateRepository(session).get(tender_id, version=1) == state1
        assert TenderStateRepository(session).get(tender_id, version=2) == state2
        assert AmendmentRepository(session).get_change(tender_id, change_id) == change


def test_accepted_fact_write_rejects_missing_and_cross_tender_evidence_atomically(
    migrated_schema,
) -> None:
    engine, _ = migrated_schema
    tender_id, other_tender_id, document_id, other_document_id, state_id = (
        uuid4() for _ in range(5)
    )
    evidence_id, foreign_evidence_id, missing_evidence_id = (uuid4() for _ in range(3))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                TenderRecord(id=tender_id, title="A", created_at=now),
                TenderRecord(id=other_tender_id, title="B", created_at=now),
                SourceDocumentRecord(
                    id=document_id,
                    tender_id=tender_id,
                    kind="original",
                    filename="a.pdf",
                    content_sha256="a" * 64,
                ),
                SourceDocumentRecord(
                    id=other_document_id,
                    tender_id=other_tender_id,
                    kind="original",
                    filename="b.pdf",
                    content_sha256="b" * 64,
                ),
                EvidenceSpanRecord(
                    id=evidence_id,
                    tender_id=tender_id,
                    source_document_id=document_id,
                    quote="Evidence A",
                ),
                EvidenceSpanRecord(
                    id=foreign_evidence_id,
                    tender_id=other_tender_id,
                    source_document_id=other_document_id,
                    quote="Evidence B",
                ),
                TenderStateRecord(id=state_id, tender_id=tender_id, version=1, as_of_order=0),
            ]
        )

    with Session(engine) as session, session.begin():
        repository = FactRepository(session)
        invalid_facts = (
            AcceptedFact(
                tender_id=tender_id,
                field_name="missing",
                value=DateValue(value=date(2026, 2, 1)),
                evidence_ids=(missing_evidence_id,),
            ),
            AcceptedFact(
                tender_id=tender_id,
                field_name="foreign",
                value=DateValue(value=date(2026, 2, 1)),
                evidence_ids=(foreign_evidence_id,),
            ),
        )
        for fact in invalid_facts:
            with pytest.raises(RepositoryIntegrityError):
                repository.add_accepted(state_id, fact)
        accepted = AcceptedFact(
            tender_id=tender_id,
            field_name="valid",
            value=DateValue(value=date(2026, 2, 1)),
            evidence_ids=(evidence_id,),
        )
        repository.add_accepted(state_id, accepted)

    with Session(engine) as session:
        assert (
            session.scalar(
                select(AcceptedFactRecord.id).where(
                    AcceptedFactRecord.field_name.in_(["missing", "foreign"])
                )
            )
            is None
        )
        assert (
            session.scalar(
                select(AcceptedFactEvidence.evidence_id).where(
                    AcceptedFactEvidence.fact_id == accepted.id
                )
            )
            == evidence_id
        )


def test_snapshot_revisions_are_explicit_and_later_revisions_are_rejected(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id, evidence_id, state1_id, state2_id, state3_id = (
        uuid4() for _ in range(6)
    )
    requirement_id, revision1_id, revision2_id = (uuid4() for _ in range(3))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                TenderRecord(id=tender_id, title="Chronology", created_at=now),
                SourceDocumentRecord(
                    id=document_id,
                    tender_id=tender_id,
                    kind="original",
                    filename="rfp.pdf",
                    content_sha256="a" * 64,
                ),
                EvidenceSpanRecord(
                    id=evidence_id,
                    tender_id=tender_id,
                    source_document_id=document_id,
                    quote="Deadline",
                ),
            ]
        )

    requirement = Requirement(
        id=requirement_id,
        tender_id=tender_id,
        name="deadline",
        value=DateValue(value=date(2026, 2, 1)),
        evidence_ids=(evidence_id,),
    )
    repository_state1 = TenderState(
        id=state1_id,
        tender_id=tender_id,
        version=1,
        as_of_order=0,
        requirements=(requirement,),
    )
    with Session(engine) as session, session.begin():
        TenderStateRepository(session).append(
            repository_state1,
            revision_ids={requirement_id: revision1_id},
            revision_sources={requirement_id: document_id},
        )

    requirement2 = requirement.model_copy(update={"value": DateValue(value=date(2026, 2, 15))})
    repository_state2 = TenderState(
        id=state2_id,
        tender_id=tender_id,
        version=2,
        as_of_order=1,
        requirements=(requirement2,),
    )
    with Session(engine) as session, session.begin():
        TenderStateRepository(session).append(
            repository_state2,
            revision_ids={requirement_id: revision2_id},
            revision_sources={requirement_id: document_id},
        )

    repository_state3 = TenderState(
        id=state3_id,
        tender_id=tender_id,
        version=3,
        as_of_order=2,
        requirements=(requirement,),
    )
    with Session(engine) as session, session.begin():
        TenderStateRepository(session).append(
            repository_state3,
            revision_ids={requirement_id: revision1_id},
        )

    # Simulate legacy/direct SQL corruption: a revision has a later recorded introduction state.
    later_state_id, later_revision_id = uuid4(), uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            TenderStateRecord(id=later_state_id, tender_id=tender_id, version=5, as_of_order=4)
        )
        session.flush()
        session.add(
            RequirementRevision(
                id=later_revision_id,
                tender_id=tender_id,
                requirement_id=requirement_id,
                introduced_in_state_id=later_state_id,
                source_document_id=document_id,
                name=requirement.name,
                value={"kind": "date", "value": "2026-02-01"},
            )
        )
        session.add(
            RequirementRevisionEvidence(
                revision_id=later_revision_id,
                evidence_id=evidence_id,
                tender_id=tender_id,
            )
        )

    earlier_attempt = TenderState(
        id=uuid4(),
        tender_id=tender_id,
        version=4,
        as_of_order=3,
        requirements=(requirement,),
    )
    with Session(engine) as session:
        with pytest.raises(RepositoryIntegrityError, match="later requirement revision"):
            TenderStateRepository(session).append(
                earlier_attempt,
                revision_ids={requirement_id: later_revision_id},
            )
        session.rollback()

    with Session(engine) as session:
        assert session.get(TenderStateRecord, earlier_attempt.id) is None
        assert (
            session.scalar(
                select(TenderStateRequirement.state_id).where(
                    TenderStateRequirement.state_id == earlier_attempt.id
                )
            )
            is None
        )
        assert TenderStateRepository(session).get(tender_id, version=1) == repository_state1
        assert TenderStateRepository(session).get(tender_id, version=2) == repository_state2
        assert TenderStateRepository(session).get(tender_id, version=3) == repository_state3


def test_unresolved_proposal_and_review_issue_round_trip(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id, document_id, evidence_id = (uuid4() for _ in range(3))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                TenderRecord(id=tender_id, title="Review", created_at=now),
                SourceDocumentRecord(
                    id=document_id,
                    tender_id=tender_id,
                    kind="amendment",
                    filename="amendment.pdf",
                    content_sha256="a" * 64,
                    amendment_order=None,
                ),
                EvidenceSpanRecord(
                    id=evidence_id,
                    tender_id=tender_id,
                    source_document_id=document_id,
                    quote="The amended deadline is stated here.",
                ),
            ]
        )
    operation = UpdateRequirement(
        tender_id=tender_id,
        source_document_id=document_id,
        evidence_ids=(evidence_id,),
        kind=OperationKind.UPDATE,
        target_requirement_id=None,
        new_value=DateValue(value=date(2026, 2, 15)),
    )
    issue = ReviewIssue(
        tender_id=tender_id,
        kind="unresolved_target",
        description="The amendment target is unclear.",
        source_document_ids=(document_id,),
        evidence_ids=(evidence_id,),
        operation_id=operation.id,
    )
    with Session(engine) as session, session.begin():
        AmendmentRepository(session).add_operation(operation)
        ReviewIssueRepository(session).add(issue)
    with Session(engine) as session:
        assert AmendmentRepository(session).get_operation(tender_id, operation.id) == operation
        assert ReviewIssueRepository(session).list_unresolved(tender_id) == (issue,)


def test_concurrent_state_appends_serialize_per_tender(migrated_schema) -> None:
    engine, _ = migrated_schema
    tender_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            TenderRecord(
                id=tender_id,
                title="Concurrent appends",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
    barrier = Barrier(2)

    def append_state() -> bool:
        state = TenderState(
            tender_id=tender_id,
            version=1,
            as_of_order=0,
            requirements=(),
        )
        barrier.wait()
        try:
            with Session(engine) as session, session.begin():
                TenderStateRepository(session).append(state, revision_ids={})
            return True
        except RepositoryIntegrityError:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: append_state(), range(2)))

    assert sorted(outcomes) == [False, True]
    with Session(engine) as session:
        assert (
            session.scalar(
                select(TenderStateRecord.id).where(TenderStateRecord.tender_id == tender_id)
            )
            is not None
        )


def test_document_ingestion_duplicate_conflict_and_transaction_contract(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    storage = LocalBlobStorage(tmp_path)
    tender_id, other_tender_id = uuid4(), uuid4()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with Session(engine) as session, session.begin():
        session.add_all(
            [
                TenderRecord(id=tender_id, title="Ingestion tender", created_at=now),
                TenderRecord(id=other_tender_id, title="Other tender", created_at=now),
            ]
        )

    original = pdf_factory(2)
    with Session(engine) as session:
        service = DocumentIngestionService(session, storage)
        result = service.ingest(
            io.BytesIO(original),
            tender_id=tender_id,
            kind=DocumentKind.ORIGINAL,
            filename="original.pdf",
        )
        assert result.created
        assert result.document.content_sha256 == hashlib.sha256(original).hexdigest()
        with storage.open(result.document.content_sha256) as stored:
            assert stored.read() == original
        session.commit()

    with Session(engine) as session, session.begin():
        service = DocumentIngestionService(session, storage)
        repeated = service.ingest(
            io.BytesIO(original),
            tender_id=tender_id,
            kind=DocumentKind.ORIGINAL,
            filename="renamed.pdf",
        )
        assert not repeated.created
        assert repeated.document.filename == "original.pdf"
        with pytest.raises(LogicalDocumentConflictError):
            service.ingest(
                io.BytesIO(original),
                tender_id=tender_id,
                kind=DocumentKind.AMENDMENT,
                filename="same-bytes.pdf",
                amendment_order=1,
            )
        with pytest.raises(LogicalDocumentConflictError):
            service.ingest(
                io.BytesIO(pdf_factory()),
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="different-original.pdf",
            )
        amendment = service.ingest(
            io.BytesIO(pdf_factory(3)),
            tender_id=tender_id,
            kind=DocumentKind.AMENDMENT,
            filename="amendment.pdf",
            amendment_order=1,
        )
        assert amendment.created
        with pytest.raises(LogicalDocumentConflictError):
            service.ingest(
                io.BytesIO(pdf_factory(4)),
                tender_id=tender_id,
                kind=DocumentKind.AMENDMENT,
                filename="conflicting-amendment.pdf",
                amendment_order=1,
            )
        other = service.ingest(
            io.BytesIO(original),
            tender_id=other_tender_id,
            kind=DocumentKind.ORIGINAL,
            filename="same-blob.pdf",
        )
        assert other.created
        assert other.document.content_sha256 == repeated.document.content_sha256

    with Session(engine) as session, session.begin():
        service = DocumentIngestionService(session, storage)
        with pytest.raises(TenderNotFoundError):
            service.ingest(
                io.BytesIO(pdf_factory()),
                tender_id=uuid4(),
                kind=DocumentKind.ORIGINAL,
                filename="missing-tender.pdf",
            )
        rolled_back = service.ingest(
            io.BytesIO(pdf_factory(4)),
            tender_id=tender_id,
            kind=DocumentKind.AMENDMENT,
            filename="rollback.pdf",
            amendment_order=2,
        )
        rolled_back_digest = rolled_back.document.content_sha256
        session.rollback()
    with storage.open(rolled_back_digest) as stored:
        assert stored.read() == pdf_factory(4)


def test_invalid_input_and_storage_failure_do_not_register_documents(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    tender_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            TenderRecord(
                id=tender_id,
                title="Failed document ingestion",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )

    storage = LocalBlobStorage(tmp_path / "storage")
    with Session(engine) as session, session.begin():
        service = DocumentIngestionService(session, storage)
        with pytest.raises(InvalidPDFError):
            service.ingest(
                io.BytesIO(b"not a PDF"),
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="invalid.pdf",
            )
        assert not (tmp_path / "storage" / "blobs").exists()

    blocked_root = tmp_path / "not-a-directory"
    blocked_root.write_text("root path occupied")
    with Session(engine) as session, session.begin():
        service = DocumentIngestionService(session, LocalBlobStorage(blocked_root))
        with pytest.raises(DocumentIngestionStorageError):
            service.ingest(
                io.BytesIO(pdf_factory()),
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="storage-failure.pdf",
            )

    with Session(engine) as session:
        assert SourceDocumentRepository(session).list_for_tender(tender_id) == ()


def test_concurrent_identical_document_ingestion_is_idempotent(
    migrated_schema, tmp_path, pdf_factory
):
    engine, _ = migrated_schema
    tender_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            TenderRecord(
                id=tender_id,
                title="Concurrent document ingestion",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
    content = pdf_factory()
    storage = LocalBlobStorage(tmp_path)
    barrier = Barrier(2)

    def ingest() -> tuple[UUID, bool]:
        with Session(engine) as session, session.begin():
            barrier.wait()
            result = DocumentIngestionService(session, storage).ingest(
                io.BytesIO(content),
                tender_id=tender_id,
                kind=DocumentKind.ORIGINAL,
                filename="concurrent.pdf",
            )
            return result.document.id, result.created

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: ingest(), range(2)))
    assert outcomes[0][0] == outcomes[1][0]
    assert sorted(created for _, created in outcomes) == [False, True]


def test_concurrent_conflicting_amendment_orders_return_one_conflict(
    migrated_schema, tmp_path, pdf_factory
) -> None:
    engine, _ = migrated_schema
    tender_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            TenderRecord(
                id=tender_id,
                title="Concurrent conflicting amendments",
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
    storage = LocalBlobStorage(tmp_path)
    barrier = Barrier(2)

    def ingest(page_count: int) -> bool:
        with Session(engine) as session, session.begin():
            barrier.wait()
            try:
                DocumentIngestionService(session, storage).ingest(
                    io.BytesIO(pdf_factory(page_count)),
                    tender_id=tender_id,
                    kind=DocumentKind.AMENDMENT,
                    filename=f"amendment-{page_count}.pdf",
                    amendment_order=1,
                )
                return True
            except LogicalDocumentConflictError:
                return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(ingest, (1, 2)))
    assert sorted(outcomes) == [False, True]


def test_content_identity_migration_refuses_ambiguous_existing_rows(migrated_schema) -> None:
    engine, _ = migrated_schema
    alembic = Config("alembic.ini")
    tender_id = uuid4()
    digest = "b" * 64
    command.downgrade(alembic, "c91a5c8e32df")
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO tenders (id, title, created_at) VALUES (:id, :title, :created_at)"),
            {
                "id": tender_id,
                "title": "Pre-existing duplicate documents",
                "created_at": datetime(2026, 1, 1, tzinfo=UTC),
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO source_documents
                    (id, tender_id, kind, filename, content_sha256, published_at, amendment_order)
                VALUES
                    (:original_id, :tender_id, 'original', 'old.pdf', :digest, NULL, NULL),
                    (:amendment_id, :tender_id, 'amendment', 'old-amendment.pdf', :digest,
                     NULL, 1)
                """
            ),
            {
                "original_id": uuid4(),
                "amendment_id": uuid4(),
                "tender_id": tender_id,
                "digest": digest,
            },
        )

    with pytest.raises(RuntimeError, match="existing duplicates"):
        command.upgrade(alembic, "head")
    with engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT count(*) FROM source_documents WHERE tender_id = :id"),
                {"id": tender_id},
            )
            == 2
        )
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "c91a5c8e32df"

    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM source_documents WHERE tender_id = :id"), {"id": tender_id}
        )
        connection.execute(text("DELETE FROM tenders WHERE id = :id"), {"id": tender_id})
    command.upgrade(alembic, "head")


def _real_world_evaluation_artifact(*, mode="extraction", storage_permitted=True):
    now = datetime.now(UTC).isoformat()
    x_hash, y_hash = "x" * 64, "y" * 64
    records = (
        [
            {
                "case_id": "permitted--original",
                "source_sha256": x_hash,
                "cohort": "real_world",
                "evidence": [{"quote": "X restricted stand-in"}],
            },
            {
                "case_id": "permitted--amendment",
                "source_sha256": x_hash,
                "cohort": "real_world",
                "evidence": [{"quote": "X amendment stand-in"}],
            },
            {
                "case_id": "permitted--original",
                "source_sha256": y_hash,
                "cohort": "real_world",
                "evidence": [{"quote": "Y permitted stand-in"}],
            },
        ]
        if mode == "extraction"
        else [
            {
                "case_id": case_id,
                "cohort": "real_world",
                "raw_provider_output": f"{case_id} raw stand-in",
                "execution": {"responses": [{"target_quote": f"{case_id} response stand-in"}]},
                "evidence": [{"quote": f"{case_id} evidence stand-in"}],
            }
            for case_id in ("restricted", "permitted")
        ]
    )
    if mode == "end_to_end":
        records[0]["case_id"] = "restricted"
        records[1]["case_id"] = "permitted"
    provenance = [
        {
            "case_id": "restricted",
            "case_version": "1",
            "cohort": "real_world",
            "split": "development",
            "annotation_status": "human_reviewed",
            "provenance": {
                "artifact_storage_permitted": storage_permitted,
                "quote_redistribution_permitted": False,
            },
            "documents": [{"source_sha256": x_hash}],
        },
        {
            "case_id": "permitted",
            "case_version": "1",
            "cohort": "real_world",
            "split": "development",
            "annotation_status": "human_reviewed",
            "provenance": {
                "artifact_storage_permitted": True,
                "quote_redistribution_permitted": True,
            },
            "documents": [{"source_sha256": y_hash}],
        },
    ]
    return {
        "run_id": str(uuid4()),
        "mode": mode,
        "created_at": now,
        "finished_at": now,
        "dataset": {"id": "fixture", "version": "1", "fingerprint": "a" * 64},
        "protocol_version": "phase-9-protocol-v1",
        "scoring_version": "reliability-scoring-v1",
        "provider_kind": "scripted_fake",
        "selected_cases": provenance,
        "dataset_provenance": provenance,
        "records": records,
    }


def test_real_world_evaluation_persistence_requires_permission(migrated_schema):
    engine, _ = migrated_schema
    with Session(engine) as session:
        before = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    with pytest.raises(ValueError, match="real_world_storage_not_permitted"):
        with Session(engine) as session, session.begin():
            EvaluationRunRepository(session).add(
                _real_world_evaluation_artifact(storage_permitted=False)
            )
    with Session(engine) as session:
        after = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    assert after == before


@pytest.mark.parametrize("mode", ["extraction", "end_to_end"])
def test_real_world_evaluation_persistence_redacts_before_digest_and_blocks_rescore(
    migrated_schema, mode
):
    engine, _ = migrated_schema
    artifact = _real_world_evaluation_artifact(mode=mode)
    with Session(engine) as session, session.begin():
        run_id = EvaluationRunRepository(session).add(artifact)
    with Session(engine) as session:
        stored = EvaluationRunRepository(session).get(run_id)
        before_count = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    x_rows = [
        row
        for row in stored.artifact["records"]
        if row.get("source_sha256") == "x" * 64 or row["case_id"] == "restricted"
    ]
    y_rows = [row for row in stored.artifact["records"] if row not in x_rows]
    assert x_rows and y_rows
    assert all("X " not in json.dumps(row) for row in x_rows)
    assert all("[redacted]" in json.dumps(row) for row in x_rows)
    expected_permitted_quote = (
        "Y permitted stand-in" if mode == "extraction" else "permitted evidence stand-in"
    )
    assert expected_permitted_quote in json.dumps(y_rows)
    assert stored.artifact["redaction"]["rescore_supported"] is False
    assert (
        stored.artifact_sha256
        == hashlib.sha256(canonical_artifact_bytes(stored.artifact)).hexdigest()
    )
    exported = _export_artifact(stored.artifact, stored)
    if mode == "extraction":
        restricted_strings = ("X restricted stand-in", "X amendment stand-in")
        permitted_strings = ("Y permitted stand-in",)
    else:
        restricted_strings = (
            "restricted evidence stand-in",
            "restricted response stand-in",
        )
        permitted_strings = (
            "permitted evidence stand-in",
            "permitted response stand-in",
        )
    artifact_text = json.dumps(artifact)
    exported_text = json.dumps(exported)
    assert all(value in artifact_text for value in restricted_strings)
    assert all(value not in exported_text for value in restricted_strings)
    assert all(value in exported_text for value in permitted_strings)
    if mode == "end_to_end":
        restricted_record = next(
            row for row in exported["records"] if row["case_id"] == "restricted"
        )
        assert restricted_record["raw_provider_output"] == "[redacted]"
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    with pytest.raises(ValueError, match="rescore_unavailable_redacted_quotes"):
        _rescore_artifact(stored.artifact, load_sequence_dataset(dataset_path), dataset_path.parent)
    with Session(engine) as session:
        after_count = session.scalar(select(func.count()).select_from(EvaluationRunRecord))
    assert after_count == before_count
    expected_original_quote = (
        "X restricted stand-in" if mode == "extraction" else "restricted evidence stand-in"
    )
    assert expected_original_quote in json.dumps(artifact)


def test_synthetic_evaluation_persistence_rescore_and_export_preserve_artifact(migrated_schema):
    engine, _ = migrated_schema
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    artifact = run_extraction_mode(
        dataset,
        dataset_path,
        strategies=("native_pdf", "parsed_document"),
        case_ids=("deadline-shift",),
    )
    with Session(engine) as session, session.begin():
        run_id = EvaluationRunRepository(session).add(artifact)
    with Session(engine) as session:
        stored = EvaluationRunRepository(session).get(run_id)
    assert stored.artifact["redaction"] == {
        "redacted_record_count": 0,
        "rescore_supported": True,
    }
    rescored = _rescore_artifact(stored.artifact, dataset, dataset_path.parent)
    assert rescored == stored.artifact
    exported = _export_artifact(stored.artifact, stored)
    assert exported["records"] == stored.artifact["records"]
    assert exported["export"]["artifact_sha256"] == stored.artifact_sha256
    assert (
        stored.artifact_sha256
        == hashlib.sha256(canonical_artifact_bytes(stored.artifact)).hexdigest()
    )
