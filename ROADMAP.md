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
- [ ] Validate the shell in a browser at desktop and mobile viewports

### Phase 4 — Domain & Persistence

- [x] Define tender domain models
- [x] Configure PostgreSQL
- [x] Establish database migrations and the initial procurement schema
- [x] Implement domain-oriented persistence repositories and transactional integrity boundaries
- [x] Create initial procurement fixtures for repository integration tests

### Phase 5 — Document Intelligence

TenderDiff is model-first and evaluation-driven: prefer native model capabilities when they meet product requirements, and add preprocessing or AI infrastructure only when evaluation shows a measurable benefit. Keep model-dependent components replaceable behind narrow, typed interfaces. Extraction is probabilistic; verification and reconciliation are deterministic. Model-generated claims and evidence references are unverified candidates. Preserve immutable source documents, independent evidence references, evidence lineage, and reproducible execution history so procurement state remains auditable without infrastructure tied to temporary model limitations.

Parsed artifacts remain an independent input and verification resource. They support evidence localization and independent source checks, PDF highlighting, coverage assessment, reproducibility, and alternative extraction inputs; parsed content need not be supplied to every model request. Native PDF input is the initial experimental baseline, not a predetermined final strategy.

#### Phase 5A — Document Ingestion & Parsing

- [x] Implement immutable local blob storage
- [x] Validate PDF documents and register logical source documents
- [x] Extract page-level document content
- [x] Preserve structured table content and detect probable OCR requirements
- [x] Persist versioned document parsing results
- [x] Expose document ingestion and parsing endpoints for trusted local development

OCR requirement detection is an assessment only; OCR execution is not implemented.

#### Phase 5B — Procurement Information Extraction

- [ ] Define structured extraction contracts and candidate evidence references
- [ ] Integrate a replaceable LLM provider with structured output support
- [ ] Establish an annotated extraction dataset and reproducible evaluation harness
- [ ] Evaluate native PDF extraction against parsed-document input using comparable contracts, models, instructions, datasets, and metrics
- [ ] Select and implement an evidence-informed extraction strategy with versioned prompts
- [ ] Normalize procurement requirements while preserving original values and uncertainty
- [ ] Persist versioned extraction results and execution metadata
- [ ] Expose trusted-local procurement extraction endpoints

Phase 5B evaluation selects an extraction input strategy at the extraction level; it does not perform authoritative evidence verification or amendment reconciliation.

### Phase 6 — Evidence & Reconciliation

- [ ] Resolve candidate evidence references against immutable source documents
- [ ] Implement deterministic source matching and evidence localization
- [ ] Distinguish source matching from semantic correctness and procurement-domain validity
- [ ] Persist source evidence, provenance, and lineage
- [ ] Identify amendment operations and their targets; preserve unresolved targets
- [ ] Apply amendments sequentially and reproducibly while preserving unaffected requirements
- [ ] Detect conflicts and ambiguity; support human review and resolution
- [ ] Reconstruct current tender state with traceable revision history

### Phase 7 — Analysis Engine

- [ ] Identify material changes
- [ ] Generate evidence-backed change summaries
- [ ] Derive actionable change items

### Phase 8 — Product Experience

- [ ] Implement tender workspace
- [ ] Integrate backend APIs
- [ ] Display current tender state
- [ ] Implement amendment timeline
- [ ] Implement evidence inspector
- [ ] Display review states and action items
- [ ] Handle loading, empty, and error states

### Phase 9 — Evaluation & Reliability

Phase 9 evaluates the complete TenderDiff system against a meaningful, competitive LLM-only baseline. It is distinct from Phase 5B's extraction-level comparison of native PDF and parsed-document inputs. Do not claim an advantage over the baseline before reproducible evaluation supports it.

- [ ] Expand annotated datasets and cover sequential amendment scenarios
- [ ] Define and run a reproducible full-system comparison against the LLM-only baseline
- [ ] Evaluate extraction accuracy and amendment reconciliation/current-state accuracy
- [ ] Measure evidence grounding and verification effectiveness
- [ ] Evaluate conflict detection and uncertainty handling
- [ ] Measure latency, token usage, and estimated processing cost
- [ ] Cover critical failure cases
- [ ] Publish reproducible comparison results, methods, and limitations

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
