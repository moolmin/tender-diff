import hashlib
import json
import re
from pathlib import Path

import pytest

from app.extraction.evaluation import (
    EvaluationError,
    evaluate_case,
    evaluate_dataset,
    load_dataset,
    serialize_result,
)
from app.extraction.experiment import dataset_fingerprint

DATASET = Path(__file__).parents[1] / "evaluation/synthetic-v1/dataset.json"
PDF_DATASET = Path(__file__).parents[1] / "evaluation/synthetic-v1/dataset-pdf-v1.json"


def test_synthetic_dataset_validates_and_is_deterministic() -> None:
    first = load_dataset(DATASET)
    second = load_dataset(DATASET)
    assert [case.case_id for case in first.cases] == [case.case_id for case in second.cases]
    assert len(first.cases) == 8
    assert all(not case.source_document.endswith(".pdf") for case in first.cases)
    assert all(case.source_document.startswith("sources/") for case in first.cases)


def test_pdf_dataset_integrity_quotes_pages_and_fingerprint(tmp_path: Path) -> None:
    dataset = load_dataset(PDF_DATASET)
    assert len(dataset.cases) == 8
    assert all(case.source_document.startswith("pdfs/") for case in dataset.cases)
    assert dataset.cases[-1].source_page_count == 2
    assert dataset.cases[-1].evidence[0].page_number == 2
    source = PDF_DATASET.parent / dataset.cases[0].source_document
    changed_source = tmp_path / dataset.cases[0].source_document
    changed_source.parent.mkdir()
    changed_content = source.read_bytes() + b"\n"
    changed_source.write_bytes(changed_content)
    base = json.loads(PDF_DATASET.read_text())
    base["cases"] = [base["cases"][0]]
    base["cases"][0]["source_sha256"] = hashlib.sha256(changed_content).hexdigest()
    altered = tmp_path / PDF_DATASET.name
    altered.write_text(json.dumps(base))
    changed_dataset = load_dataset(altered)
    original_case = dataset.cases[0]
    original_dataset = dataset.model_copy(update={"cases": (original_case,)})
    assert dataset_fingerprint(original_dataset) != dataset_fingerprint(changed_dataset)


def test_pdf_dataset_rejects_bad_page_count_and_missing_quote(tmp_path: Path) -> None:
    base = json.loads(PDF_DATASET.read_text())
    source = PDF_DATASET.parent / base["cases"][0]["source_document"]
    copied_source = tmp_path / base["cases"][0]["source_document"]
    copied_source.parent.mkdir()
    copied_source.write_bytes(source.read_bytes())
    base["cases"] = [base["cases"][0]]
    base["cases"][0]["source_page_count"] = 2
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="page count mismatch"):
        load_dataset(path)
    base["cases"][0]["source_page_count"] = 1
    base["cases"][0]["evidence"][0]["quote"] = "not in source"
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="Evidence quote absent"):
        load_dataset(path)


def test_pdf_expected_page_only_evidence_is_valid_and_not_quote_scored(tmp_path: Path) -> None:
    base = json.loads(PDF_DATASET.read_text())
    case = base["cases"][0]
    source = PDF_DATASET.parent / case["source_document"]
    local_source = tmp_path / case["source_document"]
    local_source.parent.mkdir(parents=True)
    local_source.write_bytes(source.read_bytes())
    case["expected"]["metadata"][0]["evidence"] = [{"page_number": 1}]
    case["expected"]["requirements"][0]["evidence"] = [{"page_number": 1}]
    case["evidence"] = [{"page_number": 1}, {"page_number": 1}]
    base["cases"] = [case]
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(base))
    loaded = load_dataset(path)
    result = evaluate_case(loaded.cases[0], loaded.cases[0].expected)
    assert result["evidence"]["quote_denominator"] == 0
    assert result["evidence"]["quote_correct"] == 0
    assert result["evidence"]["page_correct"] == 2


def test_pdf_fixture_font_references_resolve_to_font_objects() -> None:
    dataset = load_dataset(PDF_DATASET)
    for case in dataset.cases:
        content = (PDF_DATASET.parent / case.source_document).read_bytes()
        objects = {
            int(number): body
            for number, body in re.findall(rb"(\d+) 0 obj\s*(.*?)\s*endobj", content, re.S)
        }
        font_ids = set(re.findall(rb"/F1\s+(\d+)\s+0\s+R", content))
        assert font_ids
        assert all(b"/Type /Font" in objects[int(font_id)] for font_id in font_ids)


def test_pdf_backed_real_world_case_loads_without_text_fixture_decoding(
    tmp_path: Path, pdf_factory
) -> None:
    content = pdf_factory(text="Source PDF text")
    (tmp_path / "source.pdf").write_bytes(content)
    base = json.loads(DATASET.read_text())
    case = base["cases"][0]
    case.update(
        source_document="source.pdf",
        source_sha256=hashlib.sha256(content).hexdigest(),
        source_page_count=1,
        evidence=[],
        expected={"document_kind": "original", "metadata": [], "requirements": []},
        cohort="real_world",
        annotation_reviewed=False,
        annotation_coverage="full",
    )
    base["cases"] = [case]
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps(base))
    loaded = load_dataset(dataset)
    assert loaded.cases[0].cohort == "real_world"
    assert loaded.cases[0].annotation_reviewed is False


