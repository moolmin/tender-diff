# Phase 6 Execution Plan

This plan specifies the remaining Phase 6A and 6B work in dependency order. Use it with `ROADMAP.md`, `AGENTS.md`, and the milestone-development skill. The plan is not evidence that any unchecked roadmap item is implemented. Execute one milestone at a time. Phase 6A and Phase 6B are separate authorized scopes, with an architectural checkpoint between them.

## Repository baseline and completed work

The current branch is `feat/evidence-reconciliation`; the inspected working tree was clean. Recent commits `6eb8638` and `ebde512` define verification contracts and implement read-only resolution against explicitly selected extraction and parsing runs/artifact digests. These satisfy the first two 6A roadmap items. `VerificationInputs` binds candidate collection/index, document kind, source identity/digest, extraction run/digest, and optional parse run/digest. Resolution validates those identities, artifact integrity, strategy/input fingerprints, candidate normalization, and selected evidence page. It does not yet deterministically match quote text, assess semantic support, make acceptance/review decisions, or persist verification outcomes.

The domain layer already represents evidence, extracted and accepted facts, stable requirements, amendment operations, state snapshots, change records, and review issues. PostgreSQL models and repositories already persist these records, source evidence associations, historical state membership, and transactional state appends. Existing repositories accept caller-owned sessions; services/endpoints own logical transaction boundaries. These are reusable foundations, not proof that amendment interpretation, operation application, reconciliation conflict detection, or APIs exist. Current API routes expose document and extraction workflows; verification/reconciliation APIs are absent. The frontend is a workspace shell and is outside Phase 6 scope.

Recent history shows domain/persistence work in Phase 4, document parsing/extraction in Phase 5, followed by the two completed verification commits. Preserve synthetic evaluation artifacts. Existing live extraction examples used synthetic data; no live LLM calls or external procurement documents are required for Phase 6.

## Shared execution and data rules

- Reinspect relevant files, callers, tests, migration state, current Git state, and prior milestone results before each milestone. Verify the roadmap checkbox still matches reality.
- Keep domain models independent of SQLAlchemy. Reuse typed Pydantic domain values, repositories, immutable artifacts, and trusted-local API conventions.
- For schema, query, transaction, or persistence work, read `.agents/skills/supabase-postgres-best-practices/SKILL.md` and version-matched PostgreSQL, SQLAlchemy, Alembic, Python, and Pydantic documentation as required by `AGENTS.md`.
- Preserve unknown values and unresolved cases explicitly. Never infer latest artifacts, source identity, amendment order, target identity, semantic support, acceptance, or authoritative validity.
- Keep extraction, source matching, semantic assessment, human acceptance, domain validity, and application eligibility as distinct stages.
- Use stable requirement identities and append-only revisions/snapshots; retain unaffected requirements and historical evidence.
- No live LLM requests, external procurement documents, new agent framework, vector store, queue, worker, or production infrastructure. Add dependencies only for a demonstrated requirement.
- Test behavior at the lowest useful layer, including deterministic unit tests and PostgreSQL integration tests when persistence is touched. Never modify historical evaluation outputs to make checks pass.
- Do not commit, push, merge, or change branches absent explicit authorization. Proposed commit subjects below are guidance only.

## Phase 6A — Evidence Verification

The evidence resolution and verification contracts milestones are complete. Execute the remaining milestones in the order below.

### 6A.1 Deterministic source matching and evidence localization

**Context and rationale.** `resolve_evidence()` selects a specific candidate and immutable parse artifact but currently returns the page without matching the cited quote to parsed content. Matching must establish traceable source presence without asserting meaning.

**Inspection.** Read `app/verification/models.py`, `resolution.py`, parsing artifact/page/table/geometry models and serializers, extraction evidence contract, `test_evidence_resolution.py`, and parser fixtures/tests. Inspect offset semantics and geometry mapping, including table cells and pages with missing text.

**Responsibilities and implementation.** Add a deterministic matcher behind the verification layer that consumes `ResolvedEvidence` and locates the exact candidate evidence quote in the selected page's canonical text and/or supported table text. Return `UNIQUE`, `AMBIGUOUS`, `NOT_MATCHED`, or `UNASSESSED` with verified source/run/artifact identity and physical page/offset location. Derive bounding boxes only from source-backed geometry and mark approximate/normalized mappings explicitly using existing geometry contracts. Matching rules, normalization, and precedence must be documented and versioned; do not silently broaden fuzzy matching. Keep source matching independent from semantic assessment. An unavailable representation, failed page, nonphysical page, or unsupported geometry must remain unassessed/unsupported with a diagnostic.

**Invariants and trust boundaries.** A unique outcome has exactly one location; ambiguous has multiple distinct locations; other outcomes have none. Locations must belong to the selected source and exact parse artifact. Never treat a page-number hint as a match, and never promote a match to semantic correctness or acceptance.

**Errors and uncertainty.** Preserve repeated exact occurrences as ambiguous. Do not select first/closest occurrence. Missing quote, empty/failed parse, unavailable table/text representation, and unsupported normalization yield explicit not-matched or unassessed results with stable diagnostic codes, not exceptions that fabricate certainty.

**Expected files/dependencies.** `apps/api/app/verification/` matcher and exports; `apps/api/tests/test_evidence_matching.py` or established test organization; small updates to verification docs. No dependency changes expected.

**Exclusions.** No embeddings, fuzzy/semantic search, OCR, browser UI, persistence, acceptance policy, or external model call.

**Tests.** Exact unique text with offsets; duplicate quote ambiguity; mismatch; table-cell match; multiple evidence reference behavior; missing/failed/partial parse; invalid page; geometry available/unavailable; artifact/source mismatch remains rejected; deterministic repeated result.

**Validation and completion.** Focused verification/parser tests, API lint/format checks, then `make check`. Complete when all outcomes are deterministic, source/artifact-bound, covered by tests, and no outcome implies semantic validity. No database-specific validation unless persistence changes.

**Roadmap mapping.** Phase 6A “Implement deterministic source matching and evidence localization while preserving ambiguous and unmatched outcomes.”

**Commit guidance.** `feat(verification): match candidate evidence to source locations`; body states deterministic matching boundaries and uncertainty handling.

### 6A.2 Bounded semantic verification

**Context and rationale.** A located quote may still fail to support a candidate. The contracts already distinguish supported, contradicted, unsupported, insufficient-context, and unassessed statuses.

**Inspection.** Read candidate and normalized value contracts, the matcher from 6A.1, source match contracts, domain tagged values, and evaluation/normalization tests. Inventory what semantic claims can be checked from available candidate and evidence data without interpreting procurement law.

**Responsibilities and implementation.** Implement a small, explicit set of deterministic, versioned semantic rules for only claims whose meaning is mechanically decidable from the candidate structure and matched source text. Rule IDs and policy/implementation versions must be stable and recorded. Decisive results require a unique source match and rule identity. Unsupported claim types remain `UNSUPPORTED`; missing surrounding context remains `INSUFFICIENT_CONTEXT`; no applicable rule remains `UNASSESSED`. Keep matching independent from semantic outcomes.

**Invariants and trust boundaries.** No rule may claim general procurement-domain validity, legality, eligibility, or overall correctness. Semantic assessment is not user acceptance and cannot authorize authoritative writes. The assessment must be reproducible from exact input artifacts and versioned rules.

**Errors and uncertainty.** Contradictory or incomplete wording must not be guessed. Insufficient context and unsupported types are reviewable outcomes. Invalid contracts or corrupt source artifacts remain explicit failures/unavailable inputs rather than a negative semantic judgment.

**Expected files/dependencies.** `apps/api/app/verification/` rule module and public exports; focused semantic tests; verification contract documentation. No new dependency expected.

**Exclusions.** No additional LLM verification call, broad NLP, fuzzy matching, legal judgment, automatic rejection, acceptance, or persistence.

**Tests.** Each rule's positive, negative, boundary and no-match cases; unsupported candidate type; insufficient context; non-unique/unresolved source prevents decisive assessment; stable rule/version provenance; deterministic outputs.

