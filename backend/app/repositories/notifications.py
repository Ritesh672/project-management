"""Every query on the email outbox (`notifications`)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import distinct_on, insert

from app.mail.limits import ERROR_CHARS
from app.models import Notification
from app.models.enums import NotificationKind, NotificationStatus
from app.models.notification import LIVE
from app.repositories.base import Repository

QUEUED = NotificationStatus.QUEUED
FOLLOW_UPS = (NotificationKind.REMINDER, NotificationKind.ESCALATION)


@dataclass(frozen=True)
class Leased:
    """Rows the sender took for this pass, and how many it gave up on while taking them."""

    rows: list[Notification]
    worn_out: int  # leased with their attempts already used up


class NotificationRepository(Repository[Notification]):
    """Queue, lease and record emails. Every change touches a row only while it is queued."""

    model = Notification

    def queue(
        self,
        kind: NotificationKind,
        recipient_id: int,
        dedupe_key: str,
        now: datetime,
        task_id: int | None = None,
        issue_id: int | None = None,
    ) -> bool:
        """Queue one email unless the same event is already queued or sent; True if queued.

        The conflict target is the partial unique index, so a skipped or failed row with the
        same key doesn't stop the event from being decided again.
        """
        statement = (
            insert(Notification)
            .values(
                kind=kind,
                recipient_id=recipient_id,
                task_id=task_id,
                issue_id=issue_id,
                dedupe_key=dedupe_key,
                status=QUEUED,
                attempts=0,
                next_attempt_at=now,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["dedupe_key"], index_where=text(LIVE))
            .returning(Notification.id)
        )
        return self.session.execute(statement).scalar() is not None

    def skip_queued_invites(self, user_id: int, reason: str) -> int:
        """Stop a person's invites that haven't gone out yet (a newer link replaces them)."""
        return self._finish(
            (Notification.recipient_id == user_id, Notification.kind == NotificationKind.INVITE),
            NotificationStatus.SKIPPED,
            error=reason,
        )

    def skip_queued_blocked_alert(self, task_id: int, user_id: int, reason: str) -> int:
        """Stop a person's alert about one task that hasn't gone out yet (a newer replaces it)."""
        return self._finish(
            (
                Notification.recipient_id == user_id,
                Notification.kind == NotificationKind.BLOCKED_ALERT,
                Notification.task_id == task_id,
            ),
            NotificationStatus.SKIPPED,
            error=reason,
        )

    def skip_queued_issue_alert(self, issue_id: int, user_id: int, reason: str) -> int:
        """Stop a person's alert about one issue that hasn't gone out yet (a newer replaces it)."""
        return self._finish(
            (Notification.recipient_id == user_id, Notification.issue_id == issue_id),
            NotificationStatus.SKIPPED,
            error=reason,
        )

    def skip_stale_followups(self, before: datetime, reason: str) -> int:
        """Reminders and escalations still queued from before `before` (an earlier day) lapse."""
        return self._finish(
            (Notification.kind.in_(FOLLOW_UPS), Notification.created_at < before),
            NotificationStatus.SKIPPED,
            error=reason,
        )

    def followed_up_since(self, start: datetime) -> set[int]:
        """People with a reminder or escalation decided since `start`, whatever became of it."""
        return set(
            self.session.scalars(
                select(Notification.recipient_id)
                .where(Notification.kind.in_(FOLLOW_UPS), Notification.created_at >= start)
                .distinct()
            )
        )

    def get_many(self, ids: list[int]) -> list[Notification]:
        """These rows, in id order, in one query."""
        return list(
            self.session.scalars(
                select(Notification).where(Notification.id.in_(ids)).order_by(Notification.id)
            )
        )

    def newest_invites(self, user_ids: Iterable[int]) -> dict[int, Notification]:
        """Each person's most recent invite row, by person id."""
        ids = list(user_ids)
        if not ids:
            return {}
        rows = self.session.scalars(
            select(Notification)
            .where(Notification.kind == NotificationKind.INVITE)
            .where(Notification.recipient_id.in_(ids))
            .ext(distinct_on(Notification.recipient_id))
            .order_by(Notification.recipient_id, Notification.id.desc())
        )
        return {row.recipient_id: row for row in rows}

    def lease(
        self,
        now: datetime,
        *,
        limit: int,
        max_attempts: int,
        retry_delays: list[timedelta],
    ) -> Leased:
        """Take due queued rows, recipient by recipient until `limit` rows (a recipient is never
        split; the first is taken whole even past the limit), count the attempt and push the next
        try out, so rows of a sender that dies mid-send come due again by themselves.

        Locks with SKIP LOCKED and flushes; the caller commits at once, before any email is sent.
        A row leased with its attempts used up (the sender died during its last try) is failed.
        """
        due = (Notification.status == QUEUED, Notification.next_attempt_at <= now)
        per_recipient = self.session.execute(
            select(Notification.recipient_id, func.count())
            .where(*due)
            .group_by(Notification.recipient_id)
            .order_by(func.min(Notification.next_attempt_at), Notification.recipient_id)
        ).all()
        chosen: list[int] = []
        total = 0
        for recipient_id, count in per_recipient:
            if chosen and total + count > limit:
                break
            chosen.append(recipient_id)
            total += count
        if not chosen:
            return Leased([], 0)
        rows = list(
            self.session.scalars(
                select(Notification)
                .where(*due, Notification.recipient_id.in_(chosen))
                .order_by(Notification.recipient_id, Notification.id)
                .with_for_update(skip_locked=True)
            )
        )
        taken: list[Notification] = []
        worn_out = 0
        for row in rows:
            if row.attempts >= max_attempts:
                row.status = NotificationStatus.FAILED
                row.error = "The worker stopped during the last try."
                worn_out += 1
                continue
            row.attempts += 1
            row.next_attempt_at = now + retry_delays[min(row.attempts, len(retry_delays)) - 1]
            taken.append(row)
        self.session.flush()
        return Leased(taken, worn_out)

    def record_sent(self, ids: list[int], message_id: str, now: datetime) -> None:
        """These rows went out together in one email."""
        self._finish(
            (Notification.id.in_(ids),),
            NotificationStatus.SENT,
            sent_at=now,
            message_id=message_id,
            error=None,
        )

    def record_failed(self, ids: list[int], reason: str) -> None:
        """Give up on these rows for good."""
        self._finish((Notification.id.in_(ids),), NotificationStatus.FAILED, error=reason)

    def record_skipped(self, ids: list[int], reason: str) -> None:
        """Nothing left to say for these rows."""
        self._finish((Notification.id.in_(ids),), NotificationStatus.SKIPPED, error=reason)

    def record_retry(self, ids: list[int], reason: str, max_attempts: int) -> None:
        """A temporary failure: rows with tries left stay queued for the time the lease set; a row
        whose last try this was has failed."""
        self._finish(
            (Notification.id.in_(ids), Notification.attempts >= max_attempts),
            NotificationStatus.FAILED,
            error=reason,
        )
        self.session.execute(
            update(Notification)
            .where(Notification.id.in_(ids), Notification.status == QUEUED)
            .values(error=reason[:ERROR_CHARS])
            .execution_options(synchronize_session=False)
        )

    def give_back(self, ids: list[int], reason: str | None, retry_at: datetime) -> None:
        """Return the lease's attempt (the email was never tried) and wait until `retry_at`."""
        self.session.execute(
            update(Notification)
            .where(Notification.id.in_(ids), Notification.status == QUEUED)
            .values(
                attempts=func.greatest(Notification.attempts - 1, 0),
                next_attempt_at=retry_at,
                error=reason[:ERROR_CHARS] if reason else Notification.error,
            )
            .execution_options(synchronize_session=False)
        )

    def _finish(
        self,
        where: tuple,
        status: NotificationStatus,
        *,
        error: str | None = None,
        **values: object,
    ) -> int:
        """End rows that are still queued (a row already ended is never changed again)."""
        result = self.session.execute(
            update(Notification)
            .where(*where, Notification.status == QUEUED)
            .values(status=status, error=error[:ERROR_CHARS] if error else None, **values)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount
