import asyncio
import io
from datetime import date
from threading import BoundedSemaphore, Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api import router as api_router
from app.api.config import DocumentAPISettings
from app.api.security import DocumentAPIBoundary
from app.documents.ingestion import DocumentIngestionStorageError
from app.documents.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    LocalBlobStorage,
)
from app.domain.models import DocumentKind, SourceDocument
from app.main import create_app
from app.parsing.service import ParseArtifactIntegrityError


class _SessionContext:
    def __enter__(self):
        return object()

    def __exit__(self, *args):
        return None


def _install_document_lookup(monkeypatch, document):
    class Repository:
        def __init__(self, session):
            pass

        def get_by_id(self, document_id):
            return document if document and document.id == document_id else None

    monkeypatch.setattr(api_router, "get_session_factory", lambda: lambda: _SessionContext())
    monkeypatch.setattr(api_router, "SourceDocumentRepository", Repository)


def test_document_routes_are_opt_in_and_health_stays_available() -> None:
    with TestClient(create_app(DocumentAPISettings(enabled=False))) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/documents/00000000-0000-0000-0000-000000000001").status_code == 404


def test_extraction_routes_are_documented_and_require_explicit_opt_in(monkeypatch) -> None:
    monkeypatch.delenv("DOCUMENT_API_EXTRACTION_ENABLED", raising=False)
    application = create_app(DocumentAPISettings(_env_file=None, enabled=True))
    assert "/api/documents/{document_id}/extraction-runs" in application.openapi()["paths"]
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/documents/00000000-0000-0000-0000-000000000001/extraction-runs",
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "extraction_disabled"


def test_enabled_api_openapi_describes_multipart_and_parse_artifact_contracts() -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    schema = application.openapi()

    upload = schema["paths"]["/api/tenders/{tender_id}/documents"]["post"]
    assert "multipart/form-data" in upload["requestBody"]["content"]
    assert "200" in upload["responses"] and "201" in upload["responses"]
    assert "/api/parse-runs/{run_id}/artifact" in schema["paths"]
    assert (
        "application/vnd.tenderdiff.parsed-document+json"
        in schema["paths"]["/api/parse-runs/{run_id}/artifact"]["get"]["responses"]["200"][
            "content"
        ]
    )


