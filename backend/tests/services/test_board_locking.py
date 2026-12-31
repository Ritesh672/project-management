"""Two people using one board at once: no lost cards, no shared places, no deadlock.

A change that places a card locks the project row first, so a board changes one move at a time,
even into an empty column, which has no row of its own to lock. These tests use real sessions with
committed rows, removed afterwards.
"""

import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, DomainError
from app.core.storage import FileStorage
from app.models import Notification, Project, Task, User, UserNotification
from app.models.enums import NotificationKind, ProjectStatus, TaskPriority, TaskStatus
from app.repositories.notifications import NotificationRepository
from app.repositories.projects import ProjectRepository
from app.schemas.tasks import TaskCreate, TaskMove, TaskUpdate
from app.schemas.users import UserUpdate
from app.services.attachments import AttachmentService
from app.services.notifications import NotificationService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from app.services.users import UserService
from tests.factories import PAUSED_AT, make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock
from tests.files import PNG
from tests.services.test_locking import (
    MAIL,
    impatient,
    production_session,
    wait_until_a_session_waits_for_a_lock,
)

TODO, DOING = TaskStatus.TODO, TaskStatus.IN_PROGRESS
REVIEW, DONE = TaskStatus.REVIEW, TaskStatus.COMPLETED
NO_FILES = FileStorage(Path("never made"))  # for deletes: these boards have no files
ROUNDS = 15  # enough for two opposite moves to cross many times

Change = Callable[[TaskService, User], object]


