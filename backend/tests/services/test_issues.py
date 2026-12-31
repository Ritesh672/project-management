"""Issue rules: the status table, one event per change, and who may hold an unfinished issue."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BusinessRuleError, ConflictError
from app.core.storage import FileStorage
from app.models import Issue, IssueEvent, Project, Task, User
from app.models.enums import IssueEventKind, IssueSeverity, IssueStatus, Role, TaskStatus
from app.schemas.issues import IssueCreate, IssueUpdate
from app.schemas.users import UserUpdate
from app.services.issues import NEXT_STATUSES, IssueService
from app.services.projects import ProjectService
from app.services.tasks import TaskService
from app.services.users import UserService
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock

OPEN, IN_PROGRESS, RESOLVED, CLOSED = IssueStatus
Kind = IssueEventKind
# The design's table, written out again: the service's own copy is what is being tested.
ALLOWED = {
    (OPEN, IN_PROGRESS),
    (OPEN, RESOLVED),
    (OPEN, CLOSED),
    (IN_PROGRESS, OPEN),
    (IN_PROGRESS, RESOLVED),
    (IN_PROGRESS, CLOSED),
    (RESOLVED, CLOSED),
    (RESOLVED, OPEN),
    (CLOSED, OPEN),
}
EVERY_MOVE = [(before, after) for before in IssueStatus for after in IssueStatus]
EARLIER = datetime(2027, 1, 10, tzinfo=UTC)  # when make_issue resolved or closed it


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi Kumar")


@pytest.fixture()
def site(db_session: Session, meera: User, asha: User, ravi: User) -> Project:
    """A project both employees have a task in."""
    project = make_project(db_session, manager=meera, name="Website relaunch")
    make_task(db_session, project=project, assignee=asha, title="Login page")
    make_task(db_session, project=project, assignee=ravi, title="Pricing page")
    return project


@pytest.fixture()
def issues(db_session: Session, clock: FrozenClock) -> IssueService:
    return IssueService(db_session, clock, get_settings())


def events(db_session: Session, issue_id: int) -> list[tuple[Kind, str | None, str | None]]:
    db_session.expire_all()
    rows = db_session.scalars(
        select(IssueEvent).where(IssueEvent.issue_id == issue_id).order_by(IssueEvent.id)
    )
    return [(row.kind, row.from_value, row.to_value) for row in rows]


def deactivate(db_session: Session, clock: FrozenClock, acting: User, person: User) -> None:
    UserService(db_session, clock, get_settings()).update(
        acting, person.id, UserUpdate(is_active=False)
    )


# the status table


def test_the_table_is_the_designs() -> None:
    assert {(a, b) for a, nexts in NEXT_STATUSES.items() for b in nexts} == ALLOWED


@pytest.mark.parametrize(("before", "after"), EVERY_MOVE)
def test_every_allowed_and_refused_move(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    site: Project,
    meera: User,
    asha: User,
    before: IssueStatus,
    after: IssueStatus,
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha, status=before)
    before_times = (issue.resolved_at, issue.closed_at)

    if (before, after) not in ALLOWED:
        with pytest.raises(ConflictError):
            issues.change_status(meera, issue.id, after)
        db_session.expire_all()
        assert (issue.status, issue.resolved_at, issue.closed_at) == (before, *before_times)
        assert events(db_session, issue.id) == []
        return

    read = issues.change_status(meera, issue.id, after)

    now = clock.now()
    assert read.status == after
    assert (read.resolved_at, read.closed_at) == {
        OPEN: (None, None),
        IN_PROGRESS: (None, None),
        RESOLVED: (now, None),
        CLOSED: (EARLIER if before == RESOLVED else None, now),
    }[after]
    reopened = before in (RESOLVED, CLOSED) and after == OPEN
    kind = Kind.REOPENED if reopened else Kind.STATUS_CHANGED
    assert events(db_session, issue.id) == [(kind, before, after)]
    assert read.next_statuses == list(NEXT_STATUSES[after])


def test_a_refused_move_says_what_is_allowed(
    db_session: Session, issues: IssueService, site: Project, meera: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=meera, status=RESOLVED)

    with pytest.raises(ConflictError, match="This issue is Resolved: it can move to Closed, Open"):
        issues.change_status(meera, issue.id, IN_PROGRESS)
    with pytest.raises(ConflictError, match="This issue is already Resolved"):
        issues.change_status(meera, issue.id, RESOLVED)


def test_a_whole_life_leaves_a_full_trail(
    db_session: Session, clock: FrozenClock, issues: IssueService, site: Project, meera: User
) -> None:
    issue = issues.create(meera, site.id, IssueCreate(title="Broken"))
    for status in (IN_PROGRESS, RESOLVED, CLOSED, OPEN, RESOLVED, OPEN):
        clock.advance(hours=1)
        read = issues.change_status(meera, issue.id, status)

    assert (read.resolved_at, read.closed_at) == (None, None)
    assert [kind for kind, _, _ in events(db_session, issue.id)] == [
        Kind.CREATED,
        Kind.STATUS_CHANGED,
        Kind.STATUS_CHANGED,
        Kind.STATUS_CHANGED,
        Kind.REOPENED,
        Kind.STATUS_CHANGED,
        Kind.REOPENED,
    ]


# one event per change


def test_raising_writes_one_event_whatever_it_sets(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User
) -> None:
    task = db_session.scalars(select(Task).where(Task.assignee_id == asha.id)).one()

    issue = issues.create(
        meera,
        site.id,
        IssueCreate(title="Broken", assignee_id=asha.id, task_id=task.id, severity="critical"),
    )

    assert events(db_session, issue.id) == [(Kind.CREATED, None, None)]
    assert (issue.reporter.id, issue.status, issue.severity) == (meera.id, OPEN, "critical")


def test_each_change_of_an_edit_is_one_event_with_words_a_person_can_read(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User, ravi: User
) -> None:
    login, pricing = db_session.scalars(select(Task).order_by(Task.id))
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha, task=login)

    issues.update(
        meera,
        issue.id,
        IssueUpdate(
            title="Sign-in fails",
            description="On every Safari",
            task_id=pricing.id,
            severity=IssueSeverity.HIGH,
            assignee_id=ravi.id,
        ),
    )
    issues.update(meera, issue.id, IssueUpdate(task_id=None, assignee_id=None))

    assert events(db_session, issue.id) == [
        (Kind.EDITED, None, None),
        (Kind.LINKED, "Login page", "Pricing page"),
        (Kind.SEVERITY_CHANGED, "medium", "high"),
        (Kind.ASSIGNED, "Asha Rao", "Ravi Kumar"),
        (Kind.LINKED, "Pricing page", None),
        (Kind.ASSIGNED, "Ravi Kumar", None),
    ]


def test_saving_the_same_values_writes_nothing(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha)

    same = IssueUpdate(title=issue.title, description="", severity="medium", assignee_id=asha.id)
    issues.update(meera, issue.id, same)
    issues.update(meera, issue.id, IssueUpdate())

    assert events(db_session, issue.id) == []


# who may hold an issue


@pytest.mark.parametrize("who", ["admin", "inactive", "outsider", "missing"])
def test_the_assignee_must_be_an_active_employee_of_the_project(
    db_session: Session, issues: IssueService, site: Project, meera: User, who: str
) -> None:
    """An outsider could not open what they were given."""
    person_id = {
        "admin": lambda: make_admin(db_session).id,
        "inactive": lambda: make_user(db_session, active=False).id,
        "outsider": lambda: make_user(db_session).id,
        "missing": lambda: 999_999,
    }[who]()
    if who == "inactive":
        make_task(
            db_session,
            project=site,
            assignee=db_session.get(User, person_id),
            status=TaskStatus.COMPLETED,
        )
    issue = make_issue(db_session, project=site, reporter=meera)

    with pytest.raises(BusinessRuleError) as raised:
        issues.create(meera, site.id, IssueCreate(title="Broken", assignee_id=person_id))
    assert raised.value.details[0]["field"] == "assignee_id"
    with pytest.raises(BusinessRuleError):
        issues.update(meera, issue.id, IssueUpdate(assignee_id=person_id))
    assert events(db_session, issue.id) == []


@pytest.mark.parametrize("change", ["deactivated", "made an admin"])
def test_someone_who_leaves_or_becomes_an_admin_gives_back_their_unfinished_issues(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    site: Project,
    meera: User,
    asha: User,
    ravi: User,
    change: str,
) -> None:
    """The same rule as for their tasks: finished ones keep who dealt with them."""
    theirs = {
        status: make_issue(db_session, project=site, reporter=asha, assignee=asha, status=status)
        for status in IssueStatus
    }
    ravis = make_issue(db_session, project=site, reporter=asha, assignee=ravi)
    data = UserUpdate(is_active=False) if change == "deactivated" else UserUpdate(role=Role.ADMIN)

    UserService(db_session, clock, get_settings()).update(meera, asha.id, data)

    db_session.expire_all()
    assert {status: issue.assignee_id for status, issue in theirs.items()} == {
        OPEN: None,
        IN_PROGRESS: None,
        RESOLVED: asha.id,
        CLOSED: asha.id,
    }
    assert ravis.assignee_id == ravi.id
    assert {issue.reporter_id for issue in theirs.values()} == {asha.id}
    for status, issue in theirs.items():
        gone = [(Kind.ASSIGNED, "Asha Rao", None)] if status in (OPEN, IN_PROGRESS) else []
        assert events(db_session, issue.id) == gone
    actors = set(db_session.scalars(select(IssueEvent.actor_id)))
    assert actors == {meera.id}


def test_other_edits_of_a_person_leave_their_issues_alone(
    db_session: Session, clock: FrozenClock, site: Project, meera: User, asha: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha)

    UserService(db_session, clock, get_settings()).update(
        meera, asha.id, UserUpdate(name="Asha R", weekly_capacity_hours=20)
    )

    db_session.expire_all()
    assert issue.assignee_id == asha.id


@pytest.mark.parametrize("why", ["left", "not in the project any more"])
@pytest.mark.parametrize("before", [RESOLVED, CLOSED])
def test_a_reopened_issue_of_someone_who_cant_hold_it_goes_back_to_nobody(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    site: Project,
    meera: User,
    asha: User,
    ravi: User,
    before: IssueStatus,
    why: str,
) -> None:
    issue = make_issue(db_session, project=site, reporter=ravi, assignee=asha, status=before)
    if why == "left":
        deactivate(db_session, clock, meera, asha)
    else:
        for task in db_session.scalars(select(Task).where(Task.assignee_id == asha.id)):
            task.assignee_id = ravi.id
        db_session.flush()

    read = issues.change_status(meera, issue.id, OPEN)

    assert read.assignee is None
    assert events(db_session, issue.id) == [
        (Kind.REOPENED, before, OPEN),
        (Kind.ASSIGNED, "Asha Rao", None),
    ]


def test_a_finished_issue_keeps_its_person_through_other_edits_after_they_leave(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    site: Project,
    meera: User,
    asha: User,
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha, status=RESOLVED)
    deactivate(db_session, clock, meera, asha)

    read = issues.update(meera, issue.id, IssueUpdate(title="Fixed", assignee_id=asha.id))
    closed = issues.change_status(meera, issue.id, CLOSED)

    assert (read.title, read.assignee.id, closed.assignee.id) == ("Fixed", asha.id, asha.id)


# what goes when something else is deleted


def test_deleting_the_linked_task_keeps_the_issue_and_deleting_the_project_takes_it(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    issues: IssueService,
    site: Project,
    meera: User,
    asha: User,
) -> None:
    task = make_task(db_session, project=site, assignee=asha, title="Old form")
    issue = make_issue(db_session, project=site, reporter=asha)
    issues.update(meera, issue.id, IssueUpdate(task_id=task.id))

    TaskService(db_session, clock, get_settings()).delete(task.id, storage)
    db_session.expire_all()

    assert issues.get(meera, issue.id).task is None
    assert events(db_session, issue.id) == [(Kind.LINKED, None, "Old form")]  # still says which
    ProjectService(db_session, clock).delete(site.id, storage)
    db_session.expire_all()
    assert db_session.scalars(select(Issue)).all() == []
    assert db_session.scalars(select(IssueEvent)).all() == []
