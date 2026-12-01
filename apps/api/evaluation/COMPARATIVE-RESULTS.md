# Comparative extraction evaluation

**Status:** Synthetic evaluation complete; Phase 5B comparison milestone remains open pending human review and authorized real-world evaluation.

## Objective and controls

This experiment compares only the extraction input strategy: the original PDF (`native_pdf`) versus page-oriented parser output (`parsed_document`). It does not evaluate evidence verification, amendment reconciliation, or the full TenderDiff system.

The synthetic dataset is `synthetic-procurement-pdf-v1`, schema 1, with eight PDF-backed cases in its committed order. Every case uses its hash-verified source PDF. The dataset fingerprint used for both live runs was `a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5`. The evaluated repository revision was `178d2b89034dc1498e6e43eec876a145db3018b3`; evaluator revision `evaluation-v1`; prompt version `procurement-extraction-v1`; parsed serialization `parsed-document-input-v1`; extraction contract fingerprint `13f8bc9feaf5f1e97830b6b9b1264af75db5f31ddcc41479f7bcdee11850232f`.

Both strategies shared semantic instructions, contract, model (`gpt-6.1-terra`), timeout (120 seconds), output limit (8192 tokens), and zero retries. Their prompt fingerprints were `8ee78a9f399061daf823f8c419f4d5bf79de3f12ee8d581353906991c9946fe7` (`native_pdf`) and `2b1b3f98e5616148a9f73777ae3f44ad1e8ff97b3730763bab7de639aa11b497` (`parsed_document`).

The runner sent the source input (including the source filename for native PDF) and prompt to the provider. Ground-truth annotations were not included in provider requests. The pilot made two requests; the full run made 16 more, for 18 total. No retries, repair prompts, extra comparisons, or semantic grading were run. The live run artifacts record the same requested and returned model identity.

## Synthetic pilot

The `metadata-deadline` PDF was hash-verified once and used for both strategies (`e3226d3c6a2119026422c4e685716c3da1a1ca95872a1ce0448c9af654adc9b4`). Both requests succeeded and validated against the extraction contract.

| Strategy | Facts matched / expected | Precision / recall / F1 | Quote match | Page match | Input / output tokens | Input preparation | Provider time | Total measured |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Native PDF | 0 / 2 | 0 / 0 / 0 | 2 / 2 | 2 / 2 | 874 / 192 | 0.00015 s | 5.85727 s | 5.85769 s |
| Parsed document | 0 / 2 | 0 / 0 / 0 | 2 / 2 | 2 / 2 | 964 / 188 | 0.00380 s (parser 0.00311 s) | 3.62322 s | 3.62716 s |

Both returned the expected values and exact quotations/pages, but neither matched the annotation's exact fact identity. The expected names were `tender title` and `submission deadline`; native output named these `Tender name` and `Submission deadline`, while parsed output used `Tender` and `Submission deadline`. The evaluator is case-sensitive and exact for identity fields. This is a valid result under the existing evaluator, not a provider or contract failure.

## Full synthetic comparison

The full run attempted all 16 planned case-strategy requests. Five cases succeeded per strategy; `explicit-absence`, `amendment-deadline`, and `ambiguous-scan` failed for both strategies with `invalid_structured_output`. No case was removed. Five paired cases completed successfully and three pairs lacked successful outputs. Requested/returned model IDs, token usage, and provider duration are recorded for successful outputs only; the provider error path did not preserve response metadata for these six failed responses. Their per-case total duration is present, but missing provider/token values are not zero.

| Metric | Native PDF | Parsed document |
|---|---:|---:|
| Planned / succeeded / failed | 8 / 5 / 3 | 8 / 5 / 3 |
| Execution coverage | 5/8 = 62.5% | 5/8 = 62.5% |
| Semantic fact precision | 0/9 predicted facts | 0/9 predicted facts |
| Semantic fact recall (coverage proxy) | 0/9 expected facts | 0/9 expected facts |
| F1 | 0.000 | 0.000 |
| Exact annotated-quote match | 7/9 | 9/9 |
| Exact annotated-page match | 9/9 | 9/9 |
| Correct uncertain facts / scored expected uncertain facts | 0/0 | 0/0 |
| Completed successful pairs | 5/8 | 5/8 |
| Successful-response input / output tokens | 4,781 / 1,032 | 4,931 / 892 |
| Successful-response provider time | 24.462 s | 21.576 s |
| Input preparation across eight records | 0.00537 s | 0.09190 s (parser execution 0.08388 s) |
| Sum of measured per-case total durations | 39.342 s | 35.095 s |

Quality aggregates pool only successful cases. The whole dataset contains 12 expected facts; the three facts from failed cases are retained in their records but excluded from quality denominators. The successful-case semantic denominators are nine expected and nine predicted facts per strategy. The scorer matched facts one-to-one using exact category, candidate name (or amendment target description), and intent, then exact semantic fields excluding evidence. Because the candidate names differed from the annotations on every successful prediction, it recorded nine missing and nine unmatched predictions per strategy, zero matches, and zero same-identity incorrect facts. This yields the actual evaluator precision, recall, and F1 above. There is no separate `requirement_coverage` field in this evaluator; recall is its available coverage measure. The zero is not a claim that all nine outputs were semantically wrong.

Evidence denominators count evidence clues supplied by successful predictions. Quote correctness means exact string agreement with a dataset-annotated quote; page correctness means agreement with any annotated evidence page. Neither establishes semantic correctness. Both strategies had zero duplicate predictions among successful outputs. The evaluator's `unsupported` count is nine for each strategy, but those unmatched predictions generally describe the same apparent facts; it is not evidence by itself of hallucination. There are no scored uncertainty cases because the only annotated uncertain case (`ambiguous-scan`) failed under both strategies; it is excluded from quality scoring.

### Case-level findings

