"""The issues API: who may raise, see, edit, assign and move them, and their lists and history."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import Issue, IssueEvent, Project, Task, User, UserNotification
from app.models.enums import IssueSeverity, IssueStatus, ProjectStatus
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
OPEN, IN_PROGRESS, RESOLVED, CLOSED = IssueStatus
CRITICAL, HIGH, MEDIUM, LOW = IssueSeverity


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
def kiran(db_session: Session) -> User:
    return make_user(db_session, name="Kiran Das")


@pytest.fixture()
def outsider(db_session: Session, meera: User) -> User:
    """An employee with a task, in another project."""
    person = make_user(db_session, name="Neha Gupta")
    make_task(db_session, project=make_project(db_session, manager=meera), assignee=person)
    return person


@pytest.fixture()
def site(db_session: Session, meera: User, asha: User, ravi: User, kiran: User) -> Project:
    """A project where all three employees have a task."""
    project = make_project(db_session, manager=meera, name="Website relaunch")
    for person in (asha, ravi, kiran):
        make_task(db_session, project=project, assignee=person, title=f"{person.name}'s task")
    return project


@pytest.fixture()
def issue(db_session: Session, site: Project, asha: User, ravi: User) -> Issue:
    """Raised by Asha, given to Ravi; Kiran is only a member."""
    return make_issue(db_session, project=site, reporter=asha, assignee=ravi)


@pytest.fixture()
def people(
    meera: User, lead: User, asha: User, ravi: User, kiran: User, outsider: User
) -> dict[str, User]:
    return {
        "manager": meera,
        "another admin": lead,
        "reporter": asha,
        "assignee": ravi,
        "member": kiran,
        "outsider": outsider,
    }


def hold(db_session: Session, project: Project, state: str, by: User) -> None:
    """Put the project in `state`: paused, completed or archived."""
    if state == "archived":
        project.archived_at, project.archived_by_id = datetime(2027, 1, 10, tzinfo=UTC), by.id
    else:
        project.status = ProjectStatus(state)
        project.paused_at = datetime(2027, 1, 10, tzinfo=UTC) if state == "paused" else None
    db_session.flush()


def list_url(project: Project) -> str:
    return f"/api/projects/{project.id}/issues"


def untouched(db_session: Session, issue: Issue) -> bool:
    """Still exactly as the fixture made it, with no history and nobody told."""
    db_session.expire_all()
    return (
        (issue.title, issue.severity, issue.status, issue.task_id)
        == ("Sign-in fails on Safari", MEDIUM, OPEN, None)
        and db_session.scalars(select(IssueEvent)).all() == []
        and db_session.scalars(select(UserNotification)).all() == []
    )


# raising


def test_a_member_raises_an_issue_about_a_task(
    sign_in: SignIn, db_session: Session, site: Project, asha: User
) -> None:
    task = db_session.scalars(select(Task).where(Task.assignee_id == asha.id)).one()
    client = sign_in(asha)

    raised = client.post(
        list_url(site),
        json={
            "title": "  Sign-in fails  ",
            "description": "On Safari.\n\nEvery time.",
            "severity": "critical",
            "task_id": task.id,
        },
    )

    assert raised.status_code == 201, raised.text
    body = raised.json()
    assert body == {
        "id": body["id"],
        "project": {"id": site.id, "name": "Website relaunch", "status": "active"},
        "task": {"id": task.id, "title": "Asha Rao's task"},
        "title": "Sign-in fails",
        "description": "On Safari.\n\nEvery time.",
        "reporter": {"id": asha.id, "name": "Asha Rao"},
        "assignee": None,
        "severity": "critical",
        "status": "open",
        "next_statuses": ["in_progress", "resolved", "closed"],
        "resolved_at": None,
        "closed_at": None,
        "created_at": body["created_at"],
        "updated_at": body["updated_at"],
    }
    assert client.get(f"/api/issues/{body['id']}").json() == body
    assert client.get(list_url(site)).json() == {
        "items": [body],
        "total": 1,
        "limit": 50,
        "offset": 0,
    }


def test_only_a_title_is_needed(sign_in: SignIn, site: Project, asha: User) -> None:
    body = sign_in(asha).post(list_url(site), json={"title": "x", "description": "  "}).json()

    assert (body["severity"], body["description"], body["task"]) == ("medium", None, None)


def test_an_admin_can_give_it_to_someone_at_once_and_a_member_cant(
    sign_in: SignIn, db_session: Session, site: Project, meera: User, asha: User, ravi: User
) -> None:
    new = {"title": "Broken", "assignee_id": ravi.id}

    given = sign_in(meera).post(list_url(site), json=new)
    refused = sign_in(asha).post(list_url(site), json=new)

    assert (given.status_code, given.json()["assignee"]["name"]) == (201, "Ravi Kumar")
    assert refused.status_code == 403
    nobody = sign_in(asha).post(list_url(site), json={"title": "Broken", "assignee_id": None})
    assert nobody.status_code == 201
    assert len(db_session.scalars(select(Issue)).all()) == 2


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"title": ""}, "body.title"),
        ({"title": "   "}, "body.title"),
        ({"title": "x" * 201}, "body.title"),
        ({"title": None}, "body.title"),
        ({"title": "bad\x00byte"}, "body.title"),
        ({"description": "x" * 5001}, "body.description"),
        ({"severity": "urgent"}, "body.severity"),
        ({"severity": None}, "body.severity"),
        ({"task_id": 0}, "body.task_id"),
        ({"assignee_id": 2_147_483_648}, "body.assignee_id"),
    ],
)
def test_invalid_input_is_422_when_raising_and_editing(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    issue: Issue,
    meera: User,
    change: dict[str, Any],
    field: str,
) -> None:
    client = sign_in(meera)

    answers = [
        client.post(list_url(site), json={"title": "Broken", **change}),
        client.patch(f"/api/issues/{issue.id}", json=change),
    ]

    for answer in answers:
        assert answer.status_code == 422
        assert answer.json()["error"]["details"][0]["field"] == field
    assert untouched(db_session, issue)


def test_the_longest_text_fits(sign_in: SignIn, site: Project, asha: User) -> None:
    new = {"title": "\u00e9" * 200, "description": "\U0001f600" * 5000}

    assert sign_in(asha).post(list_url(site), json=new).status_code == 201


@pytest.mark.parametrize("which", ["another project's", "missing"])
def test_the_linked_task_must_be_in_the_project(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    issue: Issue,
    asha: User,
    meera: User,
    which: str,
) -> None:
    """The same answer for both: it doesn't reveal which tasks exist elsewhere."""
    other = make_task(db_session, project=make_project(db_session, manager=meera))
    task_id = other.id if which == "another project's" else 999_999
    client = sign_in(asha)

    answers = [
        client.post(list_url(site), json={"title": "Broken", "task_id": task_id}),
        client.patch(f"/api/issues/{issue.id}", json={"task_id": task_id}),
    ]

    for answer in answers:
        assert answer.status_code == 422
        message = f"Task {task_id} isn't in this project."
        assert answer.json()["error"]["details"] == [{"field": "task_id", "message": message}]
    assert untouched(db_session, issue)


