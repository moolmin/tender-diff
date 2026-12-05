# Phase 8 Implementation Plan — Product Experience

Use this plan with `ROADMAP.md`, `AGENTS.md`, `DESIGN.md`, `docs/product.md`, and the milestone-development and frontend-development skills. It records the approved Phase 8 architecture and milestone specifications. Each implementation milestone still requires explicit authorization. Roadmap items stay unchecked until their acceptance criteria and validation have passed.

The baseline for this plan is `main@e1a0081`, on branch `feat/product-experience`. This plan separates three kinds of statement:

- **Verified** — a fact about the repository at that baseline;
- **Approved** — a decision approved for Phase 8;
- **Open** — a decision gate that must close before the dependent milestone starts.

## Approved architecture and boundaries

TenderDiff's product experience is a persistent, URL-addressed tender workspace built over the existing trusted-local APIs. The backend remains the only authority for:

- evidence verification;
- acceptance policy;
- reconciliation;
- tender state;
- fingerprints;
- analysis.

The frontend runs only operations the user explicitly starts. It presents each trust dimension separately and never reconstructs, reconciles, or verifies anything itself.

### Approved decisions

- **D1 — Minimal backend API extensions.** Phase 8 may expose existing domain capabilities through small, additive, trusted-local API contracts (G1–G4 below). Each gap ships in the milestone that first consumes it, and each still needs that milestone's authorization. This plan adds no new domain engines, no unrelated backend functionality, and no weakening of existing boundaries.
- **D2 — Server-owned fingerprints.** The backend owns canonical fingerprints and exposes the existing authoritative values when reconciliation needs them (G5, milestone 8.6). The frontend treats fingerprints as opaque values and never reproduces their canonicalization. A fingerprint never replaces authorization, applicability, consistency, or apply-time validation against authoritative state.
- **D3 — Frontend tooling.** Add TanStack Query for server state, and Vitest with Testing Library (DOM environment, user-event) for frontend tests, wired into the Makefile and CI. Do not add Storybook, a global client store, OpenAPI client generation, or unrelated infrastructure.
- **D4 — Reproducible validation data.** Prefer deterministic, reviewed synthetic fixtures. A development/test-only seed command is acceptable where justified. It must reuse existing services and persistence, must not be exposed through product APIs, and must not fabricate successful processing as a substitute for exercising the workflow. Pre-populated demonstration data is kept distinct from end-to-end lifecycle tests.
- **D5 — Navigation.**
  - Global navigation: Tenders (the default route), plus Evaluations as the existing Phase 9 placeholder. There is no global Overview, because no cross-tender aggregate contract exists.
  - Workspace tabs: **Overview, Documents, Review, Current state, Changes, Analysis**.
  - The evidence inspector is a reusable `Sheet` with URL-owned selection.
  - No fabricated anchors or PDF highlights. Experiments stays deferred to Phase 9.
- **D6 — Branch.** Phase work happens on `feat/product-experience`, with one atomic commit per accepted milestone.

### Trust and presentation invariants

1. Extraction candidates come only from extraction artifacts, are labelled as unverified candidates, and never appear as current tender values.
2. Current state renders only `GET /state` snapshots. The frontend may look up a requirement by its stable ID inside a server snapshot, but never merges, diffs, or reconstructs requirement sets.
3. These are separate labelled fields, never one generic "verified" indicator:
   - evidence resolution;
   - source match;
   - semantic support;
   - acceptance policy;
   - human decision.
4. An original-document `accept` decision is not baseline establishment. The UI says the decision is not yet applied until a baseline exists.
5. Amendment decisions are recorded only inside reconciliation (`/amendments/resolve` and `/amendments/apply`). The UI exposes no generic acceptance mutation for amendment candidates.
6. Proposed changes (artifact proposals, and analysis-selected proposals whose `application_status` and `review_status` are `unknown`) are distinct in text and visuals from applied revision events.
7. Analysis is computed for an explicit snapshot pair and is not persisted. Results with `finding_scope: "historical"` show that they describe a past target version. Current issues and coverage are labelled as current observations. No analysis history, background jobs, completion metrics, or persistent action-item state is invented.
8. Summaries and actions are labelled as derived outputs and link to their findings or issues.
9. Coverage `unknown` is shown as unknown, never as complete or pending.
10. Values and identifiers are rendered exactly as received. Decimal strings are not converted to JavaScript numbers.
11. Status meaning never relies on color alone.

### Frontend state ownership

- **Server state.** TanStack Query is the only cache of server data. Query keys include the tender, revision, and run identities that determine the response. Immutable resources (snapshots and artifacts fetched by ID) may use `staleTime: Infinity`.
- **Invalidation.** Successful writes invalidate the specific affected keys.
- **No optimistic writes.** There are no optimistic updates for tender creation, review decisions, baseline establishment, amendment application, or state transitions. The UI shows the server response.
- **Mutations.** Mutations never retry automatically, and submit controls are disabled while a request is pending. Queries may retry once on network failure or 503 `persistence_unavailable`, and never on other 4xx/5xx responses or `processing_capacity_exhausted`.
- **Processing capacity.** The backend admits one expensive operation at a time by default and rejects overlap with 503 `processing_capacity_exhausted`. A workflow never starts overlapping processing mutations. Busy responses are shown with a manual retry. A pending client request is never presented as a durable background job.
- **API layer.**
  - `src/lib/api/` normalizes the `{"error":{"code","message"}}` envelope into a typed `ApiError` carrying `status`, `code`, and `message`.
  - Request and response types are hand-written next to each feature, using exact backend field names and enum strings.
- **URL-owned state:** the workspace tab, selected revision, analysis range, selected document, and evidence target. Form drafts stay in local component state.
- **Layout:** feature code lives in `src/features/<area>/`; route files stay thin.

## Verified capability matrix

The following routes are mounted only when `DOCUMENT_API_ENABLED=true`. Otherwise only `GET /api/health` exists, and every other path returns 404 `http_error`. Health exposes no capability flags.

| Capability | API (verified) | Phase 8 status |
|---|---|---|
| Tender create / list / get | none; the repository has `add` and `get`, but no list | **G1** (8.1) |
| Document upload, list, get | `POST /api/tenders/{id}/documents` (multipart; 201 new, 200 idempotent reuse), `GET /api/tenders/{id}/documents`, `GET /api/documents/{id}` | ready |
| Amendment order | `PUT /api/tenders/{id}/documents/{doc}/amendment-order` (same value is accepted again; changing it returns 409) | ready |
| Source PDF access | `GET /api/documents/{id}/content` (added in 8.2) | **G3** shipped (8.2) |
| Parse runs | `POST/GET /api/documents/{id}/parse-runs`, `GET /api/parse-runs/{id}`, `/artifact` (synchronous; a failed outcome is still a recorded run) | ready |
| Extraction runs | `POST/GET /api/documents/{id}/extraction-runs`, `GET /api/extraction-runs/{id}`, `/artifact` | ready; requires `DOCUMENT_API_EXTRACTION_ENABLED=true` and LLM configuration (otherwise 503 `extraction_disabled`) |
| Verification | `POST /api/tenders/{id}/verification-executions` (one candidate per call, with complete `VerificationInputs`), `GET …/{execution_id}`, `GET /api/tenders/{id}/verification-executions` (added in 8.3) | **G4** shipped (8.3) |
| Evidence spans by ID | `GET /api/tenders/{id}/evidence?ids=…` (added in 8.3) | **G2** shipped (8.3) |
| Original review decisions | `POST/GET …/verification-executions/{id}/decisions`. Append-only. Rationale required. `accept` is limited to eligible, resolved, uniquely matched, semantically supported **original** evidence | ready |
| Baseline | `POST /api/tenders/{id}/baseline` returns `conflict` or `initialized`. **One-shot:** once state v1 exists, every later request, including an identical retry, returns 409 `baseline_unavailable` | ready |
| Conflicts / issues / coverage | `GET /conflicts`, `POST /conflicts/{id}/decisions`, `GET /issues` (unresolved only), `GET /coverage` (always `unknown`, `explicit_processing_selection_required`) | ready |
| Amendment resolve / apply | `POST /amendments/resolve` (no persistence), `POST /amendments/apply` (locked, atomic; returns `already_applied` for a repeated operation and, since the 8.6 integrity follow-up, `proposal_already_applied` for a new decision on an applied proposal) | **G5** shipped (8.6): `GET …/verification-executions/{id}/amendment-proposal` returns the server `proposal_sha256`; resolve returns server-built `preconditions`; `GET …/amendment-blockers` returns effective blockers |
| State / history | `GET /state` (404 `baseline_missing`), `GET /history` (v1..current); requirement IDs are stable across versions | ready |
| Analysis | `POST /api/tenders/{id}/analysis` with distinct `baseline_state_id` and `target_state_id`; read-only, not persisted. Includes `applied_revision_events`, findings, summary, actions, current issues and coverage, and optionally selected proposals | ready; needs at least two snapshots |

The local boundary is enforced by `DocumentAPIBoundary` in `apps/api/app/api/security.py`:

- the client must be loopback, with a `localhost`, `127.0.0.1`, or `::1` Host;
- browser writes are accepted only from the two local Vite origins;
- there is no CORS middleware (the Vite dev server proxies `/api`);
- reviewer identity is always `local_unattributed`.

### Integration gaps

- **G1 — Tender management (8.1, high risk).**
  - Add `POST /api/tenders`, `GET /api/tenders`, and `GET /api/tenders/{tender_id}`, plus a repository `list` method. No migration is needed.
  - The boundary prefix is `/api/tenders/` with a trailing slash, so the collection path `/api/tenders` would bypass the loopback, Host, and Origin checks. The boundary must cover it explicitly.
