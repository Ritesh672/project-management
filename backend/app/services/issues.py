"""Issues: raising them, changing them, and the one table of allowed status moves.

Every change locks in the same order: the project (so it can't be paused or archived meanwhile),
the people (who will hold the issue, and whom its events and notifications name), the task it links
to, and last the issue itself. Its state is read after that lock, so of two simultaneous changes the
second is judged on what the first did, and each event says what really changed
(docs/ARCHITECTURE.md, *Lock order* and *Issues*).
"""

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import Issue, Project, User
from app.models.enums import UNFINISHED_ISSUE_STATUSES, IssueEventKind, IssueStatus
from app.repositories.issues import IssueRepository
from app.repositories.projects import ProjectRepository
from app.repositories.users import UserRepository
from app.schemas.common import Page
from app.schemas.issues import (
    IssueCreate,
    IssueEventRead,
    IssueQuery,
    IssueRead,
    IssueUpdate,
    TaskRef,
)
from app.schemas.projects import PersonRef
from app.schemas.tasks import ProjectRef
from app.services.inbox import ISSUE_STATUS_WORDS, InboxService
from app.services.notifications import NotificationService, is_crucial
from app.services.projects import ProjectService
from app.services.tasks import TaskService

# The one table of moves; anything else is a 409. The API sends each issue's row of it
# (`next_statuses`), so the screens need no copy.
NEXT_STATUSES: dict[IssueStatus, tuple[IssueStatus, ...]] = {
    IssueStatus.OPEN: (IssueStatus.IN_PROGRESS, IssueStatus.RESOLVED, IssueStatus.CLOSED),
    IssueStatus.IN_PROGRESS: (IssueStatus.OPEN, IssueStatus.RESOLVED, IssueStatus.CLOSED),
    IssueStatus.RESOLVED: (IssueStatus.CLOSED, IssueStatus.OPEN),
    IssueStatus.CLOSED: (IssueStatus.OPEN,),
}
ADMIN_ONLY = {"severity", "assignee_id"}  # in an edit


