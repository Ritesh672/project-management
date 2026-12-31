"""The in-app inbox: who the bell rings for, what it says, and reading it.

Services call the first half in the same transaction as the change they make (the caller
commits), so a change that is rolled back tells nobody. Two rules hold for every event, in `_ring`:
nobody is told of their own action, and inactive people are told nothing. Emails are a separate
matter: `app/services/notifications.py`.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import NotFoundError
from app.models import Issue, Project, Task, User
from app.models.enums import IssueStatus, TaskStatus, UserNotificationKind
from app.repositories.user_notifications import UserNotificationRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page
from app.schemas.notifications import NotificationRead, UnreadCount

STATUS_WORDS = {  # as the app's screens write them
    TaskStatus.TODO: "Todo",
    TaskStatus.IN_PROGRESS: "In progress",
    TaskStatus.REVIEW: "Review",
    TaskStatus.COMPLETED: "Completed",
}
ISSUE_STATUS_WORDS = {
    IssueStatus.OPEN: "Open",
    IssueStatus.IN_PROGRESS: "In progress",
    IssueStatus.RESOLVED: "Resolved",
    IssueStatus.CLOSED: "Closed",
}


@dataclass(frozen=True)
class Bell:
    """One thing to tell one person."""

    recipient_id: int
    kind: UserNotificationKind
    text: str
    project_id: int
    task_id: int | None = None
    issue_id: int | None = None
    dedupe_key: str | None = None


class InboxService:
    """Writes the rows behind the bell, and reads a person's own."""

    def __init__(self, session: Session, clock: Clock) -> None:
        self.session = session
        self.clock = clock
        self.inbox = UserNotificationRepository(session)
        self.users = UserRepository(session)

    # telling people (the caller commits)

    def tasks_assigned(self, actor: User, project: Project, tasks: Iterable[Task]) -> None:
        """Tell each assignee once: the task's title for one task, else how many they got."""
        theirs: dict[int, list[Task]] = defaultdict(list)
        for task in tasks:
            if task.assignee_id is not None:
                theirs[task.assignee_id].append(task)
        bells = []
        for person_id, given in theirs.items():
            single = given[0] if len(given) == 1 else None
            what = f'"{single.title}"' if single else f"{len(given)} tasks"
            bells.append(
                Bell(
                    person_id,
                    UserNotificationKind.TASK_ASSIGNED,
                    f"{actor.name} assigned you {what} in {project.name}",
                    project.id,
                    single.id if single else None,
                )
            )
        self._ring(bells, actor)

    def status_changed(self, actor: User, task: Task, *, newly_assigned: bool) -> None:
        """Tell the project's manager and the assignee, unless the task only just became theirs
        (being assigned it is what they need to hear)."""
        people = {task.project.manager_id}
        if task.assignee_id is not None and not newly_assigned:
            people.add(task.assignee_id)
        text = (
            f'{actor.name} moved "{task.title}" in {task.project.name} '
            f"to {STATUS_WORDS[task.status]}"
        )
        kind = UserNotificationKind.STATUS_CHANGED
        self._ring([Bell(p, kind, text, task.project_id, task.id) for p in sorted(people)], actor)

    def task_blocked(self, actor: User, task: Task) -> int:
        """Tell the project's manager that `task` was just flagged; how many bells rang."""
        text = f'{actor.name} flagged "{task.title}" in {task.project.name} as blocked'
        kind = UserNotificationKind.TASK_BLOCKED
        bell = Bell(task.project.manager_id, kind, text, task.project_id, task.id)
        return self._ring([bell], actor)

    def mentioned(self, actor: User, about: Task | Issue, people: set[int]) -> None:
        """Tell the people a comment names. Not what it says: a deleted comment is gone."""
        kind = UserNotificationKind.MENTIONED
        if isinstance(about, Issue):
            text = f"{actor.name} mentioned you on {_the_issue(about)}"
            self._ring_issue(actor, about, kind, dict.fromkeys(people, text))
            return
        text = f'{actor.name} mentioned you on "{about.title}" in {about.project.name}'
        self._ring([Bell(p, kind, text, about.project_id, about.id) for p in sorted(people)], actor)

    def issue_raised(self, actor: User, issue: Issue) -> None:
        """Tell the project's manager, and the assignee if it was given to someone at once."""
        what = f"{actor.name} raised a {issue.severity.value.capitalize()} issue"
        where = f"in {issue.project.name}"
        texts = {issue.project.manager_id: f'{what} {where}: "{issue.title}"'}
        if issue.assignee_id is not None:
            texts[issue.assignee_id] = f'{what} {where} and assigned it to you: "{issue.title}"'
        self._ring_issue(actor, issue, UserNotificationKind.ISSUE_RAISED, texts)

    def issue_assigned(self, actor: User, issue: Issue, person_id: int) -> None:
        """Tell the new assignee."""
        text = f"{actor.name} assigned you {_the_issue(issue)}"
        self._ring_issue(actor, issue, UserNotificationKind.ISSUE_ASSIGNED, {person_id: text})

    def issue_moved(self, actor: User, issue: Issue, people: set[int]) -> None:
        """Tell the reporter and the assignee: those of them, `people`, who can still open it."""
        text = f"{actor.name} moved {_the_issue(issue)} to {ISSUE_STATUS_WORDS[issue.status]}"
        kind = UserNotificationKind.ISSUE_STATUS_CHANGED
        self._ring_issue(actor, issue, kind, dict.fromkeys(people, text))

    def _ring_issue(
        self, actor: User, issue: Issue, kind: UserNotificationKind, texts: dict[int, str]
    ) -> None:
        """One bell for each person in `texts`, linked to the issue."""
        self._ring(
            [
                Bell(person_id, kind, text, issue.project_id, issue_id=issue.id)
                for person_id, text in sorted(texts.items())
            ],
            actor,
        )

    def daily(self, due: Iterable[Task], untouched: Iterable[Task], today: date) -> int:
        """The 9:00 job's bells: assignees hear what is due soon or overdue, managers what is late
        and untouched. Each once per task, person and due date, so a moved date or a new person
        rings again and a second run doesn't. How many rang."""
        bells = []
        for task in due:
            assert task.assignee_id is not None and task.due_date is not None  # by the query
            where = f'"{task.title}" in {task.project.name}'
            if task.due_date < today:
                kind = UserNotificationKind.OVERDUE
                text = f"{where} is overdue: it was due {_day(task.due_date)}"
            else:
                kind = UserNotificationKind.DUE_SOON
                text = f"{where} is due {_day(task.due_date)}"
            bells.append(_daily_bell(kind, task, task.assignee_id, text))
        for task in untouched:
            assert task.due_date is not None  # by the query
            text = (
                f'"{task.title}" in {task.project.name} was due {_day(task.due_date)} '
                "and nobody is moving it"
            )
            kind = UserNotificationKind.LATE_UNTOUCHED
            bells.append(_daily_bell(kind, task, task.project.manager_id, text))
        return self._ring(bells, actor=None)

    def _ring(self, bells: list[Bell], actor: User | None) -> int:
        """Save the rows; how many were new (a dedupe key already there adds nothing)."""
        wanted = [bell for bell in bells if actor is None or bell.recipient_id != actor.id]
        active = self.users.active_ids({bell.recipient_id for bell in wanted})
        by = {"actor_id": actor.id if actor else None, "created_at": self.clock.now()}
        return self.inbox.insert([asdict(b) | by for b in wanted if b.recipient_id in active])

    # reading: always the signed-in person's own rows

    def list(self, actor: User, *, unread: bool, limit: int, offset: int) -> Page[NotificationRead]:
        """Your notifications, newest first."""
        rows, total = self.inbox.page(actor.id, unread=unread, limit=limit, offset=offset)
        items = [NotificationRead.model_validate(row) for row in rows]
        return Page(items=items, total=total, limit=limit, offset=offset)

    def unread_count(self, actor: User) -> UnreadCount:
        """The number on the bell."""
        return UnreadCount(unread=self.inbox.count_unread(actor.id))

    def mark_read(self, actor: User, notification_id: int) -> None:
        """Mark one read (again changes nothing); someone else's is 404, like a missing one."""
        if not self.inbox.mark_read(actor.id, notification_id, self.clock.now()):
            raise NotFoundError(f"Notification {notification_id} not found.")
        self.session.commit()

    def mark_all_read(self, actor: User) -> None:
        """Mark all of yours read."""
        self.inbox.mark_all_read(actor.id, self.clock.now())
        self.session.commit()


def _daily_bell(kind: UserNotificationKind, task: Task, person_id: int, text: str) -> Bell:
    key = f"{kind}:task:{task.id}:{task.due_date}:{person_id}"
    return Bell(person_id, kind, text, task.project_id, task.id, dedupe_key=key)


def _the_issue(issue: Issue) -> str:
    return f'the issue "{issue.title}" in {issue.project.name}'


def _day(day: date) -> str:
    """Fri 8 Jan: a date, not "tomorrow", because the sentence is kept."""
    return f"{day:%a} {day.day} {day:%b}"
