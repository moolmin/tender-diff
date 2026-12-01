from pathlib import Path
from unittest.mock import Mock

import pytest

from app.db import session
from app.db.config import DatabaseSettings
from app.db.session import create_database_engine


def test_database_settings_load_from_repository_root_env_file() -> None:
    assert DatabaseSettings.model_config["env_file"] == Path(__file__).resolve().parents[3] / ".env"


def test_database_settings_build_an_explicit_escaped_postgresql_url() -> None:
    settings = DatabaseSettings(
        _env_file=None,
        host="localhost",
        user="tender user",
        password="a:/@? #",
        name="tender diff",
    )

    url = settings.url

    assert url.drivername == "postgresql+psycopg"
    assert url.username == "tender user"
    assert url.password == "a:/@? #"
    assert url.database == "tender diff"
    assert "%40" in url.render_as_string(hide_password=False)
    assert "a:/@? #" not in str(url)


def test_database_settings_validate_port_and_required_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    with pytest.raises(ValueError):
        DatabaseSettings(_env_file=None, port=0, password="test")

    with pytest.raises(ValueError):
        DatabaseSettings(_env_file=None, name="", password="test")

    with pytest.raises(ValueError):
        DatabaseSettings(_env_file=None)

    with pytest.raises(ValueError):
        DatabaseSettings(_env_file=None, password="")


def test_engine_uses_psycopg_and_a_managed_pool() -> None:
    settings = DatabaseSettings(_env_file=None, password="local-test-only")
    engine = create_database_engine(settings)
    try:
        assert engine.url.drivername == "postgresql+psycopg"
        assert engine.pool is not None
    finally:
        engine.dispose()


def test_session_dependency_closes_its_request_session(monkeypatch: pytest.MonkeyPatch) -> None:
    session_context = Mock()
    request_session = Mock()
    session_context.__enter__ = Mock(return_value=request_session)
    session_context.__exit__ = Mock(return_value=False)
    factory = Mock(return_value=session_context)
    monkeypatch.setattr(session, "get_session_factory", Mock(return_value=factory))

    dependency = session.get_session()
    assert next(dependency) is request_session
    dependency.close()

    session_context.__exit__.assert_called_once()
