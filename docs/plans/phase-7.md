# Phase 7 Implementation Plan — Analysis Engine

This plan translates the approved Phase 7 architecture into implementation milestones. Use it with `ROADMAP.md`, `AGENTS.md`, and `.agents/skills/milestone-development/SKILL.md`. It authorizes planning only; each implementation milestone still requires explicit user authorization. The Phase 7 roadmap checkboxes remain unchecked until their acceptance criteria and validation have passed.

## Approved architecture and boundaries

TenderDiff analysis is a deterministic, read-only consumer of authoritative tender state. It derives net changes between explicit snapshots and historical events from applied amendment operations. It does not extract documents, verify evidence, resolve targets, accept proposals, reconcile amendments, or alter tender state. Phase 6 remains authoritative for those actions. Phase 8 owns the product experience; Phase 9 owns comparative evaluation.

Analysis runs on demand and persists no analysis results. Its canonical findings support structured summaries and derived recommendations. Findings preserve operation, category, application status, semantic-change status, and materiality as independent dimensions. Materiality v1 is a versioned product classification of potential procurement relevance, not legal advice, vendor-specific impact, or confirmed business impact. No new LLM calls, vendor scoring, persistent task management, comprehensive historical review/coverage persistence, frontend work, or comparative evaluation are in Phase 7.

### Trust and data invariants

- Raw authoritative requirement values and source evidence remain intact. Extraction normalization is not promoted merely because a candidate or operation was accepted.
- Requirement acceptance, category approval, and normalized interpretation approval are distinct. Optional metadata authorization cannot satisfy or bypass requirement acceptance.
- Each approved metadata component is bound to its tender, exact persisted artifact and candidate/proposal path, digest, approved content, and effective authorizing decision. Reject stale, mismatched, or cross-tender references. Preserve existing tender locking and effective-decision authorization.
- Unsupported or unavailable category/normalized semantics are explicitly unknown. Legacy authoritative records remain unknown unless an already applicable approved contract supplies that metadata. Never backfill from unverified artifacts or reinterpret past decisions.
- Metadata-only correction is distinguishable from an obligation change. Updates explicitly choose category inheritance, correction, or unknown. Inheritance has provenance; proposal category is never copied automatically. A changed raw value needs newly authorized normalized semantics or explicit unknown. Removals retain prior revision metadata; unaffected requirements retain theirs.
- A confirmed accepted revision is not automatically a confirmed semantic difference. Equal scalar normalization cannot establish equality of the full obligation when raw text changes. No fuzzy matching, ad hoc text normalization, inferred date role, or new LLM interpretation.
- Findings retain source evidence, requirement revisions, applied operations/amendments, snapshot identities, and any review issue references they rely on. A proposal is not an applied change.
- Historical state-interval facts, current review/conflict observations, current coverage, unavailable historical uncertainty, and explicitly selected unresolved proposal artifacts remain distinct. Current observations are never represented as historical as-of facts. No latest extraction is selected implicitly, and an empty proposal collection does not establish that none exist.
- Fingerprints include every canonical input that affects their output. A fingerprint or version label never implies unavailable historical inputs can be reconstructed. Ordering and identities are deterministic.

## Materiality Policy v1

Policy identifier: `materiality-v1` (final stable identifier and reason-code literals are part of milestone 7.2/7.4 contracts). Outcomes are `material`, `non_material`, and `undetermined`. The policy consumes only explicitly approved category and normalized metadata; it does not infer category from names or prose.

