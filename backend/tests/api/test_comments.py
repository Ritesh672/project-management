"""Comments on a task: who may read, write and delete them, and who a mention tells."""

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import Comment, Notification, Project, Task, User, UserNotification
from app.models.enums import ProjectStatus, TaskPriority, TaskStatus, UserNotificationKind
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def lead(db_session: Session) -> User:
    """An admin who doesn't manage the project."""
    return make_admin(db_session, name="Dev Lead")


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


def url(task: Task) -> str:
    return f"/api/tasks/{task.id}/comments"


def write(
    db_session: Session,
    task: Task,
    author: User,
    body: str = "Looks good",
    at: datetime = datetime(2027, 1, 11, tzinfo=UTC),
) -> Comment:
    comment = Comment(task_id=task.id, author_id=author.id, body=body, created_at=at)
    db_session.add(comment)
    db_session.flush()
    return comment


def comments(db_session: Session) -> list[Comment]:
    db_session.expire_all()
    return list(db_session.scalars(select(Comment).order_by(Comment.id)))


def told(db_session: Session) -> list[int]:
    query = select(UserNotification.recipient_id).where(
        UserNotification.kind == UserNotificationKind.MENTIONED
    )
    return sorted(db_session.scalars(query))


def hold(db_session: Session, project: Project, state: str, by: User) -> None:
    """Put the project in `state`: paused, completed or archived."""
    if state == "archived":
        project.archived_at, project.archived_by_id = datetime(2027, 1, 10, tzinfo=UTC), by.id
    else:
        project.status = ProjectStatus(state)
        project.paused_at = datetime(2027, 1, 10, tzinfo=UTC) if state == "paused" else None
    db_session.flush()


# adding and listing


def test_a_comment_is_added_and_listed(
    sign_in: SignIn, task: Task, asha: User, clock: FrozenClock
) -> None:
    client = sign_in(asha)

    added = client.post(url(task), json={"body": "  Which form?\n\nThe old one.  "})

    assert added.status_code == 201, added.text
    assert added.json() == {
        "id": added.json()["id"],
        "author": {"id": asha.id, "name": "Asha Rao"},
        "body": "Which form?\n\nThe old one.",
        "created_at": "2027-01-11T03:30:00Z",
    }
    assert client.get(url(task)).json() == {
        "items": [added.json()],
        "total": 1,
        "limit": 50,
        "offset": 0,
    }


def test_no_comments_is_an_empty_page(sign_in: SignIn, task: Task, asha: User) -> None:
    assert sign_in(asha).get(url(task)).json()["items"] == []


@pytest.mark.parametrize("who", ["the assignee", "a colleague", "the manager", "another admin"])
def test_members_and_admins_read_and_write(
    sign_in: SignIn, task: Task, asha: User, ravi: User, meera: User, lead: User, who: str
) -> None:
    people = {
        "the assignee": asha,
        "a colleague": ravi,
        "the manager": meera,
        "another admin": lead,
    }
    client = sign_in(people[who])

    assert client.post(url(task), json={"body": "Hello"}).status_code == 201
    assert client.get(url(task)).json()["total"] == 1


def test_an_outsider_gets_404_as_for_a_missing_task(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, outsider: User
) -> None:
    comment = write(db_session, task, asha)
    client = sign_in(outsider)

    answers = [
        client.get(url(task)),
        client.post(url(task), json={"body": "Hello"}),
        client.delete(f"/api/comments/{comment.id}"),
        client.get("/api/tasks/999999/comments"),
        client.post("/api/tasks/999999/comments", json={"body": "Hello"}),
        client.delete("/api/comments/999999"),
    ]

    assert [a.status_code for a in answers] == [404] * 6
    assert len(comments(db_session)) == 1


@pytest.mark.parametrize("body", ["", "  \n ", "x" * 2001, "bad\x00byte", None])
def test_a_body_must_be_1_to_2000_characters(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, body: str | None
) -> None:
    response = sign_in(asha).post(url(task), json={"body": body})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "body.body"
    assert comments(db_session) == []


def test_2000_characters_after_trimming_fit(sign_in: SignIn, task: Task, asha: User) -> None:
    body = "\u00e9" * 1999 + "\U0001f600"  # characters, not bytes

    response = sign_in(asha).post(url(task), json={"body": f"  {body}  "})

    assert (response.status_code, response.json()["body"]) == (201, body)