**Validation and completion.** Focused verification tests and `make check`. Complete when all decisive outcomes are rule-bounded, versioned, reproducible and cannot be produced without resolved evidence; unsupported cases remain explicit.

**Roadmap mapping.** Phase 6A “Implement bounded semantic verification rules and distinguish supported, contradicted, unsupported, and insufficient-context claims.”

**Commit guidance.** `feat(verification): add bounded semantic assessment rules`; describe supported rule scope and non-authoritative outcomes.

### 6A.3 Explicit acceptance policies and human review

**Context and rationale.** Verification results do not decide whether a candidate may enter authoritative workflows. The domain already separates `ExtractedFact` from `AcceptedFact`, but the policy and decision transition are not implemented.

**Inspection.** Read `ExtractedFact`, `AcceptedFact`, `Requirement`, review issue models/repositories, verification outcomes, API schemas/security, and repository transaction conventions. Identify how reviewer identity is handled; no authenticated actor model is currently defined.

**Responsibilities and implementation.** Define a versioned acceptance policy that evaluates verification outcomes and candidate/domain constraints, returning eligibility or explicit review-required/rejected-for-policy status. Implement explicit human review decisions with decision, rationale, referenced candidate and verification version, timestamp, and reviewer attribution only to the extent supported by current trusted-local identity contracts. If no actor identity can be represented truthfully, record a clearly marked local/unattributed reviewer decision rather than inventing an identity. Acceptance must be a separate explicit operation; policy eligibility alone does not accept. Reuse accepted-fact/review issue domain patterns.

**Invariants and trust boundaries.** Only explicit decisions create accepted domain facts; source match alone is insufficient. Preserve every prior verification and review decision. Cross-tender references and candidate/verification mismatches are rejected. Unknown/conflicting/unsupported evidence requires review and cannot be auto-promoted.

**Errors and uncertainty.** Stale or mismatched verification versions, unavailable candidates, policy-ineligible candidates, missing required rationale, and conflicting decisions receive explicit errors or review outcomes. Do not overwrite prior decisions.

**Expected files/dependencies.** Verification policy/review service and domain contracts; targeted API only if required for trusted-local review; tests and docs. No dependency changes expected.

**Exclusions.** User accounts, authorization, frontend review UI, automatic acceptance, bulk decision tools, and jurisdiction-specific policy.

**Tests.** Eligibility matrix; policy versioning; match without semantic support cannot qualify; explicit accept/reject/review; stale evidence/verification; wrong tender; conflicting repeat decision; rationale and reviewer attribution semantics.

**Validation and completion.** Focused domain/service/API tests, `make check`; if persistence changes, isolated PostgreSQL integration and migration checks. Complete when eligibility and human decision are distinct and prior decisions remain auditable.

**Roadmap mapping.** Phase 6A “Establish explicit candidate acceptance policies and human review decisions.”

**Commit guidance.** `feat(verification): require explicit candidate review decisions`; body explains policy eligibility versus human acceptance.

### 6A.4 Versioned verification persistence and provenance

**Context and rationale.** Verification is currently computed read-only. Its outcomes, locations, execution versions, and decisions must be durable and traceable before 6B uses accepted candidates.

**Inspection.** Re-read the database best-practices skill; inspect `procurement.py`, repositories, migration head, Alembic environment, persistence docs, extraction/parse artifact repositories, existing PostgreSQL integration fixtures, and 6A.1–6A.3 contracts. Check exact locked SQLAlchemy/Alembic versions.

**Responsibilities and implementation.** Persist immutable, versioned verification executions tied by foreign keys/identity constraints to selected source, extraction run/artifact digest, candidate reference, and optional parse run/artifact digest. Persist match locations, semantic result/rule/policy/implementation provenance, and append-only review decisions. Reuse `EvidenceSpan` when its identity and quote/location contract exactly fits; otherwise add a narrow normalized or JSONB snapshot representation with documented validation and provenance. Keep candidate identity and source ownership relationally enforced. Add repositories that accept caller-owned sessions and validate domain models; caller owns transaction. Add trusted-local endpoints only where needed to invoke/read verification and explicit review actions, following current API enablement safeguards.

