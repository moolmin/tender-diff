# Local document API

The document API exposes validated PDF ingestion, parsing, history, and verified artifact retrieval. Upload and parsing are separate operations: uploading a document never starts parsing. The API is disabled unless explicitly enabled.

`GET /api/documents/{document_id}/content` returns the registered source as inline
`application/pdf` only after verifying its stored bytes against `content_sha256`. It is a
bounded, in-memory read (maximum 25 MiB), with `X-Content-Type-Options: nosniff` and
`Cache-Control: no-store`; it does not support Range requests or caching. A missing blob returns
`409 source_unavailable`; altered, truncated, extended, or oversized content returns
`409 source_integrity_failed`. Unknown documents return `404 document_not_found`, invalid UUIDs
return `422 validation_error`, and storage failures return sanitized `500 storage_failure`.
The route uses the same loopback Host/client boundary as other document endpoints and shares
the process-local capacity gate with upload and processing operations; overload returns
`503 processing_capacity_exhausted`. `HEAD` is unsupported.

## Start a local instance

Copy the example environment file if needed, set local PostgreSQL credentials in `.env`, and start the database:

```sh
[ -f .env ] || cp .env.example .env
make db-up
make db-migrate
```

Start the API after creating the local database and storage directory:

```sh
mkdir -p .local/document-storage
export DOCUMENT_API_ENABLED=true
export DOCUMENT_STORAGE_ROOT="$(pwd)/.local/document-storage"
make dev-api
```

`POST /api/tenders` accepts strict JSON `{"title":"...","buyer":"...","solicitation_number":"..."}` and
returns `201` with `{id,title,buyer,solicitation_number,created_at}`. The server assigns the UUID and UTC
timestamp. Title is 1–500 characters, buyer is optional up to 500 characters, and solicitation_number
(as shown on the notice, including provincial bid or opportunity numbers; entered by a person
and not verified) is optional up to 200
characters; none may be whitespace-only, and accepted strings are stored as submitted.
`GET /api/tenders?limit=20&offset=0` returns the newest first (timestamp, then UUID), with limit
1–100 and offset ≥0. Each list item adds a derived `stage`: `no_documents`, `baseline_pending`
(documents but no tender state), `open_issues` (a baseline plus an unresolved review issue or
open reconciliation conflict), or `baseline_established`. The stage is computed in the list
query from persisted rows and is not a tender fact; it does not claim that every amendment is
settled. `GET /api/tenders/{id}`
returns one tender without a stage, or `404 tender_not_found`. Invalid bodies and query/path values return
`422 validation_error`; database failures return `503 persistence_unavailable`.

The local access boundary covers the exact collection path `/api/tenders`, its trailing-slash
form, and nested tender paths before routing or slash redirects.

After the server is running, create a tender in another terminal and use its returned ID:

```sh
export TENDER_ID="$(curl --fail-with-body -sS -X POST http://127.0.0.1:8000/api/tenders \
  -H 'content-type: application/json' -d '{"title":"Local API test tender"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
```

`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` are read from `.env`. The API activation and storage root are exported for this server process; the storage root must remain under application control. Swagger UI is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs), and OpenAPI is at [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json).

The repository command binds Uvicorn to `127.0.0.1:8000`. Keep that loopback bind; do not expose this API to a network. The API accepts browser writes only from `http://localhost:5173` and `http://127.0.0.1:5173`, and requires a loopback client plus a `localhost`, `127.0.0.1`, or `::1` Host. It does not trust forwarded headers. These restrictions are not authentication or tender-level authorization.

## Upload and process

Upload an original PDF:

```sh
document_id=$(curl --fail-with-body -sS \
  -F 'file=@original.pdf;type=application/pdf' -F 'kind=original' \
  "http://127.0.0.1:8000/api/tenders/${TENDER_ID}/documents" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl --fail-with-body -sS -X POST \
  "http://127.0.0.1:8000/api/documents/${document_id}/parse-runs"
```

Upload an amendment with its explicit order:

```sh
curl -F 'file=@amendment-1.pdf;type=application/pdf' -F 'kind=amendment' \
  -F 'amendment_order=1' \
  "http://127.0.0.1:8000/api/tenders/${TENDER_ID}/documents"
```