- **G2 — Evidence spans (8.3, medium).**
  - Add a tender-scoped, bounded `GET /api/tenders/{tender_id}/evidence?ids=…`, reusing `EvidenceRepository.list_by_ids`.
  - It returns stored quotes and locations only.
- **G3 — Source document content (8.2, medium).**
  - There is currently no route to retrieve the original PDF. Add `GET /api/documents/{document_id}/content` returning `application/pdf` with `Content-Disposition: inline`.
  - The bytes come from immutable blob storage. Verify their size and SHA-256 against the registered `content_sha256` before serving; on an integrity failure, return a sanitized 409 rather than unverified bytes.
  - The path is already inside the boundary prefix (`/api/documents/`). It must be added explicitly to the boundary's expensive-operation capacity gate, which currently matches only upload, parse, extraction, verification POSTs, and `…/artifact` GETs.
  - The frontend opens it in the browser's native PDF viewer, optionally with a `#page=N` fragment. There is no PDF rendering subsystem and no highlighting.
- **G4 — Verification execution listing (8.3, medium).**
  - Add `GET /api/tenders/{tender_id}/verification-executions` with an optional `extraction_run_id` filter, returning existing response items, so executions can be rediscovered after a page refresh.
- **G5 — Amendment fingerprints (8.6, high).**
  - Today a client must reproduce `proposal_fingerprint` (`reconciliation/operations.py`) and `_value_sha` (`reconciliation/application.py`). Both are Python `json.dumps(..., sort_keys=True, separators=(",", ":"))` with ASCII escaping, applied over Pydantic JSON.
  - Per D2, the server exposes these values additively: the proposal fingerprint for proposal candidates, and server-built `ApplicationPreconditions` on a `resolved` `OperationResolution`.
  - Apply-time validation stays unchanged.
  - **Shipped in 8.6**; see the 8.6 status for the exact contracts. The 8.6 integrity follow-up added the read-only `GET …/amendment-application` status.

## Decision gate before 8.6 — review decision supersession

**Resolved (approved for and shipped in 8.6).** The user approved G5 (server-owned fingerprints) and the read-only blocker contract below. The verified behavior in this section was reconfirmed against the implementation and is unchanged.

Verified behavior (`ReviewDecisionRepository.effective_amendment_blockers`, `apply_amendment`):

- **Scope.** Blockers are computed for one tender and the *exact* amendment `VerificationInputs`, across every verification execution sharing those inputs. They do not cross tenders, amendments, or candidates. A decision on a different execution with identical inputs can block; a decision on different inputs cannot.
- **Eligibility.** For each such execution, the effective decision is the one with the greatest persisted `decision_order`. An effective `reject` or `defer` blocks acceptance. Missing or duplicate ordering, or an effective stored `accept`, makes the history ambiguous, and application fails closed with `review_history_ambiguous`.
- **Apply-time revalidation.** For each accepted decision, `apply_amendment` recomputes the blockers inside the locked application transaction. The supplied `supersedes_review_decision_ids` must equal the sorted blocker set, otherwise the outcome is one of:
  - `review_decision_blocks_acceptance`;
  - `review_supersession_mismatch`;
  - `review_supersession_unnecessary`.
- **Concurrency.** A decision recorded between discovery and apply changes the blocker set. Apply then returns the mismatch outcome and changes no state. The UI must refetch and ask the reviewer again.
- **Already-superseded decisions.** Supersession applies only to that application and leaves the append-only history intact. A repeated application returns `already_applied` before the supersession check.

The existing API cannot return the blocker set without the frontend reimplementing the "effective decision" rule across execution histories, which is disallowed. **Proposed smallest contract (to approve with 8.6):**

- a read-only `GET /api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-blockers`;
- it calls the existing `effective_amendment_blockers` with that execution's inputs;
- it returns the sorted blocking decision IDs, or an explicit ambiguous status.

The frontend passes these IDs verbatim, only after the reviewer explicitly confirms supersession. Apply-time revalidation remains authoritative.

## Baseline and amendment review policy

- Baseline establishment is one-shot.
- The baseline confirmation must state that only the listed accepted decisions are included, and that original candidates accepted later cannot enter tender state through baseline.
- The frontend adds no baseline eligibility rules; it reports the server's outcome.
- Original-document review (`…/decisions`) and amendment decisions recorded during application are separate workflows.

## Milestones

Shared requirements for every milestone:

- `make check` passes, including the frontend tests.
- Backend changes have pytest coverage. Real-PostgreSQL behavior is validated with `make db-test` against the isolated `tenderdiff_test` database; the supervisor runs this centrally, never in parallel agents.
- Frontend changes follow the frontend-development skill, with browser verification at desktop and mobile widths when layout is affected. Automated results are reported separately from observed browser behavior.
- Medium- and high-risk milestones get a fresh independent review. High-risk milestones have written acceptance scenarios before implementation.
- Each accepted milestone becomes one atomic commit, with its roadmap update in the same commit.

| # | Milestone | Depends on | Backend | Risk |
|---|---|---|---|---|
| 8.1 | Tender management, API foundation, workspace shell | — | G1 | High |
| 8.2 | Document registration and processing | 8.1 | G3 | Medium |
| 8.3 | Verification outcomes and evidence inspector | 8.2 | G2, G4 | High |
| 8.4 | Original review, conflicts, and baseline | 8.3 | — | High |
| 8.5 | Current state and revision history | 8.4 | — | Medium |
| 8.6 | Amendment reconciliation | 8.3, 8.5, supersession gate | G5 (+ blocker read) | High |
| 8.7 | Changes and analysis | 8.6 | — | Medium |
| 8.8 | Workspace overview and product validation | all | — | Medium |

### 8.1 — Tender management, API foundation, workspace shell

**Objective.** Users can create, list, and reopen tenders from the real API and navigate a workspace whose unimplemented tabs are labelled truthfully.

**Scope.**

- **Backend (G1).**
  - Request model `{title, buyer?}`. Strict JSON; unknown fields are rejected. `title` is 1–500 characters and not whitespace-only. `buyer` is optional, ≤500 characters, and not whitespace-only when present.
  - The server assigns `id` and a timezone-aware UTC `created_at`.
  - Response model: `{id, title, buyer, created_at}`.
  - List: newest first by `created_at`, then `id`; `limit` 1–100 (default 20) and `offset` ≥0, following the document list convention.
  - Detail returns 404 `tender_not_found`.
  - The route owns its transaction and maps persistence failure to 503 `persistence_unavailable`.
  - `DocumentAPIBoundary` covers `/api/tenders` exactly, as well as `/api/tenders/…`.
  - `docs/document-api.md` documents the contract.
- **Frontend.**
  - Add TanStack Query and the `src/lib/api/` client with `ApiError`.
  - Tender list with loading, empty, error, and API-disabled states. A create dialog with labelled fields, which navigates to the new workspace on success.
  - `/tenders/$tenderId` workspace with an Overview tab showing tender identity, and route-owned Documents, Review, Current state, Changes, and Analysis tabs that state they are not yet available.
  - The breadcrumb reflects the workspace.
  - Remove the development preview tender fixtures and their preview-only table model and controls.
- **Testing.** Add Vitest and Testing Library, wired into `npm test`, the Makefile, and CI. Update README and AGENTS only for the new commands.

**Exclusions.**

- Tender edit or delete, search and filtering, metadata without a backend source, authentication.
- Any G2–G5 work, documents, or processing.
- A seed command.

**Acceptance scenarios.**

| ID | Scenario | Expected |
|---|---|---|
| T1 | Local `POST /api/tenders` with a valid body and a trusted or absent Origin | 201 with the server-assigned `id` and `created_at`. A following `GET /api/tenders/{id}` returns identical values; the row is persisted. |
| T2 | Invalid body: missing, empty, whitespace-only, or over-long title; unknown field; client-supplied `id` or `created_at`; non-JSON | 422 `validation_error`; no tender row is created. |
| T3 | `GET /api/tenders` with several tenders and with none | Newest-first order, stable ties, `limit`/`offset` honored and bounds validated (422); an empty list is `[]`. |
| T4 | `GET /api/tenders/{unknown}` or a malformed UUID | 404 `tender_not_found` or 422 `validation_error` respectively. |
| T5 | Non-local Host, or non-loopback client, on `GET /api/tenders`, `POST /api/tenders`, `GET /api/tenders/{id}`, and `/api/tenders/` | 403 `local_access_required` before route work. No redirect is issued for untrusted requests, and nothing is persisted. |
| T6 | `POST /api/tenders` with an untrusted browser Origin | 403 `untrusted_origin`; the tender count is unchanged. |
| T7 | Existing nested routes (documents, state, baseline) with a bad Host or Origin | Still rejected (existing regressions keep passing). |
| T8 | `DOCUMENT_API_ENABLED=false` | Tender routes are absent (404 `http_error`); health still works. |
| T9 | Persistence failure during create or list | 503 `persistence_unavailable` with the sanitized envelope; no partial row. |
| T10 | Real PostgreSQL | Create, list ordering and pagination, and detail round-trip against the migrated schema. |
| F1 | List query loading, empty, success, and failure | A skeleton, then an empty state with a create action, then rows. A failure shows the error code-based message with a retry. API disabled (404 `http_error`) is shown as a distinct "API not enabled" state, not as empty. |
| F2 | Create submission | Exactly one POST per submission, even if the user submits twice quickly. Controls are disabled while pending. No optimistic row. Field-level validation messages are programmatically associated. A server error is shown in the dialog without closing it. |
| F3 | Successful create | The tender list query is invalidated and the app navigates to `/tenders/{id}`. The mutation never retries automatically. |
| F4 | Direct navigation to or refresh of `/tenders/{id}` | The tender is fetched from the API. Unknown IDs show a not-found state. Tab selection is URL-owned and keyboard operable. Placeholder tabs show no data and no working actions. |
| F5 | Runtime data | No fictional tender fixtures remain in the runtime application. |
| F6 | Accessibility | Labelled fields, dialog focus trap and return, visible focus, accessible tab names, status not conveyed by color alone. |

