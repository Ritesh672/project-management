"""Enumerations shared by models, schemas and services, and how they are stored."""

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class Role(StrEnum):
    """What a person may do in the app."""

    ADMIN = "admin"
    EMPLOYEE = "employee"


class ProjectStatus(StrEnum):
    """Lifecycle of a project."""

    PLANNING = "planning"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


# A paused or completed project is on hold: its tasks get no reminders, escalations or blocked
# alerts, aren't late or this week's work, and are frozen for employees. An archived project
# (whatever its status) is quiet too: `Project.ongoing` is the one rule for both.
QUIET_PROJECT_STATUSES = frozenset({ProjectStatus.PAUSED, ProjectStatus.COMPLETED})


class Health(StrEnum):
    """How a project is doing: progress against time elapsed. Worked out when read, not stored."""

    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    OFF_TRACK = "off_track"


class TaskStatus(StrEnum):
    """The brief's three statuses, and Review before Completed. Only Completed is finished work:
    everything else is open."""

    TODO = "todo"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    COMPLETED = "completed"


class TaskPriority(StrEnum):
    """Task priority; sorted by meaning, not alphabetically."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TaskSource(StrEnum):
    """Who created a task."""

    AI = "ai"
    MANUAL = "manual"


class PlanStatus(StrEnum):
    """Lifecycle of an AI plan request in the worker queue."""

    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"
    APPLIED = "applied"


class PlanSource(StrEnum):
    """The three ways into AI planning."""

    SCOPE = "scope"  # the AI decides the steps
    STEPS = "steps"  # the admin gives the steps
    TRANSCRIPT = "transcript"  # a meeting transcript


class PlanError(StrEnum):
    """Why a plan failed; the screen shows a sentence for each (`app/ai/plan_errors.py`)."""

    INVALID_ANSWER = "invalid_answer"
    AI_QUOTA = "ai_quota"
    AI_UNAVAILABLE = "ai_unavailable"
    WORKER_RESTARTED = "worker_restarted"
    INTERNAL_ERROR = "internal_error"


class NotificationKind(StrEnum):
    """Every kind of email the app sends."""

    INVITE = "invite"
    REMINDER = "reminder"
    ESCALATION = "escalation"
    BLOCKED_ALERT = "blocked_alert"
    WEEKLY_REPORT = "weekly_report"
    ISSUE_ALERT = "issue_alert"


class NotificationStatus(StrEnum):
    """Where one email stands: waiting to be sent, or how it ended."""

    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"  # gave up
    SKIPPED = "skipped"  # nothing left to say when its turn came


class UserNotificationKind(StrEnum):
    """Every kind of in-app notification: what the bell can say (not emails)."""

    TASK_ASSIGNED = "task_assigned"
    STATUS_CHANGED = "status_changed"
    TASK_BLOCKED = "task_blocked"
    DUE_SOON = "due_soon"
    OVERDUE = "overdue"
    LATE_UNTOUCHED = "late_untouched"
    MENTIONED = "mentioned"
    ISSUE_RAISED = "issue_raised"
    ISSUE_ASSIGNED = "issue_assigned"
    ISSUE_STATUS_CHANGED = "issue_status_changed"


class IssueSeverity(StrEnum):
    """How bad an issue is, worst first."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class IssueStatus(StrEnum):
    """Where an issue stands. Which move is allowed from which: `app/services/issues.py`."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


# Still someone's work: only an active employee may hold one, as with a task that isn't completed.
UNFINISHED_ISSUE_STATUSES = frozenset({IssueStatus.OPEN, IssueStatus.IN_PROGRESS})


class IssueEventKind(StrEnum):
    """What can happen to an issue; one row of its history each."""

    CREATED = "created"
    EDITED = "edited"  # the title or the description
    LINKED = "linked"  # to a task, to another one, or to none
    SEVERITY_CHANGED = "severity_changed"
    ASSIGNED = "assigned"  # to someone, someone else, or nobody
    STATUS_CHANGED = "status_changed"
    REOPENED = "reopened"
    COMMENTED = "commented"


class FileType(StrEnum):
    """What can be attached, as MIME types; told from a file's bytes (`file_checks.py`)."""

    PNG = "image/png"
    JPEG = "image/jpeg"
    GIF = "image/gif"
    WEBP = "image/webp"
    PDF = "application/pdf"


def text_enum(enum_cls: type[StrEnum], name: str) -> SAEnum:
    """Store a StrEnum as text guarded by a named CHECK constraint.

    A native PostgreSQL enum type needs ALTER TYPE to change; text plus CHECK reads clearly in
    the database and a new value is a short migration.
    """
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )
