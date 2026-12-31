"""Queries about people."""

from datetime import date, timedelta

from sqlalchemy import Select, case, func, or_, select, update

from app.models import Project, Task, User
from app.models.enums import Role, TaskStatus
from app.repositories.base import Repository, contains_pattern

# (user, open tasks, open estimated hours, overdue tasks)
UserWorkloadRow = tuple[User, int, float, int, float]  # user, open, open hours, overdue, week hours
WEEK_DAYS = 7  # "this week": open work due by a week from today, overdue included


class UserRepository(Repository[User]):
    """Data access for the users table."""

    model = User

    def get_by_email(self, email: str) -> User | None:
        """Emails are stored lowercase, so compare lowercase."""
        return self.session.scalar(select(User).where(User.email == email.lower()))

    def lock(self, user_id: int) -> User:
        """Re-read this user with a row lock held until commit, so two writes can't overwrite
        each other (failed sign-in counts, for example)."""
        query = (
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.session.scalars(query).one()

    def get_by_password_token(self, token_hash: str) -> User | None:
        """The user holding this one-time link, if any."""
        return self.session.scalar(select(User).where(User.password_token_hash == token_hash))

    def list_with_workload(
        self,
        *,
        today: date,
        search: str | None,
        role: Role | None,
        include_inactive: bool,
        limit: int,
        offset: int,
    ) -> tuple[list[UserWorkloadRow], int]:
        """People with their workload in one query (no N+1), plus the total for paging."""
        query = self._with_workload(today)
        if search:
            pattern = contains_pattern(search)
            query = query.where(
                or_(User.name.ilike(pattern, escape="\\"), User.email.ilike(pattern, escape="\\"))
            )
        if role is not None:
            query = query.where(User.role == role)
        if not include_inactive:
            query = query.where(User.is_active.is_(True))
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        # People over capacity this week first: they're who an admin needs to look at.
        over = query.selected_columns.week_hours > User.weekly_capacity_hours
        ordered = query.order_by(case((over, 0), else_=1), User.name, User.id)
        rows = self.session.execute(ordered.limit(limit).offset(offset))
        return [tuple(row) for row in rows], total  # type: ignore[misc]

    def get_with_workload(self, user_id: int, today: date) -> UserWorkloadRow | None:
        """One person with their workload."""
        row = self.session.execute(self._with_workload(today).where(User.id == user_id)).first()
        return tuple(row) if row else None  # type: ignore[return-value]

    def get_for_share(self, user_id: int) -> User | None:
        """Read a person and hold a share lock until commit. A check that depends on their
        role or active flag (can they hold tasks, manage projects?) stays true while the
        transaction acts on it: a concurrent change to that person waits for the commit."""
        return self._locked(user_id, read=True)

    def get_for_update(self, user_id: int) -> User | None:
        """Read a person to change them; waits for any check holding a share lock on them. NO KEY
        UPDATE, as for the admins below: a row that only refers to them (an issue's event, a
        notification) is still inserted, instead of its transaction waiting here while it holds
        an issue this one will unassign."""
        return self._locked(user_id, read=False)

    def hold(self, user_ids: set[int]) -> None:
        """Hold these people until commit, in id order, for rows that will refer to them. KEY SHARE
        is the lock such a row takes itself: only a new email address waits for it."""
        query = select(User.id).where(User.id.in_(user_ids)).order_by(User.id)
        self.session.scalars(query.with_for_update(read=True, key_share=True)).all()

    def lock_active_admin_ids(self) -> set[int]:
        """Ids of the active admins, row-locked until commit, so two admins demoting or
        deactivating each other at the same moment are handled one after the other.
        Locked in id order, so two such transactions can't deadlock. NO KEY UPDATE: an inbox or
        outbox row that references one of them is still inserted, instead of waiting here while
        its transaction holds the person this one locks next."""
        query = (
            select(User.id)
            .where(User.role == Role.ADMIN, User.is_active.is_(True))
            .order_by(User.id)
            .with_for_update(key_share=True)  # FOR NO KEY UPDATE
        )
        return set(self.session.scalars(query))

    def active_ids(self, user_ids: set[int]) -> set[int]:
        """Which of these people are active."""
        if not user_ids:
            return set()
        query = select(User.id).where(User.id.in_(user_ids), User.is_active.is_(True))
        return set(self.session.scalars(query))

    def managed_project_names(self, user_id: int) -> list[str]:
        """Names of the projects this person manages, alphabetically."""
        query = select(Project.name).where(Project.manager_id == user_id).order_by(Project.name)
        return list(self.session.scalars(query))

    def unassign_open_tasks(self, user_id: int) -> int:
        """Leave the person's unfinished tasks unassigned; finished ones keep their history.
        Locked in id order, as a board column being renumbered is, so the two can't deadlock."""
        open_tasks = (
            select(Task.id)
            .where(Task.assignee_id == user_id, Task.status != TaskStatus.COMPLETED)
            .order_by(Task.id)
            .with_for_update(key_share=True)  # FOR NO KEY UPDATE, what the UPDATE itself takes
        )
        task_ids = list(self.session.scalars(open_tasks))
        self.session.execute(update(Task).where(Task.id.in_(task_ids)).values(assignee_id=None))
        return len(task_ids)

    def _locked(self, user_id: int, *, read: bool) -> User | None:
        query = (
            select(User)
            .where(User.id == user_id)
            .with_for_update(read=read, key_share=not read)  # FOR SHARE, or FOR NO KEY UPDATE
            .execution_options(populate_existing=True)  # fresh values, not the cached object
        )
        return self.session.scalar(query)

    @staticmethod
    def _with_workload(today: date) -> Select:
        """Users left-joined to an aggregate of their open tasks (archived projects' left out)."""
        week_end = today + timedelta(days=WEEK_DAYS)
        ongoing = Project.ongoing  # paused, completed or archived work isn't late or this week's
        open_work = (
            select(
                Task.assignee_id.label("user_id"),
                func.count().label("open_tasks"),
                func.sum(Task.estimate_hours).label("open_hours"),
                func.count().filter(ongoing, Task.due_date < today).label("overdue_tasks"),
                func.sum(Task.estimate_hours)
                .filter(ongoing, Task.due_date <= week_end)
                .label("week_hours"),
            )
            .join(Task.project)
            .where(
                Task.assignee_id.is_not(None),
                Task.status != TaskStatus.COMPLETED,
                ~Project.archived,
            )
            .group_by(Task.assignee_id)
            .subquery()
        )
        return select(
            User,
            func.coalesce(open_work.c.open_tasks, 0),
            func.coalesce(open_work.c.open_hours, 0.0),
            func.coalesce(open_work.c.overdue_tasks, 0),
            func.coalesce(open_work.c.week_hours, 0.0).label("week_hours"),
        ).outerjoin(open_work, open_work.c.user_id == User.id)
