"""The board: a card's column and place are saved by the move API, and every card has a place.

Today is Monday 11 January 2027 (the frozen clock). `columns` reads the board as the app does, with
`sort=position`.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Project, Task, User, UserNotification
from app.models.enums import (
    PlanStatus,
    ProjectStatus,
    TaskPriority,
    TaskStatus,
    UserNotificationKind,
)
from tests.factories import make_admin, make_plan, make_project, make_task, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
TODO, DOING = TaskStatus.TODO, TaskStatus.IN_PROGRESS
REVIEW, DONE = TaskStatus.REVIEW, TaskStatus.COMPLETED


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha", email="asha@example.com")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi", email="ravi@example.com")


@pytest.fixture()
def project(db_session: Session, admin: User) -> Project:
    return make_project(db_session, manager=admin, name="Website")


@pytest.fixture()
def cards(db_session: Session, project: Project, asha: User, ravi: User) -> dict[str, Task]:
    """Todo: A, B, C. In progress: D, E. A, C and D are Asha's, B and E Ravi's."""
    board = {"A": (TODO, asha), "B": (TODO, ravi), "C": (TODO, asha)}
    board |= {"D": (DOING, asha), "E": (DOING, ravi)}
    return {
        title: make_task(db_session, project=project, title=title, status=status, assignee=who)
        for title, (status, who) in board.items()
    }


@pytest.fixture()
def as_admin(sign_in: SignIn, admin: User) -> TestClient:
    return sign_in(admin)


def move(client: TestClient, task: Task, status: str, after: Task | None):  # noqa: ANN201
    body = {"status": status, "after_id": after.id if after else None}
    return client.patch(f"/api/tasks/{task.id}/move", json=body)


def columns(db_session: Session, project: Project) -> dict[str, str]:
    """The board read from the database: each column's titles, top to bottom."""
    db_session.expire_all()
    tasks = db_session.query(Task).filter_by(project_id=project.id)
    placed = tasks.order_by(Task.position, Task.id).all()
    for status in TaskStatus:
        places = [t.position for t in placed if t.status == status]
        assert len(set(places)) == len(places), f"two {status} cards share a place"
    return {s.value: "".join(t.title for t in placed if t.status == s) for s in TaskStatus}


BEFORE = {"todo": "ABC", "in_progress": "DE", "review": "", "completed": ""}


# moving within a column and across


@pytest.mark.parametrize(
    ("card", "after", "expected"),
    [
        ("C", None, "CAB"),  # to the top
        ("A", "C", "BCA"),  # to the bottom
        ("A", "B", "BAC"),  # down one
        ("C", "A", "ACB"),  # up one
    ],
)
def test_a_card_moves_within_its_column(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    cards: dict[str, Task],
    card: str,
    after: str | None,
    expected: str,
) -> None:
    response = move(as_admin, cards[card], "todo", cards[after] if after else None)

    assert response.status_code == 200, response.text
    assert columns(db_session, project) == BEFORE | {"todo": expected}
    db_session.refresh(cards[card])
    assert response.json()["position"] == cards[card].position


@pytest.mark.parametrize(
    ("after", "expected"), [(None, "BDE"), ("D", "DBE"), ("E", "DEB")], ids=["top", "mid", "end"]
)
def test_a_card_moves_to_a_place_in_another_column(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    cards: dict[str, Task],
    after: str | None,
    expected: str,
) -> None:
    response = move(as_admin, cards["B"], "in_progress", cards[after] if after else None)

    assert (response.status_code, response.json()["status"]) == (200, "in_progress")
    after_move = columns(db_session, project)
    assert after_move == BEFORE | {"todo": "AC", "in_progress": expected}


