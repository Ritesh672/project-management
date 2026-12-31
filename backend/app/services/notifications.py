"""Who gets which email, and whether it is still worth sending (docs/ARCHITECTURE.md, *Email*).

The API and the worker's jobs queue emails here, in the same transaction as the change that
causes them; nothing is queued while email is off. Most events only ring the bell
(`app/services/inbox.py`); `is_crucial` decides which tasks and issues also email. The worker's
sender asks this service, just before sending, to check each leased row against the data as it is
now and to gather what the email will say. Rendering and SMTP live in `app/mail/`; the loop in
`app/worker/sender.py`.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.workdays import add_working_days, is_working_day
from app.mail.limits import EXPIRES_AFTER, LEASE_ROWS, MAX_ATTEMPTS, RETRY_DELAYS
from app.mail.message import Email
from app.models import Issue, Notification, Task, User
from app.models.enums import (
    UNFINISHED_ISSUE_STATUSES,
    Health,
    IssueSeverity,
    NotificationKind,
    NotificationStatus,
    ProjectStatus,
    TaskPriority,
    TaskStatus,
)
from app.repositories.issues import IssueRepository
from app.repositories.notifications import Leased, NotificationRepository
from app.repositories.projects import ProjectRepository
from app.repositories.tasks import TaskRepository
from app.repositories.users import UserRepository
from app.schemas.users import InviteEmailRead
from app.services.inbox import InboxService
from app.services.links import issue_password_link
from app.services.projects import ProjectService

NOT_SENT_IN_A_DAY = "Not sent within a day: check the mail settings."
STALE = "Not sent on the day it was for."
NOT_CRUCIAL = "The task is no longer High priority."
REMINDER_DAYS = 2  # a task is mentioned from the second working day before it is due
UNMOVED_DAYS = 2  # a late task escalates once untouched for two full working days
WEEK = timedelta(days=7)
HEALTH_WORDS = {
    Health.ON_TRACK: "On track",
    Health.AT_RISK: "At risk",
    Health.OFF_TRACK: "Off track",
}


@dataclass(frozen=True)
class DailyRun:
    """What one run of the 9:00 job did: bells rung, and emails queued by kind."""

    bells: int = 0
    reminders: int = 0
    escalations: int = 0
    reports: int = 0


@dataclass(frozen=True)
class BlockedAlert:
    """How the manager is told of a blocked task."""

    rang: bool = False
    emailed: bool = False


def is_crucial(about: Task | Issue) -> bool:
    """Whether a reminder or a blocked alert about this task, or an alert about this issue, is
    worth an email beside the bell. Asked when the email is queued and again just before it is
    sent. (A late task nobody is moving is crucial whatever its priority, so escalations don't
    ask.)"""
    if isinstance(about, Issue):
        return about.severity == IssueSeverity.CRITICAL
    return about.priority == TaskPriority.HIGH


def _concerns_manager(task: Task, actor: User) -> bool:
    """Whether the manager is told what `actor` did to a blocked task: not their own action, and
    not in a project that isn't ongoing."""
    return task.project.ongoing and actor.id != task.project.manager_id


@dataclass
class Composed:
    """What came of checking a group of leased rows: an email to send (or none), and the rows
    that ended without one."""

    email: Email | None = None
    skipped: dict[int, str] = field(default_factory=dict)  # row id: reason
    failed: dict[int, str] = field(default_factory=dict)


