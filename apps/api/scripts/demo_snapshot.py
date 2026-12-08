"""Record real PDF extractions once, then generate an API-driven public demo.

Run from apps/api. URL keys are path plus query pairs sorted by key, then value; fragments
are omitted. Single-ID evidence responses retain the API's {evidence/items, missing_ids}
envelope so the browser can concatenate them for arbitrary ID batches.
"""

import argparse
import hashlib
import itertools
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import uuid4

import pdfplumber
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.api.config import DocumentAPISettings  # noqa: E402
from app.db.config import get_database_settings  # noqa: E402
from app.db.models import TenderRecord  # noqa: E402
from app.db.session import create_database_engine  # noqa: E402
from app.documents.storage import LocalBlobStorage  # noqa: E402
from app.evaluation.tenderdiff_adapter import (  # noqa: E402
    RecordedExtractionProvider,
    RecordingExtractionProvider,
)
from app.extraction.instructions import PROMPT_VERSION, prompt  # noqa: E402
from app.extraction.models import ExtractionOutput  # noqa: E402
from app.extraction.provider import (  # noqa: E402
    ExtractionMetadata,
    ExtractionRequest,
    ExtractionResult,
    LLMSettings,
    OpenAIExtractionProvider,
    PdfExtractionInput,
)
from app.main import create_app  # noqa: E402

SCHEMA = "tenderdiff-demo-snapshot-v1"
STAMP = "2026-12-01T12:00:00+00:00"
ROOT = Path(__file__).resolve().parents[3]
SOURCES = Path(__file__).resolve().parents[1] / "demo/sources"
LOCAL_SOURCES = ROOT / ".local/demo-source"
ATTRIBUTION = (
    "Publicly accessible procurement documents; no redistribution license verified; "
    "published at the repository owner's discretion; no affiliation with or "
    "endorsement by the issuer"
)
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
DEFAULT_DEFER_RATIONALE = (
    "Scripted demo decision (not a human review): left deferred; the answer clarifies "
    "without clearly changing a requirement."
)
REVIEW_PROVENANCE = (
    "Amendment proposals were accepted, classified, or deferred, and some proposed "
    "categories approved, by the maintainer's AI agent from a committed decision table "
    "(review-decisions.json), not by human review."
)
FORBIDDEN = re.compile(
    r"/Users/|/home/|/private/|/tmp/|localhost|127\.0\.0\.1|postgresql|"
    r"sk-[A-Za-z0-9_-]+|OPENAI|password",
    re.IGNORECASE,
)


def load_sources(sources_root: Path = SOURCES) -> list[tuple[Path, dict]]:
    sources = []
    for path in sorted(sources_root.glob("*/source.json")):
        source = json.loads(path.read_text())
        if source["attribution"] != ATTRIBUTION:
            raise ValueError(f"Attribution mismatch: {path}")
        if [doc["amendment_order"] for doc in source["documents"]] != [
            None,
            *range(1, len(source["documents"])),
        ]:
            raise ValueError(f"Document order mismatch: {path}")
        for doc in source["documents"]:
            pdf = path.parent / doc["filename"]
            if not pdf.is_file() or hashlib.sha256(pdf.read_bytes()).hexdigest() != doc["sha256"]:
                raise ValueError(f"Source PDF digest mismatch: {pdf}")
        sources.append((path.parent, source))
    if not sources:
        raise ValueError(f"No demo sources in {sources_root}")
    return sources


def _source_emails(sources: list[tuple[Path, dict]]) -> set[str]:
    emails = set()
    for directory, source in sources:
        for doc in source["documents"]:
            with pdfplumber.open(directory / doc["filename"]) as pdf:
                for page in pdf.pages:
                    emails.update(EMAIL.findall(page.extract_text() or ""))
    return emails


def _pdf_emails(paths) -> set[str]:
    emails = set()
    for path in paths:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                emails.update(EMAIL.findall(page.extract_text() or ""))
    return emails


