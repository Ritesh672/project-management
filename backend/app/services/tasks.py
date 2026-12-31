"""Tasks: finding them, creating them, and the rules for changing them."""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.storage import FileStorage
from app.models import Project, Task, User
from app.models.enums import ProjectStatus, TaskStatus
from app.repositories.attachments import AttachmentRepository
from app.repositories.issues import IssueRepository
from app.repositories.projects import ProjectRepository
from app.repositories.tasks import TaskRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page
from app.schemas.projects import PersonRef
from app.schemas.tasks import (
    ProjectRef,
    ProjectTaskQuery,
    TaskCreate,
    TaskMove,
    TaskQuery,
    TaskRead,
    TaskUpdate,
)
from app.services.inbox import InboxService
from app.services.notifications import NotificationService, is_crucial
from app.services.projects import ProjectService, ensure_not_archived

EMPLOYEE_EDITABLE = {"status", "blocked_reason"}
FROZEN = {  # why an employee can't change a task of a project on hold
    ProjectStatus.PAUSED: (
        "This project is paused, so its tasks can't change until an admin resumes it."
    ),
    ProjectStatus.COMPLETED: (
        "This project is completed, so its tasks can't change unless an admin reopens it."
    ),
}


class TaskService:
    """Admins manage every task. Employees list and move their own, and can open, to read, any
    task of a project they are a member of."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.notifications = NotificationService(session, clock, settings)
        self.inbox = InboxService(session, clock)
        self.tasks = TaskRepository(session)
        self.projects = ProjectRepository(session)
        self.users = UserRepository(session)
        self.issues = IssueRepository(session)
        self.project_service = ProjectService(session, clock)

    # reading

    def search(self, actor: User, query: TaskQuery) -> Page[TaskRead]:
        """Tasks across projects; employees only ever get their own. Archived projects' tasks
        only when an admin asks for that project."""
        return self._search(actor, query, query.project_id)

    def search_project(
        self, actor: User, project_id: int, query: ProjectTaskQuery
    ) -> Page[TaskRead]:
        """A project's tasks; the project must be visible to the actor (404 otherwise)."""
        self.project_service.get_visible(actor, project_id)
        return self._search(actor, query, project_id)

    def _search(
        self, actor: User, query: ProjectTaskQuery, project_id: int | None
    ) -> Page[TaskRead]:
        tasks, total = self.tasks.search(
            query,
            today=self.clock.today(),
            project_id=project_id,
            assignee_scope=None if actor.is_admin else actor.id,
            include_archived=actor.is_admin and project_id is not None,
        )
        return Page(
            items=[self._read(t) for t in tasks],
            total=total,
            limit=query.limit,
            offset=query.offset,
        )

    def get(self, actor: User, task_id: int) -> TaskRead:
        """One task; 404 for an employee outside its project."""
        return self._read(self.get_visible(actor, task_id))

    def get_visible(self, actor: User, task_id: int) -> Task:
        """The task if the actor may open it: admins any, employees those of projects they are a
        member of (404 otherwise, and for an archived project)."""
        task = self.tasks.get_loaded(task_id)
        if task is None or not (
            actor.is_admin
            or (not task.project.archived and self.projects.is_member(task.project_id, actor.id))
        ):
            raise NotFoundError(f"Task {task_id} not found.")
        return task

    # writing

    def create(self, actor: User, project_id: int, data: TaskCreate) -> TaskRead:
        """Add a task to a project (admins only, enforced by the route); not to an archived one."""
        project = self.project_for_change(project_id, places=True)
        self._ensure_assignable(data.assignee_id)
        task = Task(**data.model_dump(exclude={"status"}), project_id=project_id)
        self._set_status(task, data.status)
        self.tasks.add(task)
        self.inbox.tasks_assigned(actor, project, [task])
        self.session.commit()
        return self._read(self._reload(task.id))

    def update(self, actor: User, task_id: int, data: TaskUpdate) -> TaskRead:
        """Apply changes. Employees may move their own tasks and flag them as blocked."""
        task = self._get_changeable(actor, task_id)
        changes = data.model_dump(exclude_unset=True)
        if not actor.is_admin and changes.keys() - EMPLOYEE_EDITABLE:
            raise PermissionDeniedError(
                "Employees can only change a task's status or its blocked flag."
            )
        project = self.project_for_change(task.project_id, places="status" in changes)
        if changes:
            self._ensure_not_frozen(actor, project)
        task = self._get_changeable(actor, task_id)  # as it is now that its project is locked
        self._apply(actor, task, changes)
        self.session.commit()
        return self._read(self._reload(task.id))

    def move(self, actor: User, task_id: int, data: TaskMove) -> TaskRead:
        """Put a card in a column of its project's board, right after `after_id` or at the top.

        A change of column is a change of status, with everything that `update` does for one.
        Whether the actor may move it, then the place, are checked before anything is written.
        """
        task = self._get_changeable(actor, task_id)
        project = self.project_for_change(task.project_id, places=True)
        self._ensure_not_frozen(actor, project)
        task = self._get_changeable(actor, task_id)  # as it is now that its project is locked
        column = self.tasks.column(project.id, data.status)
        placed = _placed(column, task.id, data.after_id)
        if placed == column:
            return self._read(task)  # it is already there
        self._apply(actor, task, {"status": data.status})  # locks people, so before the cards
        self.tasks.lock(placed)  # every card this writes, the moved one too, before the first write
        self.session.flush()  # in its new column before the column is renumbered
        self.tasks.renumber(placed)
        self.session.commit()
        return self._read(self._reload(task.id))

    def _apply(self, actor: User, task: Task, changes: dict[str, Any]) -> None:
        """Change a task the actor may change, with everything that follows from it, telling whoever
        should hear of it included. The one path for edits and moves; the caller holds the project
        and commits. It may insert notification rows, but doesn't update the task: that waits for
        the caller to flush or commit, so a move can lock its cards first."""
        # Only a new assignee is checked: a finished task keeps the person who did it, even
        # after they leave, so re-saving it unchanged must still work.
        reassigned = "assignee_id" in changes and changes["assignee_id"] != task.assignee_id
        if reassigned:
            self._ensure_assignable(changes["assignee_id"])

        new_status = changes.pop("status", None)
        if changes.get("blocked_reason") and (new_status or task.status) == TaskStatus.COMPLETED:
            raise BusinessRuleError(
                "A completed task can't be blocked. Reopen it first.", field="blocked_reason"
            )
        flag_changed = (
            "blocked_reason" in changes and changes["blocked_reason"] != task.blocked_reason
        )
        newly_blocked = flag_changed and not task.blocked_reason and changes["blocked_reason"]
        was_crucial = is_crucial(task)
        for field, value in changes.items():
            setattr(task, field, value)
        moved = new_status is not None and new_status != task.status
        if moved:
            self._set_status(task, new_status)
        if (actor.id == task.assignee_id and (moved or flag_changed)) or (
            reassigned and task.assignee_id is not None
        ):
            # The assignee's last move; a new assignee gets two working days before a late
            # task escalates, counted from when it reached them.
            task.last_activity_at = self.clock.now()
        if task.status != TaskStatus.COMPLETED and not self._can_hold_tasks(task.assignee_id):
            # Reopened work of someone who has since left or become an admin goes back to the
            # pool, as their open tasks did when that happened.
            task.assignee_id = None
        # Who hears of it, once the assignee is settled. These rows refer to people and to this
        # task, so they too come before a move locks its cards.
        if reassigned:
            self.inbox.tasks_assigned(actor, task.project, [task])
        if moved:
            self.inbox.status_changed(actor, task, newly_assigned=reassigned)
        if newly_blocked and task.status != TaskStatus.COMPLETED:
            self.notifications.alert_blocked(task, actor)
        elif task.blocked_reason and not was_crucial and is_crucial(task):
            self.notifications.blocked_task_raised(task, actor)

    def delete(self, task_id: int, storage: FileStorage) -> None:
        """Delete a task and its files (admins only, enforced by the route); not in an archived
        project. The database unlinks its issues (SET NULL), in no particular order, so they are
        locked in id order first. The files go once the delete is saved; the project's lock keeps
        new ones out."""
        task = self.tasks.get(task_id)
        if task is None:
            raise NotFoundError(f"Task {task_id} not found.")
        self.project_for_change(task.project_id)
        task = self.tasks.get_for_delete(task_id)
        if task is None:  # someone else deleted it while this waited
            raise NotFoundError(f"Task {task_id} not found.")
        self.issues.lock_linked(task.id)
        keys = AttachmentRepository(self.session).keys_of_task(task.id)
        self.tasks.delete(task)
        self.session.commit()
        storage.remove(*keys)

    # rules and helpers

    def _set_status(self, task: Task, status: TaskStatus) -> None:
        """Completing records when and clears the blocked flag; reopening clears the time. The card
        goes to the end of its new column (a move then places it).

        The database CHECK enforces that `completed_at` is set exactly when completed.
        """
        task.position = self.tasks.last_position(task.project_id, status) + 1
        task.status = status
        task.completed_at = self.clock.now() if status == TaskStatus.COMPLETED else None
        if status == TaskStatus.COMPLETED:
            task.blocked_reason = None

    def _can_hold_tasks(self, user_id: int | None) -> bool:
        """Only active employees hold open tasks (nobody, None, is fine)."""
        if user_id is None:
            return True
        user = self.users.get_for_share(user_id)  # stays true until this transaction commits
        return user is not None and not user.is_admin and user.is_active

    def _ensure_assignable(self, user_id: int | None) -> None:
        if not self._can_hold_tasks(user_id):
            raise BusinessRuleError(
                f"Person {user_id} is not an active employee, so they can't be assigned.",
                field="assignee_id",
            )

    def project_for_change(self, project_id: int, *, places: bool = False) -> Project:
        """The project, locked so an archive or pause can't land between this check and the
        change; 409 if it is archived. Share-locked, so edits run side by side, unless the change
        `places` a card on the board: then exclusively, so columns are ordered one change at a
        time (an empty column has no row of its own to lock)."""
        lock = self.projects.get_for_update if places else self.projects.get_for_share
        project = lock(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")
        ensure_not_archived(project)
        return project

    @staticmethod
    def _ensure_not_frozen(actor: User, project: Project) -> None:
        """Employees can't change the tasks of a paused or completed project (409)."""
        if not actor.is_admin and not project.ongoing:
            raise ConflictError(FROZEN[project.status])

    def _get_changeable(self, actor: User, task_id: int) -> Task:
        """The task, if the actor may change or move it: admins any, employees their own. One they
        may only open is 403, one they can't is 404."""
        task = self.get_visible(actor, task_id)
        if not actor.is_admin and task.assignee_id != actor.id:
            raise PermissionDeniedError("Only this task's assignee or an admin can change it.")
        return task

    def _reload(self, task_id: int) -> Task:
        self.session.expire_all()
        task = self.tasks.get_loaded(task_id)
        assert task is not None  # just written in this transaction
        return task

    def _read(self, task: Task) -> TaskRead:
        return to_task_read(task, self.clock.today())


def _placed(column: list[int], task_id: int, after_id: int | None) -> list[int]:
    """The column with the card right after `after_id`, or on top."""
    if after_id == task_id:
        raise BusinessRuleError("A card can't follow itself.", field="after_id")
    others = [card for card in column if card != task_id]
    if after_id is not None and after_id not in others:
        raise ConflictError(
            "The card to follow is no longer in that column. Reload the board and try again.",
            field="after_id",
        )
    place = others.index(after_id) + 1 if after_id is not None else 0
    return [*others[:place], task_id, *others[place:]]


def to_task_read(task: Task, today: date) -> TaskRead:
    """A task as the API shows it; "late" and "days until due" use the team's `today`."""
    return TaskRead(
        id=task.id,
        project=ProjectRef(id=task.project.id, name=task.project.name, status=task.project.status),
        assignee=PersonRef.model_validate(task.assignee) if task.assignee else None,
        title=task.title,
        description=task.description,
        job_role=task.job_role,
        status=task.status,
        position=task.position,
        priority=task.priority,
        estimate_hours=task.estimate_hours,
        due_date=task.due_date,
        due_in_days=(task.due_date - today).days if task.due_date else None,
        is_overdue=task.status != TaskStatus.COMPLETED
        and task.due_date is not None
        and task.due_date < today
        and task.project.ongoing,  # nothing in a paused, completed or archived project is late
        blocked_reason=task.blocked_reason,
        source=task.source,
        completed_at=task.completed_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )
