"""Execute a dataset case through TenderDiff's real in-process HTTP API."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import TypeAdapter

from app.evaluation.datasets import SequenceCase, provider_input_view
from app.evaluation.predictions import (
    CandidateDiagnostic,
    MethodCasePrediction,
    PredictedEvidence,
    PredictedFlag,
    PredictedItem,
    PredictedOperation,
)
from app.evaluation.reviewers import (
    ORACLE_REVIEWER_VERSION,
    ReviewChoice,
    oracle_candidate,
    oracle_target_id,
    policy_original,
    policy_proposal,
)
from app.extraction.models import ExtractionOutput
from app.extraction.provider import (
    ExtractionProviderError,
    ExtractionResult,
    FakeExtractionProvider,
)

_EXTRACTION_OUTPUT = TypeAdapter(ExtractionOutput)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(api[_-]?key|authorization|access[_-]?token|password)(\s*[:=]\s*)[^\s,}]+"
)
_CREDENTIAL_URL = re.compile(r"(?i)(://[^:/@\s]+:)[^@/\s]+@")


def _failure_detail(exc: Exception) -> str:
    detail = str(exc)
    detail = _SECRET_ASSIGNMENT.sub(r"\1\2[redacted]", detail)
    detail = _CREDENTIAL_URL.sub(r"\1[redacted]@", detail)
    detail = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}", "[redacted]", detail)
    return detail[:500]


class ScriptedExtractionProvider:
    """Map immutable upload digests to hand-authored extraction fixtures."""

    provider_kind = "scripted_fake"

    def __init__(self, outputs_by_sha256: dict[str, dict]):
        self.outputs = {
            key: _EXTRACTION_OUTPUT.validate_json(json.dumps(value))
            for key, value in outputs_by_sha256.items()
        }
        self.calls = 0
        self.recorded: dict[str, ExtractionResult] = {}

    def extract(self, request):
        digest = hashlib.sha256(request.input.content).hexdigest()
        try:
            output = self.outputs[digest]
        except KeyError:
            raise ExtractionProviderError("scripted_prediction_missing") from None
        self.calls += 1
        result = FakeExtractionProvider(output).extract(request)
        self.recorded[digest] = result
        return result


class RecordingExtractionProvider:
    """Cache actual first-condition provider results for exact replay in other conditions."""

    def __init__(self, provider):
        self.provider = provider
        self.provider_kind = getattr(provider, "provider_kind", "openai")
        self.recorded: dict[str, ExtractionResult] = {}

    def extract(self, request):
        digest = hashlib.sha256(request.input.content).hexdigest()
        result = self.provider.extract(request)
        self.recorded[digest] = result
        return result


class RecordedExtractionProvider:
    provider_kind = "recorded_replay"

    def __init__(self, recorded: dict[str, ExtractionResult]):
        self.recorded = recorded

    def extract(self, request):
        digest = hashlib.sha256(request.input.content).hexdigest()
        try:
            return self.recorded[digest]
        except KeyError:
            raise ExtractionProviderError("recorded_extraction_missing") from None


def tenderdiff_outputs(case: SequenceCase, dataset_dir: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    prediction_file = dataset_dir / "scripted-predictions" / "extraction.json"
    scripted = json.loads(prediction_file.read_text()) if prediction_file.exists() else {}
    case_outputs = scripted.get(case.case_id, {})
    for document in case.documents:
        output = case_outputs.get(document.document_id)
        if output is not None:
            result[document.sha256] = output
    return result


def canonicalize_state(
    state: dict, evidence: list[dict], document_ids: dict[str, str]
) -> tuple[PredictedItem, ...]:
    evidence_by_id = {str(item["id"]): item for item in evidence}
    rows = []
    for collection, items, name_key in (
        ("requirement", state.get("requirements", []), "name"),
        ("fact", state.get("accepted_facts", []), "field_name"),
    ):
        for item in items:
            refs = tuple(
                PredictedEvidence(
                    document_id=document_ids.get(
                        str(evidence_by_id[eid]["source_document_id"]),
                        str(evidence_by_id[eid]["source_document_id"]),
                    ),
                    page_number=(evidence_by_id[eid].get("location") or {}).get("page"),
                    quote=evidence_by_id[eid].get("quote"),
                )
                for eid in map(str, item.get("evidence_ids", ()))
                if eid in evidence_by_id
            )
            value = item.get("value")
            rows.append(
                PredictedItem(
                    collection=collection,
                    name=item[name_key],
                    category=None,
                    value=canonical_value(value),
                    status="stated",
                    evidence=refs,
                )
            )
    return tuple(rows)


def canonicalize_snapshots(
    snapshots: list[dict | None], evidence: list[dict], document_ids: dict[str, str]
) -> list[tuple[PredictedItem, ...] | None]:
    return [
        None if state is None else canonicalize_state(state, evidence, document_ids)
        for state in snapshots
    ]


def canonical_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    if isinstance(value, bool):
        return "true" if value else "false"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def canonicalize_operations(
    applications: list[dict], history: list[dict], proposal_documents: dict[str, str]
) -> tuple[PredictedOperation, ...]:
    states = {state["version"]: state for state in history}
    result = []
    for response in applications:
        execution_id = str(response["verification_execution_id"])
        for operation in response.get("applications") or ():
            version = operation["resulting_state"]["version"]
            lookup_version = version - 1 if operation["operation_kind"] == "remove" else version
            state = states.get(lookup_version, {})
            target = next(
                (
                    item
                    for item in state.get("requirements", [])
                    if item["id"] == operation["requirement_id"]
                ),
                None,
            )
            if target is None:
                continue
            result.append(
                PredictedOperation(
                    document_id=proposal_documents.get(execution_id, ""),
                    intent=operation["operation_kind"],
                    name=target["name"],
                    value=None
                    if operation["operation_kind"] == "remove"
                    else canonical_value(target.get("value")),
                )
            )
    return tuple(result)


def canonicalize_flags(
    issues: list[dict], conflicts: list[dict], document_ids: dict[str, str], fallback_document: str
) -> tuple[PredictedFlag, ...]:
    flags = []
    for issue in issues:
        doc_id = next(
            (
                mapped
                for source, mapped in document_ids.items()
                if source in issue.get("source_document_ids", [])
            ),
            fallback_document,
        )
        kind = issue.get("kind", "other")
        if kind not in {"conflict", "ambiguity", "unsupported", "unresolved_target"}:
            kind = "other"
        flags.append(
            PredictedFlag(
                document_id=doc_id,
                kind=kind,
                names=tuple(issue.get("names", ())),
                description=issue.get("description", ""),
                origin="review_issue",
            )
        )
    for conflict in conflicts:
        flags.append(
            PredictedFlag(
                document_id=fallback_document,
                kind="conflict",
                names=tuple(conflict.get("snapshot", {}).get("names", ())),
                description=conflict.get("kind", "conflict"),
                origin="baseline_conflict",
            )
        )
    return tuple(flags)


class AdapterAPIError(RuntimeError):
    def __init__(self, status_code: int, code: str | None, detail: str):
        self.status_code = status_code
        self.code = code
        self.detail = detail[:500]
        super().__init__(f"tenderdiff_api_{status_code}:{code or detail[:200]}")


def _response(client, record: list[dict], method: str, path: str, **kwargs) -> dict:
    response = getattr(client, method)(path, headers={"host": "localhost:8000"}, **kwargs)
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError):
        payload = response.text
    record.append(
        {
            "method": method.upper(),
            "path": path,
            "status_code": response.status_code,
            "response": payload,
        }
    )
    if response.status_code >= 400:
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        raise AdapterAPIError(
            response.status_code, error.get("code"), _failure_detail(Exception(str(payload)))
        )
    return payload


def _state_read(client, record: dict, path: str) -> dict:
    state = _response(client, record["responses"], "get", path)
    record.setdefault("state_snapshots", []).append(state)
    return state


def _verification_summary(execution: dict) -> dict:
    verification = execution["verification"]
    return {
        "resolution": verification["resolution"]["status"],
        "source_match": verification["source_match"]["status"],
        "semantic": verification["semantic"]["status"],
        "semantic_rule_id": verification["semantic"].get("rule_id"),
    }


def run_tenderdiff_case(
    case: SequenceCase,
    dataset_dir: Path,
    *,
    condition: str,
    sandbox_factory,
    sandbox_storage,
    provider,
    run_id: str,
    reviewer_inputs: dict | None = None,
) -> tuple[MethodCasePrediction, dict]:
    """Run all documents over actual API routes; the adapter contains no domain rules."""
    from fastapi.testclient import TestClient

    from app.api.config import DocumentAPISettings
    from app.main import create_app

    if condition == "tenderdiff_human_reviewer":
        raise ValueError("human_reviewer_condition_is_not_executable_by_adapter")
    if condition == "tenderdiff_oracle_reviewer" and (
        not reviewer_inputs or "case" not in reviewer_inputs
    ):
        raise ValueError("oracle_reviewer_requires_explicit_ground_truth")
    if condition != "tenderdiff_oracle_reviewer" and reviewer_inputs is not None:
        raise ValueError("reviewer_inputs_only_allowed_for_oracle_condition")
    oracle_case = reviewer_inputs["case"] if reviewer_inputs else None

    app = create_app(
        DocumentAPISettings(enabled=True, extraction_enabled=True),
        session_factory=sandbox_factory,
        storage=sandbox_storage,
        extraction_provider=provider,
    )
    record: dict = {
        "status": "completed",
        "responses": [],
        "decisions": [],
        "snapshots": [],
        "analysis": [],
        "notes": [
            "Deterministic support is limited to normalized-scalar-equality-v1 on value-only "
            "quotes. Under human-review-readiness-v3, uniquely matched text, and normalized "
            "scalars quoted within a sentence, may be eligible only for explicit human judgment; "
            "source presence does not prove correctness. "
            "policy-reviewer-v2 is simulated and accepts only supported_unique_evidence "
            "originals; no human decisions are recorded. Amendment proposals remain outside "
            "semantic verification scope."
        ],
    }
    predictions: list[tuple[PredictedItem, ...] | None] = []
    flags: list[PredictedFlag] = []
    candidates: list[CandidateDiagnostic] = []
    operations = []
    proposal_document_map: dict[str, str] = {}
    with TestClient(app, client=("127.0.0.1", 0), raise_server_exceptions=False) as client:
        try:
            create = _response(
                client,
                record["responses"],
                "post",
                "/api/tenders",
                json={"title": f"[evaluation {run_id}] {case.case_id}"},
            )
        except Exception as exc:
            record.update(
                status="failed",
                failure_category=getattr(exc, "code", None) or type(exc).__name__,
                failure_stage="tender_creation",
                failure_detail=getattr(exc, "detail", _failure_detail(exc)),
            )
            prediction = MethodCasePrediction(
                case_id=case.case_id,
                method="tenderdiff",
                condition=condition,
                execution=record["status"],
                failure_category=record["failure_category"],
                failure_stage=record["failure_stage"],
                states=tuple(None for _ in case.documents),
            )
            record["prediction"] = prediction.model_dump(mode="json")
            return prediction, record
        tender_id = create["id"]
        base = f"/api/tenders/{tender_id}"
        doc_views = provider_input_view(case, dataset_dir)
        document_records = []
        failed_order = min((document.order for document in case.documents), default=0)
        for index, view in enumerate(doc_views):
            try:
                uploaded = _response(
                    client,
                    record["responses"],
                    "post",
                    f"{base}/documents",
                    files={"file": (view["filename"], view["bytes"], "application/pdf")},
                    data={"kind": view["kind"]},
                )
                parsed = _response(
                    client,
                    record["responses"],
                    "post",
                    f"/api/documents/{uploaded['id']}/parse-runs",
                )
                extraction = _response(
                    client,
                    record["responses"],
                    "post",
                    f"/api/documents/{uploaded['id']}/extraction-runs",
                )
                artifact = _response(
                    client,
                    record["responses"],
                    "get",
                    f"/api/extraction-runs/{extraction['id']}/artifact",
                )
                item = {
                    "view": view,
                    "source": uploaded,
                    "parse": parsed,
                    "extraction": extraction,
                    "output": artifact["output"],
                }
                document_records.append(item)
                record.setdefault("documents", []).append(
                    {
                        "dataset_document_id": view["document_id"],
                        "source_document": uploaded,
                        "parse_run": parsed,
                        "extraction_run": extraction,
                    }
                )
                if view["kind"] == "amendment":
                    _response(
                        client,
                        record["responses"],
                        "put",
                        f"{base}/documents/{uploaded['id']}/amendment-order",
                        json={"amendment_order": view["order"]},
                    )
            except Exception as exc:
                failed_order = view["order"]
                record.update(
                    status="partial" if document_records else "failed",
                    failure_category=type(exc).__name__,
                    failure_stage=f"document_{index}",
                    failure_detail=_failure_detail(exc),
                )
                break

        def verify(item, collection, index, evidence_index):
            src, parse, run = item["source"], item["parse"], item["extraction"]
            inputs = {
                "extraction_run_id": run["id"],
                "extraction_artifact_sha256": run["artifact_sha256"],
                "document_kind": item["view"]["kind"],
                "candidate": {
                    "collection": collection,
                    "candidate_index": index,
                    "evidence_index": evidence_index,
                },
                "source_document_id": src["id"],
                "source_sha256": src["content_sha256"],
                "parse_artifact": {
                    "run_id": parse["id"],
                    "artifact_sha256": parse["artifact_sha256"],
                },
            }
            return inputs, _response(
                client,
                record["responses"],
                "post",
                f"{base}/verification-executions",
                json={"inputs": inputs},
            )

        failure_stage = "baseline"
        try:
            acceptances = []
            original = next((d for d in document_records if d["view"]["kind"] == "original"), None)
            if original:
                output = original["output"]
                for collection in ("metadata", "requirements"):
                    for ci, candidate in enumerate(output.get(collection, [])):
                        if candidate.get("status") in {
                            "ambiguous",
                            "conflicting",
                            "insufficient_context",
                        }:
                            flags.append(
                                PredictedFlag(
                                    document_id=original["view"]["document_id"],
                                    kind="uncertain",
                                    names=(candidate.get("name", ""),),
                                    description=candidate.get("issue") or candidate["status"],
                                    origin="candidate_status",
                                )
                            )
                        checks = []
                        for ei, _ in enumerate(candidate.get("evidence", [])):
                            inputs, execution = verify(original, collection, ci, ei)
                            record.setdefault("verification_ids", []).append(execution["id"])
                            checks.append((inputs, execution))
                        if not checks:
                            continue
                        policy_eligible = next(
                            (
                                check
                                for check in checks
                                if check[1]["policy"]["status"] == "eligible_for_human_decision"
                            ),
                            None,
                        )
                        deterministic_eligible = next(
                            (
                                check
                                for check in checks
                                if check[1]["policy"]["status"] == "eligible_for_human_decision"
                                and check[1]["policy"]["reason"] == "supported_unique_evidence"
                            ),
                            None,
                        )
                        if condition == "tenderdiff_oracle_reviewer":
                            accepted = policy_eligible is not None and oracle_candidate(
                                oracle_case,
                                name=candidate.get("name", ""),
                                value=candidate.get("extracted_value"),
                                document_id=original["view"]["document_id"],
                            )
                            choice = type(policy_original("rejected_for_policy"))(
                                "accept" if accepted else "defer",
                                "Ground-truth alignment"
                                if accepted
                                else "No eligible ground-truth-aligned evidence",
                                ORACLE_REVIEWER_VERSION,
                            )
                        else:
                            accepted = deterministic_eligible is not None
                            candidate_policy = _simulated_review_policy(
                                checks, deterministic_eligible
                            )
                            choice = policy_original(
                                candidate_policy["status"], candidate_policy["reason"]
                            )
                        selected = (
                            (
                                policy_eligible
                                if condition == "tenderdiff_oracle_reviewer"
                                else deterministic_eligible
                            )
                            if accepted
                            else checks[0]
                        )
                        inputs, execution = selected
                        decision = _response(
                            client,
                            record["responses"],
                            "post",
                            f"{base}/verification-executions/{execution['id']}/decisions",
                            json={
                                "decision": choice.decision,
                                "rationale": (
                                    f"[evaluation {choice.reviewer_version}] {choice.rationale}"
                                ),
                                "decided_at": datetime.now(UTC).isoformat(),
                            },
                        )
                        record["decisions"].append(
                            {**choice.provenance(condition), "decision": choice.decision}
                        )
                        candidates.append(
                            CandidateDiagnostic(
                                document_id=original["view"]["document_id"],
                                collection="fact" if collection == "metadata" else "requirement",
                                name=candidate["name"],
                                value=candidate.get("extracted_value"),
                                routing=execution["policy"]["status"],
                                verification=_verification_summary(execution),
                                decision="accepted" if choice.decision == "accept" else "deferred",
                            )
                        )
                        if choice.decision == "accept":
                            acceptances.append(
                                {
                                    "verification": inputs,
                                    "verification_id": execution["id"],
                                    "decision_id": decision["id"],
                                }
                            )
                baseline = _response(
                    client,
                    record["responses"],
                    "post",
                    f"{base}/baseline",
                    json={
                        "request": {
                            "tender_id": tender_id,
                            "source_document_id": original["source"]["id"],
                            "source_sha256": original["source"]["content_sha256"],
                            "extraction_run_id": original["extraction"]["id"],
                            "extraction_artifact_sha256": original["extraction"]["artifact_sha256"],
                            "acceptances": acceptances,
                        }
                    },
                )
                record["baseline"] = baseline
                record["has_baseline"] = baseline.get("status") == "initialized"
                if record["has_baseline"]:
                    _state_read(client, record, f"{base}/state")
                else:
                    record["pipeline_refusal"] = "baseline_conflicts"

            # Resolve proposals against each live current state, then apply through the API.
            for item in (d for d in document_records if d["view"]["kind"] == "amendment"):
                failure_stage = f"amendment_{item['view']['document_id']}"
                failed_order = item["view"]["order"]
                if not record.get("has_baseline"):
                    break
                for pi, proposal in enumerate(item["output"].get("proposals", [])):
                    for ei, _ in enumerate(proposal.get("evidence", [])):
                        inputs, execution = verify(item, "proposals", pi, ei)
                        prior = _state_read(client, record, f"{base}/state")
                        proposal_data = _response(
                            client,
                            record["responses"],
                            "get",
                            f"{base}/verification-executions/{execution['id']}/amendment-proposal",
                        )
                        decision = {
                            "id": str(uuid4()),
                            "decision": "defer",
                            "tender_id": tender_id,
                            "source_document_id": item["source"]["id"],
                            "source_sha256": item["source"]["content_sha256"],
                            "verification_execution_id": execution["id"],
                            "verification_inputs": proposal_data["verification_inputs"],
                            "proposal_sha256": proposal_data["proposal_sha256"],
                            "prior_state": {
                                "id": prior["id"],
                                "version": prior["version"],
                                "as_of_order": prior["as_of_order"],
                            },
                            "rationale": (
                                "[evaluation policy-reviewer-v2] Non-persisting target probe"
                            ),
                            "reviewed_at": datetime.now(UTC).isoformat(),
                        }
                        try:
                            probe = _response(
                                client,
                                record["responses"],
                                "post",
                                f"{base}/amendments/resolve",
                                json={
                                    "prior_state": decision["prior_state"],
                                    "source_document_ids": [
                                        d["source"]["id"] for d in document_records
                                    ],
                                    "decision": decision,
                                },
                            )
                            proposal_resolution = probe["status"]
                        except AdapterAPIError as exc:
                            if (exc.status_code, exc.code) != (409, "amendment_unresolved"):
                                raise
                            probe = {"status": "unresolved_target", "candidate_target_ids": []}
                            proposal_resolution = (
                                f"amendment_unresolved:{exc.code}"
                                if exc.code
                                else "amendment_unresolved"
                            )
                        record.setdefault("proposal_verifications", []).append(execution["id"])
                        record.setdefault("verification_ids", []).append(execution["id"])
                        proposal_document_map[execution["id"]] = item["view"]["document_id"]
                        if probe["status"] == "unresolved_target":
                            flags.append(
                                PredictedFlag(
                                    document_id=item["view"]["document_id"],
                                    kind="unresolved_target",
                                    names=(proposal.get("target_description", ""),),
                                    description="Amendment target could not be resolved",
                                    origin="resolve",
                                )
                            )
                            choice = (
                                policy_original("rejected_for_policy")
                                if condition == "tenderdiff_policy_reviewer"
                                else ReviewChoice(
                                    "defer",
                                    "Target resolution was unresolved",
                                    ORACLE_REVIEWER_VERSION,
                                )
                            )
                            _response(
                                client,
                                record["responses"],
                                "post",
                                f"{base}/verification-executions/{execution['id']}/decisions",
                                json={
                                    "decision": "defer",
                                    "rationale": (
                                        f"[evaluation {choice.reviewer_version}] {choice.rationale}"
                                    ),
                                    "decided_at": datetime.now(UTC).isoformat(),
                                },
                            )
                            record["decisions"].append(
                                {**choice.provenance(condition), "decision": choice.decision}
                            )
                            candidates.append(
                                CandidateDiagnostic(
                                    document_id=item["view"]["document_id"],
                                    collection="requirement",
                                    name=proposal["target_description"],
                                    target_name=proposal["target_description"],
                                    value=proposal.get("proposed_value"),
                                    intent=proposal["intent"],
                                    routing=execution["policy"]["status"],
                                    resolution=proposal_resolution,
                                    verification=_verification_summary(execution),
                                    decision="deferred",
                                )
                            )
                            continue
                        if proposal.get("intent") in {"clarify", "unresolved"}:
                            flags.append(
                                PredictedFlag(
                                    document_id=item["view"]["document_id"],
                                    kind="unresolved_target",
                                    names=(proposal.get("target_description", ""),),
                                    description="Proposal intent or target is unresolved",
                                    origin="candidate",
                                )
                            )
                        if (
                            execution["verification"]["source_match"]["status"] != "unique"
                            or execution["verification"]["semantic"]["status"] != "supported"
                        ):
                            flags.append(
                                PredictedFlag(
                                    document_id=item["view"]["document_id"],
                                    kind="uncertain",
                                    names=(proposal.get("target_description", ""),),
                                    description="Proposal evidence or semantics remain uncertain",
                                    origin="verification",
                                )
                            )
                        # Reviewer choices use pipeline outputs or explicitly labelled oracle input.
                        choice = policy_original("rejected_for_policy")
                        if condition == "tenderdiff_policy_reviewer":
                            choice = policy_proposal(
                                status=execution["verification"]["resolution"]["status"],
                                source_match=execution["verification"]["source_match"]["status"],
                                semantic_status=execution["verification"]["semantic"]["status"],
                                semantic_rule_id=execution["verification"]["semantic"].get(
                                    "rule_id"
                                ),
                                intent=proposal["intent"],
                                target_description=proposal["target_description"],
                                candidate_target_ids=tuple(
                                    map(str, probe.get("candidate_target_ids", ()))
                                ),
                            )
                        elif condition == "tenderdiff_oracle_reviewer":
                            ok = oracle_candidate(
                                oracle_case,
                                name=proposal.get("target_description", ""),
                                value=proposal.get("proposed_value"),
                                document_id=item["view"]["document_id"],
                                intent=proposal["intent"],
                                target_name=proposal.get("target_description"),
                            )
                            choice = ReviewChoice(
                                "accept" if ok else "defer",
                                "Ground-truth alignment" if ok else "No ground-truth alignment",
                                ORACLE_REVIEWER_VERSION,
                                selected_target_id=oracle_target_id(
                                    oracle_case,
                                    document_id=item["view"]["document_id"],
                                    target_name=proposal["target_description"],
                                    prior_state=prior,
                                    candidate_target_ids=tuple(
                                        map(str, probe.get("candidate_target_ids", []))
                                    ),
                                    intent=proposal["intent"],
                                )
                                if ok and proposal["intent"] != "add"
                                else None,
                                approved_addition_name=proposal.get("target_description")
                                if ok and proposal["intent"] == "add"
                                else None,
                            )
                        if choice.decision == "defer":
                            _response(
                                client,
                                record["responses"],
                                "post",
                                f"{base}/verification-executions/{execution['id']}/decisions",
                                json={
                                    "decision": "defer",
                                    "rationale": (
                                        f"[evaluation {choice.reviewer_version}] {choice.rationale}"
                                    ),
                                    "decided_at": datetime.now(UTC).isoformat(),
                                },
                            )
                        else:
                            decision = {
                                **decision,
                                "decision": "accept",
                                "rationale": (
                                    f"[evaluation {choice.reviewer_version}] {choice.rationale}"
                                ),
                                "selected_target_id": choice.selected_target_id,
                                "approved_addition_name": choice.approved_addition_name,
                            }
                            try:
                                resolved = _response(
                                    client,
                                    record["responses"],
                                    "post",
                                    f"{base}/amendments/resolve",
                                    json={
                                        "prior_state": decision["prior_state"],
                                        "source_document_ids": [
                                            d["source"]["id"] for d in document_records
                                        ],
                                        "decision": decision,
                                    },
                                )
                            except AdapterAPIError as exc:
                                if (exc.status_code, exc.code) != (409, "amendment_unresolved"):
                                    raise
                                proposal_resolution = (
                                    f"amendment_unresolved:{exc.code}"
                                    if exc.code
                                    else "amendment_unresolved"
                                )
                                choice = ReviewChoice(
                                    "defer",
                                    "Target resolution was unresolved",
                                    choice.reviewer_version,
                                )
                                flags.append(
                                    PredictedFlag(
                                        document_id=item["view"]["document_id"],
                                        kind="unresolved_target",
                                        names=(proposal["target_description"],),
                                        description="Amendment target could not be resolved",
                                        origin="resolve",
                                    )
                                )
                                _response(
                                    client,
                                    record["responses"],
                                    "post",
                                    f"{base}/verification-executions/{execution['id']}/decisions",
                                    json={
                                        "decision": "defer",
                                        "rationale": (
                                            f"[evaluation {choice.reviewer_version}] "
                                            f"{choice.rationale}"
                                        ),
                                        "decided_at": datetime.now(UTC).isoformat(),
                                    },
                                )
                                record["decisions"].append(
                                    {**choice.provenance(condition), "decision": choice.decision}
                                )
                                candidates.append(
                                    CandidateDiagnostic(
                                        document_id=item["view"]["document_id"],
                                        collection="requirement",
                                        name=proposal["target_description"],
                                        target_name=proposal["target_description"],
                                        value=proposal.get("proposed_value"),
                                        intent=proposal["intent"],
                                        routing=execution["policy"]["status"],
                                        resolution=proposal_resolution,
                                        verification=_verification_summary(execution),
                                        decision="deferred",
                                    )
                                )
                                continue
                            if resolved.get("status") == "resolved":
                                preconditions = [resolved["preconditions"]]
                                _response(
                                    client,
                                    record["responses"],
                                    "post",
                                    f"{base}/amendments/apply",
                                    json={
                                        "expected": decision["prior_state"],
                                        "decisions": [decision],
                                        "preconditions": preconditions,
                                    },
                                )
                        record["decisions"].append(
                            {**choice.provenance(condition), "decision": choice.decision}
                        )
                        candidates.append(
                            CandidateDiagnostic(
                                document_id=item["view"]["document_id"],
                                collection="requirement",
                                name=proposal["target_description"],
                                target_name=proposal["target_description"],
                                value=proposal.get("proposed_value"),
                                intent=proposal["intent"],
                                routing=execution["policy"]["status"],
                                resolution=proposal_resolution,
                                verification=_verification_summary(execution),
                                decision="accepted" if choice.decision == "accept" else "deferred",
                            )
                        )
                _state_read(client, record, f"{base}/state")

        except Exception as exc:
            record.update(
                status="partial",
                failure_category=getattr(exc, "code", None) or type(exc).__name__,
                failure_stage=failure_stage,
                failure_detail=getattr(exc, "detail", _failure_detail(exc)),
            )
        snapshots = []
        document_ids = {
            str(d["source_document"]["id"]): d["dataset_document_id"]
            for d in record.get("documents", [])
        }
        try:
            history = _response(client, record["responses"], "get", f"{base}/history")
            record["snapshots"] = history
            record["history"] = history
            record["issues"] = _response(client, record["responses"], "get", f"{base}/issues")
            record["conflicts"] = _response(client, record["responses"], "get", f"{base}/conflicts")
            record["coverage"] = _response(client, record["responses"], "get", f"{base}/coverage")
            record["decision_histories"] = {}
            for verification_id in record.get("verification_ids", []):
                record["decision_histories"][verification_id] = _response(
                    client,
                    record["responses"],
                    "get",
                    f"{base}/verification-executions/{verification_id}/decisions",
                )
            for proposal_execution in record.get("proposal_verifications", []):
                record.setdefault("amendment_applications", []).append(
                    _response(
                        client,
                        record["responses"],
                        "get",
                        f"{base}/verification-executions/{proposal_execution}/amendment-application",
                    )
                )
            record["evidence"] = {"evidence": []}
            for state in history:
                ids = [
                    eid
                    for requirement in (
                        *state.get("requirements", []),
                        *state.get("accepted_facts", []),
                    )
                    for eid in requirement.get("evidence_ids", [])
                ]
                spans = (
                    _response(
                        client,
                        record["responses"],
                        "get",
                        f"{base}/evidence",
                        params=[("ids", eid) for eid in ids],
                    )
                    if ids
                    else {"evidence": []}
                )
                record["evidence"]["evidence"].extend(spans.get("evidence", []))
            for document in case.documents:
                processed = {item["view"]["document_id"] for item in document_records}
                if record["status"] != "completed" and (
                    document.document_id not in processed or document.order > failed_order
                ):
                    snapshots.append(None)
                    continue
                prior_states = [
                    (raw["as_of_order"], idx, raw)
                    for idx, raw in enumerate(history)
                    if raw["as_of_order"] <= document.order
                ]
                snapshots.append(
                    max(prior_states, key=lambda row: (row[0], row[1]))[2] if prior_states else {}
                )
            for left, right in zip(history, history[1:], strict=False):
                record["analysis"].append(
                    _response(
                        client,
                        record["responses"],
                        "post",
                        f"{base}/analysis",
                        json={"baseline_state_id": left["id"], "target_state_id": right["id"]},
                    )
                )
            operations.extend(
                canonicalize_operations(
                    record.get("amendment_applications", []), history, proposal_document_map
                )
            )
            flags.extend(
                canonicalize_flags(
                    record["issues"],
                    record["conflicts"],
                    document_ids,
                    case.documents[0].document_id,
                )
            )
            record["observed_snapshots"] = record.get("state_snapshots", [])
        except Exception as exc:
            record.update(
                status="partial",
                failure_category=getattr(exc, "code", None) or type(exc).__name__,
                failure_stage="final_reads",
                failure_detail=getattr(exc, "detail", _failure_detail(exc)),
            )
        evidence_rows = record.get("evidence", {}).get("evidence", [])
        predictions = canonicalize_snapshots(snapshots, evidence_rows, document_ids)
        if record.get("pipeline_refusal") == "baseline_conflicts":
            predictions = [() for _ in case.documents]
        while len(predictions) < len(case.documents):
            predictions.append(None)
    prediction = MethodCasePrediction(
        case_id=case.case_id,
        method="tenderdiff",
        condition=condition,
        execution=record["status"],
        failure_category=record.get("failure_category"),
        failure_stage=record.get("failure_stage"),
        states=tuple(predictions),
        operations=tuple(operations),
        flags=tuple(flags),
        candidates=tuple(candidates),
    )
    record["prediction"] = prediction.model_dump(mode="json")
    return prediction, record


def _simulated_review_policy(checks, deterministic_eligible):
    """Pick the policy result the simulated reviewer judges for one candidate.

    A deterministically supported clue wins over an earlier human-judgment clue: under
    human-review-readiness-v3 one normalized candidate can have both a sentence quote and a
    value-only quote, and the reviewer must not defer what it would otherwise accept.
    """
    if deterministic_eligible is not None:
        return deterministic_eligible[1]["policy"]
    return next(
        (
            check[1]["policy"]
            for check in checks
            if check[1]["policy"]["status"] == "eligible_for_human_decision"
        ),
        checks[0][1]["policy"],
    )
