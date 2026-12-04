"""PostgreSQL transaction guarantees used by analysis context reads."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_persistence_integration import (
    _create_verification_case,
    _eligible_verification_execution,
)

from app.analysis.context import begin_analysis_read
from app.db.models import TenderRecord
from app.db.repositories import (
    ReviewDecisionRepository,
    VerificationExecutionRepository,
)
from app.verification.policy import HumanDecisionKind, HumanReviewDecision

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def _decision(execution):
    return HumanReviewDecision(
        decision=HumanDecisionKind.DEFER,
        rationale="Hold for a later review.",
        decided_at=datetime.now(UTC),
        policy=execution.policy,
        verification=execution.verification,
    )


def test_read_snapshot_visibility_and_read_only_are_database_enforced(migrated_schema):
    engine, _ = migrated_schema
    tender_id, _, _, _, original_execution = _create_verification_case(engine)
    execution = _eligible_verification_execution(original_execution, tender_id)
    with Session(engine) as session, session.begin():
        VerificationExecutionRepository(session).add(execution)

    # A writer that commits before the reader's first SELECT belongs to its snapshot.
    with Session(engine) as session:
        begin_analysis_read(session)
        with Session(engine) as writer, writer.begin():
            before_id = ReviewDecisionRepository(writer).append(
                tender_id, execution.id, _decision(execution)
            )
        assert tuple(
            item.id for item in ReviewDecisionRepository(session).history(tender_id, execution.id)
        ) == (before_id,)
        session.rollback()

    # A commit after the first SELECT remains invisible until a fresh transaction.
    with Session(engine) as reader:
        begin_analysis_read(reader)
        assert (
            reader.scalar(select(TenderRecord.id).where(TenderRecord.id == tender_id)) == tender_id
        )
        snapshot_history = tuple(ReviewDecisionRepository(reader).history(tender_id, execution.id))
        assert tuple(item.id for item in snapshot_history) == (before_id,)
        committed = Event()

        def append_review_decision():
            with Session(engine) as writer, writer.begin():
                decision_id = ReviewDecisionRepository(writer).append(
                    tender_id, execution.id, _decision(execution)
                )
            committed.set()
            return decision_id

        with ThreadPoolExecutor(max_workers=1) as executor:
            after_future = executor.submit(append_review_decision)
            assert committed.wait(timeout=10)
            after_id = after_future.result(timeout=10)
        assert tuple(ReviewDecisionRepository(reader).history(tender_id, execution.id)) == (
            snapshot_history
        )
        with pytest.raises(DBAPIError):
            reader.execute(
                text("UPDATE tenders SET title = 'analysis wrote' WHERE id = :tender_id"),
                {"tender_id": tender_id},
            )
        reader.rollback()

    with Session(engine) as fresh:
        assert tuple(
            item.id for item in ReviewDecisionRepository(fresh).history(tender_id, execution.id)
        ) == (before_id, after_id)
