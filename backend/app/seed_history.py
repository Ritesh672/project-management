"""What people did on the sample projects: comments, issues, notifications, two
attachments and an archived project.

`python -m app.cli seed-sample` calls it for the projects it just added. It goes through the app's
own services, as the demo people would have done it, each step at its own time in the past. Two
things don't: the tasks themselves, which `app/seed.py` writes straight to their table, and the
times an issue was made and last changed, which the database would set to now.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import BinaryIO

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.storage import FileStorage
from app.models import Issue, Notification, Project, Task, User
from app.models.enums import IssueSeverity, IssueStatus, NotificationKind, TaskStatus
from app.schemas.comments import CommentCreate
from app.schemas.issues import IssueCreate, IssueUpdate
from app.seed import ARCHIVED_PROJECT, ASHA, DEMO_PEOPLE, MEERA, RAVI
from app.seed_files import checklist_pdf, landing_page_png
from app.services.attachments import AttachmentService
from app.services.comments import CommentService, Subject
from app.services.inbox import InboxService
from app.services.issues import IssueService
from app.services.projects import ProjectService

WEBSITE, BETA = "Website relaunch", "Mobile app beta"
READ_UNTIL = 1.5  # days ago everyone last opened their notifications: later ones are unread


@dataclass(frozen=True)
class Said:
    """A comment; `ago` is in days, here and below."""

    ago: float
    by: str
    body: str


@dataclass(frozen=True)
class SampleIssue:
    title: str
    description: str
    severity: IssueSeverity
    raised: float
    by: str
    task: str | None = None
    given_to: str | None = None  # by the manager, soon after it was raised
    moves: tuple[tuple[float, str, IssueStatus], ...] = ()
    comments: tuple[Said, ...] = ()


SAMPLE_COMMENTS = (
    # project, task, comment
    (
        WEBSITE,
        "Fix password reset email",
        Said(2, ASHA, "@Meera Rao I can't finish this without the provider's API keys."),
    ),
    (
        WEBSITE,
        "Fix password reset email",
        Said(1.9, MEERA, "I've asked them again. @Asha Rao I'll tell you when they answer."),
    ),
    (
        BETA,
        "Fix the crash on sign-in",
        Said(1, ASHA, "Fixed, and tested on two phones. @Meera Rao it's ready to review."),
    ),
)

# On "Website relaunch", one for each status and one that came back, oldest first
SAMPLE_ISSUES = (
    SampleIssue(
        "Sign-in shows a blank page after a wrong password",
        "Type a wrong password twice. The second time the page is empty until it is reloaded.",
        IssueSeverity.HIGH,
        5,
        RAVI,
        task="Build the login API",
        given_to=ASHA,
        moves=((4, ASHA, IssueStatus.IN_PROGRESS), (2, ASHA, IssueStatus.RESOLVED)),
    ),
    SampleIssue(
        "Old blog links lead to a page not found",
        "Links from other sites still use the old addresses.",
        IssueSeverity.HIGH,
        4,
        MEERA,
        task="Migrate the blog",
        given_to=RAVI,
        moves=(
            (3, RAVI, IssueStatus.RESOLVED),
            (2, MEERA, IssueStatus.OPEN),
            (1.9, RAVI, IssueStatus.RESOLVED),
            (1, MEERA, IssueStatus.CLOSED),
        ),
        comments=(Said(2.1, MEERA, "@Ravi Kumar the oldest posts still fail."),),
    ),
    SampleIssue(
        "Hero image is blurry on phones",
        "It is sharp on a laptop.",
        IssueSeverity.MEDIUM,
        3,
        ASHA,
        task="Design the landing page",
        given_to=RAVI,
        moves=((2, RAVI, IssueStatus.IN_PROGRESS),),
    ),
    SampleIssue(
        "Password reset emails never arrive",
        "Ask for a reset link on the sign-in page: no email comes, not even in the spam folder.",
        IssueSeverity.CRITICAL,
        0.25,  # six hours: an alert not emailed within a day of this never is
        RAVI,
        task="Fix password reset email",
        given_to=ASHA,
        comments=(Said(0.12, RAVI, "@Asha Rao two more customers asked about this."),),
    ),
    SampleIssue(
        "Cookie notice covers the sign-up button",
        "Only on small screens, until the notice is closed.",
        IssueSeverity.LOW,
        0.1,
        ASHA,
    ),
)


class PastClock(Clock):
    """A clock stopped at one moment, for a service that acts as if it were then."""

    def __init__(self, at: datetime, clock: Clock) -> None:
        self.timezone = clock.timezone
        self._at = at

    def now(self) -> datetime:
        """The moment it stopped at."""
        return self._at


def archive_sample(session: Session, clock: Clock, added: list[str]) -> bool:
    """Complete and archive the finished sample project if it was just added."""
    if ARCHIVED_PROJECT not in added:
        return False
    project = session.scalars(select(Project).where(Project.name == ARCHIVED_PROJECT)).one()
    manager = project.manager
    ended = clock.now() - timedelta(days=(clock.today() - project.deadline).days)
    ProjectService(session, PastClock(ended, clock)).complete(manager, project.id)
    ProjectService(session, PastClock(ended + timedelta(days=7), clock)).archive(
        manager, project.id
    )
    return True


class SeedStorage(FileStorage):
    """The uploads folder, remembering what was stored: a rollback doesn't delete files."""

    def __init__(self, storage: FileStorage) -> None:
        super().__init__(storage.root)
        self.storage = storage
        self.stored: list[str] = []

    def write(self, key: str, source: BinaryIO, *, at_most: int) -> int:
        """Store it, and remember it."""
        self.stored.append(key)
        return self.storage.write(key, source, at_most=at_most)

    def undo(self) -> None:
        """Delete everything that was stored."""
        self.remove(*self.stored)


