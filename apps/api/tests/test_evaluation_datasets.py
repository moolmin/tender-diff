import json
import shutil
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from app.evaluation.datasets import (
    DatasetError,
    dataset_fingerprint,
    derive_unaffected_keys,
    load_sequence_dataset,
    normalize_alias,
    provider_input_view,
)
from app.extraction.models import ExtractionOutput

DATASET = Path(__file__).parents[1] / "evaluation/synthetic-sequences-v1/dataset.json"


def test_synthetic_sequence_dataset_and_predictions_load():
    dataset = load_sequence_dataset(DATASET)
    predictions = json.loads((DATASET.parent / "scripted-predictions/extraction.json").read_text())
    adapter = TypeAdapter(ExtractionOutput)
    expected = {
        case.case_id: {doc.document_id: doc.expected_extraction for doc in case.documents}
        for case in dataset.cases
    }
    assert set(predictions) == set(expected)
    assert any(
        predictions[c][d] != x
        for c, docs in expected.items()
        for d, x in docs.items()
        if x is not None
        for d in [d]
    )
    for case_docs in predictions.values():
        for output in case_docs.values():
            adapter.validate_json(json.dumps(output))
    for case in dataset.cases:
        if case.case_id in {"price-revisions", "equipment-add-remove", "unsupported-extra"}:
            assert predictions[case.case_id] == {
                doc.document_id: doc.expected_extraction for doc in case.documents
            }


def test_cases_have_preservation_depth_and_required_scenarios():
    dataset = load_sequence_dataset(DATASET)
    required_tags = {
        "deadline_change",
        "repeated_modification",
        "later_supersession",
        "addition",
        "removal",
        "unaffected_preservation",
        "duplicate_amendment",
        "similar_distinct_requirements",
        "metadata_only_change",
        "equivalent_wording",
        "quote_without_support",
        "missing_information",
        "table_content",
        "contradictory_instructions",
        "ambiguous_reference",
    }
    present = {tag for case in dataset.cases for tag in case.scenario_tags}
    assert required_tags <= present
    assert all(len(case.expected_states[0]) >= 5 for case in dataset.cases)
    deadline = next(case for case in dataset.cases if case.case_id == "deadline-shift")
    original = deadline.documents[0].expected_extraction
    assert any(item["name"] == "Submission deadline" for item in original["metadata"])
    equivalent = next(case for case in dataset.cases if case.case_id == "table-and-wording")
    assert all(
        any(item.key == "Price score" and item.value == "30 points" for item in state)
        for state in equivalent.expected_states
    )
    assert all(operation.key != "Price score" for operation in equivalent.expected_operations)
    duplicate = next(case for case in dataset.cases if case.case_id == "duplicate-notice")
    assert not any(op.document_id == "amendment-2" for op in duplicate.expected_operations)
    assert not duplicate.documents[2].expected_extraction["proposals"]
    state_before, state_after = duplicate.expected_states[1:]
    assert {item.key: item.value for item in state_before} == {
        item.key: item.value for item in state_after
    }
    equipment = next(case for case in dataset.cases if case.case_id == "equipment-add-remove")
    similar = {
        item.key
        for item in equipment.expected_states[0]
        if "generator" in normalize_alias(item.key).split()
    }
    assert similar == {"Portable generator output", "Standby generator output"}
    changed_similar = {
        operation.key for operation in equipment.expected_operations if operation.key in similar
    }
    assert changed_similar == {"Portable generator output"}
    prior = {item.key: item.value for item in equipment.expected_states[1]}
    final = {item.key: item.value for item in equipment.expected_states[2]}
    assert prior["Standby generator output"] == final["Standby generator output"]
    assert prior["Portable generator output"] != final["Portable generator output"]
    unsupported = duplicate
    issue = next(issue for issue in unsupported.expected_issues if issue.kind == "unsupported")
    assert issue.keys == ("Question deadline",)
    assert next(
        item.value for item in unsupported.expected_states[1] if item.key == issue.keys[0]
    ) == next(item.value for item in unsupported.expected_states[2] if item.key == issue.keys[0])
    predictions = json.loads((DATASET.parent / "scripted-predictions/extraction.json").read_text())
    predicted_deadline = next(
        proposal
        for proposal in predictions["duplicate-notice"]["amendment-2"]["proposals"]
        if proposal["target_description"] == "Question deadline"
    )
    assert predicted_deadline["proposed_value"] == "2027-04-15"
    assert predicted_deadline["evidence"][0]["quote"] == "Questions close on 2027-04-12."


def test_fingerprint_and_unaffected_keys_are_stable():
    dataset = load_sequence_dataset(DATASET)
    case = next(c for c in dataset.cases if c.case_id == "price-revisions")
    assert dataset_fingerprint(dataset) == dataset_fingerprint(
        type(dataset).model_validate(dataset.model_dump())
    )
    equipment = next(c for c in dataset.cases if c.case_id == "equipment-add-remove")
    assert derive_unaffected_keys(equipment, 2) == {
        "Tender title",
        "Solicitation number",
        "Standby generator output",
        "First-aid kit",
        "Delivery location",
        "Delivery period",
        "Warranty period",
    }
    assert derive_unaffected_keys(case, 1) == {
        "Tender title",
        "Solicitation number",
        "Service region",
        "Contract duration",
        "Insurance coverage",
    }


def test_provider_view_excludes_expected_annotations():
    dataset = load_sequence_dataset(DATASET)
    case = next(case for case in dataset.cases if case.case_id == "conflicting-schedule")
    view = provider_input_view(case, DATASET.parent)
    serialized = repr(view)
    private_strings = [case.annotation.notes]
    private_strings += [
        alias for state in case.expected_states for item in state for alias in item.aliases
    ]
    private_strings += [issue.description for issue in case.expected_issues]
    assert private_strings
    assert all(value not in serialized for value in private_strings)
    assert all(set(doc) == {"document_id", "kind", "order", "filename", "bytes"} for doc in view)


