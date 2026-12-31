"""Small builders for test data. Each returns a flushed ORM object with sensible defaults."""

from datetime import UTC, date, datetime
from itertools import count
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AIPlan, Attachment, Issue, Project, Task, User
from app.models.enums import (
    FileType,
    IssueSeverity,
    IssueStatus,
    PlanError,
    PlanSource,
    PlanStatus,
    ProjectStatus,
    Role,
    TaskPriority,
    TaskStatus,
)

_ids = count(1)


def make_user(
    session: Session,
    *,
    name: str = "Asha Rao",
    email: str | None = None,
    role: Role = Role.EMPLOYEE,
    job_role: str | None = "Backend developer",
    capacity: int = 40,
    active: bool = True,
    password_hash: str | None = None,
) -> User:
    """A person; employees get a job role by default, admins don't need one."""
    user = User(
        name=name,
        email=email or f"person{next(_ids)}@example.com",
        role=role,
        job_role=job_role,
        weekly_capacity_hours=capacity,
        is_active=active,
        password_hash=password_hash,
    )
    session.add(user)
    session.flush()
    return user


def make_admin(session: Session, **kwargs: object) -> User:
    """An admin (project manager)."""
    kwargs.setdefault("name", "Meera Admin")
    kwargs.setdefault("job_role", None)
    return make_user(session, role=Role.ADMIN, **kwargs)  # type: ignore[arg-type]


PAUSED_AT = datetime(2027, 1, 8, 6, 0, tzinfo=UTC)


def make_project(
    session: Session,
    *,
    manager: User,
    name: str | None = None,
    start: date = date(2027, 1, 4),
    deadline: date = date(2027, 2, 26),
    status: ProjectStatus = ProjectStatus.ACTIVE,
    created_at: datetime | None = None,
) -> Project:
    """A project managed by `manager`. Pass `created_at` to test date ordering: inside one test
    transaction every row would otherwise get the same now()."""
    project = Project(
        name=name or f"Project {next(_ids)}",
        manager_id=manager.id,
        start_date=start,
        deadline=deadline,
        status=status,
        # the CHECK wants a pause time exactly when paused
        paused_at=PAUSED_AT if status == ProjectStatus.PAUSED else None,
    )
    if created_at is not None:
        project.created_at = created_at
    session.add(project)
    session.flush()
    return project


def make_task(
    session: Session,
    *,
    project: Project,
    assignee: User | None = None,
    title: str = "Build the login page",
    description: str | None = None,
    status: TaskStatus = TaskStatus.TODO,
    priority: TaskPriority = TaskPriority.MEDIUM,
    estimate_hours: float = 4,
    due_date: date | None = None,
    created_at: datetime | None = None,
) -> Task:
    """A task in `project`, at the end of its board column; completed tasks get a completion time
    so the CHECK holds."""
    column = select(func.max(Task.position)).where(
        Task.project_id == project.id, Task.status == status
    )
    task = Task(
        project_id=project.id,
        assignee_id=assignee.id if assignee else None,
        title=title,
        description=description,
        status=status,
        priority=priority,
        estimate_hours=estimate_hours,
        due_date=due_date,
        completed_at=datetime(2027, 1, 10, tzinfo=UTC) if status == TaskStatus.COMPLETED else None,
        position=(session.scalar(column) or 0) + 1,
    )
    if created_at is not None:
        task.created_at = created_at
    session.add(task)
    session.flush()
    return task


def make_plan(
    session: Session,
    *,
    project: Project,
    requested_by: User,
    status: PlanStatus = PlanStatus.QUEUED,
    source: PlanSource = PlanSource.SCOPE,
    input_text: str | None = "A landing page with sign-up and a pricing table.",
    created_at: datetime | None = None,
) -> AIPlan:
    """An AI plan; steps, meeting date and error are filled in when the CHECKs need them."""
    plan = AIPlan(
        project_id=project.id,
        requested_by_id=requested_by.id,
        status=status,
        source=source,
        input_text=input_text,
        steps=["Design", "Build"] if source == PlanSource.STEPS else None,
        meeting_date=date(2027, 1, 8) if source == PlanSource.TRANSCRIPT else None,
        error=PlanError.INTERNAL_ERROR if status == PlanStatus.FAILED else None,
    )
    if created_at is not None:
        plan.created_at = created_at
    session.add(plan)
    session.flush()
    return plan


def make_issue(
    session: Session,
    *,
    project: Project,
    reporter: User,
    assignee: User | None = None,
    task: Task | None = None,
    title: str = "Sign-in fails on Safari",
    severity: IssueSeverity = IssueSeverity.MEDIUM,
    status: IssueStatus = IssueStatus.OPEN,
    created_at: datetime | None = None,
) -> Issue:
    """An issue in `project`; resolved and closed ones get the times the CHECKs want."""
    when = datetime(2027, 1, 10, tzinfo=UTC)
    issue = Issue(
        project_id=project.id,
        reporter_id=reporter.id,
        assignee_id=assignee.id if assignee else None,
        task_id=task.id if task else None,
        title=title,
        severity=severity,
        status=status,
        resolved_at=when if status == IssueStatus.RESOLVED else None,
        closed_at=when if status == IssueStatus.CLOSED else None,
    )
    if created_at is not None:
        issue.created_at = created_at
    session.add(issue)
    session.flush()
    return issue


def make_attachment(
    session: Session,
    *,
    project: Project,
    uploader: User,
    task: Task | None = None,
    filename: str = "photo.png",
    content_type: FileType = FileType.PNG,
    size_bytes: int = 67,
    storage_key: str | None = None,
    created_at: datetime = datetime(2027, 1, 10, tzinfo=UTC),
) -> Attachment:
    """A file's row, on `task` or else on the project itself. It writes no bytes: a test that needs
    them stores them under `storage_key`."""
    attachment = Attachment(
        project_id=project.id,
        task_id=task.id if task else None,
        filename=filename,
        content_type=content_type,
        size_bytes=size_bytes,
        storage_key=storage_key or uuid4().hex,
        uploaded_by_id=uploader.id,
        created_at=created_at,
    )
    session.add(attachment)
    session.flush()
    return attachment