def record(
    *,
    allow_live: bool,
    max_calls: int,
    sources_root: Path = SOURCES,
    local_root: Path = LOCAL_SOURCES,
    provider=None,
) -> int:
    if not allow_live:
        raise ValueError("Live recording requires --allow-live")
    manifests = [
        (path.parent, json.loads(path.read_text()))
        for path in sorted(sources_root.glob("*/source.json"))
    ]
    if not manifests:
        raise ValueError(f"No demo sources in {sources_root}")
    pending = [
        (directory, doc)
        for directory, source in manifests
        for doc in source["documents"]
        if not (directory / "extractions" / f"{doc['key']}.json").exists()
    ]
    if max_calls < 0:
        raise ValueError("--max-calls must be zero or greater")
    if len(pending) > max_calls:
        raise ValueError(f"Recording needs {len(pending)} calls; --max-calls is {max_calls}")
    for directory, doc in pending:
        marker = directory / "extractions" / f"{doc['key']}.pending"
        if marker.exists():
            raise ValueError(
                f"Previous live call may have occurred; inspect {marker} before retrying"
            )
    for directory, source in manifests:
        local = local_root / source["local_source_dir"]
        for doc in source["documents"]:
            content = (local / doc["filename"]).read_bytes()
            if hashlib.sha256(content).hexdigest() != doc["sha256"]:
                raise ValueError(f"Local source digest mismatch: {local / doc['filename']}")
            target = directory / doc["filename"]
            if target.exists() and target.read_bytes() != content:
                raise ValueError(f"Committed source differs from local input: {target}")
            if not target.exists():
                target.write_bytes(content)
    load_sources(sources_root)
    if not pending:
        return 0
    if provider is None:
        provider = OpenAIExtractionProvider(LLMSettings(retry_limit=0))
    recording = RecordingExtractionProvider(provider)
    for directory, doc in pending:
        content = (directory / doc["filename"]).read_bytes()
        path = directory / "extractions" / f"{doc['key']}.json"
        path.parent.mkdir(exist_ok=True)
        marker = path.with_suffix(".pending")
        marker.open("x").close()  # A crash must not silently authorize another paid call.
        result = recording.extract(
            ExtractionRequest(
                instructions=prompt("native_pdf"),
                input=PdfExtractionInput(filename=doc["filename"], content=content),
            )
        )
        if result.metadata.provider != "openai" or result.metadata.retry_limit != 0:
            raise ValueError(
                f"Expected a zero-retry live model result for {directory.name}/{doc['key']}"
            )
        payload = {
            "source_sha256": doc["sha256"],
            "prompt_version": PROMPT_VERSION,
            "recorded_at": datetime.now(UTC).isoformat(),
            "output": result.output.model_dump(mode="json"),
            # Provider log identifiers are not needed to replay and should not be published.
            "provider_metadata": asdict(
                replace(result.metadata, request_id=None, response_id=None)
            ),
        }
        with path.open("x") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True, ensure_ascii=False)
            stream.write("\n")
        marker.unlink()
    return len(pending)


def load_recordings(sources: list[tuple[Path, dict]]) -> dict[str, ExtractionResult]:
    output_type = TypeAdapter(ExtractionOutput)
    recorded = {}
    for directory, source in sources:
        for doc in source["documents"]:
            path = directory / "extractions" / f"{doc['key']}.json"
            if not path.is_file():
                raise ValueError(f"Missing live extraction recording: {path}")
            value = json.loads(path.read_text())
            if value["source_sha256"] != doc["sha256"] or value["prompt_version"] != PROMPT_VERSION:
                raise ValueError(f"Stale extraction recording: {path}")
            metadata = ExtractionMetadata(**value["provider_metadata"])
            if metadata.provider != "openai" or metadata.retry_limit != 0:
                raise ValueError(f"Recording is not a zero-retry live model result: {path}")
            recorded[doc["sha256"]] = ExtractionResult(
                output=output_type.validate_json(json.dumps(value["output"])), metadata=metadata
            )
    return recorded


def load_review_decisions(directory: Path, source: dict) -> dict[str, dict[int, dict]]:
    path = directory / "review-decisions.json"
    value = json.loads(path.read_text())
    amendment_keys = {
        document["key"] for document in source["documents"] if document["kind"] == "amendment"
    }
    if not isinstance(value, dict) or set(value) - amendment_keys:
        raise ValueError(f"Invalid review decision document keys: {path}")
    decisions = {}
    for document_key, rows in value.items():
        if not isinstance(rows, dict):
            raise ValueError(f"Invalid review decision rows: {path}#{document_key}")
        decisions[document_key] = {}
        for index, decision in rows.items():
            try:
                proposal_index = int(index)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid proposal index: {path}#{document_key}/{index}") from exc
            if (
                str(proposal_index) != index
                or proposal_index < 0
                or not isinstance(decision, dict)
                or decision.get("decision") not in {"accept", "defer"}
                or set(decision)
                - {
                    "decision",
                    "resolved_intent",
                    "target",
                    "target_fact",
                    "approve_category",
                    "rationale",
                }
                or not isinstance(decision.get("rationale"), str)
                or not decision["rationale"].strip()
                or (
                    decision["decision"] == "accept"
                    and decision.get("resolved_intent") not in {None, "add", "update"}
                )
                or (decision["decision"] == "defer" and set(decision) != {"decision", "rationale"})
                or (
                    "target" in decision
                    and (not isinstance(decision["target"], str) or not decision["target"].strip())
                )
                or (
                    "approve_category" in decision
                    and not isinstance(decision["approve_category"], bool)
                )
                or (decision["decision"] == "defer" and "target" in decision)
                or (
                    "target_fact" in decision
                    and (
                        not isinstance(decision["target_fact"], str)
                        or not decision["target_fact"].strip()
                        or "target" in decision
                        or "approve_category" in decision
                    )
                )
            ):
                raise ValueError(f"Invalid review decision: {path}#{document_key}/{index}")
            decisions[document_key][proposal_index] = decision
    return decisions


def normalize_url(url: str) -> str:
    """Drop the fragment and sort query pairs by key then value, retaining repeated keys."""
    parts = urlsplit(url)
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return parts.path + (f"?{query}" if query else "")


def checked(client: TestClient, method: str, url: str, **kwargs):
    response = client.request(method, url, **kwargs)
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"{method} {normalize_url(url)}: {response.status_code} {response.text}")
    return response.json()


