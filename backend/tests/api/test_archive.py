"""Archive and restore a project (M10): who may, what it keeps, and what leaves the app meanwhile.

"Today" is Monday 11 January 2027, 09:00 in the team's time zone (03:30 UTC).
"""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import AIPlan, Project, Task, User
from app.models.enums import PlanStatus, ProjectStatus, TaskStatus
from tests.factories import PAUSED_AT, make_admin, make_plan, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
ARCHIVED = "This project is archived. Restore it first."
TUE, FRI_BEFORE = date(2027, 1, 12), date(2027, 1, 8)


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Admin")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao", email="asha@example.com")


@pytest.fixture()
def site(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website relaunch")


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


def archive(db_session: Session, project: Project, by: User, at: datetime | None = None) -> None:
    """Archive straight in the database, for tests about what an archived project does."""
    project.archived_at = at or datetime(2027, 1, 8, 6, 0, tzinfo=UTC)
    project.archived_by_id = by.id
    db_session.flush()


def ids(page: dict) -> list[int]:
    return [item["id"] for item in page["items"]]


# archive and restore


def test_archiving_records_who_and_when_and_keeps_the_status(
    as_admin: TestClient, site: Project, admin: User, clock: FrozenClock
) -> None:
    response = as_admin.post(f"/api/projects/{site.id}/archive")

    assert response.status_code == 200
    body = response.json()
    assert datetime.fromisoformat(body["archived_at"]) == clock.now()
    assert body["archived_by"] == {"id": admin.id, "name": "Meera Admin"}
    assert body["status"] == "active"


@pytest.mark.parametrize(
    "status",
    [ProjectStatus.PLANNING, ProjectStatus.ACTIVE, ProjectStatus.PAUSED, ProjectStatus.COMPLETED],
)
def test_archive_then_restore_returns_the_project_as_it_was(
    as_admin: TestClient,
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    clock: FrozenClock,
    status: ProjectStatus,
) -> None:
    project = make_project(db_session, manager=admin, status=status)
    before = as_admin.get(f"/api/projects/{project.id}").json()

    as_admin.post(f"/api/projects/{project.id}/archive")
    clock.advance(days=9)  # restored a week and more later: nothing moves
    restored = sign_in(admin).post(f"/api/projects/{project.id}/restore")

    assert restored.status_code == 200
    after = restored.json()
    for key in ("status", "paused_at", "paused_on", "start_date", "deadline", "manager"):
        assert after[key] == before[key], key
    assert (after["archived_at"], after["archived_by"]) == (None, None)
    db_session.refresh(project)
    assert (project.archived_at, project.archived_by_id) == (None, None)
    if status == ProjectStatus.PAUSED:
        assert project.paused_at == PAUSED_AT


def test_restoring_keeps_due_dates_where_they_were(
    as_admin: TestClient,
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
    clock: FrozenClock,
) -> None:
    task = make_task(db_session, project=site, assignee=asha, due_date=TUE)
    as_admin.post(f"/api/projects/{site.id}/archive")
    clock.advance(days=14)

    restored = sign_in(admin).post(f"/api/projects/{site.id}/restore")

    assert restored.status_code == 200
    db_session.refresh(task)
    db_session.refresh(site)
    assert (task.due_date, site.deadline) == (TUE, date(2027, 2, 26))


def test_restoring_restarts_the_grace_before_an_escalation(
    as_admin: TestClient, db_session: Session, site: Project, asha: User, clock: FrozenClock
) -> None:
    late = make_task(db_session, project=site, assignee=asha, due_date=FRI_BEFORE)
    nobody = make_task(db_session, project=site, due_date=FRI_BEFORE)
    archive(db_session, site, site.manager)

    as_admin.post(f"/api/projects/{site.id}/restore")

    db_session.refresh(late)
    db_session.refresh(nobody)
    assert (late.last_activity_at, nobody.last_activity_at) == (clock.now(), None)


def test_archiving_twice_or_restoring_a_project_that_isnt_archived_is_a_409(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    other = make_project(db_session, manager=admin)
    archived_at = datetime(2027, 1, 4, tzinfo=UTC)
    archive(db_session, site, admin, at=archived_at)

    twice = as_admin.post(f"/api/projects/{site.id}/archive")
    not_archived = as_admin.post(f"/api/projects/{other.id}/restore")

    assert twice.status_code == not_archived.status_code == 409
    assert twice.json()["error"]["message"] == "This project is already archived."
    assert not_archived.json()["error"]["message"] == "This project isn't archived."
    db_session.refresh(site)
    assert site.archived_at == archived_at  # the first archive stands


@pytest.mark.parametrize("action", ["archive", "restore"])
def test_only_admins_archive_and_restore(
    client: TestClient,
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
    action: str,
) -> None:
    make_task(db_session, project=site, assignee=asha)  # a member of the project, still not allowed
    archived_at = datetime(2027, 1, 4, tzinfo=UTC)
    if action == "restore":
        archive(db_session, site, admin, at=archived_at)

    assert client.post(f"/api/projects/{site.id}/{action}").status_code == 401
    assert sign_in(asha).post(f"/api/projects/{site.id}/{action}").status_code == 403
    db_session.refresh(site)
    if action == "restore":
        assert (site.archived_at, site.archived_by_id) == (archived_at, admin.id)
    else:
        assert (site.archived_at, site.archived_by_id) == (None, None)


@pytest.mark.parametrize("action", ["archive", "restore"])
def test_archiving_a_missing_project_is_404_and_a_bad_id_422(
    as_admin: TestClient, action: str
) -> None:
    assert as_admin.post(f"/api/projects/999999/{action}").status_code == 404
    assert as_admin.post(f"/api/projects/0/{action}").status_code == 422
    assert as_admin.post(f"/api/projects/abc/{action}").status_code == 422


# the lists


def test_the_project_list_leaves_archived_projects_out(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    kept = make_project(db_session, manager=admin)
    archive(db_session, site, admin)

    page = as_admin.get("/api/projects").json()

    assert (ids(page), page["total"]) == ([kept.id], 1)


def test_archived_true_lists_only_archived_projects_with_who_and_when_newest_first(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    make_project(db_session, manager=admin)  # not archived
    older = make_project(db_session, manager=admin)
    newer = make_project(db_session, manager=admin)
    same_time = make_project(db_session, manager=admin)
    archive(db_session, older, admin, at=datetime(2027, 1, 4, tzinfo=UTC))
    archive(db_session, newer, lead, at=datetime(2027, 1, 8, tzinfo=UTC))
    archive(db_session, same_time, admin, at=datetime(2027, 1, 8, tzinfo=UTC))

    page = as_admin.get("/api/projects", params={"archived": "true"}).json()

    assert (ids(page), page["total"]) == ([same_time.id, newer.id, older.id], 3)
    by_id = {item["id"]: item for item in page["items"]}
    assert by_id[newer.id]["archived_by"] == {"id": lead.id, "name": "Dev Lead"}
    assert datetime.fromisoformat(by_id[older.id]["archived_at"]) == datetime(
        2027, 1, 4, tzinfo=UTC
    )


def test_archived_false_is_the_default_list(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    archive(db_session, make_project(db_session, manager=admin), admin)

    page = as_admin.get("/api/projects", params={"archived": "false"}).json()

    assert ids(page) == [site.id]


def test_with_nothing_archived_the_archived_list_is_empty(
    as_admin: TestClient, site: Project
) -> None:
    page = as_admin.get("/api/projects", params={"archived": "true"}).json()

    assert (page["items"], page["total"]) == ([], 0)


def test_an_employee_asking_for_archived_projects_gets_an_empty_page(
    sign_in: SignIn, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    make_task(db_session, project=site, assignee=asha)
    archive(db_session, site, admin)
    client = sign_in(asha)

    archived = client.get("/api/projects", params={"archived": "true"}).json()
    default = client.get("/api/projects").json()

    assert (archived["items"], archived["total"]) == ([], 0)
    assert (default["items"], default["total"]) == ([], 0)


def test_archived_must_be_true_or_false(as_admin: TestClient) -> None:
    response = as_admin.get("/api/projects", params={"archived": "maybe"})

    assert response.status_code == 422


# employees: an archived project is gone


def test_an_employee_gets_404_for_anything_in_an_archived_project(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
) -> None:
    task = make_task(db_session, project=site, assignee=asha)
    archive(db_session, site, admin)
    employee = sign_in(asha)

    assert employee.get(f"/api/projects/{site.id}").status_code == 404
    assert employee.get(f"/api/projects/{site.id}/overview").status_code == 404
    assert employee.get(f"/api/projects/{site.id}/tasks").status_code == 404
    assert employee.get(f"/api/tasks/{task.id}").status_code == 404
    patch = employee.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})
    assert patch.status_code == 404
    db_session.refresh(task)
    assert task.status == TaskStatus.TODO

    admin_client = sign_in(admin)  # admins still read all of it
    assert admin_client.get(f"/api/projects/{site.id}").status_code == 200
    assert admin_client.get(f"/api/projects/{site.id}/overview").status_code == 200
    assert ids(admin_client.get(f"/api/projects/{site.id}/tasks").json()) == [task.id]
    assert admin_client.get(f"/api/tasks/{task.id}").status_code == 200


def test_archived_work_leaves_the_task_list(
    sign_in: SignIn, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    kept = make_task(db_session, project=make_project(db_session, manager=admin), assignee=asha)
    gone = make_task(db_session, project=site, assignee=asha)
    archive(db_session, site, admin)

    mine = sign_in(asha).get("/api/tasks").json()
    asked_for = sign_in(asha).get("/api/tasks", params={"project_id": site.id}).json()
    everyone = sign_in(admin).get("/api/tasks").json()
    one_project = sign_in(admin).get("/api/tasks", params={"project_id": site.id}).json()

    assert (ids(mine), mine["total"]) == ([kept.id], 1)
    assert (asked_for["items"], asked_for["total"]) == ([], 0)
    assert (ids(everyone), everyone["total"]) == ([kept.id], 1)
    assert ids(one_project) == [gone.id]  # an admin asking for the project still gets its tasks


# admins: an archived project is read-only


def _task_requests(project: Project, task: Task, other: User) -> list[tuple[str, str, dict]]:
    return [
        ("post", f"/api/projects/{project.id}/tasks", {"title": "One more"}),
        ("patch", f"/api/tasks/{task.id}", {"title": "Renamed"}),
        ("patch", f"/api/tasks/{task.id}", {"status": "completed"}),
        ("patch", f"/api/tasks/{task.id}", {"assignee_id": other.id}),
        ("patch", f"/api/tasks/{task.id}", {"blocked_reason": "Waiting"}),
        ("patch", f"/api/tasks/{task.id}", {}),
        ("delete", f"/api/tasks/{task.id}", {}),
    ]


def test_an_admin_cant_add_change_or_delete_tasks_in_an_archived_project(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar", email="ravi@example.com")
    task = make_task(db_session, project=site, assignee=asha, title="Ship it")
    archive(db_session, site, admin)

    for method, url, body in _task_requests(site, task, ravi):
        kwargs = {"json": body} if method != "delete" else {}
        response = getattr(as_admin, method)(url, **kwargs)
        assert response.status_code == 409, (method, url, body)
        assert response.json()["error"]["message"] == ARCHIVED

    db_session.expire_all()
    [unchanged] = db_session.scalars(select(Task).where(Task.project_id == site.id)).all()
    assert (unchanged.id, unchanged.title, unchanged.status) == (task.id, "Ship it", "todo")
    assert (unchanged.assignee_id, unchanged.blocked_reason) == (asha.id, None)


def test_after_restore_tasks_change_again(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    ravi = make_user(db_session, name="Ravi Kumar", email="ravi@example.com")
    task = make_task(db_session, project=site, assignee=asha)
    archive(db_session, site, admin)
    as_admin.post(f"/api/projects/{site.id}/restore")

    expected = [201, 200, 200, 200, 200, 200, 204]
    for (method, url, body), status in zip(_task_requests(site, task, ravi), expected, strict=True):
        if body == {"blocked_reason": "Waiting"}:
            as_admin.patch(f"/api/tasks/{task.id}", json={"status": "todo"})  # reopen first
        kwargs = {"json": body} if method != "delete" else {}
        assert getattr(as_admin, method)(url, **kwargs).status_code == status, (method, body)


@pytest.mark.parametrize(
    ("status", "method", "action", "body"),
    [
        (ProjectStatus.ACTIVE, "patch", "", {"name": "Renamed"}),
        (ProjectStatus.ACTIVE, "post", "/pause", None),  # once a KeyError, a 500
        (ProjectStatus.PLANNING, "post", "/pause", None),
        (ProjectStatus.PAUSED, "post", "/resume", None),
        (ProjectStatus.ACTIVE, "post", "/complete", None),
        (ProjectStatus.COMPLETED, "post", "/reopen", None),
    ],
)
def test_an_archived_project_cant_be_edited_or_change_state(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    status: ProjectStatus,
    method: str,
    action: str,
    body: dict | None,
) -> None:
    project = make_project(db_session, manager=admin, status=status, name="Kept")
    archive(db_session, project, admin)

    url = f"/api/projects/{project.id}{action}"
    response = as_admin.patch(url, json=body) if method == "patch" else as_admin.post(url)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == ARCHIVED
    db_session.refresh(project)
    assert (project.status, project.name) == (status, "Kept")


def test_an_archived_project_can_be_handed_to_a_new_manager(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    project = make_project(db_session, manager=admin, status=ProjectStatus.PAUSED)
    archived_at = datetime(2027, 1, 4, tzinfo=UTC)
    archive(db_session, project, admin, at=archived_at)

    response = as_admin.patch(f"/api/projects/{project.id}", json={"manager_id": lead.id})

    assert response.status_code == 200
    body = response.json()
    assert body["manager"] == {"id": lead.id, "name": "Dev Lead"}
    assert body["archived_by"] == {"id": admin.id, "name": "Meera Admin"}
    assert datetime.fromisoformat(body["archived_at"]) == archived_at
    assert body["status"] == "paused"


@pytest.mark.parametrize(
    "extra",
    [{"name": "Renamed"}, {"description": None}],
    ids=["a new name", "an explicit null"],
)
def test_a_handover_with_any_other_change_is_refused_in_an_archived_project(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, extra: dict
) -> None:
    lead = make_admin(db_session, name="Dev Lead", email="lead@example.com")
    archive(db_session, site, admin)

    response = as_admin.patch(f"/api/projects/{site.id}", json={"manager_id": lead.id, **extra})

    assert response.status_code == 409
    assert response.json()["error"]["message"] == ARCHIVED
    db_session.refresh(site)
    assert (site.manager_id, site.name) == (admin.id, "Website relaunch")


def test_an_empty_edit_of_an_archived_project_is_refused(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    archive(db_session, site, admin)

    response = as_admin.patch(f"/api/projects/{site.id}", json={})

    assert response.status_code == 409
    assert response.json()["error"]["message"] == ARCHIVED


def test_the_new_manager_of_an_archived_project_must_be_an_active_admin(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    archive(db_session, site, admin)

    response = as_admin.patch(f"/api/projects/{site.id}", json={"manager_id": asha.id})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "manager_id"


def test_an_admin_who_managed_an_archived_project_can_leave_after_the_handover(
    as_admin: TestClient, db_session: Session, admin: User
) -> None:
    leaving = make_admin(db_session, name="Leaving Admin", email="leaving@example.com")
    project = make_project(db_session, manager=leaving)
    archive(db_session, project, leaving)

    refused = as_admin.patch(f"/api/users/{leaving.id}", json={"is_active": False})
    handover = as_admin.patch(f"/api/projects/{project.id}", json={"manager_id": admin.id})
    done = as_admin.patch(f"/api/users/{leaving.id}", json={"is_active": False})

    assert refused.status_code == 409  # still manages the archived project
    assert handover.status_code == 200
    assert done.status_code == 200
    db_session.refresh(leaving)
    assert leaving.is_active is False


def test_deactivating_someone_unassigns_their_open_tasks_in_archived_projects_too(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    open_task = make_task(db_session, project=site, assignee=asha)
    done = make_task(db_session, project=site, assignee=asha, status=TaskStatus.COMPLETED)
    archive(db_session, site, admin)

    response = as_admin.patch(f"/api/users/{asha.id}", json={"is_active": False})

    assert response.status_code == 200
    db_session.refresh(open_task)
    db_session.refresh(done)
    assert (open_task.assignee_id, done.assignee_id) == (None, asha.id)


def test_an_archived_project_can_still_be_deleted(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, asha: User
) -> None:
    make_task(db_session, project=site, assignee=asha)
    archive(db_session, site, admin)

    assert as_admin.delete(f"/api/projects/{site.id}").status_code == 204
    db_session.expire_all()
    assert db_session.get(Project, site.id) is None


# AI plans


@pytest.fixture()
def ai_key() -> Iterator[None]:
    settings = get_settings().model_copy(update={"llm_api_key": SecretStr("test-key")})
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


def test_archiving_discards_the_open_plan_and_keeps_finished_ones(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    failed = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)
    open_plan = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.READY)
    open_id = open_plan.id

    as_admin.post(f"/api/projects/{site.id}/archive")

    db_session.expire_all()
    assert db_session.get(AIPlan, open_id) is None
    assert db_session.get(AIPlan, failed.id) is not None


@pytest.mark.usefixtures("ai_key")
def test_no_plan_is_asked_for_applied_or_retried_in_an_archived_project(
    as_admin: TestClient, db_session: Session, site: Project, admin: User
) -> None:
    failed = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)
    archive(db_session, site, admin)
    # left over from before the archive (the archive itself discards it)
    ready = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.READY)
    meeting = {
        "source": "transcript",
        "text": "[00:00:01] A: I'll do it.",
        "meeting_date": "2027-01-08",
    }

    scope = as_admin.post(
        f"/api/projects/{site.id}/plans", json={"source": "scope", "text": "A pricing page."}
    )
    transcript = as_admin.post(f"/api/projects/{site.id}/plans", json=meeting)
    apply = as_admin.post(f"/api/plans/{ready.id}/apply", json={"tasks": []})
    retry = as_admin.post(f"/api/plans/{failed.id}/retry")

    for response in (scope, transcript, apply, retry):
        assert response.status_code == 409
        assert response.json()["error"]["message"] == ARCHIVED
    db_session.expire_all()
    plans = db_session.scalars(select(AIPlan).where(AIPlan.project_id == site.id)).all()
    assert {(p.id, p.status) for p in plans} == {
        (failed.id, PlanStatus.FAILED),
        (ready.id, PlanStatus.READY),
    }
    assert db_session.scalars(select(Task).where(Task.project_id == site.id)).all() == []


# every number leaves archived work out, and gets it back on restore


@pytest.fixture()
def archived_work(db_session: Session, site: Project, admin: User, asha: User) -> list[Task]:
    """In `site`, Asha's late, blocked, due-this-week and done work, and an unassigned task."""
    done = make_task(db_session, project=site, assignee=asha, status=TaskStatus.COMPLETED)
    return [
        make_task(db_session, project=site, assignee=asha, due_date=FRI_BEFORE),
        make_task(
            db_session,
            project=site,
            assignee=asha,
            status=TaskStatus.IN_PROGRESS,
            due_date=TUE,
        ),
        make_task(db_session, project=site, assignee=asha, due_date=date(2027, 3, 1)),
        make_task(db_session, project=site, due_date=FRI_BEFORE),
        done,
    ]


def _block(db_session: Session, task: Task) -> None:
    task.blocked_reason = "Waiting for the copy"
    db_session.flush()


def test_archived_work_leaves_home_and_comes_back_after_restore(
    as_admin: TestClient,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
    archived_work: list[Task],
) -> None:
    _block(db_session, archived_work[1])
    other = make_project(db_session, manager=admin, name="Kept")
    make_task(db_session, project=other, assignee=asha, due_date=TUE)
    before = as_admin.get("/api/dashboard").json()

    as_admin.post(f"/api/projects/{site.id}/archive")
    during = as_admin.get("/api/dashboard").json()
    as_admin.post(f"/api/projects/{site.id}/restore")
    after = as_admin.get("/api/dashboard").json()

    assert during["totals"] == {
        "projects": 1,
        "tasks": 1,
        "todo": 1,
        "in_progress": 0,
        "review": 0,
        "completed": 0,
    }
    assert during["attention"] == {"overdue": 0, "blocked": 0, "unassigned": 0, "over_capacity": 0}
    assert [p["id"] for p in during["projects"]] == [other.id]
    assert during["projects_total"] == 1
    [person] = during["people"]
    assert (person["todo"], person["in_progress"], person["completed"], person["overdue"]) == (
        1,
        0,
        0,
        0,
    )
    assert person["week_hours"] == 4
    assert during["unassigned"] == {"todo": 0, "in_progress": 0, "review": 0, "completed": 0}
    assert before["totals"]["tasks"] == 6 and before["attention"]["blocked"] == 1
    assert after == before


def test_home_numbers_still_match_the_task_lists_they_open(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, archived_work: list[Task]
) -> None:
    archive(db_session, site, admin)

    home = as_admin.get("/api/dashboard").json()
    every = as_admin.get("/api/tasks").json()
    todo = as_admin.get("/api/tasks", params={"status": "todo"}).json()

    assert (home["totals"]["tasks"], every["total"]) == (0, 0)
    assert (home["totals"]["todo"], todo["total"]) == (0, 0)


def test_archived_work_leaves_the_people_list(
    as_admin: TestClient,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
    archived_work: list[Task],
) -> None:
    def asha_row() -> dict:
        [row] = [u for u in as_admin.get("/api/users").json()["items"] if u["id"] == asha.id]
        return {k: row[k] for k in ("open_tasks", "open_hours", "overdue_tasks", "week_hours")}

    before = asha_row()
    archive(db_session, site, admin)
    during = asha_row()
    single = as_admin.get(f"/api/users/{asha.id}").json()

    assert before == {"open_tasks": 3, "open_hours": 12, "overdue_tasks": 1, "week_hours": 8}
    assert during == {"open_tasks": 0, "open_hours": 0, "overdue_tasks": 0, "week_hours": 0}
    assert (single["open_tasks"], single["week_hours"]) == (0, 0)


def test_archived_work_leaves_every_group_of_my_work(
    sign_in: SignIn,
    db_session: Session,
    site: Project,
    admin: User,
    asha: User,
    clock: FrozenClock,
    archived_work: list[Task],
) -> None:
    today = make_task(db_session, project=site, assignee=asha, due_date=date(2027, 1, 11))
    _block(db_session, today)
    archived_work[-1].completed_at = clock.now() - timedelta(hours=1)  # recently done
    paused = make_project(db_session, manager=admin, status=ProjectStatus.PAUSED)
    on_hold = make_task(db_session, project=paused, assignee=asha)
    client = sign_in(asha)

    def summary() -> dict:
        return client.get("/api/me/summary").json()

    before = summary()
    archive(db_session, site, admin)
    during = summary()
    site.archived_at = site.archived_by_id = None
    db_session.flush()
    after = summary()

    groups = during["groups"]
    for name in ("overdue", "today", "next_7_days", "later", "recently_done"):
        assert (groups[name]["items"], groups[name]["total"]) == ([], 0), name
    assert ids(groups["on_hold"]) == [on_hold.id]  # paused work still waits there
    assert during["counts"] == {"overdue": 0, "due_today": 0, "due_next_7_days": 0, "blocked": 0}
    assert before["counts"] == {"overdue": 1, "due_today": 1, "due_next_7_days": 1, "blocked": 1}
    assert before["groups"]["recently_done"]["total"] == 1
    assert after == before


def test_archived_work_is_not_late(
    as_admin: TestClient, db_session: Session, site: Project, admin: User, archived_work: list[Task]
) -> None:
    archive(db_session, site, admin)

    task = as_admin.get(f"/api/tasks/{archived_work[0].id}").json()
    project = as_admin.get(f"/api/projects/{site.id}").json()

    assert task["is_overdue"] is False
    assert project["stats"]["overdue"] == 0
    assert project["stats"]["total_tasks"] == 5  # its own numbers still count every task
