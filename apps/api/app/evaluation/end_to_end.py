"""Mode B: compare the LLM-only baseline with the complete TenderDiff pipeline."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.db.config import get_database_settings
from app.evaluation.baseline import (
    BASELINE_PROMPT_VERSION,
    BaselineSettings,
    OpenAIBaselineProvider,
    ScriptedBaselineProvider,
    baseline_prompt_fingerprint,
    baseline_schema_fingerprint,
    run_baseline_case,
)
from app.evaluation.cost import estimate_cost, validate_pricing
from app.evaluation.datasets import (
    SequenceCase,
    SequenceDataset,
    dataset_fingerprint,
    load_sequence_dataset,
)
from app.evaluation.predictions import MethodCasePrediction
from app.evaluation.scoring import SCORING_VERSION, aggregate, score_case
from app.evaluation.tenderdiff_adapter import (
    RecordedExtractionProvider,
    RecordingExtractionProvider,
    ScriptedExtractionProvider,
    run_tenderdiff_case,
    tenderdiff_outputs,
)
from app.extraction.experiment import repository_metadata
from app.extraction.instructions import CONTRACT_FINGERPRINT, PROMPT_VERSION, prompt_fingerprint
from app.extraction.provider import (
    LLMSettings,
    OpenAIExtractionProvider,
    provider_schema_fingerprint,
)

DEFAULT_CONDITIONS = ("tenderdiff_policy_reviewer", "tenderdiff_oracle_reviewer")


def _database_identity(url: str) -> tuple[str, int, str]:
    parsed = make_url(url)
    host = (parsed.host or "localhost").casefold()
    if host in {"localhost", "127.0.0.1", "::1"}:
        host = "loopback"
    return (host, parsed.port or 5432, parsed.database or "")


def refuse_shared_database(sandbox_url: str, application_url: str) -> None:
    if _database_identity(sandbox_url) == _database_identity(application_url):
        raise ValueError("evaluation_sandbox_matches_application_database")


def _page_texts(case: SequenceCase, dataset_dir: Path) -> dict[str, list[str]]:
    from io import BytesIO

    from app.parsing.pdfplumber_adapter import parse_pdf

    result = {}
    for doc in case.documents:
        source = (dataset_dir / doc.source_path).resolve()
        parsed = parse_pdf(BytesIO(source.read_bytes()), expected_sha256=doc.sha256)
        result[doc.document_id] = [page.text for page in parsed.pages]
    return result


def _selected(dataset, case_ids, include_held_out):
    ids = set(case_ids)
    if len(ids) != len(case_ids):
        raise ValueError("duplicate_case_id")
    known = {case.case_id for case in dataset.cases}
    if ids - known:
        raise ValueError("unknown_case_id")
    return [
        case
        for case in dataset.cases
        if (not ids or case.case_id in ids) and (include_held_out or case.split != "held_out")
    ]


def run_end_to_end(
    dataset: SequenceDataset,
    dataset_path: Path,
    *,
    case_ids: tuple[str, ...] = (),
    include_held_out: bool = False,
    live: bool = False,
    baseline_provider=None,
    extraction_provider_factory=None,
    conditions: tuple[str, ...] = DEFAULT_CONDITIONS,
    sandbox_url: str | None = None,
    sandbox_storage_root: Path | None = None,
    pricing: dict | None = None,
    max_requests: int = 0,
) -> dict:
    selected = _selected(dataset, case_ids, include_held_out)
    valid_conditions = set(DEFAULT_CONDITIONS) | {"tenderdiff_human_reviewer"}
    if (
        not conditions
        or len(set(conditions)) != len(conditions)
        or set(conditions) - valid_conditions
    ):
        raise ValueError("invalid_end_to_end_condition")
    price = validate_pricing(pricing)
    doc_count = sum(len(case.documents) for case in selected)
    planned_requests = len(selected) + (
        doc_count if any(c != "tenderdiff_human_reviewer" for c in conditions) else 0
    )
    if live and max_requests < planned_requests:
        raise ValueError("request_limit_exceeded")
    if live and any(
        case.cohort == "real_world"
        and (case.annotation.status != "human_reviewed" or case.annotation.coverage != "full")
        for case in selected
    ):
        raise ValueError("real_world_annotations_not_reviewed_or_partial")

    run_id = str(uuid4())
    root = dataset_path.parent
    baseline_settings = BaselineSettings()
    llm_settings = LLMSettings()
    if not live:
        baseline_path = root / "scripted-predictions" / "baseline.json"
        baseline_provider = ScriptedBaselineProvider.from_file(baseline_path)
    elif baseline_provider is None:
        baseline_provider = OpenAIBaselineProvider(baseline_settings)
    if live and extraction_provider_factory is None:

        def extraction_provider_factory():
            return OpenAIExtractionProvider(llm_settings)

    app_url = str(get_database_settings().url)
    sandbox_url = sandbox_url or os.environ.get("EVALUATION_DATABASE_URL")
    if not sandbox_url:
        raise ValueError("EVALUATION_DATABASE_URL_required")
    refuse_shared_database(sandbox_url, app_url)
    storage_root = sandbox_storage_root or Path(
        os.environ.get("EVALUATION_STORAGE_ROOT", ".local/evaluation/sandbox-storage")
    )
    storage_root.mkdir(parents=True, exist_ok=True)
    engine = create_engine(sandbox_url, pool_pre_ping=True)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)

    records = []
    scores = []
    extraction_provider_kind = None
    try:
        for case in selected:
            if isinstance(baseline_provider, ScriptedBaselineProvider):
                baseline_provider.case_id = case.case_id
            baseline_prediction, baseline_execution = run_baseline_case(
                case, root, baseline_provider
            )
            page_texts = _page_texts(case, root)
            baseline_score = score_case(case, baseline_prediction, page_texts)
            records.append(
                {
                    "case_id": case.case_id,
                    "cohort": case.cohort,
                    "split": case.split,
                    "method": "llm_only_baseline",
                    "condition": "baseline_unassisted",
                    "prediction": baseline_prediction.model_dump(mode="json"),
                    "execution": baseline_execution,
                    "score": baseline_score,
                }
            )
            scores.append(baseline_score)

            extraction_cache = None
            for condition in conditions:
                if condition == "tenderdiff_human_reviewer":
                    record = {
                        "status": "unavailable",
                        "reason": "human review is not executable in this milestone",
                    }
                    prediction = MethodCasePrediction(
                        case_id=case.case_id,
                        method="tenderdiff",
                        condition=condition,
                        execution="failed",
                        failure_category="condition_unavailable",
                        states=tuple(None for _ in case.documents),
                    )
                    records.append(
                        {
                            "case_id": case.case_id,
                            "cohort": case.cohort,
                            "split": case.split,
                            "method": "tenderdiff",
                            "condition": condition,
                            "prediction": prediction.model_dump(mode="json"),
                            "execution": record,
                            "score": None,
                        }
                    )
                    continue
                if extraction_cache is None:
                    if live:
                        provider = RecordingExtractionProvider(extraction_provider_factory())
                    else:
                        provider = ScriptedExtractionProvider(tenderdiff_outputs(case, root))
                    extraction_provider_kind = getattr(provider, "provider_kind", "scripted_fake")
                else:
                    provider = RecordedExtractionProvider(extraction_cache)
                prediction, execution = run_tenderdiff_case(
                    case,
                    root,
                    condition=condition,
                    sandbox_factory=factory,
                    sandbox_storage=_local_blob_storage(storage_root),
                    provider=provider,
                    run_id=run_id,
                    reviewer_inputs={"case": case}
                    if condition == "tenderdiff_oracle_reviewer"
                    else None,
                )
                if extraction_cache is None:
                    extraction_cache = provider.recorded
                else:
                    execution["extraction_reused"] = True
                score = score_case(case, prediction, page_texts)
                records.append(
                    {
                        "case_id": case.case_id,
                        "cohort": case.cohort,
                        "split": case.split,
                        "method": "tenderdiff",
                        "condition": condition,
                        "prediction": prediction.model_dump(mode="json"),
                        "execution": execution,
                        "score": score,
                    }
                )
                scores.append(score)
    finally:
        engine.dispose()

    cost_records = []
    for row in records:
        execution = row["execution"]
        usage = []
        if execution.get("tokens"):
            tokens = execution["tokens"]
            usage.append(
                {
                    "requested_model": execution.get("requested_model"),
                    "returned_model": execution.get("returned_model"),
                    "input_tokens": tokens.get("input"),
                    "output_tokens": tokens.get("output"),
                    "cached_input_tokens": None,
                }
            )
        for response in (
            execution.get("responses", []) if not execution.get("extraction_reused") else []
        ):
            if response.get("method") != "POST" or not response.get("path", "").endswith(
                "/extraction-runs"
            ):
                continue
            result = response.get("response", {})
            usage.append(
                {
                    "requested_model": result.get("requested_model"),
                    "returned_model": result.get("returned_model"),
                    "input_tokens": result.get("input_tokens"),
                    "output_tokens": result.get("output_tokens"),
                    "cached_input_tokens": result.get("cached_input_tokens"),
                }
            )
        row["estimated_cost"] = (
            estimate_cost(usage, price)
            if usage
            else {
                "value": None,
                "currency": price["currency"] if price else None,
                "basis": None,
                "unknown_reason": "usage_unknown",
            }
        )
        cost_records.extend(usage)
    conditions_artifact = {
        "baseline_unassisted": {"method": "llm_only_baseline", "reviewer": None},
        "tenderdiff_policy_reviewer": {
            "method": "tenderdiff",
            "reviewer_version": "policy-reviewer-v2",
            "label": "simulated evaluation policy, not a product feature",
        },
        "tenderdiff_oracle_reviewer": {
            "method": "tenderdiff",
            "reviewer_version": "oracle-reviewer-v1",
            "label": "oracle-assisted upper bound; not system performance",
        },
        "tenderdiff_human_reviewer": {"method": "tenderdiff", "status": "unavailable"},
    }
    limitations = [
        "V9: amendments target requirements only; metadata facts cannot be amended.",
        "V10: Only normalized-scalar-equality-v1 on value-only quotes can be deterministically "
        "supported; under human-review-readiness-v3, sentence-length quotes for normalized "
        "scalars are eligible only for explicit human judgment. Amendment proposals remain "
        "outside semantic verification scope.",
        "human-review-readiness-v3 allows eligible_for_human_decision via "
        "supported_unique_evidence, source_matched_text_requires_human_judgment, or "
        "source_matched_scalar_requires_human_judgment; the latter two establish unique source "
        "presence only, not correctness, and require explicit human judgment. No genuine human "
        "decisions are recorded; tenderdiff_human_reviewer is unavailable.",
        "policy-reviewer-v2 is a simulated evaluation policy, not a human reviewer or product "
        "feature; it accepts only supported_unique_evidence originals and defers candidates "
        "requiring human judgment, so it may accept nothing on sentence-quote data.",
        "The oracle reviewer may accept textual-eligible ground-truth-aligned items as an "
        "oracle-assisted upper bound, not system performance; results are not comparable "
        "across policy versions unless those versions are recorded.",
        "Issue matching depends on annotation keys; true negatives are undefined.",
        "Scripted fake runs validate plumbing and are not model results." if not live else "",
    ]
    baseline_provider_kind = getattr(
        baseline_provider, "provider_kind", "scripted_fake" if not live else "openai"
    )
    provider_kind = "scripted_fake" if not live else baseline_provider_kind
    if live and extraction_provider_kind not in (None, baseline_provider_kind):
        provider_kind = {
            "baseline": baseline_provider_kind,
            "tenderdiff_extraction": extraction_provider_kind,
        }
    return {
        "schema_version": "1",
        "run_id": run_id,
        "mode": "end_to_end",
        "created_at": datetime.now(UTC).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "id": dataset.dataset_id,
            "version": dataset.dataset_version,
            "schema_version": dataset.dataset_schema_version,
            "fingerprint": dataset_fingerprint(dataset),
        },
        "protocol_version": "phase-9-protocol-v1",
        "scoring_version": SCORING_VERSION,
        "repository": repository_metadata(),
        "provider_kind": provider_kind,
        "extraction_reuse": {
            "enabled": True,
            "scope": "same recorded per-document outputs replayed across reviewer conditions",
        },
        "conditions": {
            key: conditions_artifact[key] for key in ("baseline_unassisted", *conditions)
        },
        "selected_cases": [
            {
                "case_id": c.case_id,
                "cohort": c.cohort,
                "split": c.split,
                "annotation": c.annotation.model_dump(mode="json"),
                "provenance": c.provenance,
                "documents": [d.document_id for d in c.documents],
                "source_documents": [
                    {"document_id": d.document_id, "source_sha256": d.sha256} for d in c.documents
                ],
            }
            for c in selected
        ],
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
        "methods": {
            "llm_only_baseline": {
                "prompt_version": BASELINE_PROMPT_VERSION,
                "prompt_fingerprint": baseline_prompt_fingerprint(),
                "schema_fingerprint": baseline_schema_fingerprint(),
            },
            "tenderdiff": {
                "extraction_prompt_version": PROMPT_VERSION,
                "extraction_prompt_fingerprints": {
                    strategy: prompt_fingerprint(strategy) for strategy in ("native_pdf",)
                },
                "contract_fingerprint": CONTRACT_FINGERPRINT,
                "provider_schema_fingerprint": provider_schema_fingerprint(),
            },
        },
        "records": records,
        "aggregates": aggregate(scores, selected),
        "estimated_cost": estimate_cost(cost_records, price)
        if cost_records
        else {
            "value": None,
            "currency": price["currency"] if price else None,
            "basis": None,
            "unknown_reason": "usage_unknown",
        },
        "pricing": price,
        "planned_requests": planned_requests,
        "limitations": [item for item in limitations if item],
    }


def _local_blob_storage(root: Path):
    from app.documents.storage import LocalBlobStorage

    return LocalBlobStorage(root)


def run_end_to_end_path(path: Path, **kwargs) -> dict:
    return run_end_to_end(load_sequence_dataset(path), path, **kwargs)