| Approved category | Operation and semantic prerequisite | Outcome | Machine-readable reason family | Conservative fallback |
|---|---|---|---|---|
| `DATE` | Applied, evidence-backed add/remove, or a confirmed compatible typed date/datetime difference under the conservative date rule | Material | `date_requirement_added`, `date_requirement_removed`, `date_value_changed` | Undetermined if role, temporal kind, timezone, category approval, or semantic change is unknown. Sensitivity may produce false positives because the category alone does not establish that a date is a submission deadline. Never label it a deadline without authoritative support. |
| `ELIGIBILITY` | Applied evidence-backed add/remove; or confirmed compatible normalized difference | Material | `eligibility_requirement_added`, `eligibility_requirement_removed`, `eligibility_value_changed` | Undetermined for raw-only differences, unsupported/unknown values, or missing category approval. |
| `MANDATORY_REQUIREMENT` | Applied evidence-backed add/remove; or confirmed compatible normalized difference | Material | `mandatory_requirement_added`, `mandatory_requirement_removed`, `mandatory_requirement_value_changed` | Undetermined unless semantic change and prerequisites are supported. |
| `SUBMISSION_DOCUMENT` | Applied evidence-backed add/remove; or confirmed compatible normalized difference | Material | `submission_document_added`, `submission_document_removed`, `submission_document_value_changed` | Undetermined if obligation equivalence/change is not established. |
| `SUBMISSION_INSTRUCTION` | Applied evidence-backed add/remove; or confirmed compatible normalized difference | Material | `submission_instruction_added`, `submission_instruction_removed`, `submission_instruction_value_changed` | Undetermined; do not infer deadlines, format mandates, or submission readiness. |
| `EVALUATION_CRITERION` | Applied evidence-backed add/remove; or confirmed compatible normalized difference | Material | `evaluation_criterion_added`, `evaluation_criterion_removed`, `evaluation_criterion_value_changed` | Undetermined when a raw-only change might alter criteria or scoring semantics. |
| `FINANCIAL_REQUIREMENT` | Applied evidence-backed add/remove; or confirmed compatible normalized money/decimal/quantity difference with required unit, currency, and operator | Material | `financial_requirement_added`, `financial_requirement_removed`, `financial_requirement_value_changed` | Undetermined for incompatible/missing units, currency, operator, raw-only differences, or unsupported normalization. No currency conversion or inferred threshold. |
| `INSURANCE_REQUIREMENT` | Applied evidence-backed add/remove; or confirmed compatible normalized difference with currency/unit/operator and temporal semantics where applicable | Material | `insurance_requirement_added`, `insurance_requirement_removed`, `insurance_requirement_value_changed` | Undetermined if applicability/timing/exception semantics are not established. Equal limits do not prove equal obligations. |
| `BONDING_REQUIREMENT` | Applied evidence-backed add/remove; or confirmed compatible normalized difference with currency/unit/operator | Material | `bonding_requirement_added`, `bonding_requirement_removed`, `bonding_requirement_value_changed` | Undetermined for unsupported or incomplete semantics. |
| `TENDER_METADATA` | Any operation/value difference | Undetermined | `tender_metadata_scope_unsupported` | Undetermined; this policy does not classify general tender metadata as an obligation. |
| `AMENDMENT_INSTRUCTION` | Any operation/value difference | Undetermined | `amendment_instruction_scope_unsupported` | Undetermined; instructions are not themselves accepted obligation changes. |
| `OTHER_REQUIREMENT` | Any operation/value difference | Undetermined | `category_scope_unsupported` | Undetermined; do not infer substantive category. |

Common rules apply to every row:

1. Only applied operations can produce confirmed change findings. Unresolved proposals are separate unresolved items and never findings of applied change.
2. An identical raw value plus identical relevant approved metadata yields no net value change. Historical applied revision events remain visible, including reversals and same-value revisions when the authoritative history records them.
3. A compatible normalized difference proves only the structured difference represented by the approved normalized contract. Classification is material only where the table permits it and evidence, category authorization, operation, and policy prerequisites are satisfied.
4. Equal normalized values plus different raw requirement text yield semantic status `undetermined`, unless an independently authorized contract establishes complete relevant semantic equivalence. No such semantic equivalence is inferred by this policy. Therefore `non_material` is reserved for cases with sufficient explicit evidence of no relevant obligation difference; it is not the fallback for unknown.
5. A metadata-only change produces a metadata revision event, not a confirmed procurement-obligation change. Store-value difference, semantic-change status, operation, and materiality remain separately reportable.
6. Missing/incompatible type, unit, currency, operator, temporal kind/timezone, category authorization, evidence, or required history yields `undetermined` with a stable reason code. Do not silently coerce.

