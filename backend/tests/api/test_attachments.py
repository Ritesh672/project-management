"""Files on a task and on a project: who may add, open and delete them, and what is refused."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import FileStorage
from app.models import Attachment, Project, Task, User
from app.models.enums import FileType, ProjectStatus
from app.services.attachments import MAX_BYTES, MAX_FILES
from tests.factories import make_admin, make_attachment, make_project, make_task, make_user
from tests.files import ACCEPTED, HTML, PDF, PNG, SVG, png_of

SignIn = Callable[[User], TestClient]
Stored = Callable[..., Attachment]


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi Kumar")


@pytest.fixture()
def outsider(db_session: Session, meera: User) -> User:
    """An employee with a task, in another project."""
    person = make_user(db_session, name="Neha Gupta")
    make_task(db_session, project=make_project(db_session, manager=meera), assignee=person)
    return person


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


@pytest.fixture()
def task(db_session: Session, site: Project, asha: User, ravi: User) -> Task:
    """Asha's task, in a project where Ravi has one too."""
    make_task(db_session, project=site, assignee=ravi, title="Ravi's own")
    return make_task(db_session, project=site, assignee=asha, title="Build the login page")


@pytest.fixture()
def people(meera: User, asha: User, ravi: User, outsider: User) -> dict[str, User]:
    return {"admin": meera, "assignee": asha, "member": ravi, "outsider": outsider}


@pytest.fixture()
def stored(db_session: Session, storage: FileStorage, site: Project) -> Stored:
    """A file already there: its row and its bytes."""

    def _stored(uploader: User, content: bytes = PNG, **row: object) -> Attachment:
        made = make_attachment(
            db_session,
            project=site,
            uploader=uploader,
            size_bytes=len(content),
            **row,  # type: ignore[arg-type]
        )
        storage.write(made.storage_key, BytesIO(content), at_most=len(content))
        return made

    return _stored


def on(about: Task | Project) -> str:
    kind = "tasks" if isinstance(about, Task) else "projects"
    return f"/api/{kind}/{about.id}/attachments"


def upload(
    client: TestClient, about: Task | Project, name: str = "photo.png", content: bytes = PNG
) -> httpx.Response:
    # the browser's own type is ignored, so the tests send a wrong one
    return client.post(on(about), files={"file": (name, content, "text/html")})


def rows(db_session: Session) -> list[Attachment]:
    db_session.expire_all()
    return list(db_session.scalars(select(Attachment).order_by(Attachment.id)))


def on_disk(storage: FileStorage) -> list[str]:
    return sorted(path.name for path in storage.root.glob("*"))


def refused(response: httpx.Response, status: int, code: str) -> str:
    """The message, after checking the status and the error's code."""
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    return response.json()["error"]["message"]


def hold(db_session: Session, project: Project, state: str, by: User) -> None:
    """Put the project in `state`: paused, completed or archived."""
    if state == "archived":
        project.archived_at, project.archived_by_id = datetime(2027, 1, 10, tzinfo=UTC), by.id
    else:
        project.status = ProjectStatus(state)
        project.paused_at = datetime(2027, 1, 10, tzinfo=UTC) if state == "paused" else None
    db_session.flush()


# adding, listing, opening


@pytest.mark.parametrize("where", ["task", "project"])
@pytest.mark.parametrize("kind", FileType)
def test_a_file_is_added_listed_and_opened(
    sign_in: SignIn,
    db_session: Session,
    storage: FileStorage,
    task: Task,
    site: Project,
    asha: User,
    kind: FileType,
    where: str,
) -> None:
    client, about = sign_in(asha), task if where == "task" else site
    name, content = ACCEPTED[kind]

    added = upload(client, about, name, content)

    assert added.status_code == 201, added.text
    assert added.json() == {
        "id": added.json()["id"],
        "filename": name,
        "content_type": kind.value,
        "size_bytes": len(content),
        "uploaded_by": {"id": asha.id, "name": "Asha Rao"},
        "created_at": "2027-01-11T03:30:00Z",
    }
    assert client.get(on(about)).json() == [added.json()]
    opened = client.get(f"/api/attachments/{added.json()['id']}/file")
    assert (opened.status_code, opened.content) == (200, content)
    assert opened.headers["content-type"] == kind.value

    [row] = rows(db_session)
    assert (row.project_id, row.task_id) == (site.id, task.id if where == "task" else None)
    assert on_disk(storage) == [row.storage_key]  # never the file's own name


