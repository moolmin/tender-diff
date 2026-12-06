"""Trusted-local, read-only inspection of persisted evaluation runs."""

import hashlib
import json
import logging
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from app.api.config import DocumentAPISettings
from app.api.router import APIError
from app.api.schemas import ErrorResponse
from app.db.repositories import (
    EvaluationRunRepository,
    PersistedDataIntegrityError,
)
from app.db.session import get_session_factory
from app.evaluation.__main__ import _EXTRACTION_OUTPUT, _export_artifact
from app.evaluation.datasets import (
    DatasetError,
    dataset_fingerprint,
    extraction_record_documents,
    load_sequence_dataset,
)
from app.evaluation.predictions import MethodCasePrediction
from app.evaluation.redaction import redact_expected_outputs, redact_unpermitted_quotes
from app.evaluation.scoring import (
    SCORING_VERSION,
    extraction_item_outcomes,
    issue_outcomes,
    state_item_outcomes,
)
from app.extraction.artifacts import canonical_artifact_bytes

logger = logging.getLogger(__name__)


class DatasetSummary(BaseModel):
    id: str
    version: str
    schema_version: str
    fingerprint: str
    cases_by_cohort: dict[str, int]
    cases_by_split: dict[str, int]
    annotation_status_counts: dict[str, int]
    has_held_out_cases: bool


class InvalidDataset(BaseModel):
    path_relative_to_root: str
    error_code: str


class DatasetListResponse(BaseModel):
    datasets: list[DatasetSummary]
    invalid: list[InvalidDataset]


class RunSummary(BaseModel):
    id: UUID
    mode: str
    dataset_id: str
    dataset_version: str
    dataset_fingerprint: str
    status: Literal["completed", "partial", "failed"]
    provider_kind: str
    protocol_version: str
    scoring_version: str
    created_at: Any
    finished_at: Any
    artifact_sha256: str
    rescored_from_run_id: UUID | None


class RunListResponse(BaseModel):
    runs: list[RunSummary]


class MetricResponse(BaseModel):
    numerator: int | float | None
    denominator: int | float | None
    value: int | float | None


class RunMethodSummary(BaseModel):
    method: str
    condition: str | None
    execution: Literal["completed", "partial", "failed", "unavailable", "unknown"]
    failure_category: str | None
    failure_stage: str | None
    metrics: dict[str, MetricResponse | Literal["not_applicable"] | None]
    cost: dict[str, Any] | None


class RunCaseSummary(BaseModel):
    case_id: str
    cohort: str | None
    split: str | None
    methods: list[RunMethodSummary]


class RunExecutionResponse(BaseModel):
    executed_via: Literal["cli"]
    command: str | list[str]


class RunDetail(BaseModel):
    id: UUID
    mode: Literal["extraction", "end_to_end"]
    dataset: dict[str, str]
    provider_kind: str
    protocol_version: str
    scoring_version: str
    git: dict[str, Any]
    conditions: Any
    pricing_basis: dict[str, Any] | None
    extraction_reuse: Any
    execution: RunExecutionResponse | None
    aggregates: dict[str, Any]
    cases: list[RunCaseSummary]
    limitations: list[Any]
    rescored_from_run_id: UUID | None
    status: Literal["completed", "partial", "failed"]
    created_at: datetime
    finished_at: datetime
    redaction: dict[str, Any]
    artifact_sha256: str
    configuration: dict[str, Any]


class RunDetailResponse(BaseModel):
    run: RunDetail


class ItemOutcome(BaseModel):
    index: int
    name: str | None = None
    status: str | None = None
    outcome: Literal["correct", "incorrect", "extra", "duplicate", "not_scored"]
    expected_key: str | None = None
    value_match: Literal["exact", "alias", "normalized"] | None = None


class DocumentOutcomes(BaseModel):
    document_id: str
    produced: bool
    items: list[ItemOutcome]
    missing_keys: list[str]


class IssueOutcome(BaseModel):
    index: int
    document_id: str
    outcome: Literal["detected", "not_detected", "silently_resolved"]
    silent: bool
    flag_index: int | None


class ExtractionOutcomeItem(BaseModel):
    collection: str
    index: int
    outcome: Literal["correct", "incorrect", "missing", "extra", "duplicate"]
    expected: "ExtractionExpectedRef | None" = None


class ExtractionExpectedRef(BaseModel):
    collection: str
    index: int


