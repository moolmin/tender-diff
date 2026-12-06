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

A visual and usability refinement of the completed Phase 8 workspace before Phase 9, following the approved direction recorded in [DESIGN.md](DESIGN.md): a flat headerless shell with a soft neutral sidebar beside a white workspace, back-and-breadcrumb navigation on detail pages, Pretendard typography, three text tiers, restrained control and overlay elevation, a record-ledger layout with a document lineage tree, and a visible but restrained purple for brand, primary actions, selection, and focus. It changes presentation, plus two additive list contracts for the Tenders list (an optional human-entered solicitation number and a derived workflow stage) and a read-only evidence excerpt endpoint for Changes; domain policy and Phase 8 integrity guarantees are unchanged.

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

See the [Phase 9 implementation plan](docs/plans/phase-9.md) for the approved evaluation protocol, scoring contract, evaluation conditions, and milestone specifications.

Accepted milestones: 9.0 (protocol), 9.1 (dataset schema 2 with validation, the fictional `synthetic-sequences-v1` sequence dataset with ground truth authored by construction and not human reviewed, hand-written scripted extraction predictions, annotation guidelines, and a real-world template), 9.2 (canonical method-neutral predictions and the deterministic `reliability-scoring-v1` scorer with explicit null semantics, scored and all-case views, and hand-computed tests), 9.3 (Extraction Strategy mode over sequence datasets through the existing comparative runner, Phase 9 extraction scores, pricing-file cost estimates that stay null when unknown, and a gated `python -m app.evaluation` CLI), 9.4 (the joint full-history LLM-only baseline `llm-only-baseline-v1`: production semantic rules reused with a drift test, strict structured output, same model and retry settings, a provider sharing the extraction error mapping, canonicalization, and hand-written scripted outputs; defined, not yet run against a live model), 9.5 (full-system TenderDiff execution through the real API in-process against an isolated sandbox database and storage, simulated `policy-reviewer-v1` and labelled `oracle-reviewer-v1` conditions, and an offline `python -m app.evaluation run --mode end_to_end` path; observed limitation V10: with sentence-level evidence quotes no original candidate is eligible, so the policy reviewer may accept nothing), 9.6 (insert-only `evaluation_runs` persistence of canonical run artifacts with digest verification, `--persist`, `rescore`, and `export` CLI commands, and explicit deny-by-default real-world `artifact_storage_permitted` and `quote_redistribution_permitted` flags enforced before storage and export; runs with redacted quotes cannot be rescored), 9.7 (a read-only, GET-only `/api/evaluations` API behind the trusted-local boundary: dataset summaries, run lists and details, case detail with expected outputs from the fingerprint-matched dataset or an explicit `unavailable` status, and canonical export; null, `not_applicable`, and `unknown` values stay distinct, raw provider output is never returned, and real-world quotes in records and expected outputs go through the shared redaction policy; experiment execution stays CLI-only), 9.8 (the Evaluations workspace under the single Evaluations navigation entry: path-owned Extraction Strategy and End-to-End Comparison tabs, URL-owned run selection, per-cohort and per-split comparison tables that never pool groups, an oracle column labelled as an upper bound, separate TenderDiff-only diagnostics, case results, and case detail with expected-versus-predicted states per document, applied operations, flags, decision provenance, execution and operational details, and evidence references; null, not-applicable, unknown, and redacted values stay distinct, predictions stay visible when expected data is unavailable, and there are no execution controls), 9.9 (the evaluation guide in `docs/evaluation.md`: normal local setup, sandbox database configuration, offline run/rescore/export/dry-run commands, live-run gates and the pricing-file cost formula without stated prices, real-world permissions, and limitations; the documented offline lifecycle was validated end to end for both modes against isolated sandbox databases). No human-annotated or real-world dataset exists yet.

Phase 9 extends the Phase 5B harness into a future Experiments workspace with two distinct modes: **Extraction Strategy** compares native PDF extraction with parsed-document input; **End-to-End Comparison** compares a competitive LLM-only baseline with the complete TenderDiff pipeline. Run both modes through the shared harness and existing application services rather than duplicating extraction, verification, or reconciliation logic. Do not claim an advantage over the baseline before reproducible evaluation supports it.

- [x] Define versioned sequence datasets with expected outputs covering sequential amendments and critical failure cases (synthetic `synthetic-sequences-v1`, ground truth authored by construction)
- [ ] Expand human-annotated expected outputs and real-world datasets (open gate O1: human annotation)
- [x] Define the competitive LLM-only baseline (`llm-only-baseline-v1`)
- [ ] Run the competitive LLM-only baseline against the complete pipeline on comparable cases with a live model (open gate O2: provider budget)
- [x] Extend the harness to evaluate full-system extraction, reconciliation/current-state accuracy, evidence grounding, verification effectiveness, conflicts, and uncertainty
- [x] Record versioned experiment runs and execution metadata, including latency, token usage, and estimated cost
- [x] Expose both evaluation modes through a complete evaluation API and Evaluations workspace UI with side-by-side metrics and test case results
- [x] Show expected outputs, evidence references, reconciliation history, and failure analysis alongside results
- [x] Export reproducible evaluation results with dataset, method, version, and limitation details
- [x] Implement acceptance precision, false acceptance rate, review burden, conflict detection, and preservation metrics (`reliability-scoring-v1`)
- [ ] Evaluate acceptance accuracy, false acceptance rates, review burden, conflict detection, and preservation of unaffected requirements on human-annotated or live runs (open gates O1, O2)

#### Deferred Validation — Real-World Comparative Extraction

- [ ] Compare native PDF extraction with parsed-document input on human-reviewed representative real-world procurement documents using comparable contracts, models, instructions, and metrics; record per-case results and execution metadata

Review this extraction-level milestone during Phase 9 as part of Extraction Strategy, separately from the end-to-end LLM-only versus TenderDiff comparison. It remains open until representative real-world procurement documents have human-reviewed annotations, extraction instructions align with approved annotation scope, external processing is authorized for those documents, and comparable configurations are evaluated. It does not block subsequent implementation phases.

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