**Invariants and trust boundaries.** Writes must prove exact artifact and source identity; no implicit run selection. Verification and decision records are append-only through supported writes. No cross-tender/source links. A persisted verification does not itself create authoritative state; explicit acceptance remains required. Database constraints and repository checks complement, not replace, service validation.

**Errors and uncertainty.** Reject malformed/mismatched provenance, unsupported schema versions, duplicate conflicting decision IDs, and unavailable artifacts. Preserve non-decisive outcomes and diagnostics exactly; never convert storage failure to an unverified success.

**Expected files/dependencies.** Verification persistence model/repository, migration, API schemas/routes if needed, `docs/persistence.md` and verification docs, unit and PostgreSQL integration tests. No dependency changes expected.

**Exclusions.** Production authentication, public deployment, mutation/deletion of history, schema redesign beyond verification needs, and new infrastructure.

**Tests.** Domain round trips; repository append/retrieval and duplicate handling; FK ownership/cross-tender rejection; rollback atomicity; provenance mismatch; immutable history behavior; endpoint access disabled/enabled; real PostgreSQL migration and integration tests.

**Validation and completion.** Focused tests; `make check`; `make db-migrate`, Alembic drift check, and `make db-test` with isolated `tenderdiff_test`. Complete when verification and human decisions are retrievable with exact provenance and full test coverage of persistence boundaries.

**Roadmap mapping.** Phase 6A “Persist versioned verification results, source evidence, execution provenance, and review decisions.”

**Commit guidance.** `feat(verification): persist versioned assessments and review history`; body notes schema and API boundaries.

### Phase 6A architectural checkpoint

Before beginning 6B, inspect the final 6A diff and all persisted contracts. Confirm source identity, source match, semantic assessment, policy eligibility, human acceptance, and procurement-domain validity remain distinct; exact artifact selection is reproducible; unsupported cases remain reviewable; migrations and PostgreSQL integration checks pass; and no LLM-based verification was added. Record remaining limitations and the proposed 6B starting milestone. Stop at this boundary unless Phase 6B execution is explicitly authorized.

## Phase 6B — Amendment Reconciliation

Start only after the 6A checkpoint. Existing domain/persistence models are foundations. Confirm their actual current behavior and avoid rebuilding repositories or migrations already present.

### 6B.1 Reconciliation contracts, ordering, preconditions, and conflicts

**Context and rationale.** Models represent proposed operations, source order, snapshots and review issues, but the deterministic reconciliation contract and its invalid/conflicted outcomes are missing.

**Inspection.** Read all of `domain/models.py`, `SourceDocument`, `TenderState`, operation/change/review issue classes, persistence repository append semantics/docs, API errors, and existing tests.

**Responsibilities and implementation.** Define immutable reconciliation inputs/results with explicit baseline identity, ordered source documents, accepted original candidates, accepted amendment operations, prior state version, application preconditions, applied operation identities, unresolved issues, and document-coverage status. Define outcomes for applied, already applied, precondition failed, unresolved target/order, conflict, and unsupported operation. Ordering must use explicit unique amendment order; absent/gapped/contradictory history must not be guessed. Specify deterministic conflict identity and resolution contract, including the exact state/operation versions a decision resolves.

**Invariants and trust boundaries.** Contracts must distinguish proposed operations from accepted/applicable operations and applied changes. A run is reproducible from explicit inputs; no latest-state/artifact inference. Unknown order, target, or value remains unknown.

**Errors and uncertainty.** Invalid identity/tender lineage is an error; ambiguity, conflict and missing coverage are represented outcomes. Do not pick a winner from competing values.

**Expected files/dependencies.** `app/reconciliation/models.py`, exports, unit contract tests, domain docs. No schema or dependency change expected at this milestone.

**Exclusions.** Actual state mutation, persistence, APIs, UI, inferred ordering or semantic target matching.

**Tests.** Valid and invalid ordering; missing baseline; duplicate source/operation; unknown order; precondition identity/version mismatch; issue reference validity; deterministic serialization/versioning.

