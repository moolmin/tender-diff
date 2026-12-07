"""Mode A orchestration over sequence datasets using the legacy input harness."""

import json
from collections import defaultdict
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import TypeAdapter

from app.evaluation.cost import estimate_cost, validate_pricing
from app.evaluation.datasets import (
    SequenceCase,
    SequenceDataset,
    SequenceDocument,
    dataset_fingerprint,
)
from app.evaluation.scoring import SCORING_VERSION, score_extraction
from app.evaluation.scoring import aggregate as aggregate_scores
from app.extraction.evaluation import EvaluationCase, EvaluationDataset
from app.extraction.experiment import ExperimentError, repository_metadata, run_experiment
from app.extraction.instructions import CONTRACT_FINGERPRINT, PROMPT_VERSION, prompt_fingerprint
from app.extraction.models import ExtractionOutput
from app.extraction.provider import (
    ExtractionProvider,
    ExtractionProviderError,
    ExtractionRequest,
    FakeExtractionProvider,
    provider_schema_fingerprint,
)
from app.parsing.pdfplumber_adapter import parse_pdf

_OUTPUT = TypeAdapter(ExtractionOutput)
PROTOCOL_VERSION = "phase-9-protocol-v1"


def project_document(case: SequenceCase, document: SequenceDocument) -> EvaluationCase:
    expected = document.expected_extraction or (
        {"document_kind": "original", "metadata": [], "requirements": []}
        if document.kind == "original"
        else {"document_kind": "amendment", "instructions": [], "proposals": []}
    )
    return EvaluationCase(
        case_id=f"{case.case_id}--{document.document_id}",
        dataset_schema_version="1",
        source_document=document.source_path,
        source_sha256=document.sha256,
        source_page_count=document.page_count,
        document_type=document.kind,
        scenario=", ".join(case.scenario_tags) or case.case_id,
        expected=expected,
        annotation_notes=case.annotation.notes,
        cohort="real_world" if case.cohort == "real_world" else "synthetic",
        annotation_reviewed=case.annotation.status == "human_reviewed",
        annotation_coverage=case.annotation.coverage,
    )


class _ScriptedProvider:
    """Consume predictions in the same deterministic order as run_experiment."""

    def __init__(self, outputs: list[dict | None]):
        self.outputs = iter(outputs)

    def extract(self, request: ExtractionRequest):
        output = next(self.outputs, None)
        if output is None:
            raise ExtractionProviderError("scripted_prediction_missing")
        try:
            parsed = _OUTPUT.validate_python(output, strict=False)
        except Exception as exc:
            raise ExtractionProviderError("scripted_prediction_invalid") from exc
        return FakeExtractionProvider(parsed).extract(request)


def _add_f1_views(group: dict, records: list[dict], fallback_scores: dict[str, dict]) -> None:
    for view in ("scored", "all_cases"):
        grouped = group[view]
        metrics = grouped["metrics"]
        for name, precision_name, recall_name in (
            ("f1", "precision", "recall"),
            ("identity_f1", "identity_precision", "identity_recall"),
        ):
            precision = metrics.get(precision_name, {}).get("micro")
            recall = metrics.get(recall_name, {}).get("micro")
            p = precision["value"] if precision else None
            r = recall["value"] if recall else None
            micro_value = 2 * p * r / (p + r) if p is not None and r is not None and p + r else None
            if p == 0 and r == 0:
                micro_value = 0.0
            included = [
                row for row in records if view == "all_cases" or row["outcome"] == "succeeded"
            ]
            per_case = [
                (row.get("phase9_score") or fallback_scores.get(row["case_id"], {})).get(name)
                for row in included
                if (row.get("phase9_score") or fallback_scores.get(row["case_id"], {})).get(name)
                is not None
            ]
            metrics[name] = {
                "micro": {"value": micro_value, "precision": precision, "recall": recall},
                "macro": {
                    "value": sum(per_case) / len(per_case) if per_case else None,
                    "contributing_case_count": len(per_case),
                },
            }


def _aggregate_group(
    records: list[dict], cases: list[SequenceCase], fallback_scores: dict[str, dict]
) -> dict:
    aggregate_cases = [
        case.model_copy(update={"case_id": record["case_id"]})
        for case, record in zip(cases, records, strict=True)
    ]
    scores = [
        {
            "case_id": record["case_id"],
            "method": record["strategy"],
            "condition": "extraction_strategy",
            "execution": "completed" if record["outcome"] == "succeeded" else "failed",
            **(record["phase9_score"] or fallback_scores.get(record["case_id"], {})),
        }
        for record in records
    ]
    combined = aggregate_scores(scores, aggregate_cases)
    result = {}
    for (strategy, cohort, split), rows in _group_records(records, cases).items():
        group = combined[strategy]["extraction_strategy"][cohort][split]
        group.update(
            planned_cases=len(rows),
            succeeded=sum(row["outcome"] == "succeeded" for row in rows),
            failed=sum(row["outcome"] == "failed" for row in rows),
            not_attempted=sum(row["outcome"] == "not_attempted" for row in rows),
        )
        _add_f1_views(group, rows, fallback_scores)
        result.setdefault(strategy, {}).setdefault(cohort, {})[split] = group
    return result


