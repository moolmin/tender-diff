"""Deterministically rescore preserved experiment outputs without provider calls."""

import argparse
import json
from copy import deepcopy
from pathlib import Path

from app.extraction.evaluation import (
    EVALUATOR_REVISION,
    EvaluationError,
    evaluate_case,
    load_dataset,
    serialize_result,
)
from app.extraction.experiment import _aggregate, _paired, dataset_fingerprint


def rescore(artifact: dict, dataset, *, source_name: str) -> dict:
    if artifact["dataset_fingerprint"] != dataset_fingerprint(dataset):
        raise EvaluationError("Experiment dataset fingerprint mismatch")
    by_id = {case.case_id: case for case in dataset.cases}
    result = deepcopy(artifact)
    result["original_evaluator_revision"] = artifact["evaluator_revision"]
    result["evaluator_revision"] = EVALUATOR_REVISION
    result["rescored_from"] = source_name
    for record in result["records"]:
        if record["case_id"] not in by_id:
            raise EvaluationError("Experiment contains unknown case")
        record["original_evaluation"] = record.get("evaluation")
        record["evaluation"] = evaluate_case(
            by_id[record["case_id"]],
            record.get("prediction"),
            outcome=record["outcome"],
        )
    result["aggregate"] = {
        strategy: _aggregate([r for r in result["records"] if r["strategy"] == strategy])
        for strategy in result["strategies"]
    }
    result["cohort_aggregate"] = {
        cohort: {
            strategy: _aggregate(
                [
                    r
                    for r in result["records"]
                    if r["cohort"] == cohort and r["strategy"] == strategy
                ]
            )
            for strategy in result["strategies"]
        }
        for cohort in sorted({r["cohort"] for r in result["records"]})
    }
    result["paired"] = _paired(
        result["records"],
        [by_id[case_id] for case_id in result["selected_cases"]],
        tuple(result["strategies"]),
    )
    result["metadata_summary"] = {
        strategy: {
            "attempts": sum(r["strategy"] == strategy for r in result["records"]),
            "succeeded": sum(
                r["strategy"] == strategy and r["outcome"] == "succeeded" for r in result["records"]
            ),
            "usage_available_requests": sum(
                r["strategy"] == strategy and r.get("input_tokens") is not None
                for r in result["records"]
            ),
            "usage_missing_requests": sum(
                r["strategy"] == strategy and r.get("input_tokens") is None
                for r in result["records"]
            ),
            "known_input_tokens_subtotal": sum(
                r["input_tokens"] or 0 for r in result["records"] if r["strategy"] == strategy
            ),
            "known_output_tokens_subtotal": sum(
                r["output_tokens"] or 0 for r in result["records"] if r["strategy"] == strategy
            ),
            "successful_response_provider_duration_seconds": sum(
                r["provider_duration_seconds"]
                for r in result["records"]
                if r["strategy"] == strategy
                and r["outcome"] == "succeeded"
                and r.get("provider_duration_seconds") is not None
            ),
            "provider_duration_available_requests": sum(
                r["strategy"] == strategy and r.get("provider_duration_seconds") is not None
                for r in result["records"]
            ),
            "provider_duration_missing_requests": sum(
                r["strategy"] == strategy and r.get("provider_duration_seconds") is None
                for r in result["records"]
            ),
            "all_attempt_duration_seconds": sum(
                r["total_duration_seconds"]
                for r in result["records"]
                if r["strategy"] == strategy and r.get("total_duration_seconds") is not None
            ),
            "all_attempt_duration_available_requests": sum(
                r["strategy"] == strategy and r.get("total_duration_seconds") is not None
                for r in result["records"]
            ),
            "complete_input_tokens": _complete_total(result["records"], strategy, "input_tokens"),
            "complete_output_tokens": _complete_total(result["records"], strategy, "output_tokens"),
            "complete_provider_duration_seconds": _complete_total(
                result["records"], strategy, "provider_duration_seconds"
            ),
        }
        for strategy in result["strategies"]
    }
    return result


def _complete_total(records: list[dict], strategy: str, field: str):
    values = [r.get(field) for r in records if r["strategy"] == strategy]
    return sum(values) if values and all(value is not None for value in values) else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = rescore(
        json.loads(args.artifact.read_text()),
        load_dataset(args.dataset),
        source_name=args.artifact.name,
    )
    args.output.write_text(serialize_result(result) + "\n")


if __name__ == "__main__":
    main()
