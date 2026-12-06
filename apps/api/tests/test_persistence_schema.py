from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers

import app.db.models  # noqa: F401
from app.db.base import Base


def test_persistence_models_register_all_domain_tables() -> None:
    configure_mappers()

    assert set(Base.metadata.tables) == {
        "tenders",
        "source_documents",
        "document_parse_runs",
        "extraction_runs",
        "evidence_spans",
        "extracted_facts",
        "extracted_fact_evidence",
        "accepted_facts",
        "accepted_fact_evidence",
        "requirements",
        "tender_states",
        "requirement_revisions",
        "tender_state_requirements",
        "requirement_revision_evidence",
        "amendment_operations",
        "amendment_acceptances",
        "reconciliation_conflicts",
        "reconciliation_conflict_decisions",
        "amendment_operation_evidence",
        "change_records",
        "change_evidence",
        "tender_state_changes",
        "review_issues",
        "review_issue_source_documents",
        "review_issue_evidence",
        "verification_executions",
        "verification_review_decisions",
        "evaluation_runs",
    }


def test_metadata_contains_named_integrity_and_cross_tender_constraints() -> None:
    documents = Base.metadata.tables["source_documents"]
    assert any(isinstance(item, CheckConstraint) for item in documents.constraints)
    assert any(isinstance(item, UniqueConstraint) for item in documents.constraints)
    assert any(
        isinstance(item, UniqueConstraint)
        and {column.name for column in item.columns} == {"id", "content_sha256"}
        for item in documents.constraints
    )

    parse_runs = Base.metadata.tables["document_parse_runs"]
    assert any(isinstance(item, CheckConstraint) for item in parse_runs.constraints)
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 2
        for item in parse_runs.constraints
    )

    extraction_runs = Base.metadata.tables["extraction_runs"]
    assert any(isinstance(item, CheckConstraint) for item in extraction_runs.constraints)
    assert any(
        isinstance(item, UniqueConstraint)
        and {column.name for column in item.columns}
        == {"id", "source_document_id", "source_sha256"}
        for item in extraction_runs.constraints
    )
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 2
        for item in extraction_runs.constraints
    )

    evidence = Base.metadata.tables["evidence_spans"]
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 2
        for item in evidence.constraints
    )

    membership = Base.metadata.tables["tender_state_requirements"]
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 3
        for item in membership.constraints
    )

    executions = Base.metadata.tables["verification_executions"]
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 4
        for item in executions.constraints
    )
    assert any(
        isinstance(item, CheckConstraint) and "parse_identity_paired" in str(item.name)
        for item in executions.constraints
    )
    decisions = Base.metadata.tables["verification_review_decisions"]
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 3
        for item in decisions.constraints
    )

    changes = Base.metadata.tables["change_records"]
    assert any(
        isinstance(item, UniqueConstraint) and item.name == "uq_change_records_tender_operation"
        for item in changes.constraints
    )
    acceptances = Base.metadata.tables["amendment_acceptances"]
    assert any(
        isinstance(item, ForeignKeyConstraint) and len(item.elements) == 3
        for item in acceptances.constraints
    )
