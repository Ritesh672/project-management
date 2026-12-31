"""Two people changing one issue, or an issue and its people, at the same moment.

The lock order is in docs/ARCHITECTURE.md (*Lock order*): the project, then the people, then the
tasks by id, then the issues by id. As in test_locking.py, these tests use real sessions with
committed rows; `impatient` gives up instead of waiting.
"""

import threading
from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import DomainError
from app.models import Issue, IssueEvent, Notification, Project, Task, User, UserNotification
from app.models.enums import IssueEventKind, IssueStatus, Role, TaskStatus
from app.repositories.issues import IssueRepository
from app.repositories.projects import ProjectRepository
from app.schemas.comments import CommentCreate
from app.schemas.issues import IssueCreate, IssueUpdate
from app.schemas.users import UserUpdate
from app.services.comments import CommentService
from app.services.issues import IssueService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from app.services.users import UserService
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock
from tests.services.test_board_locking import NO_FILES, in_background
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


@pytest.mark.parametrize("how", ["reopen", "edit"])
def test_changing_an_issue_handed_to_someone_else_meanwhile_asks_to_reload(
    engine: Engine, ids: Ids, clock: FrozenClock, how: str
) -> None:
    """The person checked, and held, must be the person it stays with."""
    set_status(engine, ids["issue"], RESOLVED)

    def change(session: Session) -> None:
        admin, issues = session.get_one(User, ids["admin"]), service(session, clock)
        if how == "reopen":
            issues.change_status(admin, ids["issue"], OPEN)
        else:
            issues.update(admin, ids["issue"], IssueUpdate(title="Reworded"))

    with production_session(engine) as handing_over:
        held = IssueRepository(handing_over).get_for_change(ids["issue"])
        changing = Waiting(engine, change)
        assert held is not None
        held.assignee_id = ids["ravi"]
        handing_over.commit()

    assert changing.finish() == "409: This issue changed a moment ago. Reload and try again."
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


# deleting what issues belong to, or are about


@pytest.fixture()
def about_one_task(engine: Engine, ids: Ids) -> list[int]:
    """Three issues of Asha's about a task of Ravi's. All of hers are stored last to first. She has
    no open task, so her deactivation and a deletion meet only at the issues."""
    with Session(engine) as session:
        task = session.get_one(Task, ids["task"])
        task.assignee_id = ids["ravi"]
        asha, project = session.get_one(User, ids["asha"]), session.get_one(Project, ids["project"])
        made = [
            make_issue(session, project=project, reporter=asha, assignee=asha, task=task).id
            for _ in range(3)
        ]
        session.commit()
    for issue_id in [*reversed(made), ids["issue"]]:
        for person in ("ravi", "asha"):
            with engine.begin() as connection:
                row = update(Issue).where(Issue.id == issue_id)
                connection.execute(row.values(assignee_id=ids[person]))
    return made


def deactivate_asha(session: Session, ids: Ids, clock: FrozenClock) -> object:
    admin = session.get_one(User, ids["admin"])
    return people_service(session, clock).update(admin, ids["asha"], UserUpdate(is_active=False))


@pytest.mark.parametrize("what", ["task", "project"])
def test_a_deletion_and_a_deactivation_never_deadlock_over_issues(
    engine: Engine, ids: Ids, clock: FrozenClock, about_one_task: list[int], what: str
) -> None:
    """The deactivation has the first issue and waits for the second when the deletion starts. The
    database would unlink (or delete) them as it finds them, here the third first, and the two
    would wait for each other: so the deletion locks them in id order too."""

    def remove(session: Session, ids: Ids, clock: FrozenClock) -> object:
        if what == "task":
            return TaskService(session, clock, get_settings()).delete(ids["task"], NO_FILES)
        return ProjectService(session, clock).delete(ids["project"], NO_FILES)

    with production_session(engine) as editing:
        IssueRepository(editing).get_for_change(about_one_task[1])
        actions = {"deactivate": deactivate_asha, "delete": remove}
        threads, outcomes = in_background(engine, ids, clock, actions)
        editing.rollback()
        for thread in threads.values():
            thread.join(timeout=10)

    assert outcomes == {"deactivate": "ok", "delete": "ok"}
    with Session(engine) as check:
        left = check.execute(
            select(Issue.task_id, Issue.assignee_id).where(Issue.id.in_(about_one_task))
        ).all()
    assert left == ([(None, None)] * 3 if what == "task" else [])


