"""Controlled offline-first comparison of native PDF and parsed document inputs."""

import argparse
import hashlib
import subprocess
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from app.extraction.evaluation import (
    EVALUATOR_REVISION,
    EvaluationDataset,
    EvaluationError,
    evaluate_case,
    load_dataset,
    serialize_result,
)
from app.extraction.inputs import (
    SERIALIZATION_VERSION,
    InputPreparationError,
    prepare_extraction_input,
)
from app.extraction.inputs import (
    serialize_parsed_document as _serialize_parsed_document,
)
from app.extraction.instructions import (
    CONTRACT_FINGERPRINT,
    INPUT_INSTRUCTIONS,
    PROMPT_VERSION,
    prompt,
    prompt_fingerprint,
)
from app.extraction.models import AmendmentDocumentExtraction, OriginalDocumentExtraction
from app.extraction.provider import (
    ExtractionConfigurationError,
    ExtractionProvider,
    ExtractionProviderError,
    ExtractionRequest,
    FakeExtractionProvider,
    LLMSettings,
    PdfExtractionInput,
    provider_schema_fingerprint,
)
from app.parsing.config import ParsingConfig
from app.parsing.models import ParsedDocument

PROVIDER_SCHEMA_FINGERPRINT = provider_schema_fingerprint()


class ExperimentError(ValueError):
    pass


def serialize_parsed_document(document: ParsedDocument) -> str:
    return _serialize_parsed_document(document)


def dataset_fingerprint(dataset: EvaluationDataset) -> str:
    return hashlib.sha256(serialize_result(dataset.model_dump(mode="json")).encode()).hexdigest()


def repository_metadata() -> dict:
    root = Path(__file__).resolve().parents[4]
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
        return {"revision": revision, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"revision": None, "dirty": None}


def prepare_input(
    strategy: str,
    content: bytes,
    expected_sha256: str,
    filename: str,
    parsing_config: ParsingConfig | None = None,
):
    try:
        prepared = prepare_extraction_input(
            strategy, content, expected_sha256, filename, parsing_config
        )
    except InputPreparationError as exc:
        raise ExperimentError(exc.code) from exc
    return prepared.input, prepared.experiment_metadata()


def _read_source(dataset_path: Path, source: str) -> bytes:
    candidate = (dataset_path.parent / source).resolve()
    if dataset_path.parent.resolve() not in candidate.parents or not candidate.is_file():
        raise ExperimentError("source_unavailable")
    return candidate.read_bytes()


def run_experiment(
    dataset: EvaluationDataset,
    dataset_path: Path,
    provider: ExtractionProvider | None,
    *,
    strategies: tuple[str, ...],
    case_ids: tuple[str, ...] = (),
    max_requests: int = 0,
    live: bool = False,
    preflight_failure: str | None = None,
    parsing_config: ParsingConfig | None = None,
) -> dict:
    if live and max_requests < 1:
        raise ExperimentError("live_execution_requires_request_limit")
    selected = [case for case in dataset.cases if not case_ids or case.case_id in case_ids]
    if case_ids and {c.case_id for c in selected} != set(case_ids):
        raise ExperimentError("unknown_case_id")
    if len(set(case_ids)) != len(case_ids):
        raise ExperimentError("duplicate_case_id")
    if (
        not strategies
        or len(set(strategies)) != len(strategies)
        or set(strategies) - set(INPUT_INSTRUCTIONS)
    ):
        raise ExperimentError("invalid_strategy")
    planned = len(selected) * len(strategies)
    if live and planned > max_requests:
        raise ExperimentError("request_limit_exceeded")
    if live and any(
        case.cohort == "real_world"
        and (not case.annotation_reviewed or case.annotation_coverage != "full")
        for case in selected
    ):
        raise ExperimentError("real_world_annotations_not_reviewed_or_partial")
    records = []
    request_count = 0
    stop_after_failure = False
    for case_index, case in enumerate(selected):
        for strategy in strategies if case_index % 2 == 0 else reversed(strategies):
            base = {
                "case_id": case.case_id,
                "source_document": case.source_document,
                "cohort": case.cohort,
                "source_sha256": case.source_sha256,
                "document_type": case.document_type,
                "annotation_coverage": case.annotation_coverage,
                "annotation_reviewed": case.annotation_reviewed,
                "strategy": strategy,
                "contract_fingerprint": CONTRACT_FINGERPRINT,
                "provider_schema_fingerprint": PROVIDER_SCHEMA_FINGERPRINT,
                "prompt_fingerprint": prompt_fingerprint(strategy),
            }
            record = {
                **base,
                "outcome": "not_attempted",
                "prediction": None,
                "input_preparation_seconds": None,
                "provider_duration_seconds": None,
                "input_tokens": None,
                "cached_input_tokens": None,
                "output_tokens": None,
                "reasoning_tokens": None,
                "total_tokens": None,
                "failure": None,
                "failure_stage": None,
                "validation_errors": [],
                "provider_execution_outcome": None,
                "requested_model": None,
                "returned_model": None,
                "response_id": None,
                "request_id": None,
                "provider_calls": 0,
            }
            total_started = time.monotonic()
            preparation_started = time.monotonic()
            if live and preflight_failure:
                record.update(outcome="failed", failure=preflight_failure)
                record["total_duration_seconds"] = time.monotonic() - total_started
                record["evaluation"] = evaluate_case(case, None, outcome="failed")
                records.append(record)
                continue
            if stop_after_failure:
                record.update(outcome="not_attempted", failure="stopped_after_experiment_failure")
                record["total_duration_seconds"] = 0.0
                record["evaluation"] = evaluate_case(case, None, outcome="failed")
                records.append(record)
                continue
            try:
                content = _read_source(dataset_path, case.source_document)
                if not content.startswith(b"%PDF-"):
                    raise ExperimentError("source_is_not_pdf")
                input_value, parsing = prepare_input(
                    strategy,
                    content,
                    case.source_sha256,
                    Path(case.source_document).name,
                    parsing_config,
                )
                record["input_fingerprint"] = hashlib.sha256(
                    input_value.content
                    if isinstance(input_value, PdfExtractionInput)
                    else input_value.text.encode()
                ).hexdigest()
                record["parsing"] = parsing
                record["input_preparation_seconds"] = time.monotonic() - preparation_started
                if not live:
                    if provider is None:
                        empty = (
                            OriginalDocumentExtraction()
                            if case.document_type == "original"
                            else AmendmentDocumentExtraction()
                        )
                        offline_provider = FakeExtractionProvider(empty)
                    else:
                        offline_provider = provider
                    record["provider_calls"] += 1
                    result = offline_provider.extract(
                        ExtractionRequest(instructions=prompt(strategy), input=input_value)
                    )
                else:
                    if provider is None:
                        raise ExtractionConfigurationError("provider_configuration_failed")
                    request_count += 1
                    record["provider_calls"] += 1
                    result = provider.extract(
                        ExtractionRequest(instructions=prompt(strategy), input=input_value)
                    )
                record.update(
                    outcome="succeeded",
                    provider_execution_outcome=result.metadata.outcome,
                    prediction=result.output.model_dump(mode="json"),
                    provider_duration_seconds=result.metadata.duration_seconds,
                    input_tokens=result.metadata.input_tokens,
                    cached_input_tokens=result.metadata.cached_input_tokens,
                    output_tokens=result.metadata.output_tokens,
                    reasoning_tokens=result.metadata.reasoning_tokens,
                    total_tokens=result.metadata.total_tokens,
                    requested_model=result.metadata.requested_model,
                    returned_model=result.metadata.actual_model,
                    response_id=result.metadata.response_id,
                    request_id=result.metadata.request_id,
                    provider_settings={
                        "request_timeout_seconds": result.metadata.request_timeout_seconds,
                        "retry_limit": result.metadata.retry_limit,
                        "max_output_tokens": result.metadata.max_output_tokens,
                        "max_input_size_bytes": result.metadata.max_input_size_bytes,
                    },
                )
            except (ExperimentError, ExtractionProviderError, ValidationError) as exc:
                code = (
                    exc.code
                    if isinstance(exc, ExtractionProviderError)
                    else "input_preparation_failure"
                    if isinstance(exc, ValidationError)
                    else str(exc)
                )
                record.update(outcome="failed", failure=code)
                if isinstance(exc, ExtractionProviderError):
                    record["failure_stage"] = exc.stage
                    record["validation_errors"] = exc.errors
                    if exc.metadata is not None:
                        metadata = exc.metadata
                        record.update(
                            provider_execution_outcome=metadata.outcome,
                            provider_duration_seconds=metadata.duration_seconds,
                            input_tokens=metadata.input_tokens,
                            cached_input_tokens=metadata.cached_input_tokens,
                            output_tokens=metadata.output_tokens,
                            reasoning_tokens=metadata.reasoning_tokens,
                            total_tokens=metadata.total_tokens,
                            requested_model=metadata.requested_model,
                            returned_model=metadata.actual_model,
                            response_id=metadata.response_id,
                            request_id=metadata.request_id,
                            provider_settings={
                                "request_timeout_seconds": metadata.request_timeout_seconds,
                                "retry_limit": metadata.retry_limit,
                                "max_output_tokens": metadata.max_output_tokens,
                                "max_input_size_bytes": metadata.max_input_size_bytes,
                            },
                        )
                    if exc.code in {
                        "authentication_failed",
                        "authorization_failed",
                        "api_key_required",
                        "model_required",
                        "provider_timeout",
                        "network_failure",
                        "provider_failure",
                        "quota_exhausted",
                    }:
                        stop_after_failure = True
            except Exception:
                record.update(outcome="failed", failure="unexpected_failure")
            record["total_duration_seconds"] = time.monotonic() - total_started
            try:
                record["evaluation"] = evaluate_case(
                    case,
                    record["prediction"],
                    outcome="succeeded" if record["outcome"] == "succeeded" else "failed",
                )
            except Exception:
                record.update(outcome="failed", failure="evaluation_failure")
                record["evaluation"] = None
            records.append(record)
    return {
        "schema_version": "2",
        "experiment_id": str(uuid4()),
        "created_at": datetime.now(UTC).isoformat(),
        "dataset_id": dataset.dataset_id,
        "dataset_schema_version": dataset.dataset_schema_version,
        "dataset_fingerprint": dataset_fingerprint(dataset),
        "repository": repository_metadata(),
        "evaluator_revision": EVALUATOR_REVISION,
        "prompt_version": PROMPT_VERSION,
        "provider_schema_fingerprint": PROVIDER_SCHEMA_FINGERPRINT,
        "serialization_version": SERIALIZATION_VERSION,
        "model_identifiers": sorted(
            {
                (r.get("requested_model"), r.get("returned_model"))
                for r in records
                if r.get("requested_model") is not None
            }
        ),
        "selected_cases": [c.case_id for c in selected],
        "selected_cohorts": sorted({c.cohort for c in selected}),
        "strategies": list(strategies),
        "planned_requests": planned,
        "live_provider_requests_planned": planned if live and not preflight_failure else 0,
        "attempted_requests": request_count,
        "records": records,
        "aggregate": {
            strategy: _aggregate([r for r in records if r["strategy"] == strategy])
            for strategy in strategies
        },
        "cohort_aggregate": {
            cohort: {
                strategy: _aggregate(
                    [r for r in records if r["cohort"] == cohort and r["strategy"] == strategy]
                )
                for strategy in strategies
            }
            for cohort in sorted({case.cohort for case in selected})
        },
        "estimated_cost_usd": None,
        "pricing_basis": None,
        "paired": _paired(records, selected, strategies),
    }