class NotificationService:
    """Queueing and send-time checks; the caller commits."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.settings = settings
        self.notifications = NotificationRepository(session)
        self.users = UserRepository(session)
        self.tasks = TaskRepository(session)
        self.projects = ProjectRepository(session)
        self.issues = IssueRepository(session)
        self.inbox = InboxService(session, clock)

    # queueing

    def queue_invite(self, user: User) -> bool:
        """Queue an invite to `user` (whose row the caller holds locked), replacing any queued
        one, so only the newest goes out. False while email is off."""
        if not self.settings.mail_enabled:
            return False
        self.notifications.skip_queued_invites(user.id, "A newer invite replaced it.")
        return self.notifications.queue(
            NotificationKind.INVITE,
            user.id,
            f"invite:user:{user.id}:{uuid.uuid4().hex}",
            self.clock.now(),
        )

    def alert_blocked(self, task: Task, flagged_by: User) -> BlockedAlert:
        """Tell the project's manager that `task` was just flagged as blocked, unless they set
        the flag themselves or the project isn't ongoing (paused, completed or archived): the
        bell always, an email too when the task is crucial and email is on."""
        if not _concerns_manager(task, flagged_by):
            return BlockedAlert()
        rang = self.inbox.task_blocked(flagged_by, task) > 0
        return BlockedAlert(rang, self._queue_blocked_email(task))

    def blocked_task_raised(self, task: Task, raised_by: User) -> None:
        """An already blocked task just became crucial: its manager heard the bell when it was
        flagged, so only the email is due, under the same guards."""
        if _concerns_manager(task, raised_by):
            self._queue_blocked_email(task)

    def _queue_blocked_email(self, task: Task) -> bool:
        """Queue the manager's alert if the task is crucial and email is on, replacing an unsent
        one, so flagging or raising it again and again never lists it twice."""
        if not self.settings.mail_enabled or not is_crucial(task):
            return False
        manager_id = task.project.manager_id
        self.notifications.skip_queued_blocked_alert(
            task.id, manager_id, "A newer alert replaced it."
        )
        return self.notifications.queue(
            NotificationKind.BLOCKED_ALERT,
            manager_id,
            f"blocked:task:{task.id}:{uuid.uuid4().hex}",
            self.clock.now(),
            task.id,
        )

    def alert_issue(self, actor: User, issue: Issue, people: set[int]) -> None:
        """Email each of `people` but the actor about an issue that was just raised, given to them
        or made Critical, if it is crucial, unfinished and in an ongoing project, and they can open
        it. Replaces an alert still waiting, so one email never lists an issue twice."""
        if not self.settings.mail_enabled or self._issue_obstacle(issue) is not None:
            return
        for person_id in sorted(self.projects.who_can_open(issue.project_id, people - {actor.id})):
            self.notifications.skip_queued_issue_alert(
                issue.id, person_id, "A newer alert replaced it."
            )
            self.notifications.queue(
                NotificationKind.ISSUE_ALERT,
                person_id,
                f"issue:issue:{issue.id}:{uuid.uuid4().hex}",
                self.clock.now(),
                issue_id=issue.id,
            )

    def queue_daily(self) -> DailyRun:
        """The 9:00 job, in one transaction so the sender never sees half of anyone's rows. The
        bells always; with email on, also reminders to assignees, escalations to managers (one
        follow-up email per person per day), and on Mondays the reports. Running it again the
        same day adds nothing new."""
        today = self.clock.today()
        if not is_working_day(today):
            return DailyRun()
        # Hold the projects, then the tasks, before writing: the rows below refer to both, and one
        # deleted meanwhile would lose everyone's follow-ups, since the job is one transaction.
        projects = self.projects.hold_ongoing()
        due = self.tasks.due_by(add_working_days(today, REMINDER_DAYS))
        untouched = self.tasks.late_and_unmoved(today, self._unmoved_since(today))
        tasks = self.tasks.hold([t.id for t in (*due, *untouched) if t.project_id in projects])
        due = [task for task in due if task.id in tasks]
        untouched = [task for task in untouched if task.id in tasks]
        bells = self.inbox.daily(due, untouched, today)
        reminders = escalations = reports = 0
        if self.settings.mail_enabled:
            reminders, escalations = self._queue_follow_ups(due, untouched, today)
            reports = self._queue_reports(today)
        self.session.commit()
        return DailyRun(bells, reminders, escalations, reports)

    def _queue_follow_ups(
        self, due: list[Task], untouched: list[Task], today: date
    ) -> tuple[int, int]:
        """Reminder and escalation rows, for people who haven't had a follow-up email today."""
        now = self.clock.now()
        start = self._start_of(today)
        self.notifications.skip_stale_followups(start, STALE)
        followed_up = self.notifications.followed_up_since(start)
        reminded: list[int] = []  # who each reminder row is for
        for task in due:
            assert task.assignee_id is not None and task.due_date is not None  # by the query
            if task.assignee_id in followed_up or not is_crucial(task):
                continue
            event = "overdue" if task.due_date < today else "reminder"
            key = f"{event}:task:{task.id}:{task.due_date}:{task.assignee_id}"
            if self.notifications.queue(
                NotificationKind.REMINDER, task.assignee_id, key, now, task.id
            ):
                reminded.append(task.assignee_id)
        followed_up.update(reminded)  # someone who is also a manager gets the other kind tomorrow
        escalations = 0
        for task in untouched:
            manager_id = task.project.manager_id
            if manager_id in followed_up:
                continue
            key = f"escalation:task:{task.id}:{task.due_date}:{manager_id}"
            escalations += self.notifications.queue(
                NotificationKind.ESCALATION, manager_id, key, now, task.id
            )
        return len(reminded), escalations

    def _queue_reports(self, today: date) -> int:
        """Mondays: one report row per manager with a project to report on."""
        if today.weekday() != 0:
            return 0
        year, week, _ = today.isocalendar()
        reports = 0
        for manager_id in sorted({p.manager_id for p in self.projects.reported()}):
            key = f"weekly:user:{manager_id}:{year}-W{week:02d}"
            reports += self.notifications.queue(
                NotificationKind.WEEKLY_REPORT, manager_id, key, self.clock.now()
            )
        return reports

    def skip_invites(self, user_id: int, reason: str) -> None:
        """Stop a person's queued invites (a link was copied instead, or they were deactivated);
        the caller holds the person's row locked."""
        self.notifications.skip_queued_invites(user_id, reason)

    def invite_states(self, user_ids: list[int]) -> dict[int, InviteEmailRead]:
        """The newest invite email of each person given, unless it was skipped."""
        states = {}
        for user_id, row in self.notifications.newest_invites(user_ids).items():
            if row.status == NotificationStatus.SKIPPED:
                continue
            at = {
                NotificationStatus.QUEUED: row.created_at,
                NotificationStatus.SENT: row.sent_at,
            }.get(row.status, row.updated_at)
            states[user_id] = InviteEmailRead(
                status=row.status, at=at or row.updated_at, error=row.error
            )
        return states

    # sending (the worker)

    def lease(self) -> Leased:
        """Take this pass's rows and commit at once, before any email is sent."""
        leased = self.notifications.lease(
            self.clock.now(),
            limit=LEASE_ROWS,
            max_attempts=MAX_ATTEMPTS,
            retry_delays=RETRY_DELAYS,
        )
        self.session.commit()
        return leased

    def compose(self, kind: NotificationKind, row_ids: list[int]) -> Composed:
        """Check one recipient's leased rows of one kind against the data as it is now and gather
        the email they make. Commits what it decides (an invite's link is made and stored here,
        under the person's row lock, before anything is sent)."""
        if kind == NotificationKind.INVITE:
            [row_id] = row_ids  # invites go one per email
            return self._compose_invite(row_id)
        rows = self.notifications.get_many(row_ids)
        rows = [row for row in rows if row.status == NotificationStatus.QUEUED]
        outcome = Composed()
        if not rows:
            return outcome
        recipient = self.users.get(rows[0].recipient_id)
        tasks = self.tasks.get_many_loaded([r.task_id for r in rows if r.task_id is not None])
        if recipient is None or not recipient.is_active:
            outcome.skipped = {row.id: "The person was deactivated." for row in rows}
        elif kind in (NotificationKind.REMINDER, NotificationKind.ESCALATION):
            self._compose_follow_up(kind, rows, tasks, recipient, outcome)
        elif kind == NotificationKind.BLOCKED_ALERT:
            self._compose_blocked(rows, tasks, recipient, outcome)
        elif kind == NotificationKind.ISSUE_ALERT:
            self._compose_issues(rows, recipient, outcome)
        else:
            [report] = rows  # reports go one per email
            self._compose_report(report, recipient, outcome)
        self._end(outcome)
        self.session.commit()
        return outcome

    def _compose_follow_up(
        self,
        kind: NotificationKind,
        rows: list[Notification],
        tasks: dict[int, Task],
        recipient: User,
        outcome: Composed,
    ) -> None:
        today = self.clock.today()
        items = []
        for row in rows:
            if self._local_day(row.created_at) != today:
                outcome.skipped[row.id] = STALE
                continue
            task = tasks.get(row.task_id) if row.task_id else None
            reason = self._task_obstacle(task)
            if reason is None and kind == NotificationKind.REMINDER:
                reason = self._reminder_obstacle(task, recipient)  # type: ignore[arg-type]
            elif reason is None:
                reason = self._escalation_obstacle(task, recipient)  # type: ignore[arg-type]
            if reason is not None:
                outcome.skipped[row.id] = reason
                continue
            assert task is not None and task.due_date is not None  # both rules check the date
            items.append((row.id, self._task_line(task, today)))
        if not items:
            return
        lines = [line for _, line in items]
        template = "reminder" if kind == NotificationKind.REMINDER else "escalation"
        outcome.email = Email(
            template=template,
            to_name=recipient.name,
            to_address=recipient.email,
            context={
                "name": recipient.name,
                "tasks": lines,
                "last_due": max(t["due"] for t in lines),
                "projects": sorted({t["project"] for t in lines}),
            },
            row_ids=[row_id for row_id, _ in items],
        )

    def _compose_blocked(
        self, rows: list[Notification], tasks: dict[int, Task], recipient: User, outcome: Composed
    ) -> None:
        today = self.clock.today()
        items = []
        for row in rows:
            task = tasks.get(row.task_id) if row.task_id else None
            if self._expired(row):
                outcome.failed[row.id] = NOT_SENT_IN_A_DAY
            elif (reason := self._task_obstacle(task)) is not None:
                outcome.skipped[row.id] = reason
            elif not task.blocked_reason:  # type: ignore[union-attr]
                outcome.skipped[row.id] = "The task is no longer blocked."
            elif task.project.manager_id != recipient.id:  # type: ignore[union-attr]
                outcome.skipped[row.id] = "The project has a new manager."
            elif not is_crucial(task):  # type: ignore[arg-type]
                outcome.skipped[row.id] = NOT_CRUCIAL
            else:
                assert task is not None
                items.append((row.id, self._task_line(task, today)))
        if items:
            lines = [line for _, line in items]
            outcome.email = Email(
                template="blocked",
                to_name=recipient.name,
                to_address=recipient.email,
                context={
                    "name": recipient.name,
                    "tasks": lines,
                    "projects": sorted({t["project"] for t in lines}),
                },
                row_ids=[row_id for row_id, _ in items],
            )

    def _compose_issues(self, rows: list[Notification], recipient: User, outcome: Composed) -> None:
        issues = self.issues.get_many_loaded([r.issue_id for r in rows if r.issue_id is not None])
        items = []
        for row in rows:
            issue = issues.get(row.issue_id) if row.issue_id else None
            if self._expired(row):
                outcome.failed[row.id] = NOT_SENT_IN_A_DAY
            elif (reason := self._issue_obstacle(issue)) is not None:
                outcome.skipped[row.id] = reason
            elif not self._concerns(issue, recipient):  # type: ignore[arg-type]
                outcome.skipped[row.id] = "The issue is no longer theirs."
            else:
                assert issue is not None
                items.append((row.id, issue))
        if items:
            outcome.email = Email(
                template="issue",
                to_name=recipient.name,
                to_address=recipient.email,
                context={
                    "name": recipient.name,
                    "issues": [
                        {
                            "id": issue.id,
                            "title": issue.title,
                            "project": issue.project.name,
                            "reporter": issue.reporter.name,
                            "assignee": issue.assignee.name if issue.assignee else None,
                            "yours": issue.assignee_id == recipient.id,
                        }
                        for _, issue in items
                    ],
                },
                row_ids=[row_id for row_id, _ in items],
            )

    def _compose_report(self, row: Notification, recipient: User, outcome: Composed) -> None:
        if self._expired(row):
            outcome.failed[row.id] = NOT_SENT_IN_A_DAY
            return
        lines = self.report_lines(recipient.id)
        if not lines:  # their last project was completed, archived or handed over meanwhile
            outcome.skipped[row.id] = "No projects to report on."
            return
        outcome.email = Email(
            template="weekly",
            to_name=recipient.name,
            to_address=recipient.email,
            context={
                "name": recipient.name,
                "projects": lines,
                "off_track": sum(p["off_track"] for p in lines),
                "today": self.clock.today(),
            },
            row_ids=[row.id],
        )

    def report_lines(self, manager_id: int) -> list[dict[str, Any]]:
        """The Monday report's line for each project the manager has that is neither completed
        nor archived:
        health, progress, time and overdue from the same queries as the dashboard; blocked and
        due soon by the dashboard's definitions; completions in the last 7 days."""
        projects = self.projects.reported(manager_id)
        today = self.clock.today()
        ids = [p.id for p in projects]
        counts = self.projects.counts(ids, today)
        weeks = self.tasks.week_counts(ids, today, self.clock.now() - WEEK)
        reader = ProjectService(self.session, self.clock)
        lines = []
        for project in projects:
            read = reader.read(project, counts)
            week = weeks.get(project.id)
            lines.append(
                {
                    "id": project.id,
                    "name": project.name,
                    "paused": project.status == ProjectStatus.PAUSED,
                    "off_track": read.health == Health.OFF_TRACK
                    and project.status != ProjectStatus.PAUSED,
                    "health": HEALTH_WORDS[read.health],
                    "progress": read.stats.progress_percent,
                    "elapsed": read.time_elapsed_percent,
                    "deadline": project.deadline,
                    "completed_last_week": week.completed_last_week if week else 0,
                    "overdue": read.stats.overdue,
                    "blocked": week.blocked if week else 0,
                    "due_next_week": week.due_next_week if week else 0,
                }
            )
        return lines

    def _task_obstacle(self, task: Task | None) -> str | None:
        if task is None:
            return "The task was deleted."
        if task.status == TaskStatus.COMPLETED:
            return "The task was completed."
        if not task.project.ongoing:
            return "The project is paused, completed or archived."
        return None

    @staticmethod
    def _issue_obstacle(issue: Issue | None) -> str | None:
        """Why an issue isn't worth an email (any more)."""
        if issue is None:
            return "The issue was deleted."
        if issue.status not in UNFINISHED_ISSUE_STATUSES:
            return "The issue is resolved or closed."
        if not issue.project.ongoing:
            return "The project is paused, completed or archived."
        if not is_crucial(issue):
            return "The issue is no longer Critical."
        return None

    def _concerns(self, issue: Issue, person: User) -> bool:
        """Whether they still manage the project or have the issue, and can open it."""
        if person.id not in (issue.project.manager_id, issue.assignee_id):
            return False
        return bool(self.projects.who_can_open(issue.project_id, {person.id}))

    def _reminder_obstacle(self, task: Task, recipient: User) -> str | None:
        """Due soon or overdue both still deserve a reminder, which words each as it is now."""
        if task.assignee_id != recipient.id:
            return "The task was reassigned."
        last_day = add_working_days(self.clock.today(), REMINDER_DAYS)
        if task.due_date is None or task.due_date > last_day:
            return "The due date moved."
        if not is_crucial(task):
            return NOT_CRUCIAL
        return None

    def _escalation_obstacle(self, task: Task, recipient: User) -> str | None:
        if task.project.manager_id != recipient.id:
            return "The project has a new manager."
        if task.due_date is None or task.due_date >= self.clock.today():
            return "The due date moved."
        touched = task.last_activity_at or task.created_at
        if task.assignee_id is not None and touched >= self._unmoved_since(self.clock.today()):
            return "The task moved."
        return None

    def _task_line(self, task: Task, today: date) -> dict[str, Any]:
        """One task as an email shows it (a blocked task may have no due date)."""
        days = (task.due_date - today).days if task.due_date else None
        touched = task.last_activity_at or task.created_at
        return {
            "title": task.title,
            "project": task.project.name,
            "project_id": task.project_id,
            "due": task.due_date,
            "due_words": "today" if days == 0 else "tomorrow" if days == 1 else None,
            "days_late": -days if days is not None and days < 0 else 0,
            "assignee": task.assignee.name if task.assignee else None,
            "untouched_since": self._local_day(touched),
            "reason": task.blocked_reason,
        }

    def _start_of(self, day: date) -> datetime:
        """The first moment of a team date."""
        return datetime.combine(day, time.min, tzinfo=self.clock.timezone)

    def _local_day(self, moment: datetime) -> date:
        return moment.astimezone(self.clock.timezone).date()

    def _unmoved_since(self, today: date) -> datetime:
        """Escalate what hasn't been touched since the start of the second working day before
        today: on a Monday, since before Thursday."""
        return self._start_of(add_working_days(today, -UNMOVED_DAYS))

    def _compose_invite(self, row_id: int) -> Composed:
        row = self.notifications.get(row_id)
        if row is None or row.status != NotificationStatus.QUEUED:
            return Composed()
        user = self.users.get_for_update(row.recipient_id)  # as the API's edits and links do
        self.session.refresh(row)  # the API may have skipped it while we waited for the lock
        outcome = Composed()
        if row.status != NotificationStatus.QUEUED:
            return outcome  # a link was copied or the person deactivated meanwhile
        if self._expired(row):
            outcome.failed[row.id] = NOT_SENT_IN_A_DAY
        elif (reason := self._invite_obstacle(row, user)) is not None:
            outcome.skipped[row.id] = reason
        else:
            assert user is not None  # _invite_obstacle checked it
            url, expires = issue_password_link(user, self.clock, self.settings)
            outcome.email = Email(
                template="invite",
                to_name=user.name,
                to_address=user.email,
                context={
                    "name": user.name,
                    "url": url,
                    "hours": self.settings.password_token_hours,
                    "expires": expires,
                },
                row_ids=[row.id],
            )
        self._end(outcome)
        self.session.commit()
        return outcome

    def _invite_obstacle(self, row: Notification, user: User | None) -> str | None:
        if user is None or not user.is_active:
            return "The person was deactivated."
        if user.has_password:
            return "The person has already set a password."
        newest = self.notifications.newest_invites([user.id]).get(user.id)
        if newest is not None and newest.id != row.id:
            return "A newer invite replaced it."
        return None

    def _expired(self, row: Notification) -> bool:
        return self.clock.now() - row.created_at > EXPIRES_AFTER

    def _end(self, outcome: Composed) -> None:
        for row_id, reason in outcome.skipped.items():
            self.notifications.record_skipped([row_id], reason)
        for row_id, reason in outcome.failed.items():
            self.notifications.record_failed([row_id], reason)
