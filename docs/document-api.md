# Local document API

The document API exposes validated PDF ingestion, parsing, history, and verified artifact retrieval. Upload and parsing are separate operations: uploading a document never starts parsing. The API is disabled unless explicitly enabled.

## Start a local instance

Copy the example environment file if needed, set local PostgreSQL credentials in `.env`, and start the database:

```sh
[ -f .env ] || cp .env.example .env
make db-up
make db-migrate
```

Create or reuse a local test tender:

```sh
cd apps/api
uv run --locked python - <<'PY'
from datetime import UTC, datetime
from uuid import UUID

from app.db.repositories import TenderRepository
from app.db.session import get_session_factory
from app.domain.models import Tender

tender_id = UUID("00000000-0000-4000-8000-000000000056")
with get_session_factory().begin() as session:
    if TenderRepository(session).get(tender_id) is None:
        TenderRepository(session).add(
            Tender(id=tender_id, title="Local API test tender", created_at=datetime.now(UTC))
        )
print(tender_id)
PY
cd ../..
mkdir -p .local/document-storage
export DOCUMENT_API_ENABLED=true
export DOCUMENT_STORAGE_ROOT="$(pwd)/.local/document-storage"
make dev-api
```

`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` are read from `.env`. The API activation and storage root are exported for this server process; the storage root must remain under application control. Swagger UI is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs), and OpenAPI is at [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json).

The repository command binds Uvicorn to `127.0.0.1:8000`. Keep that loopback bind; do not expose this API to a network. The API accepts browser writes only from `http://localhost:5173` and `http://127.0.0.1:5173`, and requires a loopback client plus a `localhost`, `127.0.0.1`, or `::1` Host. It does not trust forwarded headers. These restrictions are not authentication or tender-level authorization.

## Upload and process

Upload an original PDF:

```sh
document_id=$(curl --fail-with-body -sS \
  -F 'file=@original.pdf;type=application/pdf' -F 'kind=original' \
  http://127.0.0.1:8000/api/tenders/00000000-0000-4000-8000-000000000056/documents \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl --fail-with-body -sS -X POST \
  "http://127.0.0.1:8000/api/documents/${document_id}/parse-runs"
```

Upload an amendment with its explicit order:

```sh
curl -F 'file=@amendment-1.pdf;type=application/pdf' -F 'kind=amendment' \
  -F 'amendment_order=1' \
  http://127.0.0.1:8000/api/tenders/00000000-0000-4000-8000-000000000056/documents
```

The upload response includes the logical document `id` and source `content_sha256`. New registrations return `201`; idempotently reused content with matching logical metadata returns `200`. Conflicting content or tender slots return `409`. Document metadata does not include storage paths.

Start parsing explicitly, replacing `{document_id}` with the returned ID:

```sh
curl -X POST http://127.0.0.1:8000/api/documents/{document_id}/parse-runs
curl 'http://127.0.0.1:8000/api/documents/{document_id}/parse-runs?limit=20&offset=0'
curl http://127.0.0.1:8000/api/parse-runs/{run_id}
curl http://127.0.0.1:8000/api/parse-runs/{run_id}/artifact -o parsed-document.json
```

History is ordered by start time then run UUID. Lists default to 20 records, accept limits up to 100, and use bounded database queries. Parse-run creation returns `201` after a terminal record is persisted, including `success`, `no_text`, `partial`, or `failed` outcomes. A `failed` outcome is not an HTTP execution failure. Metadata responses omit parsed content.

Artifacts use `application/vnd.tenderdiff.parsed-document+json`. Retrieval verifies the run association, recorded size, API size bound, SHA-256, supported schema, validated processing models, and source/parser/configuration/outcome consistency before returning the same verified stored bytes. A missing artifact returns `409 artifact_unavailable`; artifacts are never regenerated during retrieval.

## Limits and security boundary

- PDF: 25 MiB and 300 pages, using the existing ingestion checks.
- Total request body: configurable `DOCUMENT_API_REQUEST_BODY_LIMIT_BYTES`, default 26 MiB.
- Upload multipart body: the lower of the total limit and the PDF byte limit plus configurable `DOCUMENT_API_MULTIPART_OVERHEAD_BYTES` (default 1 MiB).
- Multipart: one file, at most three text fields, each at most 4 KiB. Only `file`, `kind`, `amendment_order`, and `published_at` are accepted; duplicate fields are rejected.
- API artifact processing/retrieval: configurable `DOCUMENT_API_ARTIFACT_LIMIT_BYTES`, default 64 MiB. Offline artifact storage remains independently configured at 512 MiB.
- Expensive API operations: `DOCUMENT_API_MAX_CONCURRENT_OPERATIONS`, default one per process, with excess work rejected as `503`. This is not a deployment-wide limit.

FastAPI's received-body and Starlette's multipart limits apply before application processing, including streamed bodies without `Content-Length`. Upload bytes are still counted by the existing streaming validator. Verified artifact retrieval is size-bounded, but parsing serialization can temporarily use more memory than the final artifact size. Parsing has no hard execution deadline; disconnecting a client does not safely stop an active PDF operation.

This is trusted-local development functionality, not a public service. Before public exposure, implement authentication, resource-level authorization, parser isolation, hard execution deadlines, deployment-level CPU/memory/resource limits, and abuse controls. Process-local concurrency does not coordinate multiple workers. Filesystem publication and PostgreSQL commits are not one atomic transaction; shared blobs may remain after a database rollback.

## HTTP errors

Errors use `{"error":{"code":"...","message":"..."}}`. Expected status codes are `400` malformed multipart, `404` missing tender/document/run, `409` logical conflicts or unavailable artifacts, `413` request/PDF size limits, `415` unsupported media or file type, `422` invalid metadata/PDF, `503` persistence unavailability or capacity exhaustion, and `500` unexpected storage/application failures. Error messages do not include storage paths, SQL, document text, or stack traces.

Interactive OpenAPI is available at `/docs` while the local API is running.
