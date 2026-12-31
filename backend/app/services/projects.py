"""Projects: who can see them, creating and editing them, and their progress."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import date

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.storage import FileStorage
from app.core.workdays import add_working_days, working_days_from
from app.models import Project, User
from app.models.enums import ProjectStatus
from app.repositories.ai_plans import AIPlanRepository
from app.repositories.attachments import AttachmentRepository
from app.repositories.issues import IssueRepository
from app.repositories.projects import ProjectCounts, ProjectRepository
from app.repositories.tasks import TaskRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page
from app.schemas.projects import (
    PersonRef,
    ProjectCreate,
    ProjectRead,
    ProjectResumed,
    ProjectStats,
    ProjectUpdate,
)
from app.services.common import unique_or_conflict
from app.services.health import project_health

NAME_UNIQUE = "uq_projects_name_lower"
ON_HOLD_BEFORE = {  # what each state says to an action that it doesn't allow
    ProjectStatus.PAUSED: "This project is already paused.",
    ProjectStatus.COMPLETED: "This project is completed. Reopen it first.",
}
ARCHIVED = "This project is archived. Restore it first."
_NO_TASKS = ProjectCounts(0, 0, 0, 0, 0, 0, 0, 0.0, 0.0)


def ensure_not_archived(project: Project) -> None:
    """An archived project is read-only for everyone until an admin restores it (409)."""
    if project.archived:
        raise ConflictError(ARCHIVED)


def _stats(counts: ProjectCounts) -> ProjectStats:
    """Progress is weighted by estimated hours: a 20-hour task counts more than a 1-hour one.
    Rounded down, so it only reads 100% when every task is done (estimates are at least half
    an hour, so any open task keeps the share below 1)."""
    percent = 100 * counts.hours_completed // counts.hours_total if counts.hours_total else 0
    return ProjectStats(
        total_tasks=counts.total,
        todo=counts.todo,
        in_progress=counts.in_progress,
        review=counts.review,
        completed=counts.completed,
        overdue=counts.overdue,
        progress_percent=int(percent),
    )


class ProjectService:
    """Admins manage projects; employees see the projects they have tasks in.

    Counts follow what the actor sees: whole-project numbers for admins, and only their own
    tasks for employees, so a stat card and the list it filters always agree.
    """

    def __init__(self, session: Session, clock: Clock) -> None:
        self.session = session
        self.clock = clock
        self.projects = ProjectRepository(session)
        self.users = UserRepository(session)

    # reading

    def list(
        self,
        actor: User,
        *,
        search: str | None = None,
        status: ProjectStatus | None = None,
        archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Page[ProjectRead]:
        """Every project for admins; only their own projects for employees. Archived projects
        only with `archived`, and never for employees."""
        if archived and not actor.is_admin:
            return Page(items=[], total=0, limit=limit, offset=offset)
        projects, total = self.projects.find(
            member_id=None if actor.is_admin else actor.id,
            search=search,
            status=status,
            archived=archived,
            limit=limit,
            offset=offset,
        )
        counts = self._counts(actor, [p.id for p in projects])
        items = [self._read(p, counts.get(p.id, _NO_TASKS)) for p in projects]
        return Page(items=items, total=total, limit=limit, offset=offset)

    def get(self, actor: User, project_id: int) -> ProjectRead:
        """One project with its counts, or 404 if it doesn't exist or isn't visible."""
        return self._read_with_counts(actor, self.get_visible(actor, project_id))

    def get_visible(self, actor: User, project_id: int) -> Project:
        """The project if the actor may see it. Employees get 404, not 403, for other projects
        and for archived ones."""
        project = self.projects.get(project_id)
        if project is None or not (
            actor.is_admin
            or (not project.archived and self.projects.is_member(project_id, actor.id))
        ):
            raise NotFoundError(f"Project {project_id} not found.")
        return project

    def members(self, actor: User, project_id: int) -> Sequence[PersonRef]:
        """Who can be mentioned in the project: its members, by name; 404 if it isn't visible."""
        self.get_visible(actor, project_id)
        return [PersonRef.model_validate(person) for person in self.projects.members(project_id)]

    # writing

    def create(self, actor: User, data: ProjectCreate) -> ProjectRead:
        """A new active project; the creating admin manages it unless another admin is named."""
        if self.projects.name_taken(data.name):
            raise self._name_conflict(data.name)
        manager_id = data.manager_id or actor.id
        self._ensure_manager(manager_id)
        project = Project(**data.model_dump(exclude={"manager_id"}), manager_id=manager_id)
        with self._name_unique(data.name):
            self.projects.add(project)
            self.session.commit()
        return self._read_with_counts(actor, project)

    def update(self, actor: User, project_id: int, data: ProjectUpdate) -> ProjectRead:
        """Partial update; the date order is checked against the values that will result. An
        archived project only changes manager, so an admin who leaves can hand it over."""
        project = self._locked(project_id)
        changes = data.model_dump(exclude_unset=True)
        if changes.keys() != {"manager_id"}:
            ensure_not_archived(project)
        if "name" in changes and self.projects.name_taken(changes["name"], except_id=project_id):
            raise self._name_conflict(changes["name"])
        if "manager_id" in changes:
            self._ensure_manager(changes["manager_id"])
        start = changes.get("start_date", project.start_date)
        deadline = changes.get("deadline", project.deadline)
        if deadline < start:
            raise BusinessRuleError(
                "The deadline can't be before the start date.", field="deadline"
            )
        for field, value in changes.items():
            setattr(project, field, value)
        with self._name_unique(project.name):
            self.session.commit()
        return self._read_with_counts(actor, project)

    # pause, resume, complete, reopen, archive, restore (each locks the project row and checks its
    # state inside the lock, so two clicks can't both act; an archived project only restores)

    def pause(self, actor: User, project_id: int) -> ProjectRead:
        """Planning or active becomes paused: its tasks freeze for employees, stop counting as
        late or as this week's work, and get no emails, until it is resumed."""
        project = self._locked(project_id)
        ensure_not_archived(project)
        if not project.ongoing:
            raise ConflictError(ON_HOLD_BEFORE[project.status])
        project.status, project.paused_at = ProjectStatus.PAUSED, self.clock.now()
        AIPlanRepository(self.session).discard_open(project.id)
        self.session.commit()
        return self._read_with_counts(actor, project)

    def resume(self, actor: User, project_id: int) -> ProjectResumed:
        """Paused becomes active, and every open due date and the deadline move later by the
        working days it was paused, so the pause doesn't turn into lateness."""
        project = self._locked(project_id)
        ensure_not_archived(project)
        if project.status == ProjectStatus.COMPLETED:
            raise ConflictError(ON_HOLD_BEFORE[ProjectStatus.COMPLETED])
        if project.status != ProjectStatus.PAUSED or project.paused_at is None:
            raise ConflictError("This project isn't paused.")
        days = working_days_from(self.paused_on(project), self.clock.today())
        tasks = TaskRepository(self.session)
        moved = tasks.open_dated_for_update(project.id) if days else []
        for task in moved:
            task.due_date = add_working_days(task.due_date, days)  # type: ignore[arg-type]
        project.deadline = add_working_days(project.deadline, days)
        project.status, project.paused_at = ProjectStatus.ACTIVE, None
        tasks.restart_grace(project.id, self.clock.now())
        self.session.commit()
        return ProjectResumed(
            project=self._read_with_counts(actor, project),
            moved_working_days=days,
            moved_tasks=len(moved),
        )

    def complete(self, actor: User, project_id: int) -> ProjectRead:
        """Planning, active or paused becomes completed. Open tasks stay as they are; nothing
        moves. A completed project can be reopened."""
        project = self._locked(project_id)
        ensure_not_archived(project)
        if project.status == ProjectStatus.COMPLETED:
            raise ConflictError("This project is already completed.")
        project.status, project.paused_at = ProjectStatus.COMPLETED, None
        AIPlanRepository(self.session).discard_open(project.id)
        self.session.commit()
        return self._read_with_counts(actor, project)

    def reopen(self, actor: User, project_id: int) -> ProjectRead:
        """Completed becomes active. Nothing moves: a deadline that passed meanwhile shows."""
        project = self._locked(project_id)
        ensure_not_archived(project)
        if project.status != ProjectStatus.COMPLETED:
            raise ConflictError("This project isn't completed.")
        project.status = ProjectStatus.ACTIVE
        TaskRepository(self.session).restart_grace(project.id, self.clock.now())
        self.session.commit()
        return self._read_with_counts(actor, project)

    def archive(self, actor: User, project_id: int) -> ProjectRead:
        """Put the project away, whatever its status, recording who and when. It keeps its
        status; its open AI plan is discarded, as on pause."""
        project = self._locked(project_id)
        if project.archived:
            raise ConflictError("This project is already archived.")
        project.archived_at, project.archived_by = self.clock.now(), actor
        AIPlanRepository(self.session).discard_open(project.id)
        self.session.commit()
        return self._read_with_counts(actor, project)

    def restore(self, actor: User, project_id: int) -> ProjectRead:
        """Back exactly as it was: same status, pause time and dates (nothing moves). The
        two-day grace before an escalation starts again, as on resume."""
        project = self._locked(project_id)
        if not project.archived:
            raise ConflictError("This project isn't archived.")
        project.archived_at, project.archived_by = None, None
        TaskRepository(self.session).restart_grace(project.id, self.clock.now())
        self.session.commit()
        return self._read_with_counts(actor, project)

    def paused_on(self, project: Project) -> date:
        """The team's date it was paused on (a pause late on Friday in UTC can be Saturday)."""
        assert project.paused_at is not None
        return project.paused_at.astimezone(self.clock.timezone).date()

    def delete(self, project_id: int, storage: FileStorage) -> None:
        """Delete the project; the database removes its tasks, issues and plans (CASCADE), in no
        particular order, so the tasks and then the issues are locked in id order first. Its files,
        and its tasks', go once that is saved."""
        project = self._locked(project_id)
        TaskRepository(self.session).lock_for_delete(project.id)
        IssueRepository(self.session).lock_for_delete(project.id)
        keys = AttachmentRepository(self.session).keys_of_project(project.id)
        self.projects.delete(project)
        self.session.commit()
        storage.remove(*keys)

    # helpers

    def _locked(self, project_id: int) -> Project:
        project = self.projects.get_for_update(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")
        return project

    def _ensure_manager(self, user_id: int | None) -> None:
        # share-locked: they can't be demoted or deactivated until this transaction commits
        manager = self.users.get_for_share(user_id) if user_id else None
        if manager is None or not manager.is_admin or not manager.is_active:
            raise BusinessRuleError("The manager must be an active admin.", field="manager_id")

    def _name_unique(self, name: str) -> AbstractContextManager[None]:
        """A race on the unique name index still becomes a friendly 409."""
        return unique_or_conflict(self.session, NAME_UNIQUE, self._name_conflict(name))

    @staticmethod
    def _name_conflict(name: str) -> ConflictError:
        return ConflictError(f"A project called '{name}' already exists.", field="name")

    def _counts(self, actor: User, project_ids: Sequence[int]) -> dict[int, ProjectCounts]:
        assignee_id = None if actor.is_admin else actor.id
        return self.projects.counts(project_ids, self.clock.today(), assignee_id=assignee_id)

    def read(self, project: Project, counts: dict[int, ProjectCounts]) -> ProjectRead:
        """A project as the API shows it, from counts already fetched in one grouped query."""
        return self._read(project, counts.get(project.id, _NO_TASKS))

    def _read_with_counts(self, actor: User, project: Project) -> ProjectRead:
        counts = self._counts(actor, [project.id])
        return self._read(project, counts.get(project.id, _NO_TASKS))

    def _read(self, project: Project, counts: ProjectCounts) -> ProjectRead:
        stats = _stats(counts)
        today = self.clock.today()
        if project.status == ProjectStatus.PAUSED and project.paused_at is not None:
            today = min(today, self.paused_on(project))  # time stops while paused
        health, elapsed = project_health(
            project.start_date,
            project.deadline,
            today,
            progress_percent=stats.progress_percent,
            open_tasks=counts.total - counts.completed,
            open_after_deadline=counts.after_deadline,
        )
        return ProjectRead(
            id=project.id,
            name=project.name,
            description=project.description,
            status=project.status,
            start_date=project.start_date,
            deadline=project.deadline,
            paused_at=project.paused_at,
            paused_on=self.paused_on(project) if project.paused_at else None,
            manager=PersonRef.model_validate(project.manager),
            archived_at=project.archived_at,
            archived_by=PersonRef.model_validate(project.archived_by) if project.archived else None,
            stats=stats,
            health=health,
            time_elapsed_percent=elapsed,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )
