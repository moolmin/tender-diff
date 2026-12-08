# Roadmap

TenderDiff is developed incrementally, with an emphasis on reliable procurement intelligence, verifiable evidence, and a refined product experience.

## v0.1.0 — Initial Release

### Phase 0 — Project Foundation

- [x] Initialize repository
- [x] Set up frontend and backend applications
- [x] Establish development tooling
- [x] Add repository-level agent instructions

### Phase 1 — Development Infrastructure

- [x] Verify dependency lockfiles
- [x] Validate local development commands
- [x] Configure GitHub Actions
- [x] Establish automated quality checks

### Phase 2 — Product Design

- [x] Define product scope and target users
- [x] Define core user flows
- [x] Establish information architecture
- [x] Define visual direction and design guidelines

### Phase 3 — Design System

- [x] Configure Tailwind CSS v4
- [x] Initialize shadcn/ui
- [x] Establish lavender brand and semantic design tokens
- [x] Configure typography and icons
- [x] Implement application shell
- [x] Establish reusable UI patterns
- [x] Refine the inset shell hierarchy and codify responsive design rules
- [x] Validate the shell in a browser at desktop and mobile viewports

### Phase 4 — Domain & Persistence

- [x] Define tender domain models
- [x] Configure PostgreSQL
- [x] Establish database migrations and the initial procurement schema
- [x] Implement domain-oriented persistence repositories and transactional integrity boundaries
- [x] Create initial procurement fixtures for repository integration tests

### Phase 5 — Document Intelligence

TenderDiff is model-first and evaluation-driven: prefer native model capabilities when they meet product requirements, and add preprocessing or AI infrastructure only when evaluation shows a measurable benefit. Keep model-dependent components replaceable behind narrow, typed interfaces. Extraction is probabilistic; verification and reconciliation are deterministic. Model-generated claims and evidence references are unverified candidates. Preserve immutable source documents, independent evidence references, evidence lineage, and reproducible execution history so procurement state remains auditable without infrastructure tied to temporary model limitations.

Parsed artifacts remain an independent input and verification resource. They support evidence localization and independent source checks, PDF highlighting, coverage assessment, reproducibility, and alternative extraction inputs; parsed content need not be supplied to every model request. Native PDF is the provisional extraction default based on architectural simplicity and a limited synthetic comparison; this does not establish real-world superiority and can be revised after reviewed real-world evaluation.

#### Phase 5A — Document Ingestion & Parsing

- [x] Implement immutable local blob storage
- [x] Validate PDF documents and register logical source documents
- [x] Extract page-level document content
- [x] Preserve structured table content and detect probable OCR requirements
- [x] Persist versioned document parsing results
- [x] Expose document ingestion and parsing endpoints for trusted local development

OCR requirement detection is an assessment only; OCR execution is not implemented.

#### Phase 5B — Procurement Information Extraction

- [x] Define structured extraction contracts and candidate evidence references
- [x] Integrate a replaceable LLM provider with structured output support
- [x] Establish synthetic annotated extraction examples and a reproducible offline evaluation harness
- [x] Compare native PDF extraction with parsed-document input on the synthetic regression cohort using comparable contracts, instructions, and metrics; record per-case results and execution metadata
- [x] Implement a native-PDF-default application extraction service with versioned prompts, while retaining explicit parsed-document evaluation support
- [x] Normalize procurement requirements while preserving original values and uncertainty
- [x] Persist versioned extraction results and execution metadata
- [x] Expose trusted-local procurement extraction endpoints

The synthetic comparison milestone is complete. The implementation milestone establishes native PDF as a provisional default based on architectural simplicity and limited synthetic evidence; it does not claim real-world superiority. Authoritative evidence verification, amendment reconciliation, the complete evaluation API, and the Experiments UI are deferred to later phases.

### Phase 6 — Evidence Verification & Amendment Reconciliation

See the [Phase 6 execution plan](docs/plans/phase-6.md) for implementation-ready milestone specifications and execution boundaries.

Treat extraction outputs as unverified candidates. Independently resolve and match source evidence, assess semantic support within explicitly supported verification rules, and require an explicit acceptance decision before candidates can enter authoritative domain workflows.

Source matching establishes that evidence exists at a traceable location; it does not establish semantic correctness, procurement-domain validity, or eligibility for amendment application. Preserve uncertainty and unsupported verification cases for human review rather than silently accepting or rejecting them.

