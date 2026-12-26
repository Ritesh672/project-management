"""The mailer: connecting safely and sorting the server's replies into what the sender does."""

import smtplib
import ssl
from email.message import EmailMessage

import pytest

from app.core.config import Settings
from app.mail.mailer import (
    MailConnectionLostError,
    Mailer,
    MailRefusedError,
    MailSettingsError,
)
from tests.fakes import FakeMailServer

FROM = "TaskFlow <taskflow@example.com>"


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "smtp_host": "mail.example.com",
        "smtp_from": FROM,
        "smtp_username": "taskflow",
        "smtp_password": "s3cret",
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def message(to: str = "asha@example.com") -> EmailMessage:
    email = EmailMessage()
    email["From"] = FROM
    email["To"] = to
    email["Subject"] = "Hello"
    email.set_content("Hi")
    return email


def send(
    server: FakeMailServer, mail_settings: Settings | None = None, to: str = "asha@example.com"
) -> None:
    with Mailer(mail_settings or settings(), server).connection() as connection:
        connection.send(message(to))


def test_it_upgrades_to_tls_checking_the_certificate_then_logs_in() -> None:
    server = FakeMailServer()

    send(server)

    [context] = server.tls
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert server.logins == [("taskflow", "s3cret")]
    assert server.addresses() == ["asha@example.com"]


def test_a_local_test_inbox_needs_no_tls_or_login() -> None:
    server = FakeMailServer()
    mailpit = Settings(
        _env_file=None, smtp_host="mailpit", smtp_port=1025, smtp_starttls=False, smtp_from=FROM
    )

    send(server, mailpit)

    assert server.tls == [] and server.logins == []
    assert len(server.inbox) == 1


@pytest.mark.parametrize(
    "configure",
    [
        lambda s: setattr(s, "refuse_connect", ConnectionRefusedError(111, "Connection refused")),
        lambda s: setattr(
            s, "refuse_login", smtplib.SMTPAuthenticationError(535, b"5.7.8 Bad credentials")
        ),
        lambda s: setattr(s, "refuse_sender", (550, b"5.7.1 Sender not allowed")),
    ],
    ids=["no-connection", "wrong-password", "sender-refused"],
)
def test_connecting_logging_in_or_the_sender_failing_is_about_the_settings(configure) -> None:  # noqa: ANN001
    server = FakeMailServer()
    configure(server)

    with pytest.raises(MailSettingsError):
        send(server)


@pytest.mark.parametrize(
    ("reply", "permanent"),
    [((550, b"5.1.1 Mailbox does not exist"), True), ((452, b"4.2.2 Mailbox full"), False)],
)
def test_a_refused_address_is_permanent_for_a_5xx_and_temporary_for_a_4xx(
    reply: tuple[int, bytes], permanent: bool
) -> None:
    server = FakeMailServer()
    server.refuse_recipient["nobody@example.com"] = reply

    with pytest.raises(MailRefusedError) as refused:
        send(server, to="nobody@example.com")

    assert refused.value.permanent is permanent
    assert refused.value.reason == f"{reply[0]} {reply[1].decode()}"


def test_a_message_refused_after_data_is_about_that_message() -> None:
    server = FakeMailServer()
    server.refuse_data = (554, b"5.6.0 Message rejected")

    with pytest.raises(MailRefusedError) as refused:
        send(server)

    assert refused.value.permanent


def test_a_dropped_connection_is_neither_the_settings_nor_the_email() -> None:
    server = FakeMailServer()
    server.drop_after = 0

    with pytest.raises(MailConnectionLostError):
        send(server)


def test_the_password_never_appears_in_an_error() -> None:
    server = FakeMailServer()
    server.refuse_login = smtplib.SMTPAuthenticationError(535, b"5.7.8 Bad credentials")

    with pytest.raises(MailSettingsError) as problem:
        send(server)

    assert "s3cret" not in str(problem.value)
    assert "535 5.7.8 Bad credentials" in str(problem.value)
