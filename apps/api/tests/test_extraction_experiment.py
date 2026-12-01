import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.extraction.evaluation import EvaluationDataset, load_dataset
from app.extraction.experiment import (
    ExperimentError,
    prepare_input,
    prompt,
    prompt_fingerprint,
    run_experiment,
    serialize_parsed_document,
)
from app.extraction.models import OriginalDocumentExtraction
from app.extraction.provider import ExtractionResult, FakeExtractionProvider
from app.parsing.config import ParsingConfig
from app.parsing.pdfplumber_adapter import parse_pdf

DATASET = Path(__file__).parents[1] / "evaluation/synthetic-v1/dataset.json"
PDF_DATASET = Path(__file__).parents[1] / "evaluation/synthetic-v1/dataset-pdf-v1.json"


def test_input_strategies_keep_source_identity_and_parsed_serialization_is_stable(
    pdf_factory, tmp_path
) -> None:
    content = pdf_factory(text="Deadline: 2027-01-01")
    digest = hashlib.sha256(content).hexdigest()
    native, native_parse = prepare_input("native_pdf", content, digest, "source.pdf")
    parsed, metadata = prepare_input("parsed_document", content, digest, "source.pdf")
    document = parse_pdf(__import__("io").BytesIO(content))
    assert native.content == content
    assert native_parse is None
    assert metadata["metadata"]["configuration_fingerprint"] == ParsingConfig().fingerprint()
    assert parsed.text == serialize_parsed_document(document)
    assert parsed.text == serialize_parsed_document(document)
    assert '"physical_page":1' in parsed.text
    table_content = pdf_factory(ruled_table=True, empty_table_cell=True)
    table_document = parse_pdf(__import__("io").BytesIO(table_content))
    table_text = serialize_parsed_document(table_document)
    table = json.loads(table_text)["pages"][0]["tables"][0]
    assert table["table_index"] == 1
    cells = {(cell["row"], cell["column"]): cell for cell in table["cells"]}
    assert cells[(1, 1)]["text"] == "Criterion"
    assert cells[(1, 2)]["text"] == "Score"
    assert cells[(2, 1)]["text"] == "Quality"
    assert cells[(2, 2)]["status"] == "empty"
    assert cells[(2, 2)]["text"] == ""
    with pytest.raises(ExperimentError, match="source_integrity_failure"):
        prepare_input("native_pdf", content, "0" * 64, "source.pdf")


def test_pdf_dataset_is_prepared_identically_for_both_strategies() -> None:
    from app.extraction.experiment import _read_source

    dataset = load_dataset(PDF_DATASET)
    case = dataset.cases[0]
    content = _read_source(PDF_DATASET, case.source_document)
    native, native_parse = prepare_input(
        "native_pdf", content, case.source_sha256, case.source_document
    )
    parsed, parsed_metadata = prepare_input(
        "parsed_document", content, case.source_sha256, case.source_document
    )
    assert native.content is content
    assert native_parse is None
    assert parsed.text
    assert json.loads(parsed.text)["source_sha256"] == case.source_sha256
    assert case.source_sha256 == hashlib.sha256(native.content).hexdigest()
    assert case.source_sha256 == json.loads(parsed.text)["source_sha256"]


def test_missing_local_real_world_pdf_is_rejected(tmp_path) -> None:
    from app.extraction.experiment import _read_source

    with pytest.raises(ExperimentError, match="source_unavailable"):
        _read_source(tmp_path / "dataset.json", "original.pdf")


def test_image_only_page_is_explicit_and_does_not_gain_ocr_text(pdf_factory) -> None:
    content = pdf_factory(image_only=True)
    document = parse_pdf(__import__("io").BytesIO(content))
    serialized = serialize_parsed_document(document)
    assert '"canonical_text":""' in serialized
    assert '"ocr_assessment":"likely_required"' in serialized
    assert '"text_available":false' in serialized


def test_prompts_share_semantic_instructions_and_ground_truth_is_not_in_input(
    pdf_factory, tmp_path
) -> None:
    content = pdf_factory(text="Public deadline: 2027-01-01")
    digest = hashlib.sha256(content).hexdigest()
    native, _ = prepare_input("native_pdf", content, digest, "source.pdf")
    parsed, _ = prepare_input("parsed_document", content, digest, "source.pdf")
    assert "Extract procurement information supported" in prompt("native_pdf")
    assert "Extract procurement information supported" in prompt("parsed_document")
    assert prompt_fingerprint("native_pdf") != prompt_fingerprint("parsed_document")
    assert "human annotation secret" not in native.content.decode("latin-1")
    assert "human annotation secret" not in parsed.text