**Validation and completion.** Focused model tests and `make check`. Complete when the contract fully identifies input identities, expected states, and all non-success outcomes without implicit choices.

**Roadmap mapping.** Phase 6B “Define reconciliation contracts, amendment ordering rules, application preconditions, and conflict outcomes.”

**Commit guidance.** `feat(reconciliation): define ordered application contracts`; describe explicit inputs and unresolved outcomes.

### 6B.2 Authoritative baseline initialization

**Context and rationale.** Current state must begin from human-accepted original-document candidates; candidates and verified evidence remain non-authoritative until acceptance.

**Inspection.** Read acceptance decision service and persisted facts from 6A, `Tender`, `AcceptedFact`, `Requirement`, `TenderState`, state repositories, and baseline fixtures.

**Responsibilities and implementation.** Implement deterministic baseline construction from an explicit set of accepted original candidates and accepted facts. Assign stable requirement IDs once, preserve all required evidence lineage, record baseline coverage and unresolved original candidates, and produce the initial immutable state. Reject amendment candidates as baseline facts. Provide idempotent behavior keyed to exact accepted inputs or return a conflict if a different baseline already exists.

**Invariants and trust boundaries.** Never initialize from unaccepted extraction output. Accepted facts must belong to the tender and point to evidence from the selected original source. Conflicting original candidates are not arbitrarily collapsed. State version/as-of order are explicit and immutable.

**Errors and uncertainty.** Missing acceptance/evidence, multiple incompatible original values, absent original document, or unknown required fact stays unresolved or blocks baseline construction with a typed outcome.

**Expected files/dependencies.** Reconciliation service/baseline tests, small domain changes only if current contracts cannot represent coverage; persistence extension only if necessary. Reuse `TenderStateRepository.append()` and existing accepted-fact persistence.

**Exclusions.** Extraction, verification reruns, amendment application, UI, inferred defaults, wholesale model replacement.

**Tests.** Accepted baseline success; unaccepted candidate rejection; duplicate/idempotent baseline; conflicting accepted values; cross-source/tender evidence; missing coverage; stable IDs across deterministic replay.

**Validation and completion.** `make check`; isolated PostgreSQL tests/migration drift check if persistence changes. Complete when baseline is reproducible, evidence-backed, explicit about unknowns, and safely appendable.

**Roadmap mapping.** Phase 6B “Initialize authoritative tender state from accepted original-document candidates.”

**Commit guidance.** `feat(reconciliation): initialize state from accepted baseline`; body describes acceptance and evidence preconditions.

### 6B.3 Amendment operation and target resolution

**Context and rationale.** Extracted amendment proposals may identify no stable requirement or may point ambiguously. Existing update/remove targets are nullable for unresolved identity.

**Inspection.** Read amendment extraction schemas, normalized values, domain operation types, stable requirement/revision snapshots, review issue contracts, and verification/acceptance lineage.

**Responsibilities and implementation.** Convert explicitly accepted, verified amendment proposals into typed add/update/remove operations. Resolve targets only through deterministic supported identity rules based on stable IDs or explicit domain-approved keys. Record candidate target set and resolution rationale where ambiguity remains. Validate source document kind/order, evidence ownership, field/value types, and operation acceptance versions. Keep proposal distinct from application.

**Invariants and trust boundaries.** Never invent target IDs or use fuzzy/semantic matching. Null/unresolved target is preserved. Add operations create a new stable requirement identity only on accepted application; update/remove retain the target identity.

**Errors and uncertainty.** Zero targets, multiple targets, unsupported operation wording, contradictory evidence, and invalid source order become review issues/typed unresolved outcomes, not guessed operations.

**Expected files/dependencies.** Reconciliation operation mapping/service, review issue integration, unit tests and docs. Reuse existing `AmendmentOperation`, `AmendmentRepository`, `ReviewIssueRepository` unless demonstrated contract gaps require a focused migration.

**Exclusions.** Fuzzy matching, probabilistic/model interpretation, application, source text extraction, automatic resolution.

**Tests.** Add/update/remove conversion; stable and absent targets; zero/multiple target ambiguity; invalid evidence/source/tender; stale acceptance; unsupported operation; deterministic output.