def test_newest_first_in_pages_with_a_stable_order(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User
) -> None:
    morning, noon = datetime(2027, 1, 9, 4, tzinfo=UTC), datetime(2027, 1, 9, 7, tzinfo=UTC)
    write(db_session, task, asha, "c", noon)
    write(db_session, task, ravi, "a", morning)
    write(db_session, task, asha, "d", noon)  # the same moment as c: the later id is newer
    write(db_session, task, asha, "b", morning)
    client = sign_in(asha)

    pages = [client.get(url(task), params={"limit": 1, "offset": n}).json() for n in range(5)]

    assert ["".join(i["body"] for i in p["items"]) for p in pages] == ["d", "c", "b", "a", ""]
    assert {p["total"] for p in pages} == {4}


def test_a_list_holds_only_its_tasks_comments(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, asha: User
) -> None:
    write(db_session, make_task(db_session, project=site, assignee=asha), asha, "Elsewhere")

    assert sign_in(asha).get(url(task)).json()["total"] == 0


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_a_bad_page_is_422(sign_in: SignIn, task: Task, asha: User, query: str) -> None:
    assert sign_in(asha).get(f"{url(task)}?{query}").status_code == 422


def test_many_authors_cost_the_same_queries_as_one(
    sign_in: SignIn, db_session: Session, task: Task, asha: User
) -> None:
    client = sign_in(asha)
    address = url(task)  # reading the expired task's id would add queries that aren't the request's

    def queries() -> int:
        db_session.expire_all()
        seen: list[str] = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        event.listen(db_session.bind, "before_cursor_execute", listen)
        try:
            assert client.get(address).status_code == 200
        finally:
            event.remove(db_session.bind, "before_cursor_execute", listen)
        return len(seen)

    write(db_session, task, make_user(db_session))
    one = queries()
    for _ in range(10):
        write(db_session, task, make_user(db_session))

    assert queries() == one


def test_someone_who_left_keeps_their_comments(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User, meera: User
) -> None:
    write(db_session, task, ravi, "Before I go")

    left = sign_in(meera).patch(f"/api/users/{ravi.id}", json={"is_active": False})
    assert left.status_code == 200

    [item] = sign_in(asha).get(url(task)).json()["items"]
    assert (item["author"]["name"], item["body"]) == ("Ravi Kumar", "Before I go")


@pytest.mark.parametrize("gone", ["task", "project"])
def test_comments_go_with_their_task(
    sign_in: SignIn, db_session: Session, task: Task, site: Project, meera: User, gone: str
) -> None:
    write(db_session, task, meera)
    path = f"/api/tasks/{task.id}" if gone == "task" else f"/api/projects/{site.id}"

    assert sign_in(meera).delete(path).status_code == 204
    assert comments(db_session) == []