**Validation.**

- Focused pytest suites, plus `make db-test` for T10. Frontend: Vitest for F1–F6 behavior; `npm run lint`, `format:check`, `typecheck`, and `build`; then `make check`.
- Browser check against the local API: create a tender, refresh, open the workspace directly, see the error and unknown-ID states, use the keyboard in the dialog and tabs, at desktop and 375px widths.

**Roadmap.** Add the plan link and refined Phase 8 items. 8.1 completes no Phase 8 item by itself. The Phase 3 shell browser item may be checked only if the observed browser behavior meets its original criteria.

**Commit.** `feat(tender): expose API-backed tender management` (with a body).

### 8.2 — Document registration and processing (medium)

**Scope.**

- Upload originals and amendments, with kind, optional order, and optional published date. Show the difference between 201 (created) and 200 (reused). Map 409/413/415/422 to specific messages.
- Confirm amendment order.
- Explicit parse and extraction actions, with run histories and outcomes (`success`, `no_text`, `partial`, `failed`, plus failure codes). Show an extraction-disabled state.
- Show candidates from the artifact as unverified.
- G3 PDF access.
- Processing actions within a workflow are serialized.

**Exclusions.** Automatic processing on upload, PDF rendering, batch processing, live LLM calls in CI.

**Validation.** G3 integrity and boundary tests. Browser: upload a synthetic PDF, refresh, and see the history persist; open the PDF natively.

**Commit.** `feat(documents): add document registration and processing`.

**Status: accepted.** Delivered as specified, with these recorded decisions:

- G3 reads the blob once into memory (at most the 25 MiB PDF bound plus one byte) and serves exactly the bytes whose SHA-256 matched `content_sha256`, so the served bytes cannot diverge from the verified bytes. Source documents store no size column, so size is bounded by the configured PDF limit, and exact length follows from the digest. No migration.
- Errors: `404 document_not_found`, `409 source_unavailable` (missing blob), `409 source_integrity_failed` (digest or size), sanitized `500 storage_failure`. Responses use bare `Content-Disposition: inline` (no user-supplied filename in headers), `nosniff`, and `no-store`, with no Range, ETag, or caching. GET `/api/documents/*/content` shares the capacity gate; HEAD is unsupported (405).
- The browser opens the endpoint in a new tab through the Vite proxy; `documentContentUrl(id, page)` reserves `#page=N` for later evidence navigation. A failure is shown as the API's JSON error in that tab; the UI never claims the PDF opened.
- One workspace-wide lock serializes upload, parse, extraction, amendment-order confirmation, and artifact loads across documents. Selection is URL-owned (`?document=`). Parse history (ascending from the API) is displayed newest first. Extraction-disabled is learned only from `503 extraction_disabled`. An interrupted request reports an unknown outcome and refetches authoritative history before the action is re-enabled.
- Validation: real-browser checks used the actual API and PostgreSQL. A live provider call was not made. The extraction-success presentation was exercised with the existing `FakeExtractionProvider` through the real service, and the provider-not-configured path was exercised live.

### 8.3 — Verification outcomes and evidence inspector (high)

**Scope.**

- G2 and G4.
- A per-candidate verify action, serialized.
- Separate display of resolution, source match, semantic status (with rule and diagnostic), and policy status (with reason).
- An evidence inspector `Sheet` with a URL-owned target, showing observed source text separately from the model-suggested clue, and opening the PDF at a page when the page is known.
- A namespaced presentation-state mapping module. Duplicate backend enum names (`SemanticStatus`, `ApplicationStatus`, `CoverageStatus`) are kept distinct by origin.

**Scenarios.**

- V1: ambiguous or not-matched evidence is never shown as supported.
- V2: an unverified candidate is never labelled verified.
- V3: missing location data is shown as unknown, with no invented page, offset, or highlight.
- V4: executions reappear after a refresh (via G4).
- V5: evidence lookup is tender-scoped; IDs from another tender return nothing.

**Commit.** `feat(review): add verification outcomes and evidence inspector`.

**Roadmap.** "Implement evidence inspector".

**Status: accepted.** Delivered with these recorded decisions:

- Verified at implementation: evidence spans are written only by baseline and amendment application, and span IDs first appear in state, change, issue, and analysis contracts. G2 therefore ships as a backend contract with tests and docs; its first frontend consumer is 8.5. The 8.3 inspector target is a verification execution (`?execution=`, optional `?location=` index into its verified locations, `?inspect=true` for the open Sheet), not a span ID.
- G2: 1–100 repeated `ids` UUIDs (422 otherwise, including malformed tender IDs), duplicates collapsed at first position, `{evidence, missing_ids}` in request order. Tender scope is enforced in SQL; nonexistent and other-tender IDs are indistinguishable in `missing_ids`, and the response never contains foreign quotes or document IDs. Read-only, not capacity-gated; stored spans carry no geometry.
- G4: optional `extraction_run_id`, `limit` 1–100 (default 20), `offset` ≥0. Execution rows store no creation timestamp, so history is ordered by execution ID ascending and is documented and labelled as not chronological; nothing is labelled latest. A corrupt stored row fails the whole list with the sanitized 500. No migration.
- Observed source text: no contract stores or returns it, and browser-side slicing of parse artifacts was rejected as reconstruction (human decision). The inspector shows the model clue labelled "Model-suggested clue (not observed source text)" only when the execution's extraction run and artifact digest match the selected run; for `unique` it states that the clue text was found exactly (`exact-v1`) once at the verified page and code-point offsets; ambiguous matches list every location; missing locations show "Location unknown" with a page-less PDF link.
- Review tab: URL-owned `document`, `run`, `parse` selection with no defaults. History comes from G4 (paged with `useInfiniteQuery`, "More executions may exist" while the last page is full) without loading the artifact or choosing a parse run. Evidence resolution, source match, semantic assessment, and acceptance policy are separate labelled fields from a namespaced presentation module; recorded review decisions are read-only. Verify and artifact loads share the 8.2 workspace lock; mutations never retry; capacity exhaustion offers a manual retry; interrupted requests report an unknown outcome and refetch history.
- Validation: real-browser checks used headless Google Chrome against the real Vite app, API, and PostgreSQL, with a synthetic two-page PDF and extraction runs recorded by the real extraction service using `FakeExtractionProvider` (no live provider call). Capacity exhaustion in the browser was exercised by route interception. A mutation check confirmed the integration tests fail when either tender filter is removed.
- Recorded for 8.8: the shared API client returns `undefined` data for a 2xx response whose body cannot be parsed (observed only when navigation interrupts an in-flight read; the cause is inferred, not established); the 100-item limit on the document, parse-run, and extraction-run lists remains; `tenders.test.tsx` intermittently fails under concurrent CPU load because jsdom lacks `ResizeObserver` (passes in isolation).

### 8.4 — Original review, conflicts, and baseline (high)

**Scope.**

- Decision form (accept, reject, or defer, with required rationale and a timezone-aware timestamp). Accept is available only when the server's verification state permits it; the server's 409 remains authoritative.
- Decision history, conflict decisions, and the unresolved issue list.
- Baseline establishment, including the conflict path and a retry with `conflict_ids`, plus the one-shot consequence statement.

**Scenarios.**

- B1: accept creates no tender state.
- B2: a baseline conflict is resolved and then the baseline is initialized via the retry.
- B3: a double submission produces one state; the second response (409) shows the existing baseline without looping.
- B4: a later baseline attempt returns 409 with no state change.
- B5: amendment candidates offer no original-review accept.

**Commit.** `feat(review): add original review and baseline establishment`.

**Roadmap.** "Display verification outcomes, unresolved changes, and document coverage limitations", once coverage `unknown` is displayed.

**Status: accepted.** Delivered frontend-only over the existing contracts (no backend, API, or migration change), with these recorded decisions:

- Decision history exposes neither `decision_order` nor an effective flag, and `decided_at` is client-supplied. The UI therefore never labels a decision current, latest, or effective; history is captioned as retrieval order, not chronology. Baseline selection offers every recorded `accept` by exact decision ID, and the server's effective-acceptance check decides. A later reject or defer makes the baseline fail closed with `409 baseline_unavailable`.
- The decision form (accept, reject, defer, with a required trimmed rationale and an ISO UTC `decided_at` set at submit time) appears only when the execution's own `inputs.document_kind` is `original`. Amendment executions show history read-only and point to amendment reconciliation (B5). Accept is enabled only when the server's accept preconditions are visible on the execution. The server's 409 remains authoritative. No decision is preselected.
- Baseline selection is limited to the selected original document and extraction run. Executions must match the document ID and digest and the run ID and artifact digest. Each acceptance carries `verification.inputs` verbatim, at most one decision is selected per candidate path, and at least one selection is required, which guards against an irreversible empty baseline. Selections are local state and are lost on reload. Re-submitting the identical request returns the same conflicts without changing state.
- `POST /baseline` returns 201 for both `conflict` and `initialized`, so the UI branches on the body `status`. A missing status or a network error is reported as an unknown outcome and refetches `/state`. A 409 refetches `/state` and decisions: an existing state is shown as already established (B3/B4, no loop), and otherwise the generic server message is shown with the possible causes, without claiming which one applies. A conflict response keeps the exact request. The retry resends it with the returned identities; selection changes, request errors, and document or run changes discard the stored conflict request. The baseline confirmation dialog states the one-shot consequence and lists the exact decisions. Every close path returns focus to its opener, or to the Baseline heading when the opener is gone.
- Conflict review: no winner or action is preselected. Each accept choice is labelled with the candidate path and verification ID, plus the candidate name and the unverified extracted value when the loaded artifact matches the run and digest. A failed conflict decision locks the form to its stored payload, so a manual retry resends it unchanged, including `decided_at`, until the reviewer explicitly discards it. The panel states that the retry establishes a baseline only if every listed conflict has an accepted input, and marks rejects or defers recorded in this session. Resolved conflict status is never presented as accepted.
- Unresolved issues (`/issues`) and per-document coverage (`unknown`, `explicit_processing_selection_required`) are shown verbatim. Only a minimal baseline status (version, counts, and state ID from `/state`) is shown; the Current state view remains 8.5.
- Validation: Vitest covers the R, B, C, and I acceptance scenarios and the repair regressions (G, H, K, F). Guard-removal checks run by the implementer and independently by the supervisor in a scratch copy confirmed that the tests fail when the execution-pairing, run and digest filters, amendment guard, `retry: false`, and stored-payload lock are removed. Real-browser checks used headless Google Chrome against the real Vite app, API, and PostgreSQL. Synthetic tenders were processed by the real extraction service with `FakeExtractionProvider` (no live provider call). The browser covered the accept, reject, and defer journey, history after reload, the amendment execution without controls, the conflict path, the stale-acceptance 409, a real two-tab duplicate (201 then 409, one v1), and focus restoration. On the conflict path, a deferral was refused on retry, and an accept selected by its labelled value persisted that value in v1. Interrupted decision and baseline requests were exercised by route interception. `tenders.test.tsx` again failed once under load (`ResizeObserver`, the known 8.8 item) and passed on rerun.
- Recorded for 8.8 (not built): a server-computed effective-decision flag on the decision history would let the UI explain a stale selection before submission.

### 8.5 — Current state and revision history (medium)

**Scope.**

- Current requirements table with verbatim values and evidence links.
- Revision timeline (version, `as_of_order`, source).
- Read-only historical snapshot view, labelled as not current.

**Exclusions.** Client-side diffing, state editing.

**Commit.** `feat(state): display current tender state and revision history`.

**Roadmap.** "Display current tender state", "Implement amendment timeline".

**Status: accepted.** Delivered frontend-only over the existing `GET /state`, `GET /history`, G2 evidence, and document contracts (no backend, API, or migration change), with these recorded decisions:

