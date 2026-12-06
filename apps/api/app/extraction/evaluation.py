"""Offline, deterministic scoring for annotated extraction fixtures."""

import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Literal

import pdfplumber
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.extraction.models import ExtractionOutput

DATASET_SCHEMA_VERSION = "1"
EVALUATOR_REVISION = "evaluation-v3"
_OUTPUT = TypeAdapter(ExtractionOutput)

_IDENTITY_ALIASES = {
    ("tender_metadata", "tender"): "tender title",
    ("tender_metadata", "tender name"): "tender title",
    ("tender_metadata", "procurement title"): "tender title",
    ("eligibility", "active contractor license"): "contractor license",
}


def _normalize_text(value: str, *, whitespace_only: bool = False) -> str:
    value = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not whitespace_only:
        value = value.strip(" \t\n\r.,;:")
    return value


def _identity(value: dict) -> tuple:
    category = value.get("category")
    name = value.get("name", value.get("target_description")) or ""
    name = _normalize_text(name)
    return (category, _IDENTITY_ALIASES.get((category, name), name), value.get("intent"))


def _semantic(value: dict) -> dict:
    result = {
        key: _normalize_text(child) if isinstance(child, str) else child
        for key, child in value.items()
        if key != "evidence"
    }
    identity = _identity(value)
    if "name" in result:
        result["name"] = identity[1]
    if "target_description" in result:
        result["target_description"] = identity[1]
    return result


def _evidence_annotations(value: object) -> list[dict]:
    if isinstance(value, dict):
        own = [value] if "page_number" in value and ("quote" in value or len(value) == 1) else []
        return own + [item for child in value.values() for item in _evidence_annotations(child)]
    if isinstance(value, list):
        return [item for child in value for item in _evidence_annotations(child)]
    return []


def evidence_quote_occurs(path: Path, page_number: int, quote: str) -> bool:
    """Check a quote against extracted PDF text and table cells on one page."""
    with pdfplumber.open(path) as pdf:
        if not 1 <= page_number <= len(pdf.pages):
            return False
        page = pdf.pages[page_number - 1]
        searchable = " ".join(
            [page.extract_text() or ""]
            + [
                " ".join(cell or "" for cell in row)
                for table in page.extract_tables()
                for row in table
            ]
        )
    return " ".join(quote.split()) in " ".join(searchable.split())


class EvaluationError(ValueError):
    pass


class EvidenceAnnotation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    quote: str | None = Field(default=None, min_length=1)
    page_number: int = Field(ge=1)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    case_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]+$")
    dataset_schema_version: Literal["1"]
    source_document: str = Field(min_length=1)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_page_count: int | None = Field(default=None, ge=1)
    document_type: Literal["original", "amendment"]
    scenario: str = Field(min_length=1)
    expected: dict
    evidence: tuple[EvidenceAnnotation, ...] = ()
    annotation_notes: str | None = None
    cohort: Literal["synthetic", "real_world"] = "synthetic"
    annotation_reviewed: bool = False
    annotation_coverage: Literal["full", "partial"] = "full"


class EvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset_id: str = Field(min_length=1)
    dataset_schema_version: Literal["1"]
    cases: tuple[EvaluationCase, ...]


def load_dataset(path: Path) -> EvaluationDataset:
    try:
        raw = json.loads(path.read_text())
        dataset = EvaluationDataset.model_validate(raw)
        ids = [case.case_id for case in dataset.cases]
        if len(ids) != len(set(ids)):
            raise EvaluationError("Duplicate case identifier")
        for case in dataset.cases:
            source = (path.parent / case.source_document).resolve()
            if path.parent.resolve() not in source.parents or not source.is_file():
                raise EvaluationError(f"Invalid source reference: {case.case_id}")
            content = source.read_bytes()
            if hashlib.sha256(content).hexdigest() != case.source_sha256:
                raise EvaluationError(f"Source hash mismatch: {case.case_id}")
            if content.startswith(b"%PDF-"):
                try:
                    with pdfplumber.open(source) as pdf:
                        if case.source_page_count != len(pdf.pages):
                            raise EvaluationError(f"PDF page count mismatch: {case.case_id}")
                        annotations = [
                            *case.evidence,
                            *(
                                EvidenceAnnotation.model_validate(item)
                                for item in _evidence_annotations(case.expected)
                            ),
                        ]
                        if any(item.page_number > len(pdf.pages) for item in annotations):
                            raise EvaluationError(f"Evidence page outside source: {case.case_id}")
                        for item in annotations:
                            if item.quote and not evidence_quote_occurs(
                                source, item.page_number, item.quote
                            ):
                                raise EvaluationError(
                                    f"Evidence quote absent from source: {case.case_id}"
                                )
                except EvaluationError:
                    raise
                except Exception as exc:
                    raise EvaluationError(f"Invalid PDF source: {case.case_id}") from exc
            else:
                try:
                    source_text = content.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise EvaluationError(f"Unsupported source format: {case.case_id}") from exc
                if any(item.quote and item.quote not in source_text for item in case.evidence):
                    raise EvaluationError(f"Evidence quote absent from source: {case.case_id}")
            output = _OUTPUT.validate_json(json.dumps(case.expected))
            if output.document_kind != case.document_type:
                raise EvaluationError(f"Expected output kind mismatch: {case.case_id}")
        return dataset
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise EvaluationError("Invalid evaluation dataset") from exc


def _facts(output: ExtractionOutput) -> list[dict]:
    if output.document_kind == "original":
        return [x.model_dump(mode="json") for x in (*output.metadata, *output.requirements)]
    return [x.model_dump(mode="json") for x in (*output.proposals, *output.instructions)]