def test_no_files_is_an_empty_list(sign_in: SignIn, task: Task, site: Project, asha: User) -> None:
    client = sign_in(asha)

    assert (client.get(on(task)).json(), client.get(on(site)).json()) == ([], [])


def test_a_project_and_each_task_list_their_own_files_newest_first(
    sign_in: SignIn, stored: Stored, db_session: Session, task: Task, site: Project, asha: User
) -> None:
    other = make_task(db_session, project=site, assignee=asha)
    day = [datetime(2027, 1, n, tzinfo=UTC) for n in range(1, 4)]
    newer = stored(asha, task=task, created_at=day[1])
    older = stored(asha, task=task, created_at=day[0])
    twin = stored(asha, task=task, created_at=day[0])  # added at the same moment, after it
    stored(asha, task=other)
    own = stored(asha, created_at=day[2])
    client = sign_in(asha)

    assert [f["id"] for f in client.get(on(task)).json()] == [newer.id, twin.id, older.id]
    assert [f["id"] for f in client.get(on(site)).json()] == [own.id]


def test_spaces_around_a_name_go(sign_in: SignIn, site: Project, meera: User) -> None:
    assert upload(sign_in(meera), site, " my photo.png ").json()["filename"] == "my photo.png"


# the file's headers


@pytest.mark.parametrize("kind", FileType)
def test_images_open_in_the_browser_and_a_pdf_downloads(
    sign_in: SignIn, stored: Stored, asha: User, task: Task, kind: FileType
) -> None:
    name, content = ACCEPTED[kind]
    row = stored(asha, content, task=task, filename=name, content_type=kind)

    headers = sign_in(asha).get(f"/api/attachments/{row.id}/file").headers

    how = "attachment" if kind == FileType.PDF else "inline"
    assert headers["content-disposition"] == f'{how}; filename="{name}"'
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "private, no-store"
    assert headers["content-length"] == str(len(content))


@pytest.mark.parametrize(
    ("name", "sent"),
    [
        ("योजना é.pdf", "%E0%A4%AF%E0%A5%8B%E0%A4%9C%E0%A4%A8%E0%A4%BE%20%C3%A9.pdf"),
        ('a"; filename="x.exe.pdf', "a%22%3B%20filename%3D%22x.exe.pdf"),
    ],
)
def test_an_unusual_name_is_escaped_in_the_header(
    sign_in: SignIn, stored: Stored, asha: User, task: Task, name: str, sent: str
) -> None:
    row = stored(asha, PDF, task=task, filename=name, content_type=FileType.PDF)

    headers = sign_in(asha).get(f"/api/attachments/{row.id}/file").headers

    assert headers["content-disposition"] == f"attachment; filename*=utf-8''{sent}"


# what is refused: nothing is left of it, neither a row nor a file


@pytest.fixture()
def nothing_left(db_session: Session, storage: FileStorage) -> Callable[[], None]:
    def check() -> None:
        assert rows(db_session) == []
        assert on_disk(storage) == []

    return check


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("photo.png", PDF),
        ("plan.pdf", PNG),
        ("photo.svg", SVG),
        ("photo.png", SVG),
        ("page.html", HTML),
        ("photo.png", HTML),
        ("photo.png.exe", PNG),
        ("photo", PNG),
        ("notes.txt", b"hello"),
    ],
)
def test_a_file_of_another_type_is_refused(
    sign_in: SignIn,
    task: Task,
    asha: User,
    nothing_left: Callable[[], None],
    name: str,
    content: bytes,
) -> None:
    refused(upload(sign_in(asha), task, name, content), 415, "unsupported_file_type")

    nothing_left()


