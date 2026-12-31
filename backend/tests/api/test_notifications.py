"""The in-app inbox: who hears about which change, and that a person only reaches their own rows."""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import Project, Task, User, UserNotification
from app.models.enums import PlanStatus, ProjectStatus, TaskStatus, UserNotificationKind
from tests.factories import make_admin, make_plan, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
ASSIGNED = UserNotificationKind.TASK_ASSIGNED
STATUS = UserNotificationKind.STATUS_CHANGED


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def lead(db_session: Session) -> User:
    """A second admin, who doesn't manage the project."""
    return make_admin(db_session, name="Dev Lead")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi Kumar")


@pytest.fixture()
def site(db_session: Session, meera: User) -> Project:
    return make_project(db_session, manager=meera, name="Website relaunch")


@pytest.fixture()
def task(db_session: Session, site: Project, asha: User) -> Task:
    return make_task(db_session, project=site, assignee=asha, title="Build the login page")


def rows(db_session: Session) -> list[UserNotification]:
    db_session.expire_all()
    return list(db_session.scalars(select(UserNotification).order_by(UserNotification.id)))


def told(db_session: Session) -> list[tuple[int, UserNotificationKind]]:
    """(who, what), in a fixed order."""
    return sorted((row.recipient_id, row.kind) for row in rows(db_session))


def ring(
    db_session: Session,
    person: User,
    text: str = "Something happened",
    *,
    at: datetime = datetime(2027, 1, 11, tzinfo=UTC),
    read: bool = False,
    **links: Any,
) -> UserNotification:
    row = UserNotification(
        recipient_id=person.id,
        kind=ASSIGNED,
        text=text,
        created_at=at,
        read_at=at if read else None,
        **links,
    )
    db_session.add(row)
    db_session.flush()
    return row


# which change tells whom


def test_a_new_task_tells_its_assignee(
    sign_in: SignIn, db_session: Session, site: Project, meera: User, asha: User, clock: FrozenClock
) -> None:
    created = sign_in(meera).post(
        f"/api/projects/{site.id}/tasks",
        json={"title": "Ship the pricing page", "assignee_id": asha.id, "status": "in_progress"},
    )

    assert created.status_code == 201, created.text
    [row] = rows(db_session)
    assert (row.recipient_id, row.kind, row.actor_id) == (asha.id, ASSIGNED, meera.id)
    assert (row.project_id, row.task_id) == (site.id, created.json()["id"])
    assert row.text == 'Meera Rao assigned you "Ship the pricing page" in Website relaunch'
    assert (row.read_at, row.dedupe_key, row.created_at) == (None, None, clock.now())


def test_a_new_task_nobody_has_tells_nobody(
    sign_in: SignIn, db_session: Session, site: Project, meera: User
) -> None:
    sign_in(meera).post(f"/api/projects/{site.id}/tasks", json={"title": "Later"})

    assert rows(db_session) == []


def test_reassigning_tells_only_the_new_assignee(
    sign_in: SignIn, db_session: Session, task: Task, lead: User, ravi: User
) -> None:
    sign_in(lead).patch(f"/api/tasks/{task.id}", json={"assignee_id": ravi.id})

    assert told(db_session) == [(ravi.id, ASSIGNED)]


@pytest.mark.parametrize("change", ["same person", "nobody", "title only"])
def test_a_change_that_gives_the_task_to_nobody_new_tells_nobody(
    sign_in: SignIn, db_session: Session, task: Task, lead: User, asha: User, change: str
) -> None:
    body = {
        "same person": {"assignee_id": asha.id},
        "nobody": {"assignee_id": None},
        "title only": {"title": "Build the sign-in page"},
    }[change]

    assert sign_in(lead).patch(f"/api/tasks/{task.id}", json=body).status_code == 200
    assert rows(db_session) == []


def test_an_employees_move_tells_the_manager_and_not_themselves(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, meera: User
) -> None:
    sign_in(asha).patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    [row] = rows(db_session)
    assert (row.recipient_id, row.kind, row.actor_id) == (meera.id, STATUS, asha.id)
    assert row.text == 'Asha Rao moved "Build the login page" in Website relaunch to In progress'


def test_the_managers_move_tells_the_assignee_and_not_themselves(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, meera: User
) -> None:
    sign_in(meera).patch(f"/api/tasks/{task.id}", json={"status": "completed"})

    assert told(db_session) == [(asha.id, STATUS)]


def test_another_admins_move_tells_the_manager_and_the_assignee(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, meera: User, lead: User
) -> None:
    sign_in(lead).patch(f"/api/tasks/{task.id}", json={"status": "completed"})

    assert told(db_session) == sorted([(meera.id, STATUS), (asha.id, STATUS)])