def history_obstacle(session: Session, added: list[str]) -> str | None:
    """Why the history can't be added, or None. It needs both projects it is about to be new, and
    the demo people as they were made, or they couldn't have done their part."""
    if not {WEBSITE, BETA} <= set(added):
        return (
            f'they come only with a new "{WEBSITE}" and "{BETA}", and older ones are here. '
            "To get them, delete those two projects and run this again"
        )
    people = _demo_people(session)
    if not all(people[p.email].is_active and people[p.email].role == p.role for p in DEMO_PEOPLE):
        return "a demo person was deactivated or changed role"
    return None


def has_history(session: Session) -> bool:
    """Whether an earlier run added it (issues are never deleted on their own)."""
    titles = [sample.title for sample in SAMPLE_ISSUES]
    return session.scalar(select(Issue.id).where(Issue.title.in_(titles)).limit(1)) is not None


def _demo_people(session: Session) -> dict[str, User]:
    emails = [person.email for person in DEMO_PEOPLE]
    return {p.email: p for p in session.scalars(select(User).where(User.email.in_(emails)))}


class SampleHistory:
    """Writes the history of the two projects, just added (`history_obstacle` is None)."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session, self.clock, self.settings = session, clock, settings
        self.people = _demo_people(session)
        rows = session.scalars(
            select(Task).join(Task.project).where(Project.name.in_([WEBSITE, BETA]))
        )
        self.tasks = {(task.project.name, task.title): task for task in rows}

    def write(self) -> int:
        """Add the comments, issues and notifications; how many emails the issues queued."""
        self._ring_for_tasks()
        for project, title, said in SAMPLE_COMMENTS:
            self._comment("task", self.tasks[project, title].id, said)
        for sample in SAMPLE_ISSUES:
            self._issue(sample)
        self._read_older_notifications()
        alerts = Notification.kind == NotificationKind.ISSUE_ALERT
        return self.session.scalar(select(func.count(Notification.id)).where(alerts)) or 0

    def attach(self, storage: FileStorage) -> None:
        """An image on the landing page task and a PDF on its project."""
        sketch, checklist = (
            AttachmentService(self.session, self._at(ago), self.settings, storage)
            for ago in (1.2, 6)
        )
        task = self.tasks[WEBSITE, "Design the landing page"]
        ravi, meera = self.people[RAVI], self.people[MEERA]
        sketch.add(ravi, "task", task.id, "landing-page-sketch.png", landing_page_png())
        checklist.add(meera, "project", task.project_id, "launch-checklist.pdf", checklist_pdf())

    def _at(self, ago: float) -> PastClock:
        return PastClock(self.clock.now() - timedelta(days=ago), self.clock)

    def _ring_for_tasks(self) -> None:
        """The sample tasks are written straight to their tables, so tell people what the app
        would have told them: what they were given, and what went to review."""
        for task in self.tasks.values():
            if task.assignee_id is not None and task.status != TaskStatus.COMPLETED:
                given = InboxService(self.session, PastClock(task.created_at, self.clock))
                given.tasks_assigned(self.people[MEERA], task.project, [task])
        for task in self.tasks.values():
            if task.status == TaskStatus.REVIEW:
                reviewed = InboxService(self.session, self._at(1.1))
                reviewed.status_changed(task.assignee, task, newly_assigned=False)
        self.session.commit()

    def _comment(self, subject: Subject, subject_id: int, said: Said) -> None:
        comments = CommentService(self.session, self._at(said.ago), self.settings)
        comments.add(self.people[said.by], subject, subject_id, CommentCreate(body=said.body))

    def _issue(self, sample: SampleIssue) -> None:
        """Raise it, then what happened to it, in order."""
        about = self.tasks[WEBSITE, sample.task] if sample.task else None
        project = self.tasks[WEBSITE, "Build the login API"].project
        new = IssueCreate(
            title=sample.title,
            description=sample.description,
            severity=sample.severity,
            task_id=about.id if about else None,
        )
        issue = self._issues(sample.raised).create(self.people[sample.by], project.id, new)
        last = sample.raised
        if sample.given_to:
            last = sample.raised - 0.1
            given = IssueUpdate(assignee_id=self.people[sample.given_to].id)
            self._issues(last).update(self.people[MEERA], issue.id, given)
        for ago, by, status in sample.moves:
            last = ago
            self._issues(ago).change_status(self.people[by], issue.id, status)
        for said in sample.comments:
            self._comment("issue", issue.id, said)
        # these two come from the database's clock, which can't be set back
        times = {"created_at": self._at(sample.raised).now(), "updated_at": self._at(last).now()}
        self.session.execute(update(Issue).where(Issue.id == issue.id).values(times))
        self.session.commit()

    def _issues(self, ago: float) -> IssueService:
        return IssueService(self.session, self._at(ago), self.settings)

    def _read_older_notifications(self) -> None:
        then = self._at(READ_UNTIL)
        inbox = InboxService(self.session, then)
        for person in self.people.values():
            for row in inbox.list(person, unread=True, limit=100, offset=0).items:
                if row.created_at <= then.now():
                    inbox.mark_read(person, row.id)
