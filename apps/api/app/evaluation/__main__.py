"""Command-line entry point for reproducible evaluation runs."""

import argparse
import json
import subprocess
from pathlib import Path

from app.evaluation.cost import validate_pricing
from app.evaluation.datasets import DatasetError, dataset_fingerprint, load_sequence_dataset
from app.evaluation.end_to_end import DEFAULT_CONDITIONS, run_end_to_end_path
from app.evaluation.extraction_mode import run_extraction_mode
from app.extraction.instructions import INPUT_INSTRUCTIONS, prompt_fingerprint
from app.extraction.provider import (
    ExtractionConfigurationError,
    LLMSettings,
    OpenAIExtractionProvider,
)


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=lambda item: item.model_dump())


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--mode", choices=("extraction", "end_to_end"), required=True)
    run.add_argument("dataset", type=Path)
    run.add_argument("--case", action="append", default=[])
    run.add_argument("--strategy", action="append", choices=tuple(INPUT_INSTRUCTIONS))
    run.add_argument(
        "--condition",
        action="append",
        choices=(
            "tenderdiff_policy_reviewer",
            "tenderdiff_oracle_reviewer",
            "tenderdiff_human_reviewer",
        ),
    )
    run.add_argument("--include-held-out", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--allow-live", action="store_true")
    run.add_argument("--dataset-sha256")
    run.add_argument("--max-requests", type=int, default=0)
    run.add_argument("--pricing", type=Path)
    run.add_argument("--output", type=Path, required=True)
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    try:
        dataset = load_sequence_dataset(args.dataset)
        ids = set(args.case)
        if len(ids) != len(args.case):
            raise ValueError("duplicate_case_id")
        known = {case.case_id for case in dataset.cases}
        if ids - known:
            raise ValueError("unknown_case_id")
        selected = [
            case
            for case in dataset.cases
            if (not ids or case.case_id in ids)
            and (args.include_held_out or case.split != "held_out")
        ]
        if args.mode == "end_to_end":
            conditions = tuple(args.condition or DEFAULT_CONDITIONS)
            planned = len(selected) + (
                sum(len(case.documents) for case in selected)
                if any(condition != "tenderdiff_human_reviewer" for condition in conditions)
                else 0
            )
            price = validate_pricing(json.loads(args.pricing.read_text()) if args.pricing else None)
            clean_tree = None
            if args.include_held_out:
                root = Path(__file__).resolve().parents[4]
                status = subprocess.run(
                    ["git", "status", "--porcelain"],
                    cwd=root,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
                clean_tree = not status.strip()
            settings = LLMSettings()
            if args.dry_run:
                print(
                    _json(
                        {
                            "mode": "end_to_end",
                            "dataset_id": dataset.dataset_id,
                            "dataset_fingerprint": dataset_fingerprint(dataset),
                            "cases": [case.case_id for case in selected],
                            "conditions": ["baseline_unassisted", *conditions],
                            "planned_requests": planned,
                            "max_requests": args.max_requests,
                            "live_prerequisites": {
                                "explicit_allow_live": args.allow_live,
                                "matching_dataset_sha256": args.dataset_sha256
                                == dataset_fingerprint(dataset),
                                "request_ceiling_sufficient": args.max_requests >= planned,
                                "zero_retries": settings.retry_limit == 0,
                                "provider_configured": bool(settings.model and settings.api_key),
                                "real_world_annotations_eligible": all(
                                    case.cohort != "real_world"
                                    or (
                                        case.annotation.status == "human_reviewed"
                                        and case.annotation.coverage == "full"
                                    )
                                    for case in selected
                                ),
                                "clean_tree": clean_tree,
                            },
                            "estimated_cost_upper_bound": None
                            if price is None
                            else {
                                "value": None,
                                "currency": price["currency"],
                                "reason": "usage_not_known_before_execution",
                            },
                        }
                    )
                )
                return
            if args.include_held_out and not clean_tree:
                raise ValueError("held_out_runs_require_clean_git_tree")
            output_path = args.output.resolve()
            if any(case.cohort == "real_world" for case in selected):
                local = (Path(__file__).resolve().parents[4] / ".local").resolve()
                if not output_path.is_relative_to(local):
                    raise ValueError("real_world_results_require_git_ignored_local_output")
            if args.allow_live:
                if args.dataset_sha256 != dataset_fingerprint(dataset):
                    raise ValueError("dataset_fingerprint_mismatch_or_missing")
                if settings.retry_limit != 0:
                    raise ValueError("live_comparison_requires_zero_retries")
                if not settings.model or not settings.api_key:
                    raise ExtractionConfigurationError("provider_configuration_failed")
                if args.max_requests < planned:
                    raise ValueError("request_limit_exceeded")
            result = run_end_to_end_path(
                args.dataset,
                case_ids=tuple(args.case),
                include_held_out=args.include_held_out,
                live=args.allow_live,
                conditions=conditions,
                pricing=price,
                max_requests=args.max_requests,
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(_json(result) + "\n")
            print(
                _json(
                    {
                        "run_id": result["run_id"],
                        "output": str(output_path),
                        "planned_requests": planned,
                        "estimated_cost": result["estimated_cost"],
                    }
                )
            )
            return
        strategies = tuple(args.strategy or ("native_pdf", "parsed_document"))
        if len(set(strategies)) != len(strategies):
            raise ValueError("duplicate_strategy")
        planned = sum(len(case.documents) for case in selected) * len(strategies)
        pricing = validate_pricing(json.loads(args.pricing.read_text()) if args.pricing else None)
        clean_tree = None
        if args.include_held_out:
            root = Path(__file__).resolve().parents[4]
            status = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            clean_tree = not status.strip()
        settings = LLMSettings()
        annotations_eligible = all(
            case.cohort != "real_world"
            or (case.annotation.status == "human_reviewed" and case.annotation.coverage == "full")
            for case in selected
        )
        if args.dry_run:
            plan = {
                "mode": "extraction",
                "dataset_id": dataset.dataset_id,
                "dataset_fingerprint": dataset_fingerprint(dataset),
                "cases": [
                    {
                        "case_id": c.case_id,
                        "cohort": c.cohort,
                        "split": c.split,
                        "annotation_status": c.annotation.status,
                        "documents": [d.document_id for d in c.documents],
                    }
                    for c in selected
                ],
                "strategies": list(strategies),
                "planned_requests": planned,
                "max_requests": args.max_requests,
                "live_prerequisites": {
                    "explicit_allow_live": args.allow_live,
                    "matching_dataset_sha256": args.dataset_sha256 == dataset_fingerprint(dataset),
                    "request_ceiling_sufficient": args.max_requests >= planned,
                    "zero_retries": settings.retry_limit == 0,
                    "provider_configured": bool(settings.model and settings.api_key),
                    "real_world_annotations_eligible": annotations_eligible,
                    "clean_tree": clean_tree,
                },
                "prompt_fingerprints": {s: prompt_fingerprint(s) for s in strategies},
                "estimated_cost_upper_bound": None
                if pricing is None
                else {
                    "value": None,
                    "currency": pricing["currency"],
                    "reason": "usage_not_known_before_execution",
                },
            }
            print(_json(plan))
            return
        if args.include_held_out and not clean_tree:
            raise ValueError("held_out_runs_require_clean_git_tree")
        output_path = args.output.resolve()
        if any(case.cohort == "real_world" for case in selected):
            local = (Path(__file__).resolve().parents[4] / ".local").resolve()
            if not output_path.is_relative_to(local):
                raise ValueError("real_world_results_require_git_ignored_local_output")
        if args.allow_live:
            if args.dataset_sha256 != dataset_fingerprint(dataset):
                raise ValueError("dataset_fingerprint_mismatch_or_missing")
            if settings.retry_limit != 0:
                raise ValueError("live_comparison_requires_zero_retries")
            if not settings.model or not settings.api_key:
                raise ExtractionConfigurationError("provider_configuration_failed")
            if args.max_requests < planned:
                raise ValueError("request_limit_exceeded")
            provider = OpenAIExtractionProvider(settings)
        else:
            provider = None
        result = run_extraction_mode(
            dataset,
            args.dataset,
            strategies=strategies,
            case_ids=tuple(args.case),
            include_held_out=args.include_held_out,
            live=args.allow_live,
            provider=provider,
            provider_kind="openai" if args.allow_live else "scripted_fake",
            max_requests=args.max_requests,
            pricing=pricing,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_json(result) + "\n")
        print(
            _json(
                {
                    "run_id": result["run_id"],
                    "output": str(output_path),
                    "planned_requests": planned,
                    "estimated_cost": result["estimated_cost"],
                }
            )
        )
    except (OSError, ValueError, DatasetError, ExtractionConfigurationError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