class OutcomesResponse(BaseModel):
    status: Literal["available", "unavailable"]
    reason: (
        Literal[
            "dataset_unavailable",
            "fingerprint_mismatch",
            "scoring_version_mismatch",
            "prediction_unavailable",
            "prediction_unparseable",
            "score_mismatch",
        ]
        | None
    ) = None
    documents: list[DocumentOutcomes] | None = None
    issues: list[IssueOutcome] | None = None
    expected_items: list[ExtractionOutcomeItem] | None = None
    predicted_items: list[ExtractionOutcomeItem] | None = None


class CaseRecordResponse(BaseModel):
    case_id: str
    method: str | None = None
    condition: str | None = None
    strategy: str | None = None
    source_document: str | None = None
    source_sha256: str | None = None
    prediction: dict[str, Any] | None = None
    execution: dict[str, Any] | None = None
    outcome: str | None = None
    failure_category: str | None = None
    failure_stage: str | None = None
    decision_provenance: Any = None
    score: dict[str, Any] | None = None
    phase9_score: dict[str, Any] | None = None
    outcomes: OutcomesResponse
    redaction: dict[str, Any] | None = None
    latency: Any = None
    parsing_duration_seconds: float | None = None
    duration_seconds: float | None = None
    provider_duration_seconds: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    provider_calls: int | None = None
    estimated_cost: dict[str, Any] | None = None
    operational: dict[str, Any] = {}


class CaseDetailResponse(BaseModel):
    case_id: str
    records: list[CaseRecordResponse]
    expected: dict[str, Any]


def _dataset_summaries(root: Path) -> DatasetListResponse:
    datasets, invalid = [], []
    resolved_root = root.resolve()
    if not resolved_root.exists():
        return DatasetListResponse(datasets=[], invalid=[])
    for manifest in sorted(resolved_root.rglob("dataset.json")):
        try:
            resolved = manifest.resolve(strict=True)
            if not resolved.is_relative_to(resolved_root):
                raise DatasetError("manifest_outside_root")
            raw = json.loads(resolved.read_text())
            if not isinstance(raw, dict):
                raise ValueError("invalid_manifest")
            schema_key = next(
                (key for key in ("dataset_schema_version", "schema_version") if key in raw),
                None,
            )
            if schema_key is not None and raw[schema_key] != "2":
                raise _UnsupportedSchemaVersion
            dataset = load_sequence_dataset(resolved)
            datasets.append(
                DatasetSummary(
                    id=dataset.dataset_id,
                    version=dataset.dataset_version,
                    schema_version=dataset.dataset_schema_version,
                    fingerprint=dataset_fingerprint(dataset),
                    cases_by_cohort=dict(Counter(case.cohort for case in dataset.cases)),
                    cases_by_split=dict(Counter(case.split for case in dataset.cases)),
                    annotation_status_counts=dict(
                        Counter(case.annotation.status for case in dataset.cases)
                    ),
                    has_held_out_cases=any(case.split == "held_out" for case in dataset.cases),
                )
            )
        except Exception as exc:
            code = (
                "unsupported_schema_version"
                if isinstance(exc, _UnsupportedSchemaVersion)
                else "invalid_manifest"
                if isinstance(exc, (DatasetError, ValueError, json.JSONDecodeError))
                else "manifest_unavailable"
            )
            invalid.append(
                InvalidDataset(
                    path_relative_to_root=manifest.relative_to(resolved_root).as_posix(),
                    error_code=code,
                )
            )
    return DatasetListResponse(datasets=datasets, invalid=invalid)


class _UnsupportedSchemaVersion(Exception):
    pass


def _find_dataset(root: Path, dataset_id: str, version: str, fingerprint: str):
    same_version = False
    for manifest in sorted(root.resolve().rglob("dataset.json")) if root.exists() else ():
        try:
            if not manifest.resolve(strict=True).is_relative_to(root.resolve()):
                continue
            dataset = load_sequence_dataset(manifest)
            if dataset.dataset_id == dataset_id and dataset.dataset_version == version:
                same_version = True
            if dataset_fingerprint(dataset) == fingerprint:
                return dataset, same_version
        except Exception:
            continue
    return None, same_version


def _metric(value):
    if value is None:
        return None
    if isinstance(value, dict) and {"numerator", "denominator", "value"} <= value.keys():
        return value
    if value == "not_applicable":
        return value
    return {"numerator": None, "denominator": None, "value": value}


