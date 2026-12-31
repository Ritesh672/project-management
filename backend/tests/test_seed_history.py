"""What `seed-sample` adds for phase 2: an archived project, tasks in review, comments,
notifications, issues with their history, and attachments."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.cli import seed_demo, seed_sample
from app.core.config import Settings
from app.core.storage import FileStorage
from app.db.base import Base
from app.mail.mailer import Mailer
from app.models import (
    Attachment,
    Comment,
    Issue,
    IssueEvent,
    Notification,
    Project,
    Task,
    UserNotification,
)
from app.models.enums import NotificationStatus, ProjectStatus, TaskStatus
from app.repositories.users import UserRepository
from app.seed import DEFAULT_DEMO_PASSWORD, seed_people, seed_projects
from app.worker.sender import MailSender
from tests.fakes import FakeMailServer, FrozenClock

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


class FullDisk(FileStorage):
    """Room for one file only."""

    def write(self, key: str, source: BinaryIO, *, at_most: int) -> int:
        """Store the first file and fail on the next."""
        if self.root.exists():
            raise OSError("No space left on device")
        return super().write(key, source, at_most=at_most)


def unwritable(folder: Path) -> FileStorage:
    """Uploads that can't be stored: a file is in the way of their folder."""
    folder.write_text("in the way")
    return FileStorage(folder)


def test_when_files_cant_be_stored_nothing_is_added_and_a_rerun_adds_everything(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(OSError):
        seed_sample(db_session, NO_MAIL, clock, unwritable(tmp_path / "blocked"))

    assert set(rows_in_every_table(db_session).values()) == {0}
    said = capsys.readouterr()
    assert said.out == ""  # nothing is announced that didn't stay
    assert "Nothing was added" in said.err

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0

    assert min(rows_in_every_table(db_session).values()) > 0
    assert "Added Website relaunch" in capsys.readouterr().out


def test_stopped_just_after_the_projects_nothing_is_added_and_a_rerun_adds_everything(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def stopped(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr("app.cli.archive_sample", stopped)
        seed_sample(db_session, NO_MAIL, clock, storage)

    assert set(rows_in_every_table(db_session).values()) == {0}
    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0
    assert min(rows_in_every_table(db_session).values()) > 0


def test_a_file_already_stored_is_removed_when_the_next_one_fails(
    db_session: Session, clock: FrozenClock, tmp_path: Path
) -> None:
    disk = FullDisk(tmp_path / "small")

    with pytest.raises(OSError):
        seed_sample(db_session, NO_MAIL, clock, disk)

    assert list(disk.root.iterdir()) == []
    assert set(rows_in_every_table(db_session).values()) == {0}


def test_as_the_command_runs_it_a_failure_saves_nothing(
    engine: Engine, clock: FrozenClock, tmp_path: Path
) -> None:
    """With a session on the engine, as in `main`, where a commit is a real one."""
    with (
        Session(engine, autoflush=False, expire_on_commit=False) as session,
        pytest.raises(OSError),
    ):
        seed_sample(session, NO_MAIL, clock, FullDisk(tmp_path / "small"))

    with Session(engine) as another:
        assert set(rows_in_every_table(another).values()) == {0}


def test_beside_older_samples_it_says_why_there_is_no_history(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_people(db_session, DEFAULT_DEMO_PASSWORD)
    seed_projects(db_session, clock.today(), clock.timezone)  # as phase 1 left them

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0

    assert db_session.scalar(select(func.count(Issue.id))) == 0
    out = capsys.readouterr().out
    assert "No comments, issues, notifications or attachments were added" in out
    assert "delete those two projects and run this again" in out


def test_a_plain_rerun_says_nothing_about_missing_history(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_sample(db_session, NO_MAIL, clock, storage)
    seed_sample(db_session, NO_MAIL, clock, storage)

    assert "No comments" not in capsys.readouterr().out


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


def test_with_email_on_every_alert_it_queues_is_sent(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mail = {"smtp_host": "mailpit", "smtp_starttls": False, "smtp_from": "T <t@example.com>"}
    settings = Settings(_env_file=None, environment="development", **mail)
    server = FakeMailServer()

    @contextmanager
    def sessions() -> Iterator[Session]:
        yield db_session

    seed_sample(db_session, settings, clock, storage)
    said = capsys.readouterr().out
    clock.advance(hours=1)  # the worker may be started a little later
    MailSender(sessions, clock, settings, Mailer(settings, server)).run_pass()

    told = sorted((str(m["To"]), "Critical" in str(m["Subject"])) for m in server.inbox)
    assert told == [
        ("Asha Rao <asha@example.com>", True),
        ("Meera Rao <meera@example.com>", False),  # the blocked task
        ("Meera Rao <meera@example.com>", True),
    ]
    statuses = Counter(db_session.scalars(select(Notification.status)))
    # the two sample invites were written as already sent and refused
    assert statuses == {NotificationStatus.SENT: 4, NotificationStatus.FAILED: 1}
    assert "Queued 3 alert email(s): 1 about a blocked task, 2 about a Critical issue" in said
    assert "not a real mail server" in said


def test_a_demo_person_who_was_deactivated_stops_only_the_history(
    db_session: Session,
    clock: FrozenClock,
    storage: FileStorage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seed_demo(db_session, "development")
    ravi = UserRepository(db_session).get_by_email("ravi@example.com")
    assert ravi is not None
    ravi.is_active = False
    db_session.commit()

    assert seed_sample(db_session, NO_MAIL, clock, storage) == 0

    assert db_session.scalar(select(func.count(Project.id))) == 4
    assert db_session.scalar(select(func.count(Issue.id))) == 0
    assert "a demo person was deactivated or changed role" in capsys.readouterr().out