The DATE rule is intentionally sensitivity-oriented and may over-classify non-deadline dates as potentially material. Phase 9 must measure false positives and false negatives by category and rule code.

## Milestones

### 7.0 — Architecture and policy documentation

**Objective and scope.** Establish this plan as the approved contract: trust boundaries, metadata authorization, comparison behavior, materiality v1, historical/current semantics, and risk-based workflow. Make no product change.

**Dependencies/contracts.** Approved Architectural Decision Report and the Phase 7 directions in this plan; actual category/value contracts in `apps/api/app/extraction/models.py` and `apps/api/app/domain/models.py`.

**Files.** `docs/plans/phase-7.md`; `ROADMAP.md` is referenced for mapping but its Phase 7 checkboxes remain unchanged.

**Validation and completion.** Independent plan review confirms all approved requirements and safeguards are represented, actual enum values are used, and no unapproved policy is introduced. Complete when this plan is reviewed and accepted. Suggested commit: `docs(phase-7): finalize analysis engine plan`.

**Roadmap mapping.** Preparatory specification for all four Phase 7 items; it completes none and leaves every checkbox open.

### 7.1 — Accepted procurement metadata preservation

**Objective and scope.** Add the narrow optional, revision-level contract for explicitly authorized category and normalized semantics, while retaining raw `ProcurementValue`, evidence lineage, and Phase 6 acceptance/reconciliation behavior. Carry metadata through accepted baseline creation, accepted amendment operation, application, revision/snapshot persistence, and deterministic replay. Metadata fields include category, normalized semantics, normalization version/status, authorization provenance, and explicit unknown/inheritance decisions as needed by the contract.

**Dependencies and existing contracts.** Existing candidate category and `normalize_value` output (`app/extraction/models.py`, `app/extraction/normalization.py`); verification/semantic and acceptance contracts (`app/verification/`); `OriginalCandidateAcceptance`, `AmendmentAuthorization`, accepted operation fingerprints and replay (`app/reconciliation/models.py`, `operations.py`); baseline/application/reconstruction services; `Requirement`, `RequirementRevision`, `AmendmentOperationRecord`, `ChangeRecordORM`, `AmendmentAcceptanceRecord` and revision evidence persistence. Existing tender lock/effective decision checks are prerequisites and must be reused.

**Expected files/modules.** Domain metadata/authorization models; verification decision or narrowly scoped metadata approval contracts; `app/reconciliation/baseline.py`, `operations.py`, `application.py`, `reconstruction.py` and corresponding repositories; `app/db/models/procurement.py`; a new Alembic migration; migrations/schema tests; baseline, operations, replay, PostgreSQL persistence and API regression tests only where callers change. No generic metadata framework or new normalization pipeline.

**Approved invariants/non-goals.** All trust/data invariants above apply. Requirement acceptance remains prerequisite and independent. Human approval is not machine verification. Category and normalized approvals are independent, artifact/content/digest/decision-bound, effective, tender-scoped and stale-safe. Additions can carry separately approved values. Updates must explicitly inherit/correct/leave category unknown; normalized semantics must be newly authorized for changed raw text or unknown. Inheritance has revision provenance. Removals retain old metadata; unaffected requirements preserve it. Legacy payloads and operation version 1 preserve meaning; legacy metadata is unknown; existing facts, decisions, fingerprints, and snapshot identities do not change. New metadata-bearing identity/fingerprint versions bind all semantic content; replay supports both versions. No backfill or retrospective reinterpretation.

**Risks and feasibility checks.** High risk: separate approval references without weakening current authorization, preserving old fingerprint bytes/identities, and ensuring operation and replay contracts can evolve without rewriting history. Before schema decisions, inspect current Alembic head and repository encoding; prove old canonical payloads still validate/replay unchanged; prove all authorization refs resolve to same tender/artifact/digest/content/effective decision. Choose the smallest nullable revision/operation persistence representation consistent with current conventions. A migration must add optional fields without rewriting existing values; existing rows decode as unknown. Existing facts, decisions, fingerprints, and snapshot identities remain unchanged. New metadata-bearing identities/fingerprints use an explicit version and bind all authorized semantic content. A downgrade must not silently discard populated approved metadata; define rollback as forward-compatible or permit destructive downgrade only before metadata-bearing records exist or after an explicit data-preserving recovery plan. Any need to mutate prior fingerprints, infer legacy metadata, reinterpret old acceptance, weaken effective decision/tender locks, or redesign raw-value acceptance is a stop/escalation condition.