def test_invalid_duplicate_reference_hash_and_payload_are_rejected(tmp_path: Path) -> None:
    base = json.loads(DATASET.read_text())
    base["cases"].append(base["cases"][0])
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="Duplicate"):
        load_dataset(path)
    base["cases"].pop()
    base["cases"][0]["source_document"] = "../outside.txt"
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="Invalid source reference"):
        load_dataset(path)
    base["cases"][0]["source_document"] = "source.txt"
    (tmp_path / "source.txt").write_text("text")
    base["cases"][0]["source_sha256"] = hashlib.sha256(b"other").hexdigest()
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="hash mismatch"):
        load_dataset(path)
    base["cases"][0]["source_sha256"] = hashlib.sha256(b"text").hexdigest()
    base["cases"][0]["evidence"] = []
    base["cases"][0]["expected"] = {
        "document_kind": "original",
        "requirements": [{"status": "extracted"}],
    }
    path.write_text(json.dumps(base))
    with pytest.raises(EvaluationError, match="Invalid evaluation dataset"):
        load_dataset(path)


def test_exact_and_partial_scoring_and_empty_edges() -> None:
    case = load_dataset(DATASET).cases[0]
    perfect = evaluate_case(case, case.expected)
    assert (perfect["precision"], perfect["recall"], perfect["f1"]) == (1, 1, 1)
    expected = case.expected
    prediction = {**expected, "requirements": []}
    partial = evaluate_case(case, prediction)
    assert partial["counts"]["missing"] == 1
    assert partial["recall"] == 0.5
    empty = (
        load_dataset(DATASET)
        .cases[1]
        .model_copy(
            update={"expected": {"document_kind": "original", "metadata": [], "requirements": []}}
        )
    )
    assert evaluate_case(empty, empty.expected)["f1"] == 1


def test_incorrect_unsupported_duplicate_evidence_and_uncertainty() -> None:
    case = load_dataset(DATASET).cases[1]
    gold = case.expected["requirements"][0]
    wrong = {
        **gold,
        "extracted_value": "inactive license",
        "evidence": [{"page_number": 2, "quote": "wrong"}],
    }
    extra = {**gold, "name": "another fact"}
    result = evaluate_case(case, {**case.expected, "requirements": [wrong, extra, extra]})
    assert result["counts"]["incorrect"] == 1
    assert result["counts"]["unsupported"] == 2
    assert result["counts"]["duplicate"] == 1
    assert result["evidence"]["quote_correct"] == 2
    assert result["evidence"]["quote_denominator"] == 3
    assert result["evidence"]["page_correct"] == 2
    assert result["evidence"]["page_denominator"] == 3
    uncertain = load_dataset(DATASET).cases[-1]
    assert evaluate_case(uncertain, uncertain.expected)["f1"] == 1


def test_evidence_does_not_affect_fact_scores_and_duplicate_order_is_irrelevant() -> None:
    case = load_dataset(DATASET).cases[1]
    gold = case.expected["requirements"][0]
    no_evidence = {**gold, "evidence": []}
    assert evaluate_case(case, {**case.expected, "requirements": [no_evidence]})["f1"] == 1
    incorrect = {**gold, "extracted_value": "different"}
    for requirements in ([incorrect, gold], [gold, incorrect]):
        result = evaluate_case(case, {**case.expected, "requirements": requirements})
        assert result["counts"]["matched"] == 1
        assert result["counts"]["incorrect"] == 0
        assert result["counts"]["duplicate"] == 1


def test_page_only_evidence_is_scored_without_a_quote() -> None:
    case = load_dataset(DATASET).cases[1]
    item = case.expected["requirements"][0]
    prediction = {**case.expected, "requirements": [{**item, "evidence": [{"page_number": 1}]}]}
    result = evaluate_case(case, prediction)
    assert result["evidence"]["quote_denominator"] == 0
    assert result["evidence"]["page_denominator"] == 1
    assert result["evidence"]["page_correct"] == 1


def test_representation_normalization_and_category_aliases_are_conservative() -> None:
    case = load_dataset(DATASET).cases[0]
    gold = case.expected["metadata"][0]
    same = {**gold, "name": "TENDER NAME", "extracted_value": "  NORTH  CLINIC HVAC. "}
    result = evaluate_case(case, {**case.expected, "metadata": [same]})
    assert result["counts"]["matched"] == 2

    license_case = load_dataset(DATASET).cases[1]
    gold_license = license_case.expected["requirements"][0]
    prediction = {
        **gold_license,
        "name": "Active contractor license",
        "extracted_value": "Bidder must hold an active contractor license.",
    }
    assert (
        evaluate_case(license_case, {**license_case.expected, "requirements": [prediction]})[
            "counts"
        ]["matched"]
        == 1
    )


@pytest.mark.parametrize(
    ("gold", "actual"),
    [
        ("minimum of USD 2 million", "maximum of USD 2 million"),
        ("at least USD 2 million", "at least CAD 2 million"),
        ("at least 2 million dollars", "at least USD 2 million"),
        ("not required", "required"),
    ],
)
def test_value_normalization_does_not_collapse_procurement_meaning(gold, actual) -> None:
    case = load_dataset(DATASET).cases[0]
    expected = {
        "document_kind": "original",
        "metadata": [],
        "requirements": [
            {
                "category": "financial_requirement",
                "name": "annual revenue",
                "status": "extracted",
                "extracted_value": gold,
            }
        ],
    }
    actual_output = {
        **expected,
        "requirements": [{**expected["requirements"][0], "extracted_value": actual}],
    }
    modified = case.model_copy(update={"expected": expected})
    result = evaluate_case(modified, actual_output)
    assert result["counts"]["matched"] == 0
    assert result["counts"]["incorrect"] == 1


def test_identity_alias_duplicates_and_ambiguous_candidates_are_explicit() -> None:
    case = load_dataset(DATASET).cases[0]
    gold = case.expected["metadata"][0]
    duplicate = {**gold, "name": "Tender"}
    result = evaluate_case(case, {**case.expected, "metadata": [gold, duplicate]})
    assert result["counts"]["duplicate"] == 1

    mismatch = {**gold, "name": "procurement title", "extracted_value": "Other project"}
    review = evaluate_case(case, {**case.expected, "metadata": [mismatch]})
    assert review["human_review_required"]
    assert review["counts"]["incorrect"] == 1


def test_explicit_absence_and_amendment_intent_remain_distinct() -> None:
    absent_case = load_dataset(PDF_DATASET).cases[5]
    absent = absent_case.expected["requirements"][0]
    extracted = {**absent, "status": "extracted", "extracted_value": "not required"}
    assert (
        evaluate_case(absent_case, {**absent_case.expected, "requirements": [extracted]})["counts"][
            "matched"
        ]
        == 0
    )

    amendment = load_dataset(PDF_DATASET).cases[6]
    update = amendment.expected["proposals"][0]
    same = {**update, "target_description": "Submission deadline"}
    assert (
        evaluate_case(amendment, {**amendment.expected, "proposals": [same]})["counts"]["matched"]
        == 1
    )
    wrong_intent = {**same, "intent": "add"}
    assert (
        evaluate_case(amendment, {**amendment.expected, "proposals": [wrong_intent]})["counts"][
            "matched"
        ]
        == 0
    )
    unresolved = {
        "intent": "unresolved",
        "category": "eligibility",
        "target_description": None,
        "issue": "The amendment does not identify the affected requirement.",
    }
    unresolved_case = amendment.model_copy(
        update={
            "expected": {
                "document_kind": "amendment",
                "proposals": [unresolved],
                "instructions": [],
            }
        }
    )
    result = evaluate_case(
        unresolved_case,
        {"document_kind": "amendment", "proposals": [unresolved], "instructions": []},
    )
    assert result["counts"]["matched"] == 1
    assert result["counts"]["duplicate"] == 0


def test_strict_and_whitespace_normalized_quote_metrics_are_separate() -> None:
    case = load_dataset(PDF_DATASET).cases[3]
    expected = case.expected["requirements"][0]
    prediction = {
        **expected,
        "evidence": [{"page_number": 1, "quote": "Technical   approach 70 points"}],
    }
    result = evaluate_case(
        case,
        {**case.expected, "requirements": [prediction, case.expected["requirements"][1]]},
    )
    assert result["evidence"]["quote_correct"] == 1
    assert result["evidence"]["quote_normalized_correct"] == 2
    assert result["evidence"]["quote_normalized_denominator"] == 2


def test_offline_rescoring_is_stable_and_preserves_original_failures() -> None:
    from app.extraction.rescore import rescore

    dataset = load_dataset(PDF_DATASET)
    artifact_path = Path(__file__).parents[1] / "evaluation/results/synthetic-pdf-v1-full.json"
    artifact = json.loads(artifact_path.read_text())
    first = rescore(artifact, dataset, source_name=artifact_path.name)
    second = rescore(artifact, dataset, source_name=artifact_path.name)
    assert serialize_result(first) == serialize_result(second)
    assert first["evaluator_revision"] == "evaluation-v3"
    assert first["records"][0]["original_evaluation"] == artifact["records"][0]["evaluation"]
    assert sum(r["outcome"] == "failed" for r in first["records"]) == 6
    assert all(
        r["failure"] == "invalid_structured_output"
        for r in first["records"]
        if r["outcome"] == "failed"
    )


def test_failure_incomplete_null_metadata_aggregation_and_stable_serialization() -> None:
    dataset = load_dataset(DATASET)
    result = evaluate_dataset(dataset, {}, outcomes={dataset.cases[0].case_id: "failed"})
    assert result["aggregate"]["failed_case_count"] == 1
    assert result["aggregate"]["incomplete_case_count"] == 7
    assert result["cases"][0]["metadata"] is None
    assert result["cases"][0]["counts"]["expected"] == 2
    assert serialize_result(result) == serialize_result(json.loads(serialize_result(result)))