def evidence_references(responses: dict, analysis: list[dict]) -> dict[str, str]:
    """Map each referenced evidence ID to one recorded tender URL that uses it."""
    found = {}

    def walk(value, url):
        if isinstance(value, list):
            for item in value:
                walk(item, url)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key == "evidence_id" and isinstance(item, str):
                    found.setdefault(item, url)
                elif key == "evidence_ids" and isinstance(item, list):
                    for identifier in item:
                        found.setdefault(identifier, url)
                walk(item, url)

    for url, body in responses.items():
        if not url.startswith("/api/evaluations/"):
            walk(body, url)
    for item in analysis:
        walk(item["response"], f"/api/tenders/{item['response']['tender_id']}/analysis")
    return found


def validate_snapshot(
    snapshot: dict, output: Path, *, allowed_emails: set[str] | None = None
) -> None:
    if snapshot.get("schema_version") != SCHEMA:
        raise ValueError("Unexpected demo snapshot schema")
    tenders = snapshot["provenance"]["tenders"]
    if not tenders or sum(bool(item["primary"]) for item in tenders) != 1:
        raise ValueError("Demo provenance needs one primary tender")
    if any(
        item["dataset_classification"] != "real_world_public_document"
        or item["extraction"]["classification"] != "live_model_recorded"
        or item["review_decisions"] != "scripted"
        or item["attribution"] != ATTRIBUTION
        for item in tenders
    ):
        raise ValueError("Demo provenance classification mismatch")

    def safety(value):
        if isinstance(value, dict):
            for item in value.values():
                safety(item)
        elif isinstance(value, list):
            for item in value:
                safety(item)
        elif isinstance(value, str):
            if value != "openai":  # Provider identity is expected; credentials are not.
                match = FORBIDDEN.search(value)
                if match:
                    raise ValueError(f"Unsafe demo content: {match.group()}")
            for email in EMAIL.findall(value):
                if email not in allowed_emails:
                    raise ValueError(f"Unsafe demo email: {email}")

    responses = snapshot["responses"]
    if any(normalize_url(url) != url for url in responses):
        raise ValueError("Response URL is not normalized")
    documents = {row["document_id"]: row for tender in tenders for row in tender["documents"]}
    if set(documents) != set(snapshot["documents"]):
        raise ValueError("Document manifest mismatch")
    for document_id, name in snapshot["documents"].items():
        path = output / name
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != documents[document_id]["sha256"]
        ):
            raise ValueError(f"PDF digest mismatch: {document_id}")
    if allowed_emails is None:
        allowed_emails = _pdf_emails(output / name for name in snapshot["documents"].values())
    safety(snapshot)
    histories = [value for key, value in responses.items() if key.endswith("/history")]
    if len(histories) != len(tenders):
        raise ValueError("Tender history count mismatch")
    states = {row["id"] for history in histories for row in history}
    executions = {
        row["id"]
        for key, value in responses.items()
        if "/verification-executions?" in key
        for row in value
    }
    evidence = set(snapshot["evidence_by_id"])
    references = {
        "document_id": set(documents),
        "source_document_id": set(documents),
        "source_document_ids": set(documents),
        "original_source_document_id": set(documents),
        "state_id": states,
        "prior_state_id": states,
        "from_state_id": states,
        "to_state_id": states,
        "baseline_state_id": states,
        "target_state_id": states,
        "verification_id": executions,
        "verification_execution_id": executions,
        "evidence_id": evidence,
        "evidence_ids": evidence,
    }

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key in {"prior_state", "resulting_state"} and isinstance(item, dict):
                    if item.get("id") not in states:
                        raise ValueError(f"Unresolved {key}: {item.get('id')}")
                if key in references and item is not None:
                    ids = item if isinstance(item, list) else [item]
                    if any(identifier not in references[key] for identifier in ids):
                        raise ValueError(f"Unresolved {key}: {item}")
                walk(item)

    for key, value in responses.items():
        if key.startswith("/api/evaluations/"):
            continue  # Evaluation case source IDs identify separate synthetic dataset documents.
        walk(value)
    for item in snapshot["analysis"]:
        walk(item)
    for identifier, result in snapshot["evidence_by_id"].items():
        if len(result["evidence"]) != 1 or result["evidence"][0]["id"] != identifier:
            raise ValueError(f"Evidence lookup mismatch: {identifier}")
        walk(result)
    for identifier, result in snapshot["excerpts_by_id"].items():
        if len(result["items"]) != 1 or result["items"][0]["evidence"]["id"] != identifier:
            raise ValueError(f"Excerpt lookup mismatch: {identifier}")
        walk(result)


def _read(client: TestClient, responses: dict, url: str):
    value = checked(client, "GET", url)
    responses[normalize_url(url)] = value
    return value


def _record_evidence(client: TestClient, base: str, responses: dict, analysis: list[dict]):
    evidence_by_id = {}
    excerpts_by_id = {}
    for identifier, referring_url in sorted(evidence_references(responses, analysis).items()):
        evidence_response = checked(client, "GET", f"{base}/evidence?ids={identifier}")
        if (
            evidence_response["missing_ids"]
            or len(evidence_response["evidence"]) != 1
            or evidence_response["evidence"][0]["id"] != identifier
        ):
            raise ValueError(f"Evidence {identifier} referenced by {referring_url} is unavailable")
        evidence_by_id[identifier] = evidence_response
        excerpts_by_id[identifier] = checked(
            client, "GET", f"{base}/evidence/excerpts?ids={identifier}"
        )
    return evidence_by_id, excerpts_by_id


