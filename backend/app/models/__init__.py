"""ORM models. Every model is imported here so Alembic's autogenerate can see it."""

from app.models.ai_plan import AIPlan
from app.models.attachment import Attachment
from app.models.comment import Comment
from app.models.issue import Issue, IssueEvent
from app.models.notification import Notification
from app.models.project import Project
from app.models.task import Task
from app.models.user import User
from app.models.user_notification import UserNotification

__all__ = [
    "AIPlan",
    "Attachment",
    "Comment",
    "Issue",
    "IssueEvent",
    "Notification",
    "Project",
    "Task",
    "User",
    "UserNotification",
]
