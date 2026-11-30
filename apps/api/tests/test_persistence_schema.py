from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.orm import configure_mappers

import app.db.models  # noqa: F401
from app.db.base import Base


def test_persistence_models_register_all_domain_tables() -> None:
    configure_mappers()

    assert set(Base.metadata.tables) == {
        "tenders",
        "source_documents",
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
        "amendment_operation_evidence",
        "change_records",
        "change_evidence",
        "tender_state_changes",
        "review_issues",
        "review_issue_source_documents",
        "review_issue_evidence",
    }


def test_metadata_contains_named_integrity_and_cross_tender_constraints() -> None:
    documents = Base.metadata.tables["source_documents"]
    assert any(isinstance(item, CheckConstraint) for item in documents.constraints)
    assert any(isinstance(item, UniqueConstraint) for item in documents.constraints)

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
