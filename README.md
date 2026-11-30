# TenderDiff

Evidence-first procurement change intelligence.

TenderDiff aims to maintain an auditable view of a tender as original procurement documents and successive amendments evolve. It identifies meaningful changes, preserves source evidence, and surfaces actionable information without treating unsupported interpretations as authoritative facts.

## Status

Early development. The web app now has a routed workspace shell for Tenders and Evaluations. Tender management, document ingestion, AI extraction, evidence verification, sequential reconciliation, persistence, and evaluation workflows are not implemented yet. The API currently provides only a health endpoint.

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

The current health-only API does not require a database or model API key. To override the browser-facing API base URL or configure local PostgreSQL, copy `.env.example` to `.env` at the repository root. Variables prefixed with `VITE_` are public browser configuration; never place secrets in them. The local Vite proxy is not a production deployment configuration.

### PostgreSQL (local development)

Copy `.env.example` to `.env`; its database credentials are for local development only. Start PostgreSQL with `make db-up`, check readiness with `make db-status`, and stop it with `make db-down`. PostgreSQL 18.7 uses the persistent `postgres_data` named volume. Stopping the service preserves data. `docker compose down -v` deletes the local volume and all database data.

The API uses synchronous SQLAlchemy with Psycopg 3. Database settings use `DB_*` variables from `.env` or the process environment. Apply the reviewed procurement schema with `make db-migrate`. For PostgreSQL integration tests, first create the isolated test database with `make db-test-prepare`, then run `make db-test`; tests require `TEST_DATABASE_URL` and refuse databases other than `tenderdiff_test`. See [database infrastructure and migration guidance](docs/database.md) and the [procurement persistence model](docs/persistence.md).

## Development

| Command | Purpose |
| --- | --- |
| `make lint` | Lint both apps |
| `make format` | Format both apps |
| `make format-check` | Check formatting |
| `make typecheck` | Type-check the web app |
| `make test` | Run backend tests |
| `make db-up` / `make db-down` / `make db-status` | Start, stop, or inspect local PostgreSQL |
| `make db-migrate` | Apply reviewed Alembic migrations |
| `make db-test-prepare` / `make db-test` | Create the isolated local test database and run PostgreSQL integration tests |
| `make build` | Build the web app |
| `make check` | Run all validation checks |

Make is a convenience layer. The native commands remain available in each app: `npm run lint`, `npm run format:check`, `npm run typecheck`, and `npm run build` in `apps/web`; `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, and `uv run --locked pytest` in `apps/api`.

## Repository layout

```text
apps/
  api/    FastAPI application and backend tests
  web/    React and TypeScript application
```

Each app owns its manifest and lockfile. The root Makefile provides shared commands without coupling the package managers. Keep local procurement documents, secrets, and experimental output in the ignored `.local/` directory. Only publish fixtures with appropriate rights and no private information.

## Technology direction

The foundation uses React, TypeScript, Vite, TanStack Router, Tailwind CSS v4, shadcn/ui, FastAPI, Pydantic, and pytest. Document intelligence, persistence, and evaluation workflows will be introduced incrementally.

### Document storage

The API's local blob storage uses an explicit root directory and defaults to `~/.local/share/tenderdiff`. Set `DOCUMENT_STORAGE_ROOT` to choose another application-controlled directory outside the repository. Storage is not initialized during API startup; callers construct it with `DocumentStorageSettings().root` when document ingestion is wired in. The root must not be writable by untrusted users. Local publication requires hard-link support on the filesystem containing that root.

## License

[MIT](LICENSE)
