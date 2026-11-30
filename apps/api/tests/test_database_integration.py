import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.config import get_database_settings

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def integration_engine():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")

    url = make_url(database_url)
    if (
        url.drivername != "postgresql+psycopg"
        or url.database != "tenderdiff_test"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or not url.username
        or url.password is None
    ):
        pytest.fail("TEST_DATABASE_URL must point to local PostgreSQL database tenderdiff_test")

    engine = create_engine(url, pool_pre_ping=True)
    try:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            pytest.fail(
                "TEST_DATABASE_URL did not connect; check the local database and credentials",
                pytrace=False,
            )
        yield engine
    finally:
        engine.dispose()


def test_postgresql_connectivity_and_transaction_rollback(integration_engine) -> None:
    with integration_engine.connect() as connection:
        assert connection.scalar(text("SELECT current_database()")) == "tenderdiff_test"

    with pytest.raises(RuntimeError):
        with Session(integration_engine) as session, session.begin():
            session.execute(text("CREATE TEMP TABLE transaction_probe (value integer)"))
            session.execute(text("INSERT INTO transaction_probe VALUES (1)"))
            raise RuntimeError("force rollback")

    with integration_engine.connect() as connection:
        assert connection.scalar(text("SELECT to_regclass('pg_temp.transaction_probe') IS NULL"))


def test_alembic_can_connect_to_the_isolated_database(
    integration_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = make_url(os.environ["TEST_DATABASE_URL"])
    settings = {
        "DB_HOST": url.host,
        "DB_PORT": str(url.port or 5432),
        "DB_NAME": url.database,
        "DB_USER": url.username,
        "DB_PASSWORD": url.password,
    }
    schema = f"alembic_test_{uuid4().hex}"
    with integration_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        with monkeypatch.context() as scoped:
            for name, value in settings.items():
                scoped.setenv(name, value or "")
            scoped.setenv("PGOPTIONS", f"-c search_path={schema}")
            get_database_settings.cache_clear()
            try:
                command.current(Config("alembic.ini"))
            finally:
                get_database_settings.cache_clear()
    finally:
        with integration_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
