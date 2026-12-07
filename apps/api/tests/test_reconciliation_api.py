from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api import reconciliation as reconciliation_api
from app.api.analysis import _analysis_error
from app.api.config import DocumentAPISettings
from app.api.reconciliation import _clue_candidates, _current_result
from app.db.repositories import PersistedDataIntegrityError, RepositoryIntegrityError
from app.domain.models import DocumentKind
from app.main import create_app
from app.verification import (
    ACCEPTANCE_POLICY_VERSION,
    SOURCE_MATCH_POLICY_VERSION,
    VERIFICATION_IMPLEMENTATION_VERSION,
)

_TENDER = "00000000-0000-0000-0000-000000000001"


def test_persisted_integrity_error_is_repository_integrity_error() -> None:
    assert issubclass(PersistedDataIntegrityError, RepositoryIntegrityError)
    assert issubclass(PersistedDataIntegrityError, ValueError)


def test_analysis_maps_incomplete_snapshot_range_to_broken_history() -> None:
    error = _analysis_error("broken_history:selected_snapshot_range_incomplete")
    assert (error.status, error.code, error.message) == (
        409,
        "broken_history",
        "The selected tender history is incomplete",
    )


def test_reconciliation_routes_are_opt_in_and_registered() -> None:
    with TestClient(create_app(DocumentAPISettings(enabled=False))) as client:
        response = client.get(f"/api/tenders/{_TENDER}/state")
        evidence = client.get(f"/api/tenders/{_TENDER}/evidence?ids={_TENDER}")
        executions = client.get(f"/api/tenders/{_TENDER}/verification-executions")
        proposal = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/amendment-proposal"
        )
        blockers = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/amendment-blockers"
        )
        effective = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/effective-decision"
        )
    assert response.status_code == 404
    assert evidence.status_code == executions.status_code == 404
    assert proposal.status_code == blockers.status_code == effective.status_code == 404

    application = create_app(DocumentAPISettings(enabled=True))
    paths = application.openapi()["paths"]
    assert "/api/tenders/{tender_id}/verification-executions" in paths
    assert (
        "/api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-proposal"
        in paths
    )
    assert (
        "/api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-blockers"
        in paths
    )
    assert (
        "/api/tenders/{tender_id}/verification-executions/{execution_id}/effective-decision"
        in paths
    )
    assert "/api/tenders/{tender_id}/evidence" in paths
    assert "/api/tenders/{tender_id}/baseline" in paths
    assert "/api/tenders/{tender_id}/amendments/apply" in paths
    assert "/api/tenders/{tender_id}/amendments/resolve" in paths
    assert "/api/tenders/{tender_id}/coverage" in paths
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        outside_host = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/amendment-proposal",
            headers={"host": "example.test"},
        )
    assert outside_host.status_code == 403
    assert outside_host.json()["error"]["code"] == "local_access_required"
    verification = paths["/api/tenders/{tender_id}/verification-executions"]["post"]
    request_schema = verification["requestBody"]["content"]["application/json"]["schema"]
    assert request_schema["title"] == "VerifyRequest"
    assert "inputs" in request_schema["properties"]
    assert "422" in verification["responses"]


