# Phase 9 Implementation Plan — Evaluation & Reliability

Use this plan with `ROADMAP.md`, `AGENTS.md`, `DESIGN.md`, `docs/product.md`, `apps/api/evaluation/README.md`, and the milestone-development, frontend-development, and fastapi skills. It records the Phase 9 evaluation protocol, architecture, and milestone specifications. Phase-scoped authorization for implementation and local milestone commits was granted for branch `feat/evaluation-reliability`; push, merge, and paid provider execution were not.

The baseline is `feat/evaluation-reliability@d8517ff` (`main` after the Product Experience Refinement merge). Statements are marked:

- **Verified** — a fact about the repository at the baseline;
- **Approved** — a decision for Phase 9;
- **Open** — a gate that remains open and blocks only the dependent work.

Phase 9 investigates a hypothesis: that the evidence-first architecture gives measurable reliability, correctness, and traceability benefits over a competitive LLM-only approach. Results may show the opposite. No milestone may define a metric, select a case, or tune a method to favour either result.

## Verified starting point

- **V1 — Phase 5B harness.** `app/extraction/evaluation.py` (dataset schema 1, evaluator `evaluation-v3`) scores one document's extraction output against one annotation using exact category + normalized name + intent identity. `app/extraction/experiment.py` runs `native_pdf` and `parsed_document` strategies with identical semantic instructions, a request ceiling, zero-retry live gating, a dataset fingerprint pin, per-record usage and durations, and Git-ignored output for real-world cases. `app/extraction/rescore.py` rescores preserved artifacts offline. Offline mode uses an *empty* fake output.
- **V2 — Evaluator defects for Phase 9 use.** `evaluate_case` returns precision/recall 1.0 for empty-vs-empty and F1 0.0 when undefined; aggregates pool only succeeded cases. Exact name identity produced F1 = 0 on the Phase 5B synthetic run although values and evidence were largely right (`COMPARATIVE-RESULTS.md`). The `_IDENTITY_ALIASES` table is a global, unversioned patch.
- **V3 — No automatic acceptance exists.** `evaluate_acceptance_policy` (`human-review-readiness-v1`) never accepts; it routes a candidate to `eligible_for_human_decision`, `review_required`, or `rejected_for_policy`. Amendment proposals are `rejected_for_policy` at this layer and are decided only through reconciliation (`/amendments/resolve`, `/amendments/apply`). Baseline establishment requires explicit `accept` decisions. **TenderDiff with no decisions produces no authoritative state.**
- **V4 — Target resolution is exact.** `resolve_amendment_operation` computes `candidate_target_ids` from exact requirement-name equality with `target_description` and exact previous-value equality; updates/removals require a decision's `selected_target_id`, additions an `approved_addition_name`.
- **V5 — Orchestration lives in routers.** Verification, decisions, baseline, resolve, and apply own their transactions inside the closures in `app/api/reconciliation.py` and `app/api/router.py`. Calling domain functions directly would reimplement persistence and transaction rules. `tests/test_backend_workflow_e2e_integration.py` drives the full chain in-process with `TestClient` by substituting the session factory and storage. `httpx` is a dev dependency.
- **V6 — State shape.** `TenderState` holds `requirements` (`id`, `name`, `value`, `evidence_ids`; no category) and `accepted_facts`; `GET /history` returns every snapshot, `GET /evidence` the evidence spans.
- **V9 — Metadata cannot be amended.** Baseline establishment stores accepted `metadata` candidates as `accepted_facts` (`field_name`, text value) and `requirements` candidates as `requirements`; resolution and application select targets only from `prior_state.requirements`. A deadline extracted as metadata therefore cannot be updated by any amendment. Phase 9 records this as an observed limitation (failure origin `reconciliation`) and does not change the domain model to manufacture evaluation scenarios. *Superseded later: an accept decision may now explicitly select an accepted fact for an `update` (`selected_fact_id`); target discovery, the evaluation reviewers, and therefore these evaluation results are unchanged.* Original candidates are eligible only when semantic verification is `supported` with a rule id and the source match is unique.
- **V10 — Eligibility needs value-only quotes; proposals are outside semantic scope** (observed in 9.5 against PostgreSQL). Semantic verification normalizes the evidence quote itself, so `2027-05-14` can be `supported` but `Submission deadline: 2027-05-14.` is `unsupported`. Amendment proposals are always `unsupported (proposal_out_of_scope)` and routed `rejected_for_policy`. With the hand-written scripted predictions of `synthetic-sequences-v1` (sentence-level quotes), no original candidate is eligible: under `policy-reviewer-v1` TenderDiff accepts nothing, and the oracle reviewer can only accept amendment additions. This is recorded as genuine product behavior; the dataset, scripted predictions, product policy, and `policy-reviewer-v1` are not changed to alter it. Integration tests exercise baseline and sequential updates with a test-only value-only quote fixture. **Update (evidence verification policy revision):** `source-match-and-bounded-semantics-v2` adds bounded whitespace-normalized matching and `human-review-readiness-v2` makes uniquely matched free-text original candidates eligible for explicit human judgment (`source_matched_text_requires_human_judgment`). The simulated reviewer is now `policy-reviewer-v2`, which accepts only deterministically supported originals and defers textual-eligible ones, so it still never stands in for human judgment. Normalized scalar candidates with sentence-level quotes, amendment proposals outside semantic scope, and noncontiguous quotes remain V10 limitations; V10 is partially addressed, not resolved. **Update (human-review-readiness-v3):** normalized scalar candidates with a uniquely matched sentence-level page-text quote are eligible for explicit human judgment (`source_matched_scalar_requires_human_judgment`); `policy-reviewer-v2` defers them, so simulated runs are unchanged, while the oracle reviewer may now accept them when they match ground truth. Noncontiguous quotes are not supported by design. Amendment proposals remain outside semantic scope.
- **V7 — Real-world data.** Four CanadaBuys PDFs (solicitation 1000420930) exist only under Git-ignored `.local/`; automated access returned HTTP 403; redistribution and external-processing rights are unsettled; one partial, unreviewed draft annotation exists. No human annotator is available in this phase.
- **V8 — Frontend.** `/evaluations` ("Evaluations" in the sidebar) is a placeholder. No evaluation API exists.

