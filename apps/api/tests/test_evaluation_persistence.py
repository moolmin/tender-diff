import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db.repositories import EvaluationRunRepository, PersistedDataIntegrityError
from app.evaluation.__main__ import _export_artifact, _rescore_artifact
from app.evaluation.datasets import load_sequence_dataset
from app.evaluation.extraction_mode import run_extraction_mode
from app.evaluation.redaction import (
    artifact_storage_permitted,
    prepare_artifact_for_storage,
    quote_redistribution_permitted,
    redact_unpermitted_quotes,
)
from app.extraction.artifacts import canonical_artifact_bytes
from app.extraction.instructions import PROMPT_VERSION


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ([{"outcome": "succeeded"}], "completed"),
        ([{"outcome": "succeeded"}, {"outcome": "failed"}], "partial"),
        ([{"outcome": "failed"}], "failed"),
        ([], "failed"),
    ],
)
def test_evaluation_status_uses_record_outcomes(records, expected):
    assert EvaluationRunRepository.status({"records": records}) == expected


def test_end_to_end_status_uses_execution_completion():
    assert (
        EvaluationRunRepository.status(
            {
                "records": [
                    {"execution": {"status": "completed"}},
                    {"execution": {"status": "failed"}},
                ]
            }
        )
        == "partial"
    )


def test_stored_artifact_digest_is_verified_on_read():
    artifact = {"a": 1}
    row = SimpleNamespace(artifact=artifact, artifact_sha256=hashlib.sha256(b"wrong").hexdigest())
    with pytest.raises(PersistedDataIntegrityError, match="digest mismatch"):
        EvaluationRunRepository._artifact(row)
    row.artifact_sha256 = hashlib.sha256(canonical_artifact_bytes(artifact)).hexdigest()
    assert EvaluationRunRepository._artifact(row) is artifact


@pytest.mark.parametrize(
    ("permission", "key"),
    [
        (artifact_storage_permitted, "artifact_storage_permitted"),
        (quote_redistribution_permitted, "quote_redistribution_permitted"),
    ],
    ids=("artifact-storage", "quote-redistribution"),
)
@pytest.mark.parametrize("value", [None, "true", False], ids=("missing", "string", "false"))
def test_permissions_are_explicit_and_deny_by_default(permission, key, value):
    provenance = {} if value is None else {key: value}
    assert not permission(provenance)


def test_permissions_require_json_true_and_ignore_licence_text():
    assert artifact_storage_permitted({"artifact_storage_permitted": True})
    assert quote_redistribution_permitted({"quote_redistribution_permitted": True})
    assert not quote_redistribution_permitted(
        {"licence": "redistribution permitted", "quote_redistribution_permitted": "true"}
    )


def test_storage_redaction_reads_nested_dataset_provenance_and_keeps_permitted_quotes():
    artifact = {
        "mode": "end_to_end",
        "selected_cases": [{"case_id": "private", "cohort": "real_world"}],
        "dataset_provenance": [
            {
                "case_id": "private",
                "cohort": "real_world",
                "provenance": {
                    "artifact_storage_permitted": True,
                    "quote_redistribution_permitted": False,
                    "licence": "redistribution permitted",
                },
            },
            {
                "case_id": "public",
                "cohort": "real_world",
                "provenance": {
                    "artifact_storage_permitted": True,
                    "quote_redistribution_permitted": True,
                },
            },
        ],
        "records": [
            {"case_id": "private", "evidence": [{"quote": "private text"}]},
            {"case_id": "public", "evidence": [{"quote": "licensed text"}]},
        ],
    }
    stored = prepare_artifact_for_storage(artifact)
    assert stored["records"][0]["evidence"][0]["quote"] == "[redacted]"
    assert stored["records"][1]["evidence"][0]["quote"] == "licensed text"
    assert artifact["records"][0]["evidence"][0]["quote"] == "private text"


def _quote_values(value):
    if isinstance(value, dict):
        return [
            item
            for key, child in value.items()
            for item in (
                [child]
                if key in {"quote", "target_quote"} and isinstance(child, str)
                else _quote_values(child)
            )
        ]
    if isinstance(value, list):
        return [item for child in value for item in _quote_values(child)]
    return []


