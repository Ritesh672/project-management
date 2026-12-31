"""Demo people and sample projects for local runs, the tester's checks and the live demo.

    python -m app.cli seed-demo     # people (password: TASKFLOW_DEMO_PASSWORD or the default)
    python -m app.cli seed-sample   # four projects, one archived, with a few weeks of history

Both refuse to run when ENVIRONMENT=production, unless given --allow-production and a
TASKFLOW_DEMO_PASSWORD of the operator's own (app/cli.py). Running either twice changes nothing.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.models import Project, Task, User
from app.models.enums import NotificationKind, Role, TaskPriority, TaskStatus
from app.repositories.notifications import NotificationRepository
from app.repositories.users import UserRepository
from app.services.notifications import NotificationService

DEFAULT_DEMO_PASSWORD = "demo password 1"


@dataclass(frozen=True)
class DemoPerson:
    name: str
    email: str
    role: Role
    job_role: str | None
    hours: int


DEMO_PEOPLE = (
    DemoPerson("Meera Rao", "meera@example.com", Role.ADMIN, None, 40),
    DemoPerson("Asha Rao", "asha@example.com", Role.EMPLOYEE, "Backend developer", 40),
    DemoPerson("Ravi Kumar", "ravi@example.com", Role.EMPLOYEE, "Frontend developer", 32),
)


def seed_people(session: Session, password: str) -> list[str]:
    """Add the demo people who don't exist yet; returns the emails added."""
    users = UserRepository(session)
    added = []
    for person in DEMO_PEOPLE:
        if users.get_by_email(person.email) is not None:
            continue
        users.add(
            User(
                name=person.name,
                email=person.email,
                role=person.role,
                job_role=person.job_role,
                weekly_capacity_hours=person.hours,
                password_hash=hash_password(password),
            )
        )
        added.append(person.email)
    session.commit()
    return added


# sample projects, with history, so the dashboards have something to show; what people did on them
# (comments, issues, notifications) is in app/seed_history.py

ARCHIVED_PROJECT = "Intranet refresh"
SAMPLE_PROJECTS = {
    # name: (description, start offset, deadline offset), offsets in days from today
    "Website relaunch": (
        "New marketing site and sign-up flow, live before the February campaign.",
        -40,
        24,
    ),
    "Mobile app beta": ("First public beta of the mobile app for existing customers.", -5, 60),
    "Customer portal": ("Self-service invoices and account settings for customers.", -60, -3),
    ARCHIVED_PROJECT: ("A new home page and search for the company's intranet.", -150, -60),
}


@dataclass(frozen=True)
class SampleTask:
    project: str
    title: str
    person: str | None  # demo email
    priority: TaskPriority
    status: TaskStatus
    due: int
    hours: float
    created: int
    completed: int | None = None
    blocked: str | None = None


MEERA, ASHA, RAVI = (person.email for person in DEMO_PEOPLE)
H, M, L = TaskPriority.HIGH, TaskPriority.MEDIUM, TaskPriority.LOW
TODO, DOING = TaskStatus.TODO, TaskStatus.IN_PROGRESS
REVIEW, DONE = TaskStatus.REVIEW, TaskStatus.COMPLETED


def people_on_the_published_password(session: Session) -> list[str]:
    """Emails of demo people who still sign in with the default password (seeded once outside
    production): on a production server they would open with the password in the README."""
    emails = [person.email for person in DEMO_PEOPLE]
    people = session.scalars(select(User).where(User.email.in_(emails)).order_by(User.id))
    return [
        person.email
        for person in people
        if person.password_hash and verify_password(person.password_hash, DEFAULT_DEMO_PASSWORD)
    ]


def other_projects(session: Session) -> list[str]:
    """Names of projects that aren't samples, oldest first: a server that has its own work."""
    samples = [name.lower() for name in SAMPLE_PROJECTS]
    query = select(Project.name).where(func.lower(Project.name).not_in(samples))
    return list(session.scalars(query.order_by(Project.created_at, Project.id)))


