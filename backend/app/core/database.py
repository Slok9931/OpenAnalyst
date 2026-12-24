from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    database_url = get_settings().database_url
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    pool: dict[str, int] = {}
    if database_url not in {"sqlite://", "sqlite:///:memory:"}:
        # Requests run on up to 40 threads. With fewer connections than that, a request would wait
        # for one on the event loop and stop everybody else, who could then not give one back.
        pool = {"pool_size": 10, "max_overflow": 40}
    return create_engine(database_url, connect_args=connect_args, pool_pre_ping=True, **pool)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