def test_offline_runner_records_paired_outputs_and_metrics_without_live_calls(
    pdf_factory, tmp_path
) -> None:
    dataset = load_dataset(DATASET)
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_factory(text="synthetic source"))
    case = dataset.cases[0].model_copy(
        update={
            "source_document": source.name,
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
    )
    selected = EvaluationDataset.model_validate({**dataset.model_dump(), "cases": (case,)})
    result = run_experiment(
        selected,
        tmp_path / "dataset.json",
        FakeExtractionProvider(OriginalDocumentExtraction()),
        strategies=("native_pdf", "parsed_document"),
    )
    assert result["attempted_requests"] == 0
    assert result["aggregate"]["native_pdf"]["succeeded"] == 1
    assert result["aggregate"]["parsed_document"]["succeeded"] == 1
    assert result["aggregate"]["native_pdf"]["f1"] == 0
    assert {record["outcome"] for record in result["records"]} == {"succeeded"}
    changed_expected = case.model_copy(
        update={
            "expected": {
                **case.expected,
                "metadata": [{**case.expected["metadata"][0], "extracted_value": "private answer"}],
            }
        }
    )
    changed = EvaluationDataset.model_validate(
        {**selected.model_dump(), "cases": (changed_expected,)}
    )
    changed_result = run_experiment(
        changed,
        tmp_path / "dataset.json",
        FakeExtractionProvider(OriginalDocumentExtraction()),
        strategies=("native_pdf", "parsed_document"),
    )
    assert [r["input_fingerprint"] for r in changed_result["records"]] == [
        r["input_fingerprint"] for r in result["records"]
    ]


def test_runner_records_cached_and_reasoning_token_usage() -> None:
    dataset = load_dataset(PDF_DATASET)
    fake = FakeExtractionProvider(OriginalDocumentExtraction())

    class UsageProvider:
        def extract(self, request):
            result = fake.extract(request)
            return ExtractionResult(
                output=result.output,
                metadata=replace(result.metadata, cached_input_tokens=7, reasoning_tokens=11),
            )

    result = run_experiment(
        dataset,
        PDF_DATASET,
        UsageProvider(),
        strategies=("native_pdf", "parsed_document"),
        case_ids=(dataset.cases[0].case_id,),
        max_requests=2,
        live=True,
    )

    assert [record["cached_input_tokens"] for record in result["records"]] == [7, 7]
    assert [record["reasoning_tokens"] for record in result["records"]] == [11, 11]
    assert result["aggregate"]["native_pdf"]["cached_input_tokens"] == 7
    assert result["aggregate"]["native_pdf"]["reasoning_tokens"] == 11


def test_live_mode_requires_request_ceiling_and_rejects_over_limit(tmp_path) -> None:
    dataset = load_dataset(DATASET)
    provider = FakeExtractionProvider(OriginalDocumentExtraction())
    with pytest.raises(ExperimentError, match="requires_request_limit"):
        run_experiment(dataset, DATASET, provider, strategies=("native_pdf",), live=True)
    with pytest.raises(ExperimentError, match="request_limit_exceeded"):
        run_experiment(
            dataset, DATASET, provider, strategies=("native_pdf",), max_requests=1, live=True
        )


def test_unreviewed_real_world_annotations_cannot_run_live() -> None:
    dataset = load_dataset(DATASET)
    case = dataset.cases[0].model_copy(
        update={"cohort": "real_world", "annotation_reviewed": False}
    )
    real_world = EvaluationDataset.model_validate({**dataset.model_dump(), "cases": (case,)})
    with pytest.raises(ExperimentError, match="real_world_annotations_not_reviewed_or_partial"):
        run_experiment(
            real_world,
            DATASET,
            FakeExtractionProvider(OriginalDocumentExtraction()),
            strategies=("native_pdf", "parsed_document"),
            case_ids=(case.case_id,),
            max_requests=2,
            live=True,
        )


def test_provider_configuration_failure_is_recorded_without_inference() -> None:
    dataset = load_dataset(DATASET)
    result = run_experiment(
        dataset,
        DATASET,
        None,
        strategies=("native_pdf",),
        case_ids=(dataset.cases[0].case_id,),
        max_requests=1,
        live=True,
        preflight_failure="api_key_required",
    )
    assert result["attempted_requests"] == 0
    assert result["live_provider_requests_planned"] == 0
    assert result["records"][0]["failure"] == "api_key_required"
    aggregate = result["aggregate"]["native_pdf"]
    assert aggregate["precision"] is None
    assert aggregate["recall"] is None
    assert aggregate["f1"] is None


def test_experiment_stops_after_authentication_failure() -> None:
    dataset = load_dataset(PDF_DATASET)

    class FailingProvider:
        calls = 0

        def extract(self, request):
            self.calls += 1
            from app.extraction.provider import ExtractionProviderError

            raise ExtractionProviderError("authentication_failed")

    provider = FailingProvider()
    result = run_experiment(
        dataset,
        PDF_DATASET,
        provider,
        strategies=("native_pdf",),
        case_ids=(dataset.cases[0].case_id, dataset.cases[1].case_id),
        max_requests=2,
        live=True,
    )
    assert provider.calls == result["attempted_requests"] == 1
    assert [item["outcome"] for item in result["records"]] == ["failed", "not_attempted"]
    assert result["records"][0]["failure_stage"] == "provider_request"


def test_output_parent_is_created_before_cli_execution(tmp_path, monkeypatch) -> None:
    from app.extraction import experiment

    output = tmp_path / "fresh" / "results.json"
    run_experiment = experiment.run_experiment

    def assert_ready(*args, **kwargs):
        assert output.parent.is_dir()
        return run_experiment(*args, **kwargs)

    monkeypatch.setattr("sys.argv", ["experiment", str(DATASET), "--output", str(output)])
    monkeypatch.setattr(experiment, "run_experiment", assert_ready)
    experiment.main()
    assert output.is_file()