# who may do what


@pytest.mark.parametrize(
    ("who", "see", "edit", "rate", "assign", "move", "raise_"),
    [
        ("manager", 200, 200, 200, 200, 200, 201),
        ("another admin", 200, 200, 200, 200, 200, 201),
        ("reporter", 200, 200, 403, 403, 200, 201),
        ("assignee", 200, 403, 403, 403, 200, 201),
        ("member", 200, 403, 403, 403, 403, 201),
        ("outsider", 404, 404, 404, 404, 404, 404),
    ],
)
def test_the_designs_permission_table(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    issue: Issue,
    kiran: User,
    people: dict[str, User],
    who: str,
    see: int,
    edit: int,
    rate: int,
    assign: int,
    move: int,
    raise_: int,
) -> None:
    client = sign_in(people[who])
    url = f"/api/issues/{issue.id}"
    task = db_session.scalars(select(Task).where(Task.assignee_id == kiran.id)).one()

    assert client.get(url).status_code == see
    assert client.get(list_url(site)).status_code == see
    assert client.get(f"{url}/activity").status_code == see
    assert client.patch(url, json={"title": "Reworded"}).status_code == edit
    assert client.patch(url, json={"description": "More"}).status_code == edit
    assert client.patch(url, json={"task_id": task.id}).status_code == edit
    assert client.patch(url, json={"severity": "high"}).status_code == rate
    assert client.patch(url, json={"assignee_id": None}).status_code == assign
    if who == "assignee":  # still theirs: they were not allowed to give it away
        assert db_session.get(Issue, issue.id).assignee_id == people[who].id
    assert client.post(f"{url}/status", json={"status": "in_progress"}).status_code == move
    assert client.post(list_url(site), json={"title": "Another"}).status_code == raise_


def test_a_refused_edit_changes_nothing_even_in_part(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User
) -> None:
    mixed = {"title": "Reworded", "severity": "low"}

    assert sign_in(asha).patch(f"/api/issues/{issue.id}", json=mixed).status_code == 403
    assert untouched(db_session, issue)


def test_a_missing_issue_or_project_is_404(sign_in: SignIn, meera: User) -> None:
    client = sign_in(meera)
    answers = [
        client.get("/api/issues/999999"),
        client.patch("/api/issues/999999", json={"title": "x"}),
        client.post("/api/issues/999999/status", json={"status": "closed"}),
        client.get("/api/issues/999999/activity"),
        client.get("/api/projects/999999/issues"),
        client.post("/api/projects/999999/issues", json={"title": "x"}),
    ]

    assert [a.status_code for a in answers] == [404] * 6


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/projects/1/issues"),
        ("POST", "/api/projects/1/issues"),
        ("GET", "/api/issues/1"),
        ("PATCH", "/api/issues/1"),
        ("POST", "/api/issues/1/status"),
        ("GET", "/api/issues/1/activity"),
        ("GET", "/api/issues/1/comments"),
        ("POST", "/api/issues/1/comments"),
    ],
)
def test_signed_out_is_401(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_someone_who_lost_their_last_task_there_no_longer_sees_even_their_own(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, ravi: User
) -> None:
    db_session.scalars(select(Task).where(Task.assignee_id == asha.id)).one().assignee_id = ravi.id
    db_session.flush()

    assert sign_in(asha).get(f"/api/issues/{issue.id}").status_code == 404


# moving


def test_one_issue_from_raised_to_reopened_with_its_whole_history(
    sign_in: SignIn, site: Project, asha: User, ravi: User, meera: User, clock: FrozenClock
) -> None:
    new = sign_in(asha).post(list_url(site), json={"title": "Sign-in fails"}).json()
    url = f"/api/issues/{new['id']}"

    def move(person: User, status: str) -> dict[str, Any]:
        clock.advance(hours=1)
        answer = sign_in(person).post(f"{url}/status", json={"status": status})
        assert answer.status_code == 200, answer.text
        return answer.json()

    clock.advance(hours=1)
    sign_in(meera).patch(url, json={"assignee_id": ravi.id, "severity": "high"})
    move(ravi, "in_progress")
    assert move(ravi, "resolved")["resolved_at"] == "2027-01-11T06:30:00Z"
    closed = move(asha, "closed")
    assert (closed["resolved_at"], closed["closed_at"]) == (
        "2027-01-11T06:30:00Z",
        "2027-01-11T07:30:00Z",
    )
    reopened = move(asha, "open")
    assert (reopened["resolved_at"], reopened["closed_at"]) == (None, None)
    assert reopened["assignee"]["name"] == "Ravi Kumar"

    history = sign_in(asha).get(f"{url}/activity").json()
    assert history["total"] == 7
    assert [
        (e["kind"], e["actor"]["name"], e["from_value"], e["to_value"]) for e in history["items"]
    ] == [
        ("reopened", "Asha Rao", "closed", "open"),
        ("status_changed", "Asha Rao", "resolved", "closed"),
        ("status_changed", "Ravi Kumar", "in_progress", "resolved"),
        ("status_changed", "Ravi Kumar", "open", "in_progress"),
        ("assigned", "Meera Rao", None, "Ravi Kumar"),
        ("severity_changed", "Meera Rao", "medium", "high"),
        ("created", "Asha Rao", None, None),
    ]
    assert set(history["items"][0]) == {
        "id",
        "kind",
        "actor",
        "from_value",
        "to_value",
        "created_at",
    }


def test_a_move_the_table_doesnt_allow_is_409(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User
) -> None:
    client = sign_in(asha)
    url = f"/api/issues/{issue.id}/status"
    assert client.post(url, json={"status": "closed"}).status_code == 200

    refused = client.post(url, json={"status": "resolved"})

    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == "This issue is Closed: it can move to Open."


@pytest.mark.parametrize("body", [{}, {"status": None}, {"status": "todo"}, {"status": "reopened"}])
def test_an_unknown_status_is_422(
    sign_in: SignIn, db_session: Session, issue: Issue, asha: User, body: dict[str, Any]
) -> None:
    answer = sign_in(asha).post(f"/api/issues/{issue.id}/status", json=body)

    assert answer.status_code == 422
    assert untouched(db_session, issue)


# projects on hold


@pytest.mark.parametrize("state", ["paused", "completed"])
def test_on_hold_employees_only_read_and_admins_still_act(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    issue: Issue,
    asha: User,
    kiran: User,
    meera: User,
    state: str,
) -> None:
    hold(db_session, site, state, meera)
    url = f"/api/issues/{issue.id}"

    employee = sign_in(asha)
    assert employee.get(url).status_code == 200
    assert employee.get(list_url(site)).json()["total"] == 1
    for refused in (
        employee.post(list_url(site), json={"title": "Broken"}),
        employee.patch(url, json={"title": "Reworded"}),
        employee.post(f"{url}/status", json={"status": "resolved"}),
    ):
        assert refused.status_code == 409
        assert refused.json()["error"]["message"] == (
            f"This project is {state}, so only admins can change its issues."
        )
    assert untouched(db_session, issue)
    # someone who could never move it hears that first
    member = sign_in(kiran).post(f"{url}/status", json={"status": "resolved"})
    assert member.status_code == 403
    admin = sign_in(meera)
    assert admin.post(list_url(site), json={"title": "Broken"}).status_code == 201
    assert admin.patch(url, json={"severity": "high"}).status_code == 200
    assert admin.post(f"{url}/status", json={"status": "resolved"}).status_code == 200


def test_an_archived_projects_issues_are_read_only_for_admins_and_gone_for_employees(
    sign_in: SignIn, db_session: Session, site: Project, issue: Issue, asha: User, meera: User
) -> None:
    hold(db_session, site, "archived", meera)
    url = f"/api/issues/{issue.id}"

    def answers(person: User) -> list[int]:
        client = sign_in(person)
        return [
            answer.status_code
            for answer in (
                client.get(url),
                client.get(list_url(site)),
                client.get(f"{url}/activity"),
                client.post(list_url(site), json={"title": "Broken"}),
                client.patch(url, json={"title": "Reworded"}),
                client.post(f"{url}/status", json={"status": "resolved"}),
            )
        ]

    assert answers(meera) == [200, 200, 200, 409, 409, 409]
    assert answers(asha) == [404] * 6
    assert untouched(db_session, issue)


# lists


def test_no_issues_is_an_empty_page(sign_in: SignIn, site: Project, asha: User) -> None:
    page = sign_in(asha).get(list_url(site)).json()

    assert (page["items"], page["total"]) == ([], 0)


@pytest.mark.parametrize(
    ("query", "titles"),
    [
        ("", "abcde"),
        ("status=open", "ab"),
        ("status=resolved&status=closed", "de"),
        ("severity=critical", "ad"),
        ("severity=high&severity=low", "be"),
        ("assignee_id={ravi}", "ac"),
        ("unassigned=true", "bde"),
        ("status=open&severity=critical&assignee_id={ravi}", "a"),
        ("status=closed&assignee_id={ravi}", ""),
        ("assignee_id=999999", ""),
    ],
)
def test_filters_combine_and_show_colleagues_issues_too(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    asha: User,
    ravi: User,
    kiran: User,
    meera: User,
    query: str,
    titles: str,
) -> None:
    for title, severity, status, assignee in (
        ("a", CRITICAL, OPEN, ravi),
        ("b", HIGH, OPEN, None),
        ("c", MEDIUM, IN_PROGRESS, ravi),
        ("d", CRITICAL, RESOLVED, None),
        ("e", LOW, CLOSED, None),
    ):
        make_issue(
            db_session,
            project=site,
            reporter=asha,
            assignee=assignee,
            title=title,
            severity=severity,
            status=status,
        )
    elsewhere = make_project(db_session, manager=meera)
    make_issue(db_session, project=elsewhere, reporter=meera, title="elsewhere", severity=CRITICAL)

    page = sign_in(kiran).get(f"{list_url(site)}?{query.format(ravi=ravi.id)}").json()

    assert sorted(i["title"] for i in page["items"]) == list(titles)
    assert page["total"] == len(titles)


def test_newest_first_in_pages_with_a_stable_order(
    sign_in: SignIn, db_session: Session, site: Project, asha: User
) -> None:
    morning, noon = datetime(2027, 1, 9, 4, tzinfo=UTC), datetime(2027, 1, 9, 7, tzinfo=UTC)
    for title, at in (("c", noon), ("a", morning), ("d", noon), ("b", morning)):
        make_issue(db_session, project=site, reporter=asha, title=title, created_at=at)
    client = sign_in(asha)

    pages = [client.get(list_url(site), params={"limit": 1, "offset": n}).json() for n in range(5)]

    assert ["".join(i["title"] for i in p["items"]) for p in pages] == ["d", "c", "b", "a", ""]
    assert {p["total"] for p in pages} == {4}


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=101",
        "offset=-1",
        "status=todo",
        "severity=urgent",
        "assignee_id=0",
        "assignee_id=1&unassigned=true",
    ],
)
def test_a_bad_query_is_422(sign_in: SignIn, site: Project, asha: User, query: str) -> None:
    assert sign_in(asha).get(f"{list_url(site)}?{query}").status_code == 422


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1"])
def test_a_bad_page_of_history_is_422(
    sign_in: SignIn, issue: Issue, asha: User, query: str
) -> None:
    assert sign_in(asha).get(f"/api/issues/{issue.id}/activity?{query}").status_code == 422