- Verified at implementation: `/history` returns every full server snapshot from v1 to current, without paging, and fails closed with `503 history_invalid`. There is no per-snapshot endpoint, so a historical view selects the snapshot with that exact `id` from `/history`; nothing is reconstructed. The current view renders only `/state`. A history entry is marked "Current" only when its `id` equals the `/state` ID, never by position or version; a `/state` ID absent from history is reported, not guessed. Both views reuse `reviewKeys.state` and `reviewKeys.history`, which the 8.4 baseline mutation already invalidates. One strict snapshot guard (`isState`) serves the Review and Current state tabs, so an unparseable or incomplete 2xx is an error, never "no baseline" or an empty state.
- The snapshot is shown in its two domain collections: **Procurement information** (`accepted_facts`) and **Requirements**. Values, kinds, and IDs are rendered verbatim, and decimal and date strings are never parsed. The contract exposes no currency, unit, category, completeness, or per-revision source document, so none is shown. Requirement category metadata is persisted but not exposed. The view states that coverage and completeness are unknown.
- The **plan deviation** is the timeline's "source": `TenderState` carries no source document, so the timeline shows version, `as_of_order`, applied change count, and state ID. Source lineage is shown per value through its persisted evidence spans (document filename and kind from `GET /api/documents/{id}`).
- URL-owned `?revision=<state id>` and `?item=<fact or requirement id>` are kept as raw strings. A malformed or unknown revision shows "Revision not found" with a return link and no snapshot data. Historical views carry a text banner ("Historical revision vN — not the current state"), a "Viewing" marker with `aria-current`, the full timeline, and "Return to current state". All views are read-only, with no restore, edit, or comparison.
- G2's first consumer is the persisted-evidence inspector, a separate `Sheet` that leaves the 8.3 execution inspector unchanged. It resolves `item` only inside the displayed snapshot; an item from another revision shows "not in the displayed revision" with no request and no fallback. It requests that item's `evidence_ids` verbatim, in chunks of up to 100, keyed by tender and the exact ordered IDs, without placeholder data. It ignores spans that were not requested or belong to another tender, and lists `missing_ids` explicitly. Each span shows the stored quote verbatim (labelled as stored, not as a verification outcome or model clue), the evidence and source document IDs, its location with "unknown" for null fields, and `documentContentUrl(id, page)`. Every close path returns focus to the row's trigger, or to the view heading when the item is absent.
- Validation: Vitest covers CS1–CS10 plus repair regressions. Guard-removal checks confirmed that the tests fail without ID-based current marking, exact-ID revision lookup, displayed-snapshot item resolution, evidence-key and requested-ID filtering, deep-link focus restoration, or the historical-view timeline. Real-browser checks used headless Google Chrome against the real Vite app, API, and PostgreSQL. A synthetic tender was driven to v3 through the real upload, parse, extraction (`FakeExtractionProvider`, no live provider call), verification, baseline, resolve, and apply services, with additional no-baseline and v1-only tenders. Observed in the browser: no-baseline and v1-only states; current v3; history navigation v1→v2→current; invalid revisions; deep links and reload with the inspector open; lineage changing from the original to the amendment PDF for an updated requirement while an unaffected requirement kept its original span; the source PDF opening in a new tab at `#page=N` (HTTP 200; the viewer's page positioning was not inspected); keyboard open and close with focus return; and 375px and desktop layouts. Missing evidence IDs, chunking, foreign spans, and late responses are covered by Vitest only. `tenders.test.tsx` again failed once under load (`ResizeObserver`; inferred trigger: the sidebar Radix Tooltip opening on hover), which is the known 8.8 item.

### 8.6 — Amendment reconciliation (high)

**Prerequisite.** The supersession decision gate above is closed.

**Scope.**

- G5 and the blocker read contract.
- Reconcile panel: select a target from `candidate_target_ids`, enter a rationale, preview via resolve, then apply with a confirmation naming the prior state version.
- Handle stale, blocked, ambiguous, and conflict outcomes.
- Explicit supersession confirmation.
- A client-generated decision ID, reused when the same form is resubmitted.

**Scenarios.**

- A1: a stale prior state leaves state unchanged.
- A2: a blocking defer requires explicit supersession; a mismatched set changes nothing.
- A3: resubmitting the same decision returns `already_applied`, not a new version.
- A4: unaffected requirements are preserved.
- A5: resolve never changes state.
- A6: the fingerprints used for apply equal the server's values and are never computed in the browser.

**Commit.** `feat(reconciliation): add amendment reconciliation workflow`.

**Roadmap.** "Implement human review and conflict resolution workflows".

**Status: accepted after a human-authorized fifth repair round.** The first commit (`feat(reconciliation): implement amendment application workflow`) recorded 8.6 as accepted prematurely. A supervisor check after that commit found blocking defect S1, and all four autonomous repair rounds had been used. The user authorized one further round, limited to S1, G-a, and G-b; it was accepted with these results:

- **S1 (blocking).** After an apply whose response was lost while the server had committed, the panel showed "outcome unknown" next to "Preview discarded … Preview again". Preview stayed enabled: it cleared the unknown message, created a new decision ID, and Confirm then replaced the stored resend body. For an add, the requirement ID derives from the decision ID, so the new decision would add a duplicate requirement, which existing backend policy permits.

  The fix keeps an unresolved application outcome from enabling a new application identity:
  - The submitted body is written to `sessionStorage`, keyed by tender and execution, before the POST, so it survives tab navigation, remounts, and reloads.
  - While it is pending:
    - Preview, target discovery, and the form inputs are disabled.
    - The preview, the Apply control, and the discard notices are hidden.
    - The only action offered is the explicit byte-identical resend.
  - Only a parsed apply result or a definitive 4xx envelope clears it. A changed state version is never treated as resolution.
  - After `applied` or `already_applied`, the panel keeps Preview disabled.
  - Ordinary stale-preview discard is unchanged when nothing is pending.
- **G-a.** A test now proves that `applied` re-requests `/state` and `/history` and that the refreshed state appears.
- **G-b.** The non-local-host 403 test now also covers `amendment-blockers`.

Delivered with these recorded decisions:

- **Backend contracts (additive; no migration, no apply/blocker/replay policy change).**
  - **E1 — `GET /api/tenders/{tender_id}/verification-executions/{execution_id}/amendment-proposal`.** Returns:
    - `verification_execution_id`, `tender_id`, `source_document_id`, `source_sha256`;
    - the exact `verification_inputs`;
    - the stored `proposal`;
    - `proposal_sha256` from the existing `proposal_fingerprint`.

    Resolve's run → artifact → proposal loading is extracted into one shared `load_amendment_proposal`, with resolve's check order, error codes, and evidence identity preserved. Errors:
    - 404 `tender_not_found` or `verification_not_found` (including another tender's execution);
    - 409 `amendment_proposal_required` for a non-amendment-proposal execution;
    - 409 `amendment_proposal_unavailable` for loader failures;
    - sanitized 500 for persisted integrity failures (a tampered stored digest is caught by the integrity-checked repository read);
    - 503 `persistence_unavailable`.
  - **E2 — `GET …/verification-executions/{execution_id}/amendment-blockers`.** Calls `effective_amendment_blockers` once with the execution's exact inputs and hydrates the IDs with the existing decision read. The response is one of:
    - `clear` with `[]`;
    - `blocked` with sorted IDs and decisions in the same order;
    - `ambiguous` with `reason_code: review_history_ambiguous` and `null` lists.

    Only the blocker call maps `RepositoryIntegrityError` to `ambiguous`; corrupt rows stay a sanitized 500. The response is informational: apply recomputes blockers under its lock.
  - **E3 — `POST /amendments/resolve` gains `preconditions`.** It is non-null only for `resolved`. `build_application_preconditions` in `application.py` reuses `_value_sha` and `revision_map`, and sets both `revision_id` and `current_value_sha256` for updates and removals; additions get a `null` target. Preconditions are bound to the exact decision and prior state.
  - All three endpoints are read-only, inside the trusted-local boundary, and outside the capacity gate.
- **Frontend.** The Review tab replaces the amendment-execution pointer with an Amendment reconciliation panel (`features/reconciliation/`):
  - **Inputs, all fetched from the server:** the proposal (labelled an unverified extracted candidate), effective blockers, the prior `/state`, and every tender document (paged until a short page) for `source_document_ids`.
  - **Target discovery:** a non-persisting resolve without a target. The UI offers only server `candidate_target_ids`, labelled from the `/state` snapshot by ID; additions require an approved name.
  - **Preview:** resolve with the final decision. The client-generated decision ID and `reviewed_at` are fixed at preview. The preview shows the status and reason verbatim, plus the proposed operation labelled as not applied.
  - **Apply:** a confirmation names the previewed prior version and state ID. The request sends the previewed decision and server preconditions verbatim, with `expected` set to the previewed prior state. A synchronous lock allows one POST per submission, and there is no retry.
  - **Supersession:** an unchecked checkbox bound to the exact confirmed blocker IDs. A different server blocker set unchecks it and requires renewed review.
  - **Preview invalidation:** a preview is discarded when the form, state ID, blocker status, or blocker IDs change.
  - **Outcomes,** judged from the body, never from HTTP status alone:
    - `applied` refreshes state, history, conflicts, issues, blockers, and decisions, and links to Current state;
    - `already_applied` shows no resulting snapshot and refetches state and history;
    - a 409 batch result shows status and reason and states the amendment was not applied, then refetches what is affected (blockers for `review_*`, state and history for `stale_state`, conflicts and issues for `conflict_ids`);
    - a 4xx error envelope is a definitive rejection;
    - a network error, invalid 2xx, or 5xx is an unknown outcome: state and history are refetched, and only an explicit "Resend the identical request" sends the byte-identical body. The pending body is kept per browser tab in `sessionStorage` and blocks every path to a new decision until an authoritative answer arrives (repair round 5).
  - **Amendment conflicts** reuse the existing conflict-decision endpoint, with no preselection.
  - **API client:** `ApiError` now carries the parsed non-OK body so 409 batch results can be read; success-path behavior is unchanged.
- **Scope decisions:**
  - D-A: the UI applies one proposal per request. Amendment-N proposals become unapplicable (`amendment_order_not_next`) once N+1 is applied, under existing policy.
  - D-B: no amendment reject/defer recording UI (invariant 5); blockers in validation were created through the existing `/decisions` API.
  - D-C: metadata-approval UI is out of scope; `metadata_decision_required` is shown as a not-applied outcome.
  - D-D: targets are limited to server candidates.
- **Validation:**
  - **Automated:** pytest covers P1–P8 and K1–K9, including a real two-thread concurrent identical apply (one new version) and stale blocker supersession. Vitest covers R1–R13 plus the repair regressions. Guard-removal checks confirmed the tests fail without each of these guards:
    - the blocker input scope, generated `revision_id`, and the `amendment_proposal_required` guard (backend);
    - the supersession gate, verbatim preconditions, the apply ref lock, the stale-response guard, and invalid-2xx handling (frontend).
  - `make check` and `make db-test` passed after the last change.
  - **Browser:** headless Google Chrome, driven through the DevTools protocol with real mouse and keyboard input, against the real Vite app, API, and PostgreSQL. Synthetic tenders were processed by the real extraction service with `FakeExtractionProvider` (no live provider call). Observed in the browser:
    - an API-seeded defer blocker, explicit supersession, preview, and application of v2 (update), v3 (add), and v4 (amendment 2);
    - current state and history v1–v4;
    - evidence lineage: the changed requirement cites the amendment span, while unchanged requirements keep their original span;
    - a competing defer between preview and apply, giving `review_decision_blocks_acceptance` with no state change and a renewed review;
    - a competing apply, giving `stale_state`;
    - an interrupted response (the server committed, but the browser connection was failed through DevTools interception), shown as an unknown outcome; the explicit identical resend returned `already_applied` with no duplicate version;
    - a re-preview of an applied proposal, giving `conflict/previous_value_mismatch` with no Apply control;
    - reload recovery, keyboard and focus behavior, and a 375px layout.

    Amendment conflict decisions and the discard-on-refetch path were not exercised in the browser (the app disables focus refetch); Vitest covers them.
  - **Repair round 5 validation:**
    - **Vitest:** an S1 regression covers an add proposal, an interrupted apply, a state change, refetch, remount, and identical resend to `already_applied`. It asserts one decision ID and byte-identical bodies across all apply requests, with no resolve after the apply. Without the wording assertion, it fails at the first commit on the "Preview again" and disabled-Preview assertions. Guard removal confirmed failures for the pending gate, the storage restore, and the round-4 discard.
    - **`make db-test`:** passed.
    - **`make check`:** passed after the last change. Two earlier attempts failed only on V18 (`verification.test.tsx`, untouched), which exceeded its 5 s timeout while heavy external processes loaded the machine; the unchanged first commit failed the same way under the same load.
    - **Browser:** the real app, API, and PostgreSQL. An add proposal's response was failed through DevTools after the server committed (200). The unknown state persisted through refetch, tab navigation, and a full reload, with no "Preview again" and Preview and the form disabled. The single identical resend returned `already_applied`, and both bodies were byte-identical with one decision ID. Persisted rows show two states, one amendment operation, and "Site visit" once. With nothing pending, an out-of-band apply still produced `stale_state`, a discarded preview, and a working re-preview.
    - **Independent re-review:** no findings. The reviewer's read-only sandbox could not run Vitest.
- **Recorded for 8.8:**
  - an amendment reject/defer recording UI (D-B). **Approved for 8.8** (see the integrity follow-up below);
  - ~~a per-execution "already applied" indicator~~: resolved by the application integrity follow-up below;
  - V18 in `verification.test.tsx` is load-sensitive at its 5 s timeout;
  - metadata approval in reconciliation (D-C, deferred);
  - target choice beyond server candidates.

### 8.6 follow-up — Amendment application integrity (high)

**Status: accepted.** This is a separately authorized follow-up after 8.6. It has one implementation pass and at most one repair round, and does not reset the 8.6 repair accounting.

**Issue.** The final 8.6 report left a duplicate-application gap:
- operation and requirement IDs derive from the decision ID (`uuid5(decision.id, proposal_sha256)`), so every new decision minted a new operation;
- apply deduplicated only by an exact decision snapshot or an operation ID.

A new decision for an applied add proposal, sent with `expected` equal to the current state, therefore appended a second requirement. An update with `previous_value: null` re-applied the same way. The new decision could come from:
- a reload, a later visit, or another tab;
- cleared storage;
- a second execution with identical inputs.

The regression test failed at the baseline: the second request returned `applied` (HTTP 200, state version 3).

**Approved logical operation identity (user decision).**
- **Fields:** tender; amendment `source_document_id` and `source_sha256`; `extraction_run_id` and `extraction_artifact_sha256`; the `proposals` candidate index.
- **Sufficiency:** these fields are already persisted in every `amendment_acceptances.decision_snapshot`, so no migration is needed. They suffice because an extraction artifact is immutable and digest-checked.
- **Excluded:** the decision ID, verification execution, evidence index, parse run, snapshot, values, and text. Equivalent or re-verified executions of the same proposal therefore map to the same identity.
- **Not deduplicated:** a distinct proposal index in the same run, or another amendment, stays a distinct operation even when its text is identical.
- **Re-extraction:** a proposal from a different extraction run of an amendment that already has applications is **ambiguous** and fails closed (the user chose "ambiguous: block run B"). No content matching is used. Proposals of the run already used stay applicable.
- **Unchanged:** operation and requirement ID derivation.

**Server-side protection.**
- **Lookup:** `AmendmentRepository.proposal_applications` classifies the identity from the acceptance snapshots joined to change records. Undecodable or inconsistent snapshots, and acceptances without a change record, raise persisted-data integrity errors.
- **Guard:** `apply_amendment` runs the lookup inside the tender `FOR UPDATE` transaction, after the existing exact-replay and stale branches and before resolve, the conflict gate, and any write.
- **Outcomes:** HTTP 409 `conflict` with no `operation_ids`, reason `proposal_already_applied` or `application_identity_ambiguous`.
- **Effects:**
  - blocked requests write nothing;
  - exact replay still returns `already_applied`;
  - existing rows are never rewritten;
  - historical duplicates are reported, not hidden.

**Status contract.** `GET …/verification-executions/{id}/amendment-application` returns one of:
- `not_applied`;
- `applied`, with every persisted application: decision, applying execution, operation, change, requirement, resulting state, and superseded blocker IDs;
- `ambiguous`.

It is read-only and informational, with the E1/E2 error mapping and boundary; apply enforces the identity independently. See `docs/document-api.md`.

**Frontend.** The reconciliation panel reads the status through TanStack Query.
- **Applied:**
  - the panel shows "Already applied in state version N" with the applying decision;
  - Preview, discovery, the form, supersession, and Apply are unavailable;
  - blockers superseded by the applied decision are labelled as superseded, and other recorded decisions stay visible.
- **Unavailable status:** loading, error, invalid, or `ambiguous` keeps Preview unavailable and is never treated as not applied.
- **S1 recovery:**
  - The exact retained body, the explicit identical resend, and no automatic retry are kept.
  - A pending body clears when the status reports this decision ID as applied. It does not clear for `not_applied`, or for an application by another decision.
  - A 4xx error envelope received for an explicit *resend* no longer clears the pending body, because it does not prove that the original request failed. A first submission's 4xx envelope is still definitive.

**Validation.**
- **PostgreSQL integration** (new cases in `test_reconciliation_api_integration.py`):
  - first apply;
  - exact replay, including after a later snapshot;
  - a new decision on the same execution, on an identical-inputs execution, and on a parse-run variant: blocked with an unchanged row inventory;
  - two real threads with different decisions: exactly one version;
  - a re-decided update with a null previous value: blocked;
  - two proposal indexes in one run: both apply;
  - identical text from distinct amendment sources: both apply;
  - same-tender amendment Y stays `not_applied`, and a cross-tender read is 404;
  - run B: ambiguous with no writes;
  - a corrupt snapshot: sanitized 500;
  - status read-only, capacity, disabled-API, and Host boundaries.
- **Vitest:** U1–U8 plus the different-decision pending case.
- **Guard removal** (supervisor, scratch copies). The tests failed with each of these removed or weakened:
  - the apply guard;
  - candidate-index matching;
  - run matching;
  - the evidence and parse-run exclusion;
  - source scoping;
  - the frontend status gate;
  - the resend-4xx rule;
  - the decision-specific pending clear.
- **`make check` and `make db-test`:** passed after the last change.
- **Browser:** headless Chrome over DevTools with real mouse and keyboard input, against the real Vite app, API, and PostgreSQL, using synthetic data from `FakeExtractionProvider` (no LLM call).
  - An add proposal was applied, and "Already applied in state version 2" persisted after a reload, in a fresh tab, and on an identical-inputs execution. Preview and inputs were disabled.
  - The run-B execution showed ambiguous.
  - A different proposal applied (v3).
  - An apply response was dropped by DevTools after the server committed. The page showed the unknown outcome and kept the exact body. After a reload, the status identified the same decision as applied and cleared the pending body, and the history ended at v4.
  - Persisted rows show 4 states, 3 changes, 3 operations, 3 acceptances, and 0 conflicts per validated tender.
- **Live concurrency:** two concurrent different decisions sent to the running API resulted in one `applied` and one `stale_state`. A later fresh decision got 409 `proposal_already_applied`, the history stayed `[1, 2]`, and "Site visit" appears once.

**Repair accounting** (separate from the 8.6 budget). Implementation pass, then repair round 1 of 1:
- **Trigger:** the `make db-test` validation and supervisor gate.
- **Scope:** test-only.
- **Changes:**
  - two authorization tests no longer reach their target via a cross-run setup, which the approved policy now blocks as ambiguous. Their assertions are unchanged;
  - a Vitest case was added for a pending decision that differs from the applied one.
- **Result:** revalidated.

**Independent review.** One finding: the identity comparison omits the redundant `source_sha256`. The supervisor and reviewer confirmed it is unreachable without corrupt rows, because composite foreign keys bind the run and the execution to the source digest; with a corrupt row it fails closed. Final severity: non-blocking, deferred hardening.

**Decisions recorded.**
- **D-B — approved for 8.8.**
  - Amendment reject and defer may be recorded through the existing `POST …/verification-executions/{id}/decisions`, reusing the original-review components.
  - Standalone amendment acceptance remains prohibited; amendment acceptance continues only through reconciliation.
  - Blocker information is refreshed after a recorded decision.
- **D-C — deferred.** Metadata approval in reconciliation remains out of scope. API-created metadata-bearing requirements still show `metadata_decision_required` as a not-applied outcome.
- **Amendment conflict experience (8.8).** Verify which conflict paths users can reach through the normal UI, separately from API-seeded or simulated cases.

**Remaining limitations.**
- Applying run-B proposals after run A has applications needs a future explicit policy.
- Pre-existing duplicate applications are reported, not repaired.
- The acceptance snapshot's digest is not foreign-key-bound (deferred hardening).
- U2 alone would not detect a removed status gate; U1 does.

### 8.7 — Changes and analysis (medium)

**Scope.**

- Changes tab from `applied_revision_events`, with prior and new values looked up by requirement ID in the corresponding server snapshots.
- Analysis with snapshot range selection, findings with independent dimensions, a summary, and derived actions linked to findings and issues.
- A historical-scope banner, current observations labelled as current, and opt-in proposal selection shown as unknown status.

**Exclusions.** Persisted analysis, task tracking, vendor impact.

**Commit.** `feat(analysis): add change intelligence and analysis`.

**Roadmap.** "Display evidence-backed change summaries and action items".

**Status: accepted.** Delivered frontend-only over the existing `POST /analysis`, `GET /state`, `GET /history`, G2 evidence, and document/extraction-run listing contracts (no backend, API, persistence, or migration change), with these recorded decisions:

- Verified at implementation: analysis is read-only, deterministic, not persisted, and not capacity-gated, so both tabs consume it as one TanStack query (not a mutation) keyed by tender, `from`, `to`, sorted proposal run IDs, and the current `/state` ID, without placeholder data; queries keep the shared one-retry policy. A strict guard turns an unparseable or malformed 2xx, or one whose echoed tender, baseline, or target differs from the request, into `invalid_response`. Amendment application invalidates the analysis prefix, and a new current state changes the key, so a pair is never left labelled with a stale `finding_scope`.
- The pair is URL-owned (`?from=&to=` raw state IDs, plus `?proposals=` on Analysis and `?inspect=` on both) and is never defaulted, swapped, or substituted. No baseline, a single snapshot, an incomplete or equal pair, and an ID outside this tender's `/history` are explicit states with no analysis request. A reversed pair is sent unchanged and the backend's `422 invalid_snapshot_range` is shown as an unsupported direction. Non-adjacent pairs are supported. Changes and Analysis link to each other with the same pair.
- **Plan refinement:** `applied_revision_events` omits removals (a removal has no successor revision), and findings omit metadata-only and no-op updates. Changes therefore lists the events plus removal findings (`finding_id` equals the change ID), grouped by transition and ordered by the server version. It is labelled as applied changes recorded between the two revisions, not a net difference or a complete amendment log; the API exposes no net diff, and none is computed. Earlier and later values come from each change's own `from_state_id` and `to_state_id` snapshots, verbatim with their value kind, or "Unavailable". Add and remove findings carry `comparison_reason: "identical"` and are shown as "Not applicable (requirement added/removed)". Metadata-only and identical events are shown as having no canonical finding.
- Analysis labels itself as derived, computed on request, not saved, and not authoritative state. It renders the generated summary and per-finding descriptions as generated text, server counts, coverage status and reasons (non-complete coverage "does not establish complete coverage"), findings with their independent dimensions verbatim, supersession links, historical scope, current observations (unresolved issues and document coverage) labelled as not range-scoped, and historical coverage. Derived actions show only their text, scope, and links to referenced findings (by requirement and operation) and issues; the contract has no priority, owner, date, or status, and none is invented. Opt-in proposal selection lists successful amendment extraction runs; selected proposals are labelled unverified and not applied, with unknown application and review status, and their quotes as unverified extraction clues.
- The 8.5 persisted-evidence list was extracted into a shared `PersistedEvidence` component used by Current State and by the comparison inspector. The inspector resolves `inspect` only inside the displayed result and groups recorded change evidence with earlier-value and later-value evidence from the change's own snapshots; non-applicable sides are explained, and missing IDs are listed.
- Committed automated coverage: `make check` passed (198 Vitest, 502 pytest with 126 integration-marked skips, lint, format, typecheck, build). Vitest covers T1–T19 from the acceptance specification against mocked API responses hand-written to the backend contract. That includes an unresolved current issue rendered apart from the findings table, issue evidence requested and shown only for that issue's evidence ID, issue-linked and finding-linked actions reaching their rendered targets (plus a "(not in this result)" negative control), and a `material` finding (`mandatory_requirement_value_changed`) with mixed server counts. Guard-removal checks in a scratch copy confirmed that tests fail without event-local value lookup, the echoed-pair check, removal rows, the pair in the query key, apply-time analysis invalidation, the add/remove classification, issue rendering, the issue link and anchor identity, the issue evidence association, the server-provided materiality, or the correct materiality count. `make db-test` was not rerun because no backend, persistence, or migration code changed (frontend and documentation only).
- Real-browser observations: headless Google Chrome with real mouse and keyboard input against the real Vite app, API, and PostgreSQL, on synthetic tenders driven through the real upload, parse, extraction (`FakeExtractionProvider`, no provider call), verification, baseline, resolve, and apply services (update v1→v2, removal v2→v3, addition v3→v4). Observed (45 checks): no-baseline and single-snapshot states; no request without a pair; keyboard revision selection and Compare; the exact pair in the URL and request body; grouped add, update, and removal rows with verbatim values; evidence groups with stored quotes and a source PDF served as `application/pdf`; Escape and Enter with focus return (focus was placed by script, not by Tab, and `:focus-visible` matched); switching to v1→v2 (historical banner, old rows absent); cross-tab links; derived summary, unknown coverage, and actions (action links checked by text and `href`, not clicked); proposal opt-in; deep link and reload with the inspector open; equal, unknown, other-tender, and reversed pairs; no page-level overflow at 375px on Changes and Analysis, with the 375px Analysis screenshot inspected; and a real UI amendment apply, after which a freshly requested v1→v3 analysis is labelled historical. Invalidation of an already-cached result after apply is covered by Vitest (R5) only.
- Not browser-verified (mocked Vitest responses only): metadata-only and identical events, `material` findings, current issues and issue-linked actions, late responses, and invalid 2xx bodies. Before round 3, a temporary scratch probe rendered a response built with the backend's own models (`ReviewIssue`, `derive_actions`, `build_analysis_summary`) through the committed frontend; the probe was not committed and is superseded by the regression tests above. The Current State inspector after the `PersistedEvidence` extraction is covered by its existing Vitest suite, not re-observed in a browser.
- Practical limitation: every finding produced from real data was `undetermined / prerequisite_unknown`, because materiality requires an approved category decision and metadata approval (D-C) stays deferred. Until D-C is decided, the real workflow cannot produce `material` or `non_material` findings, so 8.8 validation of materiality presentation will rely on these fixtures unless D-C is revisited.
- Independent review: a fresh read-only agent reviewed the first candidate (no findings); a second fresh read-only agent reviewed the round-3 candidate (fixture contract compatibility, test effectiveness, T15, issue and evidence association, materiality, documentation accuracy): no findings. Repair accounting, three rounds: (1) supervisor conformance gate: weak T11/T9 assertions, contract-inconsistent fixture, stale selectors, incomplete proposal rendering, duplicate fetchers, empty evidence groups, ambiguous trigger names, opaque action links; (2) browser validation: mobile overflow from the revision selects, group spacing, unlabelled IDs; (3) human-authorized, after the first 8.7 commit: the committed record overstated coverage, because no committed test exercised current issues, issue-linked actions, or `material` findings. Round 3 added those tests (test file only). In-round guard-removal checks found two fixture coincidences (an action ID equal to the issue ID, and equal material and undetermined counts); by user decision they were corrected within round 3. The commit was then amended with the user's authorization.
- Deferred to 8.8: native `<select>` and checkbox controls instead of the shadcn `Select` (design consistency); a browser regression pass of the Current State evidence panel; the broader responsive and accessibility pass; D-B amendment reject and defer; `source_sha256` comparison hardening; existing pagination and flaky-test follow-ups.

### 8.8 — Workspace overview and product validation (medium)

**Scope.**

- Overview lifecycle derived only from existing resources, with a contextual next action.
- Consistent loading, empty, and error states.
- Responsive and accessibility pass.
- README workspace usage.
- A reviewed synthetic fixture or seed path per D4.

**End-to-end scenario** (browser and automated where applicable):

1. Create a tender.
2. Upload and parse the original.
3. Extract or seed the extraction.
4. Verify; reject one ambiguous candidate and accept the others.
5. Establish baseline v1.
6. Amendment 1: defer, supersede, then apply to reach v2.
7. Amendment 2: apply to reach v3.

Then confirm:

- an unaffected requirement is preserved;
- proposed changes stay distinct from applied ones;
- analysis works for v1→v3 (current) and v1→v2 (historical);
- actions link to findings;
- a stale apply is rejected;
- everything persists after a full reload.

This is functional validation only; it makes no extraction-accuracy or baseline-comparison claim (Phase 9).

**Roadmap.** The remaining Phase 8 items, and the Phase 3 browser item if it was not already satisfied.

**Commit.** `feat(workspace): complete tender workspace overview`.

**Status: accepted.** The user authorized 8.8 as three staged commits (A: workflow completion and integrity, B: overview and product polish, C: lifecycle validation and phase acceptance), sharing one repair budget. Stage A is high risk because it touches authoritative decisions, accepted metadata, application identity, and mutation-outcome handling.

**Recorded 8.8 decisions.**

- **Global entry point.** No global Overview exists, and D5 stays in force (there is no cross-tender aggregate contract). With the user's agreement, the Tenders list remains the global entry point and is completed in Stage B. No aggregate endpoint, no new navigation item, and no per-tender summary requests.
- **D-B — implemented (Stage A).** Amendment proposal executions offer only **reject** and **defer** through the existing `POST …/decisions`. There is no accept option: amendment acceptance remains inside reconciliation. No option is preselected, the rationale is required, there is one request per submission, and no retry. The form appears only when `amendment-application` reports `not_applied`. When the status is `applied`, the panel states that further decisions cannot change the applied state. When the status is loading, failed, invalid, or `ambiguous`, the form is unavailable. Decision history is always shown, once. A recorded decision invalidates decisions, blockers, and application status, so the reconciliation panel shows the new effective blocker and requires renewed supersession.
- **D-C — reassessed and implemented as category approval (Stage A).** Missing metadata approval was the cause of the all-undetermined real findings: materiality-v1 requires a human-authorized `category` (`category_decision_id`) on the relevant revision metadata. The existing contracts already accept `metadata_approval` on original accept decisions (consumed by baseline) and on `amendment-review-v2` decisions, so no backend, migration, extraction, or reconciliation change was needed.
  - The UI offers an explicit category decision: "No category decision" (the default, which omits `metadata_approval`), "Category unknown", or an approved `ProcurementCategory`. The control appears on original requirement accepts and on amendment add/update previews. A v2 amendment decision always records `normalized: {action: "unknown"}`. Removals have no control. `inherit` is never offered, because `/state` does not expose the prior metadata and the reviewer would be approving something invisible.
  - The model's category is shown only as "Model-suggested category (unverified)" when the matching artifact is loaded, and is never preselected.
  - A v1 update of a requirement that already carries approved metadata is refused by apply (`precondition_failed / metadata_decision_required`). The UI explains why and treats it as definitively not applied.
  - Approving normalized semantics is not offered. Under materiality-v1, category-approved additions and removals in a tabled category are therefore `material`, while updates stay `undetermined / prerequisite_unknown`. Materiality-v1 never produces `non_material`, so no non-material case is demonstrable.
  - Accepted metadata is not shown in Current State, because `/state` does not expose it; findings expose `category`.
- **Effective original decision (additive read).** `GET …/verification-executions/{id}/effective-decision` returns `none`, `effective`, or `ambiguous`, using the unique greatest `decision_order`. It is stricter than baseline's `require_effective_acceptance` on legacy null orders. Baseline selection labels a non-effective accept "Superseded by a later decision — not effective", disables it, and removes it from the selection. For an unknown or ambiguous result, the accept stays selectable and the UI states that the server decides. Baseline's 409 remains authoritative.
- **Application identity digest guard.** `proposal_applications` now returns `ambiguous` (fail closed; apply then returns 409 `application_identity_ambiguous` with no writes) when the request's `source_sha256` differs from a same-source acceptance. It is defense in depth: the composite foreign keys make the mismatch unreachable without corrupt rows. Logical identity, replay, distinct-proposal handling, run-B ambiguity, and locking are unchanged.
- **Invalid success bodies.** The shared client throws `ApiError(status, "invalid_response")` for an empty or unparseable 2xx body (no route returns an empty 2xx). Every mutation treats `invalid_response`, `network_error`, and un-enveloped 5xx as an unknown outcome and refetches authoritative data. The apply S1 pending body is retained. Queries do not retry `invalid_response`.
- **Bounded lists.** Tenders, documents, parse runs, and extraction runs are fetched in pages of 100 with "Load more", driven by `hasNextPage`. While another page may exist, "More … may exist" is shown and absence is qualified as "in the loaded list". The following are unchanged by design:
  - verification executions (already paged);
  - the reconciliation document fetch (paged to a short page);
  - `/history` and decision history (unpaged by contract);
  - evidence lookup (chunks of 100).
- **Amendment conflict reachability.** A single-proposal UI application can reach `addition_identity_present` (add) and `target_missing`, `target_revision_mismatch`, or `target_value_mismatch` (update/remove). Each is shown with its code and operation identity; recording a conflict decision does not claim to apply anything. `duplicate_add_identity`, `incompatible_operations`, and `competing_values` need several accepted proposals in one request and are not reachable through the supported workflow (D-A). No multi-proposal application was added.
- **Stage A validation.**
  - **Automated:** `npm test` 230 passed, plus lint, format, typecheck, and build. `ruff check` and `ruff format --check` clean. `pytest` 502 passed, 128 skipped (integration-marked). `make db-test` 128 passed, including the new digest-guard and effective-decision integration tests.
  - **Browser:** headless Chrome over DevTools, real mouse and keyboard input except native `<select>` values, which were set by DOM change events. It ran against the real Vite app, API, and PostgreSQL on a new fictional tender. Extraction was the only setup step, using the real service with `FakeExtractionProvider`; there was no provider call.
  - **Observed in the browser:**
    - tender creation, original upload, parse, and verification of six candidates;
    - accept decisions with explicit category approvals (request bodies carried `metadata_approval` only where chosen), and a reject of the ambiguous candidate;
    - a later defer made the earlier accept "Superseded … not effective", unchecked and disabled; a re-accept was selectable;
    - baseline v1;
    - amendment 1: a UI defer became the effective blocker after reload; supersession was confirmed; a v1 update apply was refused with `metadata_decision_required` and an explanation, with no state change; the v2 apply with a category produced v2; the add with an approved category produced v3;
    - after application, the panel showed "Already applied in state version 2", labelled the defer "Superseded by the applied decision", and withdrew the reject/defer form while history stayed visible;
    - an analysis request for v1→v3 returned the category-approved add as `material / mandatory_requirement_added` and the update as `undetermined / prerequisite_unknown`;
    - a decision POST whose committed 201 body was replaced with malformed JSON through DevTools showed "outcome unknown", with one POST and the persisted decision in the refetched history.
  - **Validation incident:** a validation script was mistakenly re-run once and recorded a second, identical UI defer on the same execution. The later defer was the effective blocker.
- **Stage A review and repair.**
  - **Independent review:** a fresh read-only Codex reviewer found no blocking findings. Its one non-blocking finding concerns the pre-existing 8.6 conflict panel: for single-operation precondition conflicts, it offers to accept the lone operation as though that resolved the conflict. It is deferred to Stage B as presentation-only explanation.
  - **Repair accounting (one budget for all of 8.8):**
    - Round 1 (supervisor gate): stale effective-decision label (G1), superseded accept kept in the baseline selection (G2), duplicate amendment decision history (G3), and formatting (G4).
    - Round 2 (browser validation): missing `metadata_decision_required` explanation on the real 409 batch-result path, where the test fixture had used a non-contract shape (G5), and the tender list's "more may exist" heuristic (G7).
    - Both rounds were revalidated. The normal two-round budget is used; any further round needs a documented reassessment.

- **Stage B — overview and product polish (medium).**
  - **Global entry point:** `/tenders` gained a one-sentence intro, "N tenders loaded" (singular for one), "More tenders may exist" while `hasNextPage` (never a total), and distinct loading, empty-with-create, API-disabled, and error-with-Retry states. No aggregate endpoint, navigation item, or per-tender request.
  - **Tender Overview** (`features/tenders/TenderOverview.tsx`) reuses the existing query keys and functions (`state`, `history`, `issues`, `coverage`, the documents infinite query), so caches are shared with the tabs. It shows identity; authoritative state from `/state` (revision, as-of order, state ID, counts; `404 baseline_missing` is "No baseline established yet", not an error) with "Coverage and completeness are unknown"; the revision count only when `/history` succeeds; first-page document counts qualified "in the loaded list" and "More documents may exist"; the unresolved-issue count, or "could not be loaded" on failure (never 0); per-status and per-reason coverage copied verbatim from `/coverage`, with an error state and Retry; and a "Suggested next step" list derived only from successful reads (register original, establish baseline, reconcile amendments, compare revisions). No percentages, progress bars, scores, or "complete" language.
  - **Components:** the native revision selects (Changes/Analysis) and the Stage A category selects became the shadcn `Select` (labels kept; "No category decision" maps to an internal sentinel and still omits `metadata_approval`; the URL still owns revisions; preview is discarded on change). A shadcn `Checkbox` replaced the Analysis proposal-run and supersession checkboxes. Other native controls were left unchanged on purpose. jsdom shims for pointer capture, `scrollIntoView`, and `ResizeObserver` live in `src/test/setup.ts`; the `ResizeObserver` shim addresses the known `tenders.test.tsx` flake.
  - **Accessibility and presentation:** focus moves to the new workspace's `h1` after tender creation. Once an operation is applied (or after an `applied`/`already_applied` outcome), the reconciliation panel withholds the target, category, rationale, and preview form; the proposal heading says "applied" (or makes no application claim when the status is unknown). The S1 pending/resend path is unchanged. The baseline status now reads "Baseline established. Current state version N". Single-operation conflicts explain that accepting the only input records a decision but does not repair the failed precondition. "Open source PDF" carries help text: the PDF opens in a new tab, which shows the API error if the server cannot verify or serve it.
  - **Validation:** `npm test` 241 passed (on loaded runs only the pre-existing V18 300-row test exceeded its 5-second timeout; it is fixed in Stage C without raising timeouts), plus lint, format, typecheck, build, and `git diff --check`. Browser (headless Chrome, real mouse and keyboard, against the real app and API on the Stage A fictional tender): focus after creation, Overview content and links, hidden applied form and applied heading, baseline wording, keyboard operation of the Radix revision Select with Compare, and no page-level horizontal overflow at 375px on Tenders, Overview, Review (amendment panel), Changes, Analysis, Current state, and Documents (18/18 checks). Screenshots were inspected.
  - **Review and repair:** a fresh read-only Codex reviewer found one blocking defect: the applied view still titled the proposal "not applied", an 8.6 heading that contradicted the applied summary. It was fixed in round 4 and re-checked by the reviewer as resolved with no new defect. Round 3 (conditional; reassessment recorded) fixed the supervisor gate's findings: Overview coverage was hardcoded instead of read from `/coverage`; a slow category test; next-step links running together; and pluralization. Round 4 (conditional) fixed the review finding. All four rounds of the 8.8 budget are now used; any further repair needs human authorization.

- **Stage C — lifecycle validation and phase acceptance (medium).**
  - **Test reliability:** V18 rendered 300 rows across three pages in jsdom and exceeded the fixed 5-second timeout under machine load. It now uses one full page (100 rows) and one short page. It asserts the continuation copy and button, the `offset=100` request, the 101st row, and that both affordances disappear. The timeout was not raised; V18 runs in about 0.7 s. Three consecutive full `npm test` runs at load averages of 5–14 passed. The `tenders.test.tsx` `ResizeObserver` flake is addressed by the Stage B setup shim.
  - **D4 fixture:** `apps/api/scripts/lifecycle_fixture.py` is a dev-only script with fictional WM-2027 data. `pdfs <dir>` writes the original and two amendments. `extract <document_id> <key>` records an extraction run through the real `ProcurementExtractionService` and persistence with `FakeExtractionProvider` (no provider call). It is not imported by the application or exposed through any API. `tests/test_lifecycle_fixture.py` validates its outputs the way the script does, checks that every evidence quote appears in the page text, and checks the generated PDFs. The README documents the commands and walkthrough.
  - **Full browser lifecycle** on a new fictional tender, against the real Vite app, API, and PostgreSQL, with real mouse and keyboard and Radix Selects chosen by clicks. Extraction was the only setup step; native selects (document kind and Review document/run/parse) were set by DOM change events.
    - Create the tender (Overview suggests registering the original), then register and parse the original. Verify six candidates (Overview suggests establishing the baseline).
    - Record six decisions with no preselection and one POST each, including approved categories on three requirements and a reject of the ambiguous "Liquidated damages" clue.
    - Establish baseline v1 with one POST; the control is withdrawn afterwards.
    - Register, parse, and verify amendments 1 and 2.
    - Amendment 1: defer the quantity update (still blocking after reload), then supersede and apply it as a v2 decision with a category (v2). Apply the site-visit addition with a category (v3).
    - Amendment 2 in two tabs: tab 1 previewed the bid-security update, tab 2 applied the warranty removal (v4), and tab 1's apply was refused with `stale_state / expected_state_mismatch` and no write. After a fresh preview, the update applied (v5).
    - **Final state:** current state v5 keeps the unaffected "Delivery period 90 days". It shows 600 units, EUR 12,500.00, and the site visit, and has no warranty. It persisted after a full reload.
    - **Changes and analysis:** Changes v1→v5 lists the operations. Analysis v1→v5 reports the addition and removal as `material` and both updates as `undetermined / prerequisite_unknown`. Every action links to an existing finding. Analysis v1→v2 is labelled historical.
    - **Labels and Overview:** the applied proposal is labelled "applied". The Overview shows v5, 5 revisions, and the next-step links.
  - **Integrity scenarios** covered by existing real-PostgreSQL tests (`make db-test`, 128 passed): second baseline refusal, replay and duplicate application, concurrency and locking, cross-run ambiguity, the digest guard, interrupted and uncertain outcomes, invalid snapshot pairs, and effective-decision scoping. The browser covered the stale two-tab apply, the invalid-2xx unknown outcome (Stage A), stale-accept labelling (Stage A), reload persistence, and partial-list qualifiers.
  - **Final gate:** `make check` passed: Vitest 241, pytest 504 passed with 128 integration-marked skipped, ruff, Prettier, ESLint, tsc, and the build. `make db-test` passed 128, and `git diff --check` is clean.
  - **Review and repair:** a fresh read-only Codex reviewer found no Stage C findings. The supervisor gate found four mechanical defects in the new fixture files: ruff import order, ruff formatting, a unit test validating Python lists instead of JSON, and the documented command failing to import `app`. The supervisor's spec had wrongly forbidden the needed path entry. The user authorized a fifth repair round, beyond the hard limit, limited to these fixes. The first attempt left the import-order fix incomplete; it was finished within the same authorized round using ruff's exact diff.
  - **Known limitations:**
    - Accepted metadata is not shown in Current State.
    - Approval of normalized semantics is not offered, so updates stay `undetermined`, and `non_material` cannot be demonstrated.
    - Review and history pluralization nits remain ("1 accepted facts", "1 applied change IDs").
    - Native selects were set by DOM events in browser validation.
    - No real-world accuracy claim is made (Phase 9).
    - Validation used the user's running dev servers and the dev database, creating only new fictional tenders.

## Deferred scope

- Experiments UI and all comparative evaluation (Phase 9).
- Authentication and reviewer identity.
- Tender edit or delete.
- PDF rendering or highlighting, and OCR.
- Background jobs, polling, and cancellation.
- Persisted analysis or action tracking.
- Issue resolution outside the conflict workflow.
- Persisted coverage selection (coverage stays `unknown`).
- Dark mode and vendor impact.