**Validation gates.** Unit/contract tests for independent requirement/category/normalized approvals; artifact, digest, content, decision, tender, and stale authorization mismatch rejection; legacy unknown; explicit unknown; category inheritance with provenance/correction/unknown; no proposal category auto-copy; stale normalized value rejection on raw update; metadata-only revisions; removals/unaffected requirements; legacy and metadata-bearing fingerprints/replay; effective-decision authorization. Migration upgrade/downgrade and drift checks according to project migration policy. **Early isolated real-PostgreSQL integration gate before downstream milestones:** migration, accepted baseline creation, amendment approval/application, stored revision/snapshot, reconstruction/replay for both legacy and new operations, duplicate/atomicity behavior, and authorization constraints. No Phase 7 analysis classification should begin until this gate passes.

**Completion criteria.** Existing records/replay retain established identities and meaning; newly accepted metadata is explicit, independently authorized, persisted on exact revisions, and reproducible; all gates pass against real PostgreSQL. Suggested commit: `feat(reconciliation): preserve approved requirement metadata`.

**Roadmap mapping.** Prerequisite for all four Phase 7 items; it preserves authorized inputs but completes none. Do not check any roadmap item at this milestone.

### 7.2 — Analysis contracts and comparison semantics

**Objective and scope.** Define versioned analysis inputs, findings, comparison statuses, uncertainty/coverage shape, materiality result, stable reason codes, action and summary references, selectors, and canonical ordering/fingerprint rules. Define conservative typed comparison over existing `ProcurementValue` plus separately approved normalized metadata; do not replace or expand raw value acceptance.

**Dependencies/contracts.** 7.1 metadata contract; domain `ProcurementValue`, `ChangeRecord`, `TenderState`, `ReviewIssue`, reconstruction `RequirementRevision` and coverage contracts; existing `ProcurementCategory` values.

**Expected files/modules.** New `apps/api/app/analysis/` domain contracts, comparison/policy version identifiers and focused unit tests; minimal serialization contract tests. Keep domain independent of SQLAlchemy/FastAPI.

**Invariants/non-goals.** Comparison distinguishes stored representation difference from semantic difference. Compare compatible typed values exactly with decimal precision; require compatible units, currencies, operators, temporal kind/timezone; no conversion, fuzzy matching, raw-text normalization, or role inference. Changed raw text with equal normalized scalar is undetermined unless complete equivalence is independently authorized. Unknown stays explicit. Stable identities/order and versioned canonical contracts. No analyzer persistence or API implementation here.

**Risks/feasibility.** Determine whether the existing date-only `DateValue` and candidate normalized date/datetime types encode temporal/timezone distinctions needed for safe equality. Unsupported precision or semantics returns undetermined; do not widen normalization pipeline. Ensure contract fingerprints include all canonical semantic inputs but exclude transient timing/logging metadata.

**Validation gates.** Unit contract/comparison tests for every value variant, exact decimal precision, compatible/incompatible units and currencies, operator mismatch, date vs datetime, timezone mismatch/unknown, identical values, equal scalar/different raw obligation, unsupported/absent/unknown values, metadata-only revision, deterministic serialization/order/fingerprint, schema evolution and policy version.

**Completion criteria.** Analysis contracts express all independent dimensions and conservative outcomes; tests demonstrate that unknown/unsupported inputs cannot become semantic equivalence. Suggested commit: `feat(analysis): define findings and comparison contracts`.

**Roadmap mapping.** “Identify and classify material changes”; no checkbox until integrated engine is complete.

### 7.3 — Consistent analysis context and change detection

