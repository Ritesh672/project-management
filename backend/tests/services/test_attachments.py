"""What fails halfway: an upload leaves neither a row nor a file, and a delete that isn't saved
keeps both."""

from io import BytesIO
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.storage import CHUNK_BYTES, FileStorage
from app.models import Attachment, Project, User
from app.services.attachments import AttachmentService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from tests.factories import make_admin, make_project, make_task
from tests.fakes import FrozenClock
from tests.files import PNG, png_of


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera)


@pytest.fixture()
def files(db_session: Session, clock: FrozenClock, storage: FileStorage) -> AttachmentService:
    return AttachmentService(db_session, clock, get_settings(), storage)


class BrokenAfter(BytesIO):
    """A source that fails once this many bytes have been read (a full disk looks the same to the
    service)."""

    def __init__(self, content: bytes, good: int) -> None:
        super().__init__(content)
        self.good = good

    def read(self, size: int | None = -1) -> bytes:
        if self.tell() >= self.good:
            raise OSError("No space left on device")
        return super().read(size)


def test_a_write_that_fails_halfway(
    files: AttachmentService, db_session: Session, storage: FileStorage, site: Project, meera: User
) -> None:
    source = BrokenAfter(png_of(CHUNK_BYTES * 3), CHUNK_BYTES)

    with pytest.raises(OSError, match="No space"):
        files.add(meera, "project", site.id, "photo.png", source)

    assert list(storage.root.iterdir()) == []  # the folder was made, so the write had begun
    assert db_session.scalars(select(Attachment)).all() == []


def test_a_commit_that_fails(
    files: AttachmentService,
    db_session: Session,
    storage: FileStorage,
    site: Project,
    meera: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before: list[Path] = []

    def fail() -> None:
        before.extend(storage.root.iterdir())
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db_session, "commit", fail)
    with pytest.raises(RuntimeError, match="went away"):
        files.add(meera, "project", site.id, "photo.png", BytesIO(PNG))

    assert len(before) == 1  # the file was there when the commit was tried
    assert list(storage.root.iterdir()) == []


def test_a_file_whose_removal_fails_is_still_deleted(
    files: AttachmentService,
    db_session: Session,
    site: Project,
    meera: User,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    added = files.add(meera, "project", site.id, "secret plan.png", BytesIO(PNG))
    key = db_session.scalar(select(Attachment.storage_key))

    def refuse(path: Path, missing_ok: bool = False) -> None:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "unlink", refuse)
    files.delete(meera, added.id)

    assert db_session.scalars(select(Attachment)).all() == []
    assert key is not None and key in caplog.text
    assert "secret plan" not in caplog.text  # the log names the stored file, never the person's


@pytest.mark.parametrize("what", ["file", "task", "project"])
def test_a_delete_that_isnt_saved_keeps_the_file(
    files: AttachmentService,
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    site: Project,
    meera: User,
    monkeypatch: pytest.MonkeyPatch,
    what: str,
) -> None:
    task = make_task(db_session, project=site)
    added = files.add(meera, "task", task.id, "photo.png", BytesIO(PNG))

    def fail() -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db_session, "commit", fail)
    with pytest.raises(RuntimeError, match="went away"):
        if what == "file":
            files.delete(meera, added.id)
        elif what == "task":
            TaskService(db_session, clock, get_settings()).delete(task.id, storage)
        else:
            ProjectService(db_session, clock).delete(site.id, storage)

    assert len(list(storage.root.iterdir())) == 1