**Validation and completion.** Focused tests and `make check`; PostgreSQL integration if persistence changes. Complete when operations have explicit evidence, order, acceptance lineage, and either validated target or unresolved status.

**Roadmap mapping.** Phase 6B “Resolve amendment operations and their targets while preserving ambiguous and unresolved targets.”

**Commit guidance.** `feat(reconciliation): resolve accepted amendment targets`; describe deterministic target contract.

### 6B.4 Sequential application and duplicate prevention

**Context and rationale.** Operations must be applied in a reproducible sequence while retaining unchanged requirements. Existing state snapshots and append transactions support historical state and applied-change IDs.

**Inspection.** Read current repositories and `TenderStateRepository.append()` implementation, relevant constraints/migrations, all reconciliation contracts/services, and transaction/error handling.

**Responsibilities and implementation.** Apply one explicitly ordered amendment at a time to the exact prior state version. Enforce operation-specific preconditions against the current state; preserve unchanged requirements/revisions and stable identities; create one immutable next snapshot and matching `ChangeRecord`s with from/to state IDs and evidence. Prevent reapplying any operation/amendment to an already advanced state, including retry/concurrent append cases, through transactional checks plus database uniqueness where justified. Keep transaction ownership in the service/API owner and reuse row locking.

**Invariants and trust boundaries.** No partial snapshot/change write. Each operation belongs to the selected amendment/tender, has accepted evidence, and has not been applied. No update/remove of absent target. Add cannot duplicate an existing stable target. Historical state and revisions are never overwritten.

**Errors and uncertainty.** Stale prior state, duplicate application, failed precondition, unresolved target, invalid order, and constraint race have distinct deterministic outcomes. Caller rollback leaves no partial records.

**Expected files/dependencies.** Reconciliation application service/repository integration; migrations only for justified idempotency constraint; PostgreSQL integration tests and docs. No new dependency.

**Exclusions.** Conflict resolution, UI, asynchronous workers, implicit catch-up or batch backfill.

**Tests.** Sequential add/update/remove; unchanged requirement retains same revision; duplicate/retry; out-of-order and stale version; operation preconditions; transaction rollback; concurrent same-order attempts; real PostgreSQL behavior.

**Validation and completion.** `make check`, `make db-migrate`, Alembic drift check and isolated `make db-test`. Complete when each accepted operation is applied at most once atomically and results are reproducible.

**Roadmap mapping.** Phase 6B “Apply amendments sequentially and reproducibly while preserving unaffected requirements and preventing duplicate application.”

**Commit guidance.** `feat(reconciliation): apply amendment operations atomically`; body covers sequencing, history preservation, and idempotency.

### 6B.5 Conflict detection and explicit resolution

**Context and rationale.** Multiple accepted claims or operations can conflict even with valid evidence. Existing review issue records can retain conflicts, but detection/resolution behavior is not implemented.

**Inspection.** Read accepted facts/requirements, operation application results, review issue persistence, state append transaction semantics, and current issue statuses.

**Responsibilities and implementation.** Detect deterministic conflicts before applying affected operations: same-target competing values, incompatible operations at a sequence boundary, duplicate add identity, contradictory accepted baseline, or explicit precondition mismatch. Persist/reuse `ReviewIssue` with exact source/evidence/operation/state references. Add explicit human resolution linked to the conflict version and selected permitted action. Reconcile after resolution as a new result/snapshot; retain the unresolved issue and prior state history.

**Invariants and trust boundaries.** Detection does not select a winner. Human resolution cannot alter source artifacts or erase prior decisions. Resolution is valid only for the exact conflict inputs and must not silently authorize unrelated operations.

**Errors and uncertainty.** Stale resolution, unsupported choice, conflict identity drift, missing evidence, or concurrent resolution remains unresolved or returns conflict; no last-write-wins.

**Expected files/dependencies.** Conflict detector/resolution service, review issue mapping/repository adjustments if needed, tests/docs; migrations only if existing issue schema cannot bind immutable resolution provenance.

**Exclusions.** Automatic priority rules, model judgment, UI, bulk resolution, mutation of prior snapshots.