@pytest.fixture()
def board(engine: Engine) -> Iterator[dict[str, int]]:
    """Todo: A, B, C. In progress: D, E, F. All the employee's. And another project, empty."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"board-admin-{tag}@example.com")
        employee = make_user(session, email=f"board-employee-{tag}@example.com")
        project = make_project(session, manager=admin, name=f"Board {tag}")
        other = make_project(session, manager=admin, name=f"Other {tag}")
        ids = {"admin": admin.id, "employee": employee.id, "project": project.id}
        ids["other"] = other.id
        for title in "ABCDEF":
            status = TODO if title in "ABC" else DOING
            task = make_task(
                session, project=project, assignee=employee, title=title, status=status
            )
            ids[title] = task.id
        session.commit()
    yield ids
    people, projects = [ids["admin"], ids["employee"]], [ids["project"], ids["other"]]
    with engine.begin() as connection:
        for told in (UserNotification, Notification):
            connection.execute(delete(told).where(told.recipient_id.in_(people)))
        connection.execute(delete(Task).where(Task.project_id.in_(projects)))
        connection.execute(delete(Project).where(Project.id.in_(projects)))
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
        lambda service, admin: service.create(admin, board["project"], new),
        lambda service, admin: service.update(admin, board["A"], edit),
        to(board["B"], DOING, after=board["F"]),
    )

    assert outcomes == ["ok", "ok", "ok"]
    after = columns(engine, board)[DOING]
    assert after.startswith("DEF") and sorted(after) == list("ABDEFN")


def test_two_new_tasks_in_one_column_get_different_places(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    def add(title: str) -> Change:
        data = TaskCreate(title=title, status=REVIEW)
        return lambda service, admin: service.create(admin, board["project"], data)

    for _ in range(ROUNDS):
        assert at_once(engine, clock, board["admin"], add("N"), add("M")) == ["ok", "ok"]
    after = columns(engine, board)[REVIEW]  # fails if two share a place
    assert sorted(after) == ["M"] * ROUNDS + ["N"] * ROUNDS


def test_two_edits_into_one_column_get_different_places(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    def edit(card: str, status: TaskStatus) -> Change:
        data = TaskUpdate(status=status)
        return lambda service, admin: service.update(admin, board[card], data)

    for n in range(ROUNDS):
        status = REVIEW if n % 2 == 0 else DONE
        outcomes = at_once(engine, clock, board["admin"], edit("A", status), edit("D", status))
        assert outcomes == ["ok", "ok"], f"round {n}"
        assert columns(engine, board)[status] in ("AD", "DA")


def test_two_edits_of_one_task_at_once_are_made_one_after_the_other(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """Completed by one and put In progress by the other: the second works from what the first
    left, so a completion time that doesn't fit the status never reaches the database's CHECK."""

    def edit(status: TaskStatus) -> Change:
        data = TaskUpdate(status=status)
        return lambda service, admin: service.update(admin, board["A"], data)

    for n in range(ROUNDS):
        outcomes = at_once(engine, clock, board["admin"], edit(DONE), edit(DOING))
        assert outcomes == ["ok", "ok"], f"round {n}"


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


@pytest.mark.parametrize("how", ["move", "update"])
def test_a_change_that_waited_checks_again_whose_card_it_is(
    engine: Engine, board: dict[str, int], clock: FrozenClock, how: str
) -> None:
    """The card is reassigned while its old assignee's change waits: the change is refused, and
    nobody is told of it."""
    outcome: list[str] = []

    def mine() -> None:
        with production_session(engine) as session:
            service = TaskService(session, clock, get_settings())
            employee = session.get_one(User, board["employee"])
            try:
                if how == "move":
                    to(board["A"], REVIEW)(service, employee)
                else:
                    service.update(employee, board["A"], TaskUpdate(status=REVIEW))
            except DomainError as exc:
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
    with Session(engine) as check:
        told = select(UserNotification).where(UserNotification.project_id == board["project"])
        assert check.scalars(told).all() == []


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


# whoever writes several cards locks them in id order


Action = Callable[[Session, dict[str, int], FrozenClock], object]


def deactivate(session: Session, board: dict[str, int], clock: FrozenClock) -> object:
    admin = session.get_one(User, board["admin"])
    service = UserService(session, clock, get_settings())
    return service.update(admin, board["employee"], UserUpdate(is_active=False))


def move_to_top(card: str, status: TaskStatus) -> Action:
    return lambda session, board, clock: to(board[card], status)(
        TaskService(session, clock, get_settings()), session.get_one(User, board["admin"])
    )


def on_project(name: str) -> Action:
    return lambda session, board, clock: getattr(ProjectService(session, clock), name)(
        session.get_one(User, board["admin"]), board["project"]
    )


def delete_project(session: Session, board: dict[str, int], clock: FrozenClock) -> object:
    return ProjectService(session, clock).delete(board["project"], NO_FILES)


# each action, and what its project must be for it
WHOLE_PROJECT: dict[str, tuple[Action, dict[str, object]]] = {
    "resume": (
        on_project("resume"),
        {"status": ProjectStatus.PAUSED, "paused_at": PAUSED_AT},  # a working day ago
    ),
    "reopen": (on_project("reopen"), {"status": ProjectStatus.COMPLETED}),
    "restore": (on_project("restore"), {"archived_at": PAUSED_AT}),
    "delete": (delete_project, {}),
}
SEVERAL_CARDS: dict[str, tuple[Action, dict[str, object]]] = WHOLE_PROJECT | {
    "move": (move_to_top("F", TODO), {}),
    "deactivate": (deactivate, {}),
}


def scramble(engine: Engine, board: dict[str, int], project: dict[str, object]) -> None:
    """Put the project in the state given, and its cards in anything but id order: rewritten last
    to first, placed last to first, and only the later ones with a due date."""
    if "archived_at" in project:
        project = project | {"archived_by_id": board["admin"]}
    with engine.begin() as connection:
        if project:
            where = Project.id == board["project"]
            connection.execute(update(Project).where(where).values(**project))
        for place, title in enumerate("FEDCBA", start=1):
            due = None if title == "A" else PAUSED_AT.date()
            connection.execute(
                update(Task).where(Task.id == board[title]).values(position=place, due_date=due)
            )


def in_background(
    engine: Engine, board: dict[str, int], clock: FrozenClock, actions: dict[str, Action]
) -> tuple[dict[str, threading.Thread], dict[str, str]]:
    """Each action in its own thread and session, started once the one before it waits for a lock;
    and what came of each, filled in as they end."""
    outcomes: dict[str, str] = {}

    def run(name: str, action: Action) -> None:
        with production_session(engine) as session:
            try:
                action(session, board, clock)
                outcomes[name] = "ok"
            except DBAPIError as exc:  # DeadlockDetected, ForeignKeyViolation
                outcomes[name] = f"error: {type(exc.orig).__name__}"

    threads = {}
    for name, action in actions.items():
        threads[name] = threading.Thread(target=run, args=(name, action))
        threads[name].start()
        wait_until_blocked(engine, len(threads))
    return threads, outcomes


def wait_until_blocked(engine: Engine, sessions: int) -> None:
    """Return once this many sessions of this database wait for another one (up to 5 s)."""
    blocked = select(func.count()).select_from(text("pg_stat_activity"))
    blocked = blocked.where(
        text("datname = current_database() AND cardinality(pg_blocking_pids(pid)) > 0")
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            if connection.scalar(blocked) == sessions:
                return
        time.sleep(0.02)
    raise AssertionError(f"never {sessions} sessions waiting")


def assert_free(engine: Engine, board: dict[str, int], titles: str) -> None:
    """Nobody holds these cards against a change (a bell's row holds its card only against a
    delete)."""
    cards = select(Task.id).where(Task.id.in_([board[title] for title in titles]))
    with production_session(engine) as probe:
        free = probe.scalars(cards.with_for_update(nowait=True, key_share=True)).all()
        assert len(free) == len(titles)
        probe.rollback()


@pytest.mark.parametrize("name", SEVERAL_CARDS)
def test_cards_are_locked_in_id_order(
    engine: Engine, board: dict[str, int], clock: FrozenClock, name: str
) -> None:
    """While it waits for the first card, it holds none of the later ones: so whoever has the
    first can always go on to them."""
    action, project = SEVERAL_CARDS[name]
    scramble(engine, board, project)
    with production_session(engine) as holding:
        first = select(Task.id).where(Task.id == board["A"])
        holding.execute(first.with_for_update(key_share=True))
        threads, outcomes = in_background(engine, board, clock, {name: action})
        try:
            assert_free(engine, board, "BCDEF")
        finally:
            holding.rollback()
            threads[name].join(timeout=10)
    assert outcomes == {name: "ok"}


@pytest.mark.parametrize("name", WHOLE_PROJECT)
def test_a_deactivation_and_a_change_to_the_whole_project_never_deadlock(
    engine: Engine, board: dict[str, int], clock: FrozenClock, name: str
) -> None:
    """The deactivation has A and B and waits for C when the other starts."""
    action, project = WHOLE_PROJECT[name]
    scramble(engine, board, project)
    with production_session(engine) as holding:
        third = select(Task.id).where(Task.id == board["C"])
        holding.execute(third.with_for_update(key_share=True))
        threads, outcomes = in_background(
            engine, board, clock, {"deactivate": deactivate, name: action}
        )
        holding.rollback()
        for thread in threads.values():
            thread.join(timeout=10)
    assert outcomes == {"deactivate": "ok", name: "ok"}


def test_a_deactivation_and_a_move_to_completed_never_deadlock(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """The deactivation gets A, just completed, and waits for B, being edited in another project.
    C then moves to Completed, beside A. Completing doesn't check the person, so the two meet only
    at the cards: were C written before waiting for A, the deactivation would go on to C and both
    would wait for ever."""
    with engine.begin() as connection:
        in_other = update(Task).where(Task.id == board["B"]).values(project_id=board["other"])
        connection.execute(in_other)
    with production_session(engine) as completing, production_session(engine) as editing:
        ProjectRepository(completing).get_for_update(board["project"])
        done = {"status": DONE, "completed_at": clock.now(), "position": 1}
        completing.execute(update(Task).where(Task.id == board["A"]).values(**done))
        editing.execute(update(Task).where(Task.id == board["B"]).values(title="Edited"))
        actions = {"deactivate": deactivate, "move": move_to_top("C", DONE)}
        threads, outcomes = in_background(engine, board, clock, actions)
        completing.commit()
        wait_until_blocked(engine, 2)  # the deactivation for B, the move for A
        editing.rollback()
        for thread in threads.values():
            thread.join(timeout=10)

    assert outcomes == {"deactivate": "ok", "move": "ok"}
    assert columns(engine, board)[DONE] == "CA"


def test_a_move_waiting_for_its_cards_person_holds_no_card(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """People come before tasks: a deactivation that has the person goes on to their cards."""
    with production_session(engine) as deactivating:
        person = select(User.id).where(User.id == board["employee"])
        deactivating.execute(person.with_for_update())
        actions = {"move": move_to_top("A", DOING)}
        threads, outcomes = in_background(engine, board, clock, actions)
        try:
            assert_free(engine, board, "ABCDEF")
        finally:
            deactivating.rollback()
            threads["move"].join(timeout=10)
    assert outcomes == {"move": "ok"}


def test_a_move_waiting_to_tell_the_manager_holds_no_card(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """The bell's row refers to the manager, a person too: it is written before the cards are
    locked, and waits here for an edit of the manager."""

    def move_own(session: Session, board: dict[str, int], clock: FrozenClock) -> object:
        employee = session.get_one(User, board["employee"])
        return to(board["A"], DOING)(TaskService(session, clock, get_settings()), employee)

    with production_session(engine) as editing:
        editing.execute(select(User.id).where(User.id == board["admin"]).with_for_update())
        threads, outcomes = in_background(engine, board, clock, {"move": move_own})
        try:
            assert_free(engine, board, "ABCDEF")
        finally:
            editing.rollback()
            threads["move"].join(timeout=10)
    assert outcomes == {"move": "ok"}


def test_moves_and_a_deactivation_at_once_never_deadlock(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """A move to an open column holds its card's person before any card, as a deactivation does."""
    everyone = update(Task).where(Task.project_id == board["project"])
    for n in range(ROUNDS):
        scramble(engine, board, {})
        there = DOING if n % 2 == 0 else TODO

        def leave(service: TaskService, admin: User) -> object:
            return deactivate(service.session, board, clock)

        outcomes = at_once(engine, clock, board["admin"], to(board["A"], there), leave)
        assert outcomes == ["ok", "ok"], f"round {n}"
        with engine.begin() as connection:
            person = update(User).where(User.id == board["employee"])
            connection.execute(person.values(is_active=True))
            connection.execute(everyone.values(assignee_id=board["employee"]))


