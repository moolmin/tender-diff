# Database Infrastructure

## Architecture

Local development uses the official `postgres:18.7` image in `compose.yaml`. The port is published on `127.0.0.1` only, readiness uses `pg_isready`, and the `postgres_data` named volume is mounted at `/var/lib/postgresql`. PostgreSQL 18 stores `PGDATA` under `/var/lib/postgresql/18/docker`; the image's parent-directory mount is required for its versioned directory layout. `docker compose stop` and `docker compose down` preserve the volume. `docker compose down -v` deletes it.

The image's bootstrap `postgres` superuser is reserved for local database administration. On a new volume, the init script creates the `DB_USER` login and `DB_NAME` database owned by that role; the API connects with this non-superuser app role. The init script runs only when PostgreSQL initializes an empty volume. Example admin and app passwords in `.env.example` are local-only; use distinct, secret-managed credentials elsewhere.

The API uses synchronous SQLAlchemy 2.x and Psycopg 3. Its current FastAPI route handlers are synchronous, and there is no workload that benefits from introducing async database access. SQLAlchemy owns connection pooling with its defaults and a connection liveness check. `app.db.session` lazily creates one engine and session factory when database access is first requested; each dependency use gets its own session, closed when the request ends. Importing backend modules does not load settings or establish a connection. Application shutdown disposes the pool if it was created.

`app.db.config.DatabaseSettings` validates `DB_*` environment values, requires a password when database settings are loaded, and assembles a `postgresql+psycopg` URL with SQLAlchemy's URL builder so reserved characters in passwords are escaped. The committed `.env.example` values are local-only examples; use secret-managed credentials and TLS appropriate to the deployment environment elsewhere. Never put production credentials in `.env.example`, source control, or browser-facing `VITE_` variables.

Sessions do not commit automatically. The service or endpoint that owns a logical write must use an explicit `session.begin()` transaction and decide whether it succeeds; exceptions roll it back. Keep those transactions short and do external or model work outside them. Read paths should close their session without committing. Do not share sessions across concurrent requests or tasks.

`app.db.base.Base` supplies ORM metadata and stable constraint/index naming. `app.db.models` imports procurement mappings so Alembic can discover the metadata. The initial migration is `bd1d65cb6f27`. Alembic reads the same settings as the application, supports online and offline commands, and does not run during application startup. Create later candidates with `cd apps/api && uv run --locked alembic revision --autogenerate -m "describe change"`, review generated operations and data impact, then apply with `make db-migrate`. Do not treat generated migrations as reviewed automatically. See [Procurement persistence model](persistence.md) for table responsibilities, history strategy, integrity boundaries, and index rationale.

## Local commands

```sh
cp .env.example .env
make db-up
make db-status
make db-migrate
make db-down
```

`make db-migrate` applies the procurement schema. Downgrading to `base` drops all schema tables and procurement data; use that only with a disposable database or after an explicit backup and review. Normal stop and shutdown preserve local data. **`docker compose down -v` removes the named volume and permanently deletes the local database contents.** No reset target is provided.

Create the isolated PostgreSQL test database once and run its tests with:

```sh
make db-test-prepare
make db-test
```

Integration fixtures only accept a `postgresql+psycopg` URL for a loopback host, with credentials and a database name exactly `tenderdiff_test`. Migration tests create and drop a uniquely named schema inside that isolated test database; they never drop the database's public schema. CI starts a fresh PostgreSQL 18.7 service with that database. Pure domain tests do not require PostgreSQL.

## References consulted

- [PostgreSQL 18 documentation](https://www.postgresql.org/docs/18/)
- [Official PostgreSQL Docker image documentation](https://github.com/docker-library/docs/tree/master/postgres): version 18's `PGDATA` is `/var/lib/postgresql/18/docker` and the persistent volume belongs at `/var/lib/postgresql`.
- [Docker Compose startup order and health checks](https://docs.docker.com/compose/how-tos/startup-order/)
- [Alembic tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html)
- [Psycopg 3 transaction management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
- [Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)
- [Supabase Postgres best practices skill](https://github.com/supabase/agent-skills/tree/main/skills/supabase-postgres-best-practices): consulted because no local copy was available. The [connection pooling](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/conn-pooling.md), [schema types](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/schema-data-types.md), [least privilege](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/security-privileges.md), and [short transactions](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/lock-short-transactions.md) rules informed this setup. No procurement schema or query pattern was needed.
- SQLAlchemy [2.1 sessions](https://docs.sqlalchemy.org/en/21/orm/session_basics.html), [transactions](https://docs.sqlalchemy.org/en/21/orm/session_transaction.html), and [PostgreSQL dialect](https://docs.sqlalchemy.org/en/21/dialects/postgresql.html) match the lockfile's version; supplied [2.0 sessions](https://docs.sqlalchemy.org/en/20/orm/session_basics.html), [transactions](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html), and [PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html) docs were also reviewed.
- [FastAPI full-stack template](https://github.com/fastapi/full-stack-fastapi-template): architectural reference only; its larger app stack was not copied.
- [Prefect](https://github.com/PrefectHQ/prefect): repository requested this architecture reference; no Prefect database-specific pattern was needed for this infrastructure-only scope.

For the procurement schema, PostgreSQL 18 [constraints](https://www.postgresql.org/docs/18/ddl-constraints.html), [data types](https://www.postgresql.org/docs/18/datatype.html), [JSON types](https://www.postgresql.org/docs/18/datatype-json.html), [multicolumn indexes](https://www.postgresql.org/docs/18/indexes-multicolumn.html), and [partial indexes](https://www.postgresql.org/docs/18/indexes-partial.html); SQLAlchemy 2.1 [declarative mappings](https://docs.sqlalchemy.org/en/21/orm/declarative_tables.html), [constraints](https://docs.sqlalchemy.org/en/21/core/constraints.html), [relationships](https://docs.sqlalchemy.org/en/21/orm/relationships.html), and [cascades](https://docs.sqlalchemy.org/en/21/orm/cascades.html); and Alembic [autogenerate](https://alembic.sqlalchemy.org/en/latest/autogenerate.html) and [naming](https://alembic.sqlalchemy.org/en/latest/naming.html) guidance were consulted. The requested local skill was unavailable, so its [official repository](https://github.com/supabase/agent-skills/tree/main/skills/supabase-postgres-best-practices), including [primary-key](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/schema-primary-keys.md), [data-type](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/schema-data-types.md), [constraint](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/schema-constraints.md), [foreign-key index](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/schema-foreign-key-indexes.md), [least-privilege](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/security-privileges.md), [connection pooling](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/conn-pooling.md), and [short-transaction](https://github.com/supabase/agent-skills/blob/main/skills/supabase-postgres-best-practices/references/lock-short-transactions.md) references informed this work. See [Procurement persistence model](persistence.md) for the resulting decisions.
