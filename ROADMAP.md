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

- [x] Implement immutable local blob storage
- [x] Validate PDF documents and register logical source documents
- [x] Extract page-level document content
- [x] Preserve structured table content and detect probable OCR requirements
- [x] Persist versioned document parsing results
- [x] Expose document ingestion and parsing endpoints for trusted local development
- [ ] Implement structured LLM extraction
- [ ] Normalize tender requirements

### Phase 6 — Evidence & Reconciliation

- [ ] Persist source evidence and lineage
- [ ] Implement deterministic evidence verification
- [ ] Apply sequential amendments
- [ ] Derive current tender state
- [ ] Detect ambiguous and conflicting requirements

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

- [ ] Create annotated evaluation datasets
- [ ] Implement LLM-only baseline
- [ ] Evaluate extraction accuracy
- [ ] Evaluate amendment reconciliation
- [ ] Measure evidence grounding
- [ ] Measure latency and cost
- [ ] Cover critical failure cases
- [ ] Publish evaluation results and limitations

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

## Development Notes

- Introduce repository-local agent skills when reusable development patterns emerge.
- Add regression tests alongside behavioral changes.
- Complete and validate each logical change before marking it as done.
- Keep the roadmap flexible as implementation reveals new requirements.
- Prioritize a working end-to-end product over unnecessary infrastructure.