def test_a_card_moves_into_an_empty_column(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    response = move(as_admin, cards["D"], "review", None)

    assert (response.json()["status"], response.json()["position"]) == ("review", 1)
    assert columns(db_session, project)["review"] == "D"


def test_the_list_gives_the_board_back_after_a_reload(
    as_admin: TestClient, project: Project, cards: dict[str, Task]
) -> None:
    move(as_admin, cards["C"], "in_progress", cards["D"])

    listed = as_admin.get(f"/api/projects/{project.id}/tasks", params={"sort": "position"}).json()

    assert [(t["status"], t["title"]) for t in listed["items"]] == [
        ("todo", "A"),
        ("todo", "B"),
        ("in_progress", "D"),
        ("in_progress", "C"),
        ("in_progress", "E"),
    ]


@pytest.mark.parametrize(("card", "after"), [("A", None), ("B", "A"), ("C", "B")])
def test_moving_to_the_same_place_changes_nothing(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    cards: dict[str, Task],
    card: str,
    after: str | None,
) -> None:
    updated = {title: task.updated_at for title, task in cards.items()}

    response = move(as_admin, cards[card], "todo", cards[after] if after else None)

    assert (response.status_code, response.json()["title"]) == (200, card)
    assert columns(db_session, project) == BEFORE
    assert {title: task.updated_at for title, task in cards.items()} == updated


def test_a_move_leaves_other_projects_alone(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    project: Project,
    cards: dict[str, Task],
) -> None:
    other = make_project(db_session, manager=admin, name="Mobile")
    for title in "XY":
        make_task(db_session, project=other, title=title)

    move(as_admin, cards["C"], "todo", None)

    assert columns(db_session, other)["todo"] == "XY"


def test_neighbours_that_only_shift_dont_look_edited(
    as_admin: TestClient, db_session: Session, cards: dict[str, Task]
) -> None:
    earlier = datetime(2020, 1, 1, tzinfo=UTC)  # updated_at is the database's own clock
    for task in cards.values():
        task.updated_at = earlier
    db_session.flush()

    move(as_admin, cards["B"], "in_progress", None)

    db_session.expire_all()
    assert (cards["D"].updated_at, cards["E"].updated_at) == (earlier, earlier)
    assert cards["D"].position == 2  # it did shift
    assert cards["B"].updated_at > earlier  # the one that changed status


# a change of column is a change of status, with the same rules as an edit


def test_moving_to_completed_records_when_and_clears_the_flag_and_back_reopens(
    as_admin: TestClient, db_session: Session, clock: FrozenClock, cards: dict[str, Task]
) -> None:
    cards["D"].blocked_reason = "Waiting for legal"
    db_session.flush()

    done = move(as_admin, cards["D"], "completed", None).json()
    reopened = move(as_admin, cards["D"], "review", None).json()

    assert datetime.fromisoformat(done["completed_at"]) == clock.now()
    assert done["blocked_reason"] is None
    assert (reopened["status"], reopened["completed_at"]) == ("review", None)


def test_reordering_completed_cards_keeps_when_they_were_done(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    first = make_task(db_session, project=project, title="F", status=DONE)
    second = make_task(db_session, project=project, title="G", status=DONE)
    finished = second.completed_at

    moved = move(as_admin, second, "completed", None).json()

    assert datetime.fromisoformat(moved["completed_at"]) == finished
    assert moved["position"] == 1
    assert first.id != second.id and columns(db_session, project)["completed"] == "GF"


def test_only_a_change_of_column_by_the_assignee_counts_as_activity(
    sign_in: SignIn, db_session: Session, asha: User, clock: FrozenClock, cards: dict[str, Task]
) -> None:
    """Tidying a column isn't progress on the task: a late one would never escalate."""
    client = sign_in(asha)

    move(client, cards["A"], "todo", cards["C"])
    db_session.refresh(cards["A"])
    assert cards["A"].last_activity_at is None

    move(client, cards["A"], "review", None)
    db_session.refresh(cards["A"])
    assert cards["A"].last_activity_at == clock.now()


def test_reopening_by_a_move_returns_a_leavers_task_to_the_pool(
    as_admin: TestClient, db_session: Session, project: Project, asha: User
) -> None:
    done = make_task(db_session, project=project, assignee=asha, status=DONE)
    as_admin.patch(f"/api/users/{asha.id}", json={"is_active": False})

    assert move(as_admin, done, "todo", None).json()["assignee"] is None


# who may move what: checked before anything is written


def test_an_employee_moves_their_own_card_past_a_colleagues(
    sign_in: SignIn, db_session: Session, project: Project, asha: User, cards: dict[str, Task]
) -> None:
    response = move(sign_in(asha), cards["A"], "in_progress", cards["E"])

    assert response.status_code == 200
    assert columns(db_session, project) == BEFORE | {"todo": "BC", "in_progress": "DEA"}


def test_a_colleagues_card_in_a_shared_project_is_403_with_nothing_written(
    sign_in: SignIn, db_session: Session, project: Project, asha: User, cards: dict[str, Task]
) -> None:
    edited = cards["B"].updated_at

    response = move(sign_in(asha), cards["B"], "completed", None)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert columns(db_session, project) == BEFORE
    db_session.refresh(cards["B"])
    assert (cards["B"].updated_at, cards["B"].completed_at) == (edited, None)
    assert bells(db_session) == []


def test_an_unassigned_card_in_a_shared_project_is_403_for_an_employee(
    sign_in: SignIn, db_session: Session, project: Project, asha: User, cards: dict[str, Task]
) -> None:
    nobodys = make_task(db_session, project=project, title="N")

    assert move(sign_in(asha), nobodys, "todo", None).status_code == 403


def test_a_card_of_a_project_they_cant_see_is_404(
    sign_in: SignIn, db_session: Session, admin: User, project: Project, cards: dict[str, Task]
) -> None:
    outsider = make_user(db_session, name="Neha", email="neha@example.com")

    response = move(sign_in(outsider), cards["A"], "completed", None)

    assert response.status_code == 404
    assert columns(db_session, project) == BEFORE


def test_a_missing_card_is_404(as_admin: TestClient) -> None:
    body = {"status": "todo", "after_id": None}

    assert as_admin.patch("/api/tasks/999999/move", json=body).status_code == 404


def test_moving_needs_a_sign_in(client: TestClient, cards: dict[str, Task]) -> None:
    assert move(client, cards["A"], "todo", None).status_code == 401


@pytest.mark.parametrize("status", [ProjectStatus.PAUSED, ProjectStatus.COMPLETED])
def test_a_project_on_hold_refuses_employees_and_lets_admins_move(
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    asha: User,
    project: Project,
    cards: dict[str, Task],
    status: ProjectStatus,
) -> None:
    project.status = status
    project.paused_at = datetime(2027, 1, 8, tzinfo=UTC) if status == "paused" else None
    db_session.flush()

    # even with a bad place: whether they may move at all is checked first
    refused = sign_in(asha).patch(
        f"/api/tasks/{cards['A'].id}/move", json={"status": "review", "after_id": cards["A"].id}
    )
    assert refused.status_code == 409
    assert status.value in refused.json()["error"]["message"]
    assert columns(db_session, project) == BEFORE

    assert move(sign_in(admin), cards["A"], "review", None).status_code == 200


def test_an_archived_project_refuses_everyone(
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    asha: User,
    project: Project,
    cards: dict[str, Task],
) -> None:
    project.archived_at, project.archived_by_id = datetime(2027, 1, 8, tzinfo=UTC), admin.id
    db_session.flush()

    assert move(sign_in(asha), cards["A"], "review", None).status_code == 404
    assert move(sign_in(asha), cards["B"], "review", None).status_code == 404
    assert move(sign_in(admin), cards["A"], "review", None).status_code == 409
    assert columns(db_session, project) == BEFORE


# who hears of it: the manager and the assignee, as for an edit's change of status


def bells(db_session: Session) -> list[tuple[str, UserNotificationKind, str]]:
    """(who, what, the sentence), by name."""
    query = select(User.name, UserNotification.kind, UserNotification.text)
    rows = db_session.execute(query.join(User, User.id == UserNotification.recipient_id))
    return sorted((name, kind, text) for name, kind, text in rows)


@pytest.mark.parametrize(
    ("mover", "told"),
    [("Asha", ["Meera"]), ("Meera", ["Asha"]), ("Dev", ["Asha", "Meera"])],
    ids=["the assignee", "the manager", "another admin"],
)
def test_a_move_across_columns_tells_the_manager_and_the_assignee_but_never_the_mover(
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    asha: User,
    cards: dict[str, Task],
    mover: str,
    told: list[str],
) -> None:
    admin.name = "Meera"
    people = {"Meera": admin, "Asha": asha, "Dev": make_admin(db_session, name="Dev")}

    assert move(sign_in(people[mover]), cards["A"], "review", None).status_code == 200

    sentence = f'{mover} moved "A" in Website to Review'
    assert bells(db_session) == [
        (name, UserNotificationKind.STATUS_CHANGED, sentence) for name in told
    ]


@pytest.mark.parametrize(
    ("status", "words"),
    [(TODO, "Todo"), (DOING, "In progress"), (REVIEW, "Review"), (DONE, "Completed")],
)
def test_the_bell_names_every_column_as_the_board_does(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    asha: User,
    status: TaskStatus,
    words: str,
) -> None:
    before = DOING if status == TODO else TODO
    card = make_task(db_session, project=project, title="N", status=before, assignee=asha)

    assert move(as_admin, card, status, None).status_code == 200

    [(_, _, sentence)] = bells(db_session)
    assert sentence.endswith(f'moved "N" in Website to {words}')


def test_reordering_a_column_tells_nobody(
    sign_in: SignIn, db_session: Session, admin: User, asha: User, cards: dict[str, Task]
) -> None:
    assert move(sign_in(asha), cards["C"], "todo", None).status_code == 200
    assert move(sign_in(admin), cards["A"], "todo", cards["B"]).status_code == 200
    assert move(sign_in(admin), cards["A"], "todo", cards["B"]).status_code == 200  # there already

    assert bells(db_session) == []


def test_a_refused_move_tells_nobody(
    sign_in: SignIn,
    db_session: Session,
    admin: User,
    asha: User,
    project: Project,
    cards: dict[str, Task],
) -> None:
    left = move(sign_in(admin), cards["A"], "in_progress", cards["B"])  # B isn't in that column
    project.status, project.paused_at = ProjectStatus.PAUSED, datetime(2027, 1, 8, tzinfo=UTC)
    db_session.flush()
    paused = move(sign_in(asha), cards["A"], "review", None)

    assert (left.status_code, paused.status_code) == (409, 409)
    assert bells(db_session) == []


# bad places


def test_following_a_card_that_isnt_in_the_column_is_409_and_moves_nothing(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    project: Project,
    cards: dict[str, Task],
) -> None:
    """In another column, in another project or gone: the board the person saw is out of date, and
    the answer is the same for each, so it says nothing about other projects."""
    elsewhere = make_task(db_session, project=make_project(db_session, manager=admin))
    messages = set()
    for after_id in (cards["B"].id, elsewhere.id, 999_999):
        response = as_admin.patch(
            f"/api/tasks/{cards['A'].id}/move",
            json={"status": "in_progress", "after_id": after_id},
        )
        assert response.status_code == 409, response.text
        [detail] = response.json()["error"]["details"]
        assert detail["field"] == "after_id"
        messages.add(detail["message"])
        assert columns(db_session, project) == BEFORE
    assert len(messages) == 1


def test_a_card_cant_follow_itself(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    response = move(as_admin, cards["A"], "todo", cards["A"])

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "after_id"
    assert columns(db_session, project) == BEFORE


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"status": "blocked", "after_id": None}, "status"),
        ({"status": None, "after_id": None}, "status"),
        ({"after_id": None}, "status"),
        ({"status": "todo"}, "after_id"),  # the top is asked for, never assumed
        ({"status": "todo", "after_id": 0}, "after_id"),
        ({"status": "todo", "after_id": 2**31}, "after_id"),
        ({"status": "todo", "after_id": "last"}, "after_id"),
    ],
)
def test_a_malformed_move_is_422(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    cards: dict[str, Task],
    body: dict,
    field: str,
) -> None:
    response = as_admin.patch(f"/api/tasks/{cards['A'].id}/move", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == f"body.{field}"
    assert columns(db_session, project) == BEFORE


# where cards land when nobody places them: the end of their column


def test_a_new_task_goes_to_the_end_of_its_column(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    move(as_admin, cards["A"], "todo", cards["C"])  # so the order isn't the id order
    for title, status in (("N", "todo"), ("M", "in_progress"), ("R", "review")):
        body = {"title": title, "status": status}
        assert as_admin.post(f"/api/projects/{project.id}/tasks", json=body).status_code == 201

    assert columns(db_session, project) == {
        "todo": "BCAN",
        "in_progress": "DEM",
        "review": "R",
        "completed": "",
    }


def test_an_edit_that_changes_status_puts_the_card_at_the_end_of_its_new_column(
    sign_in: SignIn, db_session: Session, project: Project, asha: User, cards: dict[str, Task]
) -> None:
    response = sign_in(asha).patch(f"/api/tasks/{cards['A'].id}", json={"status": "in_progress"})

    assert response.json()["position"] == 3
    assert columns(db_session, project) == BEFORE | {"todo": "BC", "in_progress": "DEA"}


def test_an_edit_that_keeps_the_status_keeps_the_place(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    """The API allows a status that is already the task's: nothing moves."""
    body = {"title": "B", "status": "todo", "priority": "high"}

    assert as_admin.patch(f"/api/tasks/{cards['B'].id}", json=body).status_code == 200
    assert columns(db_session, project) == BEFORE


def test_deleting_a_card_keeps_the_others_in_order_and_new_ones_last(
    as_admin: TestClient, db_session: Session, project: Project, cards: dict[str, Task]
) -> None:
    as_admin.delete(f"/api/tasks/{cards['B'].id}")
    as_admin.post(f"/api/projects/{project.id}/tasks", json={"title": "N"})

    assert columns(db_session, project)["todo"] == "ACN"
    move(as_admin, cards["C"], "todo", None)
    assert columns(db_session, project)["todo"] == "CAN"


def test_a_plans_tasks_go_to_the_end_of_todo_in_the_plans_order(
    as_admin: TestClient,
    db_session: Session,
    admin: User,
    project: Project,
    cards: dict[str, Task],
) -> None:
    plan = make_plan(db_session, project=project, requested_by=admin, status=PlanStatus.READY)
    task = {
        "step": 0, "description": "", "job_role": "QA", "estimate_hours": 4, "priority": "medium",
        "include": True, "flags": [], "assignee_id": None, "assignee_source": None,
        "due_date": None, "due_source": None, "reason": "", "after": [],
    }  # fmt: skip
    drafted = [
        task | {"title": "P"},
        task | {"title": "Q", "include": False},
        task | {"title": "R"},
    ]
    plan.result = {
        "version": 1,
        "steps": [{"name": "Build", "flags": []}],
        "tasks": drafted,
        "notes": [],
        "first_day": "2027-01-11",
        "ends_on": None,
        "overrun_working_days": 0,
    }
    db_session.flush()
    fields = ("title", "description", "job_role", "estimate_hours", "priority", "include")
    edits = [
        {name: t[name] for name in fields} | {"assignee_id": None, "due_date": None}
        for t in drafted
    ]

    response = as_admin.post(f"/api/plans/{plan.id}/apply", json={"tasks": edits})

    assert response.status_code == 201, response.text
    assert columns(db_session, project)["todo"] == "ABCPR"


# reading the board: a stable order, and the same filters as the table


def listed(client: TestClient, project: Project, **params: object) -> str:
    response = client.get(f"/api/projects/{project.id}/tasks", params={"sort": "position"} | params)
    assert response.status_code == 200, response.text
    return "".join(t["title"] for t in response.json()["items"])


def test_board_order_runs_column_by_column_and_ignores_when_tasks_were_made(
    as_admin: TestClient, db_session: Session, project: Project
) -> None:
    newest = datetime(2027, 1, 10, tzinfo=UTC)
    for n, (title, status) in enumerate(
        [("V", DONE), ("W", REVIEW), ("X", DOING), ("Y", TODO), ("Z", TODO)]
    ):
        made = newest - timedelta(days=n)
        make_task(db_session, project=project, title=title, status=status, created_at=made)

    assert listed(as_admin, project) == "YZXWV"
    assert listed(as_admin, project, status="todo") == "YZ"


def test_paging_a_column_neither_repeats_nor_skips_a_card(
    as_admin: TestClient, project: Project, cards: dict[str, Task]
) -> None:
    pages = [listed(as_admin, project, limit=2, offset=n) for n in (0, 2, 4)]

    assert "".join(pages) == "ABCDE"


def test_the_board_order_has_no_direction(as_admin: TestClient, project: Project) -> None:
    response = as_admin.get(
        f"/api/projects/{project.id}/tasks", params={"sort": "position", "order": "desc"}
    )

    assert response.status_code == 422
    assert "sort=position" in response.json()["error"]["details"][0]["message"]


def test_filters_by_assignee_and_priority_keep_the_board_order(
    as_admin: TestClient,
    db_session: Session,
    project: Project,
    asha: User,
    cards: dict[str, Task],
) -> None:
    cards["B"].priority = cards["C"].priority = TaskPriority.HIGH
    cards["D"].priority = TaskPriority.LOW
    db_session.flush()
    move(as_admin, cards["C"], "todo", None)

    assert listed(as_admin, project, assignee_id=asha.id) == "CAD"
    assert listed(as_admin, project, priority="high") == "CB"
    assert listed(as_admin, project, priority=["high", "low"]) == "CBD"
    assert listed(as_admin, project, priority="high", assignee_id=asha.id) == "C"
    assert listed(as_admin, project, priority="high", status="in_progress") == ""


def test_an_unknown_priority_is_422(as_admin: TestClient, project: Project) -> None:
    for url in ("/api/tasks", f"/api/projects/{project.id}/tasks"):
        assert as_admin.get(url, params={"priority": "urgent"}).status_code == 422


def test_an_employees_board_holds_only_their_cards_in_order(
    sign_in: SignIn, project: Project, asha: User, cards: dict[str, Task]
) -> None:
    client = sign_in(asha)
    move(client, cards["C"], "todo", None)

    assert listed(client, project) == "CAD"


def test_the_board_of_an_empty_project_is_empty(as_admin: TestClient, project: Project) -> None:
    assert listed(as_admin, project) == ""


def test_a_moved_card_keeps_its_due_date_and_can_be_late(
    as_admin: TestClient, db_session: Session, cards: dict[str, Task]
) -> None:
    cards["A"].due_date = date(2027, 1, 8)
    db_session.flush()

    moved = move(as_admin, cards["A"], "review", None).json()

    assert (moved["due_date"], moved["is_overdue"]) == ("2027-01-08", True)
