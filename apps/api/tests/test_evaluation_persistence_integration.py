from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import EvaluationRunRecord
from app.db.repositories import EvaluationRunRepository
from app.evaluation.__main__ import _rescore_artifact
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.extraction_mode import run_extraction_mode
from app.extraction.artifacts import canonical_artifact_bytes

pytestmark = pytest.mark.integration


def _artifact(run_id=None):
    now = datetime.now(UTC).isoformat()
    return {
        "run_id": str(run_id or uuid4()),
        "mode": "extraction",
        "created_at": now,
        "finished_at": now,
        "dataset": {
            "id": "fixture",
            "version": "1",
            "fingerprint": "a" * 64,
        },
        "protocol_version": "phase-9-protocol-v1",
        "scoring_version": "reliability-scoring-v1",
        "provider_kind": "scripted_fake",
        "records": [],
    }


def test_evaluation_run_repository_round_trip_and_caller_rollback(migrated_schema):
    engine, _ = migrated_schema
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    artifact = run_extraction_mode(
        dataset,
        dataset_path,
        strategies=("native_pdf",),
        case_ids=("deadline-shift",),
    )
    run_id = UUID(artifact["run_id"])
    with Session(engine) as session, session.begin():
        EvaluationRunRepository(session).add(artifact)
    with Session(engine) as session, session.begin():
        repository = EvaluationRunRepository(session)
        row = repository.get(run_id)
        assert row and row.status == "completed"
        assert repository.list(mode="extraction")[0]["id"] == run_id
        original_digest = row.artifact_sha256
        original_bytes = canonical_artifact_bytes(row.artifact)
        rescored = _rescore_artifact(row.artifact, dataset, dataset_path.parent)
        rescored["run_id"] = str(uuid4())
        EvaluationRunRepository(session).add(rescored, rescored_from_run_id=run_id)
        rescored_id = rescored["run_id"]
    with Session(engine) as session:
        source = EvaluationRunRepository(session).get(run_id)
        rescored_row = EvaluationRunRepository(session).get(UUID(rescored_id))
        assert source and canonical_artifact_bytes(source.artifact) == original_bytes
        assert source.artifact_sha256 == original_digest
        assert rescored_row and rescored_row.rescored_from_run_id == run_id
    with pytest.raises(RuntimeError):
        with Session(engine) as session, session.begin():
            EvaluationRunRepository(session).add(_artifact())
            raise RuntimeError("rollback")
    with Session(engine) as session:
        assert session.scalar(select(EvaluationRunRecord).where(EvaluationRunRecord.id == run_id))
        assert EvaluationRunRepository(session).get(run_id).artifact_sha256 == original_digest
