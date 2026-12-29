"""Database engine and session management.

The engine is created lazily so unit tests that never touch the database don't need one.

Transactions: the session starts a transaction automatically at its first query (often the
current-user lookup), and the *service* decides when the unit of work is complete by calling
`db.commit()` (or `db.rollback()` after an IntegrityError it translates). Routers never commit.
Closing the session at the end of the request rolls back anything a service did not commit,
so an exception halfway through never leaves partial writes.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
