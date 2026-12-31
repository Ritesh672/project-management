"""Assigning someone and deactivating or demoting them can't interleave.

Two rules depend on a person's current state: only active employees hold open tasks, and only
active admins manage projects. Each check reads the person with a share lock, and a change
to that person takes an update lock, so the two wait for each other instead of both
succeeding. These tests use two real database sessions with committed rows; the second
session gives up after a short lock timeout, which shows that it had to wait.
"""

import hashlib
import threading
import time
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.models import AIPlan, Notification, Project, Task, User, UserNotification
from app.models.enums import (
    NotificationKind,
    PlanStatus,
    ProjectStatus,
    Role,
    TaskPriority,
    TaskStatus,
)
from app.repositories.projects import ProjectRepository
from app.repositories.tasks import TaskRepository
from app.repositories.users import UserRepository
from app.schemas.plans import DraftEdits
from app.schemas.tasks import TaskUpdate
from app.schemas.users import UserUpdate
from app.services.links import issue_password_link
from app.services.notifications import NotificationService
from app.services.plans import PlanService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from app.services.users import UserService
from tests.factories import make_admin, make_plan, make_project, make_user
from tests.fakes import FrozenClock


@pytest.fixture()
def people(engine: Engine) -> Iterator[dict[str, int]]:
    """An admin, an employee, a second admin and a project, committed so both sessions see
    them; removed afterwards because they live outside the per-test transaction."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"lock-admin-{tag}@example.com")
        other_admin = make_admin(session, email=f"lock-other-{tag}@example.com")
        employee = make_user(session, email=f"lock-employee-{tag}@example.com")
        project = make_project(session, manager=admin, name=f"Locking {tag}")
        session.commit()
        ids = {
            "admin": admin.id,
            "other_admin": other_admin.id,
            "employee": employee.id,
            "project": project.id,
        }
    yield ids
    with engine.begin() as connection:
        person_ids = [ids["admin"], ids["other_admin"], ids["employee"]]
        for told in (UserNotification, Notification):
            connection.execute(delete(told).where(told.recipient_id.in_(person_ids)))
        connection.execute(delete(Task).where(Task.project_id == ids["project"]))
        connection.execute(delete(Project).where(Project.id == ids["project"]))
        connection.execute(delete(User).where(User.id.in_(person_ids)))


def production_session(engine: Engine) -> Session:
    """A session configured like SessionLocal (autoflush off), which the lock order relies on."""
    return Session(engine, autoflush=False, expire_on_commit=False)


def impatient(session: Session) -> Session:
    """Give up after 300 ms instead of waiting for another session's lock."""
    session.execute(text("SET LOCAL lock_timeout = '300ms'"))
    return session