def _defer(
    client: TestClient,
    base: str,
    execution_id: str,
    rationale: str = DEFAULT_DEFER_RATIONALE,
) -> None:
    checked(
        client,
        "POST",
        f"{base}/verification-executions/{execution_id}/decisions",
        json={
            "decision": "defer",
            "rationale": rationale,
            "decided_at": STAMP,
        },
    )


def _is_amendment_proposal(execution: dict) -> bool:
    inputs = execution["verification"]["inputs"]
    return (
        inputs["document_kind"] == "amendment" and inputs["candidate"]["collection"] == "proposals"
    )


def _has_unique_amendment_evidence(execution: dict) -> bool:
    return execution["verification"]["source_match"]["status"] == "unique"


def _select_target_id(requirements: list[dict], target_key: str) -> str:
    # The decision table names the target explicitly; exact-name discovery may miss it when the
    # amendment words the target differently, so it is not required (as for fact targets).
    matches = [item["id"] for item in requirements if item["name"] == target_key]
    if len(matches) != 1:
        raise ValueError(f"Target key {target_key!r} matched {len(matches)} prior requirements")
    return matches[0]


def _select_fact_id(facts: list[dict], field_name: str) -> str:
    """Select the prior-state fact row named exactly by the decision table; never infer one."""
    matches = [item["id"] for item in facts if item["field_name"] == field_name]
    if len(matches) != 1:
        raise ValueError(f"Fact target {field_name!r} matched {len(matches)} accepted facts")
    return matches[0]


def _category_approval(proposal: dict, decision: dict) -> dict | None:
    if not decision.get("approve_category"):
        return None
    if proposal["intent"] == "remove":
        raise ValueError("Category approval is unavailable for removal proposals")
    return {
        "category": {"action": "approved", "value": proposal["category"]},
        "normalized": {"action": "unknown"},
    }


def _verification_result_filters():
    for current_state, source_match in itertools.product(
        (None, "current", "unordered", "none"),
        (None, "unique", "ambiguous", "not_matched", "unassessed"),
    ):
        yield {
            key: value
            for key, value in (
                ("current_state", current_state),
                ("source_match", source_match),
            )
            if value is not None
        }


def _parse_artifact_needed(parse_run_id: str, executions: list[dict]) -> bool:
    return any(
        (execution["verification"]["inputs"].get("parse_artifact") or {}).get("run_id")
        == parse_run_id
        and any(
            location.get("representation") == "table_cell"
            for location in execution["verification"]["source_match"].get("locations", [])
        )
        for execution in executions
    )


def _review_request(client: TestClient, url: str, body: dict) -> tuple[dict | None, str | None]:
    response = client.post(url, json=body)
    if response.status_code == 409:
        error = response.json().get("error", {})
        return None, error.get("code", response.text)
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f"POST {normalize_url(url)}: {response.status_code} {response.text}")
    return response.json(), None


def _analysis_requests(history: list[dict], proposal_run_ids: list[str]):
    for earlier, later in itertools.combinations(history, 2):
        for count in range(len(proposal_run_ids) + 1):
            for selected_runs in itertools.combinations(proposal_run_ids, count):
                request = {"baseline_state_id": earlier["id"], "target_state_id": later["id"]}
                if selected_runs:
                    request["proposal_artifact_run_ids"] = list(selected_runs)
                yield request


