"""Who hears about an issue: the design's rows "Issue raised or assigned" and "Issue status
changed". The bell always; an email only for a Critical one, checked again before it is sent."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError
from app.mail.render import render
from app.models import Issue, Notification, Project, Task, User, UserNotification
from app.models.enums import (
    IssueSeverity,
    IssueStatus,
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    TaskPriority,
    UserNotificationKind,
)
from app.schemas.issues import IssueCreate, IssueUpdate
from app.schemas.users import UserUpdate
from app.services.issues import IssueService
from app.services.notifications import Composed, NotificationService, is_crucial
from app.services.users import UserService
from tests.factories import make_admin, make_issue, make_project, make_task, make_user
from tests.fakes import FrozenClock

MAIL = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
    app_base_url="https://taskflow.lab",
)
NO_MAIL = Settings(_env_file=None)
OPEN, IN_PROGRESS, RESOLVED, CLOSED = IssueStatus
CRITICAL, HIGH, MEDIUM, LOW = IssueSeverity
RAISED = UserNotificationKind.ISSUE_RAISED
ASSIGNED = UserNotificationKind.ISSUE_ASSIGNED
MOVED = UserNotificationKind.ISSUE_STATUS_CHANGED

each_severity = pytest.mark.parametrize("severity", list(IssueSeverity))
email_on_and_off = pytest.mark.parametrize("settings", [MAIL, NO_MAIL], ids=["email-on", "off"])


@pytest.fixture()
def meera(db_session: Session) -> User:
    return make_admin(db_session, name="Meera Rao")


@pytest.fixture()
def lead(db_session: Session) -> User:
    """An admin who doesn't manage the project."""
    return make_admin(db_session, name="Dev Lead")


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi Kumar")


@pytest.fixture()
def site(db_session: Session, meera: User, asha: User, ravi: User) -> Project:
    project = make_project(db_session, manager=meera, name="Website relaunch")
    for person in (asha, ravi):
        make_task(db_session, project=project, assignee=person)
    return project


@pytest.fixture()
def issues(db_session: Session, clock: FrozenClock) -> IssueService:
    return IssueService(db_session, clock, MAIL)


@pytest.fixture()
def compose(db_session: Session, clock: FrozenClock) -> Callable[[User], Composed]:
    """What the sender would make now of a person's queued issue alerts."""

    def _compose(person: User) -> Composed:
        ids = db_session.scalars(
            select(Notification.id).where(
                Notification.recipient_id == person.id,
                Notification.status == NotificationStatus.QUEUED,
            )
        ).all()
        service = NotificationService(db_session, clock, MAIL)
        return service.compose(NotificationKind.ISSUE_ALERT, list(ids))

    return _compose


def bells(db_session: Session) -> list[tuple[int, str, str]]:
    db_session.expire_all()
    rows = db_session.scalars(select(UserNotification).order_by(UserNotification.id))
    return [(row.recipient_id, row.kind, row.text) for row in rows]


def rung(db_session: Session) -> list[tuple[int, str]]:
    return sorted((person_id, kind) for person_id, kind, _ in bells(db_session))


def emailed(db_session: Session) -> list[int]:
    """Who has an alert waiting to be sent."""
    rows = db_session.scalars(
        select(Notification).where(Notification.status == NotificationStatus.QUEUED)
    ).all()
    assert {row.kind for row in rows} <= {NotificationKind.ISSUE_ALERT}
    return sorted(row.recipient_id for row in rows)


def outcomes(db_session: Session) -> list[tuple[str, str | None]]:
    db_session.expire_all()
    rows = db_session.scalars(select(Notification).order_by(Notification.id))
    return [(row.status, row.error) for row in rows]


def test_only_critical_is_crucial() -> None:
    assert [s for s in IssueSeverity if is_crucial(Issue(severity=s))] == [CRITICAL]
    assert is_crucial(Task(priority=TaskPriority.HIGH))


# raised


@each_severity
@email_on_and_off
def test_raised_tells_the_manager_and_the_assignee(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    meera: User,
    lead: User,
    ravi: User,
    severity: IssueSeverity,
    settings: Settings,
) -> None:
    issue = IssueService(db_session, clock, settings).create(
        lead, site.id, IssueCreate(title="Outage", severity=severity, assignee_id=ravi.id)
    )

    a_what = f"a {severity.value.capitalize()} issue"
    assert sorted(bells(db_session)) == sorted(
        [
            (meera.id, RAISED, f'Dev Lead raised {a_what} in Website relaunch: "Outage"'),
            (
                ravi.id,
                RAISED,
                f'Dev Lead raised {a_what} in Website relaunch and assigned it to you: "Outage"',
            ),
        ]
    )
    row = db_session.scalars(select(UserNotification)).first()
    assert (row.actor_id, row.project_id, row.issue_id) == (lead.id, site.id, issue.id)
    crucial = settings is MAIL and severity == CRITICAL
    assert emailed(db_session) == (sorted([meera.id, ravi.id]) if crucial else [])


