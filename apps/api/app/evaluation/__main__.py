"""Command-line entry point for reproducible evaluation runs."""

import argparse
import copy
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import TypeAdapter

from app.db.repositories import EvaluationRunRepository
from app.db.session import get_session_factory
from app.evaluation.cost import validate_pricing
from app.evaluation.datasets import (
    DatasetError,
    dataset_fingerprint,
    extraction_record_documents,
    load_sequence_dataset,
)
from app.evaluation.end_to_end import DEFAULT_CONDITIONS, _page_texts, run_end_to_end_path
from app.evaluation.extraction_mode import (
    _extraction_aggregates,
    _paired_documents,
    run_extraction_mode,
)
from app.evaluation.predictions import MethodCasePrediction
from app.evaluation.redaction import (
    has_real_world_cases,
    prepare_artifact_for_storage,
    redact_unpermitted_quotes,
    require_rescore_supported,
)
from app.evaluation.scoring import SCORING_VERSION, aggregate, score_case, score_extraction
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.instructions import INPUT_INSTRUCTIONS, PROMPT_VERSION, prompt_fingerprint
from app.extraction.models import ExtractionOutput
from app.extraction.provider import (
    ExtractionConfigurationError,
    LLMSettings,
    OpenAIExtractionProvider,
)

_EXTRACTION_OUTPUT = TypeAdapter(ExtractionOutput)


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
    run.add_argument("--persist", action="store_true")
    export = commands.add_parser("export")
    export.add_argument("run_id", type=UUID)
    export.add_argument("--output", type=Path, required=True)
    rescore = commands.add_parser("rescore")
    rescore.add_argument("run_id", type=UUID)
    rescore.add_argument("--dataset", type=Path, required=True)
    rescore.add_argument("--output", type=Path, required=True)
    return parser


def main() -> None:
    parser = _parser()
    args = parser.parse_args()
    try:
        if args.command in {"export", "rescore"}:
            _stored_command(args)
            return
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
            _write_run_output(output_path, result, args.persist)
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
                "prompt_version": PROMPT_VERSION,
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
        _write_run_output(output_path, result, args.persist)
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


def _write_output(path: Path, artifact: dict, canonical: bool) -> None:
    if canonical:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(canonical_artifact_bytes(artifact) + b"\n")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json(artifact) + "\n")


def _persist(artifact: dict) -> None:
    with get_session_factory()() as session, session.begin():
        EvaluationRunRepository(session).add(artifact)


def _write_run_output(path: Path, artifact: dict, persist: bool) -> None:
    if not persist:
        _write_output(path, artifact, False)
        return
    try:
        stored = prepare_artifact_for_storage(artifact)
    except ValueError:
        _write_output(path, artifact, True)
        raise
    _write_output(path, stored, True)
    _persist(stored)


def _stored_command(args) -> None:
    with get_session_factory()() as session:
        row = EvaluationRunRepository(session).get(args.run_id)
        if row is None:
            raise ValueError("evaluation_run_not_found")
        artifact = row.artifact
        if args.command == "export":
            exported = _export_artifact(artifact, row)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_bytes(canonical_artifact_bytes(exported) + b"\n")
            return
        dataset = load_sequence_dataset(args.dataset)
        fingerprint = dataset_fingerprint(dataset)
        if fingerprint != row.dataset_fingerprint:
            raise ValueError("dataset_fingerprint_mismatch")
        rescored = _rescore_artifact(artifact, dataset, args.dataset.parent)
        rescored["run_id"] = str(uuid4())
        rescored["created_at"] = datetime.now(UTC).isoformat()
        rescored["finished_at"] = rescored["created_at"]
        rescored["scoring_version"] = SCORING_VERSION
    output_path = args.output.resolve()
    if has_real_world_cases(rescored):
        local = (Path(__file__).resolve().parents[4] / ".local").resolve()
        if not output_path.is_relative_to(local):
            raise ValueError("real_world_results_require_git_ignored_local_output")
    try:
        rescored = prepare_artifact_for_storage(rescored)
    except ValueError:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(canonical_artifact_bytes(rescored) + b"\n")
        raise
    with get_session_factory()() as session, session.begin():
        EvaluationRunRepository(session).add(rescored, rescored_from_run_id=row.id)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(canonical_artifact_bytes(rescored) + b"\n")


