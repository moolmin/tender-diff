"""Replay tiny recorded outputs through the real API and PostgreSQL."""

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, replace

import pytest
from conftest import make_pdf
from pydantic import TypeAdapter
from sqlalchemy import text

from app.extraction.instructions import PROMPT_VERSION, prompt
from app.extraction.models import ExtractionOutput
from app.extraction.provider import ExtractionRequest, FakeExtractionProvider, PdfExtractionInput
from scripts.demo_snapshot import ATTRIBUTION, generate
from scripts.lifecycle_fixture import OUTPUTS, PAGES

pytest_plugins = ("test_persistence_integration",)
pytestmark = pytest.mark.integration


def _write_sample(directory, decisions, texts=PAGES, outputs=OUTPUTS):
    (directory / "extractions").mkdir(parents=True)
    documents = []
    for order, (key, pages) in enumerate(texts.items()):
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
        output = TypeAdapter(ExtractionOutput).validate_json(json.dumps(outputs[key][1]))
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
    (directory / "review-decisions.json").write_text(json.dumps(decisions))


def test_demo_generator_api_lifecycle(migrated_schema, tmp_path):
    engine, _ = migrated_schema
    directory = tmp_path / "sources" / "sample"
    _write_sample(
        directory,
        {
            "amendment-1": {
                "0": {
                    "decision": "accept",
                    "target": "Minimum supply quantity",
                    "rationale": "The cited quantity changes the baseline requirement.",
                },
                "1": {
                    "decision": "accept",
                    "approve_category": True,
                    "rationale": "The cited site visit adds a new mandatory requirement.",
                },
            },
            "amendment-2": {
                "0": {
                    "decision": "accept",
                    "target": "Bid security",
                    "rationale": "The cited amount changes the baseline bid security.",
                }
            },
        },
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
    # The category-approved site visit addition has determinable materiality.
    assert any(
        finding["materiality"] != "undetermined"
        for entry in snapshot["analysis"]
        for finding in entry["response"]["findings"]
    )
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


def test_demo_generator_updates_an_explicitly_named_fact(migrated_schema, tmp_path):
    engine, _ = migrated_schema
    # The generator requires an empty tenders table; the schema is shared within this module.
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE tenders CASCADE"))
    closing = "Proposals close at 2:00 p.m. local time, April 30 2027."
    extension = "The proposal closing is extended to 2:00 p.m., May 14 2027."
    second = "The proposal closing is extended again to 2:00 p.m., May 28 2027."
    pages = {
        **PAGES,
        "original": (
            PAGES["original"][0].replace("Submission deadline: 2027-04-30.", closing),
            *PAGES["original"][1:],
        ),
        "amendment-1": (PAGES["amendment-1"][0] + " " + extension,),
        "amendment-2": (PAGES["amendment-2"][0] + " " + second,),
    }
    original = deepcopy(OUTPUTS["original"][1])
    original["metadata"] = [
        {
            "category": "date",
            "name": "Proposal closing",
            "status": "extracted",
            "extracted_value": "2:00 p.m. local time, April 30 2027",
            "evidence": [{"page_number": 1, "quote": closing}],
        }
    ]
    amendment = deepcopy(OUTPUTS["amendment-1"][1])
    amendment["proposals"].append(
        {
            "intent": "update",
            "category": "date",
            "target_description": "Proposal closing date",
            "previous_value": None,
            "proposed_value": "2:00 p.m., May 14 2027",
            "evidence": [{"page_number": 1, "quote": extension}],
        }
    )
    later = deepcopy(OUTPUTS["amendment-2"][1])
    later["proposals"].append(
        {
            "intent": "update",
            "category": "date",
            "target_description": "Proposal closing date",
            "previous_value": None,
            "proposed_value": "2:00 p.m., May 28 2027",
            "evidence": [{"page_number": 1, "quote": second}],
        }
    )
    outputs = {
        **OUTPUTS,
        "amendment-2": (OUTPUTS["amendment-2"][0], later),
        "original": (OUTPUTS["original"][0], original),
        "amendment-1": (OUTPUTS["amendment-1"][0], amendment),
    }
    directory = tmp_path / "sources" / "sample"
    _write_sample(
        directory,
        {
            "amendment-1": {
                "2": {
                    "decision": "accept",
                    "target_fact": "Proposal closing",
                    "rationale": "Scripted decision naming the closing-date fact.",
                }
            },
            # The v2 fact row differs from v1; the generator re-reads it per amendment.
            "amendment-2": {
                "2": {
                    "decision": "accept",
                    "target_fact": "Proposal closing",
                    "rationale": "Scripted decision naming the closing-date fact again.",
                }
            },
        },
        pages,
        outputs,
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
    history = sorted(history, key=lambda state: state["version"])
    assert [state["version"] for state in history] == [1, 2, 3]
    values = [[fact["value"]["value"] for fact in state["accepted_facts"]] for state in history]
    assert values == [
        ["2:00 p.m. local time, April 30 2027"],
        ["2:00 p.m., May 14 2027"],
        ["2:00 p.m., May 28 2027"],
    ]
    (full,) = (
        entry["response"]
        for entry in snapshot["analysis"]
        if (entry["response"]["baseline_version"], entry["response"]["target_version"]) == (1, 3)
        and entry["response"]["proposal_selection"]["status"] == "not_requested"
    )
    findings = sorted(
        (item for item in full["findings"] if item.get("fact_lineage_id")),
        key=lambda item: item["to_state_id"] == history[2]["id"],
    )
    assert [item["fact_lineage_id"] for item in findings] == [
        history[0]["accepted_facts"][0]["id"]
    ] * 2
    assert findings[0]["superseded_by_finding_id"] == findings[1]["finding_id"]
