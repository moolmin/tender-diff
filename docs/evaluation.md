# Evaluation guide

Phase 9 provides two reproducible evaluation modes:

- **Extraction Strategy** compares `native_pdf` with `parsed_document` for extraction quality and operational measurements.
- **End-to-End Comparison** compares the LLM-only baseline with the complete TenderDiff pipeline under `tenderdiff_policy_reviewer` (simulated policy) and `tenderdiff_oracle_reviewer` (oracle-assisted upper bound). The `tenderdiff_human_reviewer` condition is defined but unavailable; no genuine human decisions are recorded.

Both modes use `reliability-scoring-v1`. Results distinguish `scored` cases from `all_cases`; undefined metrics are `null` (shown as `n/a`), `not_applicable` is shown as “Not applicable,” and a method with no cases in the selected view shows “No scored cases.” Results are grouped by cohort and split and are never pooled across those groups. Execution is CLI-only (D9); the API and Evaluations workspace only inspect recorded results.

## Local setup

From the repository root, start and migrate the application database, then create offline runs as described below:

```sh
make db-up
make db-migrate
```

`make dev-web` serves the app on port 5173 and proxies `/api` to `http://127.0.0.1:8000`. `make dev-api` serves port 8000 with `--reload`; a running dev API picks up the evaluation routes without a restart. Restart a server started without `--reload`. Evaluation routes share the trusted-local API boundary and are registered only when `DOCUMENT_API_ENABLED=true`.

Run history is stored in `evaluation_runs` in the application database selected by `DB_NAME` (default `tenderdiff`). The development database must be migrated through `ab91c7d4e620` after `b5e2c8f1a903`. Before that migration, `/api/evaluations/runs` returns `503 persistence_unavailable` and the page shows its error state with Retry. After migration, no runs produce the “No experiment runs yet” empty state and CLI example.

End-to-End runs write pipeline data only to a separate sandbox database. Create and migrate it from the repository root, with PostgreSQL running and `.env` configured:

```sh
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" -O "$DB_USER" tenderdiff_eval_sandbox'
cd apps/api
set -a
. ../../.env
set +a
DB_NAME=tenderdiff_eval_sandbox uv run --locked alembic upgrade head
```

Set `EVALUATION_DATABASE_URL` to that sandbox, for example `postgresql+psycopg://<user>:<password>@127.0.0.1:5432/tenderdiff_eval_sandbox`. The runner refuses the application database. Sandbox files default to `.local/evaluation/sandbox-storage` and can be redirected with `EVALUATION_STORAGE_ROOT`. The sandbox holds pipeline rows and blobs; persisted run artifacts go to the application database selected by `DB_NAME`. To persist runs in a separate evaluation-only database, set `DB_NAME` accordingly and run the API with the same `DB_NAME` to inspect them.

`EVALUATION_DATASETS_ROOT` controls expected-output lookup for API case detail and defaults to `apps/api/evaluation`. If the dataset is missing or its fingerprint differs, expected data is `unavailable`; predictions remain visible.

