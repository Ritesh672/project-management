"""Two people changing one issue, or an issue and its people, at the same moment.

The lock order is in docs/ARCHITECTURE.md (*Rules that depend on a person's current state*): the
project, then the person, then the linked task, then the issue. As in test_locking.py, these tests
use real sessions with committed rows; `impatient` gives up instead of waiting.
"""

import threading
from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import DomainError
from app.models import Issue, IssueEvent, Notification, Project, Task, User, UserNotification
from app.models.enums import IssueEventKind, IssueStatus
from app.repositories.issues import IssueRepository
from app.repositories.projects import ProjectRepository
from app.schemas.comments import CommentCreate
from app.schemas.issues import IssueCreate, IssueUpdate
from app.schemas.users import UserUpdate
from app.services.comments import CommentService
from app.services.issues import IssueService
from app.services.users import UserService
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock
from tests.services.test_locking import (
    impatient,
    production_session,
    wait_until_a_session_waits_for_a_lock,
)

OPEN, IN_PROGRESS, RESOLVED, CLOSED = IssueStatus
Ids = dict[str, int]


@pytest.fixture()
def ids(engine: Engine) -> Iterator[Ids]:
    """A manager, two employees with a task each, and the first one's issue, committed."""
    tag = uuid4().hex[:8]
    with Session(engine) as session:
        admin = make_admin(session, email=f"issue-admin-{tag}@example.com")
        asha = make_user(session, name="Asha Rao", email=f"issue-asha-{tag}@example.com")
        ravi = make_user(session, name="Ravi Kumar", email=f"issue-ravi-{tag}@example.com")
        project = make_project(session, manager=admin, name=f"Issue locking {tag}")
        task = make_task(session, project=project, assignee=asha)
        make_task(session, project=project, assignee=ravi)
        issue = make_issue(session, project=project, reporter=asha, assignee=asha)
        session.commit()
        made = {
            "admin": admin.id,
            "asha": asha.id,
            "ravi": ravi.id,
            "project": project.id,
            "task": task.id,
            "issue": issue.id,
        }
    yield made
    people = [made["admin"], made["asha"], made["ravi"]]
    with engine.begin() as connection:
        for told in (UserNotification, Notification):
            connection.execute(delete(told).where(told.recipient_id.in_(people)))
        connection.execute(delete(Project).where(Project.id == made["project"]))
        connection.execute(delete(User).where(User.id.in_(people)))


def set_status(engine: Engine, issue_id: int, status: IssueStatus) -> None:
    with Session(engine) as session:
        issue = session.get_one(Issue, issue_id)
        issue.status = status
        when = issue.created_at
        issue.resolved_at = when if status == RESOLVED else None
        issue.closed_at = when if status == CLOSED else None
        session.commit()


def history(engine: Engine, issue_id: int) -> list[tuple[IssueEventKind, str | None, str | None]]:
    with Session(engine) as session:
        rows = session.scalars(
            select(IssueEvent).where(IssueEvent.issue_id == issue_id).order_by(IssueEvent.id)
        )
        return [(row.kind, row.from_value, row.to_value) for row in rows]


def stored(engine: Engine, issue_id: int) -> tuple[IssueStatus, int | None]:
    with Session(engine) as session:
        issue = session.get_one(Issue, issue_id)
        return issue.status, issue.assignee_id


class Waiting:
    """`change` run in its own session and thread, once it is waiting for a lock."""

    def __init__(self, engine: Engine, change: Callable[[Session], Any]) -> None:
        self.outcome = "still waiting"
        self.engine, self.change = engine, change
        self.thread = threading.Thread(target=self._run)
        self.thread.start()
        wait_until_a_session_waits_for_a_lock(engine)

    def _run(self) -> None:
        with production_session(self.engine) as session:
            try:
                self.change(session)
                self.outcome = "ok"
            except DomainError as refused:
                self.outcome = f"{refused.http_status}: {refused.message}"
            except Exception as crash:  # noqa: BLE001 - a deadlock or a broken CHECK is a 500
                self.outcome = f"500: {type(crash).__name__}"

    def finish(self) -> str:
        self.thread.join(timeout=10)
        return self.outcome


def service(session: Session, clock: FrozenClock) -> IssueService:
    return IssueService(session, clock, get_settings())


def people_service(session: Session, clock: FrozenClock) -> UserService:
    return UserService(session, clock, get_settings())


# two changes to one issue


