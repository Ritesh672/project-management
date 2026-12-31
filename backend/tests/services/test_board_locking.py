"""Two people using one board at once: no lost cards, no shared places, no deadlock.

A change that places a card locks the project row first, so a board changes one move at a time,
even into an empty column, which has no row of its own to lock. These tests use real sessions with
committed rows, removed afterwards.
"""

import threading
from collections.abc import Callable, Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, DomainError, PermissionDeniedError
from app.models import Notification, Project, Task, User
from app.models.enums import NotificationKind, TaskStatus
from app.repositories.notifications import NotificationRepository
from app.repositories.projects import ProjectRepository
from app.repositories.tasks import TaskRepository
from app.repositories.users import UserRepository
from app.schemas.tasks import TaskCreate, TaskMove, TaskUpdate
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock
from tests.services.test_locking import (
    impatient,
    production_session,
    wait_until_a_session_waits_for_a_lock,
)

TODO, DOING, REVIEW = TaskStatus.TODO, TaskStatus.IN_PROGRESS, TaskStatus.REVIEW
ROUNDS = 15  # enough for two opposite moves to cross many times

Change = Callable[[TaskService, User], object]


@pytest.fixture()
def board(engine: Engine) -> Iterator[dict[str, int]]:
    """Todo: A, B, C. In progress: D, E, F. All the employee's."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"board-admin-{tag}@example.com")
        employee = make_user(session, email=f"board-employee-{tag}@example.com")
        project = make_project(session, manager=admin, name=f"Board {tag}")
        ids = {"admin": admin.id, "employee": employee.id, "project": project.id}
        for title in "ABCDEF":
            status = TODO if title in "ABC" else DOING
            task = make_task(
                session, project=project, assignee=employee, title=title, status=status
            )
            ids[title] = task.id
        session.commit()
    yield ids
    people = [ids["admin"], ids["employee"]]
    with engine.begin() as connection:
        connection.execute(delete(Notification).where(Notification.recipient_id.in_(people)))
        connection.execute(delete(Task).where(Task.project_id == ids["project"]))
        connection.execute(delete(Project).where(Project.id == ids["project"]))
        connection.execute(delete(User).where(User.id.in_(people)))


def columns(engine: Engine, board: dict[str, int]) -> dict[TaskStatus, str]:
    """Each column's titles from the top; fails if two cards of a column share a place."""
    with Session(engine) as session:
        query = select(Task.title, Task.status, Task.position)
        rows = session.execute(
            query.where(Task.project_id == board["project"]).order_by(Task.position, Task.id)
        ).all()
    places = [(row.status, row.position) for row in rows]
    assert len(set(places)) == len(places), places
    return {s: "".join(r.title for r in rows if r.status == s) for s in TaskStatus}


