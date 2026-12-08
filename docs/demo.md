# Interactive demo

The [public demo](https://moolmin.github.io/tender-diff/) is the same web app in a read-only mode, replaying API responses recorded from the TenderDiff pipeline. It needs no backend, database, model provider, or credentials at viewing time. This guide covers its data, restrictions, snapshot generation, and deployment.

## Run and build

`VITE_APP_MODE` selects the mode: `live` (the default) or `demo`. Any other value fails at build and at startup. There is no automatic fallback from live to demo data.

```sh
cd apps/web
npm run dev:demo                          # demo mode on http://localhost:5173
npm run build:demo                        # static assets in apps/web/dist
npm run build:demo -- --base=/tender-diff/  # served from a sub-path
```

The full application continues to use `make dev-api` and `make dev-web` (see [Run locally](local-development.md#run-locally)). Live builds contain neither the demo snapshot nor the demo PDFs.

## What the demo contains

- **Tenders**: four municipal RFP sequences are present in the committed snapshot: City of Iqaluit 2024-RFP-O34, and Town of Lunenburg TOL2025006, TOL2025017, and TOL2026005. The snapshot includes 15 source PDFs. Attribution and official source URLs are recorded in `apps/api/demo/sources/*/source.json` and in the snapshot provenance. No redistribution license was verified. No affiliation with or endorsement by the issuers is implied. The TOL2026005 manifest explicitly says its documents and derived content are **not approved for public hosting**. Hosting the current snapshot and bundled PDFs requires the maintainer to resolve that conflict and confirm rights. Deployment does not establish redistribution rights.
- **Extraction**: recorded once from a live model (`gpt-6.1-terra`, `procurement-extraction-v4`, native PDF) and replayed through the extraction service.
- **Review decisions**: none of them is human review.
  - Original-document candidates are accepted by script only when the backend makes them eligible.
  - The maintainer's AI agent classified each amendment Q&A proposal as an addition or left it deferred, using the committed decision table in `apps/api/demo/sources/*/review-decisions.json`.
  - Ambiguous and unmatched evidence stays unresolved.
- **Evaluations**: the offline `synthetic-sequences-v1` runs with scripted fake providers. They validate the evaluation machinery only. They are not model results, and empirical evaluation remains pending.

## Supported and restricted functionality

Supported: tender navigation, search, filtering, and sorting; documents and source PDFs; extraction runs; verification results, evidence inspection, and recorded decision history; amendment history; current state and revisions; change comparison and derived analysis for recorded revision pairs; and evaluation runs and cases.

Restricted: operations that need the backend or would persist changes. These include creating tenders, registering documents, parsing, extraction, verification, recording decisions, establishing baselines, resolving or applying amendments, and exporting evaluation runs. These controls are disabled with the explanation "Available when running TenderDiff with its backend." Decision inputs are hidden, and recorded decisions stay visible. The data layer enforces the same rules: in demo mode, the shared API client never calls the network. It rejects any mutation with `demo_read_only` and any unrecorded read with `demo_snapshot_missing` ("This data is not included in the demo.").

## Refresh the snapshot

`make demo-snapshot` rebuilds the snapshot. It drops and recreates only the `tenderdiff_demo` and `tenderdiff_demo_eval_sandbox` databases, runs the offline evaluations, and then runs `apps/api/scripts/demo_snapshot.py`. That script drives every source sequence through the real in-process API and writes `apps/web/src/demo/snapshot.json` and `apps/web/src/demo/documents/`. The generator:

- refuses any other database;
- verifies PDF digests and evidence and state references;
- rejects local paths, hosts, keys, and any email address that does not appear in the source PDFs.

Identifiers and timestamps change between runs.

Live extraction is recorded once, explicitly, and is never part of `make demo-snapshot`:

```sh
cd apps/api
set -a; . ../../.env; set +a
uv run --locked python scripts/demo_snapshot.py record --allow-live --max-calls N
```

The `record` command reads new sources from `.local/demo-source/`. It refuses to overwrite a recording, makes no retries, and leaves a `.pending` marker if a call is interrupted, so an unaccounted call cannot happen silently.

## Static hosting

The build is static. Assets, PDFs, and router paths respect Vite's `--base`. Direct navigation and refresh on a nested route need the host to serve `index.html` for unknown paths under the base (an SPA fallback); without it, deep links return the host's 404. The snapshot is about 20 MB uncompressed (about 1.1 MB gzipped), so serve it with compression.

The repository deploys the read-only demo to GitHub Pages after the `CI` workflow passes for the current `main` commit, using `.github/workflows/deploy-pages.yml`. The workflow builds with the repository sub-path, adds the SPA fallback, and publishes `apps/web/dist`. To enable it, set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. After the first successful run, the site is available at `https://moolmin.github.io/tender-diff/`. This is a static demo; it does not deploy or connect the API. A new push to `main` publishes a new version only after CI passes.
