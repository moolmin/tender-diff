"""Replay tiny recorded outputs through the real API and PostgreSQL."""

import hashlib
import json
from dataclasses import asdict, replace

import pytest
from conftest import make_pdf
from pydantic import TypeAdapter

from app.extraction.instructions import PROMPT_VERSION, prompt
from app.extraction.models import ExtractionOutput
from app.extraction.provider import ExtractionRequest, FakeExtractionProvider, PdfExtractionInput
from scripts.demo_snapshot import ATTRIBUTION, generate
from scripts.lifecycle_fixture import OUTPUTS, PAGES

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def test_demo_generator_api_lifecycle(migrated_schema, tmp_path):
    engine, _ = migrated_schema
    directory = tmp_path / "sources" / "sample"
    (directory / "extractions").mkdir(parents=True)
    documents = []
    for order, (key, pages) in enumerate(PAGES.items()):
        filename = f"{key}.pdf"
        pdf = make_pdf(len(pages), page_texts=pages)
        digest = hashlib.sha256(pdf).hexdigest()
        (directory / filename).write_bytes(pdf)
        documents.append(
            {
                "key": key,
                "filename": filename,
                "kind": "original" if order == 0 else "amendment",
                "amendment_order": order or None,
                "published_at": None,
                "official_url": None,
                "sha256": digest,
            }
        )
        output = TypeAdapter(ExtractionOutput).validate_json(json.dumps(OUTPUTS[key][1]))
        result = FakeExtractionProvider(output).extract(
            ExtractionRequest(
                instructions=prompt("native_pdf"),
                input=PdfExtractionInput(filename=filename, content=pdf),
            )
        )
        metadata = replace(
            result.metadata,
            provider="openai",
            requested_model="stub-model",
            actual_model="stub-model",
            retry_limit=0,
        )
        (directory / "extractions" / f"{key}.json").write_text(
            json.dumps(
                {
                    "source_sha256": digest,
                    "prompt_version": PROMPT_VERSION,
                    "recorded_at": "2026-12-01T12:00:00+00:00",
                    "output": result.output.model_dump(mode="json"),
                    "provider_metadata": asdict(metadata),
                }
            )
        )
    (directory / "source.json").write_text(
        json.dumps(
            {
                "title": "Sample",
                "issuer": "Sample",
                "solicitation_number": "S-1",
                "official_urls": [],
                "attribution": ATTRIBUTION,
                "primary": True,
                "documents": documents,
            }
        )
    )
    (directory / "review-decisions.json").write_text(
        json.dumps(
            {
                "amendment-1": {
                    "0": {
                        "decision": "accept",
                        "resolved_intent": "update",
                        "rationale": "The cited quantity changes the baseline requirement.",
                    },
                    "1": {
                        "decision": "accept",
                        "resolved_intent": "add",
                        "rationale": "The cited site visit adds a new mandatory requirement.",
                    },
                },
                "amendment-2": {
                    "0": {
                        "decision": "accept",
                        "resolved_intent": "update",
                        "rationale": "The cited amount changes the baseline bid security.",
                    }
                },
            }
        )
    )
    snapshot = generate(
        tmp_path / "demo",
        engine=engine,
        allow_test_database=True,
        sources_root=directory.parent,
        capture_evaluations=False,
    )
    history = next(
        value for key, value in snapshot["responses"].items() if key.endswith("/history")
    )
    assert sorted(state["version"] for state in history) == [1, 2, 3]
    baseline_requirements = history[0]["requirements"]
    assert not any("liquidated damages" in item["name"].lower() for item in baseline_requirements)
    assert snapshot["analysis"]
    assert snapshot["provenance"]["evaluation_runs"] == []
    deferred = [
        decision
        for url, decisions in snapshot["responses"].items()
        if url.endswith("/decisions")
        for decision in decisions
        if decision["decision"]["decision"] == "defer"
    ]
    assert len(deferred) == 1
    assert len(snapshot["documents"]) == 3
    assert (
        snapshot["provenance"]["tenders"][0]["dataset_classification"]
        == "real_world_public_document"
    )
    assert snapshot["provenance"]["base_commit"]
    assert isinstance(snapshot["provenance"]["working_tree_dirty"], bool)
    assert "synthetic-sequences-v1" in " ".join(snapshot["provenance"]["limitations"])
