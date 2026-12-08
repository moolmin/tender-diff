# Procurement persistence model

## Relationship map

```mermaid
erDiagram
    TENDERS ||--o{ SOURCE_DOCUMENTS : owns
    SOURCE_DOCUMENTS ||--o{ DOCUMENT_PARSE_RUNS : parsed_as
    TENDERS ||--o{ TENDER_STATES : records
    TENDERS ||--o{ REQUIREMENTS : identifies
    SOURCE_DOCUMENTS ||--o{ EVIDENCE_SPANS : contains
    SOURCE_DOCUMENTS ||--o{ EXTRACTED_FACTS : source
    EXTRACTED_FACTS ||--o{ EXTRACTED_FACT_EVIDENCE : supported_by
    EVIDENCE_SPANS ||--o{ EXTRACTED_FACT_EVIDENCE : cited
    TENDER_STATES ||--o{ ACCEPTED_FACTS : snapshots
    ACCEPTED_FACTS ||--o{ ACCEPTED_FACT_EVIDENCE : supported_by
    EVIDENCE_SPANS ||--o{ ACCEPTED_FACT_EVIDENCE : cited
    REQUIREMENTS ||--o{ REQUIREMENT_REVISIONS : versioned_as
    TENDER_STATES ||--o{ TENDER_STATE_REQUIREMENTS : contains
    REQUIREMENT_REVISIONS ||--o{ TENDER_STATE_REQUIREMENTS : selected_by
    REQUIREMENT_REVISIONS ||--o{ REQUIREMENT_REVISION_EVIDENCE : supported_by
    EVIDENCE_SPANS ||--o{ REQUIREMENT_REVISION_EVIDENCE : cited
    SOURCE_DOCUMENTS ||--o{ AMENDMENT_OPERATIONS : proposes
    AMENDMENT_OPERATIONS ||--o{ AMENDMENT_OPERATION_EVIDENCE : supported_by
    EVIDENCE_SPANS ||--o{ AMENDMENT_OPERATION_EVIDENCE : cited
    AMENDMENT_OPERATIONS ||--o{ CHANGE_RECORDS : applied_as
    CHANGE_RECORDS ||--o{ CHANGE_EVIDENCE : supported_by
    EVIDENCE_SPANS ||--o{ CHANGE_EVIDENCE : cited
    TENDER_STATES ||--o{ TENDER_STATE_CHANGES : includes
    CHANGE_RECORDS ||--o{ TENDER_STATE_CHANGES : applied_to
    AMENDMENT_OPERATIONS ||--o{ REVIEW_ISSUES : may_raise
    REVIEW_ISSUES ||--o{ REVIEW_ISSUE_EVIDENCE : cites
    EVIDENCE_SPANS ||--o{ REVIEW_ISSUE_EVIDENCE : referenced_by
    REVIEW_ISSUES ||--o{ REVIEW_ISSUE_SOURCE_DOCUMENTS : references
    SOURCE_DOCUMENTS ||--o{ REVIEW_ISSUE_SOURCE_DOCUMENTS : referenced_by
    SOURCE_DOCUMENTS ||--o{ VERIFICATION_EXECUTIONS : verified_from
    EXTRACTION_RUNS ||--o{ VERIFICATION_EXECUTIONS : selected_for
    DOCUMENT_PARSE_RUNS ||--o{ VERIFICATION_EXECUTIONS : selected_for
    VERIFICATION_EXECUTIONS ||--o{ VERIFICATION_REVIEW_DECISIONS : reviewed_by
```

## Tables and domain mapping