def test_deleting_a_task_that_someone_else_just_deleted_is_a_404(
    engine: Engine, ids: Ids, clock: FrozenClock
) -> None:
    def remove(session: Session) -> None:
        TaskService(session, clock, get_settings()).delete(ids["task"], NO_FILES)

    with production_session(engine) as first:
        first.execute(delete(Task).where(Task.id == ids["task"]))
        second = Waiting(engine, remove)
        first.commit()

    assert second.finish() == f"404: Task {ids['task']} not found."


# a new email address and the end of someone's work, in one edit


LEAVING = {"deactivated": {"is_active": False}, "made an admin": {"role": Role.ADMIN}}


def leave(ids: Ids, how: str) -> Callable[[Session, Ids, FrozenClock], object]:
    """Asha gets another address and, in the same edit, stops holding work."""
    change = UserUpdate(email=f"new-{uuid4().hex[:8]}@example.com", **LEAVING[how])
    return lambda session, ids, clock: people_service(session, clock).update(
        session.get_one(User, ids["admin"]), ids["asha"], change
    )


@pytest.mark.parametrize("how", LEAVING)
def test_a_new_address_and_leaving_never_deadlock_with_a_change_to_their_task(
    engine: Engine, ids: Ids, clock: FrozenClock, how: str
) -> None:
    """Completing the task has told Asha, a row that refers to her, and has yet to save the task.
    A changed email waits for such rows: were her tasks locked by then, neither could go on."""
    with production_session(engine) as completing:
        tasks = TaskService(completing, clock, get_settings())
        admin = completing.get_one(User, ids["admin"])
        tasks.project_for_change(ids["project"], places=True)
        task = tasks.get_visible(admin, ids["task"])
        tasks._apply(admin, task, {"status": TaskStatus.COMPLETED})
        threads, outcomes = in_background(engine, ids, clock, {"leave": leave(ids, how)})
        completing.commit()
        threads["leave"].join(timeout=10)

    assert outcomes == {"leave": "ok"}
    assert stored(engine, ids["issue"]) == (OPEN, None)


@pytest.mark.parametrize("change", ["their own move", "an admin's move", "their own edit"])
@pytest.mark.parametrize("how", LEAVING)
def test_a_new_address_and_leaving_never_deadlock_with_a_change_to_their_issue(
    engine: Engine, ids: Ids, clock: FrozenClock, how: str, change: str
) -> None:
    """The change is waiting for the issue when Asha's edit starts. It will write rows that refer
    to her, so it holds her before the issue: her edit then waits, holding none of her issues."""

    def alter(session: Session, ids: Ids, clock: FrozenClock) -> object:
        issues = service(session, clock)
        actor = session.get_one(User, ids["admin" if change == "an admin's move" else "asha"])
        if change == "their own edit":
            return issues.update(actor, ids["issue"], IssueUpdate(title="Reworded"))
        return issues.change_status(actor, ids["issue"], IN_PROGRESS)

    with production_session(engine) as editing:
        IssueRepository(editing).get_for_change(ids["issue"])
        actions = {"change": alter, "leave": leave(ids, how)}
        threads, outcomes = in_background(engine, ids, clock, actions)
        editing.rollback()
        for thread in threads.values():
            thread.join(timeout=10)

    assert outcomes == {"change": "ok", "leave": "ok"}
    assert stored(engine, ids["issue"])[1] is None
