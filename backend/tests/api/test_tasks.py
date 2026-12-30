"""Tasks: creation rules, the brief's filters/search/sort, role scoping and status changes."""

from collections.abc import Callable
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Project, Task, User
from app.models.enums import TaskPriority, TaskStatus
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha", email="asha@example.com")


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


def titles(response) -> list[str]:  # noqa: ANN001
    return [t["title"] for t in response.json()["items"]]


# create


def test_admin_adds_a_task_with_sensible_defaults(
    as_admin: TestClient, project: Project, asha: User
) -> None:
    response = as_admin.post(
        f"/api/projects/{project.id}/tasks", json={"title": " Build login ", "assignee_id": asha.id}
    )

    assert response.status_code == 201
    task = response.json()
    assert task["title"] == "Build login"
    assert (task["status"], task["priority"], task["estimate_hours"]) == ("todo", "medium", 4)
    assert task["assignee"] == {"id": asha.id, "name": "Asha"}
    assert task["project"] == {"id": project.id, "name": "Website", "status": "active"}
    assert task["source"] == "manual"


def test_task_created_as_completed_records_when(
    as_admin: TestClient, project: Project, clock: FrozenClock
) -> None:
    task = as_admin.post(
        f"/api/projects/{project.id}/tasks", json={"title": "Done already", "status": "completed"}
    ).json()

    assert task["completed_at"].startswith("2027-01-11")


def test_task_in_a_missing_project_is_404(as_admin: TestClient) -> None:
    assert as_admin.post("/api/projects/999999/tasks", json={"title": "X"}).status_code == 404


@pytest.mark.parametrize("who", ["missing", "inactive", "admin"])
def test_assignee_must_be_an_active_employee(
    as_admin: TestClient, project: Project, db_session: Session, admin: User, who: str
) -> None:
    assignee_id = {
        "missing": 999999,
        "inactive": make_user(db_session, active=False).id,
        "admin": admin.id,
    }[who]

    response = as_admin.post(
        f"/api/projects/{project.id}/tasks", json={"title": "X", "assignee_id": assignee_id}
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "assignee_id"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", ""),
        ("title", "   "),
        ("title", "x" * 201),
        ("estimate_hours", 0),
        ("estimate_hours", 80.5),
        ("estimate_hours", 0.04),  # would round to 0.0 in the column
        ("estimate_hours", 0.25),  # half-hour steps only
        ("priority", "urgent"),
        ("status", "blocked"),
        ("due_date", "31-01-2027"),
    ],
)
def test_invalid_task_details_are_422(
    as_admin: TestClient, project: Project, field: str, value: object
) -> None:
    body = {"title": "Valid", field: value}

    assert as_admin.post(f"/api/projects/{project.id}/tasks", json=body).status_code == 422


@pytest.mark.parametrize("estimate", [0.5, 80])
def test_boundary_values_are_accepted(
    as_admin: TestClient, project: Project, estimate: float
) -> None:
    body = {"title": "x" * 200, "estimate_hours": estimate}

    response = as_admin.post(f"/api/projects/{project.id}/tasks", json=body)

    assert response.status_code == 201
    assert response.json()["estimate_hours"] == estimate


def test_ids_beyond_the_database_range_are_422(as_admin: TestClient, project: Project) -> None:
    too_big = 2**31

    assert as_admin.get(f"/api/tasks/{too_big}").status_code == 422
    assert as_admin.get("/api/tasks/0").status_code == 422
    assert as_admin.get("/api/tasks", params={"project_id": too_big}).status_code == 422
    assert as_admin.get("/api/tasks", params={"assignee_id": too_big}).status_code == 422
    assert as_admin.get("/api/tasks", params={"offset": 2**63}).status_code == 422
    body = {"title": "X", "assignee_id": too_big}
    assert as_admin.post(f"/api/projects/{project.id}/tasks", json=body).status_code == 422


def test_signed_out_callers_get_401(client: TestClient) -> None:
    assert client.get("/api/tasks").status_code == 401
    assert client.get("/api/projects/1/tasks").status_code == 401
    assert client.get("/api/tasks/1").status_code == 401
    assert client.patch("/api/tasks/1", json={"status": "completed"}).status_code == 401


def test_employees_cannot_create_or_delete_tasks(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha)
    client = sign_in(asha)

    assert client.post(f"/api/projects/{project.id}/tasks", json={"title": "X"}).status_code == 403
    assert client.delete(f"/api/tasks/{task.id}").status_code == 403


# a project's task list


def test_project_with_no_tasks_returns_an_empty_page(
    as_admin: TestClient, project: Project
) -> None:
    response = as_admin.get(f"/api/projects/{project.id}/tasks")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


