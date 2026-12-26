"""The email sender: a loop thread in the worker that sends what is queued in `notifications`.

Each pass (docs/ARCHITECTURE.md, *Email*):
1. Lease due rows in one short transaction and commit, before any email is sent.
2. Group them into emails: one per recipient and kind (invites one each).
3. For each email: check its rows against the data as it is now (`NotificationService.compose`,
   which also makes an invite's link), render it, send it over the pass's one connection, and
   record the outcome in its own transaction.

A temporary failure leaves the rows queued for the retry time the lease already set; a settings
failure gives the attempt back and waits; a 5xx is final. Logs carry ids, kinds and counts, never
addresses, subjects or bodies.
"""

import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from itertools import groupby

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.mail.limits import MAX_ATTEMPTS, SEND_EVERY_SECONDS, SETTINGS_WAIT
from app.mail.mailer import (
    MailConnection,
    MailConnectionLostError,
    Mailer,
    MailRefusedError,
    MailSettingsError,
)
from app.mail.message import Email
from app.mail.render import UnaddressableError, render
from app.models import Notification
from app.models.enums import NotificationKind
from app.repositories.notifications import NotificationRepository
from app.services.notifications import NotificationService
from app.worker.runner import describe_crash

logger = logging.getLogger("taskflow.mail")

Sessions = Callable[[], AbstractContextManager[Session]]
Group = tuple[NotificationKind, list[int]]


ONE_EACH = (NotificationKind.INVITE, NotificationKind.WEEKLY_REPORT)


def group_rows(rows: list[Notification]) -> list[Group]:
    """One email per recipient and kind; invites and reports one each."""
    groups: list[Group] = []
    ordered = sorted(rows, key=lambda r: (r.recipient_id, r.kind, r.id))
    for (_, kind), members in groupby(ordered, key=lambda r: (r.recipient_id, r.kind)):
        ids = [r.id for r in members]
        if kind in ONE_EACH:
            groups.extend((kind, [row_id]) for row_id in ids)
        else:
            groups.append((kind, ids))
    return groups


class MailSender:
    """Sends queued email; one pass at a time, from one thread."""

    def __init__(
        self,
        sessions: Sessions,
        clock: Clock,
        settings: Settings,
        mailer: Mailer,
        stopping: threading.Event | None = None,
    ) -> None:
        self.sessions = sessions
        self.clock = clock
        self.settings = settings
        self.mailer = mailer
        self.stopping = stopping or threading.Event()

    def run_pass(self) -> int:
        """Send what is due; how many emails went out."""
        groups = self._lease()
        sent = 0
        with ExitStack() as stack:
            connection: MailConnection | None = None
            for number, (kind, row_ids) in enumerate(groups):
                if self.stopping.is_set():  # the email in hand was finished and recorded
                    self._give_back(groups[number:], reason=None)
                    break
                try:
                    email = self._compose(kind, row_ids)
                except Exception as crash:  # noqa: BLE001 - one bad email must not stop the rest
                    logger.error(
                        "%s rows %s couldn't be checked: %s",
                        kind.value,
                        row_ids,
                        describe_crash(crash),
                    )
                    self._retry(row_ids, "The email couldn't be checked.")
                    continue
                if email is None:
                    continue
                untried = [(kind, email.row_ids), *groups[number + 1 :]]
                try:
                    message = render(email, self.settings, self.clock.now())
                    if connection is None:
                        connection = stack.enter_context(self.mailer.connection())
                    connection.send(message)
                except MailSettingsError as problem:
                    logger.error(
                        "email can't be sent: %s. Check the SMTP_* settings with "
                        "`python -m app.cli check-mail you@example.com`",
                        problem,
                    )
                    self._give_back(untried, reason=str(problem))
                    break
                except MailConnectionLostError as lost:
                    logger.warning("the mail server went away; %d email(s) wait", len(untried))
                    self._retry(_ids(untried), str(lost))
                    break
                except UnaddressableError as bad_address:
                    logger.info(
                        "%s email has an address it can't send to (rows %s)",
                        kind.value,
                        email.row_ids,
                    )
                    self._record(
                        lambda r, ids=email.row_ids, why=str(bad_address): r.record_failed(ids, why)
                    )
                    continue
                except MailRefusedError as refused:
                    logger.info("%s email refused (rows %s)", kind.value, email.row_ids)
                    self._refused(email.row_ids, refused)
                    continue
                except Exception as crash:  # noqa: BLE001 - one bad email must not stop the rest
                    logger.error(
                        "%s email (rows %s) failed: %s",
                        kind.value,
                        email.row_ids,
                        describe_crash(crash),
                    )
                    self._record(
                        lambda r, ids=email.row_ids: r.record_failed(
                            ids, "The email couldn't be made."
                        )
                    )
                    continue
                self._sent(email.row_ids, str(message["Message-ID"]))
                sent += 1
        if sent:
            logger.info("sent %d email(s)", sent)
        return sent

    def _lease(self) -> list[Group]:
        with self.sessions() as session:
            leased = NotificationService(session, self.clock, self.settings).lease()
            groups = group_rows(leased.rows)
        if leased.worn_out:
            logger.warning("gave up on %d email row(s) left mid-try", leased.worn_out)
        return groups

    def _compose(self, kind: NotificationKind, row_ids: list[int]) -> Email | None:
        with self.sessions() as session:
            service = NotificationService(session, self.clock, self.settings)
            return service.compose(kind, row_ids).email

    def _sent(self, row_ids: list[int], message_id: str) -> None:
        self._record(lambda r: r.record_sent(row_ids, message_id, self.clock.now()))

    def _refused(self, row_ids: list[int], refused: MailRefusedError) -> None:
        if refused.permanent:
            self._record(lambda r: r.record_failed(row_ids, refused.reason))
        else:
            self._retry(row_ids, refused.reason)

    def _retry(self, row_ids: list[int], reason: str) -> None:
        """Tried again at the time the lease set; a row on its last try fails instead."""
        self._record(lambda r: r.record_retry(row_ids, reason, MAX_ATTEMPTS))

    def _give_back(self, groups: list[Group], *, reason: str | None) -> None:
        """Untried rows: return their attempt; after a settings problem, wait before the next."""
        ids = _ids(groups)
        if ids:
            now = self.clock.now()
            retry_at = now + SETTINGS_WAIT if reason else now
            self._record(lambda r: r.give_back(ids, reason, retry_at))

    def _record(self, change: Callable[[NotificationRepository], object]) -> None:
        """One outcome, in its own transaction."""
        with self.sessions() as session:
            change(NotificationRepository(session))
            session.commit()


def _ids(groups: list[Group]) -> list[int]:
    return [row_id for _, row_ids in groups for row_id in row_ids]


def send_loop(sender: MailSender, stop: threading.Event, every: float = SEND_EVERY_SECONDS) -> None:
    """Send queued email every few seconds until `stop` is set; a failed pass (the database
    restarting, say) is logged and tried again."""
    while not stop.is_set():
        try:
            sender.run_pass()
        except Exception as crash:  # noqa: BLE001 - keep sending
            logger.error("sending email failed: %s", describe_crash(crash))
        stop.wait(every)