def at_once(engine: Engine, clock: FrozenClock, admin_id: int, *changes: Change) -> list[str]:
    """Run each change in its own thread and session, started at the same moment, as the admin;
    what came of each."""
    barrier = threading.Barrier(len(changes))
    outcomes: dict[int, str] = {}

    def run(n: int, change: Change) -> None:
        with production_session(engine) as session:
            admin = session.get_one(User, admin_id)
            service = TaskService(session, clock, get_settings())
            barrier.wait()
            try:
                change(service, admin)
                outcomes[n] = "ok"
            except DomainError as exc:
                outcomes[n] = exc.code
            except OperationalError as exc:  # DeadlockDetected arrives as OperationalError
                outcomes[n] = f"error: {type(exc.orig).__name__}"

    threads = [threading.Thread(target=run, args=(n, c)) for n, c in enumerate(changes)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    return [outcomes.get(n, "never finished") for n in range(len(changes))]


def to(card: int, status: TaskStatus, after: int | None = None) -> Change:
    data = TaskMove(status=status, after_id=after)
    return lambda service, admin: service.move(admin, card, data)


# two moves at once


def test_two_cards_moved_into_one_empty_column_each_get_a_place(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    outcomes = at_once(
        engine, clock, board["admin"], to(board["A"], REVIEW), to(board["D"], REVIEW)
    )

    assert outcomes == ["ok", "ok"]
    after = columns(engine, board)
    assert after[REVIEW] in ("AD", "DA")  # whoever came second is on top
    assert (after[TODO], after[DOING]) == ("BC", "EF")


def test_two_cards_moved_to_one_place_are_both_kept(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    outcomes = at_once(
        engine,
        clock,
        board["admin"],
        to(board["A"], DOING, after=board["D"]),
        to(board["B"], DOING, after=board["D"]),
    )

    assert outcomes == ["ok", "ok"]
    assert columns(engine, board)[DOING] in ("DABEF", "DBAEF")


def test_cards_crossing_between_two_columns_never_deadlock(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """One goes Todo to In progress while another comes back, over and over: each move touches
    both columns, in opposite directions."""
    for n in range(ROUNDS):
        there, back = (DOING, TODO) if n % 2 == 0 else (TODO, DOING)
        outcomes = at_once(
            engine, clock, board["admin"], to(board["A"], there), to(board["D"], back)
        )
        assert outcomes == ["ok", "ok"], f"round {n}"
        after = columns(engine, board)
        assert sorted(after[TODO] + after[DOING]) == list("ABCDEF")


def test_one_card_moved_two_ways_at_once_ends_in_one_place(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """The second move starts from where the first left the card: completing it and reopening it
    at once never leaves a completion time that doesn't fit its status."""
    for _ in range(ROUNDS):
        outcomes = at_once(
            engine,
            clock,
            board["admin"],
            to(board["A"], TaskStatus.COMPLETED),
            to(board["A"], DOING),
        )
        assert outcomes == ["ok", "ok"]
        assert "".join(columns(engine, board).values()).count("A") == 1


def test_new_tasks_edits_and_moves_into_one_column_at_once_get_different_places(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    new = TaskCreate(title="N", status=DOING)
    edit = TaskUpdate(status=DOING)

    outcomes = at_once(
        engine,
        clock,
        board["admin"],
        lambda service, admin: service.create(board["project"], new),
        lambda service, admin: service.update(admin, board["A"], edit),
        to(board["B"], DOING, after=board["F"]),
    )

    assert outcomes == ["ok", "ok", "ok"]
    after = columns(engine, board)[DOING]
    assert after.startswith("DEF") and sorted(after) == list("ABDEFN")


def test_a_move_after_a_card_that_just_left_is_a_conflict(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """D leaves In progress while A is waiting to go after it: A is told, and stays put."""
    outcome: list[str] = []

    def follow() -> None:
        with production_session(engine) as session:
            try:
                to(board["A"], DOING, after=board["D"])(
                    TaskService(session, clock, get_settings()),
                    session.get_one(User, board["admin"]),
                )
            except ConflictError as exc:
                outcome.append(exc.code)

    with production_session(engine) as leaving:
        service = TaskService(leaving, clock, get_settings())
        ProjectRepository(leaving).get_for_update(board["project"])  # D's move is under way
        waiting = threading.Thread(target=follow)
        waiting.start()
        wait_until_a_session_waits_for_a_lock(engine)
        to(board["D"], REVIEW)(service, leaving.get_one(User, board["admin"]))
    waiting.join(timeout=10)

    assert outcome == ["conflict"]
    after = columns(engine, board)
    assert (after[TODO], after[DOING], after[REVIEW]) == ("ABC", "EF", "D")


# a move and the rest of the app


def test_a_move_that_waited_checks_again_whose_card_it_is(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """The card is reassigned while its old assignee's move waits: the move is refused."""
    outcome: list[str] = []

    def mine() -> None:
        with production_session(engine) as session:
            try:
                to(board["A"], REVIEW)(
                    TaskService(session, clock, get_settings()),
                    session.get_one(User, board["employee"]),
                )
            except PermissionDeniedError as exc:
                outcome.append(exc.code)

    with production_session(engine) as admins:
        ProjectRepository(admins).get_for_update(board["project"])
        waiting = threading.Thread(target=mine)
        waiting.start()
        wait_until_a_session_waits_for_a_lock(engine)
        admins.execute(update(Task).where(Task.id == board["A"]).values(assignee_id=None))
        admins.commit()
    waiting.join(timeout=10)

    assert outcome == ["forbidden"]
    assert columns(engine, board)[TODO] == "ABC"


def test_a_move_waits_for_a_pause_and_a_pause_for_a_move(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    move = to(board["A"], REVIEW)
    with production_session(engine) as first, production_session(engine) as second:
        ProjectRepository(first).get_for_update(board["project"])  # what each of them takes
        admin = impatient(second).get_one(User, board["admin"])
        with pytest.raises(OperationalError, match="lock"):
            move(TaskService(second, clock, get_settings()), admin)
        second.rollback()

        admin = impatient(second).get_one(User, board["admin"])
        with pytest.raises(OperationalError, match="lock"):
            ProjectService(second, clock).pause(admin, board["project"])


def scramble(engine: Engine, board: dict[str, int]) -> None:
    """Rewrite the first cards last, so the table's own order is no longer the id order."""
    with engine.begin() as connection:
        for title in "FEDCBA":
            connection.execute(
                update(Task).where(Task.id == board[title]).values(description="Rewritten")
            )


@pytest.mark.parametrize("who", ["renumbering", "unassigning"])
def test_cards_are_locked_in_id_order_by_a_move_and_by_a_deactivation(
    engine: Engine, board: dict[str, int], who: str
) -> None:
    """Both write several cards at once, and a deactivation doesn't lock the project. While either
    waits for the first card it holds none of the later ones, so they can't deadlock."""
    scramble(engine, board)

    def write() -> None:
        with production_session(engine) as session:
            if who == "renumbering":
                TaskRepository(session).renumber([board[t] for t in "CBA"])
            else:
                UserRepository(session).unassign_open_tasks(board["employee"])
            session.commit()

    with production_session(engine) as holding:
        holding.execute(select(Task.id).where(Task.id == board["A"]).with_for_update())
        writer = threading.Thread(target=write)
        writer.start()
        wait_until_a_session_waits_for_a_lock(engine)
        with production_session(engine) as probe:
            later = [board[title] for title in "BCDEF"]
            query = select(Task.id).where(Task.id.in_(later)).with_for_update(nowait=True)
            assert len(probe.scalars(query).all()) == len(later)
            probe.rollback()
        holding.rollback()
    writer.join(timeout=10)
    assert not writer.is_alive()


def test_moves_and_a_deactivation_at_once_never_deadlock(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """A move holds its card's person before any card, as the deactivation does."""
    for n in range(ROUNDS):
        scramble(engine, board)

        def deactivate(service: TaskService, admin: User) -> None:
            users = UserRepository(service.session)
            users.get_for_update(board["employee"])
            users.unassign_open_tasks(board["employee"])
            service.session.commit()

        there = DOING if n % 2 == 0 else TODO
        assert at_once(engine, clock, board["admin"], to(board["A"], there, None), deactivate) == [
            "ok",
            "ok",
        ], f"round {n}"
        with engine.begin() as connection:
            connection.execute(
                update(Task)
                .where(Task.project_id == board["project"])
                .values(assignee_id=board["employee"])
            )


def test_a_move_doesnt_wait_for_an_email_queued_about_its_cards(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """The 9:00 job queues rows that reference many cards, in its own order, in one transaction.
    A move that waited for those cards while holding others could deadlock with it."""
    with production_session(engine) as job, production_session(engine) as moving:
        for title in "FDE":
            NotificationRepository(job).queue(
                NotificationKind.REMINDER,
                board["employee"],
                f"reminder:board-test:{board[title]}",
                clock.now(),
                board[title],
            )

        impatient(moving)
        to(board["A"], DOING)(
            TaskService(moving, clock, get_settings()), moving.get_one(User, board["admin"])
        )
        job.rollback()

    assert columns(engine, board)[DOING] == "ADEF"
