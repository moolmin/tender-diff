import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.extraction.evaluation import EVALUATOR_REVISION, EvaluationDataset, load_dataset
from app.extraction.experiment import (
    PROMPT_VERSION,
    PROVIDER_SCHEMA_FINGERPRINT,
    ExperimentError,
    prepare_input,
    prompt,
    prompt_fingerprint,
    run_experiment,
    serialize_parsed_document,
)
from app.extraction.instructions import CONTRACT_FINGERPRINT
from app.extraction.models import OriginalDocumentExtraction
from app.extraction.provider import (
    ExtractionMetadata,
    ExtractionOutputError,
    ExtractionResult,
    FakeExtractionProvider,
)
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


def test_versioned_shared_prompt_spells_out_contract_state_rules() -> None:
    native = prompt("native_pdf")
    parsed = prompt("parsed_document")
    shared = native.split("\n\n", 1)[0]
    assert PROMPT_VERSION == "procurement-extraction-v4"
    assert parsed.startswith(shared)
    assert "explicitly_absent only when it states" in shared
    assert "extracted_value" in shared and "null" in shared
    assert "explain the uncertainty in issue" in shared
    assert "previous_value is optional" in shared
    assert "proposals and amendment instructions only" in shared
    assert len(PROVIDER_SCHEMA_FINGERPRINT) == 64


def test_prompt_versions_preserve_v2_and_contract_fingerprints() -> None:
    assert prompt_fingerprint("native_pdf", version="procurement-extraction-v2") == (
        "fd80f7349c491166b55c0461c8f4eba54aaba22fbb4536e397e21f928813d590"
    )
    assert prompt_fingerprint("parsed_document", version="procurement-extraction-v2") == (
        "29933a2a30efb9dfd436884e72b75af42c06e4fc88cb0635429f3ec852dc70ba"
    )
    assert CONTRACT_FINGERPRINT == (
        "13f8bc9feaf5f1e97830b6b9b1264af75db5f31ddcc41479f7bcdee11850232f"
    )
    # v3 stays addressable byte-for-byte for runs recorded under it.
    assert prompt_fingerprint("native_pdf", version="procurement-extraction-v3") == (
        "9bbe5c86982442852c54442203ff016b8baed59176ba78395dba93cd05d0a245"
    )
    assert prompt_fingerprint("parsed_document", version="procurement-extraction-v3") == (
        "4160b8dbe9e9a2df0b380cd5e50b4d528fc255a31f146392585b846685c5a9f6"
    )
    for strategy in ("native_pdf", "parsed_document"):
        for earlier in ("procurement-extraction-v2", "procurement-extraction-v3"):
            assert prompt_fingerprint(strategy) != prompt_fingerprint(strategy, version=earlier)


@pytest.mark.parametrize("strategy", ["native_pdf", "parsed_document"])
def test_v3_prompt_requires_contiguous_grounded_quotes(strategy: str) -> None:
    shared = prompt(strategy).split("\n\n", 1)[0]
    assert "contiguous, verbatim excerpt" in shared
    assert "Never paraphrase" in shared and "ellipses" in shared
    assert "separate table cells, columns" in shared
    assert "separate evidence item for each source location" in shared
    assert "leave quote and target_quote null" in shared
    assert "insufficient_context or ambiguous" in shared


@pytest.mark.parametrize("strategy", ["native_pdf", "parsed_document"])
def test_v4_prompt_extends_repeated_values_only_with_same_line_text(strategy: str) -> None:
    shared = prompt(strategy).split("\n\n", 1)[0]
    v3 = prompt(strategy, version="procurement-extraction-v3").split("\n\n", 1)[0]
    assert "occurs only once on its page" in shared
    assert "adjacent text on the same line" in shared
    assert "only within one contiguous run of source text" in shared
    assert "never skip text or reach across lines, separate table cells, or columns" in shared
    # Every other v3 grounding rule is kept.
    assert "separate table cells, columns" in shared
    assert "occurs only once on its page" not in v3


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
    assert result["schema_version"] == "2"
    assert result["evaluator_revision"] == EVALUATOR_REVISION
    assert result["provider_schema_fingerprint"] == PROVIDER_SCHEMA_FINGERPRINT
    assert result["aggregate"]["native_pdf"]["succeeded"] == 1
    assert result["aggregate"]["parsed_document"]["succeeded"] == 1
    assert result["aggregate"]["native_pdf"]["f1"] == 0
    assert {record["outcome"] for record in result["records"]} == {"succeeded"}
    assert all(
        record["provider_schema_fingerprint"] == PROVIDER_SCHEMA_FINGERPRINT
        for record in result["records"]
    )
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


def test_runner_artifact_uses_current_evaluator_revision() -> None:
    dataset = load_dataset(PDF_DATASET)
    result = run_experiment(
        dataset,
        PDF_DATASET,
        FakeExtractionProvider(OriginalDocumentExtraction()),
        strategies=("native_pdf",),
        case_ids=(dataset.cases[0].case_id,),
    )

    assert result["evaluator_revision"] == EVALUATOR_REVISION == "evaluation-v3"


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


def test_runner_preserves_provider_metadata_when_contract_conversion_fails() -> None:
    dataset = load_dataset(PDF_DATASET)
    metadata = ExtractionMetadata(
        provider="openai",
        requested_model="gpt-6.1-terra",
        actual_model="gpt-6.1-terra",
        response_id="resp_test",
        request_id="req_test",
        input_tokens=19,
        output_tokens=7,
        cached_input_tokens=3,
        reasoning_tokens=2,
        total_tokens=26,
        duration_seconds=1.25,
        outcome="completed",
        request_timeout_seconds=120,
        retry_limit=0,
        max_output_tokens=8192,
        input_size_bytes=100,
        max_input_size_bytes=25 * 1024 * 1024,
    )

    class FailingProvider:
        def extract(self, request):
            raise ExtractionOutputError(
                "cross_field_validation",
                [{"code": "candidate_status_value_invariant", "path": ["original"]}],
                metadata=metadata,
            )

    result = run_experiment(
        dataset,
        PDF_DATASET,
        FailingProvider(),
        strategies=("native_pdf",),
        case_ids=(dataset.cases[0].case_id,),
        max_requests=1,
        live=True,
    )
    record = result["records"][0]
    assert record["outcome"] == "failed"
    assert record["provider_execution_outcome"] == "completed"
    assert record["requested_model"] == record["returned_model"] == "gpt-6.1-terra"
    assert record["response_id"] == "resp_test"
    assert record["request_id"] == "req_test"
    assert record["provider_duration_seconds"] == 1.25
    assert record["input_tokens"] == 19
    assert record["cached_input_tokens"] == 3
    assert record["output_tokens"] == 7
    assert record["reasoning_tokens"] == 2
    assert record["total_tokens"] == 26
    assert record["validation_errors"] == [
        {"code": "candidate_status_value_invariant", "path": ["original"]}
    ]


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
