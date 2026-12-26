"""Engine and session factory, plus the FastAPI dependency that yields a session."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def make_engine(url: str) -> Engine:
    """Create an engine; SQLite needs a flag to be usable across FastAPI threads."""
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    # hide_parameters: a failed statement's values (a transcript, a model answer, a password
    # hash) never reach an exception message or a log.
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, hide_parameters=True)


engine = make_engine(get_settings().database_url)
# autoflush stays off: services lock the person they check (FOR SHARE / FOR UPDATE) before any
# pending change is written, and that lock order is what keeps concurrent requests deadlock-free.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Yield one session per request and always close it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