def _aggregate(records: list[dict]) -> dict:
    outcomes = [r["outcome"] for r in records]
    scored = [
        r["evaluation"]
        for r in records
        if r["outcome"] == "succeeded" and r["evaluation"] is not None
    ]
    expected = sum(r["counts"]["expected"] for r in scored)
    predicted = sum(r["counts"]["predicted"] for r in scored)
    matched = sum(r["counts"]["matched"] for r in scored)
    precision = (
        None if not scored else matched / predicted if predicted else (1.0 if not expected else 0.0)
    )
    recall = (
        None if not scored else matched / expected if expected else (1.0 if not predicted else 0.0)
    )
    return {
        "planned_cases": len(records),
        "attempted_cases": len(records),
        "succeeded": outcomes.count("succeeded"),
        "failed": outcomes.count("failed"),
        "not_attempted": outcomes.count("not_attempted"),
        "execution_coverage": outcomes.count("succeeded") / len(records) if records else None,
        "failure_counts": dict(Counter(r["failure"] for r in records if r["failure"])),
        "expected_denominator": expected,
        "predicted_denominator": predicted,
        "matched": matched,
        "precision": precision,
        "recall": recall,
        "f1": (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else 0.0
            if precision is not None and recall is not None
            else None
        ),
        "input_tokens": sum(r["input_tokens"] or 0 for r in records)
        if all(r.get("input_tokens") is not None for r in records)
        else None,
        "cached_input_tokens": sum(r["cached_input_tokens"] or 0 for r in records)
        if all(r.get("cached_input_tokens") is not None for r in records)
        else None,
        "output_tokens": sum(r["output_tokens"] or 0 for r in records)
        if all(r.get("output_tokens") is not None for r in records)
        else None,
        "reasoning_tokens": sum(r["reasoning_tokens"] or 0 for r in records)
        if all(r.get("reasoning_tokens") is not None for r in records)
        else None,
        "total_tokens": sum(r["total_tokens"] or 0 for r in records)
        if all(r.get("total_tokens") is not None for r in records)
        else None,
        "provider_duration_seconds": sum(r["provider_duration_seconds"] or 0 for r in records)
        if all(r.get("provider_duration_seconds") is not None for r in records)
        else None,
        "input_preparation_seconds": sum(r["input_preparation_seconds"] or 0 for r in records)
        if all(r.get("input_preparation_seconds") is not None for r in records)
        else None,
        "quote_correct": sum(r["evidence"]["quote_correct"] for r in scored),
        "quote_denominator": sum(r["evidence"]["quote_denominator"] for r in scored),
        "quote_normalized_correct": sum(r["evidence"]["quote_normalized_correct"] for r in scored),
        "quote_normalized_denominator": sum(
            r["evidence"]["quote_normalized_denominator"] for r in scored
        ),
        "page_correct": sum(r["evidence"]["page_correct"] for r in scored),
        "page_denominator": sum(r["evidence"]["page_denominator"] for r in scored),
        "uncertainty_expected_denominator": sum(
            r["uncertainty"]["expected_denominator"] for r in scored
        ),
        "uncertainty_predicted_denominator": sum(
            r["uncertainty"]["predicted_denominator"] for r in scored
        ),
        "uncertainty_correct": sum(r["uncertainty"]["correct"] for r in scored),
        "unscorable_case_count": sum(r["evaluation"] is None for r in records),
        "estimated_cost_usd": None,
    }