def _mixed_mode_a_artifact():
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    artifact = run_extraction_mode(
        dataset,
        dataset_path,
        strategies=("native_pdf", "parsed_document"),
        case_ids=("deadline-shift", "price-revisions"),
    )
    for key in ("selected_cases", "dataset_provenance"):
        for case in artifact[key]:
            case["cohort"] = "real_world"
            case["provenance"].update(
                artifact_storage_permitted=True,
                quote_redistribution_permitted=case["case_id"] == "price-revisions",
                seed_text="must be removed from real-world provenance",
            )
    x_hashes = {
        document["source_sha256"]
        for case in artifact["dataset_provenance"]
        if case["case_id"] == "deadline-shift"
        for document in case["documents"]
    }
    x_paths = {
        document.source_path
        for case in dataset.cases
        if case.case_id == "deadline-shift"
        for document in case.documents
    }
    y_id = "price-revisions"
    for record in artifact["records"]:
        record["cohort"] = "real_world"
        record["target_quote"] = f"target:{record['source_sha256']}"
        record["raw_provider_output"] = json.dumps({"quote": f"raw:{record['source_sha256']}"})
        if record["source_sha256"] in x_hashes:
            record["case_id"] = f"{y_id}--misleading--{record['case_id'].split('--')[-1]}"
    return artifact, x_hashes, x_paths


def test_mode_a_scripted_artifact_resolves_documents_and_redacts_mixed_permissions():
    artifact, x_hashes, x_paths = _mixed_mode_a_artifact()
    original = copy.deepcopy(artifact)
    stored = prepare_artifact_for_storage(artifact)
    assert stored["redaction"]["rescore_supported"] is False
    x_rows = [row for row in stored["records"] if row["source_sha256"] in x_hashes]
    y_rows = [row for row in stored["records"] if row["source_sha256"] not in x_hashes]
    assert x_rows and y_rows
    assert {row["source_document"] for row in x_rows} == x_paths
    assert all(set(_quote_values(row)) == {"[redacted]"} for row in x_rows)
    assert all(row["raw_provider_output"] == "[redacted]" for row in x_rows)
    assert all(row["redaction"]["reason"] == "quote_redistribution_not_permitted" for row in x_rows)
    assert all(
        _quote_values(row) == _quote_values(source)
        for row, source in zip(
            y_rows,
            [r for r in original["records"] if r["source_sha256"] not in x_hashes],
            strict=True,
        )
    )
    assert all("seed_text" not in case["provenance"] for case in stored["dataset_provenance"])
    assert all("seed_text" not in case["provenance"] for case in stored["selected_cases"])


def test_unknown_and_ambiguous_mode_a_hashes_fail_closed():
    artifact = {
        "mode": "extraction",
        "dataset_provenance": [
            {
                "case_id": "x",
                "cohort": "real_world",
                "provenance": {"quote_redistribution_permitted": False},
                "documents": [{"source_sha256": "same"}],
            },
            {
                "case_id": "y",
                "cohort": "real_world",
                "provenance": {"quote_redistribution_permitted": True},
                "documents": [{"source_sha256": "same"}],
            },
        ],
        "records": [
            {
                "case_id": "x--original",
                "source_sha256": "unknown",
                "evidence": [{"quote": "unknown text"}],
            },
            {
                "case_id": "y--original",
                "source_sha256": "same",
                "evidence": [{"quote": "ambiguous text"}],
            },
        ],
    }
    redacted = redact_unpermitted_quotes(artifact)
    assert [row["redaction"]["reason"] for row in redacted["records"]] == [
        "provenance_unresolved",
        "provenance_unresolved",
    ]
    assert all(row["evidence"][0]["quote"] == "[redacted]" for row in redacted["records"])


def test_real_world_storage_without_permission_is_refused():
    artifact = {
        "mode": "end_to_end",
        "dataset_provenance": [{"case_id": "x", "cohort": "real_world", "provenance": {}}],
        "records": [{"case_id": "x", "cohort": "real_world", "evidence": [{"quote": "x"}]}],
    }
    with pytest.raises(ValueError, match="real_world_storage_not_permitted"):
        prepare_artifact_for_storage(artifact)


def test_unresolved_real_world_record_cannot_be_stored():
    artifact = {
        "mode": "extraction",
        "dataset_provenance": [
            {
                "case_id": "x",
                "cohort": "real_world",
                "provenance": {"artifact_storage_permitted": True},
                "documents": [{"source_sha256": "known"}],
            }
        ],
        "records": [
            {
                "case_id": "x--unknown",
                "source_sha256": "unknown",
                "cohort": "real_world",
                "evidence": [{"quote": "unresolved"}],
            }
        ],
    }
    with pytest.raises(ValueError, match="real_world_storage_not_permitted"):
        prepare_artifact_for_storage(artifact)


def test_mode_b_mixed_permissions_redact_all_quote_fields_and_keep_permitted_case():
    artifact = {
        "mode": "end_to_end",
        "selected_cases": [],
        "dataset_provenance": [
            {
                "case_id": "x",
                "cohort": "real_world",
                "provenance": {
                    "artifact_storage_permitted": True,
                    "quote_redistribution_permitted": False,
                    "seed_text": "private",
                },
            },
            {
                "case_id": "y",
                "cohort": "real_world",
                "provenance": {
                    "artifact_storage_permitted": True,
                    "quote_redistribution_permitted": True,
                },
            },
        ],
        "records": [
            {
                "case_id": "x",
                "cohort": "real_world",
                "raw_provider_output": "raw quoted response",
                "execution": {
                    "responses": [{"quote": "response quote", "target_quote": "response target"}]
                },
                "evidence": [{"quote": "evidence quote"}],
            },
            {
                "case_id": "y",
                "cohort": "real_world",
                "raw_provider_output": "permitted raw",
                "execution": {"responses": [{"quote": "permitted response"}]},
                "evidence": [{"target_quote": "permitted target"}],
            },
        ],
    }
    original_y = copy.deepcopy(artifact["records"][1])
    stored = prepare_artifact_for_storage(artifact)
    assert stored["records"][0]["redaction"]["reason"] == "quote_redistribution_not_permitted"
    assert stored["records"][0]["raw_provider_output"] == "[redacted]"
    assert set(_quote_values(stored["records"][0])) == {"[redacted]"}
    assert stored["records"][1] == original_y
    assert "seed_text" not in stored["dataset_provenance"][0]["provenance"]


def test_synthetic_provenance_is_preserved_and_synthetic_records_resolve():
    artifact = {
        "mode": "end_to_end",
        "dataset_provenance": [
            {
                "case_id": "synthetic",
                "cohort": "synthetic_regression",
                "provenance": {"seed_text": "keep"},
            }
        ],
        "records": [
            {
                "case_id": "synthetic",
                "cohort": "synthetic_regression",
                "evidence": [{"quote": "synthetic quote"}],
            }
        ],
    }
    stored = prepare_artifact_for_storage(artifact)
    assert stored["redaction"] == {"redacted_record_count": 0, "rescore_supported": True}
    assert stored["records"] == artifact["records"]
    assert stored["dataset_provenance"][0]["provenance"] == {"seed_text": "keep"}


def test_every_committed_synthetic_mode_a_and_mode_b_record_resolves():
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    case_ids = tuple(
        case.case_id
        for case in dataset.cases
        if case.cohort in {"synthetic_regression", "synthetic_adversarial"}
    )
    mode_a = run_extraction_mode(
        dataset,
        dataset_path,
        strategies=("native_pdf", "parsed_document"),
        case_ids=case_ids,
    )
    assert prepare_artifact_for_storage(mode_a)["redaction"]["redacted_record_count"] == 0

    mode_b = {
        "mode": "end_to_end",
        "dataset_provenance": [
            {
                "case_id": case.case_id,
                "cohort": case.cohort,
                "provenance": case.provenance,
                "documents": [
                    {"document_id": doc.document_id, "source_sha256": doc.sha256}
                    for doc in case.documents
                ],
            }
            for case in dataset.cases
            if case.case_id in case_ids
        ],
        "records": [{"case_id": case_id, "cohort": "synthetic_regression"} for case_id in case_ids],
    }
    assert prepare_artifact_for_storage(mode_b)["redaction"]["redacted_record_count"] == 0


def test_evaluation_repository_exposes_no_update_or_delete():
    assert not hasattr(EvaluationRunRepository, "update")
    assert not hasattr(EvaluationRunRepository, "delete")


