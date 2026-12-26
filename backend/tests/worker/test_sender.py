"""The email outbox end to end: queue, lease, check, send, record, with a fake mail server.

Everything runs in the test's transaction (commits are savepoints) with a frozen clock.
"""

import hashlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.mail.mailer import Mailer
from app.models import Notification, User
from app.models.enums import NotificationKind, NotificationStatus, Role
from app.repositories.notifications import NotificationRepository
from app.schemas.users import UserCreate, UserUpdate
from app.services.notifications import NOT_SENT_IN_A_DAY, NotificationService
from app.services.users import UserService
from app.worker import sender as sender_module
from app.worker.sender import MailSender
from tests.factories import make_admin, make_user
from tests.fakes import FakeMailServer, FrozenClock

MAIL = Settings(
    _env_file=None,
    smtp_host="mailpit",
    smtp_port=1025,
    smtp_starttls=False,
    smtp_from="TaskFlow <taskflow@example.com>",
    app_base_url="https://taskflow.lab",
)
TOKEN = re.compile(r"#token=([\w-]+)")


@pytest.fixture()
def server() -> FakeMailServer:
    return FakeMailServer()


@pytest.fixture()
def sender(db_session: Session, clock: FrozenClock, server: FakeMailServer) -> MailSender:
    @contextmanager
    def sessions() -> Iterator[Session]:
        yield db_session

    return MailSender(sessions, clock, MAIL, Mailer(MAIL, server))


@pytest.fixture()
def people(db_session: Session, clock: FrozenClock) -> UserService:
    return UserService(db_session, clock, MAIL)


def rows(db_session: Session, user: User | None = None) -> list[Notification]:
    db_session.expire_all()
    query = select(Notification).order_by(Notification.id)
    if user is not None:
        query = query.where(Notification.recipient_id == user.id)
    return list(db_session.scalars(query))


def add_person(people: UserService, email: str = "neha@example.com") -> User:
    invite = people.create(UserCreate(name="Neha Gupta", email=email, job_role="Designer"))
    assert invite.delivery == "email" and invite.url is None
    return invite.user


def token_in(message: object) -> str:
    match = TOKEN.search(message.get_body(("plain",)).get_content())  # type: ignore[attr-defined]
    assert match is not None
    return match.group(1)


def link_works(db_session: Session, user: User, token: str) -> bool:
    db_session.refresh(user)
    return user.password_token_hash == hashlib.sha256(token.encode()).hexdigest()