def generate(
    output: Path,
    *,
    engine=None,
    allow_test_database: bool = False,
    sources_root: Path = SOURCES,
    capture_evaluations: bool = True,
) -> dict:
    settings = get_database_settings()
    expected = "tenderdiff_test" if allow_test_database else "tenderdiff_demo"
    if settings.name != expected:
        raise ValueError(f"Refusing database {settings.name!r}; expected {expected!r}")
    owned_engine = engine is None
    engine = engine or create_database_engine(settings)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    try:
        with factory() as session:
            if session.scalar(select(TenderRecord.id).limit(1)) is not None:
                raise ValueError("Demo database tenders table must be empty")
        sources = load_sources(sources_root)
        provider = RecordedExtractionProvider(load_recordings(sources))
        local = Path(__file__).resolve().parents[3] / ".local/demo"
        local.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="td-demo-blobs-", dir=local) as blob_root:
            storage = LocalBlobStorage(Path(blob_root))
            app = create_app(
                DocumentAPISettings(enabled=True, extraction_enabled=True),
                session_factory=factory,
                storage=storage,
                extraction_provider=provider,
            )
            with TestClient(
                app, headers={"host": "localhost:8000"}, client=("127.0.0.1", 50000)
            ) as client:
                parts = [_drive(client, directory, source, output) for directory, source in sources]
                responses = {
                    key: value for part in parts for key, value in part["responses"].items()
                }
                _read(client, responses, "/api/tenders?limit=100&offset=0")
                evaluations = _record_evaluations(client, responses) if capture_evaluations else []
        base_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=False
        )
        snapshot = {
            "schema_version": SCHEMA,
            "provenance": {
                "generator": "apps/api/scripts/demo_snapshot.py",
                "generated_at": datetime.now(UTC).isoformat(),
                "base_commit": base_commit.stdout.strip() if base_commit.returncode == 0 else None,
                "working_tree_dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None,
                "tenders": [part["tender_provenance"] for part in parts],
                "evaluation_runs": evaluations,
                "limitations": [
                    "Source PDFs are publicly accessible; redistribution permission "
                    "was not verified.",
                    "Extraction outputs are recorded live model results, not validated "
                    "procurement facts.",
                    "Review decisions are scripted demo decisions, not human review.",
                    REVIEW_PROVENANCE,
                    "Evaluation runs use scripted fake providers on synthetic-sequences-v1; "
                    "they are not model or empirical results.",
                    "API-generated IDs and timestamps vary between generations.",
                    "Recorded parse artifacts omit per-span text geometry, which the "
                    "demo interface does not use.",
                ],
            },
            "responses": responses,
            "evidence_by_id": {
                key: value for part in parts for key, value in part["evidence_by_id"].items()
            },
            "excerpts_by_id": {
                key: value for part in parts for key, value in part["excerpts_by_id"].items()
            },
            "analysis": [item for part in parts for item in part["analysis"]],
            "documents": {key: value for part in parts for key, value in part["documents"].items()},
        }
        validate_snapshot(snapshot, output, allowed_emails=_source_emails(sources))
        (output / "snapshot.json").write_text(
            json.dumps(snapshot, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        )
        for pdf in (output / "documents").glob("*.pdf"):
            if f"documents/{pdf.name}" not in snapshot["documents"].values():
                pdf.unlink()
        return snapshot
    finally:
        if owned_engine:
            engine.dispose()


def _drive(client: TestClient, directory: Path, source: dict, output: Path) -> dict:
    responses = {}
    review_decisions = load_review_decisions(directory, source)
    tender = checked(
        client,
        "POST",
        "/api/tenders",
        json={
            "title": source["title"],
            "buyer": source["issuer"],
            "solicitation_number": source["solicitation_number"],
        },
    )
    tender_id = tender["id"]
    base = f"/api/tenders/{tender_id}"
    documents = []
    runs = []
    executions = []
    states = []
    source_ids = []
    for index, source_doc in enumerate(source["documents"]):
        key = source_doc["key"]
        kind = source_doc["kind"]
        filename = source_doc["filename"]
        pdf = (directory / filename).read_bytes()
        data = {"kind": kind}
        if index:
            data["amendment_order"] = str(source_doc["amendment_order"])
        if source_doc["published_at"]:
            data["published_at"] = source_doc["published_at"]
        document = checked(
            client,
            "POST",
            f"{base}/documents",
            files={"file": (filename, pdf, "application/pdf")},
            data=data,
        )
        source_ids.append(document["id"])
        documents.append(document)
        parse = checked(client, "POST", f"/api/documents/{document['id']}/parse-runs")
        extraction = checked(client, "POST", f"/api/documents/{document['id']}/extraction-runs")
        if extraction["outcome"] != "success":
            raise RuntimeError(
                f"Recorded extraction failed for {directory.name}/{key}: {extraction}"
            )
        runs.append((document, parse, extraction))
        artifact = checked(client, "GET", f"/api/extraction-runs/{extraction['id']}/artifact")
        proposals = artifact["output"].get("proposals", [])
        configured_decisions = review_decisions.get(key, {})
        if any(proposal_index >= len(proposals) for proposal_index in configured_decisions):
            raise ValueError(
                f"Review decision references an unknown proposal: {directory.name}/{key}"
            )
        document_executions = []
        for collection in ("metadata", "requirements", "proposals", "instructions"):
            for candidate_index, candidate in enumerate(artifact["output"].get(collection, [])):
                for evidence_index, _ in enumerate(candidate["evidence"]):
                    inputs = {
                        "extraction_run_id": extraction["id"],
                        "extraction_artifact_sha256": extraction["artifact_sha256"],
                        "document_kind": kind,
                        "candidate": {
                            "collection": collection,
                            "candidate_index": candidate_index,
                            "evidence_index": evidence_index,
                        },
                        "source_document_id": document["id"],
                        "source_sha256": document["content_sha256"],
                        "parse_artifact": {
                            "run_id": parse["id"],
                            "artifact_sha256": parse["artifact_sha256"],
                        },
                    }
                    execution = checked(
                        client, "POST", f"{base}/verification-executions", json={"inputs": inputs}
                    )
                    document_executions.append((execution, inputs, candidate))
                    executions.append(execution)
        if not index:
            acceptances = []
            accepted_candidates = set()
            for execution, inputs, _candidate in document_executions:
                candidate_key = (
                    inputs["candidate"]["collection"],
                    inputs["candidate"]["candidate_index"],
                )
                if candidate_key in accepted_candidates:
                    continue
                if execution["verification"]["source_match"]["status"] != "unique":
                    continue
                if execution["policy"]["status"] != "eligible_for_human_decision":
                    continue
                decision = checked(
                    client,
                    "POST",
                    f"{base}/verification-executions/{execution['id']}/decisions",
                    json={
                        "decision": "accept",
                        "rationale": "Scripted demo decision (not a human review)",
                        "decided_at": STAMP,
                    },
                )
                acceptances.append(
                    {
                        "verification": inputs,
                        "verification_id": execution["id"],
                        "decision_id": decision["id"],
                    }
                )
                accepted_candidates.add(candidate_key)
            baseline = checked(
                client,
                "POST",
                f"{base}/baseline",
                json={
                    "request": {
                        "tender_id": tender_id,
                        "source_document_id": document["id"],
                        "source_sha256": document["content_sha256"],
                        "extraction_run_id": extraction["id"],
                        "extraction_artifact_sha256": extraction["artifact_sha256"],
                        "acceptances": acceptances,
                    }
                },
            )
            if baseline["status"] != "initialized":
                raise RuntimeError(f"Baseline unresolved: {baseline['status']}")
        else:
            decisions = []
            preconditions = []
            accepted_execution_ids = []
            prior = checked(client, "GET", f"{base}/state")
            prior_ref = {field: prior[field] for field in ("id", "version", "as_of_order")}
            executions_by_candidate = {}
            for execution, inputs, _candidate in document_executions:
                if inputs["candidate"]["collection"] == "proposals":
                    executions_by_candidate.setdefault(
                        inputs["candidate"]["candidate_index"], []
                    ).append((execution, inputs))
            for candidate_index, _candidate in enumerate(proposals):
                candidate_executions = executions_by_candidate.get(candidate_index, [])
                if not candidate_executions:
                    if "target_fact" in configured_decisions.get(candidate_index, {}):
                        raise RuntimeError(
                            f"No evidence execution for the fact update "
                            f"{directory.name}/{key}/{candidate_index}"
                        )
                    if configured_decisions.get(candidate_index, {}).get("decision") == "accept":
                        print(
                            f"Warning: {directory.name}/{key} proposal {candidate_index}: "
                            "no evidence execution is available; left unresolved."
                        )
                    continue
                table_decision = configured_decisions.get(candidate_index)
                if table_decision is None or table_decision["decision"] == "defer":
                    _defer(
                        client,
                        base,
                        candidate_executions[0][0]["id"],
                        table_decision["rationale"] if table_decision else DEFAULT_DEFER_RATIONALE,
                    )
                    continue

                eligible = [
                    (execution, inputs)
                    for execution, inputs in candidate_executions
                    if _has_unique_amendment_evidence(execution)
                ]
                if not eligible:
                    reason = "; ".join(
                        f"source_match={execution['verification']['source_match']['status']}"
                        for execution, _inputs in candidate_executions
                    )
                    refusal = f"the evidence was not uniquely matched ({reason})"
                    if "target_fact" in table_decision:
                        raise RuntimeError(
                            f"Fact update {directory.name}/{key}/{candidate_index}: {refusal}"
                        )
                    print(
                        f"Warning: {directory.name}/{key} proposal {candidate_index}: "
                        f"{refusal}; deferred."
                    )
                    _defer(
                        client,
                        base,
                        candidate_executions[0][0]["id"],
                        f"Scripted demo decision (not a human review): left deferred; "
                        f"the listed acceptance was not applied because {refusal}.",
                    )
                    continue

                execution, inputs = eligible[0]
                proposal = checked(
                    client,
                    "GET",
                    f"{base}/verification-executions/{execution['id']}/amendment-proposal",
                )
                original_intent = proposal["proposal"]["intent"]
                resolved_intent = table_decision.get("resolved_intent", original_intent)
                if (
                    original_intent not in {"clarify", "unresolved"}
                    and "resolved_intent" in table_decision
                ):
                    raise ValueError(
                        f"Resolved intent is only valid for clarify/unresolved proposals: "
                        f"{directory.name}/{key}/{candidate_index}"
                    )
                if original_intent in {"clarify", "unresolved"} and resolved_intent not in {
                    "add",
                    "update",
                }:
                    refusal = f"proposal intent {original_intent} requires an add/update resolution"
                    if "target_fact" in table_decision:
                        raise RuntimeError(
                            f"Fact target refused for {directory.name}/{key}/{candidate_index}: "
                            f"{refusal}"
                        )
                    print(
                        f"Warning: {directory.name}/{key} proposal {candidate_index}: "
                        f"{refusal}; deferred."
                    )
                    _defer(
                        client,
                        base,
                        execution["id"],
                        f"Scripted demo decision (not a human review): left deferred; {refusal}.",
                    )
                    continue
                if original_intent not in {"clarify", "unresolved", "add", "update", "remove"}:
                    raise ValueError(f"Unsupported proposal intent {original_intent!r}")
                if (
                    "target" in table_decision or "target_fact" in table_decision
                ) and resolved_intent != "update":
                    raise ValueError(
                        f"Target keys only apply to accepted updates: "
                        f"{directory.name}/{key}/{candidate_index}"
                    )
                review = {
                    "version": "amendment-review-v1",
                    "id": str(uuid4()),
                    "decision": "accept",
                    "tender_id": tender_id,
                    "source_document_id": document["id"],
                    "source_sha256": document["content_sha256"],
                    "verification_execution_id": execution["id"],
                    "verification_inputs": inputs,
                    "proposal_sha256": proposal["proposal_sha256"],
                    "prior_state": prior_ref,
                    "rationale": table_decision["rationale"],
                    "reviewed_at": STAMP,
                    "reviewer": "local_unattributed",
                }
                if original_intent in {"clarify", "unresolved"}:
                    review["resolved_intent"] = resolved_intent
                metadata_approval = _category_approval(proposal["proposal"], table_decision)
                if metadata_approval:
                    review["version"] = "amendment-review-v2"
                    review["metadata_approval"] = metadata_approval
                if resolved_intent == "add":
                    name = proposal["proposal"].get("target_description")
                    if not isinstance(name, str) or not name.strip():
                        refusal = "the proposal has no approved addition name"
                        print(
                            f"Warning: {directory.name}/{key} proposal {candidate_index}: "
                            f"{refusal}; deferred."
                        )
                        _defer(
                            client,
                            base,
                            execution["id"],
                            "Scripted demo decision (not a human review): left deferred; "
                            f"{refusal}.",
                        )
                        continue
                    review["approved_addition_name"] = name

                resolve_body = {
                    "prior_state": prior_ref,
                    "source_document_ids": source_ids,
                    "decision": review,
                }
                fact_key = table_decision.get("target_fact")
                if fact_key:
                    # The fact row identity is per snapshot, so it is read from this prior state.
                    try:
                        review["selected_fact_id"] = _select_fact_id(
                            prior.get("accepted_facts", []), fact_key
                        )
                    except ValueError as exc:
                        raise ValueError(
                            f"Could not resolve fact target for "
                            f"{directory.name}/{key}/{candidate_index}: {exc}"
                        ) from exc
                elif resolved_intent == "update":
                    target_key = table_decision.get("target")
                    if not target_key:
                        raise ValueError(
                            f"Accepted update lacks a stable target key: "
                            f"{directory.name}/{key}/{candidate_index}"
                        )
                    try:
                        review["selected_target_id"] = _select_target_id(
                            prior.get("requirements", []), target_key
                        )
                    except ValueError as exc:
                        raise ValueError(
                            f"Could not uniquely resolve target for "
                            f"{directory.name}/{key}/{candidate_index}: {exc}"
                        ) from exc
                resolved, refusal = _review_request(
                    client, f"{base}/amendments/resolve", resolve_body
                )
                if refusal or resolved["status"] != "resolved" or resolved["preconditions"] is None:
                    refusal = refusal or resolved.get("reason", resolved["status"])
                    if fact_key:
                        raise RuntimeError(
                            f"Backend refused the fact update "
                            f"{directory.name}/{key}/{candidate_index}: {refusal}"
                        )
                    print(
                        f"Warning: {directory.name}/{key} proposal {candidate_index}: "
                        f"backend refused acceptance ({refusal}); deferred."
                    )
                    _defer(
                        client,
                        base,
                        execution["id"],
                        f"Scripted demo decision (not a human review): left deferred; "
                        f"the backend refused acceptance ({refusal}).",
                    )
                    continue
                decisions.append(review)
                preconditions.append(resolved["preconditions"])
                accepted_execution_ids.append(execution["id"])
            if decisions:
                applied, refusal = _review_request(
                    client,
                    f"{base}/amendments/apply",
                    {
                        "expected": prior_ref,
                        "decisions": decisions,
                        "preconditions": preconditions,
                    },
                )
                if refusal or applied["status"] != "applied":
                    refusal = refusal or f"application returned {applied['status']}"
                    if any("selected_fact_id" in decision for decision in decisions):
                        raise RuntimeError(
                            f"Backend refused amendment application with a fact update "
                            f"{directory.name}/{key}: {refusal}"
                        )
                    for execution_id in accepted_execution_ids:
                        print(
                            f"Warning: {directory.name}/{key}: backend refused amendment "
                            f"application ({refusal}); deferred execution {execution_id}."
                        )
                        _defer(
                            client,
                            base,
                            execution_id,
                            f"Scripted demo decision (not a human review): left deferred; "
                            f"the backend refused amendment application ({refusal}).",
                        )
        state = checked(client, "GET", f"{base}/state")
        states.append(state)
    if not states or states[0]["version"] != 1:
        raise RuntimeError("Baseline state was not established")
    output.mkdir(parents=True, exist_ok=True)
    (output / "documents").mkdir(exist_ok=True)
    manifest = {}
    dataset_docs = []
    for source_doc, document in zip(source["documents"], documents, strict=True):
        name = f"documents/{document['id']}.pdf"
        (output / name).write_bytes((directory / source_doc["filename"]).read_bytes())
        manifest[document["id"]] = name
        dataset_docs.append(
            {
                "document_id": document["id"],
                "filename": document["filename"],
                "kind": document["kind"],
                "amendment_order": document["amendment_order"],
                "sha256": document["content_sha256"],
                "official_url": source_doc["official_url"],
                "published_at": source_doc["published_at"],
                "attribution": ATTRIBUTION,
            }
        )
    _read(client, responses, base)
    _read(client, responses, f"{base}/documents?limit=100&offset=0")
    for document, parse, extraction in runs:
        did = document["id"]
        _read(client, responses, f"/api/documents/{did}")
        _read(client, responses, f"/api/documents/{did}/parse-runs?limit=100&offset=0")
        _read(client, responses, f"/api/documents/{did}/extraction-runs?limit=100&offset=0")
        if _parse_artifact_needed(parse["id"], executions):
            artifact = _read(client, responses, f"/api/parse-runs/{parse['id']}/artifact")
            # The UI reads only table cells from parse artifacts; per-span geometry
            # tripled the snapshot, so it is omitted and disclosed in the limitations.
            for page in artifact["pages"]:
                page["spans"] = []
        _read(client, responses, f"/api/extraction-runs/{extraction['id']}/artifact")
        _read(
            client,
            responses,
            f"{base}/verification-executions?extraction_run_id={extraction['id']}&limit=100&offset=0",
        )
        scope = (
            f"{base}/verification-results?extraction_run_id={extraction['id']}"
            f"&parse_run_id={parse['id']}"
        )
        for filters in _verification_result_filters():
            offset = 0
            while True:
                params = {"limit": "100", "offset": str(offset), **filters}
                page = _read(client, responses, scope + "&" + urlencode(params))
                offset += len(page["items"])
                if not page["items"] or offset >= page["total_matching"]:
                    break
        offset = 0
        while True:
            params = {
                "reverification_eligible": "true",
                "limit": "500",
                "offset": str(offset),
            }
            page = _read(client, responses, scope + "&" + urlencode(params))
            offset += len(page["items"])
            if not page["items"] or offset >= page["total_matching"]:
                break
    for execution in executions:
        path = f"{base}/verification-executions/{execution['id']}"
        _read(client, responses, path)
        _read(client, responses, path + "/decisions")
        _read(client, responses, path + "/effective-decision")
        if _is_amendment_proposal(execution):
            for suffix in ("amendment-proposal", "amendment-blockers", "amendment-application"):
                _read(client, responses, path + "/" + suffix)
    _read(client, responses, f"{base}/state")
    history = _read(client, responses, f"{base}/history")
    for suffix in ("conflicts", "issues", "coverage"):
        _read(client, responses, f"{base}/{suffix}")
    analysis = []
    proposal_run_ids = sorted(
        extraction["id"]
        for _, _, extraction in runs[1:]
        if extraction["outcome"] == "success" and extraction["artifact_available"]
    )
    for request in _analysis_requests(history, proposal_run_ids):
        analysis.append(
            {
                "request": request,
                "response": checked(client, "POST", f"{base}/analysis", json=request),
            }
        )
    evidence_by_id, excerpts_by_id = _record_evidence(client, base, responses, analysis)
    recordings = [
        json.loads((directory / "extractions" / f"{doc['key']}.json").read_text())
        for doc in source["documents"]
    ]
    return {
        "responses": responses,
        "evidence_by_id": evidence_by_id,
        "excerpts_by_id": excerpts_by_id,
        "analysis": analysis,
        "documents": manifest,
        "tender_provenance": {
            "tender_id": tender_id,
            "title": source["title"],
            "issuer": source["issuer"],
            "solicitation_number": source["solicitation_number"],
            "official_urls": source["official_urls"],
            "attribution": source["attribution"],
            "notes": source.get("notes", []),
            "primary": source["primary"],
            "dataset_classification": "real_world_public_document",
            "extraction": {
                "classification": "live_model_recorded",
                "model": sorted(
                    {row["provider_metadata"]["requested_model"] for row in recordings}
                ),
                "prompt_version": PROMPT_VERSION,
                "recorded_at": [row["recorded_at"] for row in recordings],
            },
            "review_decisions": "scripted",
            "amendment_review_provenance": REVIEW_PROVENANCE,
            "documents": dataset_docs,
        },
    }


def _record_evaluations(client: TestClient, responses: dict) -> list[dict]:
    evaluation_runs = []
    for mode in ("extraction", "end_to_end"):
        page = _read(client, responses, f"/api/evaluations/runs?mode={mode}")
        if not page["runs"]:
            raise RuntimeError(f"Missing scripted {mode} evaluation run")
        for row in page["runs"]:
            if (
                row["provider_kind"] != "scripted_fake"
                or row["dataset_id"] != "synthetic-sequences-v1"
            ):
                raise RuntimeError(
                    "Demo evaluation runs must use scripted synthetic-sequences-v1 data"
                )
            detail = _read(client, responses, f"/api/evaluations/runs/{row['id']}")
            run = detail["run"]
            evaluation_runs.append(
                {
                    "id": row["id"],
                    "mode": mode,
                    "dataset": row["dataset_id"],
                    "provider_classification": row["provider_kind"],
                }
            )
            for case in run["cases"]:
                _read(
                    client, responses, f"/api/evaluations/runs/{row['id']}/cases/{case['case_id']}"
                )
    return evaluation_runs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command")
    record_parser = subcommands.add_parser("record")
    record_parser.add_argument("--allow-live", action="store_true")
    record_parser.add_argument("--max-calls", type=int, required=True)
    generate_parser = subcommands.add_parser("generate")
    generate_parser.add_argument("output", nargs="?", type=Path, default=ROOT / "apps/web/src/demo")
    arguments = parser.parse_args()
    if arguments.command == "record":
        count = record(allow_live=arguments.allow_live, max_calls=arguments.max_calls)
        print(f"Recorded {count} documents")
    elif arguments.command in {None, "generate"}:
        destination = (
            arguments.output if arguments.command == "generate" else ROOT / "apps/web/src/demo"
        )
        generate(destination)
