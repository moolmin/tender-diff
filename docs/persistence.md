# Procurement persistence model

## Relationship map

```mermaid
erDiagram
    TENDERS ||--o{ SOURCE_DOCUMENTS : owns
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
```

## Tables and domain mapping

| Table | Responsibility |
| --- | --- |
| `tenders` | Tender identity, title, optional buyer, and aware creation instant. |
| `source_documents` | Stable document identity, original/amendment kind, digest, publish date, and optional confirmed amendment order. |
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
| `change_records` | Applied transition, linked operation, requirement, source, from/to states, and previous/new values. |
| `change_evidence` | Evidence supporting an applied change. |
| `tender_state_changes` | Explicit change IDs included in the resulting snapshot; its composite key requires the change's `to_state_id` to match. |
| `review_issues` | Open/resolved ambiguity, conflict, unresolved target, missing evidence, or other review item. |
| `review_issue_source_documents`, `review_issue_evidence` | Normalized issue references to tender-owned source documents and evidence spans. |

Persistence classes are separate from Pydantic domain models. IDs are supplied by the domain layer as UUIDs; PostgreSQL does not invent replacement domain IDs. `DATE` stores date-only publication facts. `TIMESTAMPTZ` stores known instants such as tender creation and issue resolution. Filenames, titles, quotes, and descriptions use `TEXT` rather than arbitrary length caps.

The finite procurement value union is stored as JSONB in the domain's discriminated form, `{"kind": ..., "value": ...}`. This keeps text/date/decimal/boolean values distinguishable and Decimal serialization exact (a JSON string), while core identities, ownership, evidence, and state links remain relational. SQL `NULL` is reserved for absent optional values, including unresolved targets and the not-applicable side of a change; JSON `null` is rejected by the value-shape check. Dates and decimals in a well-shaped JSON object still need domain validation when writes are accepted; PostgreSQL does not parse those tagged JSON strings into SQL `DATE` or `NUMERIC` columns.

Evidence locations use nullable scalar columns instead of a JSON blob. An evidence span may have a quote before page/offset coordinates are known. Evidence links use association tables, so references are checked by PostgreSQL and cannot cross tender ownership. A candidate can exist without evidence, and competing candidates are not made unique by field name.

## History and provenance

`requirements.id` is stable across the tender. Each changed accepted value gets a new `requirement_revisions` row with its introducing state, responsible source document, and evidence links. `tender_state_requirements` explicitly selects the revision visible in each state. A later state can point to the same revision for an unaffected requirement; it does not need to copy or rewrite the old evidence lineage. An explicit removal is a `change_records.kind = 'remove'` transition and the requirement is absent from the resulting state's membership. Mere omission from an amendment does not itself remove the requirement.

Operations are proposals. Their proposed name/value are stored independently from `change_records` and accepted requirement revisions, so a proposal remains reviewable before application. Add operations require both name and value; updates require a value while allowing an unresolved target; removals have neither proposed name nor value. A change record is a persisted applied transition and must refer to an operation with matching tender, source, requirement, and kind. The state-change association also requires the resulting state to equal `change_records.to_state_id`. Snapshots and history are represented as rows, not an event-sourcing log. No current-state pointer is stored; latest state is read by tender and descending version. Application transactions must still ensure one coherent snapshot, monotonically meaningful versions/order, complete evidence, and consistent sequencing.

## Integrity and lifecycle boundaries

PostgreSQL checks enforce nonempty required text, SHA-256 shape, positive page/paragraph/order and state versions, nonnegative offsets/state order, ordered offsets, recognized category values, discriminated JSONB structure, valid proposal and change value presence by operation kind, and add-operation requirement presence. Partial unique indexes enforce at most one original document per tender and unique confirmed amendment order while allowing unresolved amendment order (`NULL`). Unique `(tender_id, version)` prevents duplicate state versions. Composite foreign keys carry `tender_id` through document, evidence, operation, requirement, state, and change references; extracted-fact evidence also shares `source_document_id` across the fact and span foreign keys, preventing valid same-tender IDs from being incorrectly cross-linked.

### Deferred repository invariants

These invariants are intentionally enforced by the future repository/service transaction boundary. The schema does not add triggers for them. Unresolved extraction candidates remain separate and may have no evidence or may conflict; accepting a fact is an explicit reviewed write and must not change candidate uncertainty.

**Accepted facts require at least one traceable evidence association.** The `accepted_fact_evidence` table's foreign keys ensure each association references an existing accepted fact and evidence span in the same tender, but ordinary row constraints cannot require at least one association row for every accepted fact. The future accepted-fact write operation must create the snapshot fact and its evidence associations in one transaction, then verify at least one association exists before commit. A failure must roll back both the fact and its associations. PostgreSQL repository tests must cover a fact with no evidence being rejected by that operation, a valid same-tender evidence association being accepted, and invalid or cross-tender references being rejected by foreign keys. Direct database writes can still insert an accepted fact with no association; a same-tender association also does not prove that its quote semantically supports the fact.

**A historical state cannot select a requirement revision introduced in a later state.** Composite foreign keys ensure that a `tender_state_requirements` row selects a revision for the same tender and stable requirement, but they do not compare the revision's `introduced_in_state_id` with the containing state's version. The future snapshot/reconciliation write operation must validate that each selected revision was introduced in the same or an earlier state, and write the state and all memberships in one transaction. Any invalid selection must abort the entire snapshot write. PostgreSQL repository tests must cover same-state and earlier-state revisions as valid, a later-state revision as rejected, and rollback of the state and memberships after rejection. Direct SQL can currently create a same-tender membership that points an earlier snapshot to a later revision.

The repository layer must also keep source-match, structural validation, semantic support, conflict resolution, amendment sequencing, and historical immutability distinct. Evidence association alone does not establish semantic correctness. This schema does not introduce authorization or row-level security policies because no user/tenant authorization model exists yet.

Foreign keys use the default restrictive `NO ACTION` behavior. There are no ORM delete-orphan cascades or database `ON DELETE CASCADE` rules. Documents, evidence, states, revisions, and changes remain referentially protected. The schema is designed for append-only use in the application, but PostgreSQL permissions do not make rows immutable; authorized SQL can still update or delete unreferenced rows.

## Index rationale

- Partial unique source-document indexes enforce original-document cardinality and confirmed amendment ordering; `NULL` orders remain valid and do not collide.
- `(tender_id, source_document_id)` indexes support tender document timelines and document-scoped evidence/candidate retrieval.
- `(tender_id, version)` unique index supports tender state lookup and latest-version scans.
- `(tender_id, requirement_id)` on revisions and state membership supports requirement history across snapshots.
- `(tender_id, source_document_id)` on requirement revisions lists revisions introduced from an amendment source.
- `(tender_id, requirement_id)` on proposed operations supports the operation history for a target requirement.
- `(tender_id, source_document_id)` and `(tender_id, requirement_id)` on changes support amendment timelines and change history.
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