# cards that an email being queued refers to


def queue_emails(session: Session, board: dict[str, int], clock: FrozenClock, cards: str) -> None:
    """As the 9:00 job does: many rows in one transaction, in its own order. Each holds its card
    against a delete, and only that, until the job commits."""
    for title in cards:
        NotificationRepository(session).queue(
            NotificationKind.REMINDER,
            board["employee"],
            f"reminder:board-test:{board[title]}",
            clock.now(),
            board[title],
        )


@pytest.mark.parametrize("name", ["move", "resume", "reopen", "restore"])
def test_a_change_doesnt_wait_for_an_email_queued_about_its_cards(
    engine: Engine, board: dict[str, int], clock: FrozenClock, name: str
) -> None:
    """If it did, it would hold some cards while the job, in another order, goes on to them."""
    action, project = SEVERAL_CARDS[name]
    scramble(engine, board, project)
    with production_session(engine) as job, production_session(engine) as changing:
        queue_emails(job, board, clock, "FDBA")

        action(impatient(changing), board, clock)
        job.rollback()


def test_a_project_delete_waits_for_such_an_email_before_it_holds_later_cards(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """A delete does have to wait. It takes the lock a DELETE needs from the start: a weaker one
    would pass here and wait in the middle of the cascade, holding every card."""
    with production_session(engine) as job:
        queue_emails(job, board, clock, "A")
        threads, outcomes = in_background(engine, board, clock, {"delete": delete_project})
        try:
            assert_free(engine, board, "BCDEF")
        finally:
            job.rollback()
            threads["delete"].join(timeout=10)
    assert outcomes == {"delete": "ok"}


# the 9:00 job, which writes about many projects' tasks in one transaction


def daily_job(session: Session, board: dict[str, int], clock: FrozenClock) -> object:
    return NotificationService(session, clock, MAIL).queue_daily()


def delete_task(card: str) -> Action:
    return lambda session, board, clock: TaskService(session, clock, get_settings()).delete(
        board[card], NO_FILES
    )


def upload_to(card: str, storage: FileStorage) -> Action:
    def upload(session: Session, board: dict[str, int], clock: FrozenClock) -> object:
        files = AttachmentService(session, clock, get_settings(), storage)
        employee = session.get_one(User, board["employee"])
        return files.add(employee, "task", board[card], "photo.png", BytesIO(PNG))

    return upload


def give_due_dates(engine: Engine, board: dict[str, int], clock: FrozenClock, cards: str) -> None:
    """The cards due soon and High priority, so that the job rings and emails, in this order."""
    with engine.begin() as connection:
        for n, title in enumerate(cards):
            due = {"due_date": clock.today() + timedelta(days=n), "priority": TaskPriority.HIGH}
            connection.execute(update(Task).where(Task.id == board[title]).values(**due))


def followed_up(engine: Engine, board: dict[str, int]) -> list[set[int | None]]:
    """The tasks the employee was told about: by the bell, and by email."""
    with Session(engine) as session:
        return [
            set(session.scalars(select(m.task_id).where(m.recipient_id == board["employee"])))
            for m in (UserNotification, Notification)
        ]


@pytest.mark.parametrize("rung_before", [False, True])
@pytest.mark.parametrize(
    "name",
    ["delete", "delete a task", "pause", "archive", "complete", "move", "deactivate", "upload"],
)
def test_the_daily_job_and_a_change_that_starts_meanwhile_never_deadlock(
    engine: Engine,
    board: dict[str, int],
    clock: FrozenClock,
    storage: FileStorage,
    name: str,
    rung_before: bool,
) -> None:
    """The job has the project and A, and waits for C, when a change that takes the project, A or
    the person starts. It goes on to write bells, which refer to the project too, and emails; or
    emails alone, if the bells rang on an earlier run with email off."""
    changes = {
        "delete": delete_project,
        "delete a task": delete_task("A"),
        "move": move_to_top("F", TODO),
        "deactivate": deactivate,
        "upload": upload_to("A", storage),
    }
    give_due_dates(engine, board, clock, "FCA")
    if rung_before:
        with production_session(engine) as earlier:
            NotificationService(earlier, clock, Settings(_env_file=None)).queue_daily()

    with production_session(engine) as holding:
        holding.execute(select(Task.id).where(Task.id == board["C"]).with_for_update())
        actions = {"job": daily_job, name: changes.get(name) or on_project(name)}
        threads, outcomes = in_background(engine, board, clock, actions)
        holding.rollback()
        for thread in threads.values():
            thread.join(timeout=10)

    assert outcomes == {"job": "ok", name: "ok"}


@pytest.mark.parametrize("name", ["delete", "pause", "archive"])
def test_the_daily_job_leaves_out_a_project_that_went_while_it_waited_for_it(
    engine: Engine, board: dict[str, int], clock: FrozenClock, name: str
) -> None:
    """And still follows up the others: one project never costs everyone the day's reminders."""
    give_due_dates(engine, board, clock, "AB")
    with engine.begin() as connection:
        in_other = update(Task).where(Task.id == board["B"]).values(project_id=board["other"])
        connection.execute(in_other)
    change = delete_project if name == "delete" else on_project(name)

    with production_session(engine) as changing:
        ProjectRepository(changing).get_for_update(board["project"])
        threads, outcomes = in_background(engine, board, clock, {"job": daily_job})
        change(changing, board, clock)
        threads["job"].join(timeout=10)

    assert outcomes == {"job": "ok"}
    assert followed_up(engine, board) == [{board["B"]}, {board["B"]}]


def test_the_daily_job_leaves_out_a_task_deleted_while_it_waited_for_it(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """Deleting one task only share-locks its project, so holding the project doesn't stop it."""
    give_due_dates(engine, board, clock, "AB")

    with production_session(engine) as deleting:
        deleting.execute(select(Task.id).where(Task.id == board["A"]).with_for_update())
        threads, outcomes = in_background(engine, board, clock, {"job": daily_job})
        delete_task("A")(deleting, board, clock)
        threads["job"].join(timeout=10)

    assert outcomes == {"job": "ok"}
    assert followed_up(engine, board) == [{board["B"]}, {board["B"]}]


def test_the_daily_job_writes_only_about_projects_it_holds(
    engine: Engine, board: dict[str, int], clock: FrozenClock
) -> None:
    """A project resumed after the job took its projects waits for the next run: nothing would
    stop it being deleted under this one."""
    scramble(engine, board, {"status": ProjectStatus.PAUSED, "paused_at": clock.now()})
    give_due_dates(engine, board, clock, "AB")
    with engine.begin() as connection:
        in_other = update(Task).where(Task.id == board["B"]).values(project_id=board["other"])
        connection.execute(in_other)

    with production_session(engine) as holding, production_session(engine) as resuming:
        ProjectRepository(holding).get_for_update(board["other"])
        threads, outcomes = in_background(engine, board, clock, {"job": daily_job})
        on_project("resume")(resuming, board, clock)
        holding.rollback()
        threads["job"].join(timeout=10)

    assert outcomes == {"job": "ok"}
    assert followed_up(engine, board) == [{board["B"]}, {board["B"]}]
