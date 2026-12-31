"""Shared fixtures.

Tests run on PostgreSQL, the same database as production. At the start of a session the schema
is rebuilt by running every migration up, down and up again (so migrations are tested on every
run). Each test then runs inside a transaction that is rolled back, so tests never see each
other's data.
"""

import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, get_storage
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.security import create_session_token
from app.core.storage import FileStorage
from app.db.session import get_db
from app.main import app
from app.models import User
from tests.fakes import FrozenClock

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://taskflow:taskflow@localhost:5433/taskflow_test"
)


def alembic_config() -> Config:
    """Alembic config pointing at this repo's migrations, without touching logging."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """A clean schema built by the migrations, shared by the whole session."""
    engine = create_engine(TEST_DATABASE_URL)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    config = alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.downgrade(config, "base")
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(engine: Engine) -> Iterator[Session]:
    """A session whose commits are savepoints in one transaction, rolled back after the test."""
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


@pytest.fixture()
def clock() -> FrozenClock:
    """Monday 11 January 2027, 09:00 IST: every test sees the same "now"."""
    return FrozenClock(datetime(2027, 1, 11, 3, 30, tzinfo=UTC))


@pytest.fixture()
def storage(tmp_path: Path) -> FileStorage:
    """Uploaded files go to the test's own folder, made by the first one."""
    return FileStorage(tmp_path / "uploads")


@pytest.fixture()
def client(db_session: Session, clock: FrozenClock, storage: FileStorage) -> Iterator[TestClient]:
    """HTTP client whose requests share the test's database session, clock and uploads folder."""
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_storage] = lambda: storage
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def sign_in(client: TestClient, clock: FrozenClock) -> Callable[[User], TestClient]:
    """Make the client act as `user`, without going through the login form."""

    def _sign_in(user: User) -> TestClient:
        token = create_session_token(user.id, clock.now(), get_settings().secret_key, 12)
        client.cookies.set(SESSION_COOKIE, token)
        return client

    return _sign_in