- `metadata-deadline`: both outputs gave the expected title and deadline with correct quotes and pages. Candidate names differed in capitalization/wording, so exact semantic matching failed.
- `eligibility-license`: both extracted the license condition with the correct quote/page. The predicted candidate name and sentence-form value differed from the compact annotation.
- `financial-insurance`: both identified annual revenue and liability coverage with correct quotes/pages. Names and sentence-form values did not exactly match the annotation.
- `evaluation-table`: both identified the two scores and correct pages. Parsed output matched both annotated quotes (2/2); native output matched neither exact annotated quote (0/2).
- `submission-documents`: both described the signed offer form and three references, with correct quotes/pages. Their sentence-form values differ from the annotation's `required` and `three` values, and names differ.
- `explicit-absence`, `amendment-deadline`, `ambiguous-scan`: both strategies failed structured-output validation. Outputs and evidence could not be scored. The artifact does not include provider response bodies for these errors, so the exact malformed or incompatible field is unknown.

These manual observations are descriptive comparisons against the fixtures, not a second semantic evaluation. The benchmark is synthetic, exact-match scoring is sensitive to annotation wording, and the sample is one run. It does not support statistical significance or selecting a production strategy.

## Tokens, timing, and estimated cost

The runner's full-cohort token aggregates are null because usage is missing on six failed outputs. Successful records contain the token totals shown above. Per-case total durations include input preparation and provider execution; parsed-document totals therefore include parser work. Parser execution time is also recorded separately. Provider-time sums exclude failed outputs whose duration is unavailable.

Post-run inspection found that provider metadata also exposes cached input and reasoning-token counts, but runner revision `178d2b8` did not serialize them. The runner now records and aggregates both fields, with an offline regression test. This is an additive metadata-only correction; it does not change prompts, inputs, scoring, or the recorded outcomes. The completed artifacts remain from revision `178d2b8`. The counts cannot be recovered from the artifacts; the provider calls used `store=False`, and no inference was repeated. Cached-input and reasoning-token totals for these results are therefore unavailable, not zero. The cost estimate below uses standard input/output rates and cannot account for cache discounts.

