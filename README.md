# TenderDiff

Evidence-first procurement change intelligence.

TenderDiff aims to maintain an auditable view of a tender as original procurement documents and successive amendments evolve. It identifies meaningful changes, preserves source evidence, and surfaces actionable information without treating unsupported interpretations as authoritative facts.

## Status

Early development. The Phase 7 backend provides deterministic evidence verification, append-only human review decisions, baseline initialization, explicitly ordered amendment reconciliation (including later confirmation of an unknown amendment order), and authoritative state/history reconstruction. Effective review authorization supports explicit inline supersession. Deterministic change analysis classifies materiality and produces evidence-backed summaries and derived action items. Typed APIs support these workflows for trusted local use. They have no authentication or resource authorization; OCR is assessed but not executed; coverage remains unknown without an explicit processing selection; and no real-world accuracy claims have been established. The web app (Phase 8) provides a tender workspace over these APIs: tender management, document registration and processing, source PDF access, verification and evidence inspection, original review and baseline, amendment reconciliation, current state and revision history, changes and derived analysis, and a tender overview. Phase 9 adds an evaluation harness with Extraction Strategy and End-to-End Comparison modes, versioned run persistence with rescoring and export, a read-only evaluation API, and the Evaluations workspace. Both modes have completed synthetic functional validation with deterministic fake providers; real-world and live-model empirical evaluation remains pending (see the [evaluation guide](docs/evaluation.md)). See [Local document API](docs/document-api.md) for API behavior and the security boundary.

## Getting started

### Prerequisites