def _group_records(records: list[dict], cases: list[SequenceCase]):
    grouped = defaultdict(list)
    for record, case in zip(records, cases, strict=True):
        grouped[(record["strategy"], case.cohort, case.split)].append(record)
    return grouped


def _paired_documents(records: list[dict], by_projected: dict, strategies: tuple[str, ...]) -> dict:
    rec_index = {
        (
            by_projected[row["case_id"]][0].case_id,
            by_projected[row["case_id"]][1].document_id,
            row["strategy"],
        ): row
        for row in records
    }
    cases = {case.case_id: case for case, _ in by_projected.values()}
    pairs = []
    for case in cases.values():
        for doc in case.documents:
            rows = [
                rec_index.get((case.case_id, doc.document_id, name))
                for name in ("native_pdf", "parsed_document")
            ]
            if all(row and row["outcome"] == "succeeded" for row in rows):
                pairs.append(
                    {
                        "case_id": case.case_id,
                        "document_id": doc.document_id,
                        "native": rows[0]["phase9_score"],
                        "parsed": rows[1]["phase9_score"],
                    }
                )
    return {
        "applicable": {"native_pdf", "parsed_document"} <= set(strategies),
        "documents": pairs,
    }


def _extraction_aggregates(
    records: list[dict],
    cases: list[SequenceCase],
    fallback_scores: dict[str, dict],
    pricing: dict | None,
) -> dict:
    aggregates = _aggregate_group(records, cases, fallback_scores)
    for (strategy, cohort, split), rows in _group_records(records, cases).items():
        group = aggregates[strategy][cohort][split]
        group["operational_totals"] = _operational_totals(rows)
        group["estimated_cost"] = estimate_cost(rows, pricing)
    return aggregates


def _operational_totals(records: list[dict]) -> dict:
    fields = {
        "input_tokens": "input_tokens",
        "cached_input_tokens": "cached_input_tokens",
        "output_tokens": "output_tokens",
        "total_tokens": "total_tokens",
        "provider_duration_seconds": "provider_duration_seconds",
        "preparation_duration_seconds": "input_preparation_seconds",
        "parsing_duration_seconds": "parsing_duration_seconds",
        "total_duration_seconds": "total_duration_seconds",
        "provider_calls": "provider_calls",
    }
    return {
        label: sum(record.get(key, 0) or 0 for record in records)
        if records and all(record.get(key) is not None for record in records)
        else None
        for label, key in fields.items()
    }


def run_extraction_mode(
    dataset: SequenceDataset,
    dataset_path: Path,
    *,
    strategies: tuple[str, ...],
    case_ids: tuple[str, ...] = (),
    include_held_out: bool = False,
    live: bool = False,
    provider: ExtractionProvider | None = None,
    provider_kind: Literal["scripted_fake", "openai"] | None = None,
    scripted: dict | None = None,
    max_requests: int = 0,
    pricing: dict | None = None,
) -> dict:
    if (
        not strategies
        or len(set(strategies)) != len(strategies)
        or set(strategies) - {"native_pdf", "parsed_document"}
    ):
        raise ValueError("invalid_strategy")
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("duplicate_case_id")
    available = {case.case_id: case for case in dataset.cases}
    if set(case_ids) - available.keys():
        raise ValueError("unknown_case_id")
    selected = [
        case
        for case in dataset.cases
        if (not case_ids or case.case_id in case_ids)
        and (include_held_out or case.split != "held_out")
    ]
    projected = [
        project_document(case, document) for case in selected for document in case.documents
    ]
    by_projected = {
        item.case_id: (case, document)
        for case in selected
        for document in case.documents
        for item in [project_document(case, document)]
    }
    legacy = EvaluationDataset(
        dataset_id=dataset.dataset_id, dataset_schema_version="1", cases=tuple(projected)
    )
    planned = len(projected) * len(strategies)
    if live and max_requests < planned:
        raise ValueError("request_limit_exceeded")
    if live and provider is None:
        raise ValueError("provider_configuration_failed")
    if live and any(
        case.cohort == "real_world"
        and (case.annotation.status != "human_reviewed" or case.annotation.coverage != "full")
        for case in selected
    ):
        raise ValueError("real_world_annotations_not_reviewed_or_partial")
    pricing = validate_pricing(pricing)
    provider_kind = provider_kind or getattr(provider, "provider_kind", None)
    if live and provider_kind is None:
        raise ExperimentError("provider_kind_required")
    if scripted is None and not live:
        script_path = dataset_path.parent / "scripted-predictions" / "extraction.json"
        scripted = json.loads(script_path.read_text()) if script_path.is_file() else {}
    if not live:
        outputs = []
        for index, item in enumerate(projected):
            case, document = by_projected[item.case_id]
            ordered = strategies if index % 2 == 0 else tuple(reversed(strategies))
            outputs.extend(
                scripted.get(case.case_id, {}).get(document.document_id) for _ in ordered
            )
        provider = _ScriptedProvider(outputs)
        provider_kind = "scripted_fake"
    result = run_experiment(
        legacy,
        dataset_path,
        provider,
        strategies=strategies,
        case_ids=tuple(item.case_id for item in projected),
        max_requests=max_requests,
        live=live,
    )
    page_text_cache: dict[tuple[str, str], list[str]] = {}
    fallback_scores = {}
    for record in result["records"]:
        case, document = by_projected[record["case_id"]]
        cache_key = (case.case_id, document.document_id)
        if cache_key not in page_text_cache:
            path = (dataset_path.parent / document.source_path).resolve()
            raw = path.read_bytes()
            parsed = parse_pdf(BytesIO(raw), expected_sha256=document.sha256)
            page_text_cache[cache_key] = [page.text for page in parsed.pages]
        prediction = record["prediction"]
        record["phase9_score"] = (
            score_extraction(
                document, case, prediction, {document.document_id: page_text_cache[cache_key]}
            )
            if document.expected_extraction is not None and record["outcome"] == "succeeded"
            else None
        )
        if document.expected_extraction is not None and record["outcome"] != "succeeded":
            fallback_scores[record["case_id"]] = score_extraction(
                document,
                case,
                None,
                {document.document_id: page_text_cache[cache_key]},
            )
        record["phase9_score_status"] = (
            "scored"
            if document.expected_extraction is not None
            else "expected_extraction_unannotated"
        )
        parsing = record.get("parsing")
        record["parsing_duration_seconds"] = (
            0.0
            if record["strategy"] == "native_pdf"
            else parsing.get("duration_seconds")
            if parsing is not None
            else None
        )
        cost = estimate_cost([record], pricing)
        record["estimated_cost"] = cost
    cases_by_record = [by_projected[record["case_id"]][0] for record in result["records"]]
    aggregates = _extraction_aggregates(
        result["records"], cases_by_record, fallback_scores, pricing
    )
    selected_docs = [
        {
            "case_id": case.case_id,
            "cohort": case.cohort,
            "split": case.split,
            "annotation": case.annotation.model_dump(mode="json"),
            "provenance": case.provenance,
            "documents": [doc.document_id for doc in case.documents],
            "source_documents": [
                {"document_id": doc.document_id, "source_sha256": doc.sha256}
                for doc in case.documents
            ],
        }
        for case in selected
    ]
    cohorts = {case.cohort for case in selected}
    limitations = [
        "Synthetic cohort is not real-world evidence when only synthetic cases ran."
        if cohorts and cohorts <= {"synthetic_regression", "synthetic_adversarial"}
        else "Synthetic and real-world results must be interpreted separately.",
        "scripted_fake runs are plumbing validation, not model results." if not live else "",
        "Annotation statuses: "
        + ", ".join(sorted({case.annotation.status for case in selected}))
        + "; these statuses limit correctness claims.",
        "No significance claims are made.",
    ]
    limitations = [item for item in limitations if item]
    cost = estimate_cost(result["records"], pricing)
    return {
        "schema_version": "1",
        "run_id": str(uuid4()),
        "mode": "extraction",
        "created_at": datetime.now(UTC).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "id": dataset.dataset_id,
            "version": dataset.dataset_version,
            "schema_version": dataset.dataset_schema_version,
            "fingerprint": dataset_fingerprint(dataset),
        },
        "protocol_version": PROTOCOL_VERSION,
        "scoring_version": SCORING_VERSION,
        "repository": repository_metadata(),
        "provider_kind": provider_kind,
        "include_held_out": include_held_out,
        "selected_cases": selected_docs,
        "dataset_provenance": [
            {
                "case_id": case.case_id,
                "case_version": case.case_version,
                "cohort": case.cohort,
                "split": case.split,
                "annotation_status": case.annotation.status,
                "provenance": case.provenance,
                "documents": [
                    {"document_id": doc.document_id, "source_sha256": doc.sha256}
                    for doc in case.documents
                ],
            }
            for case in selected
        ],
        "strategies": {
            strategy: {
                "prompt_version": PROMPT_VERSION,
                "prompt_fingerprint": prompt_fingerprint(strategy),
                "contract_fingerprint": CONTRACT_FINGERPRINT,
                "provider_schema_fingerprint": provider_schema_fingerprint(),
            }
            for strategy in strategies
        },
        "records": result["records"],
        "aggregates": aggregates,
        "paired": _paired_documents(result["records"], by_projected, strategies),
        "pricing_basis": cost["basis"],
        "pricing": pricing,
        "estimated_cost": cost,
        "limitations": limitations,
    }
