"""Every query on the in-app inbox (`user_notifications`)."""

from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from app.models import UserNotification
from app.repositories.base import Repository


class UserNotificationRepository(Repository[UserNotification]):
    """Insert, list and mark read. Reading and marking always name the recipient."""

    model = UserNotification

    def insert(self, rows: list[dict[str, Any]]) -> int:
        """Add these rows together, leaving out any whose dedupe key exists; how many were new."""
        if not rows:
            return 0
        statement = (
            insert(UserNotification)
            .on_conflict_do_nothing(index_elements=["dedupe_key"])
            .returning(UserNotification.id)
        )
        return len(self.session.scalars(statement, rows).all())

    def page(
        self, recipient_id: int, *, unread: bool, limit: int, offset: int
    ) -> tuple[list[UserNotification], int]:
        """A person's rows, newest first, with who caused them, and how many there are in all."""
        where = [UserNotification.recipient_id == recipient_id]
        if unread:
            where.append(UserNotification.read_at.is_(None))
        total = self.session.scalar(select(func.count(UserNotification.id)).where(*where)) or 0
        rows = self.session.scalars(
            select(UserNotification)
            .where(*where)
            .options(selectinload(UserNotification.actor))
            .order_by(UserNotification.created_at.desc(), UserNotification.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total

    def count_unread(self, recipient_id: int) -> int:
        """How many rows a person hasn't read."""
        query = select(func.count(UserNotification.id)).where(
            UserNotification.recipient_id == recipient_id, UserNotification.read_at.is_(None)
        )
        return self.session.scalar(query) or 0

    def mark_read(self, recipient_id: int, row_id: int, now: datetime) -> bool:
        """Mark one of a person's rows read, keeping an earlier time; False if it isn't theirs."""
        statement = (
            update(UserNotification)
            .where(UserNotification.id == row_id, UserNotification.recipient_id == recipient_id)
            .values(read_at=func.coalesce(UserNotification.read_at, now))
            .execution_options(synchronize_session=False)
        )
        return self.session.execute(statement).rowcount == 1

    def mark_all_read(self, recipient_id: int, now: datetime) -> None:
        """Mark every unread row of a person read."""
        self.session.execute(
            update(UserNotification)
            .where(UserNotification.recipient_id == recipient_id)
            .where(UserNotification.read_at.is_(None))
            .values(read_at=now)
            .execution_options(synchronize_session=False)
        )