def test_amendment_order_endpoint_has_strict_json_contract(monkeypatch) -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    operation = application.openapi()["paths"][
        "/api/tenders/{tender_id}/documents/{document_id}/amendment-order"
    ]["put"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith(
        "/DocumentResponse"
    )
    assert {"404", "409", "422", "503"} <= operation["responses"].keys()

    def unexpected_factory():
        raise AssertionError("invalid bodies must be rejected before database access")

    monkeypatch.setattr(api_router, "get_session_factory", unexpected_factory)
    tender_id = "00000000-0000-4000-8000-000000000056"
    document_id = "00000000-0000-4000-8000-000000000057"
    invalid_bodies = (
        '{"amendment_order":0}',
        '{"amendment_order":-1}',
        '{"amendment_order":"1"}',
        '{"amendment_order":true}',
        "{}",
        '{"amendment_order":1,"extra":2}',
        "not-json",
    )
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        for content in invalid_bodies:
            response = client.put(
                f"/api/tenders/{tender_id}/documents/{document_id}/amendment-order",
                headers={"host": "localhost:8000", "content-type": "application/json"},
                content=content,
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_error"


def test_amendment_order_endpoint_accepts_valid_strict_json(monkeypatch) -> None:
    document = SourceDocument(
        tender_id=uuid4(),
        kind=DocumentKind.AMENDMENT,
        filename="amendment.pdf",
        content_sha256="a" * 64,
        published_at=date(2026, 1, 1),
    )

    class SessionContext:
        def __enter__(self):
            return object()

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(api_router, "get_session_factory", lambda: lambda: SessionContext())
    monkeypatch.setattr(
        api_router,
        "confirm_amendment_order",
        lambda session, **kwargs: document.model_copy(
            update={"amendment_order": kwargs["amendment_order"]}
        ),
    )
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.put(
            f"/api/tenders/{document.tender_id}/documents/{document.id}/amendment-order",
            headers={"host": "localhost:8000"},
            json={"amendment_order": 1},
        )
    assert response.status_code == 200
    assert response.json()["amendment_order"] == 1
    assert response.json()["id"] == str(document.id)


def test_untrusted_browser_origin_is_rejected_before_upload_processing() -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents",
            headers={"host": "localhost:8000", "origin": "https://attacker.example"},
            files={"file": ("source.pdf", b"not parsed", "application/pdf")},
            data={"kind": "original"},
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "untrusted_origin"


def test_enabled_document_api_rejects_untrusted_host() -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.get(
            "/api/documents/00000000-0000-0000-0000-000000000001",
            headers={"host": "external.example"},
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_access_required"


def test_request_validation_errors_use_the_documented_error_shape() -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        invalid_uuid = client.get("/api/documents/not-a-uuid", headers={"host": "localhost:8000"})
        invalid_limit = client.get(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents?limit=0",
            headers={"host": "localhost:8000"},
        )

    for response in (invalid_uuid, invalid_limit):
        assert response.status_code == 422
        assert response.json() == {
            "error": {"code": "validation_error", "message": "Request is invalid"}
        }


def test_upload_request_body_limit_is_enforced_before_ingestion() -> None:
    application = create_app(DocumentAPISettings(enabled=True, request_body_limit_bytes=512))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents",
            headers={"host": "localhost:8000"},
            files={"file": ("source.pdf", b"x" * 2048, "application/pdf")},
            data={"kind": "original"},
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_streamed_upload_without_content_length_obeys_total_body_limit() -> None:
    application = create_app(DocumentAPISettings(enabled=True, request_body_limit_bytes=512))
    boundary = "api-limit-boundary"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\noriginal\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + b"x" * 2048
        + f"\r\n--{boundary}--\r\n".encode()
    )
    chunks = (body[index : index + 100] for index in range(0, len(body), 100))

    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents",
            headers={
                "host": "localhost:8000",
                "content-type": f"multipart/form-data; boundary={boundary}",
            },
            content=chunks,
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_multiple_upload_files_are_rejected_before_ingestion() -> None:
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents",
            headers={"host": "localhost:8000"},
            files=[
                ("file", ("one.pdf", b"one", "application/pdf")),
                ("file", ("two.pdf", b"two", "application/pdf")),
            ],
            data={"kind": "original"},
        )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_multipart"


def test_duplicate_unexpected_and_oversized_text_fields_are_rejected(monkeypatch) -> None:
    def unexpected_ingestion(*args, **kwargs):
        raise AssertionError("invalid multipart input must not reach ingestion")

    monkeypatch.setattr(api_router, "_ingest", unexpected_ingestion)
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        headers = {"host": "localhost:8000"}
        path = "/api/tenders/00000000-0000-0000-0000-000000000001/documents"
        duplicate = client.post(
            path,
            headers=headers,
            files=[
                ("file", ("source.pdf", b"ignored", "application/pdf")),
                ("kind", (None, "original")),
                ("kind", (None, "amendment")),
            ],
        )
        unexpected = client.post(
            path,
            headers=headers,
            files=[
                ("file", ("source.pdf", b"ignored", "application/pdf")),
                ("kind", (None, "original")),
                ("other", (None, "value")),
            ],
        )
        oversized = client.post(
            path,
            headers=headers,
            files=[
                ("file", ("source.pdf", b"ignored", "application/pdf")),
                ("kind", (None, "original")),
                ("published_at", (None, "x" * 4097)),
            ],
        )

    for response in (duplicate, unexpected, oversized):
        assert response.status_code == 400
        assert response.json()["error"]["code"] in {
            "invalid_multipart_fields",
            "invalid_multipart",
        }


def test_processing_capacity_rejects_without_queueing_and_releases_after_work() -> None:
    async def exercise() -> None:
        capacity = BoundedSemaphore(1)
        capacity.acquire()
        sent = []

        async def endpoint(scope, receive, send):
            await send({"type": "http.response.start", "status": 201, "headers": []})
            await send({"type": "http.response.body", "body": b"done"})

        middleware = DocumentAPIBoundary(endpoint, capacity=capacity)
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/documents/id/extraction-runs",
            "headers": [(b"host", b"localhost:8000")],
            "client": ("127.0.0.1", 50000),
        }

        async def receive():
            raise AssertionError("busy processing request must not start receiving its body")

        async def send(message):
            sent.append(message)

        await middleware(scope, receive, send)
        assert sent[0]["status"] == 503
        capacity.release()

        sent.clear()
        await middleware(scope, receive, send)
        assert sent[0]["status"] == 201
        assert capacity.acquire(blocking=False)
        capacity.release()

    asyncio.run(exercise())


def test_capacity_waits_for_blocking_work_after_asgi_cancellation() -> None:
    async def exercise() -> None:
        capacity = BoundedSemaphore(1)
        started, finish = Event(), Event()

        def blocking_operation() -> None:
            started.set()
            finish.wait()

        async def endpoint(scope, receive, send):
            await run_in_threadpool(blocking_operation)

        middleware = DocumentAPIBoundary(endpoint, capacity=capacity)
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/documents/id/parse-runs",
            "headers": [(b"host", b"localhost:8000")],
            "client": ("127.0.0.1", 50000),
        }
        task = asyncio.create_task(middleware(scope, lambda: None, lambda message: None))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        assert not capacity.acquire(blocking=False)
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert capacity.acquire(blocking=False)
        capacity.release()

    asyncio.run(exercise())


def test_source_content_serves_only_verified_registered_bytes(tmp_path, monkeypatch) -> None:
    import hashlib

    from app.documents.storage import LocalBlobStorage

    content = b"%PDF-1.7\nregistered source\n"
    storage = LocalBlobStorage(tmp_path)
    blob = storage.store(io.BytesIO(content), max_bytes=100)
    document = SourceDocument(
        tender_id=uuid4(),
        kind=DocumentKind.ORIGINAL,
        filename="source.pdf",
        content_sha256=blob.sha256,
    )
    _install_document_lookup(monkeypatch, document)
    monkeypatch.setattr(api_router, "_storage", lambda: storage)
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        response = client.get(
            f"/api/documents/{document.id}/content", headers={"host": "localhost:8000"}
        )
    assert response.status_code == 200
    assert response.content == content
    assert hashlib.sha256(response.content).hexdigest() == document.content_sha256
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "inline"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert "etag" not in response.headers and "accept-ranges" not in response.headers


@pytest.mark.parametrize(
    "replacement",
    [b"X" * 12, b"short", b"source bytes extended", b"X" * (25 * 1024 * 1024 + 1)],
)
def test_source_content_integrity_failures_never_return_pdf(
    tmp_path, monkeypatch, replacement
) -> None:
    import hashlib

    original = b"source bytes"
    digest = hashlib.sha256(original).hexdigest()
    root = tmp_path
    path = root / "blobs" / digest[:2] / digest[2:4] / digest
    path.parent.mkdir(parents=True)
    path.write_bytes(replacement)
    document = SourceDocument(
        tender_id=uuid4(), kind=DocumentKind.ORIGINAL, filename="x.pdf", content_sha256=digest
    )
    _install_document_lookup(monkeypatch, document)
    monkeypatch.setattr(api_router, "_storage", lambda: LocalBlobStorage(root))
    with TestClient(
        create_app(DocumentAPISettings(enabled=True)), client=("127.0.0.1", 50000)
    ) as client:
        response = client.get(
            f"/api/documents/{document.id}/content", headers={"host": "localhost:8000"}
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_integrity_failed"
    assert replacement not in response.content
    assert str(root).encode() not in response.content


def test_source_content_missing_unknown_malformed_and_disabled(monkeypatch) -> None:
    touched = []
    _install_document_lookup(monkeypatch, None)

    class MissingStorage:
        def read_verified(self, *_args, **_kwargs):
            touched.append("storage")
            raise BlobNotFoundError("missing")

    monkeypatch.setattr(api_router, "_storage", MissingStorage)
    app = create_app(DocumentAPISettings(enabled=True))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        unknown = client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "localhost"},
        )
        missing_id = str(uuid4())
        monkeypatch.setattr(
            api_router,
            "SourceDocumentRepository",
            lambda _session: type(
                "Repo",
                (),
                {
                    "get_by_id": lambda _, _id: SourceDocument(
                        tender_id=uuid4(),
                        kind=DocumentKind.ORIGINAL,
                        filename="x.pdf",
                        content_sha256="b" * 64,
                    )
                },
            )(),
        )
        missing = client.get(f"/api/documents/{missing_id}/content", headers={"host": "localhost"})
        malformed = client.get("/api/documents/not-a-uuid/content", headers={"host": "localhost"})
        bad_host = client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "external.test"},
        )
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "document_not_found"
    assert missing.status_code == 409 and missing.json()["error"]["code"] == "source_unavailable"
    assert malformed.status_code == 422 and malformed.json()["error"]["code"] == "validation_error"
    assert (
        bad_host.status_code == 403 and bad_host.json()["error"]["code"] == "local_access_required"
    )
    assert touched == ["storage"]
    with TestClient(
        create_app(DocumentAPISettings(enabled=False)), client=("127.0.0.1", 50000)
    ) as client:
        disabled = client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "localhost"},
        )
    assert disabled.status_code == 404 and disabled.json()["error"]["code"] == "http_error"


def test_source_content_unknown_and_bad_boundary_do_not_touch_storage_or_nonlocal_client(
    monkeypatch,
) -> None:
    touched = []

    class Repository:
        def __init__(self, _session):
            touched.append("repository")

        def get_by_id(self, _document_id):
            return None

    monkeypatch.setattr(api_router, "get_session_factory", lambda: lambda: _SessionContext())
    monkeypatch.setattr(api_router, "SourceDocumentRepository", Repository)
    monkeypatch.setattr(api_router, "_storage", lambda: touched.append("storage"))
    app = create_app(DocumentAPISettings(enabled=True))
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        bad_host = client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "external.test"},
        )
        malformed = client.get("/api/documents/not-a-uuid/content", headers={"host": "localhost"})
        assert touched == []
    with TestClient(app, client=("192.0.2.1", 50000)) as nonlocal_client:
        nonlocal_response = nonlocal_client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "localhost"},
        )
        assert touched == []
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        unknown = client.get(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "localhost"},
        )
    assert unknown.status_code == 404
    assert bad_host.status_code == 403
    assert nonlocal_response.status_code == 403
    assert malformed.status_code == 422
    assert touched == ["repository"]


def test_source_content_capacity_gate_and_releases_capacity_after_each_result(monkeypatch) -> None:
    from app.main import BoundedSemaphore

    capacity = BoundedSemaphore(1)
    document = SourceDocument(
        tender_id=uuid4(), kind=DocumentKind.ORIGINAL, filename="x.pdf", content_sha256="a" * 64
    )
    _install_document_lookup(monkeypatch, document)
    monkeypatch.setattr("app.main.BoundedSemaphore", lambda _: capacity)
    outcomes = iter(
        [
            b"ok",
            BlobIntegrityError("corrupt"),
            OSError("private path"),
            RuntimeError("private details"),
        ]
    )

    class Storage:
        def read_verified(self, *_args, **_kwargs):
            result = next(outcomes)
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(api_router, "_storage", Storage)
    app = create_app(DocumentAPISettings(enabled=True))
    capacity.acquire()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        path = f"/api/documents/{document.id}/content"
        headers = {"host": "localhost:8000"}
        rejected = client.get(path, headers=headers)
        assert (
            rejected.status_code == 503
            and rejected.json()["error"]["code"] == "processing_capacity_exhausted"
        )
        assert client.get(f"/api/documents/{document.id}", headers=headers).status_code == 200
        capacity.release()
        success = client.get(path, headers=headers)
        assert success.status_code == 200 and success.content == b"ok"
        assert capacity.acquire(blocking=False)
        capacity.release()
        for expected in (409, 500, 500):
            failure = client.get(path, headers=headers)
            assert failure.status_code == expected
            assert b"private" not in failure.content
            assert capacity.acquire(blocking=False)
            capacity.release()


def test_content_route_openapi_and_head_behavior(monkeypatch) -> None:
    app = create_app(DocumentAPISettings(enabled=True))
    operation = app.openapi()["paths"]["/api/documents/{document_id}/content"]["get"]
    assert "application/pdf" in operation["responses"]["200"]["content"]
    assert {"404", "409", "422", "500", "503"} <= operation["responses"].keys()
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        response = client.head(
            "/api/documents/00000000-0000-4000-8000-000000000001/content",
            headers={"host": "localhost:8000"},
        )
    assert response.status_code == 405