def test_comment_text_is_never_logged(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        client = sign_in(asha)
        client.post(url(task), json={"body": "a private remark"})
        client.post(url(task), json={"body": "a private remark" + "x" * 2000})

    assert "private remark" not in caplog.text


# deleting


def test_people_delete_their_own_and_admins_any(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User, lead: User
) -> None:
    own, ravis = write(db_session, task, asha), write(db_session, task, ravi)

    assert sign_in(asha).delete(f"/api/comments/{own.id}").status_code == 204
    assert sign_in(lead).delete(f"/api/comments/{ravis.id}").status_code == 204
    assert comments(db_session) == []
    assert sign_in(asha).delete(f"/api/comments/{own.id}").status_code == 404


def test_a_member_cant_delete_someone_elses(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, meera: User
) -> None:
    comment = write(db_session, task, meera)

    assert sign_in(asha).delete(f"/api/comments/{comment.id}").status_code == 403
    assert len(comments(db_session)) == 1


def test_someone_no_longer_in_the_project_cant_reach_even_their_own(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User
) -> None:
    comment = write(db_session, task, asha)
    task.assignee_id = ravi.id
    db_session.flush()

    assert sign_in(asha).delete(f"/api/comments/{comment.id}").status_code == 404


def test_deleting_a_comment_keeps_the_notice_of_its_mention(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User
) -> None:
    client = sign_in(asha)
    added = client.post(url(task), json={"body": "@Ravi Kumar the secret plan"}).json()

    client.delete(f"/api/comments/{added['id']}")

    [item] = sign_in(ravi).get("/api/notifications").json()["items"]
    assert "secret" not in item["text"]


# projects on hold


@pytest.mark.parametrize("state", ["paused", "completed"])
def test_on_hold_employees_only_read_and_admins_still_write(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    task: Task,
    asha: User,
    meera: User,
    state: str,
) -> None:
    comment = write(db_session, task, asha)
    hold(db_session, site, state, meera)

    employee = sign_in(asha)
    assert employee.get(url(task)).json()["total"] == 1
    refused = employee.post(url(task), json={"body": "Hello"})
    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == (
        f"This project is {state}, so only admins can change its comments."
    )
    assert employee.delete(f"/api/comments/{comment.id}").status_code == 409
    admin = sign_in(meera)
    assert admin.post(url(task), json={"body": "Hello"}).status_code == 201
    assert admin.delete(f"/api/comments/{comment.id}").status_code == 204


def test_in_an_archived_project_nobody_writes_or_deletes(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, asha: User, meera: User
) -> None:
    comment = write(db_session, task, asha)
    hold(db_session, site, "archived", meera)

    admin = sign_in(meera)
    assert admin.get(url(task)).json()["total"] == 1
    assert admin.post(url(task), json={"body": "Hello @Asha Rao"}).status_code == 409
    assert admin.delete(f"/api/comments/{comment.id}").status_code == 409
    employee = sign_in(asha)
    answers = [
        employee.get(url(task)),
        employee.post(url(task), json={"body": "Hello"}),
        employee.delete(f"/api/comments/{comment.id}"),
    ]
    assert [a.status_code for a in answers] == [404] * 3
    assert (len(comments(db_session)), told(db_session)) == (1, [])


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/tasks/1/comments"),
        ("POST", "/api/tasks/1/comments"),
        ("DELETE", "/api/comments/1"),
        ("GET", "/api/projects/1/members"),
    ],
)
def test_signed_out_is_401(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


# mentions


def test_a_mention_rings_the_bell_and_never_emails(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, ravi: User
) -> None:
    task.priority = TaskPriority.HIGH
    db_session.flush()

    sign_in(asha).post(url(task), json={"body": "@ravi kumar, @Ravi Kumar: any idea?"})

    [row] = db_session.scalars(select(UserNotification)).all()  # twice in the text, told once
    assert (row.recipient_id, row.kind, row.actor_id) == (ravi.id, "mentioned", asha.id)
    assert (row.project_id, row.task_id) == (task.project_id, task.id)
    assert row.text == 'Asha Rao mentioned you on "Build the login page" in Website relaunch'
    assert db_session.scalars(select(Notification)).all() == []
    assert sign_in(ravi).get(f"/api/tasks/{row.task_id}").status_code == 200  # never "not found"


def test_only_members_can_be_mentioned_and_never_the_author(
    sign_in: SignIn,
    db_session: Session,
    task: Task,
    asha: User,
    meera: User,
    lead: User,
    outsider: User,
) -> None:
    body = "@Asha Rao @Meera Rao @Dev Lead @Neha Gupta @Nobody asha@example.com"

    assert sign_in(asha).post(url(task), json={"body": body}).status_code == 201
    assert told(db_session) == [meera.id]  # the manager; not herself, another admin, an outsider


def test_someone_inactive_is_not_mentioned(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, asha: User
) -> None:
    left = make_user(db_session, name="Kiran Rao", active=False)
    make_task(db_session, project=site, assignee=left, status=TaskStatus.COMPLETED)

    sign_in(asha).post(url(task), json={"body": "@Kiran Rao?"})

    assert told(db_session) == []


def test_two_members_sharing_a_name_are_both_told_but_not_the_author(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, asha: User, ravi: User
) -> None:
    namesakes = [make_user(db_session, name="Asha Rao") for _ in range(2)]
    for person in namesakes:
        make_task(db_session, project=site, assignee=person)

    sign_in(asha).post(url(task), json={"body": "@Asha Rao (the others)"})

    assert told(db_session) == sorted(p.id for p in namesakes)


def test_a_comment_that_fails_to_save_tells_nobody(
    sign_in: SignIn,
    db_session: Session,
    task: Task,
    asha: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = sign_in(asha)

    def broken() -> None:
        raise RuntimeError("database went away")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", broken)
        with pytest.raises(RuntimeError):
            client.post(url(task), json={"body": "@Ravi Kumar"})
    db_session.rollback()

    assert (comments(db_session), told(db_session)) == ([], [])


def test_the_longest_mention_fits(sign_in: SignIn, db_session: Session, asha: User) -> None:
    author = make_admin(db_session, name="N" * 100)
    project = make_project(db_session, manager=author, name="P" * 120)
    task = make_task(db_session, project=project, assignee=asha, title="T" * 200)

    assert sign_in(author).post(url(task), json={"body": "@Asha Rao"}).status_code == 201
    assert told(db_session) == [asha.id]


# who can be mentioned (the picker)


def test_members_are_the_manager_and_active_people_with_a_task_by_name(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    task: Task,
    asha: User,
    ravi: User,
    meera: User,
    lead: User,
    outsider: User,
) -> None:
    left = make_user(db_session, name="Kiran Rao", active=False)
    make_task(db_session, project=site, assignee=left, status=TaskStatus.COMPLETED)
    make_task(db_session, project=site, assignee=asha)  # a second task, still listed once
    expected = [{"id": p.id, "name": p.name} for p in (asha, meera, ravi)]

    for person in (asha, meera, lead):
        answer = sign_in(person).get(f"/api/projects/{site.id}/members")
        assert (answer.status_code, answer.json()) == (200, expected)
    assert sign_in(outsider).get(f"/api/projects/{site.id}/members").status_code == 404
    assert sign_in(meera).get("/api/projects/999999/members").status_code == 404


def test_an_archived_projects_members_are_for_admins_only(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, asha: User, meera: User
) -> None:
    hold(db_session, site, "archived", meera)

    assert sign_in(asha).get(f"/api/projects/{site.id}/members").status_code == 404
    assert sign_in(meera).get(f"/api/projects/{site.id}/members").status_code == 200


# a colleague's task: open to read, closed to change


def test_a_member_reads_a_colleagues_task_with_no_more_than_a_name(
    sign_in: SignIn, task: Task, ravi: User, asha: User
) -> None:
    response = sign_in(ravi).get(f"/api/tasks/{task.id}")

    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert (body["title"], body["assignee"]) == (
        "Build the login page",
        {"id": asha.id, "name": "Asha Rao"},
    )
    assert set(body["project"]) == {"id", "name", "status"}
    assert "@" not in response.text  # nobody's email


@pytest.mark.parametrize(
    "change",
    [{"status": "completed"}, {"blocked_reason": "x"}, {"title": "x"}, {}],
    ids=["status", "blocked", "title", "nothing"],
)
@pytest.mark.parametrize("state", ["active", "paused"])
def test_a_member_cant_change_a_colleagues_task(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    task: Task,
    ravi: User,
    meera: User,
    change: dict[str, str],
    state: str,
) -> None:
    if state == "paused":
        hold(db_session, site, state, meera)

    client = sign_in(ravi)

    assert client.patch(f"/api/tasks/{task.id}", json=change).status_code == 403
    assert client.delete(f"/api/tasks/{task.id}").status_code == 403
    db_session.refresh(task)
    assert (task.status, task.blocked_reason, task.title) == (
        TaskStatus.TODO,
        None,
        "Build the login page",
    )


def test_an_outsider_and_a_member_of_an_archived_project_still_get_404(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    task: Task,
    ravi: User,
    outsider: User,
    meera: User,
) -> None:
    def answers(person: User) -> list[int]:
        client = sign_in(person)
        return [
            client.get(f"/api/tasks/{task.id}").status_code,
            client.patch(f"/api/tasks/{task.id}", json={"status": "completed"}).status_code,
        ]

    assert answers(outsider) == [404, 404]
    hold(db_session, site, "archived", meera)
    assert answers(ravi) == [404, 404]


def test_seeing_colleagues_tasks_grows_no_list_or_count(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, ravi: User, asha: User
) -> None:
    for day in (8, 12, 15):  # late, due soon and this week, all Asha's
        make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, day))
    task.blocked_reason = "Waiting"
    db_session.flush()
    client = sign_in(ravi)
    assert client.get(f"/api/tasks/{task.id}").status_code == 200

    for path in ("/api/tasks", f"/api/projects/{site.id}/tasks"):
        assert [t["title"] for t in client.get(path).json()["items"]] == ["Ravi's own"]
        others = client.get(path, params={"assignee_id": asha.id}).json()
        assert others["total"] == 0
    work = client.get("/api/me/summary").json()
    assert sum(group["total"] for group in work["groups"].values()) == 1
    assert set(work["counts"].values()) == {0}
    [listed] = client.get("/api/projects").json()["items"]
    one = client.get(f"/api/projects/{site.id}").json()
    assert (listed["stats"]["total_tasks"], one["stats"]["total_tasks"]) == (1, 1)
    overview = client.get(f"/api/projects/{site.id}/overview").json()
    assert (overview["due_soon_total"], len(overview["people"])) == (0, 1)
    assert client.get("/api/dashboard").status_code == 403