def test_tasks_of_a_missing_project_are_404_not_an_empty_list(as_admin: TestClient) -> None:
    assert as_admin.get("/api/projects/999999/tasks").status_code == 404


def test_employee_sees_only_their_own_tasks_in_a_project(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    make_task(db_session, project=project, assignee=asha, title="Mine")
    make_task(db_session, project=project, assignee=make_user(db_session), title="Theirs")
    make_task(db_session, project=project, title="Nobody's")

    response = sign_in(asha).get(f"/api/projects/{project.id}/tasks")

    assert titles(response) == ["Mine"]


def test_employee_gets_404_for_a_project_they_are_not_on(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    make_task(db_session, project=project, title="Someone else's")

    assert sign_in(asha).get(f"/api/projects/{project.id}/tasks").status_code == 404


# filters, search, sort, paging


@pytest.fixture()
def board(db_session: Session, project: Project, asha: User) -> None:
    """Five tasks covering every filter; created in this order."""
    ravi = make_user(db_session, name="Ravi", email="ravi@example.com")
    make_task(
        db_session,
        project=project,
        assignee=asha,
        title="Login API",
        priority=TaskPriority.HIGH,
        due_date=date(2027, 1, 20),
    )
    make_task(
        db_session,
        project=project,
        assignee=ravi,
        title="Landing page",
        description="Hero section and login form",
        priority=TaskPriority.LOW,
        status=TaskStatus.IN_PROGRESS,
    )
    make_task(
        db_session,
        project=project,
        title="Write 100% coverage note",
        priority=TaskPriority.MEDIUM,
        due_date=date(2027, 1, 5),
    )
    make_task(
        db_session,
        project=project,
        assignee=asha,
        title="Deploy script",
        priority=TaskPriority.HIGH,
        status=TaskStatus.COMPLETED,
        due_date=date(2027, 1, 4),
    )
    make_task(
        db_session,
        project=project,
        assignee=asha,
        title="Fix signup bug",
        priority=TaskPriority.MEDIUM,
        due_date=date(2027, 1, 8),
    )


@pytest.mark.usefixtures("board")
class TestTaskQuery:
    def url(self, project: Project) -> str:
        return f"/api/projects/{project.id}/tasks"

    def test_default_order_is_newest_first(self, as_admin: TestClient, project: Project) -> None:
        assert titles(as_admin.get(self.url(project))) == [
            "Fix signup bug",
            "Deploy script",
            "Write 100% coverage note",
            "Landing page",
            "Login API",
        ]

    def test_filter_by_one_status(self, as_admin: TestClient, project: Project) -> None:
        response = as_admin.get(self.url(project), params={"status": "in_progress"})

        assert titles(response) == ["Landing page"]

    def test_filter_by_several_statuses(self, as_admin: TestClient, project: Project) -> None:
        response = as_admin.get(self.url(project), params={"status": ["todo", "completed"]})

        assert response.json()["total"] == 4

    def test_filter_by_assignee(self, as_admin: TestClient, project: Project, asha: User) -> None:
        response = as_admin.get(self.url(project), params={"assignee_id": asha.id})

        assert sorted(titles(response)) == ["Deploy script", "Fix signup bug", "Login API"]

    def test_filter_unassigned(self, as_admin: TestClient, project: Project) -> None:
        response = as_admin.get(self.url(project), params={"unassigned": True})

        assert titles(response) == ["Write 100% coverage note"]

    def test_assignee_and_unassigned_together_is_422(
        self, as_admin: TestClient, project: Project, asha: User
    ) -> None:
        params = {"assignee_id": asha.id, "unassigned": True}

        assert as_admin.get(self.url(project), params=params).status_code == 422

    def test_search_matches_title_or_description_ignoring_case(
        self, as_admin: TestClient, project: Project
    ) -> None:
        response = as_admin.get(self.url(project), params={"q": "LOGIN"})

        assert sorted(titles(response)) == ["Landing page", "Login API"]

    def test_search_treats_percent_literally(self, as_admin: TestClient, project: Project) -> None:
        response = as_admin.get(self.url(project), params={"q": "100%"})

        assert titles(response) == ["Write 100% coverage note"]

    def test_search_treats_underscore_literally(
        self, as_admin: TestClient, db_session: Session, project: Project
    ) -> None:
        make_task(db_session, project=project, title="Rename user_id column")
        make_task(db_session, project=project, title="Rename userXid column")

        response = as_admin.get(self.url(project), params={"q": "user_id"})

        assert titles(response) == ["Rename user_id column"]

    def test_overdue_means_late_and_not_completed(
        self, as_admin: TestClient, project: Project
    ) -> None:
        response = as_admin.get(self.url(project), params={"overdue": True})

        assert sorted(titles(response)) == ["Fix signup bug", "Write 100% coverage note"]
        assert all(t["is_overdue"] for t in response.json()["items"])

    def test_filters_combine_with_and(
        self, as_admin: TestClient, project: Project, asha: User
    ) -> None:
        params = {"assignee_id": asha.id, "status": "todo", "q": "bug"}

        assert titles(as_admin.get(self.url(project), params=params)) == ["Fix signup bug"]

    def test_no_matches_is_an_empty_page(self, as_admin: TestClient, project: Project) -> None:
        response = as_admin.get(self.url(project), params={"q": "nothing like this"})

        assert response.json()["items"] == []
        assert response.json()["total"] == 0

    def test_priority_sorts_by_meaning_then_newest(
        self, as_admin: TestClient, project: Project
    ) -> None:
        response = as_admin.get(self.url(project), params={"sort": "priority"})

        assert titles(response) == [
            "Deploy script",
            "Login API",
            "Fix signup bug",
            "Write 100% coverage note",
            "Landing page",
        ]

    def test_priority_ascending_puts_low_first(
        self, as_admin: TestClient, project: Project
    ) -> None:
        response = as_admin.get(self.url(project), params={"sort": "priority", "order": "asc"})

        assert titles(response)[0] == "Landing page"

    def test_due_date_sorts_soonest_first_with_undated_last(
        self, as_admin: TestClient, project: Project
    ) -> None:
        response = as_admin.get(self.url(project), params={"sort": "due_date"})

        assert titles(response) == [
            "Deploy script",
            "Write 100% coverage note",
            "Fix signup bug",
            "Login API",
            "Landing page",
        ]

    def test_unknown_sort_is_422(self, as_admin: TestClient, project: Project) -> None:
        assert as_admin.get(self.url(project), params={"sort": "title"}).status_code == 422

    def test_paging_returns_a_slice_and_the_total(
        self, as_admin: TestClient, project: Project
    ) -> None:
        first = as_admin.get(self.url(project), params={"limit": 2}).json()
        second = as_admin.get(self.url(project), params={"limit": 2, "offset": 2}).json()

        assert first["total"] == second["total"] == 5
        assert len(first["items"]) == len(second["items"]) == 2
        assert {t["id"] for t in first["items"]}.isdisjoint({t["id"] for t in second["items"]})

    @pytest.mark.parametrize(
        "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2**63}]
    )
    def test_out_of_range_paging_is_422(
        self, as_admin: TestClient, project: Project, params: dict[str, int]
    ) -> None:
        assert as_admin.get(self.url(project), params=params).status_code == 422


# the cross-project list


def test_admin_lists_tasks_across_projects_and_filters_by_project(
    as_admin: TestClient, db_session: Session, admin: User, project: Project
) -> None:
    other = make_project(db_session, manager=admin, name="Mobile")
    make_task(db_session, project=project, title="Web task")
    make_task(db_session, project=other, title="Mobile task")

    everything = as_admin.get("/api/tasks")
    only_mobile = as_admin.get("/api/tasks", params={"project_id": other.id})

    assert everything.json()["total"] == 2
    assert titles(only_mobile) == ["Mobile task"]


def test_employee_cross_project_list_is_only_their_tasks(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    make_task(db_session, project=project, assignee=asha, title="Mine")
    make_task(db_session, project=project, title="Not mine")

    response = sign_in(asha).get("/api/tasks", params={"assignee_id": 999})

    assert titles(response) == []
    assert titles(sign_in(asha).get("/api/tasks")) == ["Mine"]


# one task


def test_an_employee_opens_any_task_of_their_project_and_404_elsewhere(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    mine = make_task(db_session, project=project, assignee=asha)
    colleagues = make_task(db_session, project=project)
    elsewhere = make_task(db_session, project=make_project(db_session, manager=project.manager))
    client = sign_in(asha)

    assert client.get(f"/api/tasks/{mine.id}").status_code == 200
    assert client.get(f"/api/tasks/{colleagues.id}").status_code == 200
    assert client.get(f"/api/tasks/{elsewhere.id}").status_code == 404


def test_missing_task_is_404(as_admin: TestClient) -> None:
    assert as_admin.get("/api/tasks/999999").status_code == 404
    assert as_admin.patch("/api/tasks/999999", json={"title": "X"}).status_code == 404
    assert as_admin.delete("/api/tasks/999999").status_code == 404


# updates


def test_admin_reassigns_unassigns_and_clears_the_due_date(
    as_admin: TestClient, db_session: Session, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, due_date=date(2027, 1, 20))

    assigned = as_admin.patch(f"/api/tasks/{task.id}", json={"assignee_id": asha.id})
    cleared = as_admin.patch(f"/api/tasks/{task.id}", json={"assignee_id": None, "due_date": None})

    assert assigned.json()["assignee"]["id"] == asha.id
    assert cleared.json()["assignee"] is None
    assert cleared.json()["due_date"] is None


def test_reassigning_to_an_inactive_person_is_422(
    as_admin: TestClient, db_session: Session, project: Project
) -> None:
    task = make_task(db_session, project=project)
    gone = make_user(db_session, active=False)

    assert as_admin.patch(f"/api/tasks/{task.id}", json={"assignee_id": gone.id}).status_code == 422


def test_employee_moves_their_task_and_activity_is_recorded(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha)

    response = sign_in(asha).patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"
    db_session.expire_all()
    assert db_session.get(Task, task.id).last_activity_at is not None


def test_completing_records_when_and_reopening_clears_it(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha)
    client = sign_in(asha)

    done = client.patch(f"/api/tasks/{task.id}", json={"status": "completed"}).json()
    reopened = client.patch(f"/api/tasks/{task.id}", json={"status": "todo"}).json()

    assert done["completed_at"] is not None
    assert reopened["completed_at"] is None


def test_admin_status_change_is_not_counted_as_assignee_activity(
    as_admin: TestClient, db_session: Session, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha)

    as_admin.patch(f"/api/tasks/{task.id}", json={"status": "in_progress"})

    db_session.expire_all()
    assert db_session.get(Task, task.id).last_activity_at is None


@pytest.mark.parametrize("field", ["title", "status", "priority", "estimate_hours"])
def test_null_for_a_required_field_is_422_and_changes_nothing(
    as_admin: TestClient, db_session: Session, project: Project, field: str
) -> None:
    task = make_task(db_session, project=project, title="Keep me")

    response = as_admin.patch(f"/api/tasks/{task.id}", json={field: None})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == f"body.{field}"
    assert as_admin.get(f"/api/tasks/{task.id}").json()["title"] == "Keep me"


@pytest.mark.parametrize(
    ("field", "value"),
    [("title", " "), ("priority", "urgent"), ("status", "blocked"), ("estimate_hours", 0)],
)
def test_invalid_task_changes_are_422(
    as_admin: TestClient, db_session: Session, project: Project, field: str, value: object
) -> None:
    task = make_task(db_session, project=project)

    assert as_admin.patch(f"/api/tasks/{task.id}", json={field: value}).status_code == 422


@pytest.mark.parametrize(
    "leaves", [{"is_active": False}, {"role": "admin"}], ids=["left", "promoted"]
)
def test_reopening_work_of_someone_who_left_returns_it_to_the_pool(
    as_admin: TestClient, db_session: Session, project: Project, asha: User, leaves: dict
) -> None:
    """Only active employees hold open tasks, including tasks that are reopened later."""
    task = make_task(db_session, project=project, assignee=asha, status=TaskStatus.COMPLETED)
    assert as_admin.patch(f"/api/users/{asha.id}", json=leaves).status_code == 200

    reopened = as_admin.patch(f"/api/tasks/{task.id}", json={"status": "todo"})

    assert reopened.status_code == 200
    assert reopened.json()["assignee"] is None
    assert as_admin.get(f"/api/users/{asha.id}").json()["open_tasks"] == 0


def test_a_finished_task_can_be_edited_after_its_assignee_left(
    as_admin: TestClient, db_session: Session, project: Project, asha: User
) -> None:
    """The task form re-sends the unchanged assignee; that must not block fixing a typo."""
    task = make_task(db_session, project=project, assignee=asha, status=TaskStatus.COMPLETED)
    as_admin.patch(f"/api/users/{asha.id}", json={"is_active": False})

    body = {"title": "Build the login page (v2)", "assignee_id": asha.id}
    saved = as_admin.patch(f"/api/tasks/{task.id}", json=body)

    assert saved.status_code == 200
    assert saved.json()["assignee"]["id"] == asha.id  # history kept: she did the work


def test_employee_may_only_change_the_status(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    task = make_task(db_session, project=project, assignee=asha)

    response = sign_in(asha).patch(f"/api/tasks/{task.id}", json={"title": "Renamed"})

    assert response.status_code == 403


def test_employee_cannot_touch_someone_elses_task(
    db_session: Session, sign_in: SignIn, project: Project, asha: User
) -> None:
    theirs = make_task(db_session, project=project, assignee=make_user(db_session))

    response = sign_in(asha).patch(f"/api/tasks/{theirs.id}", json={"status": "completed"})

    assert response.status_code == 404


def test_admin_deletes_a_task(as_admin: TestClient, db_session: Session, project: Project) -> None:
    task_id = make_task(db_session, project=project).id

    assert as_admin.delete(f"/api/tasks/{task_id}").status_code == 204
    assert as_admin.get(f"/api/tasks/{task_id}").status_code == 404
