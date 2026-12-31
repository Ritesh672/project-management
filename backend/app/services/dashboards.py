"""Dashboards: the admin's Home and each project's overview, from grouped queries."""

from datetime import date, timedelta
from itertools import accumulate

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.models import User
from app.models.enums import Health, ProjectStatus
from app.repositories.dashboards import DashboardRepository, DayHours
from app.repositories.projects import ProjectRepository
from app.schemas.dashboards import (
    Attention,
    BurnupPoint,
    Dashboard,
    OverviewPerson,
    PersonLoad,
    ProjectHealthRow,
    ProjectOverview,
    StatusCounts,
    Totals,
)
from app.services.projects import ProjectService
from app.services.tasks import to_task_read

HEALTH_RANK = {Health.OFF_TRACK: 0, Health.AT_RISK: 1, Health.ON_TRACK: 2}
PROJECT_LIMIT = 50  # Home is a dashboard: the full list is on the Projects page


class DashboardService:
    """Numbers for the admin's Home and for a project's overview. Admin-only routes check the
    role; the project overview follows the project's own visibility (employees: their tasks)."""

    def __init__(self, session: Session, clock: Clock) -> None:
        self.clock = clock
        self.repo = DashboardRepository(session)
        self.project_repo = ProjectRepository(session)
        self.projects = ProjectService(session, clock)

    def home(self) -> Dashboard:
        """Totals, attention counts, projects worst first and people most loaded first."""
        today = self.clock.today()
        totals = self.repo.task_totals(today)
        projects = self._project_rows()  # every open project, worst first
        people = [
            PersonLoad(
                id=p.id,
                name=p.name,
                job_role=p.job_role,
                is_active=p.is_active,
                is_employee=p.is_employee,
                weekly_capacity_hours=p.weekly_capacity_hours,
                week_hours=p.week_hours,
                todo=p.todo,
                in_progress=p.in_progress,
                review=p.review,
                completed=p.completed,
                overdue=p.overdue,
            )
            for p in self.repo.people(today)
        ]
        # The team first, most loaded against capacity; then former members, by name.
        people.sort(
            key=lambda p: (
                not _on_team(p),
                -p.week_hours / p.weekly_capacity_hours if _on_team(p) else 0,
                p.name.lower(),
                p.id,
            )
        )
        return Dashboard(
            today=today,
            totals=Totals(
                projects=self.repo.project_count(),
                tasks=totals.tasks,
                todo=totals.todo,
                in_progress=totals.in_progress,
                review=totals.review,
                completed=totals.completed,
            ),
            attention=Attention(
                overdue=totals.overdue,
                blocked=totals.blocked,
                unassigned=totals.unassigned_open,
                over_capacity=sum(
                    _on_team(p) and p.week_hours > p.weekly_capacity_hours for p in people
                ),
            ),
            projects=projects[:PROJECT_LIMIT],
            projects_total=len(projects),
            people=people,
            unassigned=StatusCounts(
                todo=totals.unassigned_todo,
                in_progress=totals.unassigned_in_progress,
                review=totals.unassigned_review,
                completed=totals.unassigned_completed,
            ),
        )

    def _project_rows(self) -> list[ProjectHealthRow]:
        projects = self.repo.open_projects()
        counts = self.project_repo.counts([p.id for p in projects], self.clock.today())
        rows = []
        for project in projects:
            read = self.projects.read(project, counts)
            rows.append(
                ProjectHealthRow(
                    id=read.id,
                    name=read.name,
                    status=read.status,
                    deadline=read.deadline,
                    health=read.health,
                    progress_percent=read.stats.progress_percent,
                    time_elapsed_percent=read.time_elapsed_percent,
                    open_tasks=read.stats.total_tasks - read.stats.completed,
                    overdue=read.stats.overdue,
                )
            )
        # ongoing before paused (on hold isn't an alarm); then worst first, and within a health,
        # furthest behind the calendar first
        rows.sort(
            key=lambda r: (
                r.status == ProjectStatus.PAUSED,
                HEALTH_RANK[r.health],
                r.progress_percent - r.time_elapsed_percent,
                r.deadline,
            )
        )
        return rows

    def project_overview(self, actor: User, project_id: int) -> ProjectOverview:
        """The project (404 if not visible), its people, burnup and what's due soon."""
        project = self.projects.get(actor, project_id)
        today = self.clock.today()
        scope = None if actor.is_admin else actor.id
        people, (todo, in_progress, review, completed) = self.repo.people_on_project(
            project.id, today, scope
        )
        due_soon, due_soon_total = self.repo.due_soon(project.id, today, scope)
        return ProjectOverview(
            project=project,
            people=[
                OverviewPerson(
                    id=i, name=n, todo=t, in_progress=p, review=r, completed=c, overdue=o
                )
                for i, n, t, p, r, c, o in people
            ],
            unassigned=StatusCounts(
                todo=todo, in_progress=in_progress, review=review, completed=completed
            ),
            burnup=self._burnup(project.id, project.start_date, today, scope),
            due_soon=[to_task_read(t, today) for t in due_soon],
            due_soon_total=due_soon_total,
        )

    def _burnup(
        self, project_id: int, start: date, today: date, scope: int | None
    ) -> list[BurnupPoint]:
        """Cumulative scope and completed hours for each day from the start to today. Work
        created or finished before the start counts on the start day."""
        if today < start:
            return []
        zone = self.clock.timezone
        days = [start + timedelta(days=n) for n in range((today - start).days + 1)]
        created = _per_day(self.repo.hours_by_day(project_id, zone, scope, completed=False), days)
        done = _per_day(self.repo.hours_by_day(project_id, zone, scope, completed=True), days)
        return [
            BurnupPoint(date=day, scope_hours=s, completed_hours=c)
            for day, s, c in zip(days, accumulate(created), accumulate(done), strict=True)
        ]


def _on_team(person: PersonLoad) -> bool:
    """Who carries a workload: active employees (not former members or admins)."""
    return person.is_active and person.is_employee


def _per_day(rows: list[DayHours], days: list[date]) -> list[float]:
    """Hours landing on each day; anything before the first day lands on it."""
    by_day = {d: 0.0 for d in days}
    for row in rows:
        day = max(row.day, days[0])
        if day in by_day:  # after today can't happen for real data; ignore it if it does
            by_day[day] += row.hours
    return [by_day[d] for d in days]