Reconstruct tender state from accepted baseline requirements and explicitly ordered amendment operations. Preserve unaffected requirements, historical revisions, evidence lineage, unresolved conflicts, and known limitations in document coverage.

#### Phase 6A — Evidence Verification

- [x] Define versioned evidence verification contracts, outcomes, and trust boundaries
- [x] Resolve candidate evidence references against immutable source documents and specific parsing artifacts
- [x] Implement deterministic source matching and evidence localization while preserving ambiguous and unmatched outcomes
- [x] Implement bounded semantic verification rules and distinguish supported, contradicted, unsupported, and insufficient-context claims
- [x] Establish explicit candidate acceptance policies and human review decisions
- [x] Persist versioned verification results, source evidence, execution provenance, and review decisions

#### Phase 6B — Amendment Reconciliation

- [x] Define reconciliation contracts, amendment ordering rules, application preconditions, and conflict outcomes
- [x] Initialize authoritative tender state from accepted original-document candidates
- [x] Resolve amendment operations and their targets while preserving ambiguous and unresolved targets
- [x] Apply amendments sequentially and reproducibly while preserving unaffected requirements and preventing duplicate application
- [x] Detect reconciliation conflicts and support explicit human review and resolution
- [x] Reconstruct current tender state with traceable revision history, evidence lineage, unresolved changes, and explicit document coverage limitations
- [x] Integrate reconciliation persistence and trusted-local verification and reconciliation APIs
- [x] Validate the integrated workflow using reproducible sequential amendment fixtures and critical failure cases

Keep verification and reconciliation deterministic within supported rules and explicit review decisions. Do not introduce additional LLM-based verification, fuzzy matching, or infrastructure without a demonstrated requirement.

### Phase 7 — Analysis Engine

Derive change intelligence from authoritative tender state, accepted amendment operations, and traceable evidence lineage. Distinguish confirmed changes from unresolved proposals and conflicts. Treat summaries and action items as derived outputs, not authoritative procurement facts.

- [x] Identify and classify material changes
- [x] Generate evidence-backed change summaries
- [x] Derive actionable change items
- [x] Preserve uncertainty, unresolved changes, and evidence references in analysis outputs

### Phase 8 — Product Experience

See the [Phase 8 implementation plan](docs/plans/phase-8.md) for the approved architecture, integration gaps, and milestone specifications.

Build a persistent tender workspace over the trusted-local APIs. The backend remains authoritative for verification, reconciliation, tender state, fingerprints, and analysis; the frontend presents extraction candidates, verification outcomes, review decisions, proposed and applied changes, and derived analysis as distinct concepts and never reconstructs state. Milestones: 8.1 tender management and workspace shell; 8.2 document registration and processing; 8.3 verification outcomes and evidence inspector; 8.4 original review, conflicts, and baseline; 8.5 current state and revision history; 8.6 amendment reconciliation; 8.7 changes and analysis; 8.8 workspace overview and product validation. Accepted milestones: 8.1, 8.2 (the source PDF contract, G3, shipped), 8.3 (evidence lookup, G2, and verification execution listing, G4, shipped), 8.4 (original-document review decisions, baseline conflicts, unresolved issues, unknown coverage, and one-shot baseline establishment over the existing contracts), 8.5 (current state, read-only revision history, and persisted evidence inspection through G2), and 8.6 (amendment reconciliation with explicit supersession and application; server-owned fingerprints, G5, and the amendment-blockers read shipped. A blocking duplicate-application defect after uncertain outcomes, found after the first 8.6 commit, was fixed in a human-authorized fifth repair round. A separately authorized integrity follow-up closed the remaining gap where a new decision ID could apply an already-applied proposal again: apply now enforces a logical proposal identity under its lock, refuses a different extraction run of an amendment with applications as ambiguous, and a read-only application-status endpoint drives the reconciliation UI), and 8.7 (applied changes and derived analysis for an explicit, URL-owned snapshot pair over the existing read-only analysis contract, with evidence-linked findings, labelled derived summaries and actions, and shared persisted-evidence inspection). 8.8 (accepted in three authorized stages: Stage A completed amendment reject/defer (D-B), explicit category approval over the existing metadata contracts (D-C), an effective-decision read, the application-identity digest guard, invalid-response handling, and paged lists (see the plan). Stage B completed the Tenders list as the global entry point, the Tender Overview over existing reads, shadcn Select and Checkbox replacements, and accessibility, applied-panel, and 375px responsive fixes; Stage C added the dev-only D4 lifecycle fixture, fixed the V18 test flake, and validated the full lifecycle in a browser). Phase 8 is complete.

- [x] Implement tender workspace
- [x] Integrate backend APIs, adding only the minimal tender, source document, evidence, verification listing, and server-owned fingerprint contracts the workspace requires
- [x] Display current tender state
- [x] Implement amendment timeline
- [x] Implement evidence inspector
- [x] Display verification outcomes, unresolved changes, and document coverage limitations
- [x] Implement human review and conflict resolution workflows
- [x] Display evidence-backed change summaries and action items
- [x] Handle loading, empty, and error states
- [x] Validate critical user workflows and responsive layouts in a browser

### Product Experience Refinement

A visual and usability refinement of the completed Phase 8 workspace before Phase 9, following the direction recorded in [DESIGN.md](DESIGN.md): a flat headerless shell with a soft neutral sidebar beside a white workspace, back-and-breadcrumb navigation on detail pages, Pretendard typography, three text tiers, restrained panel and control elevation, a record-ledger layout with a document lineage tree, and a visible but restrained purple for brand, primary actions, selection, and focus. It changes presentation, plus two additive list contracts for the Tenders list (an optional human-entered solicitation number and a derived workflow stage) and a read-only evidence excerpt endpoint for Changes; domain policy and Phase 8 integrity guarantees are unchanged.

- [x] Refine visual foundations: neutral surfaces, structural dividers, text tiers, elevation tokens, and 14px body text
- [x] Adopt a flat workspace shell and refine navigation, breadcrumbs, and tender tabs
- [x] Unify shared controls, status badges, identifiers, and data table styling
- [x] Clarify tenders, documents, and current-state records with a shared record header, document lineage, and a revision rail
- [x] Separate verification, review decisions, and reconciliation outcomes in Review
- [x] Present value changes and derived findings clearly in Changes and Analysis
- [x] Compare revisions side by side in Changes: word-level value diffs, stored evidence quotes located in parsed page text (`GET /api/tenders/{id}/evidence/excerpts`), a unified view, and a category change summary
- [x] Adopt a lightly tinted purple color direction and Pretendard typography across the shell, Tenders list, record header, and Documents
- [x] Refine empty, error, and mobile states
- [x] Polish the Tenders list: a flat record list without internal IDs, URL-owned search and sort over loaded tenders with a live count, column labels, truncation-aware title tooltips, and consistent page-header spacing
- [x] Show the solicitation number and a derived workflow stage in the Tenders list, computed server-side in the list query from persisted rows, and remove the type icon from list rows
- [x] Register documents in a dialog with a click-or-drop upload zone, a shared Select for document kind, and a calendar date picker; replace remaining native selects in Review with the shared Select

### Phase 9 — Evaluation & Reliability

See the [Phase 9 implementation plan](docs/plans/phase-9.md) for the evaluation protocol, scoring contract, evaluation conditions, and decisions, and the [evaluation guide](docs/evaluation.md) for usage.

**Status:** evaluation infrastructure is complete; empirical evaluation is pending.

Phase 9 extends the Phase 5B harness into two evaluation modes, presented in the Evaluations workspace:

- **Extraction Strategy** compares native PDF extraction (`native_pdf`) with parsed-document input (`parsed_document`).
- **End-to-End Comparison** compares the competitive LLM-only baseline (`llm-only-baseline-v1`) with the complete TenderDiff pipeline under a simulated review policy (`policy-reviewer-v1`) and a labelled oracle-assisted upper bound (`oracle-reviewer-v1`). A genuine human-review condition is defined but unavailable.

Both modes run through the shared harness and existing application services rather than duplicating extraction, verification, or reconciliation logic; End-to-End runs exercise the real API in-process against an isolated sandbox database and storage. Scoring is deterministic (`reliability-scoring-v1`), keeps undefined, not-applicable, unavailable, and zero values distinct, and never pools cohorts or splits. Runs execute only through the CLI and are persisted as insert-only, digest-verified artifacts that can be rescored and exported; the read-only evaluation API and the Evaluations workspace only inspect them, and case-level outcomes are derived from the scorer rather than recomputed in the browser. Real-world data is deny-by-default for artifact storage and quote redistribution, with redaction before storage, on export, and on API reads.

Both modes have completed synthetic functional validation on the fictional `synthetic-sequences-v1` dataset using deterministic scripted fake providers. These runs validate the evaluation machinery only: they are not model results and establish no advantage of TenderDiff over the baseline. Do not claim an advantage before reproducible evaluation supports it. A known limitation on current data (V10) was that sentence-level evidence quotes made original candidates ineligible; the Evidence Verification Policy Revision below partially addresses it, but the simulated `policy-reviewer-v2` still accepts only deterministically supported candidates and may accept nothing.