def test_the_second_of_two_moves_is_judged_on_what_the_first_one_did(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    """Both saw it open. In progress is allowed from there, but not from closed."""
    with production_session(engine) as closing:
        held = IssueRepository(closing).get_for_change(ids["issue"])
        second = Waiting(
            engine,
            lambda s: service(s, clock).change_status(
                s.get_one(User, ids["asha"]), ids["issue"], IN_PROGRESS
            ),
        )
        assert held is not None
        held.status, held.closed_at = CLOSED, clock.now()
        closing.commit()

    assert second.finish() == "409: This issue is Closed: it can move to Open."
    assert stored(engine, ids["issue"]) == (CLOSED, ids["asha"])
    assert history(engine, ids["issue"]) == []


def test_two_identical_moves_make_one_event(engine: Engine, ids: Ids, clock: FrozenClock) -> None:
    def resolve(session: Session) -> None:
        service(session, clock).change_status(
            session.get_one(User, ids["admin"]), ids["issue"], RESOLVED
        )

    with production_session(engine) as first:
        IssueRepository(first).get_for_change(ids["issue"])
        second = Waiting(engine, resolve)
        resolve(first)

    assert second.finish() == "409: This issue is already Resolved."
    assert history(engine, ids["issue"]) == [("status_changed", "open", "resolved")]


def test_the_second_of_two_edits_records_what_it_really_replaced(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    def rate(session: Session, severity: str) -> None:
        service(session, clock).update(
            session.get_one(User, ids["admin"]), ids["issue"], IssueUpdate(severity=severity)
        )

    with production_session(engine) as first:
        IssueRepository(first).get_for_change(ids["issue"])
        second = Waiting(engine, lambda s: rate(s, "low"))
        rate(first, "high")

    assert second.finish() == "ok"
    assert history(engine, ids["issue"]) == [
        ("severity_changed", "medium", "high"),
        ("severity_changed", "high", "low"),
    ]


# an issue and the person who has it


def test_deactivating_waits_for_an_assignment_and_takes_the_issue_back(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    with production_session(engine) as assigning:
        issues = service(assigning, clock)
        assert issues._can_hold(ids["project"], ids["ravi"])  # an assignment under way
        leaving = Waiting(
            engine,
            lambda s: people_service(s, clock).update(
                s.get_one(User, ids["admin"]), ids["ravi"], UserUpdate(is_active=False)
            ),
        )
        issues.update(
            assigning.get_one(User, ids["admin"]),
            ids["issue"],
            IssueUpdate(assignee_id=ids["ravi"]),
        )

    assert leaving.finish() == "ok"
    assert stored(engine, ids["issue"]) == (OPEN, None)
    assert history(engine, ids["issue"]) == [
        ("assigned", "Asha Rao", "Ravi Kumar"),
        ("assigned", "Ravi Kumar", None),
    ]


@pytest.mark.parametrize("how", ["raise", "assign"])
def test_assigning_waits_for_a_deactivation_and_is_refused(
    engine: Engine, ids: Ids, clock: FrozenClock, how: str
) -> None:
    def assign(session: Session) -> None:
        admin = session.get_one(User, ids["admin"])
        if how == "raise":
            new = IssueCreate(title="Broken", assignee_id=ids["ravi"])
            service(session, clock).create(admin, ids["project"], new)
        else:
            change = IssueUpdate(assignee_id=ids["ravi"])
            service(session, clock).update(admin, ids["issue"], change)

    with production_session(engine) as leaving:
        users = people_service(leaving, clock)
        users._get_for_update(ids["ravi"])
        waiting = Waiting(engine, assign)
        users.update(leaving.get_one(User, ids["admin"]), ids["ravi"], UserUpdate(is_active=False))

    assert waiting.finish().startswith("422: ")
    assert stored(engine, ids["issue"]) == (OPEN, ids["asha"])


def test_a_move_by_someone_being_deactivated_never_waits_for_them(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    """A deactivation locks the person, then their issues. A move locks the issue, then writes an
    event that refers to the person: were it to wait for them, the two would deadlock."""
    with production_session(engine) as leaving, production_session(engine) as moving:
        people_service(leaving, clock)._get_for_update(ids["asha"])

        asha = impatient(moving).get_one(User, ids["asha"])
        service(moving, clock).change_status(asha, ids["issue"], IN_PROGRESS)

        people_service(leaving, clock).update(
            leaving.get_one(User, ids["admin"]), ids["asha"], UserUpdate(is_active=False)
        )

    assert stored(engine, ids["issue"]) == (IN_PROGRESS, None)


def test_telling_someone_being_deactivated_about_their_issue_never_waits_for_them(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    """The same, for the notification a move by someone else writes to them."""
    with production_session(engine) as leaving, production_session(engine) as moving:
        people_service(leaving, clock)._get_for_update(ids["asha"])

        admin = impatient(moving).get_one(User, ids["admin"])
        service(moving, clock).change_status(admin, ids["issue"], IN_PROGRESS)

    with Session(engine) as check:
        told = select(UserNotification.recipient_id).where(
            UserNotification.issue_id == ids["issue"]
        )
        assert list(check.scalars(told)) == [ids["asha"]]


def test_a_move_that_waited_for_a_deactivation_finds_the_issue_is_no_longer_theirs(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    with Session(engine) as session:  # Ravi has it and didn't raise it
        session.get_one(Issue, ids["issue"]).assignee_id = ids["ravi"]
        session.commit()
    with production_session(engine) as leaving:
        IssueRepository(leaving).unfinished_of(
            ids["ravi"]
        )  # its rows, as a deactivation locks them
        move = Waiting(
            engine,
            lambda s: service(s, clock).change_status(
                s.get_one(User, ids["ravi"]), ids["issue"], RESOLVED
            ),
        )
        people_service(leaving, clock).update(
            leaving.get_one(User, ids["admin"]), ids["ravi"], UserUpdate(is_active=False)
        )

    assert move.finish().startswith("403: ")
    assert stored(engine, ids["issue"]) == (OPEN, None)


@pytest.mark.parametrize("before", [RESOLVED, CLOSED])
def test_reopening_waits_for_a_deactivation_and_leaves_the_issue_with_nobody(
    engine: Engine, ids: Ids, clock: FrozenClock, before: IssueStatus
) -> None:
    set_status(engine, ids["issue"], before)
    with production_session(engine) as leaving:
        users = people_service(leaving, clock)
        users._get_for_update(ids["asha"])
        reopening = Waiting(
            engine,
            lambda s: service(s, clock).change_status(
                s.get_one(User, ids["admin"]), ids["issue"], OPEN
            ),
        )
        with production_session(engine) as probe:  # it waits before it holds the issue
            assert IssueRepository(impatient(probe)).get_for_change(ids["issue"]) is not None
        users.update(leaving.get_one(User, ids["admin"]), ids["asha"], UserUpdate(is_active=False))

    assert reopening.finish() == "ok"
    assert stored(engine, ids["issue"]) == (OPEN, None)


def test_reopening_an_issue_handed_to_someone_else_meanwhile_asks_to_reload(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    """The person checked must be the person it stays with."""
    set_status(engine, ids["issue"], RESOLVED)
    with production_session(engine) as handing_over:
        held = IssueRepository(handing_over).get_for_change(ids["issue"])
        reopening = Waiting(
            engine,
            lambda s: service(s, clock).change_status(
                s.get_one(User, ids["admin"]), ids["issue"], OPEN
            ),
        )
        assert held is not None
        held.assignee_id = ids["ravi"]
        handing_over.commit()

    assert reopening.finish() == "409: This issue changed a moment ago. Reload and try again."
    assert stored(engine, ids["issue"]) == (RESOLVED, ids["ravi"])


# an issue, its project and its task


def test_a_change_waits_for_an_archive_in_progress(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    with production_session(engine) as archiving, production_session(engine) as changing:
        ProjectRepository(archiving).get_for_update(ids["project"])

        issues = service(impatient(changing), clock)
        with pytest.raises(OperationalError, match="lock"):
            issues.change_status(changing.get_one(User, ids["asha"]), ids["issue"], RESOLVED)


def test_a_comment_never_waits_for_a_change_to_its_issue(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    with production_session(engine) as changing, production_session(engine) as commenting:
        IssueRepository(changing).get_for_change(ids["issue"])

        ravi = impatient(commenting).get_one(User, ids["ravi"])
        comments = CommentService(commenting, clock, get_settings())
        comments.add(ravi, "issue", ids["issue"], CommentCreate(body="Seen it too"))

    assert history(engine, ids["issue"]) == [("commented", None, None)]


@pytest.mark.parametrize("how", ["raise", "link"])
def test_linking_a_task_that_is_being_deleted_is_refused_not_a_500(
    engine: Engine, ids: Ids, clock: FrozenClock, how: str
) -> None:
    def link(session: Session) -> None:
        asha = session.get_one(User, ids["asha"])
        if how == "raise":
            new = IssueCreate(title="Broken", task_id=ids["task"])
            service(session, clock).create(asha, ids["project"], new)
        else:
            service(session, clock).update(asha, ids["issue"], IssueUpdate(task_id=ids["task"]))

    with production_session(engine) as deleting:
        # Asha keeps a task, so she stays a member
        make_task(
            deleting,
            project=deleting.get_one(Project, ids["project"]),
            assignee=deleting.get_one(User, ids["asha"]),
        )
        deleting.commit()
        deleting.execute(delete(Task).where(Task.id == ids["task"]))
        linking = Waiting(engine, link)
        deleting.commit()

    assert linking.finish() == f"422: Task {ids['task']} isn't in this project."
