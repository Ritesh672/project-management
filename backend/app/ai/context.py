"""What the planner knows about a project when it drafts: dates, the team's job roles and
capacity, everyone's names (to hide them) and the tasks already on the project."""

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.ai.redact import Person
from app.repositories.ai_plans import PlanContextRepository

TRIAL_WEEKS = 6  # try-plan's made-up project


def normalise_role(role: str) -> str:
    """Job roles are free text: compare them ignoring case and extra spaces."""
    return " ".join(role.split()).casefold()


@dataclass(frozen=True)
class TeamMember:
    """Someone the allocator may assign: never their name, only their role and hours, and the
    hours already in their open tasks."""

    id: int
    job_role: str
    weekly_capacity_hours: int
    queued_hours: float = 0


@dataclass(frozen=True)
class ExistingTask:
    """A task already on the project, for the duplicate check."""

    id: int
    title: str


@dataclass(frozen=True)
class PlanContext:
    """Everything a draft depends on besides the admin's text."""

    project_name: str
    project_description: str | None
    start_date: date
    deadline: date
    today: date
    team: list[TeamMember]
    people: list[Person] = field(default_factory=list)
    existing_tasks: list[ExistingTask] = field(default_factory=list)
    # Every active employee, team or not: a person named in a meeting or chosen by the admin may
    # be outside the team the admin picked.
    assignable: list[TeamMember] = field(default_factory=list)

    @property
    def first_day(self) -> date:
        """The first day work can be planned: today or the start date, whichever is later."""
        return max(self.today, self.start_date)

    @property
    def roles(self) -> list[str]:
        """The team's distinct job roles, each as first written (spaces collapsed), sorted."""
        seen: dict[str, str] = {}
        for member in sorted(self.team, key=lambda m: m.id):
            seen.setdefault(normalise_role(member.job_role), " ".join(member.job_role.split()))
        return sorted(seen.values(), key=str.casefold)

    def role_summary(self) -> list[tuple[str, int, int]]:
        """(role, people, weekly hours) per role, for the prompt: sizes, never names."""
        summary: dict[str, list[int]] = {}
        for member in self.team:
            counts = summary.setdefault(normalise_role(member.job_role), [0, 0])
            counts[0] += 1
            counts[1] += member.weekly_capacity_hours
        return [(role, *summary[normalise_role(role)]) for role in self.roles]  # type: ignore[misc]


def load_context(
    session: Session, project_id: int, team_ids: list[int] | None, today: date
) -> PlanContext | None:
    """The context for a plan on this project, or None if the project is gone."""
    rows = PlanContextRepository(session)
    project = rows.project(project_id)
    if project is None:
        return None
    assignable = [TeamMember(*row) for row in rows.assignable()]
    return PlanContext(
        project_name=project.name,
        project_description=project.description,
        start_date=project.start_date,
        deadline=project.deadline,
        today=today,
        team=[m for m in assignable if team_ids is None or m.id in team_ids],
        people=[Person(*row) for row in rows.people()],
        existing_tasks=[ExistingTask(*row) for row in rows.tasks(project_id)],
        assignable=assignable,
    )


def trial_context(session: Session, today: date) -> PlanContext:
    """A made-up project starting today with this server's whole team (for `try-plan`)."""
    rows = PlanContextRepository(session)
    assignable = [TeamMember(*row) for row in rows.assignable()]
    return PlanContext(
        project_name="Trial plan",
        project_description=None,
        start_date=today,
        deadline=today + timedelta(weeks=TRIAL_WEEKS),
        today=today,
        team=assignable,
        people=[Person(*row) for row in rows.people()],
        assignable=assignable,
    )
