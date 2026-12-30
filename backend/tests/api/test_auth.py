"""Signing in, signing out, the current user, and one-time password links."""

from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE
from app.core.security import hash_password, new_one_time_token
from app.models import User
from tests.factories import make_admin, make_user
from tests.fakes import FrozenClock

PASSWORD = "correct horse battery"
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture()
def employee(db_session: Session) -> User:
    return make_user(db_session, email="asha@example.com", password_hash=PASSWORD_HASH)


def login(client: TestClient, email: str, password: str = PASSWORD):  # noqa: ANN201
    return client.post("/api/auth/login", json={"email": email, "password": password})


# login


def test_login_sets_an_http_only_strict_cookie_and_returns_the_user(
    client: TestClient, employee: User
) -> None:
    response = login(client, "asha@example.com")

    assert response.status_code == 200
    assert response.json()["email"] == "asha@example.com"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie


def test_login_response_never_contains_secrets(client: TestClient, employee: User) -> None:
    response = login(client, "asha@example.com")

    secret_fields = {"password_hash", "password_token_hash", "password_token_expires_at"}
    assert not secret_fields & response.json().keys()
    assert PASSWORD_HASH not in response.text


def test_login_ignores_email_case(client: TestClient, employee: User) -> None:
    assert login(client, "Asha@Example.COM").status_code == 200


@pytest.mark.parametrize(
    ("email", "password"),
    [("asha@example.com", "wrong password"), ("nobody@example.com", PASSWORD)],
)
def test_wrong_credentials_get_the_same_401(
    client: TestClient, employee: User, email: str, password: str
) -> None:
    response = login(client, email, password)

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Wrong email or password."


def test_five_failed_attempts_temporarily_lock_the_account(
    client: TestClient, employee: User, clock: FrozenClock
) -> None:
    for _ in range(5):
        assert login(client, "asha@example.com", "wrong password").status_code == 401

    assert employee.failed_login_attempts == 5
    assert employee.locked_until == clock.now() + timedelta(minutes=15)
    assert login(client, "asha@example.com").status_code == 401

    clock.advance(minutes=15)
    assert login(client, "asha@example.com").status_code == 200
    assert employee.failed_login_attempts == 0
    assert employee.locked_until is None


def test_four_failed_attempts_do_not_lock(client: TestClient, employee: User) -> None:
    for _ in range(4):
        assert login(client, "asha@example.com", "wrong password").status_code == 401

    assert employee.locked_until is None
    assert login(client, "asha@example.com").status_code == 200


def test_a_locked_account_gets_the_same_error_as_a_wrong_password(
    client: TestClient, employee: User
) -> None:
    for _ in range(5):
        login(client, "asha@example.com", "wrong password")

    response = login(client, "asha@example.com")

    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Wrong email or password."


def test_a_wrong_password_after_the_lockout_expires_starts_a_new_count(
    client: TestClient, employee: User, clock: FrozenClock
) -> None:
    for _ in range(5):
        login(client, "asha@example.com", "wrong password")
    clock.advance(minutes=15)

    assert login(client, "asha@example.com", "wrong password").status_code == 401

    assert employee.failed_login_attempts == 1
    assert employee.locked_until is None
    assert login(client, "asha@example.com").status_code == 200


def test_the_lockout_migration_default_matches_the_model(db_session: Session) -> None:
    default = db_session.execute(
        text(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = 'users' AND column_name = 'failed_login_attempts'"
        )
    ).scalar_one()

    assert default == str(User.__table__.c.failed_login_attempts.server_default.arg)


def test_the_lockout_still_holds_one_second_before_it_ends(
    client: TestClient, employee: User, clock: FrozenClock
) -> None:
    for _ in range(5):
        login(client, "asha@example.com", "wrong password")
    clock.advance(minutes=14, seconds=59)

    assert login(client, "asha@example.com").status_code == 401


def test_wrong_passwords_during_a_lockout_do_not_extend_it(
    client: TestClient, employee: User, clock: FrozenClock
) -> None:
    for _ in range(5):
        login(client, "asha@example.com", "wrong password")
    locked_until = employee.locked_until
    clock.advance(minutes=10)

    assert login(client, "asha@example.com", "wrong password").status_code == 401

    assert employee.locked_until == locked_until
    assert employee.failed_login_attempts == 5


@pytest.mark.parametrize("account", ["deactivated", "no password yet"])
def test_failures_on_an_account_that_cannot_sign_in_are_not_counted(
    client: TestClient, db_session: Session, account: str
) -> None:
    if account == "deactivated":
        user = make_user(
            db_session, email="ravi@example.com", password_hash=PASSWORD_HASH, active=False
        )
    else:
        user = make_user(db_session, email="ravi@example.com", password_hash=None)

    assert login(client, "ravi@example.com", "wrong password").status_code == 401

    assert user.failed_login_attempts == 0


def test_successful_login_clears_failures_before_lockout(
    client: TestClient, employee: User
) -> None:
    for _ in range(3):
        assert login(client, "asha@example.com", "wrong password").status_code == 401

    assert login(client, "asha@example.com").status_code == 200
    assert employee.failed_login_attempts == 0
    assert employee.locked_until is None