def _paired(records: list[dict], cases: list, strategies: tuple[str, ...]) -> dict:
    if not {"native_pdf", "parsed_document"}.issubset(strategies):
        return {
            "applicable": False,
            "completed_pair_count": 0,
            "missing_counterpart_count": 0,
            "cases": [],
        }
    by_key = {(record["case_id"], record["strategy"]): record for record in records}
    pairs = []
    for case in cases:
        native = by_key.get((case.case_id, "native_pdf"))
        parsed = by_key.get((case.case_id, "parsed_document"))
        if native and parsed and native["outcome"] == parsed["outcome"] == "succeeded":
            pairs.append(
                {
                    "case_id": case.case_id,
                    "cohort": case.cohort,
                    "native_f1": native["evaluation"]["f1"],
                    "parsed_f1": parsed["evaluation"]["f1"],
                    "parsed_minus_native_f1": parsed["evaluation"]["f1"]
                    - native["evaluation"]["f1"],
                    "model_identity_matches": (
                        native.get("requested_model") == parsed.get("requested_model")
                        and native.get("returned_model") == parsed.get("returned_model")
                    ),
                }
            )
    return {
        "applicable": True,
        "completed_pair_count": len(pairs),
        "missing_counterpart_count": sum(
            bool(native) != bool(parsed)
            or bool(native)
            and bool(parsed)
            and (native["outcome"] != "succeeded" or parsed["outcome"] != "succeeded")
            for case in cases
            for native, parsed in [
                (
                    by_key.get((case.case_id, "native_pdf")),
                    by_key.get((case.case_id, "parsed_document")),
                )
            ]
        ),
        "cases": pairs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare PDF and parsed-document extraction inputs"
    )
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--strategy", choices=INPUT_INSTRUCTIONS, action="append", default=[])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--max-requests", type=int, default=0)
    parser.add_argument("--dataset-sha256")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        dataset = load_dataset(args.dataset)
        strategies = tuple(args.strategy or INPUT_INSTRUCTIONS)
        selected = [c for c in dataset.cases if not args.case or c.case_id in args.case]
        if args.case and {c.case_id for c in selected} != set(args.case):
            raise ExperimentError("unknown_case_id")
        if not args.dry_run and any(case.cohort == "real_world" for case in selected):
            output_path = args.output.resolve() if args.output else None
            private_dir = (Path(__file__).resolve().parents[4] / ".local").resolve()
            if output_path is None or not output_path.is_relative_to(private_dir):
                raise ExperimentError("real_world_results_require_git_ignored_local_output")
        if args.output:
            try:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                if args.output.exists() and not args.output.is_file():
                    raise ExperimentError("output_path_is_not_a_file")
            except OSError as exc:
                raise ExperimentError("output_directory_unavailable") from exc
        if args.dry_run:
            settings = LLMSettings()
            invalid_sources = []
            for case in selected:
                source = args.dataset.parent / case.source_document
                if source.stat().st_size > settings.max_pdf_size_bytes or not _read_source(
                    args.dataset, case.source_document
                ).startswith(b"%PDF-"):
                    invalid_sources.append(case.case_id)
            unreviewed = [
                case.case_id
                for case in selected
                if case.cohort == "real_world"
                and (not case.annotation_reviewed or case.annotation_coverage != "full")
            ]
            eligible_cases = len(
                set(c.case_id for c in selected) - set(invalid_sources) - set(unreviewed)
            )
            planned_requests = eligible_cases * len(strategies)
            result = {
                "dataset_id": dataset.dataset_id,
                "dataset_fingerprint": dataset_fingerprint(dataset),
                "repository": repository_metadata(),
                "contract_fingerprint": CONTRACT_FINGERPRINT,
                "provider_schema_fingerprint": PROVIDER_SCHEMA_FINGERPRINT,
                "selected_cohorts": sorted({c.cohort for c in selected}),
                "selected_cases": [c.case_id for c in selected],
                "strategies": strategies,
                "requested_model": settings.model,
                "planned_case_strategy_runs": len(selected) * len(strategies),
                "eligible_cases": eligible_cases,
                "planned_requests": planned_requests,
                "max_requests": args.max_requests,
                "live_authorized_flag": args.allow_live,
                "max_pdf_bytes": settings.max_pdf_size_bytes,
                "max_text_bytes": settings.max_text_size_bytes,
                "max_output_tokens": settings.max_output_tokens,
                "request_timeout_seconds": settings.request_timeout_seconds,
                "retry_limit": settings.retry_limit,
                "prompt_version": PROMPT_VERSION,
                "prompt_fingerprints": {
                    strategy: prompt_fingerprint(strategy) for strategy in strategies
                },
                "request_limit_satisfied": (
                    args.max_requests >= planned_requests and args.max_requests > 0
                    if args.allow_live
                    else None
                ),
                "missing_model": settings.model is None,
                "missing_api_key": settings.api_key is None,
                "invalid_non_pdf_sources": invalid_sources,
                "unreviewed_real_world_annotations": unreviewed,
                "live_prerequisites_pass": (
                    settings.model is not None
                    and settings.api_key is not None
                    and settings.retry_limit == 0
                    and not invalid_sources
                    and not unreviewed
                ),
            }
        elif args.allow_live:
            if args.dataset_sha256 != dataset_fingerprint(dataset):
                raise ExperimentError("dataset_fingerprint_mismatch_or_missing")
            settings = LLMSettings()
            provider = None
            preflight_failure = None
            if settings.retry_limit != 0:
                preflight_failure = "live_comparison_requires_zero_retries"
            else:
                from app.extraction.provider import OpenAIExtractionProvider

                try:
                    provider = OpenAIExtractionProvider(settings)
                except ExtractionConfigurationError as exc:
                    preflight_failure = exc.code
            result = run_experiment(
                dataset,
                args.dataset,
                provider,
                strategies=strategies,
                case_ids=tuple(args.case),
                max_requests=args.max_requests,
                live=True,
                preflight_failure=preflight_failure,
            )
        else:
            result = run_experiment(
                dataset,
                args.dataset,
                FakeExtractionProvider(OriginalDocumentExtraction()),
                strategies=strategies,
                case_ids=tuple(args.case),
            )
        encoded = serialize_result(result)
        if args.output:
            try:
                args.output.write_text(encoded + "\n")
            except OSError as exc:
                raise ExperimentError("result_write_failed") from exc
        print(
            serialize_result(
                {key: value for key, value in result.items() if key != "records"},
            )
            if any(case.cohort == "real_world" for case in selected) and not args.dry_run
            else encoded
        )
    except (EvaluationError, ExperimentError, ExtractionConfigurationError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