def test_raising_never_tells_the_one_who_did(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User
) -> None:
    issues.create(meera, site.id, IssueCreate(title="Outage", severity=CRITICAL))
    assert (rung(db_session), emailed(db_session)) == ([], [])

    issues.create(asha, site.id, IssueCreate(title="Outage", severity=CRITICAL))
    assert (rung(db_session), emailed(db_session)) == ([(meera.id, RAISED)], [meera.id])


# assigned


@each_severity
@email_on_and_off
def test_assigned_tells_only_the_new_assignee(
    db_session: Session,
    clock: FrozenClock,
    site: Project,
    meera: User,
    lead: User,
    asha: User,
    ravi: User,
    severity: IssueSeverity,
    settings: Settings,
) -> None:
    issue = make_issue(
        db_session, project=site, reporter=asha, assignee=asha, title="Outage", severity=severity
    )

    IssueService(db_session, clock, settings).update(
        lead, issue.id, IssueUpdate(assignee_id=ravi.id)
    )

    text = 'Dev Lead assigned you the issue "Outage" in Website relaunch'
    assert bells(db_session) == [(ravi.id, ASSIGNED, text)]
    crucial = settings is MAIL and severity == CRITICAL
    assert emailed(db_session) == ([ravi.id] if crucial else [])


def test_unassigning_or_other_edits_tell_nobody(
    db_session: Session, issues: IssueService, site: Project, lead: User, asha: User, ravi: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=ravi, severity=CRITICAL)

    issues.update(lead, issue.id, IssueUpdate(title="Reworded", assignee_id=ravi.id))
    issues.update(lead, issue.id, IssueUpdate(severity=HIGH))
    issues.update(lead, issue.id, IssueUpdate(assignee_id=None))

    assert (rung(db_session), emailed(db_session)) == ([], [])


def test_deactivating_someone_tells_nobody_about_their_issues(
    db_session: Session, clock: FrozenClock, site: Project, meera: User, lead: User, ravi: User
) -> None:
    make_issue(db_session, project=site, reporter=meera, assignee=ravi, severity=CRITICAL)

    UserService(db_session, clock, MAIL).update(lead, ravi.id, UserUpdate(is_active=False))

    assert (rung(db_session), emailed(db_session)) == ([], [])


# raised to Critical later: as a blocked task raised to High


def test_becoming_critical_emails_without_a_second_bell(
    db_session: Session,
    issues: IssueService,
    site: Project,
    meera: User,
    lead: User,
    asha: User,
    ravi: User,
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=ravi, severity=HIGH)

    issues.update(lead, issue.id, IssueUpdate(severity=CRITICAL))
    issues.update(lead, issue.id, IssueUpdate(severity=CRITICAL, title="Still critical"))

    assert rung(db_session) == []
    assert emailed(db_session) == sorted([meera.id, ravi.id])


def test_the_manager_who_makes_it_critical_isnt_emailed(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User, ravi: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=ravi)

    issues.update(meera, issue.id, IssueUpdate(severity=CRITICAL))

    assert emailed(db_session) == [ravi.id]


def test_assigned_and_made_critical_at_once_is_one_bell_and_one_email_each(
    db_session: Session,
    issues: IssueService,
    site: Project,
    meera: User,
    lead: User,
    asha: User,
    ravi: User,
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha)

    issues.update(lead, issue.id, IssueUpdate(severity=CRITICAL, assignee_id=ravi.id))

    assert rung(db_session) == [(ravi.id, ASSIGNED)]
    assert emailed(db_session) == sorted([meera.id, ravi.id])


@pytest.mark.parametrize("status", [RESOLVED, CLOSED])
def test_a_finished_issue_emails_nobody_and_neither_does_reopening_it(
    db_session: Session,
    issues: IssueService,
    site: Project,
    lead: User,
    asha: User,
    ravi: User,
    status: IssueStatus,
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, assignee=asha, status=status)

    issues.update(lead, issue.id, IssueUpdate(severity=CRITICAL, assignee_id=ravi.id))
    issues.change_status(lead, issue.id, OPEN)

    assert emailed(db_session) == []
    assert (ravi.id, ASSIGNED) in rung(db_session)


def test_critical_on_and_off_again_leaves_one_email_waiting(
    db_session: Session, issues: IssueService, site: Project, meera: User, asha: User
) -> None:
    lead = make_admin(db_session)
    issue = make_issue(db_session, project=site, reporter=asha)

    for severity in (CRITICAL, LOW, CRITICAL):
        issues.update(lead, issue.id, IssueUpdate(severity=severity))

    assert emailed(db_session) == [meera.id]
    assert outcomes(db_session)[0] == ("skipped", "A newer alert replaced it.")


