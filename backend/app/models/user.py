"""People: admins (project managers) and employees share one table."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import Role, text_enum
from app.models.mixins import TimestampMixin


class User(TimestampMixin, Base):
    """A person who can sign in. Never deleted, only deactivated, so history stays intact."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("weekly_capacity_hours BETWEEN 1 AND 60", name="capacity_range"),
        CheckConstraint("role = 'admin' OR job_role IS NOT NULL", name="employee_has_job_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(text_enum(Role, "role"))
    job_role: Mapped[str | None] = mapped_column(String(80))
    weekly_capacity_hours: Mapped[int] = mapped_column(default=40, server_default="40")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    password_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    password_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def is_admin(self) -> bool:
        """True for admins."""
        return self.role == Role.ADMIN

    @property
    def has_password(self) -> bool:
        """False until the person has used their invite link."""
        return self.password_hash is not None