**Tests.** Each conflict category, no-conflict control, issue provenance, resolution accepted/rejected/stale, repeated resolution, concurrent resolution, history preserved.

**Validation and completion.** `make check`; PostgreSQL integration/migration checks for storage changes. Complete when conflicts block affected applications until an explicit valid review decision and history remains queryable.

**Roadmap mapping.** Phase 6B “Detect reconciliation conflicts and support explicit human review and resolution.”

**Commit guidance.** `feat(reconciliation): preserve and resolve state conflicts`; body states no automatic winner selection.

### 6B.6 Current-state reconstruction, lineage, and coverage

**Context and rationale.** State must be reconstructed from baseline plus ordered accepted/applied operations, and omitted or unparseable documents limit claims about completeness.

**Inspection.** Read snapshot/revision/change schemas, parsers' `ParsingStatus` and OCR assessment, source document order, review issues, and operation outcomes.

**Responsibilities and implementation.** Provide deterministic replay/reconstruction over an explicit baseline and complete ordered source/operation set. Verify snapshot versions, applied IDs, source sequence, change chain, revision membership, and evidence lineage. Include current requirements, prior revisions, applied/unresolved changes, and per-document coverage limitations (failed/partial/no text/OCR required/unprocessed/unknown). Distinguish “not found” from “does not exist”; omissions never imply removal. Reuse immutable snapshots rather than adding a mutable current-value cache without measured need.

**Invariants and trust boundaries.** Replay must match stored snapshots or report integrity mismatch. Every change traces to an accepted operation and evidence. Unaffected requirements retain their revision identity. Incomplete document coverage prohibits completeness claims.

**Errors and uncertainty.** Missing operation, sequence gap, unsupported parser status, missing artifact, unresolved conflict, or snapshot mismatch is surfaced explicitly with affected scope.

**Expected files/dependencies.** Reconciliation replay/read service, coverage contract, tests and product/domain/persistence docs. Persistence changes only for missing necessary lineage; no cache dependency.

**Exclusions.** Phase 7 change summaries/actions, UI, heuristic completion claims, full-text search or OCR execution.

**Tests.** Golden replay across sequential fixtures; unchanged requirement lineage; removed requirement history; partial/missing documents; order gaps; unresolved changes; corrupt or mismatching snapshot; deterministic replay.

**Validation and completion.** `make check`; isolated PostgreSQL tests if reads/persistence change. Complete when reconstructed state/history is traceable and limitations make incomplete coverage explicit.

**Roadmap mapping.** Phase 6B “Reconstruct current tender state with traceable revision history, evidence lineage, unresolved changes, and explicit document coverage limitations.”

**Commit guidance.** `feat(reconciliation): reconstruct state with evidence coverage`; body describes replay and coverage semantics.

### 6B.7 Persistence and trusted-local APIs

**Context and rationale.** Existing APIs expose ingestion/parsing/extraction only. Integrate the verified acceptance and reconciliation services without bypassing their contracts.

**Inspection.** Read API router/config/security/boundaries/schemas, lifespan wiring, current database session dependencies, endpoint tests, all 6A/6B services, and Alembic head. Consult database best-practice and versioned official docs before persistence changes.

**Responsibilities and implementation.** Add narrowly scoped trusted-local endpoints to inspect verification outcomes, record explicit human decisions, initialize baseline, submit/resolve accepted amendment operations, apply the next ordered amendment, retrieve state/history/conflicts, and report coverage. API request schemas must require explicit immutable run/artifact IDs and expected state/version preconditions. Repositories remain session-bound and transactionless; endpoint/service owns one atomic logical write. Keep disabled-by-default local API boundary and typed error mapping. Reuse existing persistence structures and only migrate demonstrated gaps.

**Invariants and trust boundaries.** No public deployment/authentication implication. No implicit latest artifacts, current state inference during writes, unscoped tender references, or direct candidate-to-state promotion. Every mutation validates ownership, acceptance, order, and concurrency preconditions.

**Errors and uncertainty.** Preserve API distinctions among malformed input, missing artifacts, identity mismatch, unresolved review, conflict, stale state, and persistence failure. Do not leak filesystem paths, secrets, or raw internals.

**Expected files/dependencies.** `app/api/` schemas/routes/boundary wiring, application services, tests, docs/API documentation, migration only if necessary. No new dependency.

**Exclusions.** Frontend, auth/user management, public deployment, background processing, bulk jobs, Phase 7/8 functionality.

**Tests.** API disabled/enabled behavior; explicit IDs required; cross-tender rejection; decision/apply/retrieval flow; conflict/stale state responses; transaction rollback; no provider calls; local artifact boundaries.

**Validation and completion.** `make check`, migration/drift checks, isolated `make db-test`, plus browser validation only if user-facing UI is changed. Complete when end-to-end trusted-local calls preserve the same service invariants and error distinctions.

**Roadmap mapping.** Phase 6B “Integrate reconciliation persistence and trusted-local verification and reconciliation APIs.”

**Commit guidance.** `feat(api): expose trusted-local verification and reconciliation`; body documents explicit IDs, safety boundary, and API operations.

### 6B.8 Integrated workflow validation

**Context and rationale.** Unit correctness does not establish the complete source-to-current-state workflow or critical failure handling.

**Inspection.** Read all Phase 6 fixtures, services, API routes, persistence contracts, evaluation harness conventions, README commands, and known validation limitations.

**Responsibilities and implementation.** Add reproducible synthetic fixtures with one accepted original baseline and multiple explicitly ordered amendments, including add/update/remove, unaffected requirements, repeated application, target ambiguity, competing values, partial/missing document coverage, and explicit conflict resolution. Exercise source artifact identity through verification/acceptance into reconciliation and final state/history. Keep fixtures deterministic, offline and non-private; use existing PDF/test fixture utilities or direct immutable artifacts at the narrowest proper layer. Extend evaluation reporting only if required for focused full-workflow assertions, retaining prior artifacts.

**Invariants and trust boundaries.** No live model calls/external documents. Expected outputs must include unresolved outcomes and lineage, not only final values. The workflow may never silently resolve ambiguity or claim completeness when coverage is limited.

**Errors and uncertainty.** Critical failures remain explicit and the final state stays at the last valid snapshot. Record unsupported cases and test limitations.

**Expected files/dependencies.** `apps/api/tests/` integration workflow tests and deterministic fixtures, perhaps a focused evaluation fixture; documentation/roadmap updates. No dependency expected.

**Exclusions.** Broad benchmark expansion, real-world comparative extraction, Phase 7/9 features, production load testing, live providers.

**Tests.** End-to-end sequential workflow and critical failure cases using PostgreSQL where persistence is involved; deterministic replay and artifact hashes; prove no partial state after failures and full lineage for every applied change.

**Validation and completion.** Run focused offline workflow tests, full `make check`, `make db-migrate`, Alembic drift check and isolated `make db-test`. Complete only when all roadmap 6A/6B criteria are met, results are reproducible, docs are updated, and the architectural checkpoint has passed.

**Roadmap mapping.** Phase 6B “Validate the integrated workflow using reproducible sequential amendment fixtures and critical failure cases,” and closes only remaining 6A/6B items with evidence.

**Commit guidance.** `test(reconciliation): validate sequential amendment workflow`; body lists principal invariants and offline fixture coverage.

## Phase 6 completion boundary

After 6B.8, perform a goal-backward review against every Phase 6 roadmap criterion and `docs/product.md`. Update roadmap checkboxes only for verified criteria. Report remaining design questions and limitations; do not continue into Phase 7 or Phase 8 automatically. Do not commit or integrate without explicit authorization.

## Unresolved design questions to resolve before dependent implementation

The repository does not define supported jurisdictions/languages, exact reviewer identity/permissions, the policy threshold for automated eligibility, the set of claims with deterministic semantic rules, or how document coverage should treat unprocessed yet registered sources. Do not invent product-wide answers. For each, first determine whether the specific milestone can safely represent an explicit unknown/local-only behavior; if a material decision affects authoritative state or trust boundaries and requirements do not resolve it, stop and report the decision needed.
