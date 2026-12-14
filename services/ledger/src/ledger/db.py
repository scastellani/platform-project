"""Engine + session management with an explicitly sized connection pool."""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from ledger.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.sqlalchemy_url,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_timeout=s.db_pool_timeout_seconds,
        pool_pre_ping=True,  # survive RDS failover / idle connection drops
        pool_recycle=1800,
        # A runaway query should fail, not hold a pooled connection forever.
        connect_args={"options": f"-c statement_timeout={s.db_statement_timeout_ms}"},
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    with get_sessionmaker()() as session:
        yield session


# Annotated dependency: `session: SessionDep` in any route signature.
SessionDep = Annotated[Session, Depends(get_session)]
