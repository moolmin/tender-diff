# Targeted Structured Output Reliability Validation

## Run

- Experiment: `7cd0f4ba-50ea-4d7b-9176-81eead53ac0b`
- Artifact: `.local/experiments/targeted-structured-output-2026-12-01.json` (Git-ignored)
- Branch: `feat/procurement-extraction`
- Evaluator improvements: committed at `0707958` (`fix(eval): improve semantic matching and evidence scoring`)
- Dataset fingerprint: `a7fa2caaaa9ad058e667c7ebdc5a4c9bc0c61b47079dd43c63d5de37fe7b5dc5`
- Contract fingerprint: `13f8bc9feaf5f1e97830b6b9b1264af75db5f31ddcc41479f7bcdee11850232f`
- Prompt version: `procurement-extraction-v1`
- Prompt fingerprints: native PDF `8ee78a9f399061daf823f8c419f4d5bf79de3f12ee8d581353906991c9946fe7`; parsed document `2b1b3f98e5616148a9f73777ae3f44ad1e8ff97b3730763bab7de639aa11b497`
- Requested model: `gpt-6.1-terra`; retry limit: `0`
- Cases: `explicit-absence`, `amendment-deadline`, `ambiguous-scan`; strategies: `native_pdf`, `parsed_document`
- Requests: 6 planned, 6 attempted. No retries or follow-up requests.

The targeted dataset, prompts, and contracts match the fingerprints in the existing full comparison and evaluation-v2 report. Those historical artifacts remain unchanged. This is a separate experiment; its results are not merged into either historical result.

## Outcomes

All six requests returned provider-parsed structured data that failed conversion to the extraction contract at `cross_field_validation`. No validated extraction output was available, and no semantic/evidence score can be interpreted as extraction quality.

| Case | Strategy | Outcome and safe diagnostic | Evaluation | Timing and usage |
| --- | --- | --- | --- | --- |
| explicit-absence | native_pdf | Failed: `invalid_structured_output`; `cross_field_validation`; `value_error` at `original.requirements[0]` | F1 0; no validated candidates | Total 5.726 s; provider time and tokens unavailable |
| explicit-absence | parsed_document | Failed: same stage and path | F1 0; no validated candidates | Total 3.861 s; provider time and tokens unavailable |
| amendment-deadline | parsed_document | Failed: `invalid_structured_output`; `cross_field_validation`; no safe path/code retained | F1 0; no validated candidates | Total 4.864 s; provider time and tokens unavailable |
| amendment-deadline | native_pdf | Failed: same stage; no safe path/code retained | F1 0; no validated candidates | Total 6.081 s; provider time and tokens unavailable |
| ambiguous-scan | native_pdf | Failed: `invalid_structured_output`; `cross_field_validation`; no safe path/code retained | F1 0; no validated candidates | Total 5.417 s; provider time and tokens unavailable |
| ambiguous-scan | parsed_document | Failed: same stage; no safe path/code retained | F1 0; no validated candidates | Total 5.308 s; provider time and tokens unavailable |

The configured requested model was `gpt-6.1-terra` for every request. Per-record requested/returned model identifiers, response IDs, provider duration, and token usage are absent because the runner only records those fields on successful extraction. They cannot be reconstructed from this artifact. The validated outputs are all `null`. Evaluator precision and recall are 0 for these failed records; page and quote denominators are 0. `ambiguous-scan` had one expected uncertainty item and zero predicted items.

## Failure assessment

- **Confirmed:** each response reached contract conversion and failed cross-field/domain validation, rather than source preparation or an authentication, transport, or provider request failure.
- **Confirmed for explicit-absence:** the failing contract path was the first original requirement. The recorded generic `value_error` does not identify which invariant failed.
- **Not recoverable for amendment-deadline and ambiguous-scan:** the run recorded neither validation paths nor invariant codes. The amendment may have violated the document-kind partition or a proposal invariant; the ambiguous candidate may have omitted the issue required by an uncertain status. These remain hypotheses.
- **Historical failures:** these observations do not establish the root cause of the three historical failures. The earlier artifacts recorded only `invalid_structured_output`, so exact stage equivalence cannot be demonstrated.
- Nullable values, explicit absence, uncertainty issues, amendment intent/targets, previous/proposed values, and document-kind selection were not validated as outputs because conversion failed. The provider-facing schema accepted a structured response, but did not enforce all domain invariants represented by the cross-field validators.

## Diagnostic correction and comparability

The live artifact was produced before the post-run diagnostic correction. It cannot be backfilled with details that were not stored. Offline instrumentation now maps known invariant failures to fixed safe codes and retains only code/path pairs; unknown provider-supplied keys are redacted. It does not retain exception messages, response payloads, credentials, or authorization headers. The runner also stops remaining cases after authentication, configuration, quota, timeout, network, or provider-wide failures.

The correction changes diagnostic recording and stop behavior only. Prompt and contract fingerprints are unchanged, so the extraction configuration remains comparable, but future artifacts have a richer diagnostic schema and should be labeled separately. No prompt/contract correction was made, no validation was weakened, and no paid request was made after the run.

## Validation and next steps

- Focused provider and experiment tests before the final diagnostic test: **35 passed**.
- `make check`: **passed**; 200 backend tests passed, 31 PostgreSQL integration tests skipped; web lint, formatting, and production build passed.
- `git diff --check`: **passed**.
- Historical evaluation-v2 artifacts and rescoring results: unchanged.
- Further live validation: **not performed**. A future request would require separate authorization and an artifact schema capable of retaining error metadata before retrying these cases.
- A new full synthetic comparison: **not justified yet**. First add offline tests for the now-specific invariant diagnostic codes and decide whether to correct the provider-facing contract/schema or prompt based on the missing safe codes. Any such correction requires separate live approval; do not retry these cases automatically.
- Real-world evaluation blockers: the targeted synthetic cases fail contract conversion; error-specific diagnostics need confirmation, and real-world annotations/cases must be reviewed before the roadmap comparison milestone can be completed.
- Recommended Conventional Commit, if committing these changes: `fix(extraction): diagnose structured output validation failures`.
