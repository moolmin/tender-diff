"""Domain-oriented PostgreSQL repositories.

Repositories accept a caller-owned Session, flush but never commit, and leave the
transaction boundary to the service or endpoint coordinating the logical write.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import case, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    AcceptedFactEvidence,
    AcceptedFactRecord,
    AmendmentAcceptanceRecord,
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
from app.domain.models import (
    AcceptedFact,
    AddRequirement,
    AmendmentOperation,
    ChangeRecord,
    DocumentKind,
    EvidenceLocation,
    EvidenceSpan,
    ExtractedFact,
    OperationKind,
    ParseRun,
    ProcurementValue,
    Requirement,
    ReviewIssue,
    SourceDocument,
    Tender,
    TenderStage,
    TenderState,
    UpdateAcceptedFact,
    UpdateRequirement,
    derive_tender_stage,
)
from app.evaluation.redaction import prepare_artifact_for_storage
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.models import AmendmentDocumentExtraction, OriginalDocumentExtraction
from app.parsing.models import ParserMetadata, ParsingStatus

if TYPE_CHECKING:
    from app.verification.models import EvidenceVerification, VerificationInputs
    from app.verification.policy import AcceptancePolicyResult, HumanReviewDecision

_VALUE = TypeAdapter(ProcurementValue)
_OPERATION = TypeAdapter(AmendmentOperation)


class RepositoryIntegrityError(ValueError):
    """A persisted relationship cannot be represented by the requested domain value."""


class PersistedDataIntegrityError(RepositoryIntegrityError):
    """Stored data cannot be decoded or does not satisfy persisted invariants."""


class DocumentRegistrationConflict(ValueError):
    """A source document conflicts with an existing logical document or tender slot."""


class EvaluationRunRepository:
    """Append-only evaluation history; the caller owns the transaction."""

    def __init__(self, session: Session):
        self.session = session

    @staticmethod
    def status(artifact: Mapping[str, Any]) -> str:
        records = artifact.get("records", [])
        if artifact.get("failure") or not records:
            return "failed"
        complete = [
            r.get("execution", {}).get("status") == "completed"
            if isinstance(r.get("execution"), Mapping)
            else r.get("outcome") == "succeeded"
            for r in records
        ]
        succeeded = sum(complete)
        return "completed" if succeeded == len(records) else "partial" if succeeded else "failed"

    @staticmethod
    def _artifact(row: EvaluationRunRecord) -> dict[str, Any]:
        artifact = row.artifact
        digest = hashlib.sha256(canonical_artifact_bytes(artifact)).hexdigest()
        if digest != row.artifact_sha256:
            raise PersistedDataIntegrityError("Stored evaluation artifact digest mismatch")
        return artifact

    def add(self, artifact: Mapping[str, Any], *, rescored_from_run_id: UUID | None = None) -> UUID:
        value = prepare_artifact_for_storage(dict(artifact))
        content = canonical_artifact_bytes(value)
        digest = hashlib.sha256(content).hexdigest()
        dataset = value["dataset"]
        repository = value.get("repository", {})
        run_id = UUID(value["run_id"])
        created = datetime.fromisoformat(value["created_at"])
        finished = datetime.fromisoformat(value.get("finished_at", value["created_at"]))
        provider = value.get("provider_kind", "scripted_fake")
        self.session.add(
            EvaluationRunRecord(
                id=run_id,
                mode=value["mode"],
                dataset_id=dataset["id"],
                dataset_version=dataset["version"],
                dataset_fingerprint=dataset["fingerprint"],
                status=self.status(value),
                provider_kind=provider if isinstance(provider, str) else "mixed",
                protocol_version=value["protocol_version"],
                scoring_version=value["scoring_version"],
                git_revision=repository.get("revision"),
                git_dirty=repository.get("dirty"),
                created_at=created,
                finished_at=finished,
                artifact=json.loads(content),
                artifact_sha256=digest,
                rescored_from_run_id=rescored_from_run_id,
            )
        )
        self.session.flush()
        return run_id

    def get(self, run_id: UUID) -> EvaluationRunRecord | None:
        row = self.session.get(EvaluationRunRecord, run_id)
        if row is not None:
            self._artifact(row)
        return row

    def list(self, mode: str | None = None, *, limit: int = 50, offset: int = 0):
        if limit < 1 or offset < 0:
            raise ValueError("invalid_pagination")
        query = select(EvaluationRunRecord)
        if mode is not None:
            query = query.where(EvaluationRunRecord.mode == mode)
        rows = self.session.scalars(
            query.order_by(EvaluationRunRecord.created_at.desc(), EvaluationRunRecord.id)
            .limit(limit)
            .offset(offset)
        ).all()
        return [
            {
                "id": r.id,
                "mode": r.mode,
                "dataset_id": r.dataset_id,
                "dataset_version": r.dataset_version,
                "dataset_fingerprint": r.dataset_fingerprint,
                "status": r.status,
                "provider_kind": r.provider_kind,
                "protocol_version": r.protocol_version,
                "scoring_version": r.scoring_version,
                "created_at": r.created_at,
                "finished_at": r.finished_at,
                "artifact_sha256": r.artifact_sha256,
                "rescored_from_run_id": r.rescored_from_run_id,
            }
            for r in rows
        ]


class MissingTenderError(ValueError):
    """A source document references a tender that does not exist."""


@dataclass(frozen=True)
class ProposalApplication:
    decision: Any
    change: ChangeRecordORM
    state_id: UUID
    state_version: int
    state_as_of_order: int


@dataclass(frozen=True)
class ProposalApplicationLookup:
    status: str
    applications: tuple[ProposalApplication, ...]


def _value_json(value: ProcurementValue) -> dict[str, Any]:
    return value.model_dump(mode="json")


def _value_domain(value: Any) -> ProcurementValue:
    try:
        return _VALUE.validate_json(json.dumps(value))
    except ValidationError as exc:
        raise PersistedDataIntegrityError("Persisted procurement value is invalid") from exc


def _tender_domain(row: TenderRecord) -> Tender:
    return Tender(
        id=row.id,
        title=row.title,
        buyer=row.buyer,
        solicitation_number=row.solicitation_number,
        created_at=row.created_at,
    )


def _document_domain(row: SourceDocumentRecord) -> SourceDocument:
    return SourceDocument(
        id=row.id,
        tender_id=row.tender_id,
        kind=DocumentKind(row.kind),
        filename=row.filename,
        content_sha256=row.content_sha256,
        published_at=row.published_at,
        amendment_order=row.amendment_order,
    )


def _evidence_domain(row: EvidenceSpanRecord) -> EvidenceSpan:
    return EvidenceSpan(
        id=row.id,
        tender_id=row.tender_id,
        source_document_id=row.source_document_id,
        quote=row.quote,
        location=EvidenceLocation(
            page=row.page,
            section=row.section,
            paragraph=row.paragraph,
            start_offset=row.start_offset,
            end_offset=row.end_offset,
        ),
    )


class TenderRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, tender: Tender) -> None:
        self.session.add(
            TenderRecord(
                id=tender.id,
                title=tender.title,
                buyer=tender.buyer,
                solicitation_number=tender.solicitation_number,
                created_at=tender.created_at,
            )
        )
        self.session.flush()

    def get(self, tender_id: UUID) -> Tender | None:
        row = self.session.get(TenderRecord, tender_id)
        return _tender_domain(row) if row else None

    def list(self, limit: int, offset: int) -> list[tuple[Tender, TenderStage]]:
        # Correlated EXISTS keeps one round trip per page; each probe uses a tender_id index.
        tender_id = TenderRecord.id
        rows = self.session.execute(
            select(
                TenderRecord,
                exists().where(SourceDocumentRecord.tender_id == tender_id),
                exists().where(TenderStateRecord.tender_id == tender_id),
                or_(
                    exists().where(
                        ReviewIssueRecord.tender_id == tender_id,
                        ReviewIssueRecord.resolved_at.is_(None),
                    ),
                    exists().where(
                        ReconciliationConflictRecord.tender_id == tender_id,
                        ReconciliationConflictRecord.status == "open",
                    ),
                ),
            )
            .order_by(TenderRecord.created_at.desc(), TenderRecord.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [
            (
                _tender_domain(row),
                derive_tender_stage(
                    has_documents=has_documents,
                    has_baseline=has_baseline,
                    has_open_issues=has_open_issues,
                ),
            )
            for row, has_documents, has_baseline, has_open_issues in rows
        ]


class SourceDocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, document: SourceDocument) -> None:
        self.session.add(
            SourceDocumentRecord(
                id=document.id,
                tender_id=document.tender_id,
                kind=document.kind.value,
                filename=document.filename,
                content_sha256=document.content_sha256,
                published_at=document.published_at,
                amendment_order=document.amendment_order,
            )
        )
        self.session.flush()

    def register(self, document: SourceDocument) -> tuple[SourceDocument, bool]:
        # Match confirmation's FOR UPDATE lock order to avoid insert-then-FK-lock deadlocks.
        tender_id = self.session.scalar(
            select(TenderRecord.id)
            .where(TenderRecord.id == document.tender_id)
            .with_for_update(read=True, key_share=True)
        )
        if tender_id is None:
            raise MissingTenderError("Tender does not exist")

        existing = self._by_content_hash(document.tender_id, document.content_sha256)
        if existing is not None:
            return self._reuse_or_conflict(existing, document)
        slot_conflict = self._by_slot(document)
        if slot_conflict is not None:
            # A concurrent identical registration can commit between the two reads above.
            if slot_conflict.content_sha256 == document.content_sha256:
                return self._reuse_or_conflict(slot_conflict, document)
            raise DocumentRegistrationConflict("Tender document slot is already occupied")

        # Flush caller-owned pending state before the savepoint; begin_nested flushes regardless.
        self.session.flush()
        try:
            with self.session.begin_nested():
                self.add(document)
        except IntegrityError as exc:
            constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint_name == "fk_source_documents_tender_id_tenders":
                raise MissingTenderError("Tender does not exist") from exc
            if constraint_name not in {
                "uq_source_documents_tender_content_sha256",
                "uq_source_documents_one_original",
                "uq_source_documents_amendment_order",
            }:
                raise

            existing = self._by_content_hash(document.tender_id, document.content_sha256)
            if existing is not None:
                return self._reuse_or_conflict(existing, document)
            slot_conflict = self._by_slot(document)
            if slot_conflict is not None:
                if slot_conflict.content_sha256 == document.content_sha256:
                    return self._reuse_or_conflict(slot_conflict, document)
                raise DocumentRegistrationConflict(
                    "Tender document slot is already occupied"
                ) from exc
            # At a non-default isolation level, a concurrent winner may not be visible here.
            raise DocumentRegistrationConflict(
                "Concurrent source-document registration conflicts with this document"
            ) from exc
        return document, True

    def _by_content_hash(self, tender_id: UUID, content_sha256: str) -> SourceDocument | None:
        row = self.session.scalar(
            select(SourceDocumentRecord).where(
                SourceDocumentRecord.tender_id == tender_id,
                SourceDocumentRecord.content_sha256 == content_sha256,
            )
        )
        return _document_domain(row) if row else None

    def _by_slot(self, document: SourceDocument) -> SourceDocument | None:
        query = select(SourceDocumentRecord).where(
            SourceDocumentRecord.tender_id == document.tender_id
        )
        if document.kind == DocumentKind.ORIGINAL:
            query = query.where(SourceDocumentRecord.kind == DocumentKind.ORIGINAL.value)
        elif document.amendment_order is not None:
            query = query.where(
                SourceDocumentRecord.kind == DocumentKind.AMENDMENT.value,
                SourceDocumentRecord.amendment_order == document.amendment_order,
            )
        else:
            return None
        row = self.session.scalar(query)
        return _document_domain(row) if row else None

    @staticmethod
    def _reuse_or_conflict(
        existing: SourceDocument, candidate: SourceDocument
    ) -> tuple[SourceDocument, bool]:
        if existing.kind != candidate.kind or existing.amendment_order != candidate.amendment_order:
            raise DocumentRegistrationConflict(
                "Content is already registered with conflicting document metadata"
            )
        return existing, False

    def get(self, tender_id: UUID, document_id: UUID) -> SourceDocument | None:
        row = self.session.scalar(
            select(SourceDocumentRecord).where(
                SourceDocumentRecord.tender_id == tender_id,
                SourceDocumentRecord.id == document_id,
            )
        )
        return _document_domain(row) if row else None

    def get_by_id(self, document_id: UUID) -> SourceDocument | None:
        row = self.session.get(SourceDocumentRecord, document_id)
        return _document_domain(row) if row else None

    def confirm_amendment_order(
        self, tender_id: UUID, document_id: UUID, amendment_order: int
    ) -> SourceDocument:
        result = self.session.execute(
            update(SourceDocumentRecord)
            .where(
                SourceDocumentRecord.id == document_id,
                SourceDocumentRecord.tender_id == tender_id,
                SourceDocumentRecord.kind == DocumentKind.AMENDMENT.value,
                SourceDocumentRecord.amendment_order.is_(None),
            )
            .values(amendment_order=amendment_order)
        )
        if result.rowcount != 1:
            raise PersistedDataIntegrityError("Amendment order update did not affect one document")
        document = self.get(tender_id, document_id)
        if document is None:
            raise PersistedDataIntegrityError("Confirmed amendment document disappeared")
        return document

    def list_for_tender(
        self, tender_id: UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[SourceDocument, ...]:
        rows = self.session.scalars(
            select(SourceDocumentRecord)
            .where(SourceDocumentRecord.tender_id == tender_id)
            .order_by(
                case((SourceDocumentRecord.kind == DocumentKind.ORIGINAL.value, 0), else_=1),
                SourceDocumentRecord.amendment_order.nulls_last(),
                SourceDocumentRecord.id,
            )
            .limit(limit)
            .offset(offset)
        )
        return tuple(_document_domain(row) for row in rows)


class DocumentParseRunRepository:
    """Append-only terminal parse history; transaction ownership stays with caller."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, run: ParseRun) -> None:
        source = self.session.get(SourceDocumentRecord, run.source_document_id)
        if source is None or source.content_sha256 != run.source_sha256:
            raise RepositoryIntegrityError("Parse run source identity does not match its document")
        self.session.add(
            DocumentParseRunRecord(
                id=run.id,
                source_document_id=run.source_document_id,
                source_sha256=run.source_sha256,
                parser_metadata=run.metadata.model_dump(mode="json"),
                outcome=run.outcome.value,
                artifact_sha256=run.artifact_sha256,
                artifact_size_bytes=run.artifact_size_bytes,
                started_at=run.started_at,
                finished_at=run.finished_at,
                failure_code=run.failure_code,
            )
        )
        self.session.flush()

    def get(self, run_id: UUID) -> ParseRun | None:
        row = self.session.get(DocumentParseRunRecord, run_id)
        return self._domain(row) if row else None

    def history(
        self, source_document_id: UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[ParseRun, ...]:
        rows = self.session.scalars(
            select(DocumentParseRunRecord)
            .where(DocumentParseRunRecord.source_document_id == source_document_id)
            .order_by(DocumentParseRunRecord.started_at, DocumentParseRunRecord.id)
            .limit(limit)
            .offset(offset)
        )
        return tuple(self._domain(row) for row in rows)

    def latest_with_artifact(self, source_document_id: UUID) -> ParseRun | None:
        # Served backward by ix_document_parse_runs_source_started_id.
        row = self.session.scalars(
            select(DocumentParseRunRecord)
            .where(
                DocumentParseRunRecord.source_document_id == source_document_id,
                DocumentParseRunRecord.artifact_sha256.is_not(None),
            )
            .order_by(DocumentParseRunRecord.started_at.desc(), DocumentParseRunRecord.id.desc())
            .limit(1)
        ).first()
        return self._domain(row) if row else None

    @staticmethod
    def _domain(row: DocumentParseRunRecord) -> ParseRun:
        try:
            values = dict(row.parser_metadata)
            values["configuration"] = tuple(tuple(item) for item in values["configuration"])
            metadata = ParserMetadata.model_validate(values)
            return ParseRun(
                id=row.id,
                source_document_id=row.source_document_id,
                source_sha256=row.source_sha256,
                metadata=metadata,
                outcome=ParsingStatus(row.outcome),
                artifact_sha256=row.artifact_sha256,
                artifact_size_bytes=row.artifact_size_bytes,
                started_at=row.started_at,
                finished_at=row.finished_at,
                failure_code=row.failure_code,
            )
        except (ValidationError, ValueError) as exc:
            raise PersistedDataIntegrityError(
                "Persisted parse run violates domain invariants"
            ) from exc


class ExtractionRunRepository:
    """Append immutable extraction output; caller owns the short transaction."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, run) -> None:
        source = self.session.get(SourceDocumentRecord, run.source_document_id)
        if source is None or source.content_sha256 != run.source_sha256:
            raise RepositoryIntegrityError(
                "Extraction run source identity does not match its document"
            )
        self.session.add(
            ExtractionRunRecord(
                id=run.id,
                source_document_id=run.source_document_id,
                source_sha256=run.source_sha256,
                configuration=run.configuration,
                outcome=run.outcome,
                result_artifact=run.result_artifact,
                failure=run.failure,
                started_at=run.started_at,
                finished_at=run.finished_at,
            )
        )
        self.session.flush()

    def get(self, run_id: UUID):
        row = self.session.get(ExtractionRunRecord, run_id)
        return self._domain(row) if row else None

    def history(self, source_document_id: UUID, *, limit: int = 20, offset: int = 0) -> tuple:
        rows = self.session.scalars(
            select(ExtractionRunRecord)
            .where(ExtractionRunRecord.source_document_id == source_document_id)
            .order_by(ExtractionRunRecord.started_at.desc(), ExtractionRunRecord.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return tuple(self._domain(row) for row in rows)

    @staticmethod
    def _domain(row: ExtractionRunRecord):
        from app.extraction.service import ExtractionRun

        return ExtractionRun(
            id=row.id,
            source_document_id=row.source_document_id,
            source_sha256=row.source_sha256,
            configuration=row.configuration,
            outcome=row.outcome,
            result_artifact=row.result_artifact,
            failure=row.failure,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )


class EvidenceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, evidence: EvidenceSpan) -> None:
        location = evidence.location
        self.session.add(
            EvidenceSpanRecord(
                id=evidence.id,
                tender_id=evidence.tender_id,
                source_document_id=evidence.source_document_id,
                quote=evidence.quote,
                page=location.page,
                section=location.section,
                paragraph=location.paragraph,
                start_offset=location.start_offset,
                end_offset=location.end_offset,
            )
        )
        self.session.flush()

    def list_by_ids(
        self, tender_id: UUID, evidence_ids: tuple[UUID, ...]
    ) -> tuple[EvidenceSpan, ...]:
        rows = self.session.scalars(
            select(EvidenceSpanRecord)
            .where(
                EvidenceSpanRecord.tender_id == tender_id, EvidenceSpanRecord.id.in_(evidence_ids)
            )
            .order_by(EvidenceSpanRecord.id)
        )
        return tuple(_evidence_domain(row) for row in rows)


class FactRepository:
    """Persists candidate uncertainty and evidence-complete accepted state facts."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add_candidate(self, candidate: ExtractedFact) -> None:
        row = ExtractedFactRecord(
            id=candidate.id,
            tender_id=candidate.tender_id,
            source_document_id=candidate.source_document_id,
            field_name=candidate.field_name,
            value=_value_json(candidate.value),
            source_match=candidate.verification.source_match,
            structural_validation=candidate.verification.structural_validation,
            semantic_status=candidate.verification.semantic_status,
            verification_notes=candidate.verification.notes,
        )
        self.session.add(row)
        self.session.flush()
        self.session.add_all(
            ExtractedFactEvidence(
                fact_id=candidate.id,
                evidence_id=evidence_id,
                tender_id=candidate.tender_id,
                source_document_id=candidate.source_document_id,
            )
            for evidence_id in set(candidate.evidence_ids)
        )
        self.session.flush()

    def get_candidate(self, tender_id: UUID, candidate_id: UUID) -> ExtractedFact | None:
        row = self.session.scalar(
            select(ExtractedFactRecord).where(
                ExtractedFactRecord.id == candidate_id,
                ExtractedFactRecord.tender_id == tender_id,
            )
        )
        if row is None:
            return None
        evidence_ids = tuple(
            self.session.scalars(
                select(ExtractedFactEvidence.evidence_id)
                .where(ExtractedFactEvidence.fact_id == candidate_id)
                .order_by(ExtractedFactEvidence.evidence_id)
            )
        )
        try:
            return ExtractedFact(
                id=row.id,
                tender_id=tender_id,
                source_document_id=row.source_document_id,
                field_name=row.field_name,
                value=_value_domain(row.value),
                evidence_ids=evidence_ids,
                verification={
                    "source_match": row.source_match,
                    "structural_validation": row.structural_validation,
                    "semantic_status": row.semantic_status,
                    "notes": row.verification_notes,
                },
            )
        except ValidationError as exc:
            raise PersistedDataIntegrityError("Persisted extraction candidate is invalid") from exc

    def add_accepted(self, state_id: UUID, fact: AcceptedFact) -> None:
        # Validation precedes mutation; the savepoint also protects callers that catch errors.
        evidence = self.session.scalars(
            select(EvidenceSpanRecord.id).where(
                EvidenceSpanRecord.tender_id == fact.tender_id,
                EvidenceSpanRecord.id.in_(fact.evidence_ids),
            )
        ).all()
        if len(set(evidence)) != len(set(fact.evidence_ids)):
            raise RepositoryIntegrityError(
                "Accepted fact evidence is missing or belongs to another tender"
            )
        with self.session.begin_nested():
            self.session.add(
                AcceptedFactRecord(
                    id=fact.id,
                    state_id=state_id,
                    tender_id=fact.tender_id,
                    field_name=fact.field_name,
                    value=_value_json(fact.value),
                )
            )
            self.session.flush()
            self.session.add_all(
                AcceptedFactEvidence(
                    fact_id=fact.id,
                    state_id=state_id,
                    evidence_id=evidence_id,
                    tender_id=fact.tender_id,
                )
                for evidence_id in set(fact.evidence_ids)
            )
            self.session.flush()
            if not self.session.scalar(
                select(AcceptedFactEvidence.evidence_id)
                .where(
                    AcceptedFactEvidence.fact_id == fact.id,
                    AcceptedFactEvidence.state_id == state_id,
                    AcceptedFactEvidence.tender_id == fact.tender_id,
                )
                .limit(1)
            ):
                raise RepositoryIntegrityError("Accepted fact requires supporting evidence")


class AmendmentRepository:
    """Stores proposals separately from applied transitions."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add_operation(self, operation: AmendmentOperation) -> None:
        accepted_fact_id = None
        if isinstance(operation, UpdateAcceptedFact):
            requirement_id = None
            accepted_fact_id = operation.target_fact_id
            proposed_name = None
            proposed_value = _value_json(operation.new_value)
        elif isinstance(operation, AddRequirement):
            if set(operation.requirement.evidence_ids) != set(operation.evidence_ids):
                raise RepositoryIntegrityError(
                    "Proposed requirement evidence must match operation evidence"
                )
            requirement_id = operation.requirement.id
            proposed_name = operation.requirement.name
            proposed_value = _value_json(operation.requirement.value)
            if self.session.get(RequirementIdentity, requirement_id) is None:
                self.session.add(
                    RequirementIdentity(id=requirement_id, tender_id=operation.tender_id)
                )
                self.session.flush()
        elif isinstance(operation, UpdateRequirement):
            requirement_id = operation.target_requirement_id
            proposed_name = None
            proposed_value = _value_json(operation.new_value)
        else:
            requirement_id = operation.target_requirement_id
            proposed_name = None
            proposed_value = None
        self.session.add(
            AmendmentOperationRecord(
                id=operation.id,
                tender_id=operation.tender_id,
                source_document_id=operation.source_document_id,
                kind=operation.kind.value,
                requirement_id=requirement_id,
                accepted_fact_id=accepted_fact_id,
                proposed_name=proposed_name,
                proposed_value=proposed_value,
            )
        )
        self.session.flush()
        self.session.add_all(
            AmendmentOperationEvidence(
                operation_id=operation.id,
                evidence_id=evidence_id,
                tender_id=operation.tender_id,
            )
            for evidence_id in set(operation.evidence_ids)
        )
        self.session.flush()

    def add_change(self, change: ChangeRecord) -> None:
        self.session.add(
            ChangeRecordORM(
                id=change.id,
                tender_id=change.tender_id,
                source_document_id=change.source_document_id,
                operation_id=change.operation_id,
                requirement_id=change.requirement_id,
                accepted_fact_id=change.accepted_fact_id,
                kind=change.kind.value,
                previous_value=(
                    _value_json(change.previous_value)
                    if change.previous_value is not None
                    else None
                ),
                new_value=_value_json(change.new_value) if change.new_value is not None else None,
                from_state_id=change.from_state_id,
                to_state_id=change.to_state_id,
            )
        )
        self.session.flush()
        self.session.add_all(
            ChangeEvidence(
                change_id=change.id,
                evidence_id=evidence_id,
                tender_id=change.tender_id,
            )
            for evidence_id in set(change.evidence_ids)
        )
        self.session.flush()

    def was_applied(self, tender_id: UUID, operation_id: UUID) -> bool:
        return (
            self.session.scalar(
                select(ChangeRecordORM.id).where(
                    ChangeRecordORM.tender_id == tender_id,
                    ChangeRecordORM.operation_id == operation_id,
                )
            )
            is not None
        )

    def applied_operation_for_decision(self, tender_id: UUID, decision: Any) -> UUID | None:
        record = self.session.scalar(
            select(AmendmentAcceptanceRecord)
            .join(
                ChangeRecordORM,
                ChangeRecordORM.operation_id == AmendmentAcceptanceRecord.operation_id,
            )
            .where(
                AmendmentAcceptanceRecord.tender_id == tender_id,
                AmendmentAcceptanceRecord.decision_id == decision.id,
                ChangeRecordORM.tender_id == tender_id,
            )
        )
        if record is None or record.decision_snapshot != decision.model_dump(mode="json"):
            return None
        return record.operation_id

    def proposal_applications(self, tender_id: UUID, inputs: Any) -> ProposalApplicationLookup:
        from app.reconciliation.operations import AmendmentReviewDecision

        rows = self.session.execute(
            select(AmendmentAcceptanceRecord, ChangeRecordORM, TenderStateRecord)
            .outerjoin(
                ChangeRecordORM,
                (ChangeRecordORM.operation_id == AmendmentAcceptanceRecord.operation_id)
                & (ChangeRecordORM.tender_id == AmendmentAcceptanceRecord.tender_id),
            )
            .outerjoin(
                TenderStateRecord,
                (TenderStateRecord.id == ChangeRecordORM.to_state_id)
                & (TenderStateRecord.tender_id == ChangeRecordORM.tender_id),
            )
            .where(
                AmendmentAcceptanceRecord.tender_id == tender_id,
                AmendmentAcceptanceRecord.source_document_id == inputs.source_document_id,
            )
            .order_by(TenderStateRecord.version, TenderStateRecord.as_of_order)
        ).all()
        applied = []
        ambiguous = False
        for acceptance, change, state in rows:
            if change is None or state is None:
                raise PersistedDataIntegrityError("Applied amendment has no resulting change")
            try:
                decision = AmendmentReviewDecision.model_validate_json(
                    json.dumps(acceptance.decision_snapshot)
                )
            except ValidationError as exc:
                raise PersistedDataIntegrityError(
                    "Persisted amendment acceptance is invalid"
                ) from exc
            stored_inputs = decision.verification_inputs
            if (
                decision.id != acceptance.decision_id
                or decision.verification_execution_id != acceptance.verification_execution_id
                or decision.source_document_id != acceptance.source_document_id
                or decision.source_sha256 != acceptance.source_sha256
                or stored_inputs.source_document_id != acceptance.source_document_id
                or stored_inputs.source_sha256 != acceptance.source_sha256
            ):
                raise PersistedDataIntegrityError("Persisted amendment acceptance is inconsistent")
            # Fail closed if corruption bypasses the composite foreign keys.
            if inputs.source_sha256 != acceptance.source_sha256:
                return ProposalApplicationLookup("ambiguous", ())
            same = (
                stored_inputs.extraction_run_id == inputs.extraction_run_id
                and stored_inputs.extraction_artifact_sha256 == inputs.extraction_artifact_sha256
                and stored_inputs.candidate.collection == "proposals"
                and inputs.candidate.collection == "proposals"
                and stored_inputs.candidate.candidate_index == inputs.candidate.candidate_index
            )
            if same:
                applied.append(
                    ProposalApplication(
                        decision, change, state.id, state.version, state.as_of_order
                    )
                )
            elif (
                stored_inputs.extraction_run_id != inputs.extraction_run_id
                or stored_inputs.extraction_artifact_sha256 != inputs.extraction_artifact_sha256
            ):
                ambiguous = True
        if applied:
            return ProposalApplicationLookup("applied", tuple(applied))
        return ProposalApplicationLookup("ambiguous" if ambiguous else "not_applied", ())

    def add_acceptance(
        self, operation_id: UUID, tender_id: UUID, decision: Any, operation_sha256: str
    ) -> None:
        self.session.add(
            AmendmentAcceptanceRecord(
                operation_id=operation_id,
                tender_id=tender_id,
                decision_id=decision.id,
                decision_version=decision.version,
                decision_snapshot=decision.model_dump(mode="json"),
                verification_execution_id=decision.verification_execution_id,
                source_document_id=decision.source_document_id,
                source_sha256=decision.source_sha256,
                operation_sha256=operation_sha256,
            )
        )
        self.session.flush()

    def get_change(self, tender_id: UUID, change_id: UUID) -> ChangeRecord | None:
        row = self.session.scalar(
            select(ChangeRecordORM).where(
                ChangeRecordORM.id == change_id,
                ChangeRecordORM.tender_id == tender_id,
            )
        )
        if row is None:
            return None
        evidence_ids = tuple(
            self.session.scalars(
                select(ChangeEvidence.evidence_id)
                .where(ChangeEvidence.change_id == change_id)
                .order_by(ChangeEvidence.evidence_id)
            )
        )
        try:
            return ChangeRecord(
                id=row.id,
                tender_id=tender_id,
                source_document_id=row.source_document_id,
                operation_id=row.operation_id,
                requirement_id=row.requirement_id,
                accepted_fact_id=row.accepted_fact_id,
                kind=OperationKind(row.kind),
                previous_value=(
                    _value_domain(row.previous_value) if row.previous_value is not None else None
                ),
                new_value=_value_domain(row.new_value) if row.new_value is not None else None,
                evidence_ids=evidence_ids,
                from_state_id=row.from_state_id,
                to_state_id=row.to_state_id,
            )
        except ValidationError as exc:
            raise PersistedDataIntegrityError(
                "Persisted change violates domain invariants"
            ) from exc

    def get_operation(self, tender_id: UUID, operation_id: UUID) -> AmendmentOperation | None:
        row = self.session.scalar(
            select(AmendmentOperationRecord).where(
                AmendmentOperationRecord.id == operation_id,
                AmendmentOperationRecord.tender_id == tender_id,
            )
        )
        if row is None:
            return None
        evidence_ids = tuple(
            self.session.scalars(
                select(AmendmentOperationEvidence.evidence_id)
                .where(AmendmentOperationEvidence.operation_id == operation_id)
                .order_by(AmendmentOperationEvidence.evidence_id)
            )
        )
        common = {
            "id": row.id,
            "tender_id": tender_id,
            "source_document_id": row.source_document_id,
            "evidence_ids": evidence_ids,
            "kind": OperationKind(row.kind),
        }
        try:
            if row.kind == OperationKind.ADD.value:
                payload = common | {
                    "requirement": {
                        "id": row.requirement_id,
                        "tender_id": tender_id,
                        "name": row.proposed_name,
                        "value": row.proposed_value,
                        "evidence_ids": evidence_ids,
                    }
                }
            elif row.accepted_fact_id is not None:
                payload = common | {
                    "target_fact_id": row.accepted_fact_id,
                    "new_value": row.proposed_value,
                }
            else:
                payload = common | (
                    {"target_requirement_id": row.requirement_id}
                    if row.kind == OperationKind.REMOVE.value
                    else {
                        "target_requirement_id": row.requirement_id,
                        "new_value": row.proposed_value,
                    }
                )
            return _OPERATION.validate_json(json.dumps(payload, default=str))
        except ValidationError as exc:
            raise PersistedDataIntegrityError("Persisted amendment operation is invalid") from exc


class ReviewIssueRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, issue: ReviewIssue) -> None:
        self.session.add(
            ReviewIssueRecord(
                id=issue.id,
                tender_id=issue.tender_id,
                kind=issue.kind,
                description=issue.description,
                operation_id=issue.operation_id,
                resolved_at=issue.resolved_at,
            )
        )
        self.session.flush()
        self.session.add_all(
            ReviewIssueSourceDocument(
                issue_id=issue.id,
                source_document_id=document_id,
                tender_id=issue.tender_id,
            )
            for document_id in set(issue.source_document_ids)
        )
        self.session.add_all(
            ReviewIssueEvidence(
                issue_id=issue.id,
                evidence_id=evidence_id,
                tender_id=issue.tender_id,
            )
            for evidence_id in set(issue.evidence_ids)
        )
        self.session.flush()

    def list_unresolved(self, tender_id: UUID) -> tuple[ReviewIssue, ...]:
        rows = list(
            self.session.scalars(
                select(ReviewIssueRecord)
                .where(
                    ReviewIssueRecord.tender_id == tender_id,
                    ReviewIssueRecord.resolved_at.is_(None),
                )
                .order_by(ReviewIssueRecord.id)
            )
        )
        if not rows:
            return ()
        issue_ids = [row.id for row in rows]
        sources: dict[UUID, list[UUID]] = {issue_id: [] for issue_id in issue_ids}
        evidence: dict[UUID, list[UUID]] = {issue_id: [] for issue_id in issue_ids}
        source_rows = self.session.execute(
            select(ReviewIssueSourceDocument.issue_id, ReviewIssueSourceDocument.source_document_id)
            .where(ReviewIssueSourceDocument.issue_id.in_(issue_ids))
            .order_by(
                ReviewIssueSourceDocument.issue_id,
                ReviewIssueSourceDocument.source_document_id,
            )
        )
        for issue_id, source_id in source_rows:
            sources[issue_id].append(source_id)
        evidence_rows = self.session.execute(
            select(ReviewIssueEvidence.issue_id, ReviewIssueEvidence.evidence_id)
            .where(ReviewIssueEvidence.issue_id.in_(issue_ids))
            .order_by(ReviewIssueEvidence.issue_id, ReviewIssueEvidence.evidence_id)
        )
        for issue_id, evidence_id in evidence_rows:
            evidence[issue_id].append(evidence_id)
        return tuple(self._domain(row, sources[row.id], evidence[row.id]) for row in rows)

    def _domain(
        self, row: ReviewIssueRecord, source_ids: list[UUID], evidence_ids: list[UUID]
    ) -> ReviewIssue:
        try:
            return ReviewIssue(
                id=row.id,
                tender_id=row.tender_id,
                kind=row.kind,
                description=row.description,
                source_document_ids=tuple(source_ids),
                evidence_ids=tuple(evidence_ids),
                operation_id=row.operation_id,
                resolved_at=row.resolved_at,
            )
        except ValidationError as exc:
            raise PersistedDataIntegrityError("Persisted review issue is invalid") from exc


class TenderStateRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def append(
        self,
        state: TenderState,
        revision_ids: Mapping[UUID, UUID],
        revision_sources: Mapping[UUID, UUID] | None = None,
        revision_metadata: Mapping[UUID, Any] | None = None,
        *,
        changes: tuple[ChangeRecord, ...] = (),
    ) -> None:
        """Append a full snapshot with explicit revision membership.

        revision_sources identifies newly introduced revisions and their source documents.
        """
        revision_sources = revision_sources or {}
        revision_metadata = revision_metadata or {}
        change_ids = tuple(change.id for change in changes)
        if (
            len(change_ids) != len(set(change_ids))
            or set(change_ids) != set(state.applied_change_ids)
            or any(
                change.tender_id != state.tender_id or change.to_state_id != state.id
                for change in changes
            )
        ):
            raise RepositoryIntegrityError(
                "Changes must uniquely match the state applied-change IDs and target state"
            )
        requirement_ids = {item.id for item in state.requirements}
        if set(revision_ids) != requirement_ids or not set(revision_sources) <= requirement_ids:
            raise RepositoryIntegrityError("Every state requirement needs an explicit revision")
        # A tender row serializes supported appends even when versions do not yet exist.
        tender = self.session.scalar(
            select(TenderRecord).where(TenderRecord.id == state.tender_id).with_for_update()
        )
        if tender is None:
            raise RepositoryIntegrityError("Tender does not exist")
        for requirement_id, revision_id in revision_ids.items():
            if requirement_id in revision_sources:
                if self.session.get(RequirementRevision, revision_id) is not None:
                    raise RepositoryIntegrityError("Requirement revision ID already exists")
                continue
            selected = self.session.get(RequirementRevision, revision_id)
            if selected is None:
                raise RepositoryIntegrityError("Selected requirement revision does not exist")
            introduced_version = self.session.scalar(
                select(TenderStateRecord.version).where(
                    TenderStateRecord.id == selected.introduced_in_state_id,
                    TenderStateRecord.tender_id == state.tender_id,
                )
            )
            if introduced_version is None or introduced_version > state.version:
                raise RepositoryIntegrityError(
                    "Snapshot cannot select a later requirement revision"
                )
        if self.session.scalar(
            select(TenderStateRecord.id).where(
                TenderStateRecord.tender_id == state.tender_id,
                TenderStateRecord.version == state.version,
            )
        ):
            raise RepositoryIntegrityError("Tender state version already exists")
        latest = self.session.scalar(
            select(TenderStateRecord)
            .where(TenderStateRecord.tender_id == state.tender_id)
            .order_by(TenderStateRecord.version.desc())
            .limit(1)
        )
        if latest and (state.version <= latest.version or state.as_of_order < latest.as_of_order):
            raise RepositoryIntegrityError("Tender states must be appended in recorded order")
        with self.session.begin_nested():
            record = TenderStateRecord(
                id=state.id,
                tender_id=state.tender_id,
                version=state.version,
                as_of_order=state.as_of_order,
            )
            self.session.add(record)
            self.session.flush()
            members: list[TenderStateRequirement] = []
            for requirement in state.requirements:
                if requirement.tender_id != state.tender_id:
                    raise RepositoryIntegrityError("Requirement belongs to another tender")
                revision_id = revision_ids[requirement.id]
                source_id = revision_sources.get(requirement.id)
                revision = self.session.get(RequirementRevision, revision_id)
                if source_id is not None:
                    identity = self.session.get(RequirementIdentity, requirement.id)
                    if identity is None:
                        self.session.add(
                            RequirementIdentity(id=requirement.id, tender_id=state.tender_id)
                        )
                        self.session.flush()
                    revision = RequirementRevision(
                        id=revision_id,
                        tender_id=state.tender_id,
                        requirement_id=requirement.id,
                        introduced_in_state_id=state.id,
                        source_document_id=source_id,
                        name=requirement.name,
                        value=_value_json(requirement.value),
                        approved_metadata=(
                            revision_metadata[requirement.id].model_dump(mode="json")
                            if requirement.id in revision_metadata
                            else None
                        ),
                    )
                    self.session.add(revision)
                    self.session.flush()
                    self.session.add_all(
                        RequirementRevisionEvidence(
                            revision_id=revision_id,
                            evidence_id=evidence_id,
                            tender_id=state.tender_id,
                        )
                        for evidence_id in set(requirement.evidence_ids)
                    )
                    self.session.flush()
                if revision is None:
                    raise RepositoryIntegrityError("Selected requirement revision does not exist")
                if (
                    revision.tender_id != state.tender_id
                    or revision.requirement_id != requirement.id
                    or revision.name != requirement.name
                    or _value_domain(revision.value) != requirement.value
                ):
                    raise RepositoryIntegrityError(
                        "Selected revision does not match the domain requirement"
                    )
                expected_metadata = revision_metadata.get(requirement.id)
                if (
                    source_id is None
                    and expected_metadata is not None
                    and (revision.approved_metadata != expected_metadata.model_dump(mode="json"))
                ):
                    raise RepositoryIntegrityError("Selected revision metadata does not match")
                revision_evidence = set(
                    self.session.scalars(
                        select(RequirementRevisionEvidence.evidence_id).where(
                            RequirementRevisionEvidence.revision_id == revision.id,
                            RequirementRevisionEvidence.tender_id == state.tender_id,
                        )
                    )
                )
                if revision_evidence != set(requirement.evidence_ids):
                    raise RepositoryIntegrityError(
                        "Selected revision evidence does not match requirement"
                    )
                introduced_version = self.session.scalar(
                    select(TenderStateRecord.version).where(
                        TenderStateRecord.id == revision.introduced_in_state_id,
                        TenderStateRecord.tender_id == state.tender_id,
                    )
                )
                if introduced_version is None or introduced_version > state.version:
                    raise RepositoryIntegrityError(
                        "Snapshot cannot select a later requirement revision"
                    )
                members.append(
                    TenderStateRequirement(
                        state_id=state.id,
                        requirement_id=requirement.id,
                        revision_id=revision.id,
                        tender_id=state.tender_id,
                    )
                )
            self.session.add_all(members)
            self.session.flush()
            for fact in state.accepted_facts:
                FactRepository(self.session).add_accepted(state.id, fact)
            for change in changes:
                AmendmentRepository(self.session).add_change(change)
            self.session.add_all(
                TenderStateChange(state_id=state.id, change_id=change_id, tender_id=state.tender_id)
                for change_id in state.applied_change_ids
            )
            self.session.flush()

    def get(self, tender_id: UUID, version: int | None = None) -> TenderState | None:
        statement = select(TenderStateRecord).where(TenderStateRecord.tender_id == tender_id)
        if version is not None:
            statement = statement.where(TenderStateRecord.version == version)
        else:
            statement = statement.order_by(TenderStateRecord.version.desc()).limit(1)
        record = self.session.scalar(statement)
        if record is None:
            return None
        rows = self.session.execute(
            select(TenderStateRequirement, RequirementRevision)
            .join(RequirementRevision, TenderStateRequirement.revision_id == RequirementRevision.id)
            .where(
                TenderStateRequirement.state_id == record.id,
                TenderStateRequirement.tender_id == tender_id,
            )
            .order_by(TenderStateRequirement.requirement_id)
        ).all()
        revision_ids = [revision.id for _, revision in rows]
        evidence_by_revision: dict[UUID, list[UUID]] = {
            revision_id: [] for revision_id in revision_ids
        }
        if revision_ids:
            for revision_id, evidence_id in self.session.execute(
                select(
                    RequirementRevisionEvidence.revision_id,
                    RequirementRevisionEvidence.evidence_id,
                )
                .where(
                    RequirementRevisionEvidence.tender_id == tender_id,
                    RequirementRevisionEvidence.revision_id.in_(revision_ids),
                )
                .order_by(
                    RequirementRevisionEvidence.revision_id,
                    RequirementRevisionEvidence.evidence_id,
                )
            ):
                evidence_by_revision[revision_id].append(evidence_id)
        requirements = tuple(
            Requirement(
                id=membership.requirement_id,
                tender_id=tender_id,
                name=revision.name,
                value=_value_domain(revision.value),
                evidence_ids=tuple(evidence_by_revision[revision.id]),
            )
            for membership, revision in rows
        )
        accepted_rows = self.session.scalars(
            select(AcceptedFactRecord)
            .where(
                AcceptedFactRecord.state_id == record.id, AcceptedFactRecord.tender_id == tender_id
            )
            .order_by(AcceptedFactRecord.id)
        )
        accepted_list = list(accepted_rows)
        accepted_evidence: dict[UUID, list[UUID]] = {fact.id: [] for fact in accepted_list}
        if accepted_list:
            for fact_id, evidence_id in self.session.execute(
                select(AcceptedFactEvidence.fact_id, AcceptedFactEvidence.evidence_id)
                .where(
                    AcceptedFactEvidence.tender_id == tender_id,
                    AcceptedFactEvidence.state_id == record.id,
                    AcceptedFactEvidence.fact_id.in_([fact.id for fact in accepted_list]),
                )
                .order_by(AcceptedFactEvidence.fact_id, AcceptedFactEvidence.evidence_id)
            ):
                accepted_evidence[fact_id].append(evidence_id)
        accepted = tuple(
            AcceptedFact(
                id=fact.id,
                tender_id=tender_id,
                field_name=fact.field_name,
                value=_value_domain(fact.value),
                evidence_ids=tuple(accepted_evidence[fact.id]),
            )
            for fact in accepted_list
        )
        changes = tuple(
            self.session.scalars(
                select(TenderStateChange.change_id)
                .where(
                    TenderStateChange.state_id == record.id,
                    TenderStateChange.tender_id == tender_id,
                )
                .order_by(TenderStateChange.change_id)
            )
        )
        try:
            return TenderState(
                id=record.id,
                tender_id=tender_id,
                version=record.version,
                as_of_order=record.as_of_order,
                requirements=requirements,
                accepted_facts=accepted,
                applied_change_ids=changes,
            )
        except ValidationError as exc:
            raise PersistedDataIntegrityError(
                "Persisted tender state violates domain invariants"
            ) from exc

    def revision_map(self, tender_id: UUID, state_id: UUID) -> dict[UUID, UUID]:
        """Read the exact immutable revision membership for a loaded snapshot."""
        return dict(
            self.session.execute(
                select(
                    TenderStateRequirement.requirement_id, TenderStateRequirement.revision_id
                ).where(
                    TenderStateRequirement.tender_id == tender_id,
                    TenderStateRequirement.state_id == state_id,
                )
            ).all()
        )

    def revision_metadata_map(self, tender_id: UUID, state_id: UUID) -> dict[UUID, Any]:
        """Read metadata from the exact immutable revisions selected by a snapshot."""
        from app.domain.metadata import RequirementMetadata

        rows = self.session.execute(
            select(TenderStateRequirement.requirement_id, RequirementRevision.approved_metadata)
            .join(RequirementRevision, TenderStateRequirement.revision_id == RequirementRevision.id)
            .where(
                TenderStateRequirement.tender_id == tender_id,
                TenderStateRequirement.state_id == state_id,
            )
        )
        result = {}
        for requirement_id, raw in rows:
            if raw is not None:
                try:
                    result[requirement_id] = RequirementMetadata.model_validate_json(
                        json.dumps(raw)
                    )
                except ValidationError as exc:
                    raise PersistedDataIntegrityError(
                        "Persisted requirement metadata is invalid"
                    ) from exc
        return result


@dataclass(frozen=True, slots=True)
class PersistedVerificationExecution:
    id: UUID
    tender_id: UUID
    verification: EvidenceVerification
    policy: AcceptancePolicyResult
    record_sequence: int | None = None
    recorded_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class PersistedReviewDecision:
    id: UUID
    tender_id: UUID
    source_document_id: UUID
    verification_execution_id: UUID
    decision: HumanReviewDecision


def _verified_snapshot_values(verification, policy):
    """Re-validate even frozen values, since model_copy can bypass validation."""
    from app.verification.models import EvidenceVerification
    from app.verification.policy import AcceptancePolicyResult

    try:
        verification = EvidenceVerification.model_validate_json(verification.model_dump_json())
        policy = AcceptancePolicyResult.model_validate_json(policy.model_dump_json())
    except (AttributeError, ValidationError, ValueError, TypeError) as exc:
        raise RepositoryIntegrityError("Verification snapshot is invalid") from exc
    if (
        policy.inputs != verification.inputs
        or policy.verification_schema_version != verification.schema_version
        or policy.verification_policy_version != verification.policy_version
        or policy.verification_implementation_version != verification.implementation_version
    ):
        raise RepositoryIntegrityError("Policy snapshot provenance does not match verification")
    return verification, policy


def _validate_verification_parents(
    session: Session, tender_id: UUID, verification: EvidenceVerification
) -> None:
    inputs = verification.inputs
    source = session.get(SourceDocumentRecord, inputs.source_document_id)
    if (
        source is None
        or source.tender_id != tender_id
        or source.content_sha256 != inputs.source_sha256
        or source.kind != inputs.document_kind
    ):
        raise RepositoryIntegrityError("Verification source ownership or identity is invalid")

    extraction = session.get(ExtractionRunRecord, inputs.extraction_run_id)
    if (
        extraction is None
        or extraction.source_document_id != inputs.source_document_id
        or extraction.source_sha256 != inputs.source_sha256
        or extraction.outcome != "success"
        or extraction.result_artifact is None
        or extraction.configuration.get("document_kind") != inputs.document_kind
    ):
        raise RepositoryIntegrityError("Selected extraction run does not match verification inputs")
    artifact = extraction.result_artifact
    try:
        artifact_digest = hashlib.sha256(canonical_artifact_bytes(artifact)).hexdigest()
        normalization = artifact["normalization"]
        output = artifact["output"]
        if (
            artifact.get("schema_version") != "1"
            or output["document_kind"] != inputs.document_kind
            or normalization["source_document_id"] != str(inputs.source_document_id)
            or normalization["source_sha256"] != inputs.source_sha256
            or normalization["document_kind"] != inputs.document_kind
            or normalization["version"] != "procurement-values-v1"
        ):
            raise ValueError("artifact identity mismatch")
        extraction_model = (
            OriginalDocumentExtraction
            if inputs.document_kind == "original"
            else AmendmentDocumentExtraction
        )
        validated_output = extraction_model.model_validate_json(canonical_artifact_bytes(output))
        if validated_output.model_dump(mode="json") != output:
            raise ValueError("artifact output is not canonical")
        candidates = output.get(inputs.candidate.collection)
        if not isinstance(candidates, list) or inputs.candidate.candidate_index >= len(candidates):
            raise ValueError("candidate path is not present in selected artifact")
        if inputs.candidate.evidence_index is not None:
            evidence = candidates[inputs.candidate.candidate_index].get("evidence")
            if not isinstance(evidence, list) or inputs.candidate.evidence_index >= len(evidence):
                raise ValueError("evidence path is not present in selected artifact")
    except (KeyError, TypeError, ValueError) as exc:
        raise RepositoryIntegrityError("Selected extraction artifact is invalid") from exc
    if (
        extraction.configuration.get("artifact_sha256") != artifact_digest
        or extraction.configuration.get("artifact_size_bytes")
        != len(canonical_artifact_bytes(artifact))
        or inputs.extraction_artifact_sha256 != artifact_digest
    ):
        raise RepositoryIntegrityError("Selected extraction artifact digest does not match")

    parse_reference = inputs.parse_artifact
    if parse_reference is None:
        return
    parse = session.get(DocumentParseRunRecord, parse_reference.run_id)
    if (
        parse is None
        or parse.source_document_id != inputs.source_document_id
        or parse.source_sha256 != inputs.source_sha256
        or parse.artifact_sha256 != parse_reference.artifact_sha256
        or parse.outcome == "failed"
    ):
        raise RepositoryIntegrityError("Selected parse run does not match verification inputs")


class VerificationExecutionRepository:
    """Append and retrieve exact versioned verification and policy snapshots."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, execution: PersistedVerificationExecution) -> PersistedVerificationExecution:
        self.session.scalar(
            select(TenderRecord.id).where(TenderRecord.id == execution.tender_id).with_for_update()
        )
        verification, policy = _verified_snapshot_values(execution.verification, execution.policy)
        _validate_verification_parents(self.session, execution.tender_id, verification)
        inputs = verification.inputs
        row = VerificationExecutionRecord(
            id=execution.id,
            tender_id=execution.tender_id,
            source_document_id=inputs.source_document_id,
            source_sha256=inputs.source_sha256,
            document_kind=inputs.document_kind,
            extraction_run_id=inputs.extraction_run_id,
            extraction_artifact_sha256=inputs.extraction_artifact_sha256,
            candidate_collection=inputs.candidate.collection,
            candidate_index=inputs.candidate.candidate_index,
            candidate_evidence_index=inputs.candidate.evidence_index,
            parse_run_id=inputs.parse_artifact.run_id if inputs.parse_artifact else None,
            parse_artifact_sha256=(
                inputs.parse_artifact.artifact_sha256 if inputs.parse_artifact else None
            ),
            verification=verification.model_dump(mode="json"),
            policy=policy.model_dump(mode="json"),
        )
        self._insert(
            row,
            {
                "pk_verification_executions",
                "uq_verification_executions_owner",
                "fk_verification_executions_source_owner",
                "fk_verification_executions_extraction_identity",
                "fk_verification_executions_parse_identity",
            },
        )
        self.session.refresh(row, attribute_names=["record_sequence", "recorded_at"])
        return replace(execution, record_sequence=row.record_sequence, recorded_at=row.recorded_at)

    def get(self, tender_id: UUID, execution_id: UUID) -> PersistedVerificationExecution | None:
        row = self.session.scalar(
            select(VerificationExecutionRecord).where(
                VerificationExecutionRecord.tender_id == tender_id,
                VerificationExecutionRecord.id == execution_id,
            )
        )
        return self._domain(row) if row else None

    def list_for_tender(
        self,
        tender_id: UUID,
        *,
        extraction_run_id: UUID | None = None,
        limit: int,
        offset: int,
    ) -> tuple[PersistedVerificationExecution, ...]:
        query = select(VerificationExecutionRecord).where(
            VerificationExecutionRecord.tender_id == tender_id
        )
        if extraction_run_id is not None:
            query = query.where(VerificationExecutionRecord.extraction_run_id == extraction_run_id)
        # Legacy rows precede post-migration rows; ID order among legacy rows is not chronology.
        query = (
            query.order_by(
                VerificationExecutionRecord.record_sequence.nulls_first(),
                VerificationExecutionRecord.id,
            )
            .limit(limit)
            .offset(offset)
        )
        return tuple(self._domain(row) for row in self.session.scalars(query))

    def list_for_inputs(
        self, tender_id: UUID, inputs: VerificationInputs
    ) -> tuple[PersistedVerificationExecution, ...]:
        query = (
            select(VerificationExecutionRecord)
            .where(
                VerificationExecutionRecord.tender_id == tender_id,
                VerificationExecutionRecord.source_document_id == inputs.source_document_id,
                VerificationExecutionRecord.source_sha256 == inputs.source_sha256,
                VerificationExecutionRecord.document_kind == inputs.document_kind,
                VerificationExecutionRecord.extraction_run_id == inputs.extraction_run_id,
                VerificationExecutionRecord.extraction_artifact_sha256
                == inputs.extraction_artifact_sha256,
                VerificationExecutionRecord.candidate_collection == inputs.candidate.collection,
                VerificationExecutionRecord.candidate_index == inputs.candidate.candidate_index,
                VerificationExecutionRecord.candidate_evidence_index
                == inputs.candidate.evidence_index,
                VerificationExecutionRecord.parse_run_id
                == (inputs.parse_artifact.run_id if inputs.parse_artifact else None),
                VerificationExecutionRecord.parse_artifact_sha256
                == (inputs.parse_artifact.artifact_sha256 if inputs.parse_artifact else None),
            )
            # Legacy rows precede post-migration rows; ID order among legacy rows is not chronology.
            .order_by(
                VerificationExecutionRecord.record_sequence.nulls_first(),
                VerificationExecutionRecord.id,
            )
        )
        return tuple(self._domain(row) for row in self.session.scalars(query))

    def list_for_scope(
        self,
        tender_id: UUID,
        source_document_id: UUID,
        extraction_run_id: UUID,
        extraction_artifact_sha256: str,
        parse_run_id: UUID,
        parse_artifact_sha256: str,
    ) -> tuple[PersistedVerificationExecution, ...]:
        # Full history is bounded to one tender/document/extraction/parse identity.
        query = (
            select(VerificationExecutionRecord)
            .where(
                VerificationExecutionRecord.tender_id == tender_id,
                VerificationExecutionRecord.source_document_id == source_document_id,
                VerificationExecutionRecord.extraction_run_id == extraction_run_id,
                VerificationExecutionRecord.extraction_artifact_sha256
                == extraction_artifact_sha256,
                VerificationExecutionRecord.parse_run_id == parse_run_id,
                VerificationExecutionRecord.parse_artifact_sha256 == parse_artifact_sha256,
            )
            .order_by(
                VerificationExecutionRecord.record_sequence.nulls_first(),
                VerificationExecutionRecord.id,
            )
        )
        return tuple(self._domain(row) for row in self.session.scalars(query))

    def decision_counts(self, execution_ids: tuple[UUID, ...]) -> dict[UUID, int]:
        if not execution_ids:
            return {}
        rows = self.session.execute(
            select(
                ReviewDecisionRecord.verification_execution_id,
                func.count(ReviewDecisionRecord.id),
            )
            .where(ReviewDecisionRecord.verification_execution_id.in_(execution_ids))
            .group_by(ReviewDecisionRecord.verification_execution_id)
        )
        return {execution_id: count for execution_id, count in rows}

    def _domain(self, row: VerificationExecutionRecord) -> PersistedVerificationExecution:
        from app.verification.models import EvidenceVerification
        from app.verification.policy import AcceptancePolicyResult

        try:
            verification = EvidenceVerification.model_validate_json(json.dumps(row.verification))
            policy = AcceptancePolicyResult.model_validate_json(json.dumps(row.policy))
        except (ValidationError, ValueError, TypeError) as exc:
            raise PersistedDataIntegrityError("Persisted verification snapshot is invalid") from exc
        inputs = verification.inputs
        if (
            row.source_document_id != inputs.source_document_id
            or row.source_sha256 != inputs.source_sha256
            or row.document_kind != inputs.document_kind
            or row.extraction_run_id != inputs.extraction_run_id
            or row.extraction_artifact_sha256 != inputs.extraction_artifact_sha256
            or row.candidate_collection != inputs.candidate.collection
            or row.candidate_index != inputs.candidate.candidate_index
            or row.candidate_evidence_index != inputs.candidate.evidence_index
            or row.parse_run_id != (inputs.parse_artifact.run_id if inputs.parse_artifact else None)
            or row.parse_artifact_sha256
            != (inputs.parse_artifact.artifact_sha256 if inputs.parse_artifact else None)
        ):
            raise PersistedDataIntegrityError("Persisted verification provenance is inconsistent")
        try:
            verification, policy = _verified_snapshot_values(verification, policy)
            _validate_verification_parents(self.session, row.tender_id, verification)
        except RepositoryIntegrityError as exc:
            raise PersistedDataIntegrityError(
                "Persisted verification data is inconsistent"
            ) from exc
        return PersistedVerificationExecution(
            row.id, row.tender_id, verification, policy, row.record_sequence, row.recorded_at
        )

    def _insert(self, row: VerificationExecutionRecord, known_constraints: set[str]) -> None:
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint in known_constraints:
                raise RepositoryIntegrityError(
                    "Verification execution conflicts with provenance"
                ) from exc
            raise


class ReviewDecisionRepository:
    """Append-only decision history; no latest decision is selected as authoritative."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def append(
        self,
        tender_id: UUID,
        verification_execution_id: UUID,
        decision: HumanReviewDecision,
        *,
        decision_id: UUID | None = None,
    ) -> UUID:
        from app.verification.policy import HumanReviewDecision

        if (
            self.session.scalar(
                select(TenderRecord.id).where(TenderRecord.id == tender_id).with_for_update()
            )
            is None
        ):
            raise RepositoryIntegrityError("Review decision requires a stored tender")
        execution = VerificationExecutionRepository(self.session).get(
            tender_id, verification_execution_id
        )
        if execution is None:
            raise RepositoryIntegrityError("Review decision requires a stored verification")
        try:
            decision = HumanReviewDecision.model_validate_json(decision.model_dump_json())
        except (AttributeError, ValidationError, ValueError, TypeError) as exc:
            raise RepositoryIntegrityError("Review decision is invalid") from exc
        if decision.verification != execution.verification or decision.policy != execution.policy:
            raise RepositoryIntegrityError("Review decision does not match stored verification")
        if (
            decision.metadata_approval is not None
            and execution.verification.inputs.candidate.collection != "requirements"
        ):
            raise RepositoryIntegrityError("Metadata approval requires a requirement candidate")
        last_order = self.session.scalar(
            select(func.max(ReviewDecisionRecord.decision_order)).where(
                ReviewDecisionRecord.verification_execution_id == verification_execution_id
            )
        )
        row = ReviewDecisionRecord(
            id=decision_id or uuid4(),
            tender_id=tender_id,
            source_document_id=execution.verification.inputs.source_document_id,
            verification_execution_id=verification_execution_id,
            decision_order=(last_order or 0) + 1,
            decision=decision.model_dump(mode="json"),
        )
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint in {
                "pk_verification_review_decisions",
                "fk_verification_review_decisions_execution_owner",
            }:
                raise RepositoryIntegrityError(
                    "Review decision conflicts with verification"
                ) from exc
            raise
        return row.id

    def get(self, tender_id: UUID, decision_id: UUID) -> PersistedReviewDecision | None:
        row = self.session.scalar(
            select(ReviewDecisionRecord).where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.id == decision_id,
            )
        )
        return self._domain(row) if row else None

    def history(
        self, tender_id: UUID, verification_execution_id: UUID
    ) -> tuple[PersistedReviewDecision, ...]:
        execution = VerificationExecutionRepository(self.session).get(
            tender_id, verification_execution_id
        )
        if execution is None:
            return ()
        rows = self.session.scalars(
            select(ReviewDecisionRecord)
            .where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.verification_execution_id == verification_execution_id,
            )
            .order_by(ReviewDecisionRecord.decision_order.nulls_first(), ReviewDecisionRecord.id)
        )
        return tuple(self._domain(row) for row in rows)

    def effective_decision(
        self, tender_id: UUID, verification_execution_id: UUID
    ) -> tuple[str, PersistedReviewDecision | None]:
        execution = VerificationExecutionRepository(self.session).get(
            tender_id, verification_execution_id
        )
        if execution is None:
            return "none", None
        rows = self.session.scalars(
            select(ReviewDecisionRecord)
            .where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.verification_execution_id == verification_execution_id,
            )
            .order_by(ReviewDecisionRecord.decision_order.desc().nulls_last())
        ).all()
        if not rows:
            return "none", None
        # This read fails closed on null orders; baseline acceptance ignores legacy nulls.
        if any(row.decision_order is None for row in rows):
            return "ambiguous", None
        greatest = max(row.decision_order for row in rows)
        selected = [row for row in rows if row.decision_order == greatest]
        if len(selected) != 1:
            return "ambiguous", None
        return "effective", self._domain(selected[0])

    def effective_amendment_blockers(
        self, tender_id: UUID, inputs: VerificationInputs
    ) -> tuple[UUID, ...]:
        """Return effective blockers across executions sharing these exact inputs."""
        executions = VerificationExecutionRepository(self.session).list_for_inputs(
            tender_id, inputs
        )
        ids = tuple(item.id for item in executions)
        if not ids:
            return ()
        rows = self.session.scalars(
            select(ReviewDecisionRecord)
            .where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.verification_execution_id.in_(ids),
            )
            .order_by(
                ReviewDecisionRecord.verification_execution_id,
                ReviewDecisionRecord.decision_order.nulls_first(),
                ReviewDecisionRecord.id,
            )
        ).all()
        by_execution: dict[UUID, list[ReviewDecisionRecord]] = {}
        for row in rows:
            self._domain(row)
            by_execution.setdefault(row.verification_execution_id, []).append(row)
        blocking = []
        # Unordered legacy rows and an effective stored accept are readable but
        # unresolvable histories; callers fail closed. Undecodable rows stay
        # PersistedDataIntegrityError so they surface as corruption.
        for history in by_execution.values():
            ordered = [row for row in history if row.decision_order is not None]
            if not ordered:
                raise RepositoryIntegrityError("Review decision history has no ordering")
            greatest = max(row.decision_order for row in ordered)
            effective = [row for row in ordered if row.decision_order == greatest]
            if len(effective) != 1:
                raise RepositoryIntegrityError("Review decision history ordering is ambiguous")
            selected = self._domain(effective[0])
            kind = selected.decision.decision.value
            if kind == "accept":
                raise RepositoryIntegrityError("Amendment review history contains an acceptance")
            if kind in {"reject", "defer"}:
                blocking.append(selected.id)
        return tuple(sorted(blocking))

    def _domain(self, row: ReviewDecisionRecord) -> PersistedReviewDecision:
        from app.verification.policy import HumanReviewDecision

        try:
            decision = HumanReviewDecision.model_validate_json(json.dumps(row.decision))
        except (ValidationError, ValueError, TypeError) as exc:
            raise PersistedDataIntegrityError("Persisted review decision is invalid") from exc
        execution = VerificationExecutionRepository(self.session).get(
            row.tender_id, row.verification_execution_id
        )
        if (
            execution is None
            or row.source_document_id != execution.verification.inputs.source_document_id
            or decision.verification != execution.verification
            or decision.policy != execution.policy
        ):
            raise PersistedDataIntegrityError(
                "Persisted review decision provenance is inconsistent"
            )
        return PersistedReviewDecision(
            row.id,
            row.tender_id,
            row.source_document_id,
            row.verification_execution_id,
            decision,
        )

    def require_effective_acceptance(
        self, tender_id: UUID, verification_execution_id: UUID, decision_id: UUID
    ) -> PersistedReviewDecision:
        selected = self.get(tender_id, decision_id)
        order = self.session.scalar(
            select(ReviewDecisionRecord.decision_order).where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.id == decision_id,
            )
        )
        if (
            selected is None
            or selected.verification_execution_id != verification_execution_id
            or order is None
            or selected.decision.decision.value != "accept"
        ):
            raise RepositoryIntegrityError(
                "Selected review decision is not an effective acceptance"
            )
        history = self.session.scalars(
            select(ReviewDecisionRecord)
            .where(
                ReviewDecisionRecord.tender_id == tender_id,
                ReviewDecisionRecord.verification_execution_id == verification_execution_id,
            )
            .order_by(ReviewDecisionRecord.decision_order.desc().nulls_last())
        ).all()
        greatest = [row for row in history if row.decision_order == order]
        if len(greatest) != 1 or greatest[0].id != decision_id:
            raise RepositoryIntegrityError(
                "Review decision history does not authorize this acceptance"
            )
        if any(row.decision_order is not None and row.decision_order > order for row in history):
            raise RepositoryIntegrityError(
                "Review decision history does not authorize this acceptance"
            )
        return selected
