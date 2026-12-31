"""Comments on an issue: the rules of a task's comments (test_comments.py), plus its history."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Comment, Issue, IssueEvent, Notification, Project, Task, User
from app.models import UserNotification as Bell
from app.models.enums import IssueSeverity, ProjectStatus
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
WHEN = datetime(2027, 1, 10, tzinfo=UTC)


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
    person = make_user(db_session, name="Neha Gupta")
    make_task(db_session, project=make_project(db_session, manager=meera), assignee=person)
    return person


@pytest.fixture()
def site(db_session: Session, meera: User, asha: User, ravi: User) -> Project:
    project = make_project(db_session, manager=meera, name="Website relaunch")
    for person in (asha, ravi):
        make_task(db_session, project=project, assignee=person)
    return project


@pytest.fixture()
def issue(db_session: Session, site: Project, asha: User) -> Issue:
    return make_issue(
        db_session, project=site, reporter=asha, severity=IssueSeverity.CRITICAL, title="Outage"
    )


def url(issue: Issue) -> str:
    return f"/api/issues/{issue.id}/comments"


def commented(db_session: Session) -> list[tuple[int, str]]:
    return [(e.actor_id, e.kind) for e in db_session.scalars(select(IssueEvent))]


def test_a_comment_is_added_listed_and_in_the_history(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, ravi: User, clock: FrozenClock
) -> None:
    client = sign_in(ravi)

    added = client.post(url(issue), json={"body": " Seen it too. "})

    assert added.status_code == 201, added.text
    assert added.json() == {
        "id": added.json()["id"],
        "author": {"id": ravi.id, "name": "Ravi Kumar"},
        "body": "Seen it too.",
        "created_at": "2027-01-11T03:30:00Z",
    }
    page = sign_in(asha).get(url(issue)).json()
    assert (page["items"], page["total"]) == ([added.json()], 1)
    [event] = client.get(f"/api/issues/{issue.id}/activity").json()["items"]
    assert (event["kind"], event["actor"]["id"]) == ("commented", ravi.id)
    assert (event["from_value"], event["to_value"]) == (None, None)  # not what it says


def test_a_tasks_and_an_issues_comments_stay_apart(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User
) -> None:
    """Even when both have the same id."""
    task = db_session.scalars(select(Task).where(Task.assignee_id == asha.id)).one()
    twin = Issue(
        id=task.id,
        project_id=issue.project_id,
        reporter_id=asha.id,
        title="Twin",
        severity=IssueSeverity.LOW,
    )
    db_session.add(twin)
    db_session.flush()
    client = sign_in(asha)

    client.post(url(twin), json={"body": "on the issue"})
    client.post(f"/api/tasks/{task.id}/comments", json={"body": "on the task"})

    [on_issue] = client.get(url(twin)).json()["items"]
    [on_task] = client.get(f"/api/tasks/{task.id}/comments").json()["items"]
    assert (on_issue["body"], on_task["body"]) == ("on the issue", "on the task")
    assert commented(db_session) == [(asha.id, "commented")]  # a task keeps no history


def test_a_mention_leads_to_the_issue_and_never_emails(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, ravi: User, outsider: User
) -> None:
    sign_in(asha).post(url(issue), json={"body": "@ravi kumar @Neha Gupta @Asha Rao look"})

    [bell] = db_session.scalars(select(Bell))
    assert (bell.recipient_id, bell.kind, bell.actor_id) == (ravi.id, "mentioned", asha.id)
    assert (bell.project_id, bell.issue_id, bell.task_id) == (issue.project_id, issue.id, None)
    assert bell.text == 'Asha Rao mentioned you on the issue "Outage" in Website relaunch'
    assert db_session.scalars(select(Notification)).all() == []
    client = sign_in(ravi)
    [shown] = client.get("/api/notifications").json()["items"]
    assert (shown["issue_id"], shown["task_id"]) == (issue.id, None)
    assert client.get(f"/api/issues/{shown['issue_id']}").status_code == 200  # never "not found"


def test_an_outsider_gets_404_as_for_a_missing_issue(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, outsider: User
) -> None:
    comment = sign_in(asha).post(url(issue), json={"body": "Hello"}).json()
    client = sign_in(outsider)

    answers = [
        client.get(url(issue)),
        client.post(url(issue), json={"body": "Hello"}),
        client.delete(f"/api/comments/{comment['id']}"),
        client.get("/api/issues/999999/comments"),
        client.post("/api/issues/999999/comments", json={"body": "Hello"}),
    ]

    assert [a.status_code for a in answers] == [404] * 5
    assert len(db_session.scalars(select(Comment)).all()) == 1


def test_people_delete_their_own_and_admins_any_and_the_history_stays(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, ravi: User, meera: User
) -> None:
    ashas, ravis = (
        sign_in(person).post(url(issue), json={"body": "Hello"}).json()["id"]
        for person in (asha, ravi)
    )

    assert sign_in(asha).delete(f"/api/comments/{ravis}").status_code == 403
    assert sign_in(asha).delete(f"/api/comments/{ashas}").status_code == 204
    assert sign_in(meera).delete(f"/api/comments/{ravis}").status_code == 204
    assert sign_in(asha).get(url(issue)).json()["total"] == 0
    assert len(commented(db_session)) == 2


@pytest.mark.parametrize("body", ["", " \n ", "x" * 2001, None])
def test_a_body_must_be_1_to_2000_characters(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, body: str | None
) -> None:
    assert sign_in(asha).post(url(issue), json={"body": body}).status_code == 422
    assert commented(db_session) == []


@pytest.mark.parametrize("state", ["paused", "completed", "archived"])
def test_on_hold_they_are_read_only_as_a_tasks_are(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    issue: Issue,
    asha: User,
    meera: User,
    state: str,
) -> None:
    comment = sign_in(asha).post(url(issue), json={"body": "Hello"}).json()
    if state == "archived":
        site.archived_at, site.archived_by_id = WHEN, meera.id
    else:
        site.status = ProjectStatus(state)
        site.paused_at = WHEN if state == "paused" else None
    db_session.flush()

    def answers(person: User) -> list[int]:
        client = sign_in(person)
        return [
            client.get(url(issue)).status_code,
            client.post(url(issue), json={"body": "More"}).status_code,
            client.delete(f"/api/comments/{comment['id']}").status_code,
        ]

    archived = state == "archived"
    assert answers(asha) == ([404] * 3 if archived else [200, 409, 409])
    assert answers(meera) == ([200, 409, 409] if archived else [200, 201, 204])


def test_a_closed_issue_can_still_be_discussed(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User
) -> None:
    client = sign_in(asha)
    client.post(f"/api/issues/{issue.id}/status", json={"status": "closed"})

    assert client.post(url(issue), json={"body": "Fixed in 2.1"}).status_code == 201