def evaluate_case(
    case: EvaluationCase,
    prediction: dict | None,
    *,
    outcome: str = "succeeded",
    metadata: dict | None = None,
) -> dict:
    """Score top-level candidate facts; evidence is scored independently from meaning."""
    expected = _facts(_OUTPUT.validate_json(json.dumps(case.expected)))
    if outcome != "succeeded" or prediction is None:
        predicted = []
        state = "failed" if outcome == "failed" else "incomplete"
    else:
        actual = _OUTPUT.validate_json(json.dumps(prediction))
        if actual.document_kind != case.document_type:
            raise EvaluationError("Prediction output kind mismatch")
        predicted = _facts(actual)
        state = "succeeded"

    remaining = list(range(len(predicted)))
    matched = []
    incorrect = []
    missing = []
    for gold in expected:
        candidates = [i for i in remaining if _identity(predicted[i]) == _identity(gold)]
        if not candidates:
            missing.append(gold)
            continue
        exact = [i for i in candidates if _semantic(predicted[i]) == _semantic(gold)]
        index = exact[0] if exact else candidates[0]
        remaining.remove(index)
        (matched if _semantic(predicted[index]) == _semantic(gold) else incorrect).append(
            (gold, predicted[index])
        )
    unsupported = [predicted[i] for i in remaining]
    review = [
        {"reason": "identity_matched_semantics_differ", "expected": gold, "predicted": actual}
        for gold, actual in incorrect
    ] + [
        {"reason": "unmatched_same_category", "expected": gold, "predicted": actual}
        for gold in missing
        for actual in unsupported
        if gold.get("category") == actual.get("category")
    ]
    tp = len(matched)
    precision = tp / len(predicted) if predicted else (1.0 if not expected else 0.0)
    recall = tp / len(expected) if expected else (1.0 if not predicted else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    exp_ev = [e.model_dump() for e in case.evidence]
    pred_ev = [e for fact in predicted for e in fact.get("evidence", [])]
    quote_total = sum(bool(e.get("quote")) for e in pred_ev)
    page_total = sum(e.get("page_number") is not None for e in pred_ev)
    source_quotes = {e["quote"] for e in exp_ev if e.get("quote")}
    normalized_source_quotes = {
        _normalize_text(e["quote"], whitespace_only=True) for e in exp_ev if e.get("quote")
    }

    def uncertain(item: dict) -> bool:
        return item.get("status") in {
            "ambiguous",
            "conflicting",
            "insufficient_context",
        } or item.get("intent") in {"clarify", "unresolved"}

    return {
        "case_id": case.case_id,
        "outcome": state,
        "counts": {
            "expected": len(expected),
            "predicted": len(predicted),
            "matched": tp,
            "missing": len(missing),
            "incorrect": len(incorrect),
            "unsupported": len(unsupported),
            "duplicate": sum(
                v - 1
                for v in Counter(map(lambda x: json.dumps(_identity(x)), predicted)).values()
                if v > 1
            ),
        },
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "missing_items": missing,
        "incorrect_items": incorrect,
        "unsupported_items": unsupported,
        "human_review_required": review,
        "evidence": {
            "quote_correct": sum(e.get("quote") in source_quotes for e in pred_ev),
            "quote_denominator": quote_total,
            "quote_normalized_correct": sum(
                bool(e.get("quote"))
                and _normalize_text(e["quote"], whitespace_only=True) in normalized_source_quotes
                for e in pred_ev
            ),
            "quote_normalized_denominator": quote_total,
            "page_correct": sum(
                any(e.get("page_number") == x["page_number"] for x in exp_ev) for e in pred_ev
            ),
            "page_denominator": page_total,
        },
        "uncertainty": {
            "expected_denominator": sum(uncertain(item) for item in expected),
            "predicted_denominator": sum(uncertain(item) for item in predicted),
            "correct": sum(
                uncertain(gold) and uncertain(actual) and _semantic(gold) == _semantic(actual)
                for gold, actual in matched
            ),
        },
        "metadata": metadata,
    }


def evaluate_dataset(
    dataset: EvaluationDataset,
    predictions: dict[str, dict],
    *,
    outcomes: dict[str, str] | None = None,
    metadata: dict[str, dict] | None = None,
) -> dict:
    results = [
        evaluate_case(
            c,
            predictions.get(c.case_id),
            outcome=(outcomes or {}).get(
                c.case_id, "succeeded" if c.case_id in predictions else "incomplete"
            ),
            metadata=(metadata or {}).get(c.case_id),
        )
        for c in dataset.cases
    ]
    successful = [r for r in results if r["outcome"] == "succeeded"]
    count = sum(r["counts"]["expected"] for r in successful)
    predicted = sum(r["counts"]["predicted"] for r in successful)
    matched = sum(r["counts"]["matched"] for r in successful)
    precision = matched / predicted if predicted else (1.0 if count == 0 else 0.0)
    recall = matched / count if count else (1.0 if predicted == 0 else 0.0)
    return {
        "schema_version": "1",
        "evaluator_revision": EVALUATOR_REVISION,
        "dataset_id": dataset.dataset_id,
        "cases": results,
        "aggregate": {
            "case_count": len(results),
            "scored_case_count": len(successful),
            "failed_case_count": sum(r["outcome"] == "failed" for r in results),
            "incomplete_case_count": sum(r["outcome"] == "incomplete" for r in results),
            "expected": count,
            "predicted": predicted,
            "matched": matched,
            "precision": precision,
            "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        },
    }


def serialize_result(result: dict) -> str:
    return json.dumps(
        result, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate offline procurement extraction predictions"
    )
    parser.add_argument("dataset", type=Path)
    parser.add_argument(
        "predictions", type=Path, help="JSON object mapping case ids to extraction outputs"
    )
    args = parser.parse_args()
    print(
        serialize_result(
            evaluate_dataset(load_dataset(args.dataset), json.loads(args.predictions.read_text()))
        )
    )


if __name__ == "__main__":
    main()