@pytest.mark.parametrize("state", [ProjectStatus.PAUSED, ProjectStatus.COMPLETED])
def test_in_a_project_on_hold_it_rings_but_never_emails(
    db_session: Session,
    issues: IssueService,
    site: Project,
    meera: User,
    lead: User,
    ravi: User,
    state: ProjectStatus,
) -> None:
    site.status = state
    site.paused_at = datetime(2027, 1, 10, tzinfo=UTC) if state == ProjectStatus.PAUSED else None
    db_session.flush()

    new = IssueCreate(title="Outage", severity=CRITICAL, assignee_id=ravi.id)
    issues.create(lead, site.id, new)

    assert rung(db_session) == sorted([(meera.id, RAISED), (ravi.id, RAISED)])
    assert emailed(db_session) == []


# status changed


@each_severity
def test_a_move_tells_the_reporter_and_the_assignee_and_never_emails(
    db_session: Session,
    issues: IssueService,
    site: Project,
    lead: User,
    asha: User,
    ravi: User,
    severity: IssueSeverity,
) -> None:
    issue = make_issue(
        db_session, project=site, reporter=asha, assignee=ravi, title="Outage", severity=severity
    )

    issues.change_status(lead, issue.id, IN_PROGRESS)

    text = 'Dev Lead moved the issue "Outage" in Website relaunch to In progress'
    assert bells(db_session) == [(person, MOVED, text) for person in sorted([asha.id, ravi.id])]
    assert emailed(db_session) == []


def test_a_move_isnt_told_to_the_mover_nor_twice_to_someone_who_is_both(
    db_session: Session, issues: IssueService, site: Project, lead: User, asha: User, ravi: User
) -> None:
    shared = make_issue(db_session, project=site, reporter=asha, assignee=ravi)
    own = make_issue(db_session, project=site, reporter=asha, assignee=asha)

    issues.change_status(ravi, shared.id, RESOLVED)
    issues.change_status(asha, own.id, RESOLVED)
    assert rung(db_session) == [(asha.id, MOVED)]

    issues.change_status(lead, own.id, CLOSED)
    assert rung(db_session) == [(asha.id, MOVED), (asha.id, MOVED)]


def test_a_refused_move_tells_nobody(
    db_session: Session, issues: IssueService, site: Project, lead: User, asha: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=asha, status=CLOSED)

    with pytest.raises(ConflictError):
        issues.change_status(lead, issue.id, RESOLVED)

    assert rung(db_session) == []


def test_someone_who_can_no_longer_open_the_issue_hears_nothing_more_about_it(
    db_session: Session,
    issues: IssueService,
    site: Project,
    meera: User,
    lead: User,
    asha: User,
    ravi: User,
) -> None:
    """Their last task there went to someone else, so the link would lead to "not found"."""
    issue = make_issue(db_session, project=site, reporter=asha, assignee=ravi)
    for task in db_session.scalars(select(Task).where(Task.project_id == site.id)):
        task.assignee_id = None
    db_session.flush()

    issues.change_status(lead, issue.id, IN_PROGRESS)
    issues.update(lead, issue.id, IssueUpdate(severity=CRITICAL))

    assert (rung(db_session), emailed(db_session)) == ([], [meera.id])


def test_an_admin_who_reported_it_is_told_without_being_a_member(
    db_session: Session, issues: IssueService, site: Project, meera: User, lead: User
) -> None:
    issue = make_issue(db_session, project=site, reporter=lead)

    issues.change_status(meera, issue.id, RESOLVED)

    assert rung(db_session) == [(lead.id, MOVED)]


def test_the_longest_names_and_titles_fit(db_session: Session, clock: FrozenClock) -> None:
    manager = make_admin(db_session, name="M" * 100)
    lead = make_admin(db_session, name="L" * 100)
    person = make_user(db_session, name="P" * 100)
    project = make_project(db_session, manager=manager, name="W" * 120)
    task = make_task(db_session, project=project, assignee=person, title="K" * 200)
    issues = IssueService(db_session, clock, NO_MAIL)

    issue = issues.create(
        lead,
        project.id,
        IssueCreate(title="T" * 200, severity=CRITICAL, assignee_id=person.id, task_id=task.id),
    )
    issues.update(lead, issue.id, IssueUpdate(task_id=None, assignee_id=None))
    issues.change_status(manager, issue.id, IN_PROGRESS)

    assert len(bells(db_session)) == 3


# just before sending


def alert(
    issues: IssueService, site: Project, lead: User, ravi: User, title: str = "Outage"
) -> int:
    """A Critical issue raised and given to Ravi: an email each for Meera and Ravi."""
    new = IssueCreate(title=title, severity=CRITICAL, assignee_id=ravi.id)
    return issues.create(lead, site.id, new).id


