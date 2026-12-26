"""Invites by email (M6): what the People API answers with email on and off."""

from collections.abc import Callable, Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.main import app
from app.models import Notification, User
from app.models.enums import NotificationKind, NotificationStatus
from app.repositories.notifications import NotificationRepository
from tests.factories import make_admin, make_user
from tests.fakes import FrozenClock

SignIn = Callable[[User], TestClient]
NEHA = {"name": "Neha Gupta", "email": "neha@example.com", "job_role": "Designer"}


@pytest.fixture()
def mail_on() -> Iterator[None]:
    settings = get_settings().model_copy(
        update={
            "smtp_host": "mailpit",
            "smtp_from": "TaskFlow <t@example.com>",
            "smtp_starttls": False,
        }
    )
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture()
def as_admin(sign_in: SignIn, db_session: Session) -> TestClient:
    return sign_in(make_admin(db_session, email="meera@example.com"))


def invites(db_session: Session) -> list[Notification]:
    db_session.expire_all()
    query = select(Notification).where(Notification.kind == NotificationKind.INVITE)
    return list(db_session.scalars(query.order_by(Notification.id)))


@pytest.mark.usefixtures("mail_on")
def test_adding_a_person_queues_their_invite_and_returns_no_link(
    as_admin: TestClient, db_session: Session
) -> None:
    response = as_admin.post("/api/users", json=NEHA)

    assert response.status_code == 201
    body = response.json()
    assert body["delivery"] == "email"
    assert (body["invite_url"], body["expires_at"], body["link_hours"]) == (None, None, 72)
    [row] = invites(db_session)
    assert (row.recipient_id, row.status) == (body["user"]["id"], NotificationStatus.QUEUED)
    person = db_session.get(User, body["user"]["id"])
    assert person is not None and person.password_token_hash is None


@pytest.mark.usefixtures("mail_on")
def test_the_people_list_shows_a_queued_invite_email(
    as_admin: TestClient, clock: FrozenClock
) -> None:
    neha_id = as_admin.post("/api/users", json=NEHA).json()["user"]["id"]

    listed = {p["id"]: p for p in as_admin.get("/api/users").json()["items"]}

    state = listed[neha_id]["invite_email"]
    assert (state["status"], state["error"]) == ("queued", None)
    assert datetime.fromisoformat(state["at"]) == clock.now()
    assert all(p["invite_email"] is None for p in listed.values() if p["id"] != neha_id)


@pytest.mark.usefixtures("mail_on")
def test_copy_a_link_instead_returns_a_link_and_stops_the_email(
    as_admin: TestClient, db_session: Session
) -> None:
    neha_id = as_admin.post("/api/users", json=NEHA).json()["user"]["id"]

    response = as_admin.post(f"/api/users/{neha_id}/invite", json={"send": "link"})

    body = response.json()
    assert (response.status_code, body["delivery"]) == (200, "link")
    assert body["invite_url"].startswith("http") and body["expires_at"] is not None
    [row] = invites(db_session)
    assert (row.status, row.error) == (NotificationStatus.SKIPPED, "A link was copied instead.")
    assert as_admin.get(f"/api/users/{neha_id}").json()["invite_email"] is None


@pytest.mark.usefixtures("mail_on")
def test_new_invite_without_a_body_emails_someone_without_a_password(
    as_admin: TestClient, db_session: Session
) -> None:
    neha_id = as_admin.post("/api/users", json=NEHA).json()["user"]["id"]

    response = as_admin.post(f"/api/users/{neha_id}/invite")

    assert response.json()["delivery"] == "email"
    assert [r.status for r in invites(db_session)] == [
        NotificationStatus.SKIPPED,
        NotificationStatus.QUEUED,
    ]


@pytest.mark.usefixtures("mail_on")
def test_reset_link_for_someone_with_a_password_is_always_a_link(
    as_admin: TestClient, db_session: Session
) -> None:
    asha = make_user(db_session, password_hash="hashed")

    response = as_admin.post(f"/api/users/{asha.id}/invite")

    assert response.json()["delivery"] == "link"
    assert invites(db_session) == []


@pytest.mark.usefixtures("mail_on")
def test_emailing_someone_with_a_password_is_refused(
    as_admin: TestClient, db_session: Session
) -> None:
    asha = make_user(db_session, password_hash="hashed")

    response = as_admin.post(f"/api/users/{asha.id}/invite", json={"send": "email"})

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "send"