def _execution_status(record: dict[str, Any]) -> str:
    execution = record.get("execution")
    status = execution.get("status") if isinstance(execution, dict) else None
    status = status or record.get("outcome")
    return {
        "succeeded": "completed",
        "completed": "completed",
        "partial": "partial",
        "failed": "failed",
        "unavailable": "unavailable",
    }.get(status, "unknown")


def _record_case_id(artifact: dict[str, Any], record: dict[str, Any]) -> str:
    record_id = record.get("case_id", "")
    for selected in artifact.get("selected_cases", []):
        case_id = selected.get("case_id")
        documents = selected.get("documents", [])
        if case_id and any(record_id == f"{case_id}--{document}" for document in documents):
            return case_id
    return record_id


def _case_outcomes(run, record, case, same_version, dataset):
    def unavailable(reason):
        return {"status": "unavailable", "reason": reason}

    if case is None:
        return unavailable("fingerprint_mismatch" if same_version else "dataset_unavailable")
    if run.scoring_version != SCORING_VERSION:
        return unavailable("scoring_version_mismatch")
    prediction = record.get("prediction")
    execution = record.get("execution")
    execution_status = execution.get("status") if isinstance(execution, dict) else None
    if (
        prediction is None
        or record.get("outcome") in {"failed", "unavailable"}
        or execution_status in {"failed", "unavailable"}
        or (run.mode == "end_to_end" and record.get("score") is None)
        or (run.mode == "extraction" and record.get("outcome") != "succeeded")
    ):
        return unavailable("prediction_unavailable")
    try:
        if run.mode == "end_to_end":
            prediction = MethodCasePrediction.model_validate(prediction)
        else:
            prediction = _EXTRACTION_OUTPUT.validate_json(json.dumps(prediction))
    except Exception:
        return unavailable("prediction_unparseable")
    if run.mode == "end_to_end":
        docs = []
        for index, document in enumerate(case.documents):
            items = prediction.states[index] if index < len(prediction.states) else None
            result = state_item_outcomes(items, case.expected_states[index])
            docs.append({"document_id": document.document_id, **result})
        issues = issue_outcomes(case, prediction)
        stored = record.get("score") or {}
        snapshots = stored.get("snapshots", [])
        counts_ok = len(snapshots) == len(docs)
        for snapshot, doc in zip(snapshots, docs, strict=False):
            counts = Counter(row["outcome"] for row in doc["items"])
            counts_ok &= all(
                snapshot.get(key)
                == (len(doc["missing_keys"]) if key == "missing" else counts.get(outcome, 0))
                for key, outcome in (
                    ("normalized_correct", "correct"),
                    ("wrong", "incorrect"),
                    ("extra", "extra"),
                    ("duplicate", "duplicate"),
                    ("missing", "missing"),
                )
            )
        issue_score = stored.get("issues", {}).get("recall", {})
        counts_ok &= issue_score.get("numerator") == sum(x["outcome"] == "detected" for x in issues)
        if not counts_ok:
            logger.error("Evaluation outcome score mismatch for case %s", record.get("case_id"))
            return unavailable("score_mismatch")
        return {"status": "available", "documents": docs, "issues": issues}
    record_document = extraction_record_documents(dataset).get(
        (record.get("case_id"), record.get("source_document"))
    )
    if record_document is None:
        return unavailable("prediction_unavailable")
    extraction_case, document = record_document
    if extraction_case.case_id != case.case_id or document.expected_extraction is None:
        return unavailable("prediction_unavailable")
    output = extraction_item_outcomes(document, case, prediction)
    stored = record.get("phase9_score") or {}
    correct = sum(item["outcome"] == "correct" for item in output["predicted"])
    matched = sum(item["outcome"] in {"correct", "incorrect"} for item in output["predicted"])
    if (
        stored.get("precision", {}).get("numerator") != correct
        or stored.get("identity_precision", {}).get("numerator") != matched
    ):
        logger.error(
            "Evaluation extraction outcome score mismatch for case %s", record.get("case_id")
        )
        return unavailable("score_mismatch")
    return {
        "status": "available",
        "expected_items": output["expected"],
        "predicted_items": output["predicted"],
    }


