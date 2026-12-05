from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api import tenders as tender_api
from app.api.config import DocumentAPISettings
from app.domain.models import TenderStage
from app.main import create_app

HOST = {"host": "localhost:8000"}


def _client(app=None, address=("127.0.0.1", 50000)):
    return TestClient(app or create_app(DocumentAPISettings(enabled=True)), client=address)


def test_create_tender_request_body_is_documented_in_openapi():
    operation = create_app(DocumentAPISettings(enabled=True)).openapi()["paths"]["/api/tenders"][
        "post"
    ]
    request_body = operation["requestBody"]
    assert request_body["required"] is True
    schema = request_body["content"]["application/json"]["schema"]
    assert "title" in schema["required"]
    assert {"title", "buyer", "solicitation_number"} <= schema["properties"].keys()


def test_tender_create_and_list_contract_with_stubbed_repository(monkeypatch):
    created = []

    class Session:
        @contextmanager
        def begin(self):
            yield

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class Repository:
        def __init__(self, session):
            pass

        def add(self, tender):
            created.append(tender)

        def list(self, limit, offset):
            ordered = sorted(created, key=lambda item: (item.created_at, item.id), reverse=True)
            return [(item, TenderStage.NO_DOCUMENTS) for item in ordered[offset : offset + limit]]

        def get(self, tender_id):
            return next((item for item in created if item.id == tender_id), None)

    monkeypatch.setattr(tender_api, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(tender_api, "TenderRepository", Repository)
    with _client() as client:
        assert client.get("/api/tenders", headers=HOST).json() == []
        response = client.post(
            "/api/tenders",
            headers=HOST,
            json={"title": "  Tender  ", "buyer": " Buyer ", "solicitation_number": "NT-1"},
        )
        assert response.status_code == 201
        value = response.json()
        assert set(value) == {"id", "title", "buyer", "solicitation_number", "created_at"}
        assert value["title"] == "  Tender  " and value["buyer"] == " Buyer "
        assert value["solicitation_number"] == "NT-1"
        assert UUID(value["id"])
        assert datetime.fromisoformat(value["created_at"]).utcoffset() == UTC.utcoffset(None)
        assert client.get(f"/api/tenders/{value['id']}", headers=HOST).json() == value
        assert client.get("/api/tenders", headers=HOST).json() == [
            value | {"stage": "no_documents"}
        ]
        assert client.get("/api/tenders?limit=1&offset=1", headers=HOST).json() == []


def test_tender_create_invalid_strict_bodies_do_not_access_repository(monkeypatch):
    def unexpected_factory():
        raise AssertionError("invalid bodies must be rejected before persistence")

    monkeypatch.setattr(tender_api, "get_session_factory", unexpected_factory)
    bodies = (
        "{}",
        '{"title":""}',
        '{"title":"   "}',
        '{"title":"x","buyer":"  "}',
        '{"title":"' + "x" * 501 + '"}',
        '{"title":"x","buyer":"' + "x" * 501 + '"}',
        '{"title":"x","solicitation_number":"  "}',
        '{"title":"x","solicitation_number":"' + "x" * 201 + '"}',
        '{"title":"x","unknown":true}',
        '{"title":"x","id":"00000000-0000-4000-8000-000000000001"}',
        '{"title":"x","created_at":"2026-01-01T00:00:00Z"}',
        "not-json",
    )
    with _client() as client:
        for body in bodies:
            response = client.post(
                "/api/tenders", headers={**HOST, "content-type": "application/json"}, content=body
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_error"


def test_tender_query_and_identifier_validation(monkeypatch):
    def unexpected_factory():
        raise AssertionError("invalid path/query must not access persistence")

    monkeypatch.setattr(tender_api, "get_session_factory", unexpected_factory)
    with _client() as client:
        for url in (
            "/api/tenders/not-a-uuid",
            "/api/tenders?limit=0",
            "/api/tenders?limit=101",
            "/api/tenders?offset=-1",
        ):
            response = client.get(url, headers=HOST)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_error"


def test_unknown_tender_returns_documented_not_found(monkeypatch):
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class Repository:
        def __init__(self, session):
            pass

        def get(self, tender_id):
            return None

    monkeypatch.setattr(tender_api, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(tender_api, "TenderRepository", Repository)
    with _client() as client:
        response = client.get("/api/tenders/00000000-0000-4000-8000-000000000001", headers=HOST)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "tender_not_found"


@pytest.mark.parametrize(
    "path,method",
    [
        ("/api/tenders", "get"),
        ("/api/tenders", "post"),
        ("/api/tenders/00000000-0000-4000-8000-000000000001", "get"),
        ("/api/tenders/", "get"),
    ],
)
def test_tender_boundary_rejects_bad_host_before_route_or_redirect(monkeypatch, path, method):
    def unexpected_factory():
        raise AssertionError("untrusted request reached persistence")

    monkeypatch.setattr(tender_api, "get_session_factory", unexpected_factory)
    with _client() as client:
        if method == "post":
            response = client.post(path, headers={"host": "external.example"}, json={"title": "x"})
        else:
            response = client.get(path, headers={"host": "external.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_access_required"


def test_tender_boundary_rejects_non_loopback_client(monkeypatch):
    def unexpected_factory():
        raise AssertionError("non-loopback request reached persistence")

    monkeypatch.setattr(tender_api, "get_session_factory", unexpected_factory)
    with _client(address=("192.0.2.1", 50000)) as client:
        response = client.get("/api/tenders", headers=HOST)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_access_required"


def test_tender_boundary_does_not_match_similar_collection_prefix():
    with _client() as client:
        response = client.get("/api/tendersx", headers={"host": "external.example"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_error"


def test_tender_create_rejects_untrusted_origin_before_write(monkeypatch):
    writes = []

    class Repository:
        def __init__(self, session):
            pass

        def add(self, tender):
            writes.append(tender)

    monkeypatch.setattr(tender_api, "TenderRepository", Repository)
    with _client() as client:
        response = client.post(
            "/api/tenders",
            headers={**HOST, "origin": "https://attacker.example"},
            json={"title": "Valid"},
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "untrusted_origin"
    assert writes == []


def test_tender_routes_are_opt_in_and_health_stays_available():
    with _client(create_app(DocumentAPISettings(enabled=False))) as client:
        assert client.get("/api/health").status_code == 200
        response = client.get("/api/tenders", headers=HOST)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_error"


@pytest.mark.parametrize(
    "method,url,body", [("post", "/api/tenders", {"title": "Valid"}), ("get", "/api/tenders", None)]
)
def test_tender_persistence_errors_are_sanitized(monkeypatch, method, url, body):
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        @contextmanager
        def begin(self):
            yield

    class Repository:
        def __init__(self, session):
            pass

        def add(self, tender):
            raise SQLAlchemyError("private database detail")

        def list(self, limit, offset):
            raise SQLAlchemyError("private database detail")

    monkeypatch.setattr(tender_api, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(tender_api, "TenderRepository", Repository)
    with _client() as client:
        response = (
            getattr(client, method)(url, headers=HOST, json=body)
            if body
            else client.get(url, headers=HOST)
        )
    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "persistence_unavailable",
            "message": "Could not create tender" if method == "post" else "Could not list tenders",
        }
    }