def test_the_email_says_what_who_and_where(
    issues: IssueService,
    clock: FrozenClock,
    compose: Callable[[User], Composed],
    site: Project,
    meera: User,
    lead: User,
    ravi: User,
) -> None:
    issue_id = alert(issues, site, lead, ravi, title="Tom's <login> & co")

    for person, has_it in ((meera, "Ravi Kumar has it."), (ravi, "You have it.")):
        composed = compose(person)
        assert composed.email is not None
        message = render(composed.email, MAIL, clock.now())
        assert message["Subject"] == "Critical issue: Tom's <login> & co"
        plain = message.get_body(("plain",)).get_content()
        html = message.get_body(("html",)).get_content()
        assert "Tom's <login> & co" in plain and "&lt;login&gt; &amp; co" in html
        for part in (plain, html):
            assert f"Raised by Dev Lead. {has_it}" in part
            assert f"https://taskflow.lab/issues/{issue_id}" in part


def test_alerts_of_one_pass_share_an_email(
    issues: IssueService,
    clock: FrozenClock,
    compose: Callable[[User], Composed],
    site: Project,
    meera: User,
    asha: User,
) -> None:
    for title in ("Outage", "Data loss"):
        issues.create(asha, site.id, IssueCreate(title=title, severity=CRITICAL))

    email = compose(meera).email

    assert email is not None and len(email.row_ids) == 2
    message = render(email, MAIL, clock.now())
    assert message["Subject"] == "2 critical issues need you"
    plain = message.get_body(("plain",)).get_content()
    assert "Outage" in plain and "Data loss" in plain and "Nobody has it yet." in plain


@pytest.mark.parametrize(
    ("meanwhile", "told", "reason"),
    [
        ("lowered", [], "The issue is no longer Critical."),
        ("resolved", [], "The issue is resolved or closed."),
        ("paused", [], "The project is paused, completed or archived."),
        ("archived", [], "The project is paused, completed or archived."),
        ("deleted", [], "The issue was deleted."),
        ("reassigned", ["meera"], "The issue is no longer theirs."),
        ("not a member", ["meera"], "The issue is no longer theirs."),
        ("handed over", ["ravi"], "The issue is no longer theirs."),
        ("deactivated", ["meera"], "The person was deactivated."),
    ],
)
def test_what_changed_meanwhile_is_checked_before_sending(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    compose: Callable[[User], Composed],
    site: Project,
    meera: User,
    lead: User,
    ravi: User,
    meanwhile: str,
    told: list[str],
    reason: str,
) -> None:
    issue = db_session.get_one(Issue, alert(issues, site, lead, ravi))
    if meanwhile == "lowered":
        issue.severity = HIGH
    elif meanwhile == "resolved":
        issue.status, issue.resolved_at = RESOLVED, clock.now()
    elif meanwhile == "paused":
        site.status, site.paused_at = ProjectStatus.PAUSED, clock.now()
    elif meanwhile == "archived":
        site.archived_at, site.archived_by_id = clock.now(), lead.id
    elif meanwhile == "deleted":
        db_session.delete(issue)
    elif meanwhile == "reassigned":
        issue.assignee_id = None
    elif meanwhile == "not a member":
        for task in db_session.scalars(select(Task).where(Task.assignee_id == ravi.id)):
            task.assignee_id = None
    elif meanwhile == "handed over":
        site.manager_id = lead.id
    else:
        ravi.is_active = False
    db_session.flush()
    db_session.expire_all()

    sent = [name for name, who in (("meera", meera), ("ravi", ravi)) if compose(who).email]

    assert sent == told
    ended = [error for status, error in outcomes(db_session) if status == "skipped"]
    assert ended == [reason] * (2 - len(told))


def test_an_alert_not_sent_within_a_day_fails(
    db_session: Session,
    clock: FrozenClock,
    issues: IssueService,
    compose: Callable[[User], Composed],
    site: Project,
    meera: User,
    asha: User,
) -> None:
    issues.create(asha, site.id, IssueCreate(title="Outage", severity=CRITICAL))
    clock.advance(hours=25)

    assert compose(meera).email is None
    [(status, error)] = outcomes(db_session)
    assert status == "failed" and error.startswith("Not sent within a day")


def test_a_change_that_fails_to_save_tells_nobody(
    db_session: Session,
    issues: IssueService,
    site: Project,
    asha: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken() -> None:
        raise RuntimeError("database went away")

    db_session.commit()
    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", broken)
        with pytest.raises(RuntimeError):
            issues.create(asha, site.id, IssueCreate(title="Outage", severity=CRITICAL))
    db_session.rollback()

    assert (rung(db_session), emailed(db_session)) == ([], [])
    assert db_session.scalars(select(Issue)).all() == []
