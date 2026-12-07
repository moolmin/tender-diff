import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.evaluation import __main__ as evaluation_cli
from app.evaluation.cost import estimate_cost
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.extraction_mode import project_document, run_extraction_mode
from app.extraction.instructions import PROMPT_VERSION, prompt_fingerprint
from app.extraction.provider import FakeExtractionProvider

DATA = Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1"


def _dataset():
    return load_sequence_dataset(DATA / "dataset.json")


def test_projection_and_scripted_scores_for_both_strategies():
    dataset = _dataset()
    case = next(item for item in dataset.cases if item.case_id == "deadline-shift")
    document = case.documents[0]
    projection = project_document(case, document)
    assert projection.case_id == "deadline-shift--original"
    assert projection.cohort == "synthetic"
    assert projection.expected == document.expected_extraction
    result = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf", "parsed_document"),
        case_ids=(case.case_id,),
    )
    scores = {
        row["strategy"]: row["phase9_score"]
        for row in result["records"]
        if row["case_id"] == projection.case_id
    }
    assert scores["native_pdf"]["f1"] == 1.0
    assert scores["parsed_document"]["f1"] == 1.0
    assert result["strategies"]["native_pdf"]["prompt_version"] == PROMPT_VERSION
    assert result["strategies"]["native_pdf"]["prompt_fingerprint"] == prompt_fingerprint(
        "native_pdf"
    )
    assert result["paired"]["documents"]


def test_held_out_is_excluded_by_default_and_opted_in():
    dataset = _dataset()
    held_out = next(item for item in dataset.cases if item.split == "held_out")
    default = run_extraction_mode(dataset, DATA / "dataset.json", strategies=("native_pdf",))
    included = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(held_out.case_id,),
        include_held_out=True,
    )
    assert held_out.case_id not in {case["case_id"] for case in default["selected_cases"]}
    assert included["selected_cases"][0]["case_id"] == held_out.case_id
    assert included["include_held_out"] is True


def test_missing_scripted_predictions_fail_but_remain_in_all_cases():
    dataset = _dataset()
    case = dataset.cases[0]
    result = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
        scripted={},
    )
    assert all(row["failure"] == "scripted_prediction_missing" for row in result["records"])
    group = result["aggregates"]["native_pdf"]["synthetic_regression"]["development"]
    assert group["scored"]["case_count"] == 0
    assert group["all_cases"]["case_count"] == len(case.documents)
    assert group["all_cases"]["execution_coverage"]["value"] == 0


def test_failed_document_keeps_expected_recall_denominator_and_micro_f1_basis():
    dataset = _dataset()
    case = next(item for item in dataset.cases if item.case_id == "deadline-shift")
    scripted = json.loads((DATA / "scripted-predictions" / "extraction.json").read_text())
    scripted[case.case_id].pop("amendment-1")
    result = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
        scripted=scripted,
    )
    group = result["aggregates"]["native_pdf"]["synthetic_regression"]["development"]
    all_cases = group["all_cases"]["metrics"]
    successful = next(row for row in result["records"] if row["outcome"] == "succeeded")
    expected_count = sum(
        len(successful_case.expected_extraction.get(field, []))
        for successful_case in case.documents
        for field in ("metadata", "requirements", "instructions")
    )
    recall = all_cases["recall"]["micro"]
    precision = all_cases["precision"]["micro"]
    assert recall["denominator"] == expected_count
    assert recall["numerator"] == successful["phase9_score"]["recall"].numerator
    assert precision["denominator"] == len(
        successful["prediction"].get("metadata", [])
        + successful["prediction"].get("requirements", [])
        + successful["prediction"].get("instructions", [])
    )
    f1 = all_cases["f1"]["micro"]
    assert f1["value"] == pytest.approx(
        2 * precision["value"] * recall["value"] / (precision["value"] + recall["value"])
    )
    assert f1["precision"] == precision
    assert f1["recall"] == recall
    assert all_cases["f1"]["macro"]["value"] == successful["phase9_score"]["f1"]
    assert all_cases["f1"]["macro"]["contributing_case_count"] == 1


def test_failed_document_with_no_expected_or_predicted_items_has_undefined_f1():
    dataset = _dataset()
    case = dataset.cases[0]
    document = case.documents[0].model_copy(
        update={
            "expected_extraction": {
                "document_kind": "original",
                "metadata": [],
                "requirements": [],
                "instructions": [],
            }
        }
    )
    empty_case = case.model_copy(update={"documents": (document,)})
    result = run_extraction_mode(
        dataset.model_copy(update={"cases": (empty_case,)}),
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
        scripted={},
    )
    metrics = result["aggregates"]["native_pdf"]["synthetic_regression"]["development"]
    assert metrics["all_cases"]["metrics"]["f1"]["micro"]["value"] is None
    assert metrics["all_cases"]["metrics"]["f1"]["macro"]["value"] is None
    assert metrics["all_cases"]["metrics"]["f1"]["macro"]["contributing_case_count"] == 0


def test_missing_expected_extraction_is_unscored():
    dataset = _dataset()
    case = dataset.cases[0]
    documents = (case.documents[0].model_copy(update={"expected_extraction": None}),)
    partial_case = case.model_copy(
        update={
            "documents": documents,
            "expected_states": (case.expected_states[0],),
            "expected_operations": (),
            "annotation": case.annotation.model_copy(update={"coverage": "partial"}),
        }
    )
    partial_dataset = dataset.model_copy(update={"cases": (partial_case,)})
    result = run_extraction_mode(
        partial_dataset,
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
    )
    record = result["records"][0]
    assert record["outcome"] == "succeeded"
    assert record["phase9_score"] is None
    assert record["phase9_score_status"] == "expected_extraction_unannotated"