| Table | Responsibility |
| --- | --- |
| `tenders` | Tender identity, title, optional buyer, optional human-entered solicitation number, and aware creation instant. |
| `source_documents` | Stable document identity, original/amendment kind, digest, publish date, and optional confirmed amendment order. |
| `document_parse_runs` | Terminal parsing outcomes, source digest, parser metadata, and verified artifact digest and size. |
| `evidence_spans` | Quote and optional page, section, paragraph, and character offsets tied to the owning source. |
| `extracted_facts` | Non-authoritative candidates with independent source-match, structural, and semantic assessments. |
| `extracted_fact_evidence` | Candidate-to-evidence links; candidates can conflict or have no evidence yet. |
| `accepted_facts` | Accepted fact values as they appeared in a particular tender-state snapshot. |
| `accepted_fact_evidence` | Accepted-fact evidence links within the same tender. |
| `requirements` | Stable tender-scoped requirement IDs without mutable values. |
| `requirement_revisions` | Requirement name/value, the state where that revision was introduced, its source document, and evidence links. |
| `tender_states` | Versioned snapshots and the amendment order through which each state was reconciled. |
| `tender_state_requirements` | Explicit state membership selecting one revision for each requirement; unchanged revisions can be reused. |
| `amendment_operations` | Proposed add/update/remove operations, including a separate proposed requirement name/value; nullable target preserves an unresolved update/remove target. |
| `amendment_operation_evidence` | Evidence for proposed operations, separate from whether they were applied. |
| `verification_executions` | Immutable verification and acceptance-policy snapshots bound to exact source, extraction, candidate, and optional parse inputs, with PostgreSQL-assigned recording order. |
| `verification_review_decisions` | Append-only explicit accept/reject/defer decisions tied to one exact verification execution. |
| `change_records` | Applied transition, linked operation, requirement or accepted fact row, source, from/to states, and previous/new values. |
| `change_evidence` | Evidence supporting an applied change. |
| `tender_state_changes` | Explicit change IDs included in the resulting snapshot; its composite key requires the change's `to_state_id` to match. |
| `review_issues` | Open/resolved ambiguity, conflict, unresolved target, missing evidence, or other review item. |
| `review_issue_source_documents`, `review_issue_evidence` | Normalized issue references to tender-owned source documents and evidence spans. |
| `reconciliation_conflicts` | Immutable versioned conflict input snapshot, exact identity, status, and linked review issue. |
| `reconciliation_conflict_decisions` | Append-only exact conflict reviews with action, selected input when accepted, rationale, reviewer label, and decision instant. |

Persistence classes are separate from Pydantic domain models. IDs are supplied by the domain layer as UUIDs; PostgreSQL does not invent replacement domain IDs. `DATE` stores date-only publication facts. `TIMESTAMPTZ` stores known instants such as tender creation and issue resolution. Filenames, titles, quotes, and descriptions use `TEXT` rather than arbitrary length caps.

The finite procurement value union is stored as JSONB in the domain's discriminated form, `{"kind": ..., "value": ...}`. This keeps text/date/decimal/boolean values distinguishable and Decimal serialization exact (a JSON string), while core identities, ownership, evidence, and state links remain relational. SQL `NULL` is reserved for absent optional values, including unresolved targets and the not-applicable side of a change; JSON `null` is rejected by the value-shape check. Dates and decimals in a well-shaped JSON object still need domain validation when writes are accepted; PostgreSQL does not parse those tagged JSON strings into SQL `DATE` or `NUMERIC` columns.

Evidence locations use nullable scalar columns instead of a JSON blob. An evidence span may have a quote before page/offset coordinates are known. Evidence links use association tables, so references are checked by PostgreSQL and cannot cross tender ownership. A candidate can exist without evidence, and competing candidates are not made unique by field name.

## History and provenance

`requirements.id` is stable across the tender. Each changed accepted value gets a new `requirement_revisions` row with its introducing state, responsible source document, and evidence links. `tender_state_requirements` explicitly selects the revision visible in each state. A later state can point to the same revision for an unaffected requirement; it does not need to copy or rewrite the old evidence lineage. An explicit removal is a `change_records.kind = 'remove'` transition and the requirement is absent from the resulting state's membership. Mere omission from an amendment does not itself remove the requirement.

Operations are proposals. Their proposed name/value are stored independently from `change_records` and accepted requirement revisions, so a proposal remains reviewable before application. Add operations require both name and value; updates require a value while allowing an unresolved target; removals have neither proposed name nor value. A change record is a persisted applied transition and must refer to an operation with matching tender, source, requirement, and kind. An update can instead target an accepted fact row (`accepted_fact_id` on the operation and change, never with a requirement): a check requires exactly one target per change, so one of the two composite operation foreign keys is always fully populated and enforced, and a further foreign key requires the fact row to exist in the change's from-state. The migration is additive; its downgrade refuses to run while fact updates exist. The state-change association also requires the resulting state to equal `change_records.to_state_id`. Snapshots and history are represented as rows, not an event-sourcing log. No current-state pointer is stored; latest state is read by tender and descending version.

## Repository and transaction boundary