def test_with_email_off_adding_a_person_returns_a_link_and_queues_nothing(
    as_admin: TestClient, db_session: Session
) -> None:
    body = as_admin.post("/api/users", json=NEHA).json()

    assert body["delivery"] == "link" and body["invite_url"].startswith("http")
    assert invites(db_session) == []


def test_with_email_off_asking_for_an_email_is_refused(
    as_admin: TestClient, db_session: Session
) -> None:
    neha = make_user(db_session, name="Neha Gupta", email="neha@example.com")

    response = as_admin.post(f"/api/users/{neha.id}/invite", json={"send": "email"})

    assert response.status_code == 422
    assert "Email is off" in response.json()["error"]["details"][0]["message"]


def test_a_sent_or_failed_invite_email_shows_with_its_time_and_reason(
    as_admin: TestClient, db_session: Session, clock: FrozenClock
) -> None:
    neha = make_user(db_session, name="Neha Gupta", email="neha@example.com")
    kiran = make_user(db_session, name="Kiran Rao", email="kiran@example.com")
    repo = NotificationRepository(db_session)
    for person in (neha, kiran):
        repo.queue(NotificationKind.INVITE, person.id, f"invite:user:{person.id}:x", clock.now())
    sent, failed = invites(db_session)
    clock.advance(minutes=2)
    repo.record_sent([sent.id], "<m@example.com>", clock.now())
    repo.record_failed([failed.id], "550 5.1.1 Mailbox does not exist")
    db_session.expire_all()  # one session for the whole test; each request has its own

    listed = {p["id"]: p["invite_email"] for p in as_admin.get("/api/users").json()["items"]}

    assert listed[neha.id]["status"] == "sent"
    assert datetime.fromisoformat(listed[neha.id]["at"]) == clock.now()
    failure = listed[kiran.id]
    assert (failure["status"], failure["error"]) == ("failed", "550 5.1.1 Mailbox does not exist")
    assert datetime.fromisoformat(failure["at"]).tzinfo is not None  # when it was given up on


def set_password(client: TestClient, url: str) -> int:
    token = url.split("#token=")[1]
    body = {"token": token, "password": "a good password 1"}
    return client.post("/api/auth/set-password", json=body).status_code


@pytest.mark.usefixtures("mail_on")
def test_a_new_emailed_invite_stops_a_copied_link_at_once(
    as_admin: TestClient, client: TestClient
) -> None:
    neha_id = as_admin.post("/api/users", json=NEHA).json()["user"]["id"]
    copied = as_admin.post(f"/api/users/{neha_id}/invite", json={"send": "link"}).json()[
        "invite_url"
    ]

    as_admin.post(f"/api/users/{neha_id}/invite", json={"send": "email"})

    assert set_password(client, copied) == 400  # no worker needed: dead before the email goes


@pytest.mark.usefixtures("mail_on")
def test_correcting_an_address_stops_the_old_link_and_invites_the_new_one(
    as_admin: TestClient, client: TestClient, db_session: Session
) -> None:
    neha_id = as_admin.post("/api/users", json={**NEHA, "email": "neha@exmaple.com"}).json()[
        "user"
    ]["id"]
    copied = as_admin.post(f"/api/users/{neha_id}/invite", json={"send": "link"}).json()[
        "invite_url"
    ]

    as_admin.patch(f"/api/users/{neha_id}", json={"email": "neha@example.com"})

    assert set_password(client, copied) == 400
    assert invites(db_session)[-1].status == NotificationStatus.QUEUED
    assert as_admin.get(f"/api/users/{neha_id}").json()["invite_email"]["status"] == "queued"


def test_with_email_off_correcting_an_address_still_stops_the_old_link(
    as_admin: TestClient, client: TestClient, db_session: Session
) -> None:
    created = as_admin.post("/api/users", json={**NEHA, "email": "neha@exmaple.com"}).json()

    as_admin.patch(f"/api/users/{created['user']['id']}", json={"email": "neha@example.com"})

    assert set_password(client, created["invite_url"]) == 400
    assert invites(db_session) == []


def test_renaming_someone_keeps_their_link(as_admin: TestClient, client: TestClient) -> None:
    created = as_admin.post("/api/users", json=NEHA).json()

    as_admin.patch(f"/api/users/{created['user']['id']}", json={"name": "Neha G."})

    assert set_password(client, created["invite_url"]) == 200
