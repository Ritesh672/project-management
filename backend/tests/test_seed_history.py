"""What `seed-sample` adds for phase 2: an archived project, tasks in review, comments,
notifications, issues with their history, and attachments."""

from collections import Counter

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.cli import seed_demo, seed_sample
from app.core.config import Settings
from app.core.storage import FileStorage
from app.db.base import Base
from app.models import (
    Attachment,
    Comment,
    Issue,
    IssueEvent,
    Notification,
    Project,
    Task,
    User,
    UserNotification,
)
from app.models.enums import NotificationKind, ProjectStatus, TaskStatus
from app.repositories.users import UserRepository
from app.seed import DEFAULT_DEMO_PASSWORD
from tests.fakes import FrozenClock

NO_MAIL = Settings(_env_file=None, environment="development")  # whatever backend/.env says


def sign_in_as(client: TestClient, email: str) -> None:
    login = {"email": email, "password": DEFAULT_DEMO_PASSWORD}
    assert client.post("/api/auth/login", json=login).status_code == 200


def rows_in_every_table(session: Session) -> dict[str, int]:
    return {
        table.name: session.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


def test_running_it_again_adds_no_row_to_any_table(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0
    before = rows_in_every_table(db_session)
    clock.advance(days=1)

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0

    assert rows_in_every_table(db_session) == before
    assert min(before.values()) > 0, "a table the demo data leaves empty"


def test_on_production_without_the_flag_it_adds_nothing(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    production = NO_MAIL.model_copy(update={"environment": "production"})

    assert seed_sample(db_session, production, clock, storage) == 1

    assert set(rows_in_every_table(db_session).values()) == {0}


def test_one_project_was_completed_and_then_archived(
    db_session: Session, client: TestClient, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    sign_in_as(client, "meera@example.com")

    [archived] = client.get("/api/projects?archived=true").json()["items"]
    active = client.get("/api/projects").json()["items"]

    assert archived["name"] == "Intranet refresh"
    assert archived["archived_by"]["name"] == "Meera Rao"
    assert archived["status"] == ProjectStatus.COMPLETED
    assert archived["deadline"] < archived["archived_at"][:10] < clock.today().isoformat()
    assert archived["stats"]["total_tasks"] == archived["stats"]["completed"] == 3
    assert "Intranet refresh" not in {project["name"] for project in active}


def test_two_tasks_wait_for_review(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)

    review = db_session.scalars(select(Task).where(Task.status == TaskStatus.REVIEW))

    assert {task.title for task in review} == {
        "Design the landing page",
        "Fix the crash on sign-in",
    }


def test_comments_on_tasks_and_issues_reach_the_people_they_mention(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)

    comments = db_session.scalars(select(Comment)).all()
    mentions = db_session.scalars(
        select(UserNotification).where(UserNotification.kind == "mentioned")
    ).all()

    assert {bool(comment.task_id) for comment in comments} == {True, False}
    assert all("@" in comment.body for comment in comments)
    assert len(mentions) == len(comments)  # each names one person
    assert all(comment.created_at < clock.now() for comment in comments)


def test_each_person_has_notifications_and_only_recent_ones_are_unread(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)

    for email in ("meera@example.com", "asha@example.com", "ravi@example.com"):
        person = UserRepository(db_session).get_by_email(email)
        assert person is not None
        rows = db_session.scalars(
            select(UserNotification).where(UserNotification.recipient_id == person.id)
        ).all()
        read = [row for row in rows if row.read_at]
        unread = [row for row in rows if not row.read_at]
        assert read and unread, email
        assert max(r.created_at for r in read) < min(r.created_at for r in unread)
        assert all(r.created_at <= r.read_at <= clock.now() for r in read if r.read_at)


def test_issues_cover_every_status_and_severity_with_their_history(
    db_session: Session, client: TestClient, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    sign_in_as(client, "meera@example.com")
    project = db_session.scalars(select(Project).where(Project.name == "Website relaunch")).one()

    issues = client.get(f"/api/projects/{project.id}/issues").json()["items"]

    assert Counter(issue["status"] for issue in issues) == {
        "open": 2,
        "in_progress": 1,
        "resolved": 1,
        "closed": 1,
    }
    assert {issue["severity"] for issue in issues} == {"low", "medium", "high", "critical"}
    assert {issue["assignee"] is None for issue in issues} == {True, False}
    closed = next(issue for issue in issues if issue["status"] == "closed")
    events = client.get(f"/api/issues/{closed['id']}/activity").json()["items"]
    assert [event["kind"] for event in reversed(events)] == [
        "created",
        "assigned",
        "status_changed",
        "commented",
        "reopened",
        "status_changed",
        "status_changed",
    ]


def test_an_image_and_a_pdf_are_attached_and_open(
    db_session: Session, client: TestClient, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    sign_in_as(client, "asha@example.com")

    rows = db_session.scalars(select(Attachment).order_by(Attachment.filename)).all()

    assert [(r.filename, r.uploaded_by.name, r.task_id is None) for r in rows] == [
        ("landing-page-sketch.png", "Ravi Kumar", False),
        ("launch-checklist.pdf", "Meera Rao", True),
    ]
    png, pdf = (client.get(f"/api/attachments/{row.id}/file") for row in rows)
    assert (png.status_code, png.headers["content-type"]) == (200, "image/png")
    assert (pdf.status_code, pdf.headers["content-type"]) == (200, "application/pdf")
    start = int(pdf.content.split(b"startxref\n")[1].split()[0])
    assert pdf.content[start:].startswith(b"xref")  # where a reader looks for the pages
    assert all(row.created_at < clock.now() for row in rows)


def test_an_issue_is_as_old_as_its_history(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)

    for issue in db_session.scalars(select(Issue).execution_options(populate_existing=True)):
        when = db_session.scalars(
            select(IssueEvent.created_at)
            .where(IssueEvent.issue_id == issue.id)
            .order_by(IssueEvent.created_at)
        ).all()
        assert issue.created_at == when[0]
        assert when[0] <= issue.updated_at <= clock.now()


def test_with_email_on_the_critical_issue_reaches_the_manager_and_its_assignee(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    mail = {"smtp_host": "mailpit", "smtp_starttls": False, "smtp_from": "T <t@example.com>"}
    settings = Settings(_env_file=None, environment="development", **mail)

    seed_sample(db_session, settings, clock, storage)

    told = db_session.scalars(
        select(User.email)
        .join(Notification, Notification.recipient_id == User.id)
        .where(Notification.kind == NotificationKind.ISSUE_ALERT)
        .order_by(User.email)
    )
    assert list(told) == ["asha@example.com", "meera@example.com"]


def test_a_demo_person_who_was_deactivated_stops_only_the_history(
    db_session: Session, clock: FrozenClock, storage: FileStorage
) -> None:
    seed_demo(db_session, "development")
    ravi = UserRepository(db_session).get_by_email("ravi@example.com")
    assert ravi is not None
    ravi.is_active = False
    db_session.flush()

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0

    assert db_session.scalar(select(func.count(Project.id))) == 4
    assert db_session.scalar(select(func.count(Issue.id))) == 0