SAMPLE_TASKS = (
    SampleTask("Website relaunch", "Build the login API", ASHA, H, DOING, -2, 8, -38),
    SampleTask(
        "Website relaunch",
        "Fix password reset email",
        ASHA,
        H,  # High, so that with email on the demo inbox shows a blocked alert
        TODO,
        -1,
        3,
        -30,
        blocked="Waiting for the email provider's API keys",
    ),
    SampleTask("Website relaunch", "Design the landing page", RAVI, H, REVIEW, 3, 12, -38),
    SampleTask("Website relaunch", "Write sign-up copy", RAVI, L, DONE, -10, 4, -38, completed=-12),
    SampleTask("Website relaunch", "Set up analytics events", None, M, TODO, 9, 5, -20),
    SampleTask(
        "Website relaunch", "Accessibility pass on the new pages", ASHA, M, TODO, 14, 6, -14
    ),
    SampleTask("Website relaunch", "Load test the sign-up flow", None, L, TODO, 20, 4, -7),
    SampleTask("Website relaunch", "Migrate the blog", RAVI, M, DONE, -6, 10, -35, completed=-5),
    SampleTask(
        "Website relaunch", "Set up the staging server", ASHA, M, DONE, -25, 6, -40, completed=-27
    ),
    SampleTask(
        "Website relaunch", "Choose the colour scheme", RAVI, L, DONE, -30, 3, -40, completed=-31
    ),
    SampleTask("Mobile app beta", "Review the beta build", ASHA, H, TODO, 0, 3, -4),
    SampleTask("Mobile app beta", "Fix the crash on sign-in", ASHA, M, REVIEW, 4, 5, -3),
    SampleTask("Mobile app beta", "Set up crash reports", ASHA, L, DONE, -1, 2, -5, completed=-1),
    SampleTask("Mobile app beta", "Plan the store listing", RAVI, M, TODO, 12, 4, -2),
    SampleTask(
        "Customer portal", "Build the account page", ASHA, H, DONE, -25, 10, -60, completed=-20
    ),
    SampleTask("Customer portal", "Finish the invoice export", RAVI, H, DOING, -3, 14, -50),
    SampleTask("Customer portal", "Fix the portal search", RAVI, M, TODO, -1, 8, -45),
    SampleTask(ARCHIVED_PROJECT, "Rebuild the home page", RAVI, M, DONE, -90, 12, -150, -95),
    SampleTask(ARCHIVED_PROJECT, "Index the documents", ASHA, H, DONE, -75, 9, -140, -78),
    SampleTask(ARCHIVED_PROJECT, "Train the first teams", ASHA, L, DONE, -62, 3, -100, -63),
)


def seed_projects(session: Session, today: date, timezone: ZoneInfo) -> list[str]:
    """Add the sample projects that don't exist yet, with tasks created and completed on past
    days (the API would stamp everything "now"); returns the names added."""
    users = UserRepository(session)
    manager = users.get_by_email(DEMO_PEOPLE[0].email)
    if manager is None:
        raise ValueError("Run seed-demo first: the sample projects use the demo people.")
    # compared ignoring case, as the unique index on project names does
    wanted = [name.lower() for name in SAMPLE_PROJECTS]
    existing = set(
        session.scalars(
            select(func.lower(Project.name)).where(func.lower(Project.name).in_(wanted))
        )
    )
    noon = time(12)

    def moment(offset: int) -> datetime:
        return datetime.combine(today + timedelta(days=offset), noon, tzinfo=timezone)

    added = []
    for name, (description, start, deadline) in SAMPLE_PROJECTS.items():
        if name.lower() in existing:
            continue
        project = Project(
            name=name,
            description=description,
            manager_id=manager.id,
            start_date=today + timedelta(days=start),
            deadline=today + timedelta(days=deadline),
            created_at=moment(start),
        )
        session.add(project)
        session.flush()
        placed: Counter[TaskStatus] = Counter()  # cards so far in each column of the board
        for t in (t for t in SAMPLE_TASKS if t.project == name):
            placed[t.status] += 1
            person = users.get_by_email(t.person) if t.person else None
            session.add(
                Task(
                    project_id=project.id,
                    assignee_id=person.id if person else None,
                    title=t.title,
                    priority=t.priority,
                    status=t.status,
                    position=placed[t.status],
                    estimate_hours=t.hours,
                    due_date=today + timedelta(days=t.due),
                    created_at=moment(t.created),
                    completed_at=moment(t.completed) if t.completed is not None else None,
                    blocked_reason=t.blocked,
                )
            )
        added.append(name)
    session.commit()
    return added