An amendment may also be registered without an order and confirmed later with
`PUT /api/tenders/{tender_id}/documents/{document_id}/amendment-order` and the strict JSON body
`{"amendment_order": 1}`. The order may be assigned only once; repeating the same value is
idempotent, while a different value returns `409 amendment_order_already_confirmed`. A mistaken
confirmed order cannot be corrected through this API. Confirmation rejects orders at or before
the current applied history, and rejects orders already used by another amendment. Gaps are
allowed when confirming; existing amendment resolution and application checks still block
out-of-sequence application. Publication dates are not compared.

The endpoint returns `404 tender_not_found` or `document_not_found`, and `409` with
`document_not_amendment`, `amendment_order_already_confirmed`,
`amendment_order_precedes_applied_history`, or `amendment_order_taken`. Persistence failures
return `503 persistence_unavailable`.

Re-uploading identical bytes with the confirmed order reuses the existing document (`200`);
re-uploading without an order conflicts with its confirmed metadata (`409 document_conflict`).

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

## Procurement extraction

Extraction is explicit and separate from upload, parsing, run-history reads, and artifact retrieval. `POST /api/documents/{document_id}/extraction-runs` executes the server-configured native-PDF strategy by default and returns `201` with its persisted terminal run. There is no request body or production strategy selector; parsed-document input remains available to the comparative evaluation service. New runs use `procurement-extraction-v4`; each run retains the source hash, document kind, prompt version and fingerprint, normalization version, strategy, model and token metadata when available, timestamps, artifact availability, and sanitized failure details. The v3 and v4 prompts require evidence quotes and amendment target quotes to be exact, contiguous excerpts from one source location. It forbids paraphrase, ellipses, and combining distant lines, table cells, columns, or labels and values; noncontiguous context belongs in `section_hint` or `table_context`, and separate locations require separate evidence items. When no contiguous quote supports a value, the quote and target quote remain null and an ungrounded value is marked uncertain. v4 keeps every v3 rule and changes one preference: the quote is the shortest contiguous excerpt that occurs only once on its page, extended only with adjacent same-line text (such as a row label) when the bare value repeats. Runs made with `procurement-extraction-v2` or `-v3` retain that version and fingerprint for reproducibility. The output schema and contract fingerprint are unchanged. Missing provider metadata is `null`.

Enable live HTTP execution only with both `DOCUMENT_API_ENABLED=true` and explicit `DOCUMENT_API_EXTRACTION_ENABLED=true`. Configure `OPENAI_API_KEY` and `LLM_MODEL` as described in the root README. The server's bounded `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, PDF size and retry settings apply. Missing provider credentials/configuration after a registered source is resolved produce a persisted `failed` run and an HTTP `201`; unsupported/oversized PDFs, provider errors, and contract validation failures also produce persisted terminal failure runs. Unknown documents return `404`; disabled execution returns `503` before a run begins. Database failures return `503`. Source resolution failures before a source is established cannot be recorded. These APIs do not automatically verify candidates or change authoritative tender state.

```sh
export DOCUMENT_API_ENABLED=true
export DOCUMENT_API_EXTRACTION_ENABLED=true
curl -X POST http://127.0.0.1:8000/api/documents/{document_id}/extraction-runs
curl 'http://127.0.0.1:8000/api/documents/{document_id}/extraction-runs?limit=20&offset=0'
curl http://127.0.0.1:8000/api/extraction-runs/{run_id}
curl http://127.0.0.1:8000/api/extraction-runs/{run_id}/artifact -o extraction.json
```

History is newest first by start time then run UUID. Lists default to 20 and allow up to 100 runs. Run responses are bounded metadata and do not embed candidate output. Artifacts use `application/vnd.tenderdiff.extraction+json`; retrieval validates the supported schema, source/document identity, run metadata, configured size bound, and canonical-content digest before returning the persisted result as canonical JSON bytes. A failed run or invalid, oversized, or inconsistent artifact returns `409 artifact_unavailable`. Older extraction records without the artifact digest metadata are not retrievable through this verified endpoint. Extraction JSON is persisted in PostgreSQL JSONB, so the endpoint returns a verified canonical JSON representation; unlike parsing artifacts, JSONB does not retain the original input byte formatting.

Local extraction can incur provider charges and sends the procurement PDF to OpenAI for processing. Enabling the local endpoint does not establish permission to send third-party procurement documents to an external provider. The configured process-local operation limit (default one) covers extraction execution and artifact reads; excess requests are rejected with `503` without queueing. The source PDF limit is 25 MiB and artifact responses default to at most 64 MiB. The limit is process-local, not deployment-wide. No automatic retries or strategy fallback is added by this API.