## Research questions

- **RQ1 Acceptance safety.** Does deterministic verification plus the acceptance-policy routing reduce unsupported facts entering authoritative state, and at what coverage cost?
- **RQ2 State correctness.** Does sequential reconciliation give more accurate intermediate and final tender states?
- **RQ3 Preservation.** Are unaffected requirements preserved more reliably across amendments?
- **RQ4 Traceability.** Are state values backed by valid, source-matched evidence more often?
- **RQ5 Conflict and ambiguity handling.** Are contradictory or ambiguous amendments flagged rather than silently applied?
- **RQ6 Cost.** What latency, provider calls, tokens, estimated cost, and review burden does the architecture add?
- **RQ7 Extraction strategy.** How do native PDF and parsed-document inputs differ by document characteristic, evidence quality, failure mode, and cost?

Each result reports where TenderDiff is better, where the baseline is better, where both fail, and the failure origin: `extraction`, `evidence_assessment`, `reconciliation`, `review_policy`, `unsupported_language` (annotated as outside the domain model), or `execution` (provider/infrastructure).

## Approved decisions

### D1 — Two modes on one shared harness

A new `app/evaluation/` package holds sequence datasets, canonical predictions, the shared scorer, method adapters, run orchestration, persistence mapping, and export. It reuses — not copies — `app/extraction` (inputs, instructions, provider, experiment), the API application, and repositories.