def test_ten_megabytes_is_fine_and_one_byte_more_is_not(
    sign_in: SignIn, db_session: Session, storage: FileStorage, site: Project, meera: User
) -> None:
    client = sign_in(meera)

    response = upload(client, site, content=png_of(MAX_BYTES + 1))
    assert "10 MB" in refused(response, 413, "file_too_large")
    assert (rows(db_session), on_disk(storage)) == ([], [])

    assert upload(client, site, content=png_of(MAX_BYTES)).json()["size_bytes"] == 10_485_760
    assert (storage.root / rows(db_session)[0].storage_key).stat().st_size == MAX_BYTES


def test_an_empty_file_is_refused(
    sign_in: SignIn, task: Task, asha: User, nothing_left: Callable[[], None]
) -> None:
    response = upload(sign_in(asha), task, content=b"")

    message = refused(response, 422, "business_rule_violation")
    assert response.json()["error"]["details"] == [{"field": "file", "message": message}]
    nothing_left()


@pytest.mark.parametrize("name", ["../x.png", "..\\x.png", "a/b.png", "   ", "é" * 252 + ".png"])
def test_a_bad_name_is_refused(
    sign_in: SignIn, task: Task, asha: User, nothing_left: Callable[[], None], name: str
) -> None:
    refused(upload(sign_in(asha), task, name), 422, "business_rule_violation")

    nothing_left()


@pytest.mark.parametrize("body", [{}, {"data": {"file": "text"}}, {"files": {"other": PNG}}])
def test_the_form_needs_a_file_field(
    sign_in: SignIn, task: Task, asha: User, body: dict[str, object]
) -> None:
    response = sign_in(asha).post(on(task), **body)  # type: ignore[arg-type]

    refused(response, 422, "validation_error")
    assert response.json()["error"]["details"][0]["field"] == "body.file"


@pytest.mark.parametrize("where", ["task", "project"])
def test_the_twenty_first_file_is_refused(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    task: Task,
    site: Project,
    asha: User,
    where: str,
) -> None:
    """Twenty on the task and twenty on the project itself: neither counts for the other."""
    full, free = (task, site) if where == "task" else (site, task)
    for _ in range(MAX_FILES - 1):
        stored(asha, task=task if where == "task" else None)
    client = sign_in(asha)

    assert upload(client, full).status_code == 201
    assert "20" in refused(upload(client, full), 409, "conflict")

    assert len(rows(db_session)) == len(on_disk(storage)) == MAX_FILES
    assert upload(client, free).status_code == 201
    client.delete(f"/api/attachments/{rows(db_session)[0].id}")
    assert upload(client, full).status_code == 201


# who may do what


def test_everything_needs_a_session(
    client: TestClient, stored: Stored, task: Task, site: Project, asha: User
) -> None:
    row = stored(asha, task=task)

    for about in (task, site):
        refused(client.get(on(about)), 401, "not_authenticated")
        refused(upload(client, about), 401, "not_authenticated")
    refused(client.get(f"/api/attachments/{row.id}/file"), 401, "not_authenticated")
    refused(client.delete(f"/api/attachments/{row.id}"), 401, "not_authenticated")


@pytest.mark.parametrize(
    ("who", "to_task", "to_project"),
    [
        ("admin", 201, 201),
        ("assignee", 201, 201),
        ("member", 403, 201),
        ("outsider", 404, 404),
    ],
)
def test_who_may_add_a_file(
    sign_in: SignIn,
    db_session: Session,
    storage: FileStorage,
    people: dict[str, User],
    task: Task,
    site: Project,
    who: str,
    to_task: int,
    to_project: int,
) -> None:
    client = sign_in(people[who])

    assert upload(client, task).status_code == to_task
    assert upload(client, site).status_code == to_project

    added = [to_task, to_project].count(201)
    assert len(rows(db_session)) == len(on_disk(storage)) == added