class IssueService:
    """Members raise issues in their projects and see all of them. The reporter may reword one,
    the reporter and the assignee may move it, and admins may do everything."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.issues = IssueRepository(session)
        self.projects = ProjectRepository(session)
        self.users = UserRepository(session)
        self.project_service = ProjectService(session, clock)
        self.tasks = TaskService(session, clock, settings)
        self.inbox = InboxService(session, clock)
        self.notifications = NotificationService(session, clock, settings)

    # reading

    def list(self, actor: User, project_id: int, query: IssueQuery) -> Page[IssueRead]:
        """A project's issues, whoever has them, newest first; 404 if it isn't visible."""
        self.project_service.get_visible(actor, project_id)
        issues, total = self.issues.search(project_id, query)
        items = [to_issue_read(issue) for issue in issues]
        return Page(items=items, total=total, limit=query.limit, offset=query.offset)

    def activity(
        self, actor: User, issue_id: int, *, limit: int, offset: int
    ) -> Page[IssueEventRead]:
        """What happened to the issue, newest first."""
        self.get_visible(actor, issue_id)
        rows, total = self.issues.history(issue_id, limit=limit, offset=offset)
        items = [IssueEventRead.model_validate(row) for row in rows]
        return Page(items=items, total=total, limit=limit, offset=offset)

    def get(self, actor: User, issue_id: int) -> IssueRead:
        """One issue; 404 for an employee outside its project."""
        return to_issue_read(self.get_visible(actor, issue_id))

    def get_visible(self, actor: User, issue_id: int) -> Issue:
        """The issue if the actor may open it: admins any, employees those of projects they are a
        member of (404 otherwise, and for an archived project)."""
        issue = self.issues.get_loaded(issue_id)
        if issue is None or not (
            actor.is_admin
            or (not issue.project.archived and self.projects.is_member(issue.project_id, actor.id))
        ):
            raise self._not_found(issue_id)
        return issue

    # changing

    def create(self, actor: User, project_id: int, data: IssueCreate) -> IssueRead:
        """Raise an issue, open. Whoever raises it says how severe it is; only an admin may give
        it to someone at once."""
        self.project_service.get_visible(actor, project_id)
        if data.assignee_id is not None and not actor.is_admin:
            raise PermissionDeniedError("Only an admin can assign an issue.")
        self._writable_project(actor, project_id)
        if not self._can_hold(project_id, data.assignee_id):
            raise self._unassignable(data.assignee_id)
        if data.task_id is not None and not self.issues.task_to_link(project_id, data.task_id):
            raise self._other_task(data.task_id)
        issue = self.issues.add(
            Issue(
                **data.model_dump(),
                project_id=project_id,
                reporter_id=actor.id,
                status=IssueStatus.OPEN,
            )
        )
        self._record(actor, issue, IssueEventKind.CREATED)
        self.inbox.issue_raised(actor, issue)
        self.notifications.alert_issue(actor, issue, self._manager_and_assignee(issue))
        self.session.commit()
        return self._reread(issue.id)

    def update(self, actor: User, issue_id: int, data: IssueUpdate) -> IssueRead:
        """Apply an edit, with one event for each thing that really changed."""
        issue = self.get_visible(actor, issue_id)
        changes = data.model_dump(exclude_unset=True)
        if not actor.is_admin:
            if issue.reporter_id != actor.id:  # never changes, so it needs no lock
                raise PermissionDeniedError("Only this issue's reporter or an admin can edit it.")
            if changes.keys() & ADMIN_ONLY:
                raise PermissionDeniedError(
                    "Only an admin can change an issue's severity or assignee."
                )
        project = self._writable_project(actor, issue.project_id)
        # Both are looked up (and held) before the issue is locked, but only matter if new: an
        # issue re-saved unchanged keeps a person who has left since it was finished.
        person_id, task_id = changes.get("assignee_id"), changes.get("task_id")
        can_hold = self._can_hold(project.id, person_id)
        self._hold_people(actor, issue, project)
        task = self.issues.task_to_link(project.id, task_id) if task_id else None
        issue = self._locked(issue_id, issue.assignee_id)
        relinked = "task_id" in changes and task_id != issue.task_id
        reassigned = "assignee_id" in changes and person_id != issue.assignee_id
        if relinked and task_id and task is None:
            raise self._other_task(task_id)
        if reassigned and not can_hold:
            raise self._unassignable(person_id)

        wording = {f: changes[f] for f in ("title", "description") if f in changes}
        if any(getattr(issue, field) != value for field, value in wording.items()):
            for field, value in wording.items():
                setattr(issue, field, value)
            self._record(actor, issue, IssueEventKind.EDITED)
        if relinked:
            old = issue.task.title if issue.task else None
            issue.task_id = task_id
            new = task.title if task else None
            self._record(actor, issue, IssueEventKind.LINKED, old, new)
        was_crucial = is_crucial(issue)
        severity = changes.get("severity", issue.severity)
        if severity != issue.severity:
            self._record(actor, issue, IssueEventKind.SEVERITY_CHANGED, issue.severity, severity)
            issue.severity = severity
        if reassigned:
            self._assign(actor, issue, self.users.get(person_id) if person_id else None)
        self._tell_of_edit(
            actor,
            issue,
            new_assignee_id=person_id if reassigned else None,
            became_crucial=is_crucial(issue) and not was_crucial,
        )
        self.session.commit()
        return self._reread(issue.id)

    def change_status(self, actor: User, issue_id: int, status: IssueStatus) -> IssueRead:
        """Move the issue, if the table allows it: its reporter, its assignee or an admin."""
        issue = self.get_visible(actor, issue_id)
        project = self.tasks.project_for_change(issue.project_id)
        can_hold = status != IssueStatus.OPEN or self._can_hold(project.id, issue.assignee_id)
        self._hold_people(actor, issue, project)
        issue = self._locked(issue_id, issue.assignee_id)
        if not actor.is_admin and actor.id not in (issue.reporter_id, issue.assignee_id):
            raise PermissionDeniedError(
                "Only this issue's reporter, its assignee or an admin can change its status."
            )
        self._ensure_writable(actor, project)
        before = issue.status
        if status not in NEXT_STATUSES[before]:
            raise self._not_allowed(before, status)
        reopened = status == IssueStatus.OPEN and before not in UNFINISHED_ISSUE_STATUSES
        self._set_status(issue, status)
        kind = IssueEventKind.REOPENED if reopened else IssueEventKind.STATUS_CHANGED
        self._record(actor, issue, kind, before, status)
        if reopened and issue.assignee_id is not None and not can_hold:
            # As with a reopened task: someone who could no longer be given it doesn't get it back.
            self._assign(actor, issue, None)
        concerned = {issue.reporter_id, issue.assignee_id} - {None}
        self.inbox.issue_moved(actor, issue, self.projects.who_can_open(project.id, concerned))
        self.session.commit()
        return self._reread(issue.id)

    def commented(self, actor: User, issue: Issue) -> None:
        """Note in the history that someone commented (not what: a deleted comment is gone); the
        caller commits."""
        self._record(actor, issue, IssueEventKind.COMMENTED)

    # rules and helpers

    def _tell_of_edit(
        self, actor: User, issue: Issue, *, new_assignee_id: int | None, became_crucial: bool
    ) -> None:
        """A new assignee hears of it. Becoming crucial rings nobody, but is worth an email."""
        emailed: set[int] = set()
        if new_assignee_id is not None:
            self.inbox.issue_assigned(actor, issue, new_assignee_id)
            emailed.add(new_assignee_id)
        if became_crucial:
            emailed |= self._manager_and_assignee(issue)
        self.notifications.alert_issue(actor, issue, emailed)

    @staticmethod
    def _manager_and_assignee(issue: Issue) -> set[int]:
        return {issue.project.manager_id, issue.assignee_id} - {None}

    def _set_status(self, issue: Issue, status: IssueStatus) -> None:
        """The status and its times: resolved is remembered once closed, reopening clears both.
        The database CHECKs enforce the same."""
        now = self.clock.now()
        issue.status = status
        issue.closed_at = now if status == IssueStatus.CLOSED else None
        if status != IssueStatus.CLOSED:
            issue.resolved_at = now if status == IssueStatus.RESOLVED else None

    def _assign(self, actor: User, issue: Issue, person: User | None) -> None:
        old = issue.assignee.name if issue.assignee else None
        issue.assignee_id = person.id if person else None
        new = person.name if person else None
        self._record(actor, issue, IssueEventKind.ASSIGNED, old, new)

    def _record(
        self,
        actor: User,
        issue: Issue,
        kind: IssueEventKind,
        old: str | None = None,
        new: str | None = None,
    ) -> None:
        self.issues.record(issue, actor, kind, self.clock.now(), old=old, new=new)

    def _can_hold(self, project_id: int, user_id: int | None) -> bool:
        """Whether they can be given an unfinished issue, or get one back on reopening: an active
        employee, as with tasks, and a member of the project, because nobody else could open it
        (nobody, None, is fine). Membership is only checked then: someone who loses their last
        task in the project keeps the issue, until an admin gives it to someone else."""
        if user_id is None:
            return True
        user = self.users.get_for_share(user_id)  # stays true until this transaction commits
        return (
            user is not None
            and user.is_active
            and not user.is_admin
            and self.projects.is_member(project_id, user_id)
        )

    def _writable_project(self, actor: User, project_id: int) -> Project:
        """The project, share-locked so it can't be paused or archived before the change is
        saved; 409 if it is archived, or for an employee on hold."""
        project = self.tasks.project_for_change(project_id)
        self._ensure_writable(actor, project)
        return project

    @staticmethod
    def _ensure_writable(actor: User, project: Project) -> None:
        if not actor.is_admin and not project.ongoing:
            raise ConflictError(
                f"This project is {project.status.value}, so only admins can change its issues."
            )

    def _hold_people(self, actor: User, issue: Issue, project: Project) -> None:
        """Hold everyone the change may write a row about, before the issue is locked: people come
        first. Otherwise someone getting a new email address while they are deactivated would wait
        for the issue, and this change for them."""
        people = {actor.id, project.manager_id, issue.reporter_id, issue.assignee_id}
        self.users.hold(people - {None})

    def _locked(self, issue_id: int, assignee_id: int | None) -> Issue:
        """The issue as it is now, locked. 409 if it went from `assignee_id`, the person checked and
        held, to someone else while this waited; being left with nobody is fine."""
        issue = self.issues.get_for_change(issue_id)
        if issue is None:
            raise self._not_found(issue_id)
        if issue.assignee_id not in (None, assignee_id):
            raise ConflictError("This issue changed a moment ago. Reload and try again.")
        return issue

    def _reread(self, issue_id: int) -> IssueRead:
        self.session.expire_all()
        issue = self.issues.get_loaded(issue_id)
        assert issue is not None  # just written in this transaction
        return to_issue_read(issue)

    @staticmethod
    def _not_found(issue_id: int) -> NotFoundError:
        return NotFoundError(f"Issue {issue_id} not found.")

    @staticmethod
    def _other_task(task_id: int) -> BusinessRuleError:
        return BusinessRuleError(f"Task {task_id} isn't in this project.", field="task_id")

    @staticmethod
    def _unassignable(user_id: int | None) -> BusinessRuleError:
        return BusinessRuleError(
            f"Person {user_id} is not an active employee with a task in this project, "
            "so they can't be assigned.",
            field="assignee_id",
        )

    @staticmethod
    def _not_allowed(before: IssueStatus, wanted: IssueStatus) -> ConflictError:
        if wanted == before:
            return ConflictError(f"This issue is already {ISSUE_STATUS_WORDS[before]}.")
        nexts = ", ".join(ISSUE_STATUS_WORDS[status] for status in NEXT_STATUSES[before])
        return ConflictError(f"This issue is {ISSUE_STATUS_WORDS[before]}: it can move to {nexts}.")


def to_issue_read(issue: Issue) -> IssueRead:
    """An issue as the API shows it, with where it can go next."""
    project = issue.project
    return IssueRead(
        id=issue.id,
        project=ProjectRef(id=project.id, name=project.name, status=project.status),
        task=TaskRef.model_validate(issue.task) if issue.task else None,
        title=issue.title,
        description=issue.description,
        reporter=PersonRef.model_validate(issue.reporter),
        assignee=PersonRef.model_validate(issue.assignee) if issue.assignee else None,
        severity=issue.severity,
        status=issue.status,
        next_statuses=list(NEXT_STATUSES[issue.status]),
        resolved_at=issue.resolved_at,
        closed_at=issue.closed_at,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )
