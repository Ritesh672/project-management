"""Comments: requests and responses."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.comment import BODY_CHARS
from app.schemas.common import SafeText, VisibleText
from app.schemas.projects import PersonRef

Body = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=BODY_CHARS),
    SafeText,
    VisibleText,
    Field(description="Plain text; `@Full Name` mentions a project member"),
]


class CommentCreate(BaseModel):
    """A new comment on a task or an issue."""

    body: Body


class CommentRead(BaseModel):
    """A comment as the API shows it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    author: PersonRef
    body: str
    created_at: datetime
