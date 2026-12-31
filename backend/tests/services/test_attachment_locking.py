"""Two people changing a task's or a project's files at once, or the task or project under them.

Adding and deleting a file lock the project row, so the limit holds and no file outlives what it is
on. The bytes are written before the lock is taken. As in test_locking.py, these tests use real
sessions with committed rows; `impatient` gives up instead of waiting.
"""

from collections.abc import Callable, Iterator
from io import BytesIO
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.storage import FileStorage
from app.models import Attachment, Project, Task, User
from app.repositories.projects import ProjectRepository
from app.repositories.users import UserRepository
from app.services.attachments import MAX_FILES, AttachmentService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from tests.factories import make_admin, make_attachment, make_project, make_task, make_user
from tests.fakes import FrozenClock
from tests.files import PNG
from tests.services.test_board_locking import wait_until_blocked
from tests.services.test_issue_locking import Waiting
from tests.services.test_locking import impatient, production_session

Ids = dict[str, int]
Change = Callable[[Session], Any]


@pytest.fixture()
def ids(engine: Engine) -> Iterator[Ids]:
    """A manager, an employee with a task, and their project, committed."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"file-admin-{tag}@example.com")
        asha = make_user(session, email=f"file-asha-{tag}@example.com")
        project = make_project(session, manager=admin, name=f"File locking {tag}")
        task = make_task(session, project=project, assignee=asha)
        session.commit()
        made = {"admin": admin.id, "asha": asha.id, "project": project.id, "task": task.id}
    yield made
    with engine.begin() as connection:
        connection.execute(delete(Project).where(Project.id == made["project"]))
        connection.execute(delete(User).where(User.id.in_([made["admin"], made["asha"]])))


@pytest.fixture()
def upload(clock: FrozenClock, storage: FileStorage, ids: Ids) -> Callable[..., Change]:
    """An upload by `who`, to the task or the project."""

    def _upload(who: str = "asha", to: Any = "task", source: BytesIO | None = None) -> Change:
        def change(session: Session) -> object:
            service = AttachmentService(session, clock, get_settings(), storage)
            actor = session.get_one(User, ids[who])
            return service.add(actor, to, ids[to], "photo.png", source or BytesIO(PNG))

        return change

    return _upload


def add_files(engine: Engine, ids: Ids, storage: FileStorage, how_many: int) -> list[int]:
    """Files already on the task, with their bytes; their ids."""
    with Session(engine) as session:
        made = [
            make_attachment(
                session,
                project=session.get_one(Project, ids["project"]),
                uploader=session.get_one(User, ids["asha"]),
                task=session.get_one(Task, ids["task"]),
            )
            for _ in range(how_many)
        ]
        for row in made:
            storage.write(row.storage_key, BytesIO(PNG), at_most=len(PNG))
        session.commit()
        return [row.id for row in made]


def count(engine: Engine, ids: Ids) -> int:
    with Session(engine) as session:
        query = select(func.count()).where(Attachment.project_id == ids["project"])
        return session.scalar(query) or 0


def on_disk(storage: FileStorage) -> int:
    return len(list(storage.root.glob("*")))


def test_two_uploads_at_nineteen_files_make_twenty(
    engine: Engine, ids: Ids, storage: FileStorage, upload: Callable[..., Change]
) -> None:
    add_files(engine, ids, storage, MAX_FILES - 1)
    with production_session(engine) as holding:
        ProjectRepository(holding).get_for_update(ids["project"])
        both = [Waiting(engine, upload()), Waiting(engine, upload("admin"))]
        wait_until_blocked(engine, 2)  # both have seen nineteen, and written their bytes
        holding.rollback()
    outcomes = sorted(waiting.finish()[:3] for waiting in both)

    assert outcomes == ["409", "ok"]
    assert count(engine, ids) == on_disk(storage) == MAX_FILES


def test_an_upload_that_waited_for_its_tasks_delete_is_a_404(
    engine: Engine, ids: Ids, storage: FileStorage, upload: Callable[..., Change]
) -> None:
    with production_session(engine) as deleting:
        ProjectRepository(deleting).get_for_share(ids["project"])  # what a task delete takes
        deleting.execute(delete(Task).where(Task.id == ids["task"]))
        waiting = Waiting(engine, upload("admin"))
        assert on_disk(storage) == 1
        deleting.commit()

    assert waiting.finish() == f"404: Task {ids['task']} not found."
    assert (count(engine, ids), on_disk(storage)) == (0, 0)


@pytest.mark.parametrize("to", ["task", "project"])
@pytest.mark.parametrize("who", ["admin", "asha"])
def test_an_upload_that_waited_for_its_projects_delete_is_a_404(
    engine: Engine, ids: Ids, storage: FileStorage, upload: Callable[..., Change], who: str, to: str
) -> None:
    with production_session(engine) as deleting:
        deleting.delete(ProjectRepository(deleting).get_for_update(ids["project"]))
        deleting.flush()
        waiting = Waiting(engine, upload(who, to))
        deleting.commit()

    assert waiting.finish() == f"404: {to.capitalize()} {ids[to]} not found."
    assert on_disk(storage) == 0


@pytest.mark.parametrize("to", ["task", "project"])
@pytest.mark.parametrize(("who", "outcome"), [("admin", "409"), ("asha", "404")])
def test_an_upload_that_waited_for_an_archive_is_refused(
    engine: Engine,
    ids: Ids,
    clock: FrozenClock,
    storage: FileStorage,
    upload: Callable[..., Change],
    who: str,
    outcome: str,
    to: str,
) -> None:
    with production_session(engine) as archiving:
        ProjectRepository(archiving).get_for_update(ids["project"])
        waiting = Waiting(engine, upload(who, to))
        admin = archiving.get_one(User, ids["admin"])
        ProjectService(archiving, clock).archive(admin, ids["project"])

    assert waiting.finish()[:3] == outcome
    assert (count(engine, ids), on_disk(storage)) == (0, 0)


@pytest.mark.parametrize("what", ["task", "project"])
def test_a_delete_that_waited_for_an_upload_takes_the_new_file_too(
    engine: Engine,
    ids: Ids,
    clock: FrozenClock,
    storage: FileStorage,
    upload: Callable[..., Change],
    what: str,
) -> None:
    """The delete looks for files only once it has the project, so it sees the one just added."""

    def remove(session: Session) -> None:
        if what == "task":
            TaskService(session, clock, get_settings()).delete(ids["task"], storage)
        else:
            ProjectService(session, clock).delete(ids["project"], storage)

    with production_session(engine) as uploading:
        ProjectRepository(uploading).get_for_update(ids["project"])
        waiting = Waiting(engine, remove)
        upload()(uploading)
        assert waiting.finish() == "ok"

    assert (count(engine, ids), on_disk(storage)) == (0, 0)


def test_two_deletes_of_one_file(
    engine: Engine, ids: Ids, clock: FrozenClock, storage: FileStorage
) -> None:
    [file_id] = add_files(engine, ids, storage, 1)

    def remove(session: Session) -> None:
        service = AttachmentService(session, clock, get_settings(), storage)
        service.delete(session.get_one(User, ids["asha"]), file_id)

    with production_session(engine) as first:
        ProjectRepository(first).get_for_update(ids["project"])
        second = Waiting(engine, remove)
        remove(first)

    assert second.finish() == f"404: File {file_id} not found."
    assert (count(engine, ids), on_disk(storage)) == (0, 0)


def test_an_upload_doesnt_wait_for_a_change_to_its_uploader(
    engine: Engine, ids: Ids, upload: Callable[..., Change]
) -> None:
    """An upload holds its project while its row refers to the person, so it mustn't wait for a
    deactivation."""
    with production_session(engine) as deactivating, production_session(engine) as uploading:
        UserRepository(deactivating).get_for_update(ids["asha"])

        upload()(impatient(uploading))

    assert count(engine, ids) == 1


def test_the_project_isnt_held_while_the_bytes_are_read(
    engine: Engine, ids: Ids, upload: Callable[..., Change]
) -> None:
    """A slow upload would otherwise stop everyone else's changes to the board."""
    probes: list[bool] = []

    class Probing(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            with production_session(engine) as other:
                ProjectRepository(impatient(other)).get_for_update(ids["project"])
                probes.append(True)
            return super().read(size)

    with production_session(engine) as uploading:
        upload(source=Probing(PNG))(uploading)

    assert len(probes) >= 3  # the first bytes, the rest, and the end
    assert count(engine, ids) == 1