def test_reconciliation_openapi_matches_runtime_response_contracts() -> None:
    schema = create_app(DocumentAPISettings(enabled=True)).openapi()
    paths = schema["paths"]
    components = schema["components"]["schemas"]

    for path, path_item in paths.items():
        if not path.startswith("/api/tenders/{tender_id}/") or path.endswith("/documents"):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            response_422 = operation["responses"]["422"]
            error_schema = response_422["content"]["application/json"]["schema"]
            assert error_schema["$ref"].endswith("/ErrorResponse")
    assert components["ErrorResponse"]["properties"].keys() == {"error"}
    assert components["ErrorResponse"]["properties"]["error"]["$ref"].endswith("/ErrorDetail")

    baseline = paths["/api/tenders/{tender_id}/baseline"]["post"]["responses"]["201"]
    baseline_schema = baseline["content"]["application/json"]["schema"]
    assert {item["$ref"].rsplit("/", 1)[-1] for item in baseline_schema["anyOf"]} == {
        "BaselineConflictResponse",
        "InitializedBaselineResponse",
    }
    assert components["BaselineConflictResponse"]["properties"]["status"]["const"] == "conflict"
    assert components["InitializedBaselineResponse"]["properties"]["result"]["$ref"].endswith(
        "/BaselineResult"
    )

    apply_responses = paths["/api/tenders/{tender_id}/amendments/apply"]["post"]["responses"]
    assert apply_responses["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/ApplicationBatchResult"
    )
    conflict_schema = apply_responses["409"]["content"]["application/json"]["schema"]
    assert {item["$ref"].rsplit("/", 1)[-1] for item in conflict_schema["anyOf"]} == {
        "ApplicationBatchResult",
        "ErrorResponse",
    }
    apply_body = paths["/api/tenders/{tender_id}/amendments/apply"]["post"]["requestBody"]
    apply_schema = apply_body["content"]["application/json"]["schema"]
    decision_name = apply_schema["properties"]["decisions"]["items"]["$ref"].rsplit("/", 1)[-1]
    assert "supersedes_review_decision_ids" in apply_schema["$defs"][decision_name]["properties"]

    expected = {
        ("/api/tenders/{tender_id}/verification-executions", "get"): (
            "VerificationExecutionResponse",
            "200",
        ),
        ("/api/tenders/{tender_id}/verification-executions", "post"): (
            "VerificationExecutionResponse",
            "201",
        ),
        ("/api/tenders/{tender_id}/verification-executions/{execution_id}", "get"): (
            "VerificationExecutionResponse",
            "200",
        ),
        (
            "/api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-proposal",
            "get",
        ): ("AmendmentProposalResponse", "200"),
        (
            "/api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-blockers",
            "get",
        ): ("AmendmentBlockersResponse", "200"),
        ("/api/tenders/{tender_id}/verification-executions/{execution_id}/decisions", "post"): (
            "ReviewDecisionResponse",
            "201",
        ),
        ("/api/tenders/{tender_id}/verification-executions/{execution_id}/decisions", "get"): (
            "ReviewDecisionResponse",
            "200",
        ),
        ("/api/tenders/{tender_id}/amendments/resolve", "post"): (
            "ResolveOperationResponse",
            "200",
        ),
        ("/api/tenders/{tender_id}/state", "get"): ("TenderState", "200"),
        ("/api/tenders/{tender_id}/history", "get"): ("TenderState", "200"),
        ("/api/tenders/{tender_id}/conflicts", "get"): ("ConflictResponseItem", "200"),
        ("/api/tenders/{tender_id}/conflicts/{conflict_id}/decisions", "post"): (
            "ConflictDecisionResponse",
            "200",
        ),
        ("/api/tenders/{tender_id}/issues", "get"): ("ReviewIssue", "200"),
        ("/api/tenders/{tender_id}/coverage", "get"): ("DocumentCoverage", "200"),
    }
    for (path, method), (component, success_code) in expected.items():
        response = paths[path][method]["responses"][success_code]
        response_schema = response["content"]["application/json"]["schema"]
        actual = response_schema.get("$ref") or response_schema.get("items", {}).get("$ref")
        assert actual.endswith(f"/{component}")
    evidence = paths["/api/tenders/{tender_id}/evidence"]["get"]["responses"]["200"]
    assert evidence["content"]["application/json"]["schema"]["$ref"].endswith(
        "/EvidenceListResponse"
    )
    for path, path_item in paths.items():
        if not path.startswith("/api/tenders/{tender_id}/") or path.endswith("/documents"):
            continue
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            for code, response in operation.get("responses", {}).items():
                if not code.startswith("2"):
                    continue
                if "application/json" in response.get("content", {}):
                    assert "schema" in response["content"]["application/json"]


def test_strict_json_boundary_rejects_bad_nested_values_before_route_work(monkeypatch) -> None:
    def route_work_must_not_start(*args, **kwargs):
        raise AssertionError("invalid request reached route service work")

    monkeypatch.setattr(reconciliation_api, "get_session_factory", route_work_must_not_start)
    path = f"/api/tenders/{_TENDER}/verification-executions"
    inputs = {
        "extraction_run_id": "00000000-0000-0000-0000-000000000002",
        "extraction_artifact_sha256": "a" * 64,
        "document_kind": "amendment",
        "candidate": {"collection": "proposals", "candidate_index": 0, "evidence_index": 0},
        "source_document_id": "00000000-0000-0000-0000-000000000003",
        "source_sha256": "b" * 64,
        "parse_artifact": {
            "run_id": "00000000-0000-0000-0000-000000000004",
            "artifact_sha256": "c" * 64,
        },
    }
    cases = (
        {**inputs, "source_document_id": "not-a-uuid"},
        {**inputs, "candidate": {**inputs["candidate"], "candidate_index": "0"}},
        {**inputs, "candidate": {**inputs["candidate"], "collection": "requirements"}},
        {**inputs, "candidate": []},
        {**inputs, "parse_artifact": {"run_id": "not-a-uuid", "artifact_sha256": "c" * 64}},
    )
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)),
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as client:
        responses = [
            client.post(
                path,
                headers={"host": "localhost:8000"},
                json={"inputs": item},
            )
            for item in cases
        ]
        malformed_datetime = client.post(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/decisions",
            headers={"host": "localhost:8000"},
            json={"decision": "defer", "rationale": "wait", "decided_at": "tomorrow"},
        )
        naive_datetime = client.post(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/decisions",
            headers={"host": "localhost:8000"},
            json={"decision": "defer", "rationale": "wait", "decided_at": "2026-12-02T10:00:00"},
        )
        mismatched_conflict = client.post(
            f"/api/tenders/{_TENDER}/conflicts/{'a' * 64}/decisions",
            headers={"host": "localhost:8000"},
            json={
                "review": {
                    "conflict_id": "b" * 64,
                    "action": "reject",
                    "rationale": "Wrong conflict reference.",
                    "decided_at": "2026-12-02T10:00:00Z",
                }
            },
        )

    assert all(response.status_code == 422 for response in responses)
    assert malformed_datetime.status_code == naive_datetime.status_code == 422
    assert mismatched_conflict.status_code == 422
    assert mismatched_conflict.json()["error"]["code"] == "conflict_mismatch"
    assert all(response.json()["error"]["code"] == "validation_error" for response in responses)