Empirical evaluation depends on three open gates: human-reviewed annotation of real-world sequences (O1), provider budget authorization for live runs (O2), and redistribution and external-processing rights for real-world sources (O3).

#### Evaluation infrastructure

- [x] Define versioned sequence datasets with expected outputs covering sequential amendments and critical failure cases (synthetic `synthetic-sequences-v1`, ground truth authored by construction and not human reviewed)
- [x] Define the competitive LLM-only baseline (`llm-only-baseline-v1`)
- [x] Extend the harness to evaluate full-system extraction, reconciliation and current-state accuracy, evidence grounding, verification effectiveness, conflicts, and uncertainty
- [x] Implement acceptance precision, false acceptance rate, review burden, conflict detection, and preservation metrics (`reliability-scoring-v1`)
- [x] Record versioned experiment runs and execution metadata, including latency, token usage, and estimated cost
- [x] Expose both evaluation modes through a read-only evaluation API and the Evaluations workspace with side-by-side metrics and case results
- [x] Show expected outputs, scorer-derived case outcomes, evidence references, reconciliation history, and failure analysis alongside results
- [x] Export reproducible evaluation results with dataset, method, version, and limitation details
- [x] Validate both evaluation modes end to end on synthetic data with deterministic fake providers

#### Empirical evaluation

- [ ] Build human-annotated real-world sequence datasets (O1, O3)
- [ ] Run the competitive LLM-only baseline against the complete pipeline on comparable cases with a live model (O2)
- [ ] Evaluate acceptance accuracy, false acceptance rates, review burden, conflict detection, and preservation of unaffected requirements on human-annotated live runs (O1, O2)
- [ ] Compare native PDF extraction with parsed-document input on human-reviewed representative real-world procurement documents using comparable contracts, models, instructions, and metrics, recording per-case results and execution metadata (O1, O2, O3)

The real-world extraction comparison is part of Extraction Strategy and is assessed separately from the End-to-End comparison. It requires extraction instructions aligned with the approved annotation scope. Empirical evaluation does not block subsequent phases.

### Evaluations Workspace Refinement

