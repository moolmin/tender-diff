from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.config import DatabaseSettings, get_database_settings


def create_database_engine(settings: DatabaseSettings | None = None) -> Engine:
    return create_engine((settings or get_database_settings()).url, pool_pre_ping=True)


@lru_cache
def get_engine() -> Engine:
    return create_database_engine()


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), class_=Session)


def get_session() -> Generator[Session, None, None]:
    with get_session_factory()() as session:
        yield session


def dispose_database_engine() -> None:
    if get_engine.cache_info().currsize:
        get_session_factory.cache_clear()
        get_engine().dispose()
        get_engine.cache_clear()