def test_history_comes_newest_first_in_pages(
    sign_in: SignIn, issue: Issue, meera: User, clock: FrozenClock
) -> None:
    client = sign_in(meera)
    url = f"/api/issues/{issue.id}"
    client.patch(url, json={"severity": "high", "assignee_id": None})  # two at one moment
    clock.advance(hours=1)
    client.patch(url, json={"severity": "low"})

    pages = [
        client.get(f"{url}/activity", params={"limit": 1, "offset": n}).json() for n in range(4)
    ]

    assert [[(e["kind"], e["to_value"]) for e in p["items"]] for p in pages] == [
        [("severity_changed", "low")],
        [("assigned", None)],
        [("severity_changed", "high")],
        [],
    ]
    assert {p["total"] for p in pages} == {3}


@pytest.mark.parametrize("which", ["issues", "activity"])
def test_many_rows_cost_the_same_queries_as_one(
    sign_in: SignIn, db_session: Session, site: Project, issue: Issue, meera: User, which: str
) -> None:
    client = sign_in(meera)
    path = list_url(site) if which == "issues" else f"/api/issues/{issue.id}/activity"

    def add() -> None:
        """An issue with its own people and task, or an event by someone new."""
        person = make_user(db_session)
        if which == "issues":
            task = make_task(db_session, project=site, assignee=person)
            make_issue(db_session, project=site, reporter=person, assignee=person, task=task)
        else:
            row = IssueEvent(
                issue_id=issue.id, actor_id=person.id, kind="commented", created_at=issue.created_at
            )
            db_session.add(row)
            db_session.flush()

    def queries() -> int:
        db_session.expire_all()
        seen: list[str] = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        event.listen(db_session.bind, "before_cursor_execute", listen)
        try:
            assert client.get(path).status_code == 200
        finally:
            event.remove(db_session.bind, "before_cursor_execute", listen)
        return len(seen)

    add()
    one = queries()
    for _ in range(10):
        add()

    assert queries() == one


def test_issue_text_is_never_logged(
    sign_in: SignIn, site: Project, issue: Issue, asha: User, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        client = sign_in(asha)
        secret = {"title": "a private matter", "description": "a private matter"}
        client.post(list_url(site), json=secret)
        client.patch(f"/api/issues/{issue.id}", json=secret)
        client.post(list_url(site), json={"title": "a private matter" + "x" * 200})

    assert "private matter" not in caplog.text