`app.db.repositories` contains small synchronous repositories that accept a caller-owned SQLAlchemy `Session`. They map between validated Pydantic models and ORM records, use tender-scoped selects, and return detached domain values rather than ORM instances. Repository methods flush when dependent records need generated/validated database state but never commit or roll back the caller's transaction. The service or endpoint must wrap a logical write in `session.begin()`; a request-scoped session is closed by the existing dependency. Keep these transactions short and do extraction or other external work before entering them.

`TenderStateRepository.append()` appends a unique version under a lock on its tender row, receives the exact requirement-to-revision mapping, and receives a source document for each revision introduced by the new state. For applied changes, callers pass the matching `ChangeRecord` values through `changes`; append creates the state row first, writes each change and its evidence, then writes the state-change memberships in the same savepoint. The supplied changes must uniquely match `state.applied_change_ids`, belong to the tender, and target the appended state. It also writes newly introduced revision rows, evidence links, memberships, and accepted facts inside that savepoint. It compares the revision's recorded introducing state version with the snapshot version; same-state and earlier revisions are valid. A failed validation or foreign key leaves no partial snapshot or applied-change records through this operation. Historical memberships are never inferred from latest values. The explicit revision mapping is needed because the current `TenderState` domain model does not carry persistence revision IDs or revision source IDs.

The trusted-local verification and reconciliation API reuses these repositories without schema changes. Verification and review endpoints own transactions around repository writes. Baseline persistence writes evidence and the initial state through one endpoint transaction. Amendment application and conflict resolution call their existing transaction-owning services directly, so the API does not open a nested transaction around them. The coverage endpoint reports `unknown` until processing selections are available as explicit persisted inputs; registered source documents alone do not prove complete processing.

`verification_executions.record_sequence` is assigned by PostgreSQL at insert while holding the tender row lock, so within a tender it reflects recorded (commit) order; values may have gaps and say nothing about when verification was computed. `recorded_at` is display-only and never orders executions. Both columns are NULL on legacy rows, whose chronology is unknown; no order is inferred.

`FactRepository.add_accepted()` checks all supplied evidence IDs in the same tender before mutation, then writes the fact and links in a savepoint and verifies an association exists. Candidate facts remain separate and can have no evidence or unresolved/conflicting verification. No supported repository method deletes evidence associations, so it cannot remove an accepted fact's final evidence link. Database foreign keys remain the final defense against invalid or cross-tender evidence references.

`AmendmentRepository` stores proposed operations separately from applied `ChangeRecord`s and reconstructs both through domain validation. `add_change()` supports changes whose two states already exist; when a change targets the state currently being appended, pass it to `TenderStateRepository.append()` so the state, change, and membership can be written in dependency order. `ReviewIssueRepository` preserves source/evidence references and retrieves the unresolved review queue with batched association queries. For proposed add operations, the schema has one evidence association set; the repository requires the nested requirement evidence and operation evidence to agree so it cannot silently lose provenance.

The tender-row lock serializes supported snapshot appends for one tender; `(tender_id, version)` remains the database-enforced conflict check. Repositories do not retry conflicts. The caller owns rollback after any propagated failure. This lock and the two transactional write boundaries protect only operations performed through these repositories. Direct SQL can still create evidence-free accepted facts, invalid chronology memberships, or mutate historical rows; those limits are not represented as PostgreSQL-enforced guarantees.

An unordered amendment's order can be confirmed by the transaction-owning reconciliation service. It locks the tender row with `FOR UPDATE`, checks that the order is after the current applied history and unused, then performs a guarded `NULL`-to-`N` update. Confirmed orders are immutable through the supported API. Source-document registration first takes `FOR KEY SHARE` on the tender row before checking existing content/slots or inserting, matching confirmation's lock order and preventing an insert-then-FK-lock deadlock. A registration that waits behind confirmation is rechecked against the unique order and returned as a registration conflict; the unique partial index remains the final constraint.

## Integrity and lifecycle boundaries

PostgreSQL checks enforce nonempty required text, SHA-256 shape, positive page/paragraph/order and state versions, nonnegative offsets/state order, ordered offsets, recognized category values, discriminated JSONB structure, valid proposal and change value presence by operation kind, and add-operation requirement presence. Partial unique indexes enforce at most one original document per tender and unique confirmed amendment order while allowing unresolved amendment order (`NULL`). Unique `(tender_id, version)` prevents duplicate state versions. Composite foreign keys carry `tender_id` through document, evidence, operation, requirement, state, and change references; extracted-fact evidence also shares `source_document_id` across the fact and span foreign keys, preventing valid same-tender IDs from being incorrectly cross-linked.