def test_capacity_is_held_until_artifact_response_delivery_finishes() -> None:
    async def exercise() -> None:
        capacity = BoundedSemaphore(1)
        body_sending, finish_sending = Event(), Event()

        async def endpoint(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            body_sending.set()
            await asyncio.to_thread(finish_sending.wait)
            await send({"type": "http.response.body", "body": b"verified"})

        async def send(message):
            pass

        middleware = DocumentAPIBoundary(endpoint, capacity=capacity)
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/parse-runs/id/artifact",
            "headers": [(b"host", b"localhost:8000")],
            "client": ("127.0.0.1", 50000),
        }
        task = asyncio.create_task(middleware(scope, lambda: None, send))
        assert await asyncio.to_thread(body_sending.wait, 2)
        assert not capacity.acquire(blocking=False)
        finish_sending.set()
        await task
        assert capacity.acquire(blocking=False)
        capacity.release()

    asyncio.run(exercise())


def test_capacity_is_released_when_application_fails() -> None:
    async def exercise() -> None:
        capacity = BoundedSemaphore(1)

        async def endpoint(scope, receive, send):
            raise RuntimeError("sanitized application failure")

        middleware = DocumentAPIBoundary(endpoint, capacity=capacity)
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/documents/id/parse-runs",
            "headers": [(b"host", b"localhost:8000")],
            "client": ("127.0.0.1", 50000),
        }
        with pytest.raises(RuntimeError):
            await middleware(scope, lambda: None, lambda message: None)
        assert capacity.acquire(blocking=False)
        capacity.release()

    asyncio.run(exercise())


def test_upload_storage_failure_is_sanitized_and_does_not_succeed(monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise DocumentIngestionStorageError("/private/storage/path")

    monkeypatch.setattr(api_router, "_ingest", fail)
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/tenders/00000000-0000-0000-0000-000000000001/documents",
            headers={"host": "localhost:8000"},
            files={"file": ("source.pdf", b"pdf bytes", "application/pdf")},
            data={"kind": "original"},
        )

    assert response.status_code == 500
    assert "/private/storage/path" not in response.text
    assert response.json()["error"]["code"] == "storage_failure"


def test_parse_persistence_failure_is_sanitized(monkeypatch) -> None:
    class FailingParser:
        def __init__(self, *args, **kwargs):
            pass

        def parse(self, document_id):
            raise SQLAlchemyError("password=secret SQL SELECT private_data")

    monkeypatch.setattr(api_router, "DocumentParsingService", FailingParser)
    monkeypatch.setattr(api_router, "get_session_factory", lambda: object())
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.post(
            "/api/documents/00000000-0000-0000-0000-000000000001/parse-runs",
            headers={"host": "localhost:8000"},
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "persistence_unavailable"
    assert "secret" not in response.text and "SELECT" not in response.text


def test_artifact_integrity_failure_is_sanitized(monkeypatch) -> None:
    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeFactory:
        def __call__(self):
            return FakeSession()

    class FakeRepository:
        def __init__(self, session):
            pass

        def get(self, run_id):
            return type("Run", (), {"artifact_sha256": "a" * 64})()

    class FailingParser:
        def __init__(self, *args, **kwargs):
            pass

        def load_artifact_bytes(self, run):
            raise ParseArtifactIntegrityError("/private/path and document text")

    monkeypatch.setattr(api_router, "get_session_factory", lambda: FakeFactory())
    monkeypatch.setattr(api_router, "DocumentParseRunRepository", FakeRepository)
    monkeypatch.setattr(api_router, "DocumentParsingService", FailingParser)
    application = create_app(DocumentAPISettings(enabled=True))
    with TestClient(application, client=("127.0.0.1", 50000)) as client:
        response = client.get(
            f"/api/parse-runs/{'00000000-0000-0000-0000-000000000001'}/artifact",
            headers={"host": "localhost:8000"},
        )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "artifact_unavailable"
    assert "/private/path" not in response.text and "document text" not in response.text
