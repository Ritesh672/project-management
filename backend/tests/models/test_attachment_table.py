"""The attachments table: what the database refuses, what a deletion takes, and the migration with
rows already there (every run also takes the empty schema up, down and up: tests/conftest.py)."""

from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, delete, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Attachment, Project, Task, User
from app.models.enums import FileType
from tests.conftest import alembic_config
from tests.factories import make_admin, make_attachment, make_project, make_task, make_user

BEFORE = "f27b6c04d9ae"


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera)


@pytest.mark.parametrize("size", [0, -1])
def test_a_file_has_at_least_one_byte(
    db_session: Session, site: Project, meera: User, size: int
) -> None:
    with pytest.raises(IntegrityError, match="size_positive"), db_session.begin_nested():
        make_attachment(db_session, project=site, uploader=meera, size_bytes=size)


def test_only_the_five_types_are_stored(db_session: Session, site: Project, meera: User) -> None:
    for kind in FileType:
        make_attachment(db_session, project=site, uploader=meera, content_type=kind)

    with (
        pytest.raises(IntegrityError, match="ck_attachments_content_type"),
        db_session.begin_nested(),
    ):
        db_session.execute(text("UPDATE attachments SET content_type = 'image/svg+xml'"))


def test_no_two_rows_share_a_stored_file(db_session: Session, site: Project, meera: User) -> None:
    make_attachment(db_session, project=site, uploader=meera, storage_key="a" * 32)

    with pytest.raises(IntegrityError, match="storage_key"), db_session.begin_nested():
        make_attachment(db_session, project=site, uploader=meera, storage_key="a" * 32)


def test_a_file_goes_with_its_task_and_with_its_project(
    db_session: Session, site: Project, meera: User
) -> None:
    task = make_task(db_session, project=site)
    other = make_task(db_session, project=site)
    own, _, others = (
        make_attachment(db_session, project=site, uploader=meera, task=about)
        for about in (None, task, other)
    )

    db_session.execute(delete(Task).where(Task.id == task.id))
    left = select(Attachment.id).order_by(Attachment.id)
    assert db_session.scalars(left).all() == [own.id, others.id]

    db_session.execute(delete(Project).where(Project.id == site.id))
    assert db_session.scalars(left).all() == []


def test_someone_who_uploaded_a_file_cant_be_deleted(db_session: Session, site: Project) -> None:
    asha = make_user(db_session)
    make_attachment(db_session, project=site, uploader=asha)

    with pytest.raises(IntegrityError, match="uploaded_by"), db_session.begin_nested():
        db_session.execute(delete(User).where(User.id == asha.id))


def test_the_migration_goes_down_and_up_with_rows_present(engine: Engine) -> None:
    """In one transaction, rolled back: PostgreSQL's schema changes are transactional too."""
    config = alembic_config()
    with engine.connect() as connection:
        transaction = connection.begin()
        config.attributes["connection"] = connection
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as session:
                meera = make_admin(session)
                site = make_project(session, manager=meera)
                task = make_task(session, project=site)
                make_attachment(session, project=site, uploader=meera)
                make_attachment(session, project=site, uploader=meera, task=task)
                session.commit()

            command.downgrade(config, BEFORE)
            assert "attachments" not in inspect(connection).get_table_names()
            assert connection.scalar(text("SELECT count(*) FROM tasks")) == 1

            command.upgrade(config, "head")
            assert connection.scalar(text("SELECT count(*) FROM attachments")) == 0
            indexes: list[Any] = inspect(connection).get_indexes("attachments")
            assert {tuple(i["column_names"]) for i in indexes} >= {
                ("project_id", "task_id"),
                ("task_id",),
            }
        finally:
            transaction.rollback()