After starting the web and API servers, open [http://localhost:5173/evaluations](http://localhost:5173/evaluations).

## Offline commands

Run commands from `apps/api` with `.env` available. Offline mode uses scripted fake providers and makes no provider calls. Output below is kept under ignored `.local/` storage.

```sh
uv run --locked python -m app.evaluation run --mode extraction evaluation/synthetic-sequences-v1/dataset.json --output ../../.local/evaluation/extraction.json
uv run --locked python -m app.evaluation run --mode end_to_end evaluation/synthetic-sequences-v1/dataset.json --output ../../.local/evaluation/end-to-end.json
```

Add `--persist` to store the redacted canonical artifact and digest in `evaluation_runs`. Without it, `--output` writes an unredacted local artifact. For End-to-End execution, configure the isolated `EVALUATION_DATABASE_URL` first; pipeline rows are written only to that sandbox.

Preflight without executing a run:

```sh
mkdir -p ../../.local/evaluation
uv run --locked python -m app.evaluation run --mode extraction evaluation/synthetic-sequences-v1/dataset.json --dry-run --output /dev/null > ../../.local/evaluation/extraction-plan.json
uv run --locked python -m app.evaluation run --mode end_to_end evaluation/synthetic-sequences-v1/dataset.json --dry-run --output /dev/null > ../../.local/evaluation/end-to-end-plan.json
```

Dry-run prints the plan to stdout and writes nothing to `--output`; the redirection above saves the plan.

The CLI also accepts `--case` (repeatable), `--strategy` (repeatable), `--condition` (repeatable), and `--include-held-out`. Held-out cases are excluded unless explicitly included, and runs that include them require a clean Git working tree. Extraction strategies are `native_pdf` and `parsed_document`; End-to-End conditions default to `tenderdiff_policy_reviewer` and `tenderdiff_oracle_reviewer`.

To rescore or export an existing persisted run, use its UUID:

```sh
uv run --locked python -m app.evaluation rescore RUN_ID --dataset evaluation/synthetic-sequences-v1/dataset.json --output ../../.local/evaluation/rescored.json
uv run --locked python -m app.evaluation export RUN_ID --output ../../.local/evaluation/export.json
```

Rescore refuses runs whose quotes were redacted. Exported canonical bytes have the same digest as the stored artifact.

## Inspecting results

Run selection is URL-owned (`?run=`). The workspace keeps cohort and split comparisons separate, shows unavailable metrics as `n/a`, labels the oracle condition as an upper bound, and labels offline provider results `Scripted fake`. TenderDiff-only diagnostics remain separate from method comparisons. Case detail shows expected and predicted states by document, operations, evidence references, decisions, execution details, and flags. Per-item outcomes (for example correct, wrong value, missing, extra, or not detected) come from the scorer through the API and are cross-checked against the stored score; when the dataset is unavailable, its fingerprint or the scoring version differs, or the check fails, outcomes are shown as unavailable rather than recomputed. Use the run's Export action to retrieve its canonical artifact. See [DESIGN.md, “Evaluations”](../DESIGN.md#evaluations) for display conventions.

## Live runs and cost

Live runs are gated and are not authorized in the repository's current state. A live invocation requires `--allow-live`, a matching `--dataset-sha256` copied from dry-run, a `--max-requests` ceiling covering every planned call, zero retries, and eligible real-world annotations. Real-world use additionally depends on annotation and rights gates below.

For `synthetic-sequences-v1` with the default development-split selection, dry-run plans **24** Extraction Strategy requests (two strategies over selected documents) and **17** End-to-End requests. A cost estimate requires an explicit dated JSON pricing file supplied with `--pricing`, shaped like this:

```json
{
  "source": "pricing source",
  "retrieved_at": "YYYY-MM-DD",
  "currency": "currency code",
  "models": {
    "model identifier": {
      "input_per_million": "<input rate>",
      "cached_input_per_million": null,
      "output_per_million": "<output rate>"
    }
  }
}
```

Replace the rate placeholders with numeric rates; the model's `cached_input_per_million` may be omitted or `null`. Conceptually, total cost is planned requests × measured per-request token usage × the applicable pricing rates, with input, cached-input, and output tokens priced separately. The implementation sums measured token counts against the corresponding per-million rates. Without applicable pricing or complete measured usage, cost stays `null`; no measured live token usage exists yet. Dry-run can show the planned request count, but token usage is not known before execution.

## Real-world data and permissions

Real-world manifests require explicit `artifact_storage_permitted` and `quote_redistribution_permitted` booleans; both deny by default and only JSON `true` grants permission. Licence text is recorded but never parsed. Redaction is applied before storage and export and again on API reads. Restricted documents and local evaluation artifacts belong under ignored `.local/` paths.

### Extraction prompt versions and comparison plan

`procurement-extraction-v3` requires each evidence quote and amendment target quote to be an exact, contiguous excerpt from one source location. It forbids paraphrase, ellipses, and joining noncontiguous text, table cells, columns, or labels and values. Separate locations use separate evidence items; when a value has no contiguous supporting excerpt, its quote and target quote stay null and an ungrounded value is marked uncertain. Earlier `procurement-extraction-v2` runs keep their recorded prompt version and fingerprint. The schema and contract fingerprint did not change, so stored run artifacts continue to validate and existing rescoring behavior is unchanged. Prompt tests check instruction text and provenance only: they do not demonstrate improved live model behavior, and no live comparison was run. Since `procurement-extraction-v4`, new runs prefer an excerpt that is unique on its page and extend a repeated bare value only with adjacent same-line text; one live product run on a real RFP produced no ambiguous quotes (previously 7 of 45 under v3), but the model also grouped the affected rows differently, so this is not evidence of improvement.

The planned comparison is prior native-PDF v2 versus revised native-PDF v3 versus parsed-document v3, using the same documents, output contract, model, verification policy, and parser version. Record each prompt version and fingerprint, verification policy, parser version, model identifier, and run metadata. Report extraction quality, source matching, semantic correctness, acceptance eligibility, false acceptance, review burden, and reconciliation as distinct metrics. Live execution requires separate budget authorization (O2) and human annotation (O1). A hybrid input strategy is a later experiment only. Verification `source-match-and-bounded-semantics-v3` also matches quotes inside individual parsed table cells, so source-match and eligibility rates recorded under v2 are not directly comparable with v3 rates. On the read-only Shuttle original, recomputing the same 49 clues under v3 kept all 37 v2 page-text matches identical and added 3 unique table-cell matches. This is a deterministic recomputation, not a model or quality result.

## Limitations and open work

Both modes have completed synthetic functional validation: the offline lifecycle (run, persist, inspect, rescore, export) works end to end on `synthetic-sequences-v1` with deterministic `scripted_fake` providers. That dataset is fictional, its ground truth is authored by construction rather than human reviewed, and scripted results are not model results. Under observed limitation V10, sentence-level evidence quotes kept original candidates ineligible under `human-review-readiness-v1`. Under `human-review-readiness-v2`, uniquely matched free-text candidates become eligible for explicit human judgment, and under `-v3` so do normalized scalars quoted within a sentence; the simulated `policy-reviewer-v2` defers both and accepts only deterministically supported ones, so it may still accept nothing on this data; the oracle reviewer may accept them when they align with ground truth. Runs recorded under different verification, policy, or reviewer versions must not be compared without recording those versions. Under V9, the evaluation reviewers target requirements only, so metadata facts are not amended in these runs (an explicit reviewer-selected fact update now exists outside evaluation). Human-annotated real-world sequences remain open (O1), live provider runs lack budget authorization (O2), and redistribution or external-processing rights are not established (O3). These results do not support significance or superiority claims.
