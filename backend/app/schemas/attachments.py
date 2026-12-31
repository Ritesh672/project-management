"""Attachments: responses (an upload is a form, not JSON)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import FileType
from app.schemas.projects import PersonRef


class AttachmentRead(BaseModel):
    """A file as the API lists it; its bytes come from `GET /api/attachments/{id}/file`."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    content_type: FileType
    size_bytes: int
    uploaded_by: PersonRef
    created_at: datetime