- Node.js 22.12+ and npm (Node 22 LTS recommended)
- Python 3.12 (managed by uv if necessary)
- [uv](https://docs.astral.sh/uv/)
- GNU Make (optional; the app-level commands below can be used directly)

### Install dependencies

From the repository root, use `make bootstrap` for the initial setup if lockfiles are not present. This resolves dependencies and creates `apps/web/package-lock.json` and `apps/api/uv.lock`. Commit both lockfiles. After they are committed, use `make install` for reproducible installs.

Equivalent commands for the initial setup:

```sh
(cd apps/web && npm install)
(cd apps/api && uv sync)
```

For subsequent checkouts, use `npm ci` and `uv sync --locked` in their respective directories. Update lockfiles deliberately when dependencies change.

### Run locally

Run the following commands in separate terminals, from the repository root:

```sh
make dev-api
```

```sh
make dev-web
```

Without Make, run `uv run --locked uvicorn app.main:app --reload --host 127.0.0.1 --port 8000` from `apps/api` and `npm run dev` from `apps/web`.

Open [http://localhost:5173](http://localhost:5173). The root route redirects to the Tenders workspace. The development server proxies `/api` requests to the local API.

- Health: [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health)
- API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

The API exposes health checks by default; trusted-local document endpoints are disabled unless `DOCUMENT_API_ENABLED=true`. The default health endpoint does not require a database or model API key. To override the browser-facing API base URL or configure local PostgreSQL, copy `.env.example` to `.env` at the repository root. Variables prefixed with `VITE_` are public browser configuration; never place secrets in them. The local Vite proxy is not a production deployment configuration.

#### Evaluations

1. Start PostgreSQL with `make db-up`.
2. Apply migrations with `make db-migrate`.
3. Generate offline evaluation runs with the [evaluation guide](docs/evaluation.md).
4. Open [http://localhost:5173/evaluations](http://localhost:5173/evaluations).

### Synthetic lifecycle validation

The dev-only lifecycle fixture creates fictional WM-2027 PDFs and can record setup-only extraction through the real extraction service using `FakeExtractionProvider` (deterministic; no LLM calls). From `apps/api`, with the local `.env` configured:

```sh
cd apps/api && set -a && . ../../.env && set +a && uv run --locked python scripts/lifecycle_fixture.py pdfs /tmp/wm-2027
cd apps/api && set -a && . ../../.env && set +a && uv run --locked python scripts/lifecycle_fixture.py extract DOCUMENT_ID original
```

Replace `DOCUMENT_ID` with the registered source document UUID and use `original`, `amendment-1`, or `amendment-2` for the extraction key. Enable `DOCUMENT_API_ENABLED=true` to use the fixture with the UI. The supported walkthrough is: create a tender → register and parse the original → extract (setup command) → verify, decide, and establish the baseline → defer/supersede/apply amendment 1 with a category → apply amendment 2 → inspect Changes and Analysis. The fixture is not exposed through a product API.

### PostgreSQL (local development)

Copy `.env.example` to `.env`; its database credentials are for local development only. Start PostgreSQL with `make db-up`, check readiness with `make db-status`, and stop it with `make db-down`. PostgreSQL 18.7 uses the persistent `postgres_data` named volume. Stopping the service preserves data. `docker compose down -v` deletes the local volume and all database data.

The API uses synchronous SQLAlchemy with Psycopg 3. Database settings use `DB_*` variables from `.env` or the process environment. Apply the reviewed procurement schema with `make db-migrate`. For PostgreSQL integration tests, first create the isolated test database with `make db-test-prepare`, then run `make db-test`; tests require `TEST_DATABASE_URL` and refuse databases other than `tenderdiff_test`. See [database infrastructure and migration guidance](docs/database.md) and the [procurement persistence model](docs/persistence.md).

The extraction provider is optional and is not initialized during application startup. To explicitly call it, configure `OPENAI_API_KEY` and `LLM_MODEL` in the local `.env`; `.env.example` documents the supported settings. Its initial example is `gpt-6.1-terra`, a choice balancing document understanding and cost that remains subject to comparative evaluation; no procurement extraction accuracy advantage has been established. OpenAI documents Responses, image input, and Structured Outputs support for this model, and Responses PDF inputs provide document text and page images ([model capabilities](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [file inputs](https://developers.openai.com/api/docs/guides/file-inputs), [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)). Requests accept bounded inline PDF bytes or exact supplied text and require caller-provided instructions. Application byte limits do not guarantee that the encoded request or extracted PDF content fits the model context limit. The provider supplies no tools; document content remains untrusted input, and returned candidates are validated but unverified. Provider calls transmit document content to OpenAI; requests set `store=false`, but this does not guarantee zero retention. OpenAI's API data controls describe default abuse-monitoring retention and temporary response handling; see [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data). The SDK request timeout is not an end-to-end execution deadline; retries default to zero and can be bounded with `LLM_RETRY_LIMIT`. Offline tests use mocked SDK responses and never make provider calls. Earlier live runs used synthetic documents and are recorded in [the comparative evaluation](apps/api/evaluation/COMPARATIVE-RESULTS.md); they do not establish real-world superiority. Live provider requests are not part of routine checks, and real-world comparative validation remains incomplete.

## Development

| Command | Purpose |
| --- | --- |
| `make lint` | Lint both apps |
| `make format` | Format both apps |
| `make format-check` | Check formatting |
| `make typecheck` | Type-check the web app |
| `make test` | Run frontend (Vitest) and backend (pytest) tests |
| `make db-up` / `make db-down` / `make db-status` | Start, stop, or inspect local PostgreSQL |
| `make db-migrate` | Apply reviewed Alembic migrations |
| `make db-test-prepare` / `make db-test` | Create the isolated local test database and run PostgreSQL integration tests |
| `make build` | Build the web app |
| `make check` | Run all validation checks |

Make is a convenience layer. The native commands remain available in each app: `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm test`, and `npm run build` in `apps/web`; `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, and `uv run --locked pytest` in `apps/api`.

For phase planning and authorized milestone execution, use the [milestone development skill](.agents/skills/milestone-development/SKILL.md) with `ROADMAP.md` and the relevant plan in `docs/plans/`. Optional project-scoped planner, implementer, and reviewer role instructions live in `.codex/agents/`; the supervisor (agent session or human) owns validation, roadmap updates, and explicitly authorized Git checkpoints.

## Repository layout

```text
apps/
  api/    FastAPI application and backend tests
  web/    React and TypeScript application
```

Each app owns its manifest and lockfile. The root Makefile provides shared commands without coupling the package managers. Keep local procurement documents, secrets, and experimental output in the ignored `.local/` directory. Only publish fixtures with appropriate rights and no private information.

## Technology direction

The foundation uses React, TypeScript, Vite, TanStack Router, Tailwind CSS v4, shadcn/ui, FastAPI, Pydantic, and pytest. Document intelligence, evidence workflows, and evaluation continue to be introduced incrementally.

### Document storage

The ingestion service accepts PDF files only. It checks a case-insensitive `.pdf` filename, the `%PDF-` signature, and basic structural readability with pdfplumber. The default limits are 25 MiB (`MAX_FILE_SIZE_BYTES`) and 300 pages (`MAX_PDF_PAGES`). Empty, malformed, encrypted, or over-limit PDFs are rejected. Valid scanned or image-only PDFs are accepted. MIME type is advisory and does not prove the file format.

Original bytes are stored unchanged under their SHA-256 digest in the local content-addressed store. `DOCUMENT_STORAGE_ROOT` selects its application-controlled root, which defaults to `~/.local/share/tenderdiff`; it must be outside the repository and not writable by untrusted users. Publication requires hard-link support on the root filesystem. Ingestion reuses a source document for the same tender and content hash when kind and amendment order agree; a different filename does not create a second logical document. Reusing the same bytes with conflicting metadata, or occupying an existing original/amendment-order slot with different bytes, is a conflict. Different tenders can refer to the same physical blob.

The `app.parsing.parse_pdf` layer consumes a bounded stream, computes its own SHA-256, and parses those exact staged bytes without modifying the source PDF. Its canonical page text, source geometry, structured tables, and OCR requirement assessment are documented in [Page-level PDF parsing](docs/pdf-parsing.md). OCR requirement assessment does not run OCR. The parsing service stores deterministic, versioned artifacts and append-only terminal parse-run metadata in PostgreSQL. Trusted-local APIs expose ingestion, parsing, history, and verified artifact retrieval; see [Local document API](docs/document-api.md).

The synchronous parsing service stores deterministic schema-versioned JSON artifacts in the same content-addressed local store and records append-only terminal execution metadata in PostgreSQL. The default serialized-artifact limit is 512 MiB, separate from the 25 MiB original-PDF limit. Back up the configured blob root together with PostgreSQL: parse-run rows reference artifacts by digest, while PostgreSQL does not contain the page text, character geometry, or table payloads. Restoring only one side can leave parse runs whose artifacts are missing or unreferenced blobs without run records.

PDF structural validation does not establish malware safety, complete parseability, or semantic correctness. Complex or malicious PDFs may still consume substantial parser CPU or memory despite the file-size and page-count limits. The document API is trusted-local development functionality and is not authenticated or authorized by tender; before public exposure, add authentication, resource-level authorization, parser isolation, hard execution deadlines, deployment-level resource limits, and abuse controls. The filesystem and PostgreSQL do not share a transaction: a database failure or rollback can leave a valid, unreferenced blob, which is retained for safety. Abrupt termination can also leave staging files.

## License

[MIT](LICENSE)
