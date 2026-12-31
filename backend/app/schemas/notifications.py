"""The in-app inbox as the API shows it."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import UserNotificationKind
from app.schemas.projects import PersonRef


class NotificationRead(BaseModel):
    """One thing you were told. The text was saved when it happened; the ids are for linking, and
    opening one checks access as usual. Nothing about the project, task or issue as it is now is
    here, because you may no longer be able to see it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: UserNotificationKind
    text: str
    actor: PersonRef | None
    project_id: int | None
    task_id: int | None
    issue_id: int | None
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    """The number on the bell."""

    unread: int