## Verification and reconciliation

With `DOCUMENT_API_ENABLED=true`, the API also exposes trusted-local verification and reconciliation under `/api/tenders/{tender_id}`. `GET /evidence?ids=<uuid>&ids=<uuid>` requires 1–100 repeated UUID values; duplicates are collapsed at their first position. It returns stored same-tender evidence in first-request order and `missing_ids` for requested IDs not found within the tender; nonexistent and other-tender IDs are indistinguishable. `GET /verification-executions?extraction_run_id=<uuid>&limit=20&offset=0` accepts an optional extraction run UUID, limit 1–100 (default 20), and nonnegative offset (default 0). It returns history with legacy executions (no `record_sequence`) first in execution ID order, which is not chronological, followed by sequenced executions in `record_sequence` order. Each item reports `record_sequence` and a display-only `recorded_at`, both null for legacy rows. Both endpoints are read-only and are not subject to the processing capacity gate. `GET /evidence/excerpts?ids=…` takes the same 1–100 IDs and returns each found span with document metadata, the parse run used, and a bounded excerpt (two lines each side, at most 400 characters each side) with quote offsets inside the excerpt. Resolution first follows persisted accepted amendment evidence to its single verification location and exact parse run; a table-cell result uses `table_cell_match` with basis `verification_lineage`. Missing or mismatched lineage is `lineage_unavailable` and never switches parse runs. Other spans use the newest run with an artifact: valid recorded offsets, then a unique exact page-text match. When neither exists and the span has no offsets, the endpoint searches `TEXT` cells on that same page using the bounded whitespace rule; one cell occurrence with no page-text match is `table_cell_match` with basis `relocated`. Repeated or cross-representation matches are `ambiguous_text_match`. `quote_not_found`, `page_failed`, `page_unavailable`, and `parse_unavailable` return no excerpt text. Table-cell excerpt coordinates are zero-based table, row, and column indexes; quote offsets address the returned cell excerpt. They are presentation locations only and are not persisted evidence offsets or verification outcomes. Excerpts locate text for reading only; they do not establish semantic correctness or acceptance. Because it loads whole parse artifacts, this endpoint shares the processing capacity gate. Database failures return sanitized `503 persistence_unavailable` errors. Verification accepts a complete `VerificationInputs` object naming the exact source digest, extraction run and artifact digest, candidate path, and parse run/artifact digest when source evidence is resolved. The resulting verification and acceptance policy are stored as an immutable execution. A reviewer decision must name that execution and its decision timestamp and rationale; decision history is append-only and its stable retrieval order does not imply chronology. Reconciliation responses are typed in the OpenAPI schema.