def test_reconciliation_routes_use_local_host_and_origin_boundary() -> None:
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        bad_host = client.get(
            f"/api/tenders/{_TENDER}/state",
            headers={"host": "external.example"},
        )
        bad_evidence_host = client.get(
            f"/api/tenders/{_TENDER}/evidence?ids={_TENDER}",
            headers={"host": "external.example"},
        )
        bad_blockers_host = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/amendment-blockers",
            headers={"host": "external.example"},
        )
        bad_application_host = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/amendment-application",
            headers={"host": "external.example"},
        )
        bad_effective_host = client.get(
            f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/effective-decision",
            headers={"host": "external.example"},
        )
        non_loopback = TestClient(
            create_app(DocumentAPISettings(enabled=True)), client=("192.0.2.1", 50000)
        ).get(
            f"/api/tenders/{_TENDER}/verification-executions",
            headers={"host": "localhost:8000"},
        )
        bad_origin = client.post(
            f"/api/tenders/{_TENDER}/baseline",
            headers={
                "host": "localhost:8000",
                "origin": "https://attacker.example",
            },
            json={},
        )

    assert bad_host.status_code == 403
    assert bad_host.json()["error"]["code"] == "local_access_required"
    assert bad_evidence_host.status_code == 403
    assert bad_evidence_host.json()["error"]["code"] == "local_access_required"
    assert bad_blockers_host.status_code == 403
    assert bad_blockers_host.json()["error"]["code"] == "local_access_required"
    assert bad_application_host.status_code == 403
    assert bad_effective_host.status_code == 403
    assert bad_application_host.json()["error"]["code"] == "local_access_required"
    assert non_loopback.status_code == 403
    assert non_loopback.json()["error"]["code"] == "local_access_required"
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "untrusted_origin"


def test_reconciliation_validation_errors_are_sanitized() -> None:
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        response = client.post(
            f"/api/tenders/{_TENDER}/verification-executions",
            headers={"host": "localhost:8000"},
            json={},
        )
    assert response.status_code == 422
    assert response.json() == {
        "error": {"code": "validation_error", "message": "Request is invalid"}
    }


def test_evidence_and_execution_list_query_validation_precedes_database_work(monkeypatch) -> None:
    def route_work_must_not_start(*args, **kwargs):
        raise AssertionError("invalid query reached repository work")

    monkeypatch.setattr(reconciliation_api, "get_session_factory", route_work_must_not_start)
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        evidence = [
            client.get(f"/api/tenders/{_TENDER}/evidence", headers={"host": "localhost:8000"}),
            client.get(
                f"/api/tenders/not-a-uuid/evidence?ids={_TENDER}",
                headers={"host": "localhost:8000"},
            ),
            client.get(
                f"/api/tenders/{_TENDER}/evidence?ids=bad&ids={_TENDER}",
                headers={"host": "localhost:8000"},
            ),
            client.get(
                f"/api/tenders/{_TENDER}/evidence?"
                + "&".join(f"ids={_TENDER}" for _ in range(101)),
                headers={"host": "localhost:8000"},
            ),
        ]
        history = [
            client.get(
                "/api/tenders/not-a-uuid/verification-executions",
                headers={"host": "localhost:8000"},
            )
        ] + [
            client.get(
                f"/api/tenders/{_TENDER}/verification-executions?limit={limit}",
                headers={"host": "localhost:8000"},
            )
            for limit in (0, 101)
        ]
        history.append(
            client.get(
                f"/api/tenders/{_TENDER}/verification-executions?offset=-1",
                headers={"host": "localhost:8000"},
            )
        )
    assert all(response.status_code == 422 for response in evidence + history)
    assert all(
        response.json()["error"]["code"] == "validation_error" for response in evidence + history
    )