A presentation-only refinement of the Phase 9 Evaluations workspace, part of the product UI/UX refinement initiative. It keeps stored scoring outcomes authoritative, every caveat visible, and the distinct undefined, not-applicable, unavailable, and zero states; API contracts are unchanged. Conventions are recorded in [DESIGN.md](DESIGN.md#evaluations).

- [x] Present the selected run's identity, dataset, protocol, scoring, and scope as a labelled run context with grouped interpretation caveats and a two-line run selector that shows execution time, status, and provider
- [x] Improve method comparison readability: aligned cohort tables, clearer view controls, and secondary fractions and sample counts
- [x] Make case results scannable with a compact per-method status and headline-metric grid
- [x] Validate responsive layouts, keyboard navigation, focus, and accessible names in a browser

### Evidence Verification Policy Revision

A correctness and reliability revision prompted by a real-world Shuttle Services RFP with two amendments: of 49 distinct original evidence clues, 26 failed exact source matching only because of line-break whitespace, and none of the 11 matched clues could be accepted because acceptance required a normalized scalar value. Verification identities are now `source-match-and-bounded-semantics-v2`, `trusted-local-verification-v2`, and `human-review-readiness-v2`; see [evidence verification](docs/evidence-verification.md).

- [x] Match evidence quotes across bounded whitespace differences (space, tab, LF, CR, NBSP; at most one line break per gap), recording exact versus whitespace-normalized matches and keeping original quotes and source offsets
- [x] Keep rejecting missing, altered, ambiguous, and noncontiguous quotes, counting exact and whitespace-variant occurrences together
- [x] Make uniquely matched free-text original candidates eligible for explicit human judgment (`source_matched_text_requires_human_judgment`) without representing them as deterministically verified
- [x] Establish baselines from explicitly accepted textual candidates with verification and decision lineage
- [x] Keep stored v1 verification results, policy results, decisions, and snapshots valid and uninterpreted, and append re-verification under the current versions without transferring decisions
- [x] Show the source match method and the human-judgment reason in the workspace, and re-verify clues verified under an earlier policy
- [x] Keep the simulated evaluation reviewer from accepting human-judgment candidates (`policy-reviewer-v2`)
- [x] Order accepted facts canonically so tender states with several accepted facts replay after amendments
- [x] Measure before-and-after verification outcomes on the real-world RFP without persisting results (original-document clues eligible for human decision: 0 to 31 of 49; 12 noncontiguous quotes remain unmatched)
- [x] Validate explicit acceptance, baseline establishment, and amendment reconciliation on a real-world sequence: on a rebuilt Security Services tender, 32 original candidates were accepted after the user reviewed and approved the candidate list, a baseline was established (25 requirements, 7 metadata facts), and three Addendum 1 answers were applied as additions, producing three findings in Changes. Decisions were recorded by script on that approval and the amendment intents were chosen by the agent, not reviewed candidate by candidate. The originally planned Shuttle Services sequence remains unvalidated because amendment 001 is unavailable
- [x] Decide how to treat quotations assembled from noncontiguous or multi-column content: they stay unmatched by design, because matching never joins separate source regions and `procurement-extraction-v3` asks for one contiguous quote per location (contiguous quotes inside a single table cell are grounded). Under v3 extraction on the Security Services RFP no assembled quotes occurred
- [x] Route normalized scalar candidates with a uniquely matched sentence-level page-text quote to explicit human judgment (`human-review-readiness-v3`, `source_matched_scalar_requires_human_judgment`; V10 remainder). Contradicted values, ambiguous or unresolved quote values, and table-cell scalar matches stay `review_required`; an accepted scalar keeps its `unsupported` semantic assessment; stored v1 and v2 results stay valid, are no longer current, and need re-verification; `policy-reviewer-v2` defers the new reason. No real-world occurrence had been observed (0 on the Security Services, Shuttle Services, and I.T. Services data)
- [x] Ask the model to disambiguate contiguous but non-unique short quotes such as a bare `20 points` that appears on several rows while its label is on the same line (`Reference Projects 20 points`; 3 of 36 Security Services original candidates under `procurement-extraction-v3`). Matching still never uses the model-written name; `procurement-extraction-v4` instead asks for the shortest excerpt that is unique on its page, extended only with adjacent same-line text. v3 stays addressable with its fingerprint pinned. One live run on the same RFP had no ambiguous quotes (0 of 48, previously 7 of 45), but the model grouped the scoring rows into one conflicting candidate, so the effect on those rows is not demonstrated
- [ ] Validate `procurement-extraction-v4` on the affected scoring rows: show that repeated bare values are quoted with their same-line labels and match uniquely, across more than one live run

### Evidence Grounding and Verification Workflow Reliability

A reliability follow-up to the policy revision, prompted by a read-only audit of the same Shuttle Services sequence: verification executions had no recorded order, the workspace derived re-verification eligibility from loaded history pages, extraction instructions did not require contiguous verbatim quotes, and 3 of the 12 unmatched original clues occur contiguously only inside a parsed table cell.

- [x] Record a PostgreSQL-assigned execution order (`record_sequence`, assigned under the tender row lock) and a display-only `recorded_at` for new verification executions; legacy executions keep NULL and no inferred chronology
- [x] Resolve the current applicable verification result and re-verification eligibility server-side for one exact extraction and parse artifact scope (`GET /api/tenders/{id}/verification-results`), independent of history pagination; unordered legacy histories are reported, never tie-broken, and decisions stay on their own execution
- [x] Make current verification results the primary Review view (state, policy versions, exact versus whitespace-normalized matches, filters, server-counted bulk re-verification) and keep the full history as an ordered audit trail; the Documents pipeline verifies only server-eligible clues
- [x] Require contiguous verbatim evidence quotations in a new extraction prompt version (`procurement-extraction-v3`): no paraphrase, ellipses, or joined cells, columns, or label/value fields; separate evidence items per location; null quote and an uncertain status when a value cannot be grounded. The v2 prompt stays addressable and pinned; prompt tests do not show improved live model behavior
- [x] Ground quotes found contiguously inside one parsed table cell (`source-match-and-bounded-semantics-v3`, `trusted-local-verification-v3`) with a separate table-cell location that never reuses page-text offsets; a page and cell occurrence count once only when source glyph geometry proves they are the same physical text, distinct occurrences stay ambiguous, and unresolved identity fails as unassessed. Table-cell matches never receive deterministic semantic support
- [x] Qualify unmatched and unassessed results with source-text limitations from existing parse data (OCR assessment, partial page text, partial or failed table extraction) without claiming fabrication or definite OCR need; OCR itself is not run
- [x] Present table-cell evidence in downstream evidence views (Current state, historical state, Changes) without changing persisted spans: accepted amendment evidence resolves its accepted verification's cell in the exact verified parse run (or reports `lineage_unavailable`), while baseline evidence, whose verification lineage is not persisted, is re-located only in same-page text cells of the current parse and labelled as not the verified location; the stored quote is always shown verbatim
- [x] Validate the integrated workflow read-only on the Shuttle sequence and on isolated database copies: v3 recomputation keeps all 37 original v2 page-text matches identical and adds 3 unique table-cell matches; on a throwaway copy, bulk re-verification, a table-cell acceptance, and a baseline with a page-only evidence span were exercised in the browser. The real tender, its amendment order, and its stored dates were not modified
- [ ] Run the planned live extraction comparison (native-PDF v2 versus native-PDF v3 versus parsed-document v3) after human annotation (O1) and budget authorization (O2)
- [x] Stop treating free text that contains a slash (for example "Manager/CEO" or "and/or") as an invalid score during value normalization, so such candidates become eligible for human judgment instead of `normalization_unavailable`; only new extraction runs are affected because stored artifacts keep their normalization (the version label stays `procurement-values-v1`; re-verifying a stored candidate whose prose contains a slash now reports `normalization_artifact_invalid` instead of `candidate_value_not_normalized`, and it remains ineligible either way)
- [x] Let a reviewer classify an amendment proposal the extraction left `unresolved` or called a `clarify` (for example a Q&A addendum that does not say whether it adds or updates) as an addition or an update through an optional `resolved_intent` on the accept decision; the applied value is the verified evidence quote, never model text, and earlier decisions keep their serialized form. Applied on a rebuilt Security Services tender (32 reviewed original candidates in the baseline, Addendum 1 registered as order 1 to match the document): three added requirements and three findings in Changes
- [ ] Accept several eligible original candidates in one explicit human action from current verification results: one accept decision per candidate on its first eligible clue with a shared rationale, recorded sequentially without retries, skipping candidates that already have a decision and recording no category decision (implemented with component tests; browser validation on an isolated database copy is pending)

### Public Interactive Demo

A read-only demo of the existing workspace that runs from static frontend assets with no backend, database, model provider, or credentials. It replays API responses recorded from the real pipeline. The tenders are public municipal RFP sequences supplied and approved for publication by the repository owner; no redistribution license was verified. Extraction outputs were recorded once from a live model and replayed. Original-document acceptances are scripted, accepting only candidates the backend makes eligible, and the maintainer's AI agent classified the amendment Q&A proposals from a committed decision table. None of these decisions is human review. The Evaluations section replays the offline synthetic runs (`synthetic-sequences-v1`, scripted fake providers); empirical evaluation remains pending. Public hosting publishes this demo only; it does not expose the API.

- [x] Generate a reproducible, provenance-labelled demo snapshot by driving real public RFP sequences through the in-process API against an isolated database (`make demo-snapshot`), with recorded live extraction, disclosed scripted and agent-classified decisions, offline synthetic evaluation runs, and safety and referential-integrity checks
- [x] Add an explicit read-only demo mode that replays the snapshot without backend requests, rejects mutations, and supports non-root static hosting
- [x] Identify the demo workspace in the product and explain restricted operations
- [x] Validate the demo build in a browser and document demo workflows
- [ ] Deploy the read-only demo to GitHub Pages from `main`

### Phase 10 — Release

- [ ] Document architecture and engineering decisions
- [ ] Finalize README and quickstart
- [ ] Record product demo
- [ ] Complete release validation
- [ ] Publish v0.1.0

## Future Considerations

- [ ] Vendor-specific impact analysis
- [ ] Extended document format support
- [ ] Automated amendment monitoring
- [ ] Expanded evaluation datasets
- [ ] Dark mode

Defer OCR execution and advanced document preprocessing, additional LLM providers, production deployment hardening, authentication and resource authorization, and parser isolation and deployment-wide resource controls unless later requirements or evaluation results justify them. Do not introduce vector databases, embeddings, retrieval-augmented generation, agent frameworks, or background workers without demonstrated need.

## Development Notes

- Introduce repository-local agent skills when reusable development patterns emerge.
- Add regression tests alongside behavioral changes.
- Complete and validate each logical change before marking it as done.
- Keep the roadmap flexible as implementation reveals new requirements.
- Prioritize a working end-to-end product over unnecessary infrastructure.