def test_an_invite_is_emailed_with_a_link_made_at_send_time(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    db_session.refresh(neha)
    assert neha.password_token_hash is None  # nothing usable exists until the email goes

    assert sender.run_pass() == 1

    [message] = server.inbox
    assert message["To"] == "Neha Gupta <neha@example.com>"
    assert link_works(db_session, neha, token_in(message))
    [row] = rows(db_session, neha)
    assert row.status == NotificationStatus.SENT
    assert row.message_id == str(message["Message-ID"]) and row.attempts == 1


def test_copying_a_link_before_the_email_goes_means_no_email(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    copied = people.reissue_link(neha.id, "link")

    sender.run_pass()

    assert server.inbox == []
    assert rows(db_session, neha)[0].status == NotificationStatus.SKIPPED
    assert link_works(db_session, neha, TOKEN.search(copied.url or "").group(1))  # type: ignore[union-attr]
    assert people.get(neha.id).invite_email is None


def test_copying_a_link_while_the_email_is_being_sent_leaves_only_the_copy_working(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    copied: list[str] = []
    server.while_sending = lambda: copied.append(people.reissue_link(neha.id, "link").url or "")

    sender.run_pass()

    [message] = server.inbox  # it went out, with a link that no longer works
    assert not link_works(db_session, neha, token_in(message))
    assert link_works(db_session, neha, TOKEN.search(copied[0]).group(1))  # type: ignore[union-attr]
    assert rows(db_session, neha)[0].status == NotificationStatus.SKIPPED  # never set back
    assert people.get(neha.id).invite_email is None


def test_two_invites_before_a_pass_send_one_email(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    people.reissue_link(neha.id, "email")

    sender.run_pass()

    assert len(server.inbox) == 1
    assert [r.status for r in rows(db_session, neha)] == [
        NotificationStatus.SKIPPED,
        NotificationStatus.SENT,
    ]


def test_deactivating_before_the_send_means_no_email(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    admin = make_admin(db_session)
    neha = add_person(people)
    people.update(admin, neha.id, UserUpdate(is_active=False))

    sender.run_pass()

    assert server.inbox == []
    [row] = rows(db_session, neha)
    assert (row.status, row.error) == (NotificationStatus.SKIPPED, "The person was deactivated.")


def test_someone_who_set_a_password_meanwhile_gets_no_invite(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    neha.password_hash = "set meanwhile"
    db_session.flush()

    sender.run_pass()

    assert server.inbox == []
    assert rows(db_session, neha)[0].error == "The person has already set a password."


def test_a_server_that_cant_be_reached_costs_no_attempt_and_waits_five_minutes(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    clock: FrozenClock,
) -> None:
    neha = add_person(people)
    server.refuse_connect = ConnectionRefusedError(111, "Connection refused")

    sender.run_pass()

    [row] = rows(db_session, neha)
    assert (row.status, row.attempts) == (NotificationStatus.QUEUED, 0)
    assert row.next_attempt_at == clock.now() + timedelta(minutes=5)
    assert "Connection refused" in (row.error or "")
    clock.advance(minutes=4)
    sender.run_pass()
    assert rows(db_session, neha)[0].attempts == 0  # not due yet: not tried
    server.refuse_connect = None
    clock.advance(minutes=1)
    assert sender.run_pass() == 1


def test_a_temporary_refusal_is_tried_after_1_5_and_15_minutes_then_fails(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    clock: FrozenClock,
) -> None:
    neha = add_person(people)
    server.refuse_recipient["neha@example.com"] = (451, b"4.3.0 Try again later")
    seen = []

    for wait in (0, 1, 5, 15):
        clock.advance(minutes=wait)
        sender.run_pass()
        [row] = rows(db_session, neha)
        seen.append((row.status, row.attempts))

    assert seen == [
        (NotificationStatus.QUEUED, 1),
        (NotificationStatus.QUEUED, 2),
        (NotificationStatus.QUEUED, 3),
        (NotificationStatus.FAILED, 4),
    ]
    assert rows(db_session, neha)[0].error == "451 4.3.0 Try again later"


def test_a_permanent_refusal_fails_at_once_and_shows_on_the_people_list(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    server.refuse_recipient["neha@example.com"] = (550, b"5.1.1 Mailbox does not exist")

    sender.run_pass()

    state = people.get(neha.id).invite_email
    assert state is not None
    assert (state.status, state.error) == ("failed", "550 5.1.1 Mailbox does not exist")


def test_a_dropped_connection_sends_what_it_can_and_keeps_the_rest_queued(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    kiran = add_person(people, "kiran@example.com")
    server.drop_after = 1

    assert sender.run_pass() == 1

    assert [r.status for r in rows(db_session)] == [
        NotificationStatus.SENT,
        NotificationStatus.QUEUED,
    ]
    assert rows(db_session, kiran)[0].attempts == 1
    assert rows(db_session, neha)[0].sent_at is not None


def test_an_email_that_cant_be_made_fails_alone(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    neha = add_person(people)
    add_person(people, "kiran@example.com")
    real = sender_module.render

    def broken_for_neha(email, settings, now):  # noqa: ANN001, ANN202
        if email.to_address == "neha@example.com":
            raise ValueError("bad template")
        return real(email, settings, now)

    monkeypatch.setattr(sender_module, "render", broken_for_neha)

    assert sender.run_pass() == 1

    assert server.addresses() == ["Neha Gupta <kiran@example.com>"]
    assert rows(db_session, neha)[0].status == NotificationStatus.FAILED


def test_an_invite_not_sent_within_a_day_fails(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    clock: FrozenClock,
) -> None:
    neha = add_person(people)
    clock.advance(hours=24, minutes=1)

    sender.run_pass()

    assert server.inbox == []
    [row] = rows(db_session, neha)
    assert (row.status, row.error) == (NotificationStatus.FAILED, NOT_SENT_IN_A_DAY)


def test_stopping_sends_nothing_more_and_gives_the_attempt_back(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    clock: FrozenClock,
) -> None:
    neha = add_person(people)
    sender.stopping.set()

    assert sender.run_pass() == 0

    [row] = rows(db_session, neha)
    assert (row.status, row.attempts, row.next_attempt_at) == (
        NotificationStatus.QUEUED,
        0,
        clock.now(),
    )


def test_a_row_left_mid_try_on_its_last_attempt_fails(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    neha = add_person(people)
    [row] = rows(db_session, neha)
    row.attempts = 4
    db_session.flush()

    sender.run_pass()

    assert server.inbox == []
    assert rows(db_session, neha)[0].status == NotificationStatus.FAILED


# the outbox itself


def queue(repo: NotificationRepository, user: User, key: str, clock: FrozenClock) -> bool:
    return repo.queue(NotificationKind.REMINDER, user.id, key, clock.now())


def test_an_event_is_queued_once_until_its_row_ends_without_sending(
    db_session: Session, clock: FrozenClock
) -> None:
    repo = NotificationRepository(db_session)
    asha = make_user(db_session)

    assert queue(repo, asha, "reminder:task:1:2027-01-15:1", clock)
    assert not queue(repo, asha, "reminder:task:1:2027-01-15:1", clock)
    [row] = rows(db_session)
    repo.record_skipped([row.id], "stale")
    assert queue(repo, asha, "reminder:task:1:2027-01-15:1", clock)  # decided again


@pytest.mark.parametrize(
    ("counts", "taken"),
    [((60, 5), (60, 0)), ((30, 30), (30, 0)), ((20, 20), (20, 20))],
    ids=["first-whole-past-the-limit", "never-split", "both-fit"],
)
def test_a_lease_takes_whole_recipients_up_to_the_limit(
    db_session: Session, clock: FrozenClock, counts: tuple[int, int], taken: tuple[int, int]
) -> None:
    repo = NotificationRepository(db_session)
    first, second = make_user(db_session), make_user(db_session, name="Ravi Kumar")
    for person, count in zip((first, second), counts, strict=True):
        for n in range(count):
            queue(repo, person, f"k:{person.id}:{n}", clock)

    leased = repo.lease(clock.now(), limit=50, max_attempts=4, retry_delays=[timedelta(minutes=1)])

    got = [sum(r.recipient_id == p.id for r in leased.rows) for p in (first, second)]
    assert tuple(got) == taken
    assert all(
        r.attempts == 1 and r.next_attempt_at == clock.now() + timedelta(minutes=1)
        for r in leased.rows
    )


def test_recording_never_touches_a_row_that_already_ended(
    db_session: Session, clock: FrozenClock
) -> None:
    repo = NotificationRepository(db_session)
    asha = make_user(db_session)
    queue(repo, asha, "k", clock)
    [row] = rows(db_session)
    repo.record_skipped([row.id], "a link was copied")

    repo.record_sent([row.id], "<m@example.com>", clock.now())
    repo.record_retry([row.id], "451", 4)
    repo.give_back([row.id], "down", clock.now())

    [after] = rows(db_session)
    assert (after.status, after.error, after.message_id) == (
        NotificationStatus.SKIPPED,
        "a link was copied",
        None,
    )


def test_an_admin_invited_while_email_is_on_is_emailed_too(
    sender: MailSender, people: UserService, server: FakeMailServer
) -> None:
    invite = people.create(
        UserCreate(name="Meera Iyer", email="meera.i@example.com", role=Role.ADMIN)
    )

    sender.run_pass()

    assert invite.delivery == "email"
    assert server.addresses() == ["Meera Iyer <meera.i@example.com>"]


def test_a_row_that_cant_be_checked_is_retried_and_the_rest_still_go(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    neha = add_person(people)
    kiran = add_person(people, "kiran@example.com")
    real = NotificationService.compose

    def flaky(self, kind, row_ids):  # noqa: ANN001, ANN202
        if rows(db_session, neha)[0].id in row_ids:
            raise RuntimeError("database hiccup")
        return real(self, kind, row_ids)

    monkeypatch.setattr(NotificationService, "compose", flaky)

    assert sender.run_pass() == 1

    assert server.addresses() == ["Neha Gupta <kiran@example.com>"]
    [failed_check] = rows(db_session, neha)
    assert (failed_check.status, failed_check.attempts) == (NotificationStatus.QUEUED, 1)
    assert rows(db_session, kiran)[0].status == NotificationStatus.SENT


def test_a_stop_mid_pass_records_the_email_in_hand_and_gives_the_rest_back(
    sender: MailSender,
    people: UserService,
    server: FakeMailServer,
    db_session: Session,
    clock: FrozenClock,
) -> None:
    neha = add_person(people)
    kiran = add_person(people, "kiran@example.com")
    server.while_sending = sender.stopping.set

    assert sender.run_pass() == 1

    assert rows(db_session, neha)[0].status == NotificationStatus.SENT
    [given_back] = rows(db_session, kiran)
    assert (given_back.status, given_back.attempts, given_back.next_attempt_at) == (
        NotificationStatus.QUEUED,
        0,
        clock.now(),
    )


def test_an_address_with_non_ascii_letters_fails_with_a_clear_reason(
    sender: MailSender, people: UserService, server: FakeMailServer, db_session: Session
) -> None:
    jose = add_person(people, "josé@example.com")

    sender.run_pass()

    assert server.inbox == []
    [row] = rows(db_session, jose)
    assert row.status == NotificationStatus.FAILED
    assert "copy a link instead" in (row.error or "")


def test_an_internationalised_domain_is_sent_in_its_ascii_form(
    sender: MailSender, people: UserService, server: FakeMailServer
) -> None:
    add_person(people, "neha@bücher.example")

    sender.run_pass()

    assert server.addresses() == ["Neha Gupta <neha@xn--bcher-kva.example>"]
