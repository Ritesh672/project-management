"""Test doubles for the app's outside dependencies."""

import smtplib
import ssl
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr

from app.core.clock import Clock


class FrozenClock(Clock):
    """A clock that stays where it is put; `advance` moves it forward."""

    def __init__(self, at: datetime, timezone: str = "Asia/Kolkata") -> None:
        super().__init__(timezone)
        self._now = at

    def now(self) -> datetime:
        """The frozen time."""
        return self._now

    def advance(self, **delta: float) -> None:
        """Move time forward, e.g. `advance(hours=13)`."""
        self._now += timedelta(**delta)


class FakeMailServer:
    """Stands in for `smtplib.SMTP` (pass it as the Mailer's `smtp_class`): records every email
    it accepts and can be told to fail the ways a real server does. Never uses the network."""

    def __init__(self) -> None:
        self.inbox: list[EmailMessage] = []
        self.connections = 0
        self.logins: list[tuple[str, str]] = []
        self.tls: list[ssl.SSLContext] = []
        self.refuse_connect: Exception | None = None
        self.refuse_login: smtplib.SMTPException | None = None
        self.refuse_sender: tuple[int, bytes] | None = None
        self.refuse_recipient: dict[str, tuple[int, bytes]] = {}  # address: reply
        self.refuse_data: tuple[int, bytes] | None = None
        self.drop_after: int | None = None  # emails accepted before the connection drops
        self.while_sending: Callable[[], object] | None = None  # runs as an email is handed over

    def __call__(self, host: str, port: int, timeout: float) -> "FakeSMTPConnection":
        if self.refuse_connect is not None:
            raise self.refuse_connect
        self.connections += 1
        return FakeSMTPConnection(self)

    def addresses(self) -> list[str]:
        """Who each accepted email went to, in order."""
        return [str(message["To"]) for message in self.inbox]


class FakeSMTPConnection:
    """One connection to a FakeMailServer."""

    def __init__(self, server: FakeMailServer) -> None:
        self.server = server

    def ehlo(self) -> None:
        pass

    def starttls(self, context: ssl.SSLContext) -> None:
        self.server.tls.append(context)

    def login(self, user: str, password: str) -> None:
        if self.server.refuse_login is not None:
            raise self.server.refuse_login
        self.server.logins.append((user, password))

    def send_message(self, message: EmailMessage) -> dict[str, tuple[int, bytes]]:
        server = self.server
        if server.while_sending is not None:
            server.while_sending()
        if server.drop_after is not None and len(server.inbox) >= server.drop_after:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        if server.refuse_sender is not None:
            code, text = server.refuse_sender
            raise smtplib.SMTPSenderRefused(code, text, str(message["From"]))
        address = parseaddr(str(message["To"]))[1]
        if address in server.refuse_recipient:
            raise smtplib.SMTPRecipientsRefused({address: server.refuse_recipient[address]})
        if server.refuse_data is not None:
            raise smtplib.SMTPDataError(*server.refuse_data)
        server.inbox.append(message)
        return {}

    def quit(self) -> None:
        pass

    def close(self) -> None:
        pass