def test_person_who_has_not_set_a_password_cannot_sign_in(
    client: TestClient, db_session: Session
) -> None:
    make_user(db_session, email="new@example.com", password_hash=None)

    assert login(client, "new@example.com").status_code == 401


def test_deactivated_person_cannot_sign_in(client: TestClient, db_session: Session) -> None:
    make_user(db_session, email="gone@example.com", password_hash=PASSWORD_HASH, active=False)

    assert login(client, "gone@example.com").status_code == 401


def test_login_rejects_a_malformed_email_with_422(client: TestClient) -> None:
    response = client.post("/api/auth/login", json={"email": "not-an-email", "password": "x"})

    assert response.status_code == 422


# current user


def test_me_requires_a_session(client: TestClient) -> None:
    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_me_returns_the_signed_in_user(client: TestClient, employee: User) -> None:
    login(client, "asha@example.com")

    response = client.get("/api/auth/me")

    assert response.status_code == 200
    assert response.json()["id"] == employee.id


def test_tampered_session_is_rejected(client: TestClient) -> None:
    client.cookies.set(SESSION_COOKIE, "not.a.real-token")

    assert client.get("/api/auth/me").status_code == 401


def test_session_expires_after_twelve_hours(
    client: TestClient, employee: User, clock: FrozenClock
) -> None:
    login(client, "asha@example.com")
    clock.advance(hours=12, seconds=1)

    response = client.get("/api/auth/me")

    assert response.status_code == 401
    assert "expired" in response.json()["error"]["message"]


def test_deactivation_ends_an_open_session(
    client: TestClient, db_session: Session, employee: User
) -> None:
    login(client, "asha@example.com")
    employee.is_active = False
    db_session.flush()

    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_the_cookie(client: TestClient, employee: User) -> None:
    login(client, "asha@example.com")

    response = client.post("/api/auth/logout")

    assert response.status_code == 204
    assert (
        "Max-Age=0" in response.headers["set-cookie"]
        or "expires=" in response.headers["set-cookie"].lower()
    )
    assert client.get("/api/auth/me").status_code == 401


# set password from a link


def give_link(db_session: Session, user: User, clock: FrozenClock, hours: int = 72) -> str:
    raw, token_hash = new_one_time_token()
    user.password_token_hash = token_hash
    user.password_token_expires_at = clock.now() + timedelta(hours=hours)
    db_session.flush()
    return raw


def test_link_sets_the_password_and_signs_the_person_in(
    client: TestClient, db_session: Session, clock: FrozenClock
) -> None:
    newcomer = make_user(db_session, email="new@example.com")
    token = give_link(db_session, newcomer, clock)

    response = client.post("/api/auth/set-password", json={"token": token, "password": PASSWORD})

    assert response.status_code == 200
    assert response.json()["has_password"] is True
    assert client.get("/api/auth/me").json()["email"] == "new@example.com"
    assert login(client, "new@example.com").status_code == 200


def test_link_works_only_once(client: TestClient, db_session: Session, clock: FrozenClock) -> None:
    token = give_link(db_session, make_user(db_session), clock)
    client.post("/api/auth/set-password", json={"token": token, "password": PASSWORD})

    again = client.post("/api/auth/set-password", json={"token": token, "password": PASSWORD})

    assert again.status_code == 400
    assert again.json()["error"]["code"] == "invalid_token"


def test_a_new_password_from_a_link_ends_a_lockout(
    client: TestClient, db_session: Session, employee: User, clock: FrozenClock
) -> None:
    for _ in range(5):
        login(client, "asha@example.com", "wrong password")
    token = give_link(db_session, employee, clock)

    new_password = "a brand new passphrase"
    response = client.post(
        "/api/auth/set-password", json={"token": token, "password": new_password}
    )

    assert response.status_code == 200
    assert employee.failed_login_attempts == 0
    assert employee.locked_until is None
    assert login(client, "asha@example.com", new_password).status_code == 200


def test_expired_link_is_rejected(
    client: TestClient, db_session: Session, clock: FrozenClock
) -> None:
    token = give_link(db_session, make_user(db_session), clock, hours=72)
    clock.advance(hours=72)

    response = client.post("/api/auth/set-password", json={"token": token, "password": PASSWORD})

    assert response.status_code == 400


def test_unknown_link_is_rejected(client: TestClient) -> None:
    response = client.post("/api/auth/set-password", json={"token": "x" * 43, "password": PASSWORD})

    assert response.status_code == 400


def test_short_password_is_rejected_with_422(
    client: TestClient, db_session: Session, clock: FrozenClock
) -> None:
    token = give_link(db_session, make_user(db_session), clock)

    response = client.post("/api/auth/set-password", json={"token": token, "password": "short"})

    assert response.status_code == 422


# role guard


def test_admin_and_employee_sessions_carry_their_role(
    db_session: Session, sign_in: Callable[[User], TestClient]
) -> None:
    admin = make_admin(db_session)

    assert sign_in(admin).get("/api/auth/me").json()["role"] == "admin"