The runner leaves cost unavailable. For a separate estimate, the official OpenAI API pricing page showed standard `gpt-6.1-terra` rates of $1 per million input tokens and $5 per million output tokens when checked on 2026-12-01 ([OpenAI API pricing](https://developers.openai.com/api/docs/pricing)). Applying those rates to successful-response usage gives approximately **$0.00994 native** and **$0.00939 parsed** for the full run. The pilot adds approximately **$0.00183 native** and **$0.00190 parsed**. The combined known-usage estimate is about **$0.02307**. These are estimates, not billed amounts; failed-response usage is unavailable, and cached-token detail is not recorded, so total actual cost cannot be determined.

## CanadaBuys real-world documents

The ignored local package exists at `.local/evaluation/canadabuys/1000420930/`. The four local PDFs' SHA-256 hashes, byte sizes, official CanadaBuys source URLs, solicitation identity checks, and physical page counts match `source-manifest.json`:

| Document | Pages | SHA-256 |
|---|---:|---|
| Original RFP | 70 | `1fb52e1cdaa91587bf73cbf2a9ab8126597acc5288a60d52e399611cf044d5c7` |
| Amendment 001 | 2 | `e44ab512fcd0a64bb689d670badb3dc0764fc7c8c998387890ef474696c524eb` |
| Amendment 003 | 3 | `467ce38871ecdc682cf15b04cf3dd39e3cb722a08333f9fb4c39d845cd38a46c` |
| Amendment 004 | 2 | `e299b43b05ca4b209542b2ee130bba9b66df8a8f87c52c2363dddf386123b918` |

The files identify Canada Revenue Agency solicitation `1000420930`, “User Experience (UX), Recruitment, Testing and Training Services.” The source manifest says retrieval time is unknown and amendment-history completeness is unknown; only original, 001, 003, and 004 were supplied. Amendment 002 and any other documents are not accounted for. No claim is made that this is the complete tender history.

An unreviewed proposal dataset for the three short amendments is at `.local/evaluation/canadabuys/1000420930/amendment-proposals-dataset.json`. Its current fingerprint is `1b2bfcb045ac2bcb464abf705d7986ceb91336b4ad5024229cead889b2418cee`. It is marked `annotation_reviewed: false` and `annotation_coverage: partial`, and remains ineligible for live use. The Git-ignored `HUMAN-REVIEW.md` records the shared annotation scope, exact evidence, exclusions, coverage limits, and review checklist. Any human edits or approval flags change the dataset fingerprint. The earlier one-answer Amendment 004 draft remains at `.local/evaluation/canadabuys/1000420930/amendment-004-draft.json` and is not part of the selected dataset.

Amendment 001 preserves Q1 as an in-house expertise/experience clarification, Q2 as contextual procurement information, Q3 as an unknown hour quantity with separate backlog context, and Q4 as planned activities and metrics. Amendment 003 preserves the rejected M1/M3 changes and linked Answer 5a/5b clarification once; Question 6 document-access directions are excluded from scoring because no existing category fits. Amendment 004 clarifies the combined firm all-inclusive hourly rate per project and the task-authorization relationship, with both answer sentences as evidence. All three remain proposals; none is approved or eligible.

The 70-page original includes mandatory criteria (physical pages 31–35), rated criteria (36–38), and financial proposal material (38). These are useful future annotation targets, but a complete annotation across the full original would be disproportionate. The proposed manageable cohort is the three short amendments; it represents amendment Q&A/clarifications, not original-document requirements, evaluation tables, or all procurement categories. That limitation must remain in any real-world results report.

### Proposed approval sequence and commands

The current dataset dry run validates all sources and reports three selected cases, zero eligible cases, and zero planned live requests because review is still pending. The Amendment 004 pilot dry run reports one selected case and zero eligible cases; the full-cohort dry run reports three selected cases and zero eligible cases. After human review, scope confirmation, and separate external-processing authorization, rerun the dry run and replace `RW_DATASET_SHA256` with its resulting fingerprint before any live execution. Do not set `annotation_reviewed` or `annotation_coverage` on the user's behalf.

Run the full-cohort dry run from the repository root:

```sh
cd apps/api
uv run --locked python -m app.extraction.experiment ../../.local/evaluation/canadabuys/1000420930/amendment-proposals-dataset.json --dry-run
```

Proposed paired pilot on Amendment 004 (maximum two requests):

```sh
cd apps/api
uv run --locked python -m app.extraction.experiment ../../.local/evaluation/canadabuys/1000420930/amendment-proposals-dataset.json --allow-live --dataset-sha256 "$RW_DATASET_SHA256" --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 2 --output ../../.local/evaluation/canadabuys/1000420930/amendment-004-pilot.json
```

If the pilot succeeds and no infrastructure defect is found, proposed full comparison across all three amendments, including Amendment 004 again (maximum six requests):

```sh
cd apps/api
uv run --locked python -m app.extraction.experiment ../../.local/evaluation/canadabuys/1000420930/amendment-proposals-dataset.json --allow-live --dataset-sha256 "$RW_DATASET_SHA256" --case cra-1000420930-amendment-001-proposal --case cra-1000420930-amendment-003-proposal --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 6 --output ../../.local/evaluation/canadabuys/1000420930/amendment-comparison.json
```

The combined maximum is eight requests if the full three-case comparison follows the pilot. The pilot pair is repeated in the six-request full run to keep one complete runner artifact for the selected cohort. No real-world request has been made or authorized in this task.

### Source use and processing

The local manifest references official CanadaBuys-hosted PDFs, and CanadaBuys describes its portal as a way to view tender notices and related documents ([viewing tender opportunities](https://canadabuys.canada.ca/en/support/viewing-tender-opportunities)). Public availability does not by itself establish redistribution, excerpt-retention, or external AI processing permission. Government of Canada guidance says non-commercial reproduction may be allowed unless the material says otherwise, while adaptations and commercial reproduction require permission; this does not itself resolve provider processing or retention terms for this evaluation ([Crown Copyright guidance](https://www.canada.ca/en/canadian-heritage/services/crown-copyright-request.html)). The PDFs, draft annotations, and any future source-derived predictions remain ignored local data. No CanadaBuys material was sent to an LLM provider.

## Reproduction

From `apps/api`, rerun the dry-run with the recorded dataset fingerprint check:

```sh
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --dry-run
```

The live pilot and full run were executed with these commands (output paths resolve to Git-ignored `.local/` artifacts):

```sh
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --allow-live --dataset-sha256 a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5 --case metadata-deadline --strategy native_pdf --strategy parsed_document --max-requests 2 --output ../../.local/evaluation/synthetic-pilot.json
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --allow-live --dataset-sha256 a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5 --strategy native_pdf --strategy parsed_document --max-requests 16 --output ../../.local/evaluation/synthetic-full.json
```

The committed machine-readable results are [pilot](results/synthetic-pdf-v1-pilot.json) and [full comparison](results/synthetic-pdf-v1-full.json). They contain only synthetic source-derived predictions. Local originals are preserved under `.local/evaluation/`.

## Remaining milestone work

The runner and synthetic cohort are validated and the full synthetic paired comparison is recorded. Phase 5B remains unchecked in `ROADMAP.md`: the three real-world annotations still need human review and full-coverage approval; external processing and billable requests still need separate explicit authorization; the approved real-world comparison has not run. Results are insufficient to select a production extraction strategy.

## Offline rescoring and evaluator diagnostics (evaluation-v2)

The original live artifacts above are preserved without edits. Their `evaluation-v1` semantic scores are unsuitable as standalone correctness measurements: matching required byte-for-byte category/name/intent identity and exact semantic-field equality. Thus `tender title` versus `Tender name`, and case/punctuation differences, became one missing expected fact plus one unsupported prediction even when their values agreed. Exact equality also treated harmless value punctuation and case as different. The extraction predictions did not change; the revised numbers below are measurement corrections from deterministic offline rescoring, not improved model performance.

The evaluator now uses Unicode NFKC, case-folding, whitespace collapsing, and conservative sentence-edge punctuation trimming for text comparisons. Explicit identity aliases are category-scoped: tender/title/name labels under `tender_metadata`, and active contractor license under `eligibility`. It does not erase qualifiers such as minimum/maximum, negation, currency, units, date/time-zone text, intent, or candidate status. Identity aliases are applied one-to-one; normalized duplicates remain duplicates. Values not equal under this limited normalization remain incorrect and are surfaced for human review where they share an identity or category. A same-category unmatched pair is a review lead, not an asserted equivalence. No fuzzy matching or semantic judge is used.

Evidence now retains the original strict `quote_correct` metric and adds `quote_normalized_correct`, which compares Unicode-normalized, case-sensitive quotes after collapsing whitespace only. Both use the same denominator: predicted evidence references with a nonempty quote. Page correctness remains independent and matches an annotated physical page. Neither quote metric proves that a fact is semantically correct or that its cited source is authoritative.

### Rescored metrics

Quality is pooled over successful responses only. The full run has 9 expected and 9 predicted facts per strategy across five successful cases; the three failed cases are retained but have no predictions to score. Precision is matched facts / predicted facts, recall is matched facts / expected facts, and F1 is their harmonic mean. The revised evaluator confirms five exact-under-normalization facts for each strategy. Four remaining fact pairs per strategy (financial threshold/insurance and submission-document values) require human semantic review; they remain unmatched for the reported metrics. This small one-run cohort does not establish statistical significance.

| Full synthetic metric | Native PDF | Parsed document |
|---|---:|---:|
| Successful requests / planned | 5/8 | 5/8 |
| Execution coverage | 62.5% | 62.5% |
| Successful paired cases | 5/8 | 5/8 |
| Original semantic precision / recall / F1 (`evaluation-v1`) | 0/9 / 0/9 / 0% | 0/9 / 0/9 / 0% |
| Rescored precision / recall / F1 (`evaluation-v2`) | 5/9 / 5/9 / 55.6% | 5/9 / 5/9 / 55.6% |
| Strict quote correctness | 7/9 | 9/9 |
| Whitespace-normalized quote correctness | 9/9 | 9/9 |
| Page correctness | 9/9 | 9/9 |
| Expected uncertain facts scored | 0/0 | 0/0 |
| Duplicate predictions | 0 | 0 |

The pilot rescored from 0/2 to 2/2 facts for both strategies (precision, recall, and F1 all 100%); its strict and normalized quote scores are both 2/2 and page correctness is 2/2. It is one paired case and should not be generalized.

### Case findings and review queue

- `metadata-deadline`: both strategies match the title and deadline after label and representation normalization.
- `eligibility-license`: both match the extracted license condition after category-scoped identity normalization and text normalization.
- `evaluation-table`: both match both criteria and pages. Native PDF strict quotes are 0/2, but whitespace-normalized quotes are 2/2; parsed quotes are 2/2 under both metrics. This is formatting-only evidence quotation variation in this fixture, not a semantic correctness result.
- `financial-insurance`: both strategies have two same-category value pairs needing human semantic review. Revenue is expressed as a full minimum-threshold sentence versus a compact threshold; insurance is a full coverage sentence versus a compact amount. The evaluator deliberately does not parse away those procurement predicates.
- `submission-documents`: both strategies have two same-category value pairs needing human review. The predictions describe submission instructions while annotations use `required` and `three`; the observed source supports a possible equivalence, but the evaluator does not infer it from a broad substring rule.
- `explicit-absence`, `amendment-deadline`, and `ambiguous-scan`: both strategies failed with `invalid_structured_output` (6 of 16 requests). Execution outcomes are preserved, and these cases are excluded from successful-response quality denominators. Consequently the cohort has five completed pairs and three incomplete pairs.

The v2 output lists the raw expected/predicted values in `human_review_required`; it does not rewrite annotations or predictions. The uncertainty metric remains 0/0 on successful cases because the only expected ambiguous case failed before producing an output.

### Structured-output failure diagnosis

The original artifacts contain only the sanitized failure code; they do not retain provider response bodies, parsed JSON, or validation errors. The exact historical failure stage and field therefore cannot be identified. Inspection shows a common provider path for both strategies: a strict `_ProviderOutput` schema with required nullable fields, `document_kind`-dependent list selection, followed by domain contract validation. The domain contract intentionally requires a value for extracted candidates, an issue for ambiguous/conflicting/insufficient-context candidates, and a proposed value for update/add proposals. Tests now cover valid explicitly absent and ambiguous candidate outputs, valid amendment updates, invalid missing uncertainty/update fields, and invalid original/amendment field mixtures. These offline outputs pass/fail as expected, and the generated strict schema remains supported by the existing SDK schema-subset test. No concrete incompatibility was reproduced, so no prompt, provider schema, or domain invariant was changed. Shared failure across strategies is consistent with a common output-validation path but does not prove which path failed.

### Historical execution metadata limits

Artifacts were produced at revision `178d2b89034dc1498e6e43eec876a145db3018b3`, before the later additive cached-input/reasoning-token serialization correction. Those two historical token categories remain unknown and are not reconstructed. Full-run known input/output token subtotals are 4,781/1,032 (native) and 4,931/892 (parsed), each available for 5/8 requests; complete totals are null because metadata is missing for three failures. Successful-response provider duration sums are 24.462 s native and 21.576 s parsed (5/8 available). All-attempt duration, including preparation and failed attempts, is 39.342 s native and 35.095 s parsed (8/8 available). Parsed input preparation sums are 0.0054 s native and 0.0919 s parsed; parsing duration is part of parsed total duration. Failed-response usage and provider duration are unavailable. Cached/reasoning counts and total request cost remain unavailable. The prior dated estimated API cost in the original report remains only a successful-usage estimate, not a bill amount; it excludes unavailable failed-response usage and missing cache details.

### Rescore artifacts and reproduction

The separately versioned files preserve each original prediction, outcome, metadata, original per-case evaluation, and experiment identifier while adding v2 per-case evaluations and aggregate summaries:

- [Pilot evaluation-v2](results/synthetic-pdf-v1-pilot-evaluation-v2.json), derived from experiment `90b6a425-9b6c-4564-b3a7-e720e8a14837`.
- [Full evaluation-v2](results/synthetic-pdf-v1-full-evaluation-v2.json), derived from experiment `793c6089-db5d-4e19-8cb7-e7348ea9cafd`.

Rescoring is deterministic and makes no provider calls. Reproduce it from `apps/api`:

```sh
uv run --locked python -m app.extraction.rescore evaluation/synthetic-v1/dataset-pdf-v1.json evaluation/results/synthetic-pdf-v1-pilot.json evaluation/results/synthetic-pdf-v1-pilot-evaluation-v2.json
uv run --locked python -m app.extraction.rescore evaluation/synthetic-v1/dataset-pdf-v1.json evaluation/results/synthetic-pdf-v1-full.json evaluation/results/synthetic-pdf-v1-full-evaluation-v2.json
```

No targeted live validation was run. A future diagnostic run, after separate request authorization, should first dry-run the three failing synthetic cases under both strategies (6 planned requests):

```sh
cd apps/api
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --dry-run --case explicit-absence --case amendment-deadline --case ambiguous-scan --strategy native_pdf --strategy parsed_document --max-requests 6
```

Only after reviewing that dry run and obtaining fresh authorization, the bounded live command would be:

```sh
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --allow-live --dataset-sha256 a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5 --case explicit-absence --case amendment-deadline --case ambiguous-scan --strategy native_pdf --strategy parsed_document --max-requests 6 --output ../../.local/evaluation/synthetic-failure-diagnostics-v1.json
```

Its settings must pass the runner's zero-retry preflight. The six requests would distinguish whether failures persist but cannot recover historical response bodies. No CanadaBuys content was processed. Real-world annotation review and explicit external-processing/billing approval remain outstanding; the Phase 5B comparison milestone stays unchecked and strategy selection remains premature.

### Prompt-v2 targeted validation (2026-12-01)

The implementation at revision `5999c27993f94ef386e1957e474ab68a50e1745f` was verified on `feat/procurement-extraction` with a clean worktree before execution. The live targeted run used model `gpt-6.1-terra`, prompt `procurement-extraction-v2`, evaluator `evaluation-v2`, experiment schema 2, zero retries, and the same pinned PDF dataset fingerprint (`a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5`). Contract fingerprint: `13f8bc9feaf5f1e97830b6b9b1264af75db5f31ddcc41479f7bcdee11850232f`; provider schema fingerprint: `e0f6679fbf83c671078e3e712985ec85eb1a260cbdcb2ff9acc7a02d83bcaa66`. Effective prompt fingerprints: native PDF `fd80f7349c491166b55c0461c8f4eba54aaba22fbb4536e397e21f928813d590`; parsed document `29933a2a30efb9dfd436884e72b75af42c06e4fc88cb0635429f3ec852dc70ba`. Ground truth was not provided to requests; the experiment runner sends source inputs and shared instructions only. Runtime artifacts are Git-ignored under `.local/evaluation/`.

The targeted experiment is preserved independently at `.local/evaluation/synthetic-v2-targeted.json` (experiment `3e417810-aefa-4a0a-a9ef-b094a1389779`) with deterministic rescore at `.local/evaluation/synthetic-v2-targeted-evaluation-v2.json`. All six planned requests completed with provider execution `completed`, contract-valid predictions, and matching requested/returned model identifiers. The schema conversion path had no invariant failures, so there are no sanitized invariant diagnostics. No retries occurred. Since these three cases were historical structured-output failures, the measured structured-output validation coverage changed from 0/6 in prompt-v1 to 6/6 in this targeted prompt-v2 run. This establishes that these requests now pass the current conversion contract; it does not establish the exact historical failure cause.

| Targeted evaluation-v2 metric | Native PDF | Parsed document |
|---|---:|---:|
| Provider-completed / planned | 3/3 | 3/3 |
| Contract-valid / provider-completed | 3/3 | 3/3 |
| Precision / recall / F1 | 1/4 / 1/3 / 28.6% | 1/4 / 1/3 / 28.6% |
| Strict evidence quotes | 4/6 | 3/5 |
| Whitespace-normalized evidence quotes | 4/6 | 3/5 |
| Evidence pages | 4/6 | 3/5 |
| Uncertainty correct | 0/1 expected; 1 predicted | 0/1 expected; 1 predicted |
| Human-review-required pairs | 2 | 1 |

The two strategies each produced the same explicit-absence candidate with correct status and exact quote/page, but the evaluator left its name mismatch as a same-category human-review pair; it is not counted correct pending review. Both strategies matched the amendment deadline update exactly (1/1 fact and evidence). In the targeted `ambiguous-scan` artifact, native PDF assigned the ambiguous certification item to `other_requirement`, emitted a second clarification candidate, and did not match the expected candidate. Targeted parsed input used the expected category but cited page 1 and described the issue differently; it also emitted a second clarification candidate. Page 1 explicitly describes the certification requirement as unclear, so this is a valid physical source reference even though the annotation selected the clarification sentence on page 2. The targeted outputs show a category/status mismatch and an unresolved candidate classification, not a demonstrably false quote. These are observations from that run, not invariant violations or proof of the historical failure's cause.

Known usage was 3,435 input / 711 output / 4,146 total tokens for native PDF and 3,725 / 577 / 4,302 for parsed input; cached input was 2,200 and 2,222, and reasoning output was 284 and 174 respectively. Usage was available for 3/3 requests per strategy. Provider latency summed to 19.646 s native and 13.357 s parsed. Input preparation summed to 0.0013 s and 0.0616 s respectively (parser duration is included in parsed preparation). Using standard rates on the [official GPT-6.1 Terra model page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) ($1/M uncached input, $0.05/M cached input, $5/M output), the token-based estimate is about $0.00490 native and $0.00450 parsed, $0.00940 combined. This estimate applies cached-input pricing to reported cached counts; it is not a bill amount and may differ for endpoint or account-specific pricing. The targeted scores cover only the three previously failing cases and are not comparable as full-cohort quality scores to the historical five-success-case metrics above. Historical prompt-v1 full-run evaluation-v2 remains 5/8 runner-success coverage, 5/9 precision and recall, F1 55.6% per strategy. The targeted run's 0/6 to 6/6 structural result is a coverage change on the selected cases; the rescored v1 quality figures are evaluator measurement corrections, not extraction changes.

The conditional full-cohort run was not executed: targeted outputs exposed unresolved ambiguity handling and unsupported extraction, so the semantic review gate was not met. No additional requests were made (6 of 22 authorized maximum). The artifact keeps all six case outputs and evaluation-v2 diagnostics. The old prompt-v1 artifacts and rescoring artifacts remain untouched. The old statement above that no targeted live validation had run is historical and superseded by this section.

Offline validation after the targeted run: `make check` passed (223 tests passed, 31 PostgreSQL integration tests skipped; web lint/format/build and API lint/format passed). The full-cohort run and its final validation are recorded below. The remaining Phase 5B blocker is human-reviewed, full-coverage real-world comparison; strategy selection remains premature and the roadmap milestone stays unchecked.

### Prompt-v2 full synthetic comparison (2026-12-01)

The full run was executed from the clean `feat/procurement-extraction` checkout at revision `d10e8c827c301cc10dc55a988fc36f246f4de5c2`, after a focused source review and explicit 16-request dry run. The eight PDF-backed cases contain 12 expected facts. Dataset, prompt-v2, contract, and provider schema fingerprints match the preceding targeted run recorded above. The run used `gpt-6.1-terra`, experiment artifact schema 2, `parsed-document-input-v1`, a 120-second request timeout, an 8192-token output limit, and zero retries. The provider received source inputs and shared extraction instructions; no annotations, expected outputs, notes, or scores were included. All cases were eligible; all 16 planned requests ran; requested and returned model identifiers matched on 16/16. There were no provider execution, authentication, configuration, quota, or infrastructure failures.

The raw experiment remains at `.local/evaluation/synthetic-v2-full.json`. The checked-in sanitized experiment is [synthetic-pdf-v2-full.json](results/synthetic-pdf-v2-full.json); it preserves predictions, outcomes, fingerprints, usage, and timing while omitting provider `request_id` and `response_id`. Its deterministic rescore is [synthetic-pdf-v2-full-evaluation-v2.json](results/synthetic-pdf-v2-full-evaluation-v2.json). Both artifacts have schema version 2 and experiment ID `c67e622c-181b-40fc-95ae-0ebc6aa30cd5`; the recorded repository revision is `d10e8c827c301cc10dc55a988fc36f246f4de5c2`. The original experiment's top-level evaluator label is incorrectly `evaluation-v1`; its per-record results were already produced by `evaluation-v2`. The rescored artifact reports `evaluation-v2` and retains identical predictions and per-record evaluation results. Historical prompt-v1 and targeted prompt-v2 outputs were not combined into this experiment.

#### Deterministic evaluation-v2 comparison

The evaluator pools successful outputs only. Prompt-v2 succeeded on all cases, so its official denominators are 12 expected and 13 predicted facts per strategy. Historical prompt-v1 succeeded on five cases and failed three pairs, leaving nine expected and nine predicted facts in its official quality denominators. Full-cohort fact recall below also counts all 12 dataset expected facts for both generations, so failed-case facts remain visible.

| Metric | Prompt-v1 native | Prompt-v1 parsed | Prompt-v2 native | Prompt-v2 parsed |
|---|---:|---:|---:|---:|
| Runner-success coverage (provider completion + valid extraction) | 5/8 (62.5%) | 5/8 (62.5%) | 8/8 (100%) | 8/8 (100%) |
| Contract-valid / attempted requests | 5/8 (62.5%) | 5/8 (62.5%) | 8/8 (100%) | 8/8 (100%) |
| Provider completion metadata | 5 confirmed; 3 unavailable | 5 confirmed; 3 unavailable | 8/8 completed | 8/8 completed |
| Successful-response facts (expected / predicted / matched) | 9 / 9 / 5 | 9 / 9 / 5 | 12 / 13 / 6 | 12 / 13 / 6 |
| Precision / recall / F1 (successful-response denominators) | 5/9 / 5/9 / 55.6% | 5/9 / 5/9 / 55.6% | 6/13 / 6/12 / 48.0% | 6/13 / 6/12 / 48.0% |
| Full-cohort fact recall (all 12 expected facts) | 5/12 (41.7%) | 5/12 (41.7%) | 6/12 (50.0%) | 6/12 (50.0%) |
| Strict evidence quote matches | 7/9 | 9/9 | 11/14 | 13/15 |
| Whitespace-normalized quote matches | 9/9 | 9/9 | 13/14 | 13/15 |
| Annotated evidence page matches | 9/9 | 9/9 | 13/14 | 13/15 |
| Human-review-required comparisons | 4 | 4 | 5 | 5 |
| Uncertain expected / predicted / correct | 1 / 0 / 0 (case failed) | 1 / 0 / 0 (case failed) | 1 / 1 / 0 | 1 / 1 / 0 |
| Duplicate / evaluator-unsupported candidates | 0 / 9 | 0 / 9 | 0 / 3 | 0 / 5 |

Historical evaluation-v1 reported zero matched facts among nine successful predictions. Rescoring those same predictions with evaluation-v2 gives five matches and F1 55.6%; this is an evaluator measurement correction, not an extraction change. Prompt-v2 improves contract-valid execution coverage from 10/16 to 16/16 requests and yields outputs for all cases that previously failed. This is an observed structured-output reliability improvement on this run, not proof of the historical failure causes. The successful-response F1 changed from 55.6% to 48.0%; the denominators differ because prompt-v2 includes every case. Full-cohort recall, counting facts from failed prompt-v1 cases, is 41.7% for v1 and 50.0% for v2. These small, single-run synthetic results do not establish statistical significance or universal strategy superiority.

The historical failed records carry `invalid_structured_output` but lack provider completion metadata, so provider-level completion for those six responses cannot be confirmed from the artifact. Contract-valid response coverage is known (10/16 versus 16/16). The case-level change is concentrated in the prior failures: `explicit-absence` now returns a correct absence status on both strategies (native matches; parsed name remains for review); `amendment-deadline` now returns a valid update on both (parsed matches; native differs only in target capitalization); and `ambiguous-scan` now returns contract-valid uncertainty candidates but still does not match the annotation. The five formerly successful cases remain semantically similar: title/deadline, license, and table facts score as matches; financial and submission candidates remain in semantic review. No broad semantic quality gain is established by this small comparison.

Evaluator `unsupported` counts are not hallucination judgments. Prompt-v2 has three native and five parsed unmatched candidates; none are duplicates. Five human-review-required comparisons remain for each strategy, and none is credited correct. Strict quote and page scores measure agreement with annotated references, not semantic truth. In `ambiguous-scan`, the annotation selects page 2, while page 1 also contains a valid supporting statement.

#### Per-case scores and source review observations

The deterministic scores above remain official. These source review observations are descriptive and are not approvals or alternate scores.

| Case | Native PDF | Parsed document | Source review |
|---|---|---|---|
| `metadata-deadline` | 2/2 facts, quotes, pages | 2/2 | Both identify title and deadline. |
| `eligibility-license` | 1/1 | 1/1 | Both identify the active license condition with evidence. |
| `financial-insurance` | 0/2; 2 review pairs | 0/2; 2 review pairs | Thresholds match source content. Compact annotation values and full-sentence predictions remain an unresolved comparison. |
| `evaluation-table` | 2/2; strict quotes 0/2, normalized 2/2 | 2/2 facts and quotes | Both identify scores; native quote spacing differs from annotation. |
| `submission-documents` | 0/2; 2 review pairs | 0/2; 2 review pairs | Both identify a signed offer and three references. “Submit …” values plausibly encode the annotated required items/count, but remain uncredited pending review. |
| `explicit-absence` | 1/1 | 0/1; 1 review pair | Both correctly mark bid security explicitly absent and cite the source. Parsed adds “requirement” to the candidate name; a representation difference, not a confirmed fact error. |
| `amendment-deadline` | 0/1; 1 review pair | 1/1 | Both give the correct update, value, and evidence. Native target capitalization differs; no semantic amendment error is confirmed. |
| `ambiguous-scan` | 0/1; 2 unmatched candidates | 0/1; 2 unmatched candidates | Both express uncertainty but use `other_requirement` versus annotated `mandatory_requirement`. Native uses `insufficient_context`; parsed uses `ambiguous`. The explanations differ. Both also extract “bidders should request clarification” as a requirement candidate. The sentence is source-supported as a bidder instruction, but whether it is a procurement requirement, an out-of-coverage instruction, or a derived action is unresolved; it is not automatically a hallucination. |

The full-run `ambiguous-scan` outputs differ from the targeted run: targeted parsed output used `mandatory_requirement`, while both full-run outputs use `other_requirement`. This per-run variability is preserved; targeted records do not contribute to full-run metrics. Source inspection confirms the physical page references (page 1 describes an unclear certification requirement; page 2 asks bidders to request clarification). The evaluator's lower page score means the reference differs from the annotated page, not that the cited page is nonexistent or unrelated. The extra clarification item quotes a bidder-facing instruction. The current original-document contract has no separate instruction slot; that is a domain modeling limit to consider during later taxonomy and human-review work, not a defect in the frozen experiment setup.

The amendment scores are distinct from source-level correctness: native's target string differs by capitalization and therefore fails exact evaluation-v2 identity; parsed matches. Both predictions express the same supported update. The expected annotation for submission documents and both predictions likewise differ in representation, but evaluator results remain unchanged pending human review. No annotations or evaluator rules were modified.

#### Usage, timing, and estimated cost

Usage was available on all 8/8 requests per strategy. Native used 9,581 input tokens (8,926 cached), 1,605 output, 11,186 total, and 477 reasoning tokens. Parsed used 10,021 input (9,271 cached), 1,574 output, 11,595 total, and 422 reasoning tokens. Provider latency totaled 42.006 seconds native and 42.866 seconds parsed; input preparation totaled 0.00385 and 0.08600 seconds. Parser duration is included in parsed preparation and is separately recorded in the artifact.

At the standard rates on the [official GPT-6.1 Terra model page](https://developers.openai.com/api/docs/models/gpt-6.1-terra) ($1/M uncached input, $0.05/M cached input, $5/M output), estimated token cost is $0.00913 native and $0.00908 parsed, $0.01821 combined. These are usage-based estimates, not billed amounts; endpoint or account adjustments are unknown. Historical prompt-v1 costs cannot be fully recovered because failed-response usage and cached-token details are absent.

#### Reproduction

The prior section's statement that the conditional full cohort was not run records the earlier targeted-only state. This full run supersedes that status. The live command below reproduces the exact configuration but makes 16 billable requests; a rerun requires fresh authorization:

```sh
uv run --locked python -m app.extraction.experiment evaluation/synthetic-v1/dataset-pdf-v1.json --allow-live --dataset-sha256 a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5 --strategy native_pdf --strategy parsed_document --max-requests 16 --output ../../.local/evaluation/synthetic-v2-full.json
```

Reproduce evaluation-v2 offline from `apps/api`:

```sh
uv run --locked python -m app.extraction.rescore evaluation/synthetic-v1/dataset-pdf-v1.json evaluation/results/synthetic-pdf-v2-full.json evaluation/results/synthetic-pdf-v2-full-evaluation-v2.json
```

The targeted prompt-v2 and historical prompt-v1 experiment/rescore artifacts remain preserved. No real-world documents were processed or annotations approved. The real-world comparison remains the blocker for completing the roadmap milestone; no production strategy is selected.

### Frozen prompt-v2 development baseline and provenance correction

The prompt-v2 full comparison is the frozen synthetic development baseline: model `gpt-6.1-terra`, prompt `procurement-extraction-v2`, evaluator `evaluation-v2`, current extraction contracts and provider schema, the existing synthetic dataset and historical artifacts, and zero automatic retries. Both strategies produced 8/8 contract-valid responses, 13 candidate facts against 12 expected facts, 6 matched facts, and F1 48%; each has five human-review-required comparisons. Token usage and timing are present for all 8/8 responses. These are one-run synthetic measurements, not a production strategy selection.

Provenance review confirmed a runner bug: `run_experiment` hard-coded the top-level `evaluator_revision` as `evaluation-v1` while `evaluate_case` used `evaluation-v2`. The original and rescored artifacts share the same experiment ID; all 16 paired records have identical predictions and per-record evaluation results. Only the top-level evaluator label differed. The original artifact remains untouched to preserve its recorded history. Future artifacts now take their revision from the active evaluator constant, with an offline regression test. No paid requests were repeated.

The frozen baseline does not establish semantic correctness. Evaluation-v2 uses deterministic matching and conservative normalization; it does not infer equivalent procurement meanings or adjudicate close unmatched facts. Evidence quote and page agreement measure correspondence with annotations, not source truth, correct target identity, or independent verification. Uncertainty performance has only one expected ambiguous fact in this dataset, and absence of an extracted candidate cannot establish that a requirement is absent. Contract coverage and this one synthetic sample do not address all real documents, amendment target resolution, sequential reconciliation, or human adjudication. These remain later-phase evaluation and verification work. The active evaluator is now evaluation-v3; it handles valid unresolved amendment proposals with no target description. Existing evaluation-v2 artifacts remain unchanged and keep their original revision metadata.

### CanadaBuys real-world review cohort (not approved)

The local source manifest and PDF bytes were checked against byte size, physical page count, SHA-256, and solicitation identity. The proposed manageable cohort remains the three short amendments (001: 2 pages; 003: 3 pages; 004: 2 pages), with original RFP (70 pages) reviewed for context but not added as an annotated case. The only original solicitation file supplied locally is the 70-page RFP; no shorter original for solicitation `1000420930` was found in the local package or official CanadaBuys search results. Sampling pages from that RFP would still send the full PDF under the existing native-PDF runner and would require a clearly partial, separately reviewed annotation. It is not included in the proposed cohort.

The local proposal dataset now includes visible cover facts for Amendments 001 and 003 as well as its previous answer-level proposals. It remains `annotation_reviewed: false` and `annotation_coverage: partial`; the modified fingerprint must be obtained from the dry run before any future authorization. All human-review materials, source PDFs, hashes, quotations, and proposal annotations remain under ignored `.local/`; the concise review packet is `.local/evaluation/canadabuys/1000420930/HUMAN-REVIEW.md`. No annotation is approved by this report. The three-amendment cohort covers amendment Q&A, clarifications, and selected cover facts; it does not cover original-document requirements or establish complete amendment history. Amendment 002 and any later records are not supplied.

The offline dry run for the current local dataset reports zero eligible cases and zero planned requests because the annotations remain unreviewed and partial. Subset dry runs report the same zero eligibility: 2 selected case-strategy runs for the Amendment 004 pilot, and 6 for the three-amendment comparison. After human review, corrections, full-coverage attestation, and separate approval for external processing and billable requests, rerun these dry runs, set `RW_DATASET_SHA256` to the new printed fingerprint, and use the bounded live commands below. The current fingerprint is included only to make the commands concrete; it will become stale after any annotation edit. The pilot and full-run limits are 2 and 6 requests; running both means at most 8 requests because the pilot case repeats. No real-world requests have been made or authorized.

From `apps/api`:

```sh
RW_DATASET=../../.local/evaluation/canadabuys/1000420930/amendment-proposals-dataset.json
RW_DATASET_SHA256=5fc37c3ea1baa8a4217e176805eb36f32262aab4aee6af00f78b26f5368fa7a2

# Two-request paired pilot: dry run
uv run --locked python -m app.extraction.experiment "$RW_DATASET" --dry-run --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 2

# Two-request paired pilot: live, only after separate approval
uv run --locked python -m app.extraction.experiment "$RW_DATASET" --allow-live --dataset-sha256 "$RW_DATASET_SHA256" --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 2 --output ../../.local/evaluation/canadabuys/1000420930/amendment-004-pilot.json

# Six-request full cohort: dry run
uv run --locked python -m app.extraction.experiment "$RW_DATASET" --dry-run --case cra-1000420930-amendment-001-proposal --case cra-1000420930-amendment-003-proposal --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 6

# Six-request full cohort: live, only after separate approval
uv run --locked python -m app.extraction.experiment "$RW_DATASET" --allow-live --dataset-sha256 "$RW_DATASET_SHA256" --case cra-1000420930-amendment-001-proposal --case cra-1000420930-amendment-003-proposal --case cra-1000420930-amendment-004-proposal --strategy native_pdf --strategy parsed_document --max-requests 6 --output ../../.local/evaluation/canadabuys/1000420930/amendment-comparison.json
```

Source usage remains unresolved for external AI processing and source-derived excerpt retention. CanadaBuys explains that tender notices may include documents and amendments ([viewing tender opportunities](https://canadabuys.canada.ca/en/support/viewing-tender-opportunities)); public access alone grants no conclusion about redistribution or model processing. Canadian Heritage's Crown Copyright guidance permits certain unchanged non-commercial reproductions unless a work says otherwise, but requires permission for adaptations and commercial reproduction ([Crown Copyright Request](https://www.canada.ca/en/canadian-heritage/services/crown-copyright-request.html)). It does not settle provider retention or AI processing. OpenAI API data controls describe abuse-monitoring retention and Zero Data Retention eligibility, but this evaluation has no approved project-specific retention configuration ([API data controls](https://developers.openai.com/api/docs/guides/your-data)). The PDFs and unapproved source-derived data remain Git-ignored; no document was sent to an external provider.

### Provisional application strategy decision

The extraction service now defaults to native PDF, with parsed-document input retained as an explicit strategy. This provisional choice follows the synthetic prompt-v2 comparison, where both strategies achieved 8/8 contract-valid responses, 6/12 matched facts, and 48% semantic F1 with comparable token usage and provider latency. It reflects architectural simplicity and limited synthetic evidence, not demonstrated real-world superiority. This decision supersedes earlier report-time statements that no production strategy had been selected; those statements remain as historical context. The deterministic parser remains independent infrastructure for evidence localization and subsequent verification. The real-world comparison milestone remains incomplete pending human-reviewed and scope-aligned annotations, external processing authorization, and comparable experimental configuration; no real-world request has been made.
