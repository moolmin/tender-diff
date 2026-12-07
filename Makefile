.DEFAULT_GOAL := check

.PHONY: bootstrap install dev-web dev-api db-up db-down db-status db-migrate db-test db-test-prepare demo-snapshot lint format format-check typecheck test build check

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

db-up:
	docker compose up -d db

db-down:
	docker compose stop db

db-status:
	docker compose ps db

db-migrate:
	cd apps/api && uv run --locked alembic upgrade head

db-test-prepare:
	docker compose exec -T db sh -c 'createdb -U "$$POSTGRES_USER" -O "$$DB_USER" tenderdiff_test'

db-test:
	set -a; . ./.env; set +a; cd apps/api && TEST_DATABASE_URL="$$(uv run --locked python -c 'from app.db.config import get_database_settings; print(get_database_settings().url.set(database="tenderdiff_test").render_as_string(hide_password=False))')" uv run --locked pytest -m integration

# Rebuild only the two isolated public-demo databases and their generated artifacts.
demo-snapshot: db-up
	docker compose exec -T db sh -c 'dropdb --if-exists -U "$$POSTGRES_USER" tenderdiff_demo'
	docker compose exec -T db sh -c 'dropdb --if-exists -U "$$POSTGRES_USER" tenderdiff_demo_eval_sandbox'
	docker compose exec -T db sh -c 'createdb -U "$$POSTGRES_USER" -O "$$DB_USER" tenderdiff_demo'
	docker compose exec -T db sh -c 'createdb -U "$$POSTGRES_USER" -O "$$DB_USER" tenderdiff_demo_eval_sandbox'
	cd apps/api && DB_NAME=tenderdiff_demo uv run --locked alembic upgrade head
	cd apps/api && DB_NAME=tenderdiff_demo_eval_sandbox uv run --locked alembic upgrade head
	mkdir -p .local/demo
	rm -rf .local/demo/evaluation-sandbox apps/web/src/demo/documents
	rm -f apps/web/src/demo/snapshot.json
	cd apps/api && DB_NAME=tenderdiff_demo uv run --locked python -m app.evaluation run --mode extraction evaluation/synthetic-sequences-v1/dataset.json --output ../../.local/demo/extraction.json --persist
	cd apps/api && DB_NAME=tenderdiff_demo EVALUATION_DATABASE_URL="$$(DB_NAME=tenderdiff_demo_eval_sandbox uv run --locked python -c 'from app.db.config import get_database_settings; print(get_database_settings().url.render_as_string(hide_password=False))')" EVALUATION_STORAGE_ROOT=../../.local/demo/evaluation-sandbox uv run --locked python -m app.evaluation run --mode end_to_end evaluation/synthetic-sequences-v1/dataset.json --output ../../.local/demo/end_to_end.json --persist
	cd apps/api && DB_NAME=tenderdiff_demo uv run --locked python scripts/demo_snapshot.py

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
	cd apps/web && npm test
	cd apps/api && uv run --locked pytest

build:
	cd apps/web && npm run build

check: lint format-check test build