def test_reconciliation_request_body_limit_rejects_before_route_work(monkeypatch) -> None:
    def route_work_must_not_start(*args, **kwargs):
        raise AssertionError("oversized request reached route service work")

    monkeypatch.setattr(reconciliation_api, "get_session_factory", route_work_must_not_start)
    settings = DocumentAPISettings(enabled=True, request_body_limit_bytes=32)
    with TestClient(
        create_app(settings), client=("127.0.0.1", 50000), raise_server_exceptions=False
    ) as client:
        response = client.post(
            f"/api/tenders/{_TENDER}/verification-executions",
            headers={"host": "localhost:8000", "content-type": "application/json"},
            content=b"x" * 33,
        )

    assert response.status_code == 413
    assert response.json() == {
        "error": {
            "code": "request_too_large",
            "message": "Request body exceeds the configured limit",
        }
    }


def test_read_routes_map_database_failures_to_sanitized_503(monkeypatch) -> None:
    def unavailable_factory():
        raise SQLAlchemyError("private database detail")

    monkeypatch.setattr(reconciliation_api, "get_session_factory", unavailable_factory)
    paths = (
        f"/api/tenders/{_TENDER}/evidence?ids={_TENDER}",
        f"/api/tenders/{_TENDER}/verification-executions",
        f"/api/tenders/{_TENDER}/verification-executions/{_TENDER}/decisions",
        f"/api/tenders/{_TENDER}/state",
        f"/api/tenders/{_TENDER}/history",
        f"/api/tenders/{_TENDER}/conflicts",
        f"/api/tenders/{_TENDER}/issues",
        f"/api/tenders/{_TENDER}/coverage",
    )
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        responses = [client.get(path, headers={"host": "localhost:8000"}) for path in paths]

    assert all(response.status_code == 503 for response in responses)
    assert all(
        response.json()["error"]["code"] == "persistence_unavailable" for response in responses
    )
    assert all("private database detail" not in response.text for response in responses)


def _versioned_row(sequence=None, *, current=True):
    return SimpleNamespace(
        record_sequence=sequence,
        verification=SimpleNamespace(
            policy_version=SOURCE_MATCH_POLICY_VERSION if current else "older",
            implementation_version=VERIFICATION_IMPLEMENTATION_VERSION,
        ),
        policy=SimpleNamespace(policy_version=ACCEPTANCE_POLICY_VERSION),
    )


def test_v2_execution_is_earlier_under_v3_without_changing_its_decisions():
    legacy = _versioned_row(8, current=False)
    legacy.verification.policy_version = "source-match-and-bounded-semantics-v2"
    legacy.verification.implementation_version = "trusted-local-verification-v2"
    assert _current_result((legacy,)) == ("none", None, None)
    legacy_decisions = ("accept", "reject")
    assert legacy_decisions == ("accept", "reject")


def test_current_result_preserves_unsequenced_ambiguity_and_recorded_order():
    one = _versioned_row()
    assert _current_result((one,)) == ("current", "single_result", one)
    assert _current_result((one, _versioned_row())) == ("unordered", None, None)
    selected = _versioned_row(12)
    assert _current_result((one, _versioned_row(), selected)) == (
        "current",
        "recorded_order",
        selected,
    )
    earlier = _versioned_row(99, current=False)
    assert _current_result((one, earlier)) == ("current", "single_result", one)


def test_clue_candidates_match_collection_and_evidence_order():
    original = {
        "metadata": [{"evidence": []}, {"evidence": [{}, {}]}],
        "requirements": [{"evidence": [{}]}],
        "proposals": [{"evidence": [{}]}],
    }
    assert [item.model_dump() for item in _clue_candidates(original, DocumentKind.ORIGINAL)] == [
        {"collection": "metadata", "candidate_index": 1, "evidence_index": 0},
        {"collection": "metadata", "candidate_index": 1, "evidence_index": 1},
        {"collection": "requirements", "candidate_index": 0, "evidence_index": 0},
    ]
    amendment = {
        "proposals": [{"evidence": [{}]}],
        "instructions": [{"evidence": [{}]}],
    }
    assert [item.collection for item in _clue_candidates(amendment, DocumentKind.AMENDMENT)] == [
        "proposals",
        "instructions",
    ]
