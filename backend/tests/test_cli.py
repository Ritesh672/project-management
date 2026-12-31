"""Server commands: create-admin (once on a new server) and seed-demo (never in production)."""

import smtplib

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import check_mail, create_admin, seed_demo, seed_sample
from app.core.config import Settings
from app.core.errors import ConflictError
from app.core.security import verify_password
from app.core.storage import FileStorage
from app.mail.mailer import Mailer
from app.models import AIPlan, Notification, Project, Task, User, UserNotification
from app.models.enums import PlanSource, PlanStatus, Role
from app.seed import DEFAULT_DEMO_PASSWORD, queue_sample_alerts
from tests.fakes import FakeMailServer, FrozenClock

NO_MAIL = Settings(_env_file=None, environment="development")  # whatever backend/.env says


def test_create_admin_stores_a_hashed_password(db_session: Session) -> None:
    user = create_admin(db_session, "Meera Rao", "Meera@Example.com", "a long password")

    assert user.role == Role.ADMIN
    assert user.email == "meera@example.com"
    assert user.password_hash != "a long password"
    assert verify_password(user.password_hash, "a long password")


def test_create_admin_refuses_a_taken_email(db_session: Session) -> None:
    create_admin(db_session, "Meera Rao", "meera@example.com", "a long password")

    with pytest.raises(ConflictError):
        create_admin(db_session, "Other", "meera@example.com", "another password")


def test_create_admin_refuses_a_short_password(db_session: Session) -> None:
    with pytest.raises(ValidationError):
        create_admin(db_session, "Meera Rao", "meera@example.com", "short")


# seed-demo