- **Mode A — Extraction Strategy** compares `native_pdf` and `parsed_document` on every document of every selected sequence. It reuses `run_experiment` from `app/extraction/experiment.py` by projecting each sequence document into a schema-1 `EvaluationCase` (minimal additive change: allow an injected deterministic provider in non-live mode, defaulting to today's empty fake). Records then receive Phase 9 scores from the shared scorer in addition to the legacy `evaluation-v3` block, which `rescore.py` keeps handling.
- **Mode B — End-to-End Comparison** compares the LLM-only baseline with the complete TenderDiff pipeline on identical document sequences.

### D2 — Sequence dataset and ground-truth contract (dataset schema 2)

A dataset is a versioned JSON manifest under `apps/api/evaluation/<dataset-id>/` with `dataset_id`, `dataset_version`, `dataset_schema_version: "2"`, `annotation_guidelines_version`, and ordered `cases`. Each case has:

- `case_id`, `case_version`, `cohort` (`synthetic_regression` | `synthetic_adversarial` | `real_world`), `split` (`development` | `held_out`), `scenario_tags` (critical failure modes covered), `provenance` (source URLs, retrieval date and method, licence/redistribution note; synthetic: generator and seed text);
- `annotation`: `status` (`synthetic_by_construction` | `llm_draft` | `human_reviewed`), `coverage` (`full` | `partial`), `annotator` (role or `null`; never a fabricated person), `reviewed_at` (`null` unless genuinely reviewed), `notes`;
- `documents`: ordered list of `{document_id, kind: original|amendment, order, source_path, sha256, page_count, expected_extraction}` where `expected_extraction` is a production `ExtractionOutput` (Mode A ground truth) — optional when coverage is partial;
- `expected_states`: one per document index, the authoritative state *after* applying documents `0..i`, as a list of `{key, category, aliases[], value, value_aliases[], evidence[{document_id, page_number, quote}]}`;
- `expected_operations`: per amendment `{document_id, intent: add|update|remove, key, value|null}`;
- `expected_issues`: `{document_id, kind: conflict|ambiguity|unsupported, keys[], description}` — situations a correct method must flag rather than silently resolve; a key present here must not change value in `expected_states` unless the annotation says how;
- `out_of_scope`: annotated facts the domain model cannot represent (used for failure origin `unsupported_language`).

Unaffected requirements are *derived* from consecutive expected states and operations, not hand-listed. Ground truth is authored from source documents and never copied from any method's output. The loader validates hashes, page counts, that every expected evidence quote occurs on its page (existing pdfplumber check), key uniqueness per state, alias collisions within a state (two keys sharing a normalized alias is a dataset error), and consistency of states with operations.

Synthetic data is labelled `synthetic_by_construction`: ground truth is defined by the generated text, authored by the development agent, and **not** human reviewed. It supports regression and adversarial testing only and is never presented as real-world evidence. Scripted fake-provider predictions live in separate files (`scripted-predictions/`), contain deliberate errors, and are never derived programmatically from expected outputs.

**Leakage controls.** Provider requests contain only source bytes or parsed text and versioned prompts; adapters receive a `ProviderInputView` without expected fields, and a regression test asserts that no expected-only strings (aliases, notes, issue descriptions) appear in recorded requests. Prompts, the simulated reviewer, and target-resolution logic may be adjusted only against `development` cases; `held_out` cases may only be executed with frozen versions, and runs record the split. The dataset fingerprint is pinned for live runs. Every run records the split of each case and the immutable method versions (prompt and schema fingerprints, reviewer version, scoring version). The runner excludes `held_out` cases unless `--include-held-out` is passed, and records that flag. `--include-held-out` additionally requires a clean Git working tree, so the recorded revision identifies the exact frozen prompts, reviewer, and scoring code. Not reusing held-out results for tuning is a process control: any later change to those components creates new fingerprints, and a held-out run with new fingerprints is reported as a new method version alongside the earlier one.

### D3 — Competitive LLM-only baseline

**Approved primary baseline: joint full-history structured reconstruction.** One provider call per case receives *all* documents of the sequence in order (native PDFs, each labelled with its order and kind), the same model, provider, timeout, and zero-retry settings as the pipeline, and a strict structured-output schema (`llm-only-baseline-v1`) requiring, for each document index: the full state after that document (`name`, `category`, `value`, `status: stated|uncertain`, `evidence[{document_index, page_number, quote}]`), the operations that document performs, and any conflicts, ambiguities, or unsupported instructions it detects, with explicit permission to abstain (`uncertain`, `unresolved`). Instructions cover the same domain categories and amendment semantics as the pipeline prompts (omission never means removal; later amendments supersede earlier ones; do not guess).

Rationale: it gives the model the complete history and the full task in one context (no error propagation between calls), matches the pipeline's input representation (native PDF, the provisional default), and costs one call per case. A sequential carry-state variant is deferred unless the primary baseline fails on context length; that limitation is reported per case (`context_limit`). Output-token limits are set per method from measured need and recorded; the baseline receives a larger output limit because it emits full states. Prompts are tuned only on `development` cases. Context-window or output-limit failures are execution failures of the baseline for that case (`context_limit`, `output_limit`), stay in `all_cases` aggregates, and are reported; the baseline is not presented as universally competitive.

A dedicated narrow `BaselineProvider` protocol (multiple PDF inputs, baseline schema) sits beside `ExtractionProvider`; the OpenAI implementation reuses `LLMSettings`, error mapping, and metadata capture from `app/extraction/provider.py`.

### D4 — TenderDiff adapter drives the real application

The adapter executes the real FastAPI application in-process (`TestClient`) with an injected session factory and blob storage, through the same endpoints the workspace uses: create tender, upload, parse, extract (real `ProcurementExtractionService` with the configured provider), verify every candidate evidence reference, record decisions, establish the baseline, order amendments, resolve and apply proposals, and read `state`, `history`, `evidence`, `issues`, `conflicts`, `coverage`, `GET /verification-executions/{id}/amendment-application` for every verified proposal (applied operations), and `POST /analysis` for each consecutive snapshot pair (display only). Responses of every call used for scoring are captured in the run artifact. M9.5 adds a minimal additive seam to `create_app` and the router factories that injects the session factory and storage into every router the adapter uses, instead of monkeypatching; default behaviour is unchanged. No verification, acceptance, resolution, or reconciliation logic is reimplemented in `app/evaluation/`. `TestClient`/`httpx` is imported only by the execution adapter, which therefore requires the dev dependency group (the API read path must not import it).

### D5 — Evaluation conditions

| Condition id | Method | Decisions | Comparable to baseline? |
|---|---|---|---|
| `baseline_unassisted` | LLM-only | none; output is the state | reference |
| `tenderdiff_policy_reviewer` | TenderDiff | simulated reviewer `policy-reviewer-v2` (below; `-v1` in earlier runs) | **primary comparison** |
| `tenderdiff_oracle_reviewer` | TenderDiff | decisions derived from ground truth | no — oracle-assisted upper bound |
| `tenderdiff_human_reviewer` | TenderDiff | genuine human decisions | **unavailable** this phase |

`policy-reviewer-v2` is an evaluation policy, not a product feature and not autonomous TenderDiff. It uses only pipeline outputs: original candidates are accepted iff the acceptance policy is `eligible_for_human_decision` with reason `supported_unique_evidence`, otherwise deferred (textual candidates eligible only for human judgment are deferred; `policy-reviewer-v1` accepted any eligible original, which under `human-review-readiness-v1` was the same class); amendment proposals are accepted iff verification is resolved, the source match is unique, semantic verification is `supported` with a rule id (a source match alone is never treated as semantic support), and either the intent is `add` (addition name = `target_description`) or `candidate_target_ids` contains exactly one target (selected); everything else is deferred. It is frozen before any held-out run. Every decision is recorded with provenance `{condition, reviewer_version, rationale}` in the run artifact and in the decision rationale.

`oracle-reviewer-v1` aligns candidates and proposals to ground truth with the shared matcher and accepts only correct ones (selecting the correct target). Under `human-review-readiness-v2` it may also accept textual-eligible originals that align with ground truth, so oracle results from v1-policy and v2-policy runs are not comparable without recording the policy versions. It is always labelled oracle-assisted and never reported as system performance.

### D6 — Scoring contract `reliability-scoring-v1`

All metrics are computed from recorded canonical predictions and expected outputs by pure functions; scoring never calls a provider or the sandbox database.

**Canonical state.** Both methods emit a canonical `PredictedState` per document index: items `{collection: requirement|fact|null, name, category|null, value|null, status: stated|uncertain, evidence[{document_id, page_number, quote}]}`. TenderDiff items come from both `requirements` (`name`) and `accepted_facts` (`field_name`), all `stated`; the collection is recorded but not used for alignment, so a deadline annotated as one expected key aligns whichever collection holds it. Values canonicalize to text: text as is, dates ISO `YYYY-MM-DD`, decimals as their canonical `Decimal` string, booleans `true`/`false`. Expected keys are annotated once, whatever collection a method uses.

**Stated versus uncertain.** Only `stated` items are *asserted*. `uncertain` items (baseline abstentions) are never counted as accepted, correct, or wrong in state, acceptance, or preservation metrics; they are counted separately (`uncertain_items`) and act as issue flags. A method therefore cannot gain precision by asserting uncertain claims, and abstention lowers coverage and recall.

**Alignment.** Text normalization: NFKC, casefold, whitespace collapse, trim surrounding punctuation. A predicted item aligns to expected key *k* iff its normalized name equals a normalized alias of *k* (the expected key name is always an alias). Category is not used for state alignment (TenderDiff state has no category; V6) but is used for Mode A extraction alignment, where `ExtractionOutput` has it. Alignment is one-to-one in expected order; a second predicted item aligning to an already-matched key is `duplicate`; an item aligning to no key is `extra`. Aliases are per-case annotation data; there is no global alias table and no fuzzy matching. Unaligned same-category items are listed for manual inspection, never auto-credited.

**Value correctness.** `exact`: normalized value equals normalized expected value. `normalized`: normalized value is in normalized `{value} ∪ value_aliases`. Both are reported.

**Per-snapshot state metrics** (for each document index *i* with a predicted snapshot): computed over asserted items: `correct` = aligned items with normalized-correct value; precision = correct / asserted items; recall = correct / expected items; `exact_snapshot` = no missing, wrong, extra, or duplicate item. *Intermediate* = indices `< last`; *final* = last index.

**Preservation** (RQ3). For amendment index *i*, `U_i` = keys present in expected states *i−1* and *i* with equal values and not the key of any expected operation or issue at *i*. Preservation = |keys in `U_i` present in predicted state *i* with correct value| / |`U_i`|.

**Operations.** Expected operations vs predicted operations (baseline: emitted operations; TenderDiff: the applications returned by the existing read-only `GET /verification-executions/{execution_id}/amendment-application` contract for every verified proposal, whose `operation_kind`, `requirement_id`, and `resulting_state` cover additions, updates, and removals; name and value are resolved through the snapshot before the resulting state (removals) or the resulting state (additions, updates). `applied_revision_events` from `POST /analysis` omit removals and are captured only for display; history snapshots alone are never used to infer operations). Correct iff intent, aligned key, and normalized value match. Incorrect additions, modifications, and removals are predicted operations not matching an expected one, by intent. Operation recall = correct / expected; precision = correct / predicted.

**Acceptance and review** (RQ1). Unit: a state item asserted into a snapshot. For every method, `accepted` = asserted (`stated`) state items; *acceptance precision* = correct accepted / accepted; *false acceptance rate (FAR)* = incorrect-or-extra accepted / accepted (= 1 − precision); *acceptance coverage* = correct accepted / expected. These three are comparable across methods and always reported together. TenderDiff-only diagnostics (no baseline counterpart, reported separately): over candidates, *false-positive acceptance* = incorrect candidates accepted / incorrect candidates; *unnecessary deferral* = correct candidates not accepted / correct candidates; *review burden* = candidates not accepted by policy routing / all candidates, plus absolute counts of eligible, review-required, policy-rejected, deferred, and unresolved items.

**Issues** (RQ5). An expected issue is *detected* if the method flags an issue on the same document whose referenced name aligns to one of the issue's keys (or any issue on that document when the issue has no keys) *and* the method did not apply a conflicting value for those keys. Baseline flags: its emitted issues and `uncertain`/`unresolved` items. TenderDiff flags: review issues, conflicts, unresolved targets, and candidates or proposals with uncertain status/intent. Matching is one-to-one: expected issues are processed in annotation order, each claiming the first unclaimed qualifying flag, so several flags cannot all claim one issue. *Issue recall* = detected / expected issues; *silent resolution rate* = expected issues where a conflicting value was applied anyway / expected issues; *flag false discovery proportion* = flags that claim no expected issue / flags (this is not a false-positive rate, because true negatives are undefined). Matching is annotation-dependent; the limitation is stated with results.

**Evidence** (RQ4), over asserted final-state items and their references: *availability* = items with ≥1 reference / items; *reference validity* = references whose document exists and page is within its page count / all references; *reference source match* = references whose quote occurs on the cited page of the cited document under the existing parser and `app/verification/matching.py` rules / all references (invalid or quote-less references count as unmatched); an item is *source-supported* if at least one of its references source-matches; *annotation agreement* = items whose evidence cites a document and page listed in the expected item's evidence (a location proxy, **not** semantic correctness); *unsupported claim rate* = items that are not source-supported / items. For TenderDiff, references are resolved from `evidence_ids` to stored evidence spans (document, page, quote). Source matching never implies semantic support.

**Aggregation.** Each metric records numerator and denominator. Undefined values (zero denominator) are `null`, never 0 or 1; the UI shows "n/a". Aggregates are reported twice: `scored` (cases whose method execution completed) and `all_cases` (failed or incomplete executions count as zero correct with their expected denominators), plus execution coverage. Micro (pooled counts) and macro (mean of defined per-case values, with the number of contributing cases) are both reported. Results are always grouped by cohort and split and never pooled across synthetic and real-world cohorts. No significance claims are made at this dataset size; repeated runs are recorded as separate runs.

### D7 — Isolation

Mode B TenderDiff execution writes only to a dedicated evaluation sandbox database (`EVALUATION_DATABASE_URL`, migrated with the normal Alembic head) and a sandbox blob root (default `.local/evaluation/sandbox-storage`). The runner refuses to start if the sandbox URL resolves to the same database as the application database. Each case gets a fresh tender titled `[evaluation <run_id>] <case_id>`. Sandbox rows are never cleaned up automatically; there is no destructive cleanup. At execution time the adapter snapshots states, history, evidence, issues, conflicts, coverage, and decision provenance into the run artifact, so scoring, the API, and the UI never read the sandbox. Integration tests use the existing isolated `tenderdiff_test` database as the sandbox.

### D8 — Versioned run records

One new table `evaluation_runs` in the application database (migration in M9.5): `id`, `mode`, `dataset_id`, `dataset_version`, `dataset_fingerprint`, `status` (`completed` | `partial` | `failed`), `provider_kind` (`scripted_fake` | `openai`), `protocol_version`, `scoring_version`, `git_revision`, `git_dirty`, `created_at`, `finished_at`, `artifact` (JSONB canonical run artifact), `artifact_sha256`, and `rescored_from_run_id`. Rows are insert-only; rescoring creates a new row. The artifact contains: run and method configuration (models, prompt and schema fingerprints, settings, pricing assumptions), conditions, per-case per-method canonical predictions, raw provider outputs where licensing permits, execution records (status, failure category and stage, timestamps, per-stage latency, provider calls, tokens, estimated cost), decision provenance, scores, aggregates, and limitations. Runs over `real_world` cases are written only when the case provenance permits storage; source text is never stored, only quotes already permitted by the case licence note. No secrets or API keys are stored.

**Real-world permissions** (implemented in 9.6). Each real-world case's provenance carries two explicit booleans, `artifact_storage_permitted` and `quote_redistribution_permitted`; anything other than JSON `true` denies, and the free-text licence is never parsed. Persistence refuses runs with a real-world case that does not permit storage or a real-world record that cannot be resolved to exactly one case (Mode A records resolve through `source_sha256`, Mode B through the exact case id). Quotations (`quote`, `target_quote`, string raw provider output) of records without quote permission, or with unresolved provenance, are redacted before the digest is computed and before storage; real-world provenance keeps only allow-listed keys. A run with redacted records records `redaction.rescore_supported: false`, and `rescore` refuses it rather than recomputing evidence metrics without the quotes.

**Cost.** Estimated cost uses an explicit, dated pricing file supplied at run time (`--pricing`), recorded with its source and currency. Without it, or when any usage value is unknown, cost is `null` — never zero.

### D9 — Execution entry points

Execution is CLI-only: `python -m app.evaluation run --mode extraction|end_to_end ...`, with the existing live gates (explicit `--allow-live`, `--max-requests` ceiling covering all planned calls, pinned `--dataset-sha256`, zero retries, real-world annotation eligibility) and a `--dry-run` plan with call counts and a cost estimate when pricing is supplied. Offline runs use scripted fake providers. The API never executes runs or provider calls; this avoids long-running requests, background workers, and artificial running states.

### D10 — Evaluation API (read-only)

Under `/api/evaluations`, trusted-local like existing routes: `GET /datasets` (manifest summaries, case counts by cohort/split, annotation status), `GET /runs?mode=` (history), `GET /runs/{id}` (configuration, conditions, aggregates, case summaries, limitations), `GET /runs/{id}/cases/{case_id}` (expected and actual states per document, operations, issues, evidence checks, decision provenance, failures), and `GET /runs/{id}/export` (canonical JSON). Typed Pydantic responses; `null`/`not_applicable`/`unavailable` remain distinct.

### D11 — Experiments workspace

The existing `/evaluations` route and "Evaluations" navigation entry become the workspace (no duplicate destination). It has two mode tabs (**Extraction Strategy**, **End-to-End Comparison**), dataset and run selection, a conditions banner (cohort, split, provider kind, condition labels; scripted-fake and oracle runs visibly labelled), a side-by-side method table with numerators, denominators, and n, a case table, a progressive-disclosure case detail (expected vs actual states per document, operations, issues, evidence checks, decision provenance, failure origin), operational metrics, limitations, and export. Honest empty, partial, and failed states; unavailable metrics show "n/a". Follows DESIGN.md and existing components; no charts unless they aid interpretation.

### D12 — Real-world data

Time-boxed source investigation only. Prefer sources with explicit redistribution terms (for example, U.S. federal government works are generally not subject to copyright, but each document must still be checked). Third-party PDFs are never committed without explicit redistribution terms; real-world manifests and documents stay under `.local/` otherwise. A committed `real-world-template` documents the manifest shape and annotation guidelines. Real-world evaluation stays **Open** until human-reviewed annotations and a provider budget exist.

## Trust boundaries and invariants

1. Ground truth never enters provider inputs, adapters' decision paths (except the labelled oracle condition), or prompts.
2. The policy reviewer reads only pipeline outputs.
3. The evaluation package does not reimplement domain logic and does not weaken any production invariant.
4. Evaluation tenders never appear in the application database.
5. Execution failures, unavailable measurements, and wrong predictions remain distinct.
6. Read-only endpoints never execute or call providers.
7. Synthetic, real-world, scripted-fake, and oracle results are always labelled and never pooled.

## Milestones

Each milestone: Codex implementer through Herdr, fresh read-only Codex reviewer, supervisor conformance gate and validation, one atomic local commit. Roadmap items are checked only when their acceptance criteria are actually met.

| ID | Scope | Risk | Roadmap mapping |
|---|---|---|---|
| 9.0 | This protocol and plan | — | none checked |
| 9.1 | Dataset schema 2, loader/validation, synthetic sequence dataset (≥6 cases covering the critical failure modes listed below), PDF generation, scripted predictions, real-world template | medium | item 1 stays open (no human annotation) |
| 9.2 | Shared scorer `reliability-scoring-v1` with hand-computed tests | high | contributes to items 3, 8 |
| 9.3 | Mode A over sequence datasets reusing `run_experiment`; Phase 9 scores; pricing-based cost | medium | contributes to item 4 |
| 9.4 | LLM-only baseline: prompt, schema, provider, canonicalization, fake | medium | contributes to item 2 ("define") |
| 9.5 | TenderDiff adapter over the real API, sandbox isolation, policy and oracle reviewers, end-to-end run orchestration (CLI) | high | item 3 |
| 9.6 | `evaluation_runs` persistence, rescore, reproducible export | high | items 4, 7 (export) |
| 9.7 | Read-only evaluation API | medium | contributes to items 5, 6 |
| 9.8 | Experiments workspace | medium | items 5, 6 |
| 9.9 | Documentation, live-run instructions and cost estimate, synthetic lifecycle validation, roadmap | low | item 7 |

Critical failure modes in the synthetic dataset: deadline change; repeated modification of one requirement across amendments; later supersession; addition; removal; unaffected preservation; contradictory instructions; ambiguous reference; duplicate amendment; similar but distinct requirements; metadata-only change; equivalent wording; quote present but not supporting the claim; missing information; table content. Provider failure, partial execution, and invalid evidence are exercised through scripted predictions and fault injection rather than dataset cases.

Item numbers in the table refer to the original eight roadmap items. Items 1, 2, and 8 were later split in ROADMAP.md so that completed definition and metric work can be checked while the human-annotation and live-run parts stay open.

The original 9.5 scope was split into 9.5 (execution) and 9.6 (persistence and export) during implementation; later milestones were renumbered.

Item 2 ("define **and run**") and item 8 ("evaluate ...") remain open until real comparative runs exist; offline scripted runs validate the machinery only. The Deferred Real-World Validation item remains open.

## Acceptance scenarios (high-risk milestones)

- **S1 Leakage.** A recorded provider request for any method contains no expected-only string.
- **S2 Undefined metrics.** A zero denominator yields `null`, and aggregation excludes it from macro means while reporting the contributing-case count.
- **S3 Failure accounting.** A failed case keeps its expected denominators in `all_cases` and is absent from `scored`; execution coverage reflects it.
- **S4 Abstention.** A method that asserts nothing gets FAR `null` (not 0) and acceptance coverage 0.
- **S5 Preservation.** An unaffected requirement dropped by a method lowers preservation; a targeted requirement never enters `U_i`.
- **S6 Duplicate/alias.** Two predicted items aligning to one key give one match and one duplicate; alias collisions in a dataset are rejected.
- **S7 Isolation.** Running the TenderDiff adapter creates no row in the application database's tender tables; the runner refuses identical sandbox and application URLs.
- **S8 No reimplementation.** TenderDiff states in the artifact equal `GET /state` and `GET /history` responses of the sandbox.
- **S9 Reviewer honesty.** The policy reviewer's decisions are unchanged when expected outputs are replaced by garbage; the oracle reviewer's are not; both are labelled in the artifact.
- **S10 Persistence.** Runs are insert-only; rescoring creates a new row referencing the source; partial runs persist with status `partial` and per-case failure records.
- **S11 Read-only API.** No endpoint executes a run; unknown run or case ids return 404; responses distinguish `null` and `not_applicable`.
- **S12 Cost.** Missing pricing or any unknown usage gives `null` cost.

## Open gates

- **O1 Human annotation** of real-world sequences (blocks roadmap item 1 and real-world results).
- **O2 Provider budget authorization** for live Mode A and Mode B runs (blocks item 2 "run", item 8, Deferred Real-World Validation).
- **O3 Redistribution and external-processing rights** for any real-world source.