def test_preparation_failure_does_not_count_provider_call(monkeypatch):
    from app.extraction import experiment

    class NeverCalled:
        called = False

        def extract(self, request):
            self.called = True
            raise AssertionError("provider must not be called")

    def fail_prepare(*args, **kwargs):
        raise experiment.ExperimentError("parsing_failure")

    monkeypatch.setattr(experiment, "prepare_input", fail_prepare)
    dataset = _dataset()
    case = dataset.cases[0]
    provider = NeverCalled()
    result = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("parsed_document",),
        case_ids=(case.case_id,),
        live=True,
        provider=provider,
        provider_kind="openai",
        max_requests=2,
    )
    assert not provider.called
    assert all(record["provider_calls"] == 0 for record in result["records"])
    assert all(record["parsing_duration_seconds"] is None for record in result["records"])


def test_live_request_ceiling_rejects_before_provider_call():
    class NeverCall:
        called = False

        def extract(self, request):
            self.called = True
            raise AssertionError("provider must not be called")

    dataset = _dataset()
    provider = NeverCall()
    case = dataset.cases[0]
    with pytest.raises(ValueError, match="request_limit_exceeded"):
        run_extraction_mode(
            dataset,
            DATA / "dataset.json",
            strategies=("native_pdf", "parsed_document"),
            case_ids=(case.case_id,),
            live=True,
            provider=provider,
            max_requests=len(case.documents) * 2 - 1,
        )
    assert not provider.called


def test_live_provider_kind_is_required_before_provider_call():
    from app.extraction.experiment import ExperimentError

    class MissingProviderKind:
        called = False

        def extract(self, request):
            self.called = True
            raise AssertionError("provider must not be called")

    dataset = _dataset()
    case = dataset.cases[0]
    provider = MissingProviderKind()
    with pytest.raises(ExperimentError, match="provider_kind_required"):
        run_extraction_mode(
            dataset,
            DATA / "dataset.json",
            strategies=("native_pdf",),
            case_ids=(case.case_id,),
            live=True,
            provider=provider,
            max_requests=len(case.documents),
        )
    assert not provider.called


def test_live_real_world_gate_and_expected_annotation_leakage():
    dataset = _dataset()
    case = dataset.cases[0]
    scripted = json.loads((DATA / "scripted-predictions" / "extraction.json").read_text())
    requests = []

    class CaptureProvider:
        provider_kind = "scripted_fake"

        def extract(self, request):
            requests.append(request)
            output = scripted[case.case_id]["original"]
            from pydantic import TypeAdapter

            from app.extraction.models import ExtractionOutput

            return FakeExtractionProvider(
                TypeAdapter(ExtractionOutput).validate_python(output, strict=False)
            ).extract(request)

    result = run_extraction_mode(
        dataset,
        DATA / "dataset.json",
        strategies=("native_pdf",),
        case_ids=(case.case_id,),
        live=True,
        provider=CaptureProvider(),
        max_requests=2,
    )
    body = repr(requests)
    private_strings = [case.annotation.notes]
    private_strings.extend(
        alias for state in case.expected_states for item in state for alias in item.aliases
    )
    assert all(value not in body for value in private_strings if value)
    assert result["provider_kind"] == "scripted_fake"

    real_world_case = case.model_copy(update={"cohort": "real_world"})
    gated_dataset = dataset.model_copy(update={"cases": (real_world_case, *dataset.cases[1:])})

    class NeverCall:
        called = False

        def extract(self, request):
            self.called = True
            raise AssertionError("provider must not be called")

    gated_provider = NeverCall()
    with pytest.raises(ValueError, match="real_world_annotations_not_reviewed_or_partial"):
        run_extraction_mode(
            gated_dataset,
            DATA / "dataset.json",
            strategies=("native_pdf",),
            case_ids=(case.case_id,),
            live=True,
            provider=gated_provider,
            max_requests=2,
        )
    assert not gated_provider.called


def test_cost_requires_complete_usage_and_prices_cached_tokens_separately():
    pricing = {
        "source": "test rates",
        "retrieved_at": "2026-12-06",
        "currency": "USD",
        "models": {
            "m": {"input_per_million": 2, "cached_input_per_million": 1, "output_per_million": 4}
        },
    }
    assert estimate_cost([], None)["value"] is None
    record = {
        "requested_model": "m",
        "input_tokens": 1_000_000,
        "cached_input_tokens": 250_000,
        "output_tokens": 500_000,
    }
    assert estimate_cost([record], pricing)["value"] == pytest.approx(3.75)
    assert estimate_cost([record, {**record, "output_tokens": None}], pricing)["value"] is None


def test_held_out_dry_run_reports_dirty_tree_without_blocking_execution(
    monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(
        evaluation_cli.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=" M dirty\n"),
    )
    common = [
        "run",
        "--mode",
        "extraction",
        str(DATA / "dataset.json"),
        "--include-held-out",
        "--output",
        str(tmp_path / "out.json"),
    ]
    monkeypatch.setattr(sys, "argv", ["evaluation", *common, "--dry-run"])
    evaluation_cli.main()
    plan = json.loads(capsys.readouterr().out)
    assert plan["live_prerequisites"]["clean_tree"] is False
    assert plan["prompt_version"] == PROMPT_VERSION
    assert plan["prompt_fingerprints"]["native_pdf"] == prompt_fingerprint("native_pdf")

    monkeypatch.setattr(sys, "argv", ["evaluation", *common])
    with pytest.raises(SystemExit) as error:
        evaluation_cli.main()
    assert error.value.code == 2