def test_seed_demo_adds_people_who_can_sign_in_once(
    db_session: Session, client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    assert seed_demo(db_session, "development") == 0
    assert seed_demo(db_session, "development") == 0

    out = capsys.readouterr().out
    assert "Added meera@example.com, asha@example.com, ravi@example.com." in out
    assert "already exist" in out
    assert f"with the password: {DEFAULT_DEMO_PASSWORD}" in out
    login = {"email": "asha@example.com", "password": DEFAULT_DEMO_PASSWORD}
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_seed_demo_refuses_production(
    db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert seed_demo(db_session, "production") == 1
    assert "never runs in production" in capsys.readouterr().err
    assert db_session.scalars(select(User)).all() == []


# demo data on a production server: only on purpose, and never with the published password

PRODUCTION = NO_MAIL.model_copy(update={"environment": "production"})
DEMO_SECRET = "a lab demo secret"


@pytest.mark.parametrize(
    ("password", "says"),
    [
        (None, "set TASKFLOW_DEMO_PASSWORD"),
        ("short one", "10 or more characters"),
        (DEFAULT_DEMO_PASSWORD, "not the published demo password"),
    ],
)
def test_seed_demo_on_production_needs_its_own_password(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    password: str | None,
    says: str,
) -> None:
    if password is None:
        monkeypatch.delenv("TASKFLOW_DEMO_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", password)

    assert seed_demo(db_session, "production", allow_production=True) == 1

    err = capsys.readouterr().err
    assert says in err and len(err.strip().splitlines()) == 1  # one line that says what to do
    assert db_session.scalars(select(User)).all() == []


def test_seed_demo_on_production_without_the_flag_says_how(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)

    assert seed_demo(db_session, "production") == 1

    assert "--allow-production" in capsys.readouterr().err
    assert db_session.scalars(select(User)).all() == []


def test_seed_demo_on_production_with_the_flag_and_a_password_adds_the_people_once(
    db_session: Session,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)

    assert seed_demo(db_session, "production", allow_production=True) == 0
    assert seed_demo(db_session, "production", allow_production=True) == 0

    out = capsys.readouterr().out
    assert "Added meera@example.com" in out and "already exist" in out
    assert DEMO_SECRET not in out  # names the variable, never prints the password
    assert "your TASKFLOW_DEMO_PASSWORD" in out
    login = {"email": "meera@example.com", "password": DEMO_SECRET}
    assert client.post("/api/auth/login", json=login).status_code == 200


def test_seed_sample_on_production_with_the_flag_adds_the_samples_once(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)

    assert seed_sample(db_session, PRODUCTION, clock, storage, allow_production=True) == 0
    assert seed_sample(db_session, PRODUCTION, clock, storage, allow_production=True) == 0

    assert len(db_session.scalars(select(Project)).all()) == 4
    out = capsys.readouterr().out
    assert DEMO_SECRET not in out
    assert "Sign in as meera@example.com" in out and "your TASKFLOW_DEMO_PASSWORD" in out


def test_seed_sample_on_production_refuses_beside_a_real_project(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A real deployment seeded by mistake never gets fake projects mixed into its own."""
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)
    admin = create_admin(db_session, "Real Admin", "admin@company.example", "a long password")
    db_session.add(
        Project(
            name="Payroll migration",
            manager_id=admin.id,
            start_date=clock.today(),
            deadline=clock.today(),
        )
    )
    db_session.flush()

    assert seed_sample(db_session, PRODUCTION, clock, storage, allow_production=True) == 1

    err = capsys.readouterr().err
    assert "Payroll migration" in err and len(err.strip().splitlines()) == 1
    assert [p.name for p in db_session.scalars(select(Project))] == ["Payroll migration"]
    assert db_session.scalars(select(User).where(User.email == "meera@example.com")).first() is None


def test_on_production_demo_people_who_still_use_the_published_password_stop_it(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Seeded once as development, they would still open with the password in the README."""
    seed_demo(db_session, "development")
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)

    assert seed_demo(db_session, "production", allow_production=True) == 1
    assert seed_sample(db_session, PRODUCTION, clock, storage, allow_production=True) == 1

    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 2 and all("published demo password" in line for line in err)
    assert "meera@example.com" in err[0]
    assert db_session.scalars(select(Project)).all() == []


def test_demo_people_who_already_exist_keep_their_password_and_are_told_so(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", DEMO_SECRET)
    seed_demo(db_session, "production", allow_production=True)
    monkeypatch.setenv("TASKFLOW_DEMO_PASSWORD", "another lab secret")

    assert seed_demo(db_session, "production", allow_production=True) == 0

    assert "keep the password they were given" in capsys.readouterr().out


def test_the_demo_password_minimum_is_the_apps_own() -> None:
    from app.cli import DEMO_PASSWORD_MIN
    from app.schemas.common import PASSWORD_MIN_LENGTH

    assert DEMO_PASSWORD_MIN == PASSWORD_MIN_LENGTH


def test_seed_sample_on_production_without_the_flag_says_how(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert seed_sample(db_session, PRODUCTION, clock, storage) == 1

    assert "--allow-production" in capsys.readouterr().err
    assert db_session.scalars(select(Project)).all() == []


def test_the_command_line_takes_allow_production() -> None:
    from app.cli import build_parser

    parser = build_parser()
    assert parser.parse_args(["seed-demo", "--allow-production"]).allow_production is True
    assert parser.parse_args(["seed-sample"]).allow_production is False


# seed-sample


def test_seed_sample_adds_projects_with_history_once(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0
    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0  # running it again changes nothing

    out = capsys.readouterr().out
    assert "Added Website relaunch, Mobile app beta, Customer portal, Intranet refresh." in out
    assert "already exist" in out
    projects = db_session.scalars(select(Project).order_by(Project.name)).all()
    assert [p.name for p in projects] == [
        "Customer portal",
        "Intranet refresh",
        "Mobile app beta",
        "Website relaunch",
    ]
    tasks = db_session.scalars(select(Task)).all()
    # history: tasks created and completed on different days, so the burnup has a shape
    assert len({t.created_at.date() for t in tasks}) > 5
    assert len({t.completed_at.date() for t in tasks if t.completed_at}) > 3
    assert any(t.blocked_reason for t in tasks)


def test_seed_sample_adds_two_invited_people_whose_emails_were_sent_and_refused_once(
    db_session: Session, client: TestClient, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    seed_sample(db_session, NO_MAIL, clock, storage)
    login = {"email": "meera@example.com", "password": DEFAULT_DEMO_PASSWORD}
    assert client.post("/api/auth/login", json=login).status_code == 200

    people = {p["email"]: p for p in client.get("/api/users").json()["items"]}

    neha, kiran = people["neha@example.com"], people["kiran@example.org"]
    assert (neha["has_password"], neha["invite_email"]["status"]) == (False, "sent")
    assert kiran["invite_email"]["status"] == "failed"
    assert kiran["invite_email"]["error"] == "550 5.1.1 Mailbox does not exist"
    assert neha["role"] == kiran["role"] == "admin"  # hold no tasks, change no plan
    assert len(db_session.scalars(select(Notification)).all()) == 2


def test_seed_sample_gives_the_dashboard_every_health(
    db_session: Session, client: TestClient, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    login = {"email": "meera@example.com", "password": DEFAULT_DEMO_PASSWORD}
    assert client.post("/api/auth/login", json=login).status_code == 200

    body = client.get("/api/dashboard").json()

    assert {p["health"] for p in body["projects"]} == {"on_track", "at_risk", "off_track"}
    assert body["attention"]["over_capacity"] >= 1 and body["attention"]["blocked"] >= 1


def test_seed_sample_adds_a_plan_waiting_for_review_once(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    seed_sample(db_session, NO_MAIL, clock, storage)

    plans = db_session.scalars(select(AIPlan)).all()
    assert len(plans) == 1
    plan = plans[0]
    assert (plan.status, plan.source) == (PlanStatus.READY, PlanSource.SCOPE)
    tasks = plan.result["tasks"]
    codes = {flag["code"] for task in tasks for flag in task["flags"]}
    assert {"no_one_has_role", "looks_like_existing"} <= codes  # designer; the store listing
    assert all(t["assignee_id"] for t in tasks if t["include"] and t["job_role"] != "Designer")
    assert plan.result["ends_on"]
    assert capsys.readouterr().out.count("Added a plan waiting for review") == 1


def test_seed_sample_refuses_production(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        seed_sample(
            db_session, NO_MAIL.model_copy(update={"environment": "production"}), clock, storage
        )
        == 1
    )
    assert "never runs in production" in capsys.readouterr().err
    assert db_session.scalars(select(Project)).all() == []


def test_seed_sample_skips_a_project_whose_name_differs_only_in_case(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_demo(db_session, "development")
    admin = db_session.scalars(select(User).where(User.email == "meera@example.com")).one()
    db_session.add(
        Project(
            name="website relaunch",
            manager_id=admin.id,
            start_date=clock.today(),
            deadline=clock.today(),
        )
    )
    db_session.flush()

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0
    names = sorted(db_session.scalars(select(Project.name)))
    assert names == [
        "Customer portal",
        "Intranet refresh",
        "Mobile app beta",
        "website relaunch",
    ]


def test_check_mail_sends_one_test_email(
    clock: FrozenClock, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FakeMailServer()
    settings = Settings(
        _env_file=None,
        smtp_host="mailpit",
        smtp_port=1025,
        smtp_starttls=False,
        smtp_from="TaskFlow <t@example.com>",
    )

    code = check_mail(settings, "me@example.com", Mailer(settings, server), clock.now())

    assert code == 0
    assert server.addresses() == ["me@example.com"]
    assert server.inbox[0]["Subject"] == "TaskFlow test email"
    assert "Sent to me@example.com through mailpit:1025." in capsys.readouterr().out


def test_check_mail_prints_the_servers_reply_when_it_fails(
    clock: FrozenClock, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FakeMailServer()
    server.refuse_login = smtplib.SMTPAuthenticationError(535, b"5.7.8 Bad credentials")
    settings = Settings(
        _env_file=None,
        smtp_host="smtp.example.com",
        smtp_from="TaskFlow <t@example.com>",
        smtp_username="taskflow",
        smtp_password="s3cret",
    )

    assert check_mail(settings, "me@example.com", Mailer(settings, server), clock.now()) == 1
    out = capsys.readouterr().out
    assert "535 5.7.8 Bad credentials" in out and "s3cret" not in out


def test_check_mail_says_when_email_is_off(
    clock: FrozenClock, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(_env_file=None)

    assert (
        check_mail(settings, "me@example.com", Mailer(settings, FakeMailServer()), clock.now()) == 1
    )
    assert "Email is off" in capsys.readouterr().out


@pytest.mark.parametrize("address", ["josé@example.com", "not-an-address"])
def test_check_mail_says_when_an_address_cant_be_used(
    clock: FrozenClock, capsys: pytest.CaptureFixture[str], address: str
) -> None:
    server = FakeMailServer()
    settings = Settings(
        _env_file=None, smtp_host="mailpit", smtp_starttls=False, smtp_from="T <t@example.com>"
    )

    assert check_mail(settings, address, Mailer(settings, server), clock.now()) == 1
    assert capsys.readouterr().out.startswith("FAIL: ")
    assert server.connections == 0


def blocked_emails(db_session: Session) -> list[Notification]:
    query = select(Notification).where(Notification.kind == "blocked_alert")
    return list(db_session.scalars(query))


def test_the_sample_projects_ring_for_their_blocked_task_with_email_off(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    seed_sample(db_session, NO_MAIL, clock, storage)  # running it again changes nothing

    blocked = db_session.scalars(select(Task).where(Task.blocked_reason.is_not(None))).all()
    query = select(UserNotification).where(UserNotification.kind == "task_blocked")
    rung = db_session.scalars(query).all()
    assert [b.task_id for b in rung] == [t.id for t in blocked] and len(rung) == 1
    assert rung[0].recipient_id == blocked[0].project.manager_id
    assert blocked_emails(db_session) == []
    out = capsys.readouterr().out
    assert out.count("Notified the manager of 1 blocked task(s).") == 1
    assert "email(s)" not in out


def test_the_sample_projects_email_their_blocked_task_when_email_is_on(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings(
        _env_file=None,
        environment="development",
        smtp_host="mailpit",
        smtp_starttls=False,
        smtp_from="T <t@example.com>",
    )

    seed_sample(db_session, settings, clock, storage)

    [email] = blocked_emails(db_session)  # the sample's blocked task is High priority
    assert db_session.get_one(Task, email.task_id).blocked_reason is not None
    assert "Queued 1 blocked alert email(s) for the demo inbox." in capsys.readouterr().out


def test_only_the_named_projects_alert(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)

    assert queue_sample_alerts(db_session, clock, NO_MAIL, ["Mobile app beta"]) == (0, 0)
    assert queue_sample_alerts(db_session, clock, NO_MAIL, ["Website relaunch"]) == (1, 0)