def test_deactivating_waits_for_an_assignment_in_progress(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as assigning, production_session(engine) as deactivating:
        TaskService(assigning, clock, get_settings())._ensure_assignable(
            people["employee"]
        )  # holds the lock

        acting = impatient(deactivating).get(User, people["admin"])
        service = UserService(deactivating, clock, get_settings())
        with pytest.raises(OperationalError, match="lock"):
            service.update(acting, people["employee"], UserUpdate(is_active=False))


def test_assigning_waits_for_a_deactivation_in_progress(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as deactivating, production_session(engine) as assigning:
        UserService(deactivating, clock, get_settings())._get_for_update(people["employee"])

        with pytest.raises(OperationalError, match="lock"):
            TaskService(impatient(assigning), clock, get_settings())._ensure_assignable(
                people["employee"]
            )


def test_demoting_waits_for_a_handover_in_progress(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as handing_over, production_session(engine) as demoting:
        ProjectService(handing_over, clock)._ensure_manager(people["other_admin"])

        acting = impatient(demoting).get(User, people["admin"])
        service = UserService(demoting, clock, get_settings())
        change = UserUpdate(role=Role.EMPLOYEE, job_role="QA engineer")
        with pytest.raises(OperationalError, match="lock"):
            service.update(acting, people["other_admin"], change)


def test_two_admins_demoting_each_other_never_deadlock(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    """Each request locks the admins (in id order) before its target, so the two run one after
    the other: one succeeds and the other gets a clear 409, never a deadlock (a 500)."""
    barrier = threading.Barrier(2)
    outcomes: dict[str, str] = {}

    def demote(acting_key: str, target_key: str) -> None:
        with production_session(engine) as session:
            service = UserService(session, clock, get_settings())
            acting = session.get(User, people[acting_key])
            barrier.wait()  # start both at the same moment
            try:
                change = UserUpdate(role=Role.EMPLOYEE, job_role="QA engineer")
                service.update(acting, people[target_key], change)
                outcomes[acting_key] = "ok"
            except ConflictError:
                outcomes[acting_key] = "conflict"
            except OperationalError as exc:  # DeadlockDetected arrives as OperationalError
                outcomes[acting_key] = f"error: {type(exc.orig).__name__}"

    threads = [
        threading.Thread(target=demote, args=("admin", "other_admin")),
        threading.Thread(target=demote, args=("other_admin", "admin")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert sorted(outcomes.values()) == ["conflict", "ok"], outcomes


MAIL = get_settings().model_copy(
    update={"smtp_host": "mailpit", "smtp_from": "TaskFlow <t@example.com>", "smtp_starttls": False}
)


@pytest.fixture()
def queued_invite(engine: Engine, clock: FrozenClock) -> Iterator[dict[str, int]]:
    """A person who hasn't set a password and their queued invite, committed for two sessions."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        person = make_user(session, email=f"lock-invite-{tag}@example.com")
        NotificationService(session, clock, MAIL).queue_invite(person)
        session.commit()
        [row_id] = session.scalars(
            select(Notification.id).where(Notification.recipient_id == person.id)
        )
        ids = {"person": person.id, "row": row_id}
    yield ids
    with engine.begin() as connection:
        connection.execute(delete(Notification).where(Notification.recipient_id == ids["person"]))
        connection.execute(delete(User).where(User.id == ids["person"]))


def test_a_link_copied_while_the_sender_checks_the_invite_is_the_one_that_works(
    engine: Engine, queued_invite: dict[str, int], clock: FrozenClock
) -> None:
    """The sender decides under the person's row lock, so it sees the copy once it commits: no
    email, and the copied link is the one stored. Deciding first and locking only to write would
    overwrite the copied link with the email's."""
    outcome: list[object] = []
    with production_session(engine) as copying:
        copier = UserService(copying, clock, MAIL)
        person = copier._get_for_update(queued_invite["person"])  # the copy is under way
        copier.notifications.skip_invites(person.id, "A link was copied instead.")

        def send() -> None:
            with production_session(engine) as sending:
                service = NotificationService(sending, clock, MAIL)
                outcome.append(service.compose(NotificationKind.INVITE, [queued_invite["row"]]))

        sender = threading.Thread(target=send)
        sender.start()
        sender.join(timeout=0.5)
        assert sender.is_alive()  # waiting for the copy to finish
        copied_url, _ = issue_password_link(person, clock, MAIL)
        copying.commit()
        sender.join(timeout=5)

    [composed] = outcome
    assert composed.email is None  # type: ignore[attr-defined]
    with Session(engine) as check:
        stored = check.get(User, queued_invite["person"])
        token = copied_url.split("#token=")[1]
        assert stored is not None
        assert stored.password_token_hash == hashlib.sha256(token.encode()).hexdigest()


def test_copying_a_link_waits_for_an_invite_being_sent(
    engine: Engine, queued_invite: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as sending, production_session(engine) as copying:
        UserRepository(sending).get_for_update(queued_invite["person"])  # as compose does

        with pytest.raises(OperationalError, match="lock"):
            UserService(impatient(copying), clock, MAIL).reissue_link(
                queued_invite["person"], "link"
            )


# M7: a project's state changes one at a time, and nothing slips in beside one


@pytest.fixture()
def held_task(engine: Engine, people: dict[str, int]) -> Iterator[int]:
    """A committed task of the employee's in the shared project; removed with the project."""
    with Session(engine) as session:
        task = Task(
            project_id=people["project"], assignee_id=people["employee"], title="Held", position=1
        )
        session.add(task)
        session.commit()
        yield task.id


def test_a_second_resume_waits_for_the_first(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as first, production_session(engine) as second:
        ProjectService(first, clock).projects.get_for_update(people["project"])  # mid-resume

        with pytest.raises(OperationalError, match="lock"):
            ProjectService(impatient(second), clock).resume(
                second.get(User, people["admin"]), people["project"]
            )


def test_an_employees_change_waits_for_a_pause_in_progress(
    engine: Engine, people: dict[str, int], held_task: int, clock: FrozenClock
) -> None:
    with production_session(engine) as pausing, production_session(engine) as moving:
        ProjectService(pausing, clock).projects.get_for_update(people["project"])

        employee = impatient(moving).get(User, people["employee"])
        with pytest.raises(OperationalError, match="lock"):
            TaskService(moving, clock, get_settings()).update(
                employee, held_task, TaskUpdate(status=TaskStatus.IN_PROGRESS)
            )


def test_a_pause_waits_for_an_employees_change_in_progress(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as moving, production_session(engine) as pausing:
        ProjectRepository(moving).get_for_share(people["project"])  # what the change takes

        with pytest.raises(OperationalError, match="lock"):
            ProjectService(impatient(pausing), clock).pause(
                pausing.get(User, people["admin"]), people["project"]
            )


def test_applying_a_plan_waits_for_a_pause_in_progress(
    engine: Engine, people: dict[str, int], clock: FrozenClock
) -> None:
    with production_session(engine) as pausing, production_session(engine) as applying:
        ProjectService(pausing, clock).projects.get_for_update(people["project"])

        with pytest.raises(OperationalError, match="lock"):
            PlanService(impatient(applying), clock, get_settings())._plannable(people["project"])


@pytest.fixture()
def ready_plan(engine: Engine, people: dict[str, int]) -> Iterator[int]:
    """A committed plan ready for review in the shared project; removed before the project."""
    with Session(engine) as session:
        plan = make_plan(
            session,
            project=session.get_one(Project, people["project"]),
            requested_by=session.get_one(User, people["admin"]),
            status=PlanStatus.READY,
        )
        plan.result = {"version": 1, "steps": [], "tasks": [], "notes": []}
        session.commit()
        plan_id = plan.id
    yield plan_id
    with engine.begin() as connection:
        connection.execute(delete(AIPlan).where(AIPlan.id == plan_id))


def wait_until_a_session_waits_for_a_lock(engine: Engine) -> None:
    """Return once another session of this database is waiting for a row lock (up to 5 s)."""
    query = text(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with engine.connect() as connection:
            if connection.scalar(query):
                return
        time.sleep(0.05)
    raise AssertionError("no session started waiting for a lock")


def test_applying_a_plan_and_pausing_never_deadlock(
    engine: Engine, people: dict[str, int], ready_plan: int, clock: FrozenClock
) -> None:
    """Pause locks the project, then deletes its open plan. Apply takes the project before the
    plan too, so while it waits for a pause it holds nothing the pause needs: the pause finishes
    and the apply gets a clear 409, never a deadlock (a 500)."""
    outcome: dict[str, str] = {}

    def apply() -> None:
        with production_session(engine) as applying:
            try:
                admin = applying.get_one(User, people["admin"])
                service = PlanService(applying, clock, get_settings())
                service.apply(admin, ready_plan, DraftEdits(tasks=[]))
                outcome["apply"] = "ok"
            except ConflictError as exc:
                outcome["apply"] = str(exc)
            except OperationalError as exc:  # DeadlockDetected arrives as OperationalError
                outcome["apply"] = f"error: {type(exc.orig).__name__}"

    with production_session(engine) as pausing:
        service = ProjectService(pausing, clock)
        service.projects.get_for_update(people["project"])  # a pause under way
        applying = threading.Thread(target=apply)
        applying.start()
        wait_until_a_session_waits_for_a_lock(engine)

        # the waiting apply holds no lock on the plan, which the pause is about to delete
        with production_session(engine) as probe:
            impatient(probe)
            locked = select(AIPlan.id).where(AIPlan.id == ready_plan).with_for_update()
            assert probe.scalar(locked) == ready_plan
            probe.rollback()

        service.pause(pausing.get_one(User, people["admin"]), people["project"])
    applying.join(timeout=10)

    assert outcome == {"apply": "A paused project can't be planned."}
    with Session(engine) as check:
        assert check.get_one(Project, people["project"]).status == ProjectStatus.PAUSED
        assert check.get(AIPlan, ready_plan) is None  # the pause discarded it


# M11: a change writes inbox rows, which reference the people told


def test_a_task_change_never_waits_for_an_access_change_that_waits_for_it(
    engine: Engine, people: dict[str, int], held_task: int, clock: FrozenClock
) -> None:
    """Deactivating someone locks the admins, then that person. A task change holds that person
    while it tells the manager, an admin: were it to wait for the admins, the two would
    deadlock."""
    with production_session(engine) as deactivating, production_session(engine) as moving:
        UserRepository(deactivating).lock_active_admin_ids()

        employee = impatient(moving).get(User, people["employee"])
        TaskService(moving, clock, get_settings()).update(
            employee, held_task, TaskUpdate(status=TaskStatus.IN_PROGRESS)
        )

    with Session(engine) as check:
        told = select(UserNotification.recipient_id).where(UserNotification.task_id == held_task)
        assert list(check.scalars(told)) == [people["admin"]]


def test_the_daily_job_waiting_for_a_project_delete_holds_none_of_its_tasks(
    engine: Engine, people: dict[str, int], held_task: int, clock: FrozenClock
) -> None:
    """A delete locks the project, then its tasks, against even a row that only refers to one. The
    job's bells take each task's project before the task, so while it waits for the project it
    holds no task. An email row references only the task: queued first, it would hold what the
    delete locks next, a deadlock."""
    with Session(engine) as session:
        task = session.get_one(Task, held_task)
        task.due_date, task.priority = clock.today(), TaskPriority.HIGH  # rings and emails
        session.commit()
    outcome: list[object] = []

    def job() -> None:
        with production_session(engine) as following_up:
            try:
                outcome.append(NotificationService(following_up, clock, MAIL).queue_daily())
            except OperationalError as exc:  # DeadlockDetected arrives as OperationalError
                outcome.append(f"error: {type(exc.orig).__name__}")

    with production_session(engine) as deleting:
        ProjectRepository(deleting).get_for_update(people["project"])  # a delete under way
        worker = threading.Thread(target=job)
        worker.start()
        wait_until_a_session_waits_for_a_lock(engine)
        impatient(deleting)
        try:
            TaskRepository(deleting).lock_for_delete(people["project"])  # fails if it must wait
        finally:
            deleting.rollback()
            worker.join(timeout=10)

    [run] = outcome
    assert (run.bells, run.reminders) == (1, 1)  # type: ignore[attr-defined]