def test_export_fallback_redacts_real_world_quotes():
    artifact = {
        "mode": "extraction",
        "selected_cases": [
            {
                "case_id": "private-case",
                "cohort": "real_world",
                "split": "development",
                "annotation": {"status": "llm_draft"},
                "provenance": {"quote_redistribution_permitted": False},
                "documents": ["source"],
            }
        ],
        "records": [
            {
                "case_id": "private-case--original",
                "source_sha256": "unknown",
                "evidence": [{"quote": "private text"}],
            }
        ],
    }
    row = SimpleNamespace(
        id="run-id", artifact_sha256="a" * 64, protocol_version="p", scoring_version="s"
    )
    exported = _export_artifact(artifact, row)
    assert exported["records"][0]["evidence"][0]["quote"] == "[redacted]"
    assert exported["records"][0]["redaction"]["reason"] == "provenance_unresolved"
    assert artifact["records"][0]["evidence"][0]["quote"] == "private text"


def test_export_prefers_nested_dataset_provenance_permission():
    artifact = {
        "selected_cases": [
            {
                "case_id": "private-case",
                "cohort": "real_world",
                "split": "development",
                "annotation": {"status": "llm_draft"},
                "provenance": {"quote_redistribution_permitted": True},
                "documents": [],
            }
        ],
        "dataset_provenance": [
            {
                "case_id": "private-case",
                "cohort": "real_world",
                "provenance": {"quote_redistribution_permitted": False},
                "case_version": "1",
                "split": "development",
                "annotation_status": "llm_draft",
                "documents": [],
            }
        ],
        "records": [{"case_id": "private-case", "evidence": [{"quote": "text"}]}],
    }
    row = SimpleNamespace(
        id="run-id", artifact_sha256="a" * 64, protocol_version="p", scoring_version="s"
    )
    assert _export_artifact(artifact, row)["records"][0]["evidence"][0]["quote"] == "[redacted]"


@pytest.mark.parametrize(
    "pricing",
    [
        None,
        {
            "source": "unit test",
            "retrieved_at": "2026-12-06",
            "currency": "USD",
            "models": {
                "fake": {
                    "input_per_million": 1,
                    "cached_input_per_million": 0.5,
                    "output_per_million": 2,
                }
            },
        },
    ],
    ids=("without-pricing", "with-pricing"),
)
def test_extraction_rescore_reproduces_scripted_run_aggregates_and_pairs(pricing, tmp_path):
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    source = run_extraction_mode(
        dataset,
        dataset_path,
        strategies=("native_pdf", "parsed_document"),
        case_ids=("deadline-shift",),
        pricing=pricing,
    )
    output = tmp_path / "run.json"
    output.write_text(json.dumps(source))
    persisted_source = json.loads(output.read_text())

    rescored = _rescore_artifact(persisted_source, dataset, dataset_path.parent)

    assert persisted_source == source
    assert rescored["strategies"]["native_pdf"]["prompt_version"] == PROMPT_VERSION
    assert rescored["strategies"] == persisted_source["strategies"]
    assert all(
        new["phase9_score"] == old["phase9_score"]
        for old, new in zip(persisted_source["records"], rescored["records"], strict=True)
    )
    assert rescored["aggregates"] == persisted_source["aggregates"]
    assert rescored["paired"] == persisted_source["paired"]


def test_end_to_end_rescore_preserves_unavailable_scores_and_excludes_them(monkeypatch):
    dataset_path = (
        Path(__file__).parents[1] / "evaluation" / "synthetic-sequences-v1" / "dataset.json"
    )
    dataset = load_sequence_dataset(dataset_path)
    case = dataset.cases[0]
    aggregate_calls = []
    monkeypatch.setattr(
        "app.evaluation.__main__.aggregate",
        lambda scores, cases: aggregate_calls.append(scores) or {},
    )
    artifact = {
        "mode": "end_to_end",
        "records": [
            {
                "case_id": case.case_id,
                "score": None,
                "prediction": None,
                "execution": {"status": "unavailable"},
            }
        ],
    }
    source = copy.deepcopy(artifact)

    rescored = _rescore_artifact(artifact, dataset, dataset_path.parent)

    assert artifact == source
    assert rescored["records"][0]["score"] is None
    assert aggregate_calls == [[]]