@pytest.mark.parametrize(
    ("who", "status"), [("admin", 200), ("assignee", 200), ("member", 200), ("outsider", 404)]
)
def test_who_may_list_and_open_files(
    sign_in: SignIn,
    stored: Stored,
    people: dict[str, User],
    task: Task,
    site: Project,
    asha: User,
    who: str,
    status: int,
) -> None:
    client = sign_in(people[who])

    for about, row in ((task, stored(asha, task=task)), (site, stored(asha))):
        assert client.get(on(about)).status_code == status
        opened = client.get(f"/api/attachments/{row.id}/file")
        assert opened.status_code == status
        if status == 404:  # says nothing about the project it is in
            assert opened.json()["error"]["message"] == f"File {row.id} not found."


@pytest.mark.parametrize(
    ("who", "uploader", "status"),
    [
        ("admin", "assignee", 204),
        ("assignee", "assignee", 204),
        ("assignee", "member", 403),
        ("member", "assignee", 403),
        ("member", "member", 204),  # uploaded while the task was theirs
        ("assignee", "admin", 403),
        ("outsider", "assignee", 404),
        ("outsider", "outsider", 404),  # their own, but they have left the project
    ],
)
def test_who_may_delete_a_file(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    people: dict[str, User],
    task: Task,
    who: str,
    uploader: str,
    status: int,
) -> None:
    key = stored(people[uploader], task=task).storage_key
    kept_key = stored(people["admin"], task=task).storage_key
    row = rows(db_session)[0]

    response = sign_in(people[who]).delete(f"/api/attachments/{row.id}")

    assert response.status_code == status, response.text
    left = [kept_key] if status == 204 else sorted([key, kept_key])
    assert on_disk(storage) == left
    assert sorted(r.storage_key for r in rows(db_session)) == left


@pytest.mark.parametrize("state", ["paused", "completed", "archived"])
@pytest.mark.parametrize("who", ["admin", "assignee"])
def test_a_project_on_hold(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    people: dict[str, User],
    task: Task,
    site: Project,
    who: str,
    state: str,
) -> None:
    """Paused and completed stop employees, archived everyone; reading goes on for whoever can
    still see the project."""
    row = stored(people["assignee"], task=task)
    hold(db_session, site, state, people["admin"])
    client = sign_in(people[who])
    hidden = who == "assignee" and state == "archived"
    refusal = 404 if hidden else 409
    change = refusal if who == "assignee" or state == "archived" else 201

    assert upload(client, task).status_code == change
    assert upload(client, site).status_code == change
    read = 404 if hidden else 200
    assert client.get(on(task)).status_code == client.get(on(site)).status_code == read
    assert client.get(f"/api/attachments/{row.id}/file").status_code == read
    deleted = client.delete(f"/api/attachments/{row.id}")
    assert deleted.status_code == (204 if change == 201 else change)

    assert len(rows(db_session)) == len(on_disk(storage)) == (2 if change == 201 else 1)


def test_a_file_of_someone_who_left_stays_under_their_name(
    sign_in: SignIn, stored: Stored, db_session: Session, task: Task, asha: User, meera: User
) -> None:
    row = stored(asha, task=task)
    asha.is_active = False
    task.assignee_id = None
    db_session.flush()
    client = sign_in(meera)

    assert client.get(on(task)).json()[0]["uploaded_by"]["name"] == "Asha Rao"
    assert client.delete(f"/api/attachments/{row.id}").status_code == 204


# missing


@pytest.mark.parametrize("kind", ["tasks", "projects"])
def test_a_missing_task_or_project_is_a_404(sign_in: SignIn, meera: User, kind: str) -> None:
    client, path = sign_in(meera), f"/api/{kind}/999999/attachments"
    message = f"{kind.removesuffix('s').capitalize()} 999999 not found."

    assert refused(client.get(path), 404, "not_found") == message
    assert refused(client.post(path, files={"file": PNG}), 404, "not_found") == message