**Objective and scope.** Assemble an explicit baseline-to-target context, reconstruct through existing Phase 6 services/repositories, and derive net state differences plus individual applied amendment events. Preserve additions, removals, reversals, intermediate events, same-value revisions, and unaffected requirements. Return explicit missing/invalid/broken-history outcomes.

**Dependencies/contracts.** 7.1 persistence and 7.2 analysis contracts; `StateReference`, `reconstruct_state`, `changes_by_requirement_source`, persisted snapshots/change records, existing session/repository patterns. Milestones 7.4–7.6 depend on successful completion of 7.3's real-PostgreSQL consistent-read gate; do not begin downstream classification, summaries, or actions until it passes.

**Expected files/modules.** `apps/api/app/analysis/context.py`, `changes.py` or equivalent narrow modules; repository query additions only when necessary; unit and PostgreSQL integration tests. Reuse reconciliation reconstruction; do not implement another replay/reconciliation path.

**Invariants/non-goals.** Explicit tender, baseline, and target selectors; baseline is not inferred from “first/latest” without explicit selection. Validate same tender, ordered range and complete change chain. Net comparison is independent of event stream; amendment history reports each applied event and reversal. No proposals are called applied. Unaffected requirement identities/revisions persist. Historical fact interval is separate from current observations.

**Risks/feasibility.** Verify existing repository can load complete and internally consistent revision/change/evidence history for the selected states; reject broken or missing links. Define whether selecting endpoints alone yields a contiguous interval or requires every state version and operation evidence. Do not claim reproducibility for unavailable inputs. Deterministic ordering must not rely on database row order.

**Validation gates.** Unit tests for net vs event stream, add-update-remove, reversals, intermediate change later reversed, unchanged requirements, same value revision, explicit range boundaries, missing baseline, invalid range, cross-tender refs, broken history and stable order. **Mandatory completion gate before 7.4–7.6:** an isolated real-PostgreSQL concurrency integration test must overlap consistent analysis context assembly with supported amendment application and review-decision writes. Assert analysis observes a coherent committed snapshot, never mixed/partial state, preserves reconstruction invariants, and labels current observations from that snapshot. Cover writes committed before first read and after snapshot establishment. Use existing write services and actual repository assembly; mocks or runtime session inspection do not satisfy this gate.

**Completion criteria.** For a selected interval, context and both change views are reproducible, traceable and reject incomplete authoritative history; the mandatory PostgreSQL concurrency test passes before downstream classification, summary, or action work begins. Suggested commit: `feat(analysis): assemble state history and detect changes`.

**Roadmap mapping.** “Identify and classify material changes” and “Preserve uncertainty, unresolved changes, and evidence references in analysis outputs” (historical and coverage inputs only).

### 7.4 — Materiality, evidence, and uncertainty

**Objective and scope.** Apply `materiality-v1` to canonical findings and attach authoritative evidence lineage, uncertainty, current coverage/review observations, and explicit unresolved proposal artifacts when selected by identity.

**Dependencies/contracts.** 7.2 findings/comparison statuses, 7.3 context/events, 7.1 authorized category/normalization and persisted revision provenance; Phase 6 evidence, review issues, conflict and coverage contracts.

**Expected files/modules.** `apps/api/app/analysis/materiality.py`, `provenance.py` or uncertainty assembly, rule table/reason-code tests, persistence query additions if required. No new storage for analysis results or historical uncertainty.

**Invariants/non-goals.** Use exact policy table in this plan and version it. Keep operation, category, application, semantic status, and materiality orthogonal. Findings require applied event and evidence/revision references. Raw-only semantic ambiguity is undetermined. Current review/conflict and coverage observations are labeled current, never historical. Unavailable history differs from empty; known incomplete coverage differs from unknown coverage. Explicit proposal identity only; no latest-run selection. Unresolved proposal remains distinct from finding. No legal/vendor assessment.

**Risks/feasibility.** Verify each emitted finding can resolve source evidence and amendment/revision lineage from authoritative persistence. Historical review/coverage is not comprehensively stored; report it unavailable for past as-of times. Current observations may change between runs and belong in a separate reproducibility partition. DATE sensitivity trade-off must remain documented.

