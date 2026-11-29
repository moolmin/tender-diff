.DEFAULT_GOAL := check

.PHONY: bootstrap install dev-web dev-api lint format format-check typecheck test build check

# Resolve dependencies and create or update lockfiles intentionally.
bootstrap:
	cd apps/web && npm install
	cd apps/api && uv sync

# Reproduce a checkout using committed lockfiles.
install:
	cd apps/web && npm ci
	cd apps/api && uv sync --locked

dev-web:
	cd apps/web && npm run dev

dev-api:
	cd apps/api && uv run --locked uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

lint:
	cd apps/web && npm run lint
	cd apps/api && uv run --locked ruff check .

format:
	cd apps/web && npm run format
	cd apps/api && uv run --locked ruff format .

format-check:
	cd apps/web && npm run format:check
	cd apps/api && uv run --locked ruff format --check .

typecheck:
	cd apps/web && npm run typecheck

test:
	cd apps/api && uv run --locked pytest

build:
	cd apps/web && npm run build

check: lint format-check test build