def _headline_metrics(score: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(score, dict):
        return {}
    result = {}
    groups = {
        "operations": ("precision", "recall"),
        "acceptance": ("precision", "far", "coverage", "pooled_precision"),
        "candidate_diagnostics": (
            "review_burden",
            "unnecessary_deferral",
            "false_positive_acceptance",
        ),
    }
    for group, names in groups.items():
        values = score.get(group)
        if values == "not_applicable":
            result.update({f"{group}.{name}": "not_applicable" for name in names})
        elif isinstance(values, dict):
            result.update(
                {f"{group}.{name}": _metric(values[name]) for name in names if name in values}
            )
    for name in ("precision", "recall", "f1"):
        if name in score:
            result[name] = _metric(score[name])
    return result


def _case_execution(value: Any, record: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return {"status": _execution_status(record)} if value is not None else None
    allowed = {
        "status",
        "failure_category",
        "failure_stage",
        "failure",
        "reason",
        "decision_provenance",
        "decision_histories",
        "decisions",
        "tokens",
        "provider_duration_seconds",
        "total_duration_seconds",
        "input_preparation_seconds",
        "provider_calls",
        "latency",
        "extraction_reused",
    }
    result = {key: item for key, item in value.items() if key in allowed}
    result.setdefault("status", _execution_status(record))
    return result


def _operational(record: dict[str, Any]) -> dict[str, Any]:
    keys = {
        "provider_duration_seconds",
        "total_duration_seconds",
        "input_preparation_seconds",
        "latency",
        "tokens",
        "provider_calls",
        "estimated_cost",
    }
    execution = record.get("execution")
    values = execution if isinstance(execution, dict) else {}
    return {key: values[key] for key in keys if key in values}


def _cli_command(command: Any):
    pattern = r"(--sandbox-url(?:=|\s+))\S+"
    if isinstance(command, str):
        return re.sub(pattern, r"\1[redacted]", command)
    if isinstance(command, list) and all(isinstance(part, str) for part in command):
        result, redact_next = [], False
        for part in command:
            if redact_next:
                result.append("[redacted]")
                redact_next = False
            elif part == "--sandbox-url":
                result.append(part)
                redact_next = True
            elif part.startswith("--sandbox-url="):
                result.append("--sandbox-url=[redacted]")
            else:
                result.append(part)
        return result
    return None


def create_evaluation_router(settings: DocumentAPISettings, *, session_factory=None) -> APIRouter:
    router = APIRouter(prefix="/api/evaluations", tags=["evaluations"])

    def factory():
        return session_factory if session_factory is not None else get_session_factory()

    def get_run(run_id: UUID):
        try:
            with factory()() as session:
                row = EvaluationRunRepository(session).get(run_id)
        except PersistedDataIntegrityError as exc:
            logger.exception("Stored evaluation artifact failed integrity validation")
            raise APIError(
                500, "artifact_integrity_error", "Evaluation artifact is unavailable"
            ) from exc
        except SQLAlchemyError as exc:
            raise APIError(
                503, "persistence_unavailable", "Evaluation data is unavailable"
            ) from exc
        if row is None:
            raise APIError(404, "evaluation_run_not_found", "Evaluation run does not exist")
        return row

    @router.get("/datasets", response_model=DatasetListResponse)
    def list_datasets() -> DatasetListResponse:
        return _dataset_summaries(settings.evaluation_datasets_root)

    @router.get(
        "/runs",
        response_model=RunListResponse,
        responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    )
    def list_runs(
        mode: Literal["extraction", "end_to_end"] | None = None,
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> RunListResponse:
        try:
            with factory()() as session:
                rows = EvaluationRunRepository(session).list(mode, limit=limit, offset=offset)
        except SQLAlchemyError as exc:
            raise APIError(
                503, "persistence_unavailable", "Evaluation data is unavailable"
            ) from exc
        return RunListResponse(runs=[RunSummary.model_validate(row) for row in rows])

    @router.get(
        "/runs/{run_id}",
        response_model=RunDetailResponse,
        responses={
            404: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def run_detail(run_id: UUID) -> RunDetailResponse:
        row = get_run(run_id)
        artifact = redact_unpermitted_quotes(row.artifact)
        grouped = {}
        for record in artifact.get("records", []):
            case_id = _record_case_id(artifact, record)
            key = (
                case_id,
                record.get("method") or record.get("strategy") or "unknown",
                record.get("condition"),
            )
            score = record.get("score") or record.get("phase9_score")
            grouped.setdefault(
                case_id, {"case_id": case_id, "cohort": None, "split": None, "methods": []}
            )["methods"].append(
                {
                    "method": key[1],
                    "condition": key[2],
                    "execution": _execution_status(record),
                    "failure_category": record.get("failure_category"),
                    "failure_stage": record.get("failure_stage"),
                    "metrics": _headline_metrics(score),
                    "cost": record.get("cost", record.get("estimated_cost")),
                }
            )
        provenance = {item.get("case_id"): item for item in artifact.get("dataset_provenance", [])}
        for case_id, summary in grouped.items():
            source = provenance.get(case_id, {})
            summary["cohort"] = source.get("cohort")
            summary["split"] = source.get("split")
        config = artifact.get("configuration", {})
        run = {
            "id": row.id,
            "mode": row.mode,
            "dataset": {
                "id": row.dataset_id,
                "version": row.dataset_version,
                "fingerprint": row.dataset_fingerprint,
            },
            "provider_kind": row.provider_kind,
            "protocol_version": row.protocol_version,
            "scoring_version": row.scoring_version,
            "git": {"revision": row.git_revision, "dirty": row.git_dirty},
            "conditions": artifact.get("conditions", artifact.get("strategies", [])),
            "pricing_basis": artifact.get("pricing_basis"),
            "extraction_reuse": artifact.get("extraction_reuse"),
            "execution": {
                "executed_via": "cli",
                "command": _cli_command(artifact["command"]),
            }
            if artifact.get("command")
            else None,
            "aggregates": artifact.get("aggregates", {}),
            "cases": list(grouped.values()),
            "limitations": artifact.get("limitations", []),
            "rescored_from_run_id": row.rescored_from_run_id,
            "status": row.status,
            "created_at": row.created_at,
            "finished_at": row.finished_at,
            "redaction": artifact.get(
                "redaction", {"redacted_record_count": 0, "rescore_supported": True}
            ),
            "artifact_sha256": row.artifact_sha256,
            "configuration": {
                key: config[key]
                for key in (
                    "methods",
                    "conditions",
                    "strategies",
                    "models",
                    "prompt_fingerprints",
                    "schema_fingerprints",
                    "pricing_basis",
                    "extraction_reuse",
                )
                if key in config
            },
        }
        return RunDetailResponse(run=run)

    @router.get(
        "/runs/{run_id}/cases/{case_id}",
        response_model=CaseDetailResponse,
        responses={
            404: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def case_detail(run_id: UUID, case_id: str) -> CaseDetailResponse:
        row = get_run(run_id)
        artifact = redact_unpermitted_quotes(row.artifact)
        records = [
            record
            for record in artifact.get("records", [])
            if _record_case_id(artifact, record) == case_id
        ]
        if not records:
            raise APIError(404, "evaluation_case_not_found", "Evaluation case does not exist")
        dataset, same_version = _find_dataset(
            settings.evaluation_datasets_root,
            row.dataset_id,
            row.dataset_version,
            row.dataset_fingerprint,
        )
        case = (
            next((item for item in dataset.cases if item.case_id == case_id), None)
            if dataset
            else None
        )
        if case is None:
            expected = {
                "status": "unavailable",
                "reason": "fingerprint_mismatch" if same_version else "dataset_unavailable",
            }
        elif row.mode == "end_to_end":
            expected = {
                "status": "available",
                "states": {
                    document.document_id: [
                        state.model_dump(mode="json") for state in case.expected_states[index]
                    ]
                    for index, document in enumerate(case.documents)
                },
                "operations": [o.model_dump(mode="json") for o in case.expected_operations],
                "issues": [i.model_dump(mode="json") for i in case.expected_issues],
            }
        else:
            expected = {
                "status": "available",
                "extractions": {d.document_id: d.expected_extraction for d in case.documents},
            }
        expected = redact_expected_outputs(expected, case)
        safe_records = []
        for record in records:
            result = _case_outcomes(row, record, case, same_version, dataset)
            safe_records.append(
                CaseRecordResponse.model_validate(
                    record
                    | {
                        "execution": _case_execution(record.get("execution"), record),
                        "operational": _operational(record),
                        "outcomes": result,
                    }
                )
            )
        return CaseDetailResponse(case_id=case_id, records=safe_records, expected=expected)

    @router.get(
        "/runs/{run_id}/export",
        responses={
            404: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    def export_run(run_id: UUID):
        row = get_run(run_id)
        exported = _export_artifact(row.artifact, row)
        content = canonical_artifact_bytes(exported) + b"\n"
        if (
            hashlib.sha256(canonical_artifact_bytes(row.artifact)).hexdigest()
            != row.artifact_sha256
        ):
            logger.error("Stored evaluation artifact digest mismatch for run %s", run_id)
            raise APIError(500, "artifact_integrity_error", "Evaluation artifact is unavailable")
        return Response(
            content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="evaluation-{run_id}.json"'},
        )

    return router