def test_a_missing_file_is_a_404(sign_in: SignIn, meera: User) -> None:
    client = sign_in(meera)

    for response in (
        client.get("/api/attachments/999999/file"),
        client.delete("/api/attachments/999999"),
    ):
        assert refused(response, 404, "not_found") == "File 999999 not found."


def test_a_row_whose_bytes_are_missing_is_a_404_and_can_still_be_deleted(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    asha: User,
    task: Task,
) -> None:
    row = stored(asha, task=task)
    storage.remove(row.storage_key)
    client = sign_in(asha)

    refused(client.get(f"/api/attachments/{row.id}/file"), 404, "not_found")
    assert client.delete(f"/api/attachments/{row.id}").status_code == 204
    assert rows(db_session) == []


@pytest.mark.parametrize("record", ["0", "abc", "2147483648"])
def test_an_impossible_id_is_a_422(sign_in: SignIn, meera: User, record: str) -> None:
    client = sign_in(meera)

    for path in (f"/api/tasks/{record}/attachments", f"/api/attachments/{record}/file"):
        refused(client.get(path), 422, "validation_error")


# a file goes with what it is on


def test_deleting_a_task_removes_its_files_and_only_its(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    task: Task,
    site: Project,
    asha: User,
    meera: User,
) -> None:
    other = make_task(db_session, project=site, assignee=asha)
    for _ in range(2):
        stored(asha, task=task)
    kept = sorted([stored(asha, task=other).storage_key, stored(asha).storage_key])

    assert sign_in(meera).delete(f"/api/tasks/{task.id}").status_code == 204

    assert on_disk(storage) == sorted(row.storage_key for row in rows(db_session)) == kept


@pytest.mark.parametrize("state", ["active", "archived"])
def test_deleting_a_project_removes_its_files_and_its_tasks_files(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    task: Task,
    site: Project,
    asha: User,
    meera: User,
    state: str,
) -> None:
    stored(asha, task=task)
    stored(asha)
    elsewhere = make_attachment(
        db_session, project=make_project(db_session, manager=meera), uploader=meera
    )
    storage.write(elsewhere.storage_key, BytesIO(PNG), at_most=len(PNG))
    hold(db_session, site, state, meera)

    assert sign_in(meera).delete(f"/api/projects/{site.id}").status_code == 204

    assert on_disk(storage) == [row.storage_key for row in rows(db_session)]
    assert on_disk(storage) == [elsewhere.storage_key]


@pytest.mark.parametrize("what", ["tasks", "projects"])
def test_a_file_that_cant_be_removed_doesnt_stop_the_delete(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    task: Task,
    site: Project,
    asha: User,
    meera: User,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    what: str,
) -> None:
    key = stored(asha, task=task).storage_key

    def refuse(path: Path, missing_ok: bool = False) -> None:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "unlink", refuse)
    with caplog.at_level(logging.WARNING):
        response = sign_in(meera).delete(f"/api/{what}/{(task if what == 'tasks' else site).id}")

    assert response.status_code == 204
    assert rows(db_session) == []
    assert key in caplog.text


def test_a_refused_delete_keeps_the_files(
    sign_in: SignIn,
    stored: Stored,
    db_session: Session,
    storage: FileStorage,
    task: Task,
    site: Project,
    asha: User,
    meera: User,
) -> None:
    key = stored(asha, task=task).storage_key

    assert sign_in(asha).delete(f"/api/tasks/{task.id}").status_code == 403
    assert sign_in(asha).delete(f"/api/projects/{site.id}").status_code == 403
    hold(db_session, site, "archived", meera)
    assert sign_in(meera).delete(f"/api/tasks/{task.id}").status_code == 409

    assert on_disk(storage) == [row.storage_key for row in rows(db_session)] == [key]
