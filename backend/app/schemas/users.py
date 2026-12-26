"""People: what admins send and what the API returns."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationInfo, field_validator

from app.models.enums import Role
from app.schemas.common import PASSWORD_MIN_LENGTH, JobRole, Name, reject_null

JOB_ROLE_RULE = "Employees need a job role, such as 'Backend developer'."

Capacity = Annotated[int, Field(ge=1, le=60)]


def _lowercase(email: str) -> str:
    return email.strip().lower()


class UserRead(BaseModel):
    """A person as the API shows them; never includes hashes or tokens."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    role: Role
    job_role: str | None
    weekly_capacity_hours: int
    is_active: bool
    has_password: bool
    created_at: datetime


class InviteEmailRead(BaseModel):
    """A pending person's newest invite email: waiting, sent, or failed and why."""

    status: Literal["queued", "sent", "failed"]
    at: datetime = Field(description="When it was queued, sent or given up on")
    error: str | None = Field(description="The mail server's reply or the reason, if it failed")


class UserWithWorkload(UserRead):
    """A person plus how loaded they are right now."""

    open_tasks: int
    open_hours: float
    overdue_tasks: int
    week_hours: float = Field(description="Open work due by a week from today, overdue included")
    invite_email: InviteEmailRead | None = Field(
        default=None,
        description="For someone who hasn't set a password: their newest invite email, if any",
    )


class UserCreate(BaseModel):
    """A new person; they set their own password from the invite link."""

    name: Name
    email: EmailStr
    role: Role = Role.EMPLOYEE
    # validate_default: the rule must run when job_role is left out, too
    job_role: JobRole | None = Field(default=None, validate_default=True)
    weekly_capacity_hours: Capacity = 40

    _normalise_email = field_validator("email")(_lowercase)

    @field_validator("job_role")
    @classmethod
    def _employees_need_a_job_role(cls, job_role: str | None, info: ValidationInfo) -> str | None:
        """The allocator assigns work by job role, so employees must have one. Checked on the
        job_role field (role is validated first) so the error names it."""
        if info.data.get("role") == Role.EMPLOYEE and job_role is None:
            raise ValueError(JOB_ROLE_RULE)
        return job_role


class UserUpdate(BaseModel):
    """Fields an admin may change; anything left out stays as it is."""

    name: Name | None = None
    email: EmailStr | None = None
    role: Role | None = None
    job_role: JobRole | None = None
    weekly_capacity_hours: Capacity | None = None
    is_active: bool | None = None

    _not_null = field_validator(
        "name", "email", "role", "weekly_capacity_hours", "is_active", mode="before"
    )(reject_null)
    _normalise_email = field_validator("email")(_lowercase)


class InviteRequest(BaseModel):
    """How to get the person their set-password link."""

    send: Literal["email", "link"] | None = Field(
        default=None,
        description="email (only for someone without a password, with email on) or a link to "
        "copy; left out: email when it can, else a link",
    )


class InviteRead(BaseModel):
    """How the person gets their one-time set-password link: in an email on its way (`email`),
    or a link to copy and send them (`link`)."""

    user: UserRead
    delivery: Literal["email", "link"]
    invite_url: str | None = Field(description="The link to copy; null when it is emailed")
    expires_at: datetime | None = Field(
        description="When the copied link expires; null when emailed"
    )
    link_hours: int = Field(description="How long a link works after it is made")


class AdminCreate(BaseModel):
    """The first admin, created from the command line."""

    name: Name
    email: EmailStr
    password: Annotated[str, Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)]

    _normalise_email = field_validator("email")(_lowercase)
