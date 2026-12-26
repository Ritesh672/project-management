"""Talking to the mail server: one connection per pass, and what its replies mean.

The worker's sender and `check-mail` are the only callers; nothing here runs inside a request.
Replies are sorted into the three kinds of failure the sender treats differently
(docs/ARCHITECTURE.md, *Email*):
- `MailSettingsError`: can't connect, log in or be accepted as the sender; the settings are
  wrong or the server is down, so no email can go now.
- `MailRefusedError`: the server refused this email: permanently (a 5xx, about this address or
  message) or for now (a 4xx).
- `MailConnectionLostError`: the connection dropped part way; the emails not yet sent wait for
  a retry.
"""

import smtplib
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from email.message import EmailMessage

from app.core.config import Settings
from app.mail.limits import ERROR_CHARS


class MailSettingsError(Exception):
    """No email can be sent with these settings right now."""


class MailConnectionLostError(Exception):
    """The connection to the mail server dropped."""


class MailRefusedError(Exception):
    """The server refused one email; `permanent` for a 5xx reply."""

    def __init__(self, reason: str, *, permanent: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.permanent = permanent


def reply(code: int | None, message: bytes | str | None) -> str:
    """The server's reply as one short line: `550 5.1.1 Mailbox does not exist`."""
    text = message.decode("utf-8", "replace") if isinstance(message, bytes) else message or ""
    return " ".join(f"{code or ''} {text}".split())[:ERROR_CHARS]


def _describe(exc: Exception) -> str:
    if isinstance(exc, smtplib.SMTPResponseException):
        return reply(exc.smtp_code, exc.smtp_error)
    return " ".join(f"{type(exc).__name__}: {exc}".split())[:ERROR_CHARS]


class MailConnection:
    """An open connection: send emails one after another."""

    def __init__(self, smtp: smtplib.SMTP) -> None:
        self.smtp = smtp

    def send(self, message: EmailMessage) -> None:
        """Send one email to its one recipient, or raise what went wrong."""
        try:
            self.smtp.send_message(message)
        except smtplib.SMTPRecipientsRefused as refused:
            code, text = next(iter(refused.recipients.values()))
            raise MailRefusedError(reply(code, text), permanent=code >= 500) from None
        except smtplib.SMTPSenderRefused as refused:
            raise MailSettingsError(reply(refused.smtp_code, refused.smtp_error)) from None
        except smtplib.SMTPServerDisconnected as lost:
            raise MailConnectionLostError(_describe(lost)) from None
        except smtplib.SMTPResponseException as refused:  # after DATA, or anything else
            raise MailRefusedError(
                reply(refused.smtp_code, refused.smtp_error), permanent=refused.smtp_code >= 500
            ) from None
        except OSError as lost:  # a timeout or reset mid-send
            raise MailConnectionLostError(_describe(lost)) from None


class Mailer:
    """Opens connections to the configured server. `smtp_class` is swapped in tests, which never
    use the network."""

    def __init__(self, settings: Settings, smtp_class: Callable[..., smtplib.SMTP] = smtplib.SMTP):
        self.settings = settings
        self.smtp_class = smtp_class

    @contextmanager
    def connection(self) -> Iterator[MailConnection]:
        """Connect, upgrade to TLS (checking the certificate) and log in when configured."""
        settings = self.settings
        try:
            smtp = self.smtp_class(
                settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
            )
        except (OSError, smtplib.SMTPException) as exc:
            raise MailSettingsError(f"Couldn't connect: {_describe(exc)}") from None
        try:
            try:
                smtp.ehlo()
                if settings.smtp_starttls:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if settings.smtp_username:
                    password = settings.smtp_password
                    smtp.login(
                        settings.smtp_username, password.get_secret_value() if password else ""
                    )
            except (OSError, smtplib.SMTPException) as exc:
                raise MailSettingsError(f"Couldn't start a session: {_describe(exc)}") from None
            yield MailConnection(smtp)
        finally:
            try:
                smtp.quit()
            except (OSError, smtplib.SMTPException):
                smtp.close()