def test_alias_normalization():
    assert normalize_alias("  ＡBC—  ") == "abc"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda d: d["cases"][0]["documents"][0].update(source_path="../secret.txt"),
            "Invalid source path",
        ),
        (
            lambda d: d["cases"][1].update(case_id=d["cases"][0]["case_id"]),
            "Duplicate case_id",
        ),
        (lambda d: d["cases"][0]["documents"][0].update(sha256="0" * 64), "Source sha256 mismatch"),
        (
            lambda d: d["cases"][0]["documents"][0].update(
                page_count=d["cases"][0]["documents"][0]["page_count"] + 1
            ),
            "page_count mismatch",
        ),
        (
            lambda d: d["cases"][0]["expected_states"][0][0]["evidence"][0].update(
                quote="not in source"
            ),
            "Evidence quote absent",
        ),
        (
            lambda d: d["cases"][0]["expected_states"][0][0]["evidence"][0].update(
                document_id="unknown"
            ),
            "Unknown evidence document",
        ),
        (
            lambda d: d["cases"][0]["expected_states"][0][0]["evidence"][0].update(page_number=99),
            "Evidence page outside source",
        ),
        (lambda d: d["cases"][0]["documents"][1].update(order=9), "Document order"),
        (
            lambda d: d["cases"][0]["documents"][0].update(kind="amendment"),
            "Exactly one original",
        ),
        (lambda d: d["cases"][0]["expected_states"].pop(), "state count"),
        (
            lambda d: d["cases"][2]["expected_states"][1][0].update(value="5 kW output"),
            "Unchanged key",
        ),
        (
            lambda d: d["cases"][0]["documents"][1].update(document_id="original"),
            "Duplicate document_id",
        ),
        (
            lambda d: d["cases"][0]["expected_states"][0].append(
                d["cases"][0]["expected_states"][0][0]
            ),
            "Duplicate key",
        ),
        (
            lambda d: d["cases"][2]["expected_states"][0][1].update(
                aliases=[d["cases"][2]["expected_states"][0][0]["key"]]
            ),
            "Alias collision",
        ),
        (
            lambda d: d["cases"][0]["documents"][0].update(
                expected_extraction={
                    "document_kind": "amendment",
                    "proposals": [],
                    "instructions": [],
                }
            ),
            "kind mismatch",
        ),
        (
            lambda d: d["cases"][0]["documents"][0]["expected_extraction"]["metadata"][0].update(
                category="not_a_procurement_category"
            ),
            "Invalid expected_extraction",
        ),
        (
            lambda d: d["cases"][0]["expected_operations"].append(
                {"document_id": "original", "intent": "add", "key": "x", "value": "x"}
            ),
            "amendment documents",
        ),
        (
            lambda d: d["cases"][2]["expected_operations"][1].update(value="fluorescent yellow"),
            "Remove operation value must be null",
        ),
        (
            lambda d: d["cases"][2]["expected_operations"].append(
                dict(d["cases"][2]["expected_operations"][1])
            ),
            "Duplicate operation for document/key",
        ),
        (
            lambda d: d["cases"][2]["expected_operations"][0].update(value="Wrong kit"),
            "Operation/state inconsistency",
        ),
        (
            lambda d: d["cases"][2]["expected_states"][2].append(
                dict(
                    next(
                        item
                        for item in d["cases"][2]["expected_states"][1]
                        if item["key"] == "Safety vests"
                    )
                )
            ),
            "Operation/state inconsistency",
        ),
        (
            lambda d: d["cases"][0]["expected_states"][1][0].update(value="2027-05-22"),
            "inconsistency",
        ),
        (
            lambda d: (
                d["cases"][1]["expected_states"][2][0].update(value="EUR 14,000.00"),
                d["cases"][1]["expected_operations"][1].update(value="EUR 14,000.00"),
            ),
            "inconsistency",
        ),
        (
            lambda d: (
                d["cases"][3]["expected_states"][1][0].update(value="2027-06-03"),
                d["cases"][3]["expected_operations"].append(
                    {
                        "document_id": "amendment-1",
                        "intent": "update",
                        "key": "Site visit date",
                        "value": "2027-06-03",
                    }
                ),
            ),
            "Issue key changed",
        ),
        (
            lambda d: d["cases"][0]["documents"][0].update(expected_extraction=None),
            "Full annotation requires",
        ),
        (
            lambda d: d["cases"][3]["expected_issues"][0].update(keys=["missing"]),
            "prior state",
        ),
        (
            lambda d: d["cases"][3]["expected_issues"][0].update(document_id="unknown"),
            "Unknown issue document",
        ),
        (lambda d: d["cases"][0]["annotation"].update(status="human_reviewed"), "human_reviewed"),
        (
            lambda d: d["cases"][0]["annotation"].update(reviewed_at="2026-01-01"),
            "reviewed_at requires",
        ),
        (
            lambda d: (
                d["cases"][0].update(cohort="real_world"),
                d["cases"][0]["annotation"].update(status="synthetic_by_construction"),
            ),
            "real_world cannot",
        ),
    ],
)
def test_loader_rejects_isolated_invalid_dataset(tmp_path, mutate, message):
    target = tmp_path / "data"
    shutil.copytree(DATASET.parent / "sources", target / "sources")
    shutil.copytree(DATASET.parent / "pdfs", target / "pdfs")
    raw = json.loads(DATASET.read_text())
    mutate(raw)
    path = target / "dataset.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(DatasetError, match=message):
        load_sequence_dataset(path)