**Validation gates.** Unit tests for every policy row and fallback, per-category reason codes, versioning, unknown/missing prerequisites, unresolved proposals, missing evidence, metadata-only correction, equal scalar/raw text mismatch, evidence identity lineage, current vs historical issue/coverage, empty vs unavailable vs known incomplete, and explicit artifact selection. Real PostgreSQL tests for lineage joins and current observation assembly.

**Completion criteria.** Every finding has explainable rule result and traceable authoritative lineage; every limitation remains explicit and no unverified proposal is promoted. Suggested commit: `feat(analysis): classify findings and preserve uncertainty`.

**Roadmap mapping.** “Identify and classify material changes”; “Preserve uncertainty, unresolved changes, and evidence references in analysis outputs.”

### 7.5 — Evidence-backed summaries and derived actions

**Objective and scope.** Produce deterministic structured summaries and action recommendations exclusively from canonical findings and explicit review issues. Keep historical recommendations distinct from current review recommendations.

**Dependencies/contracts.** 7.2 summary/action contracts and 7.3–7.4 findings, evidence, issues and observation scopes.

**Expected files/modules.** `apps/api/app/analysis/summaries.py`, `actions.py`, stable templates/reason codes, unit tests; no UI.

**Invariants/non-goals.** Summary counts, language, and evidence references derive from the same finding set. No unsupported factual claim or completeness claim. Recommendations cite finding(s) or issue(s), state their historical/current scope, and are not obligations. Do not present superseded historical actions as current requirements. No assumptions about vendor eligibility, compliance, insurance coverage, readiness; no task persistence or assignment/workflow state.

**Risks/feasibility.** Ensure each template handles undetermined materiality and partial/unknown coverage without implying “no change.” Confirm action lifecycle semantics do not accidentally make historical actions current.

**Validation gates.** Golden deterministic output tests for counts/references, zero findings with incomplete/unknown coverage, material and undetermined findings, unresolved issue recommendation, historical/current scopes, superseded recommendation, stable order, and prevention of orphan action/summary references.

**Completion criteria.** Outputs are deterministic, traceable and accurately scoped; zero findings never imply absence of change if coverage/history is incomplete. Suggested commit: `feat(analysis): derive evidence-backed summaries and actions`.

**Roadmap mapping.** “Generate evidence-backed change summaries”; “Derive actionable change items”; “Preserve uncertainty, unresolved changes, and evidence references in analysis outputs.”

### 7.6 — Analysis orchestration and trusted-local API

**Objective and scope.** Expose a minimal read-only API using explicit baseline/target selectors and a single coherent analysis context. Use PostgreSQL `REPEATABLE READ READ ONLY`, set transaction characteristics before the first query, and keep transaction ownership in endpoint/service boundary consistent with existing API patterns.

**Dependencies/contracts.** 7.1–7.5; existing trusted-local API/error/session conventions in `app/api/reconciliation.py`, `app/api/schemas.py`, `app/db/session.py`, `app/main.py`.

**Expected files/modules.** Analysis orchestration/service; `apps/api/app/api/analysis.py` and focused request/response schemas/router registration; PostgreSQL integration/API tests; API documentation if route docs are maintained. No public-production authentication or frontend.

**Invariants/non-goals.** Transaction characteristics established before any repository read. Analysis transaction is read-only and does not persist results. Validate explicit tender/baseline/target, reject invalid ranges and broken reconstruction, distinguish missing baseline from no findings, and return explicit current coverage/history uncertainty. Errors are sanitized and consistent with API conventions. Do not claim that in-process SQLAlchemy lifecycle checks prove database concurrency correctness.

**Risks/feasibility checks.** Confirm dependency-pinned SQLAlchemy session lifecycle permits setting isolation/read-only before autobegin; verify with the actual PostgreSQL driver/server. Do not issue `SET TRANSACTION` after an implicit query. Establish whether supported amendment/review write transactions lock the same records and whether snapshots isolate their changes. A snapshot must contain a coherent committed view even if writes overlap; exact serialization expectations are tested at PostgreSQL boundary.