def _export_artifact(artifact: dict, row) -> dict:
    exported = redact_unpermitted_quotes(artifact)
    provenance_cases = {case["case_id"]: case for case in exported.get("dataset_provenance", [])}
    selected_cases = {case["case_id"]: case for case in exported.get("selected_cases", [])}
    envelope_provenance = []
    for case_id, selected in selected_cases.items():
        case = provenance_cases.get(case_id, selected)
        if case_id in provenance_cases:
            envelope_provenance.append(
                {
                    key: case[key]
                    for key in (
                        "case_id",
                        "case_version",
                        "cohort",
                        "split",
                        "annotation_status",
                        "documents",
                    )
                }
            )
        else:
            envelope_provenance.append(
                {
                    "case_id": case_id,
                    "cohort": case["cohort"],
                    "split": case["split"],
                    "annotation_status": case["annotation"]["status"],
                    "documents": case["documents"],
                }
            )
    exported["export"] = {
        "exported_at": datetime.now(UTC).isoformat(),
        "run_id": str(row.id),
        "artifact_sha256": row.artifact_sha256,
        "dataset_provenance": envelope_provenance,
        "protocol_version": row.protocol_version,
        "scoring_version": row.scoring_version,
        "conditions": artifact.get("conditions", {}),
        "limitations": artifact.get("limitations", []),
    }
    return exported


def _rescore_artifact(artifact, dataset, dataset_dir):
    require_rescore_supported(artifact)
    artifact = copy.deepcopy(artifact)
    cases = {case.case_id: case for case in dataset.cases}
    rows = artifact["records"]
    if artifact["mode"] == "end_to_end":
        scores = []
        for row in rows:
            if row.get("score") is None:
                continue
            case = cases[row["case_id"]]
            score = score_case(
                case,
                MethodCasePrediction.model_validate(row["prediction"]),
                _page_texts(case, dataset_dir),
            )
            row["score"] = score
            scores.append(score)
        artifact["aggregates"] = aggregate(scores, list(cases.values()))
    else:
        docs = extraction_record_documents(dataset)
        projected_cases = [
            case.model_copy(update={"case_id": row["case_id"]})
            for row in rows
            for case, _ in [docs[(row["case_id"], row["source_document"])]]
        ]
        fallback_scores = {}
        for row in rows:
            case, document = docs[(row["case_id"], row["source_document"])]
            if document.expected_extraction is None:
                row["phase9_score"] = None
            elif row["outcome"] == "succeeded":
                prediction = (
                    _EXTRACTION_OUTPUT.validate_json(json.dumps(row["prediction"]))
                    if row["prediction"]
                    else None
                )
                row["phase9_score"] = score_extraction(
                    document, case, prediction, _page_texts(case, dataset_dir)
                )
            else:
                fallback_scores[row["case_id"]] = score_extraction(
                    document, case, None, _page_texts(case, dataset_dir)
                )
                row["phase9_score"] = None
        artifact["aggregates"] = _extraction_aggregates(
            rows, projected_cases, fallback_scores, artifact.get("pricing")
        )
        by_projected = {
            row["case_id"]: (
                case,
                docs[(row["case_id"], row["source_document"])][1],
            )
            for row in rows
            for case, _ in [docs[(row["case_id"], row["source_document"])]]
        }
        artifact["paired"] = _paired_documents(
            rows, by_projected, tuple(artifact.get("strategies", {}))
        )
    artifact["records"] = rows
    return artifact


if __name__ == "__main__":
    main()