# A plan waiting for review on "Mobile app beta", as if the AI had drafted it from the scope
# below: the draft goes through the real checks and allocator, so it shows people, dates,
# reasons and flags (a role no one has, a task like one already on the project). No model call.
SAMPLE_PLAN_PROJECT = "Mobile app beta"
SAMPLE_PLAN_SCOPE = (
    "Get the beta into the app stores: a store listing with screenshots, an onboarding flow, "
    "push notifications for order updates, and a feedback form. Fix what beta users report "
    "in the first two weeks before the public launch."
)
SAMPLE_PLAN_ANSWER = {
    "steps": ["Build", "Store launch"],
    "tasks": [
        {
            "step": 1,
            "title": "Build the onboarding screens",
            "description": "Three screens that explain orders, tracking and support; skippable.",
            "job_role": "Frontend developer",
            "estimate_hours": 10,
            "priority": "high",
        },
        {
            "step": 1,
            "title": "Send push notifications for order updates",
            "description": "Order placed, shipped and delivered, with a setting to turn them off.",
            "job_role": "Backend developer",
            "estimate_hours": 12,
            "priority": "high",
        },
        {
            "step": 1,
            "title": "Add the in-app feedback form",
            "description": "A short form that sends the app version and device with the message.",
            "job_role": "Frontend developer",
            "estimate_hours": 5,
            "priority": "medium",
        },
        {
            "step": 2,
            "title": "Design the store screenshots",
            "description": "Six screenshots per store, in both phone sizes.",
            "job_role": "Designer",
            "estimate_hours": 6,
            "priority": "medium",
        },
        {
            "step": 2,
            "title": "Plan the store listing page",
            "description": "Title, short and long description, keywords.",
            "job_role": "Frontend developer",
            "estimate_hours": 4,
            "priority": "low",
        },
        {
            "step": 2,
            "title": "Triage the first beta reports",
            "description": "Group reports by screen and fix the top three crashes.",
            "job_role": "Backend developer",
            "estimate_hours": 8,
            "priority": "high",
        },
    ],
}


def seed_plan(session: Session, today: date) -> bool:
    """Add the sample plan if its project has none yet; True if it was added."""
    from app.ai.allocator import allocate_draft  # the AI modules load only when a plan is seeded
    from app.ai.checks import check_plan_answer
    from app.ai.context import load_context
    from app.models import AIPlan
    from app.models.enums import PlanSource, PlanStatus

    project = session.scalar(
        select(Project).where(func.lower(Project.name) == SAMPLE_PLAN_PROJECT.lower())
    )
    manager = UserRepository(session).get_by_email(DEMO_PEOPLE[0].email)
    if project is None or manager is None:
        return False
    if session.scalar(select(AIPlan.id).where(AIPlan.project_id == project.id)):
        return False
    context = load_context(session, project.id, None, today)
    assert context is not None
    draft = check_plan_answer(
        SAMPLE_PLAN_ANSWER,
        given_steps=None,
        roles=context.roles,
        existing=context.existing_tasks,
        restore=lambda text: text,
    )
    result = {"version": 1, **draft.as_dict(), "stand_ins": {}, "calls": []}
    session.add(
        AIPlan(
            project_id=project.id,
            requested_by_id=manager.id,
            status=PlanStatus.READY,
            source=PlanSource.SCOPE,
            input_text=SAMPLE_PLAN_SCOPE,
            result=allocate_draft(result, context),
            model="sample (no model call)",
        )
    )
    session.commit()
    return True


# two people invited by email, for the People list's invite states (no worker needed)

SAMPLE_INVITES = (
    # name, email, what became of the invite email (None: sent)
    ("Neha Gupta", "neha@example.com", None),
    ("Kiran Rao", "kiran@example.org", "550 5.1.1 Mailbox does not exist"),
)


def seed_invites(session: Session, now: datetime) -> list[str]:
    """Add two invited admins who haven't set a password: one whose invite email went out, one
    whose email the server refused. Admins, so they hold no tasks and change no plan."""
    users = UserRepository(session)
    outbox = NotificationRepository(session)
    added = []
    for name, email, refusal in SAMPLE_INVITES:
        if users.get_by_email(email) is not None:
            continue
        person = users.add(User(name=name, email=email, role=Role.ADMIN))
        sent_at = now - timedelta(hours=2)
        outbox.queue(NotificationKind.INVITE, person.id, f"invite:user:{person.id}:sample", sent_at)
        [row] = outbox.newest_invites([person.id]).values()
        if refusal is None:
            outbox.record_sent([row.id], f"<sample-{person.id}@taskflow.local>", sent_at)
        else:
            outbox.record_failed([row.id], refusal)
        added.append(email)
    session.commit()
    return added


def queue_sample_alerts(
    session: Session, clock: Clock, settings: Settings, project_names: list[str]
) -> tuple[int, int]:
    """The sample projects set their blocked flags directly, so tell their managers as the app
    would have, for the projects named (those just added): how many bells rang, and how many
    emails were queued (High priority tasks, with email on)."""
    service = NotificationService(session, clock, settings)
    blocked = session.scalars(
        select(Task)
        .join(Task.project)
        .where(Project.name.in_(project_names))
        .where(Task.blocked_reason.is_not(None), Task.assignee_id.is_not(None))
    )
    alerts = [service.alert_blocked(task, task.assignee) for task in blocked if task.assignee]
    session.commit()
    return sum(a.rang for a in alerts), sum(a.emailed for a in alerts)
