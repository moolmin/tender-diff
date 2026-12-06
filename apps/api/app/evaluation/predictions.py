"""Canonical, method-neutral predictions used by reliability scoring."""

from decimal import Decimal
from typing import Literal

from app.evaluation.datasets import FrozenModel


class PredictedEvidence(FrozenModel):
    document_id: str
    page_number: int | None = None
    quote: str | None = None


class PredictedItem(FrozenModel):
    collection: Literal["requirement", "fact"] | None = None
    name: str
    category: str | None = None
    value: str | None = None
    status: Literal["stated", "uncertain"]
    evidence: tuple[PredictedEvidence, ...] = ()


class PredictedOperation(FrozenModel):
    document_id: str
    intent: Literal["add", "update", "remove"]
    name: str
    value: str | None = None
    evidence: tuple[PredictedEvidence, ...] = ()


class PredictedFlag(FrozenModel):
    document_id: str
    kind: Literal["conflict", "ambiguity", "unsupported", "uncertain", "unresolved_target", "other"]
    names: tuple[str, ...] = ()
    description: str = ""
    origin: str


class CandidateDiagnostic(FrozenModel):
    document_id: str
    collection: Literal["requirement", "fact"]
    name: str
    target_name: str | None = None
    value: str | None = None
    intent: Literal["add", "update", "remove", "clarify", "unresolved"] | None = None
    routing: str
    resolution: str | None = None
    verification: dict | None = None
    decision: Literal["accepted", "deferred", "rejected", "none"]


class MethodCasePrediction(FrozenModel):
    case_id: str
    method: Literal["llm_only_baseline", "tenderdiff"]
    condition: str
    execution: Literal["completed", "partial", "failed"]
    failure_category: str | None = None
    failure_stage: str | None = None
    states: tuple[tuple[PredictedItem, ...] | None, ...]
    operations: tuple[PredictedOperation, ...] = ()
    flags: tuple[PredictedFlag, ...] = ()
    candidates: tuple[CandidateDiagnostic, ...] = ()


def canonical_value(value: object) -> str | None:
    """Convert TenderDiff typed values to D6's stable textual representation."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return str(value.normalize()) if value else "0"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