def test_saving_the_same_status_tells_nobody(
    sign_in: SignIn, db_session: Session, task: Task, asha: User
) -> None:
    sign_in(asha).patch(f"/api/tasks/{task.id}", json={"status": "todo"})

    assert rows(db_session) == []


def test_reassigned_and_moved_at_once_tells_the_new_assignee_only_about_the_task(
    sign_in: SignIn, db_session: Session, task: Task, meera: User, lead: User, ravi: User
) -> None:
    sign_in(lead).patch(
        f"/api/tasks/{task.id}", json={"assignee_id": ravi.id, "status": "in_progress"}
    )

    assert told(db_session) == sorted([(ravi.id, ASSIGNED), (meera.id, STATUS)])


def test_reopened_work_of_someone_who_left_tells_the_manager_only(
    sign_in: SignIn, db_session: Session, site: Project, meera: User, lead: User
) -> None:
    gone = make_user(db_session, active=False)
    done = make_task(db_session, project=site, assignee=gone, status=TaskStatus.COMPLETED)

    response = sign_in(lead).patch(f"/api/tasks/{done.id}", json={"status": "todo"})

    assert response.json()["assignee"] is None
    assert told(db_session) == [(meera.id, STATUS)]


def test_someone_inactive_is_never_told(
    sign_in: SignIn, db_session: Session, site: Project, asha: User, meera: User
) -> None:
    task = make_task(db_session, project=site, assignee=asha)
    meera.is_active = False  # the app refuses this while she manages a project; a script might not
    db_session.flush()

    sign_in(asha).patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    assert rows(db_session) == []


@pytest.mark.parametrize("status", [ProjectStatus.PAUSED, ProjectStatus.COMPLETED])
def test_a_persons_change_rings_in_a_project_on_hold_too(
    sign_in: SignIn, db_session: Session, meera: User, lead: User, asha: User, status: ProjectStatus
) -> None:
    held = make_project(db_session, manager=meera, status=status)
    task = make_task(db_session, project=held, assignee=asha)

    sign_in(lead).patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    assert told(db_session) == sorted([(meera.id, STATUS), (asha.id, STATUS)])


def test_a_refused_change_leaves_no_row(
    sign_in: SignIn, db_session: Session, site: Project, task: Task, meera: User, asha: User
) -> None:
    admin = sign_in(meera)
    left = make_user(db_session, active=False)
    refused = [
        admin.patch(f"/api/tasks/{task.id}", json={"assignee_id": left.id, "status": "completed"}),
        admin.post(f"/api/projects/{site.id}/tasks", json={"title": "X", "assignee_id": left.id}),
        admin.patch(f"/api/tasks/{task.id}", json={"status": "completed", "blocked_reason": "x"}),
        sign_in(asha).patch(f"/api/tasks/{task.id}", json={"status": "completed", "title": "x"}),
    ]

    assert [r.status_code for r in refused] == [422, 422, 422, 403]
    assert rows(db_session) == []


def test_a_change_that_fails_to_save_leaves_no_row(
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
            client.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})
    db_session.rollback()

    assert rows(db_session) == []


def test_the_longest_names_and_titles_fit(sign_in: SignIn, db_session: Session) -> None:
    boss = make_admin(db_session, name="N" * 100)
    lead = make_admin(db_session, name="L" * 100)
    person = make_user(db_session)
    project = make_project(db_session, manager=boss, name="P" * 120)
    client = sign_in(lead)

    created = client.post(
        f"/api/projects/{project.id}/tasks", json={"title": "T" * 200, "assignee_id": person.id}
    )
    moved = client.patch(f"/api/tasks/{created.json()['id']}", json={"status": "in_progress"})

    assert (created.status_code, moved.status_code) == (201, 200)
    assert len(rows(db_session)) == 3
    assert all("T" * 200 in row.text and "P" * 120 in row.text for row in rows(db_session))


# an AI plan


def apply_plan(
    client: TestClient, db_session: Session, project: Project, admin: User, people: list[User]
) -> Any:
    """Apply a ready plan with one task for each person in `people` (repeats allowed)."""
    tasks = [
        {
            "step": 0,
            "title": f"Task {n}",
            "description": "",
            "job_role": "Designer",
            "estimate_hours": 4,
            "priority": "medium",
            "include": True,
            "flags": [],
            "assignee_id": person.id,
            "assignee_source": "allocator",
            "due_date": "2027-01-15",
            "due_source": "allocator",
            "reason": "",
        }
        for n, person in enumerate(people)
    ]
    plan = make_plan(db_session, project=project, requested_by=admin, status=PlanStatus.READY)
    plan.result = {"version": 1, "steps": [], "tasks": tasks, "notes": [], "calls": []}
    db_session.flush()
    fields = (
        "title",
        "description",
        "job_role",
        "estimate_hours",
        "priority",
        "include",
        "assignee_id",
        "due_date",
    )
    edits = {"tasks": [{name: task[name] for name in fields} for task in tasks]}
    return client.post(f"/api/plans/{plan.id}/apply", json=edits)


def test_applying_a_plan_tells_each_person_once(
    sign_in: SignIn, db_session: Session, site: Project, meera: User, asha: User, ravi: User
) -> None:
    response = apply_plan(sign_in(meera), db_session, site, meera, [asha, ravi, asha, asha])

    assert response.status_code == 201, response.text
    by_person = {row.recipient_id: row for row in rows(db_session)}
    assert len(rows(db_session)) == 2
    many, single = by_person[asha.id], by_person[ravi.id]
    assert many.text == "Meera Rao assigned you 3 tasks in Website relaunch"
    assert (many.kind, many.project_id, many.task_id) == (ASSIGNED, site.id, None)
    assert single.text == 'Meera Rao assigned you "Task 1" in Website relaunch'
    assert single.task_id == response.json()["task_ids"][1]


def test_a_refused_plan_tells_nobody(
    sign_in: SignIn, db_session: Session, site: Project, meera: User, asha: User
) -> None:
    left = make_user(db_session, active=False)

    response = apply_plan(sign_in(meera), db_session, site, meera, [asha, left])

    assert response.status_code == 422
    assert rows(db_session) == []


# reading


def test_an_empty_inbox(sign_in: SignIn, asha: User) -> None:
    client = sign_in(asha)

    assert client.get("/api/notifications").json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }
    assert client.get("/api/notifications/unread-count").json() == {"unread": 0}
    assert client.post("/api/notifications/read-all").status_code == 204


def test_a_row_carries_its_text_and_links_and_nothing_else(
    sign_in: SignIn, db_session: Session, task: Task, asha: User, meera: User, clock: FrozenClock
) -> None:
    sign_in(meera).patch(f"/api/tasks/{task.id}", json={"status": "completed"})

    [item] = sign_in(asha).get("/api/notifications").json()["items"]

    assert item == {
        "id": item["id"],
        "kind": "status_changed",
        "text": 'Meera Rao moved "Build the login page" in Website relaunch to Completed',
        "actor": {"id": meera.id, "name": "Meera Rao"},
        "project_id": task.project_id,
        "task_id": task.id,
        "issue_id": None,
        "read_at": None,
        "created_at": "2027-01-11T03:30:00Z",
    }


def test_newest_first_in_pages(sign_in: SignIn, db_session: Session, asha: User) -> None:
    for text, day in (("second", 9), ("oldest", 8), ("newest", 11), ("third", 10)):
        ring(db_session, asha, text, at=datetime(2027, 1, day, tzinfo=UTC))
    client = sign_in(asha)

    first = client.get("/api/notifications", params={"limit": 3}).json()
    rest = client.get("/api/notifications", params={"limit": 3, "offset": 3}).json()

    assert [i["text"] for i in first["items"]] == ["newest", "third", "second"]
    assert [i["text"] for i in rest["items"]] == ["oldest"]
    assert (first["total"], rest["total"], rest["offset"]) == (4, 4, 3)


def test_rows_of_one_moment_keep_one_order_across_pages(
    sign_in: SignIn, db_session: Session, asha: User
) -> None:
    made = [ring(db_session, asha, str(n)).id for n in range(5)]
    client = sign_in(asha)

    seen = [
        client.get("/api/notifications", params={"limit": 1, "offset": n}).json()["items"][0]["id"]
        for n in range(5)
    ]

    assert seen == made[::-1]


def test_unread_lists_and_counts_only_unread(
    sign_in: SignIn, db_session: Session, asha: User
) -> None:
    ring(db_session, asha, "seen", read=True)
    ring(db_session, asha, "new")
    client = sign_in(asha)

    unread = client.get("/api/notifications", params={"unread": "true"}).json()

    assert ([i["text"] for i in unread["items"]], unread["total"]) == (["new"], 1)
    assert client.get("/api/notifications").json()["total"] == 2
    assert client.get("/api/notifications", params={"unread": "false"}).json()["total"] == 2
    assert client.get("/api/notifications/unread-count").json() == {"unread": 1}


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "unread=perhaps"])
def test_a_bad_query_is_422(sign_in: SignIn, asha: User, query: str) -> None:
    assert sign_in(asha).get(f"/api/notifications?{query}").status_code == 422


def test_a_page_costs_the_same_queries_however_many_people_acted(
    sign_in: SignIn, db_session: Session, asha: User
) -> None:
    client = sign_in(asha)

    def queries() -> int:
        db_session.expire_all()
        seen: list[str] = []
        listen = lambda *args: seen.append(args[2])  # noqa: E731
        event.listen(db_session.bind, "before_cursor_execute", listen)
        try:
            assert client.get("/api/notifications").status_code == 200
        finally:
            event.remove(db_session.bind, "before_cursor_execute", listen)
        return len(seen)

    ring(db_session, asha, actor_id=make_admin(db_session).id)
    one = queries()
    for _ in range(10):
        ring(db_session, asha, actor_id=make_admin(db_session).id)

    assert queries() == one


# marking read


def test_marking_twice_keeps_the_first_time(
    sign_in: SignIn, db_session: Session, asha: User, clock: FrozenClock
) -> None:
    row = ring(db_session, asha)
    client = sign_in(asha)

    assert client.post(f"/api/notifications/{row.id}/read").status_code == 204
    first = rows(db_session)[0].read_at
    clock.advance(hours=1)
    assert client.post(f"/api/notifications/{row.id}/read").status_code == 204

    assert first is not None and rows(db_session)[0].read_at == first
    assert client.get("/api/notifications/unread-count").json() == {"unread": 0}


def test_marking_all_read_leaves_other_people_and_earlier_times_alone(
    sign_in: SignIn, db_session: Session, asha: User, ravi: User, clock: FrozenClock
) -> None:
    before = ring(db_session, asha, "read before", read=True)
    old_time = before.read_at
    ring(db_session, asha, "new")
    theirs = ring(db_session, ravi, "Ravi's")

    assert sign_in(asha).post("/api/notifications/read-all").status_code == 204

    assert [r.read_at for r in rows(db_session)] == [old_time, clock.now(), None]
    assert sign_in(ravi).get("/api/notifications/unread-count").json() == {"unread": 1}
    assert theirs.read_at is None


@pytest.mark.parametrize("who", ["employee", "admin"])
def test_someone_elses_row_cant_be_seen_or_marked(
    sign_in: SignIn, db_session: Session, asha: User, ravi: User, meera: User, who: str
) -> None:
    row = ring(db_session, asha)
    client = sign_in({"employee": ravi, "admin": meera}[who])

    assert client.get("/api/notifications").json()["total"] == 0
    response = client.post(f"/api/notifications/{row.id}/read")

    assert response.status_code == 404
    missing = client.post("/api/notifications/999999/read")
    assert missing.status_code == 404
    assert missing.json()["error"]["message"] == "Notification 999999 not found."
    assert rows(db_session)[0].read_at is None


def test_a_bad_id_is_422(sign_in: SignIn, asha: User) -> None:
    assert sign_in(asha).post("/api/notifications/0/read").status_code == 422


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/notifications"),
        ("GET", "/api/notifications/unread-count"),
        ("POST", "/api/notifications/1/read"),
        ("POST", "/api/notifications/read-all"),
    ],
)
def test_signed_out_is_401(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


# history outlives what it was about


def test_deleting_a_task_or_its_project_keeps_the_history(
    sign_in: SignIn, db_session: Session, task: Task, site: Project, meera: User, asha: User
) -> None:
    admin = sign_in(meera)
    admin.patch(f"/api/tasks/{task.id}", json={"status": "completed"})
    said = rows(db_session)[0].text

    assert admin.delete(f"/api/tasks/{task.id}").status_code == 204
    [item] = sign_in(asha).get("/api/notifications").json()["items"]
    assert (item["text"], item["task_id"], item["project_id"]) == (said, None, site.id)

    assert sign_in(meera).delete(f"/api/projects/{site.id}").status_code == 204
    [item] = sign_in(asha).get("/api/notifications").json()["items"]
    assert (item["text"], item["project_id"]) == (said, None)


def test_a_row_says_no_more_than_its_text_once_the_project_is_archived_or_the_task_moved_on(
    sign_in: SignIn, db_session: Session, task: Task, site: Project, meera: User, asha: User
) -> None:
    admin = sign_in(meera)
    admin.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})
    before = sign_in(asha).get("/api/notifications").json()
    admin = sign_in(meera)
    admin.patch(f"/api/tasks/{task.id}", json={"assignee_id": None, "title": "Secret new title"})
    admin.post(f"/api/projects/{site.id}/archive")

    client = sign_in(asha)

    assert client.get("/api/notifications").json() == before
    assert client.get(f"/api/tasks/{task.id}").status_code == 404