**Mandatory early concurrency integration test.** On isolated real PostgreSQL, coordinate two connections so read-only context assembly overlaps a supported amendment application and a supported review decision write. Assert the result corresponds to a coherent database snapshot, contains no mixed/partial amendment state, preserves reconstruction invariants and reports current observations from that same read snapshot. Also cover a write committed before the first read and one committed after snapshot establishment. Use supported write services; no ad hoc reconciliation implementation. This validates database-level behavior; runtime session inspection alone is insufficient.

**Validation gates.** Unit service tests; API-level concurrency regression coverage through the analysis endpoint for explicit selectors and coherent results while supported amendment/review writes overlap; API tests for missing baseline, invalid range, broken history, unknown/incomplete coverage, unavailable historical uncertainty, unresolved proposal identity and sanitized errors; real PostgreSQL migration + read-only transaction setup + concurrency integration; `make check`, migration drift and focused DB suite per repository commands. 7.6 retains endpoint-level concurrency coverage but does not defer or replace the mandatory 7.3 repository/context consistency gate.

**Completion criteria.** Trusted-local clients can request deterministic analysis for explicit state ranges; coherent snapshot consistency and errors are proven against PostgreSQL; no analysis result persistence is introduced. Suggested commit: `feat(api): expose trusted-local tender analysis`.

**Roadmap mapping.** Integrates all four Phase 7 items. Do not mark any item complete before phase-level review.

### Final — Phase-level integration review

**Objective and scope.** Independently review cross-milestone contracts and end-to-end workflow from accepted metadata and persisted state through net/history findings, evidence, coverage, summaries/actions, API response and replay. Compare implementation with this plan and current ROADMAP; leave all roadmap work unchecked if acceptance or validation is incomplete.

**Workflow.** Main session orchestrates. Use `milestone_planner` read-only for integration analysis and `milestone_reviewer` independently for final review; do not use the implementer for review. Review should cover metadata authorization/backward compatibility/replay, operation and semantic comparison, policy reason codes, evidence attribution, current/historical scope, transaction consistency, API error behavior, deterministic fingerprints/order, and Phase 8/9 compatibility.

**Risk, adaptive repair and recovery.** Treat metadata authorization, fingerprints/replay, PostgreSQL snapshot consistency, and evidence lineage as high-risk boundaries. Reproduce issues at the real boundary, fix only within approved scope, and re-review. Each milestone has a normal budget of two substantive repair rounds; rounds three/four require planner reassessment and documented evidence/progress; four is the autonomous hard limit. Phase integration has a shared four-round budget across all findings and review restarts. Each integration corrective attempt also counts against the cumulative budget of every affected milestone; neither count resets when findings are renamed, new findings appear, or review restarts. Stop for unresolved policy/trust changes, unavailable mandatory PostgreSQL checks, repeated failure without new evidence, or an exceeded budget. Preserve the last validated checkpoint and working changes; on interruption re-inspect branch/status/history, roadmap, plan, findings, actual validations, and cumulative budgets before continuing. No automatic commit or implementation authorization is implied.

**Validation and completion.** Full relevant checks (`make check`, migration/drift validation, isolated real PostgreSQL integration including concurrency and replay), independent phase review, and end-to-end API regression pass. Complete only when all four Phase 7 roadmap items meet their acceptance criteria, all blocking findings are resolved, and limitations are explicit. Suggested commit: `test(analysis): verify phase integration contracts` (implementation/review checkpoint guidance only).

**Roadmap mapping.** All four Phase 7 items; update `ROADMAP.md` only alongside completed, validated implementation, not during planning.

## Proposed `docs/plans/phase-7.md` use

This file is the single Phase 7 implementation specification. It defines approved product policy, metadata authorization and legacy compatibility, historical/current semantics, atomic milestones, validation gates, escalation and review workflow. It intentionally does not change `ROADMAP.md`; the four existing Phase 7 entries remain open. Per milestone, executor handoffs should record files changed, deviations, tests/commands and actual outcomes, skipped checks, remaining uncertainty, review findings, and repair-round count. The orchestrator independently verifies high-risk integration boundaries and owns roadmap status and any explicitly authorized Git checkpoint.