`POST /baseline` requires a `BaselineRequest` with an explicit original source/artifact and accepted candidate decisions. Conflicting baseline claims are recorded and returned for review with stable conflict identities. Resolve each conflict through `POST /conflicts/{conflict_id}/decisions`; then retry the same baseline request with the exact returned identities in `conflict_ids`. The service accepts only individually reviewed selections and preserves unresolved claims. `POST /amendments/resolve` requires the exact prior state, selected source IDs, and a review decision snapshot; it returns a deterministic resolution without applying it. `POST /amendments/apply` requires the exact prior state reference, amendment review decision snapshots, and operation preconditions; it uses the locked, atomic application service. `GET /state`, `/history`, `/conflicts`, `/issues`, and `/coverage` expose tender-scoped state and review information. Coverage currently reports `unknown` with `explicit_processing_selection_required` because no persisted source-processing selection can prove completeness. No latest run, amendment order, current state for a write, or conflict winner is inferred. An amendment registered without an order can be assigned one later with [`PUT /api/tenders/{tender_id}/documents/{document_id}/amendment-order`](#upload-and-process).

An effective stored `reject` or `defer` for the same tender and exact verification inputs blocks inline acceptance. A reviewer may explicitly supersede the effective blocking decision IDs by supplying the `supersedes_review_decision_ids` field, sorted by UUID value, on each accepted decision in `/amendments/apply`; `/amendments/resolve` never fills this field. Missing or stale IDs return HTTP 409 with `review_decision_blocks_acceptance` or `review_supersession_mismatch`; references with no local blocker return `review_supersession_unnecessary`. Ambiguous legacy histories return `review_history_ambiguous`; corrupt stored decisions return HTTP 500. Supersession applies only to that application and leaves append-only review history intact.

`GET /api/tenders/{tender_id}/verification-results?extraction_run_id=<uuid>&parse_run_id=<uuid>&limit=100&offset=0` requires both run IDs and accepts limit 1–500, nonnegative offset, and optional `current_state`, `source_match`, and `reverification_eligible` filters. It validates both selected artifacts and returns one item per evidence entry in extraction collection/candidate/evidence order, including the current applicable execution, exact inputs, history counts, and reverification status. The `totals` object always covers all clues in the selected scope; `total_matching` and `items` reflect filters and pagination. Current result selection uses the active verification policy, implementation, and acceptance policy versions, and never transfers review decisions between executions. Unknown or foreign run IDs return 404; runs from different documents return 409 `provenance_mismatch`.

### Amendment proposal, blockers, and server-built preconditions

The server owns every fingerprint. Clients pass the values below verbatim and never compute them.

- `GET /verification-executions/{execution_id}/amendment-proposal` returns, for an amendment proposal execution:
  - `verification_execution_id`, `tender_id`, `source_document_id`, `source_sha256`;
  - the execution's exact `verification_inputs`;
  - the stored `proposal`;
  - `proposal_sha256`, computed by the canonical `proposal_fingerprint`.

  The proposal is loaded through the same digest-checked path that resolve uses. A review decision submits `proposal_sha256` unchanged. It is fixed for an execution, because extraction artifacts are immutable.
- `GET /verification-executions/{execution_id}/amendment-blockers` returns the effective blockers that `/amendments/apply` would currently enforce for that execution's exact verification inputs, across every execution of the same tender that shares them:
  - `clear`: an empty `blocking_decision_ids` list.
  - `blocked`: decision IDs sorted by UUID, with the stored decisions in `blocking_decisions` in the same order.
  - `ambiguous`: `reason_code: "review_history_ambiguous"` and `null` lists; apply fails closed.

  The result is informational and can become stale. Apply recomputes the blockers inside its locked transaction, and a changed set returns `review_supersession_mismatch` without changing state.
- `GET /verification-executions/{execution_id}/effective-decision` returns `verification_execution_id`, `status` (`none`, `effective`, or `ambiguous`), and the effective decision or `null`. It uses the greatest non-null decision order; legacy missing ordering or tied greatest orders are reported as ambiguous. This informational read is stricter than baseline acceptance, which ignores legacy null-order rows. Missing tenders and executions return 404, and persistence outages return 503.
- `POST /amendments/resolve` additionally returns `preconditions`, which is non-null only when `status` is `resolved`. It holds the `ApplicationPreconditions` built from the validated prior state:
  - the operation ID, version, and fingerprint;
  - the source identity;
  - for an update or removal, the target's persisted `revision_id` and `current_value_sha256`;
  - for an addition, a `null` target.

  Preconditions belong to that exact decision and prior state. Any state change or decision edit requires a new resolve. A decision that supersedes blockers resolves to operation version `3`, so supersession must be included before resolving.

None of these values authorize anything. Apply-time validation against authoritative state is unchanged. Resending an identical apply body for a decision that was already applied returns `already_applied` without a `resulting_state`.

### Proposal application identity and status

A new decision ID mints a new operation ID, so decision replay alone cannot stop a second application of the same proposal. `/amendments/apply` therefore also checks the **logical proposal identity**:

- tender;
- amendment `source_document_id` and `source_sha256`;
- `extraction_run_id` and `extraction_artifact_sha256`;
- the `proposals` candidate index.

Every field comes from the persisted acceptance decision snapshot, so no migration is needed. The identity deliberately excludes:

- the decision ID;
- the verification execution;
- the evidence index;
- the parse run;
- state, values, and text.

So another execution of the same proposal, for example one with identical inputs or one re-verified against a different parse run, maps to the same identity. A different proposal index in the same run, or another amendment, remains a distinct operation even when the text is identical.

Inside its tender lock, before resolving or recording anything, apply returns HTTP 409 `ApplicationBatchResult` with `status: "conflict"` and no `operation_ids` when:

- `proposal_already_applied`: the same identity was already applied by another decision. The response does not present the new decision as the one that succeeded.
- `application_identity_ambiguous`: an operation from the same amendment source was applied from a *different* extraction run. No content matching decides whether a re-extracted proposal is the same one, so the request fails closed. Proposals of the run that was already used remain applicable.

Exact replay of an applied decision keeps returning `already_applied`. A blocked request writes nothing.

`GET /verification-executions/{execution_id}/amendment-application` reports the persisted status for an amendment proposal execution:

- `not_applied`: `applications: []`.
- `applied`: one entry per persisted application of that identity, ordered by resulting state version. Each entry has:
  - `operation_id`, `decision_id`, the applying `verification_execution_id`, `operation_kind`, `requirement_id`, and `change_id`;
  - `resulting_state`;
  - `superseded_review_decision_ids`.

  Applications recorded before this check existed are listed as they are, not deduplicated.
- `ambiguous`: `reason_code: "application_identity_ambiguous"` and `applications: null`.

The endpoint is informational and read-only. It records no decision, runs no provider, is outside the capacity gate, and uses the same tender isolation, trusted-local boundary, and error codes as the endpoints above. A malformed or inconsistent stored acceptance returns a sanitized HTTP 500. Apply enforces the identity independently under its lock; a prior read is never required for correctness.

The proposal, blockers, application-status, and resolve endpoints are read-only and outside the processing capacity gate. Their errors are:

| Status | Code | When |
|---|---|---|
| 404 | `tender_not_found` | The tender does not exist. |
| 404 | `verification_not_found` | The execution does not exist, including another tender's execution. |
| 409 | `amendment_proposal_required` | The execution is not an amendment `proposals` candidate. |
| 409 | `amendment_proposal_unavailable` | The proposal's source, run, or artifact checks fail. |
| 503 | `persistence_unavailable` | A database failure occurred. |
| 500 | (sanitized) | Persisted integrity failures, such as tampered stored provenance. |

## Tender analysis

`POST /api/tenders/{tender_id}/analysis` analyzes an explicitly selected state range. The request names `baseline_state_id` and `target_state_id`; optional `proposal_artifact_run_ids` explicitly select proposal artifacts. The snapshots must be distinct and ordered, and no latest snapshot or extraction run is inferred. For example:

```json
{
  "baseline_state_id": "00000000-0000-4000-8000-000000000001",
  "target_state_id": "00000000-0000-4000-8000-000000000002",
  "proposal_artifact_run_ids": []
}
```

The response separates historical analysis from current observations. `findings` and `applied_revision_events` describe the selected baseline-to-target history; `historical_issue_coverage` and `historical_document_coverage` report historical coverage, currently unknown because those histories are unavailable. `current_issues` and `current_coverage` are observations from the current database snapshot, and `summary.coverage` aggregates that current coverage. `finding_scope` is `current` when the target is the latest state and `historical` otherwise; derived actions carry their own scope.

Selected proposals are returned under `proposal_selection` with application and review status `unknown`; they are not reported as applied. Summaries and action items are deterministic derived outputs, not authoritative procurement facts. The endpoint is read-only and uses one PostgreSQL repeatable-read snapshot. Historical replay uses its selected persisted states and evidence lineage; later document registrations, amendment-order confirmations, or review decisions do not reinterpret that selected history.

Analysis errors include `404 snapshot_not_found` or `proposal_artifact_not_found`; `409 broken_history` (including authorization or operation lineage that cannot be replayed) or `proposal_artifact_unavailable`; `422 invalid_snapshot_range` or `analysis_invalid` for validation failures; `503 persistence_unavailable`; and `500` for other corrupt persisted data. Other transaction setup conflicts return `409 analysis_transaction_invalid`.

All these routes share the loopback client/host and browser-origin checks above. The reviewer label remains `local_unattributed`; this is not authentication or authorization. Verification uses stored artifacts and deterministic local checks and makes no provider call. This endpoint integration adds no database migration; Phase 6 added persistence schema changes separately.

The verification/reconciliation API does not accept applicant identity or public access credentials. It is intended only for the local trusted workflow described here.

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

Errors use `{"error":{"code":"...","message":"..."}}`. Expected status codes are `400` malformed multipart, `404` missing tender/document/run, `409` logical conflicts or unavailable artifacts (including incomplete authoritative analysis history), `413` request/PDF size limits, `415` unsupported media or file type, `422` invalid metadata/PDF, `503` persistence unavailability or capacity exhaustion, and `500` unexpected storage/application failures, including corrupt persisted data outside analysis history. Error messages do not include storage paths, SQL, document text, corruption details, or stack traces.

Interactive OpenAPI is available at `/docs` while the local API is running.