### Supported repository invariants

These invariants are enforced by the supported repository transaction boundaries. The schema does not add triggers for them. Unresolved extraction candidates remain separate and may have no evidence or may conflict; accepting a fact is an explicit reviewed write and does not change candidate uncertainty.

**Accepted facts require at least one traceable evidence association through supported writes.** The `accepted_fact_evidence` table's foreign keys ensure each association references an existing accepted fact and evidence span in the same tender, but ordinary row constraints cannot require at least one association row for every accepted fact. `FactRepository.add_accepted()` validates before mutation, writes the fact and evidence together in a savepoint, and verifies an association exists. Direct database writes can still insert an accepted fact with no association; a same-tender association also does not prove that its quote semantically supports the fact.

**A historical state cannot select a requirement revision introduced in a later state through supported writes.** Composite foreign keys ensure that a `tender_state_requirements` row selects a revision for the same tender and stable requirement, but they do not compare the revision's `introduced_in_state_id` with the containing state's version. `TenderStateRepository.append()` validates the selected revision's recorded state version before writing memberships and keeps the complete snapshot inside a savepoint. Direct SQL can still create a same-tender membership that points an earlier snapshot to a later revision.

The repository layer must also keep source-match, structural validation, semantic support, conflict resolution, amendment sequencing, and historical immutability distinct. Evidence association alone does not establish semantic correctness. This schema does not introduce authorization or row-level security policies because no user/tenant authorization model exists yet.

### Verification and review history

`VerificationExecutionRepository` stores the complete validated `EvidenceVerification` and its `AcceptancePolicyResult` together, so policy eligibility remains retrievable even when no reviewer has recorded a decision. Relational columns bind tender/source ownership, source digest, extraction run and canonical artifact digest, candidate path, and optional parse run/artifact digest. Composite foreign keys enforce source ownership and run identity; repositories also recompute the extraction artifact digest with the same canonical JSON serializer used by the extraction service and compare the selected parse digest to its persisted run. JSON snapshots are revalidated on reads and must agree with every relational provenance column.

`ReviewDecisionRepository.append()` requires a stored verification execution and a decision whose complete verification and policy snapshots exactly match it. It locks the tender before assigning a server-recorded per-execution order; client timestamps and UUIDs do not establish chronology. Historical rows stay immutable. Existing single-decision histories receive order 1 during migration, while multi-decision legacy histories remain unordered; newly appended ordered decisions follow those legacy rows. Baseline creation requires the explicitly selected acceptance to be the uniquely greatest ordered decision. An unordered selected decision, or a newer reject, defer, or other decision, fails closed. A later explicit accept can authorize new state only when its ID is selected. This affects new writes only and does not reinterpret prior states or replay snapshots. History retrieval uses UUID only as a stable display tie-break among legacy unordered rows; it does not establish chronology. The decision reviewer remains `local_unattributed`, which is provenance labeling only and provides no authentication or authorization. `accept` records human intent; it does not create an `AcceptedFact`, `EvidenceSpan`, or evidence association. Verification and decision rows have no update/delete repository operations. Callers own the surrounding transaction; repositories flush only.

Verification source locations are stored inside the immutable validated snapshot. Existing geometry values and their SOURCE/SYNTHETIC/UNAVAILABLE meaning are preserved exactly; unsupported geometry remains unavailable. These snapshots are not inserted into `evidence_spans`, whose accepted-state ownership and identity contract differs.

Foreign keys use the default restrictive `NO ACTION` behavior. There are no ORM delete-orphan cascades or database `ON DELETE CASCADE` rules. Documents, evidence, states, revisions, and changes remain referentially protected. The schema is designed for append-only use in the application, but PostgreSQL permissions do not make rows immutable; authorized SQL can still update or delete unreferenced rows.

### Amendment application identity

Migration `f4d2a6b9c310` rejects duplicate historical `(tender_id, operation_id)` change pairs before adding the unique constraint; it never removes conflicting records. `amendment_acceptances` records the complete separate amendment decision snapshot and exact verification, source, and operation fingerprints for each persisted operation. Its foreign keys bind the persisted operation and verification execution to the same tender and source. The service locks the tender row before reading the current state, verifies the expected snapshot and explicit preconditions, and writes evidence, operations, acceptances, revisions, facts, and changes in one caller-owned transaction. A retry with the identical persisted decision can report already applied. Because operation IDs derive from the decision ID, the service also checks, under the same lock and before any write, whether the decision's logical proposal identity (source document and digest, extraction run and artifact digest, proposal index; read from the stored acceptance snapshots) was already applied by another decision, and refuses a proposal from a different extraction run of an amendment that already has applications as ambiguous; see [the API contract](document-api.md#proposal-application-identity-and-status). Existing rows are never rewritten or deduplicated. These records preserve what was explicitly reviewed; they do not assert that source-match verification proves semantic correctness.

### Reconciliation conflict queue

Migration `a7c91d4e2f60` adds tender-owned conflict and decision records. A conflict's stable identity covers its versioned snapshot of competing inputs, source digests, value fingerprints, and evidence references. The issue row may leave `operation_id` null because a reviewed proposal need not have been applied or persisted as an operation. Conflict recording occurs inside the application transaction after the tender lock, so a failed transition cannot leave a partial queue item. Explicit resolution owns a separate transaction and locks the tender before the conflict. Decisions are append-only; a partial unique index allows one terminal accept or reject per conflict, while defer remains reviewable. A matching repeated decision is idempotent. The application checks unresolved conflicts at the exact prior state boundary, including calls that supply only one known competitor, and rechecks all ordinary preconditions after a selected decision.

For amendment application, the durable `amendment_acceptances.decision_snapshot` retains any explicitly supplied `supersedes_review_decision_ids`; stored review decisions are never changed or invalidated. The application checks effective stored decisions across same-tender verification executions whose complete verification inputs match. A superseding operation uses fingerprint version 3, binding the operation, optional metadata, and authorization including the exact superseded IDs. Existing version 1 and version 2 fingerprints remain unchanged. An execution with only unordered legacy decision rows is ambiguous until an ordered decision is appended. Ambiguous histories fail closed with `review_history_ambiguous` and write nothing; an undecodable or provenance-inconsistent stored decision is treated as a persisted-data integrity failure and returns HTTP 500.

## Index rationale

- Partial unique source-document indexes enforce original-document cardinality and confirmed amendment ordering; `NULL` orders remain valid and do not collide.
- `(tender_id, source_document_id)` indexes support tender document timelines and document-scoped evidence/candidate retrieval.
- `(tender_id, version)` unique index supports tender state lookup and latest-version scans.
- `(tender_id, requirement_id)` on revisions and state membership supports requirement history across snapshots.
- `(tender_id, source_document_id)` on requirement revisions lists revisions introduced from an amendment source.
- `(tender_id, requirement_id)` on proposed operations supports the operation history for a target requirement.
- `(tender_id, source_document_id)`, `(tender_id, requirement_id)`, and `(tender_id, accepted_fact_id)` on changes support amendment timelines and change history.
- Reverse indexes on evidence association tables support finding every candidate, accepted fact, revision, operation, change, and review issue that cites a selected evidence span. The review-issue source-document association is indexed in the reverse direction for document-level review lookup.
- `(change_id, tender_id)` on state-change membership supports lookup from a change, while `(tender_id, operation_id)` indexes only review issues attached to a known operation.
- A partial `(tender_id)` index over `resolved_at IS NULL` supports the open review queue without indexing resolved issues.
- Association primary keys begin with the owning record ID, supporting evidence/revision/operation/change expansion from the parent. No speculative GIN or full-text index is added.

Indexes are based on expected access patterns, not measured performance. Add further indexes only when query plans and actual workload justify them.

## Migration workflow

The initial migration is `bd1d65cb6f27` (`create procurement persistence schema`). Generate later candidates from model metadata with:

```sh
cd apps/api
uv run --locked alembic revision --autogenerate -m "describe schema change"
```

Review generated operations, names, nullability, PostgreSQL-specific types, and data impact, then run `make db-migrate`. Validate drift with `cd apps/api && uv run --locked alembic check` against the intended database. Migrations do not run at application import/startup and `metadata.create_all()` is not used. `alembic downgrade base` drops all procurement tables and their stored data; run it only against a disposable database or after an explicit backup and downgrade review.
