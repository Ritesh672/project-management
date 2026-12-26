"""Queries for AI plans, which are also the worker's job queue."""

from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.models import AIPlan, Project, Task, User
from app.models.ai_plan import OPEN_STATUSES
from app.models.enums import PlanError, PlanStatus, Role, TaskStatus
from app.repositories.base import Repository


class AIPlanRepository(Repository[AIPlan]):
    """Claiming, progress and clean-up for the plan queue."""

    model = AIPlan

    def claim_next(self) -> AIPlan | None:
        """The oldest queued plan, locked so no other worker takes it; None when none is waiting.

        SKIP LOCKED passes over a plan another session is claiming instead of waiting for it.
        """
        statement = (
            select(AIPlan)
            .where(AIPlan.status == PlanStatus.QUEUED)
            .order_by(AIPlan.created_at, AIPlan.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        return self.session.scalar(statement)

    # For the API (app/services/plans.py)

    def open_plan_id(self, project_id: int) -> int | None:
        """The project's queued, running or ready plan, if it has one."""
        return self.session.scalar(
            select(AIPlan.id).where(
                AIPlan.project_id == project_id, AIPlan.status.in_(OPEN_STATUSES)
            )
        )

    def discard_open(self, project_id: int) -> None:
        """Delete the project's queued, running or ready plan, as Discard does: a running draft
        sees it gone at its next model call and stops (pause, complete)."""
        self.session.execute(
            delete(AIPlan).where(AIPlan.project_id == project_id, AIPlan.status.in_(OPEN_STATUSES))
        )

    def for_project(self, project_id: int, limit: int = 20) -> list[AIPlan]:
        """The project's plans, newest first."""
        return list(
            self.session.scalars(
                select(AIPlan)
                .where(AIPlan.project_id == project_id)
                .order_by(AIPlan.created_at.desc(), AIPlan.id.desc())
                .limit(limit)
            )
        )

    def lock_people(self, user_ids: set[int]) -> dict[int, User]:
        """These people, share-locked in id order so a deactivation can't slip in between the
        check and the insert (and two applies can't deadlock)."""
        if not user_ids:
            return {}
        query = (
            select(User).where(User.id.in_(user_ids)).order_by(User.id).with_for_update(read=True)
        )
        return {user.id: user for user in self.session.scalars(query)}

    def active_employee_ids(self, user_ids: list[int]) -> set[int]:
        """Which of these are active employees."""
        query = select(User.id).where(
            User.id.in_(user_ids), User.role == Role.EMPLOYEE, User.is_active
        )
        return set(self.session.scalars(query))

    def get_for_update(self, plan_id: int) -> AIPlan | None:
        """The plan locked for a change, or None if it was deleted (discarded). Read fresh: a
        copy loaded before the lock may be one another request has since changed."""
        return self.session.scalar(
            select(AIPlan)
            .where(AIPlan.id == plan_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def status_of(self, plan_id: int) -> PlanStatus | None:
        """The plan's status, or None if it was deleted."""
        return self.session.scalar(select(AIPlan.status).where(AIPlan.id == plan_id))

    def set_progress(self, plan_id: int, done: int, total: int) -> None:
        """Record how many parts of a running plan are read."""
        self.session.execute(
            update(AIPlan)
            .where(AIPlan.id == plan_id, AIPlan.status == PlanStatus.RUNNING)
            .values(parts_done=done, parts_total=total)
        )

    def requeue(self, plan_id: int) -> bool:
        """Put a running plan back in the queue (the worker is stopping); False if it's gone."""
        statement = (
            update(AIPlan)
            .where(AIPlan.id == plan_id, AIPlan.status == PlanStatus.RUNNING)
            .values(status=PlanStatus.QUEUED, started_at=None, parts_done=0, parts_total=0)
        )
        return self.session.execute(statement).rowcount == 1

    def fail_running(self, now: datetime) -> list[int]:
        """Mark plans left running (the worker stopped mid-plan) as failed; their ids."""
        statement = (
            update(AIPlan)
            .where(AIPlan.status == PlanStatus.RUNNING)
            .values(status=PlanStatus.FAILED, error=PlanError.WORKER_RESTARTED, finished_at=now)
            .returning(AIPlan.id)
        )
        return list(self.session.scalars(statement))

    def clear_inputs_made_before(self, cutoff: datetime) -> int:
        """Delete the input text of plans made before `cutoff`; how many.

        Queued and running plans keep theirs: they are about to use it (a retried plan is queued
        again with its stored text).
        """
        statement = (
            update(AIPlan)
            .where(
                AIPlan.input_text.is_not(None),
                AIPlan.created_at < cutoff,
                AIPlan.status.not_in((PlanStatus.QUEUED, PlanStatus.RUNNING)),
            )
            .values(input_text=None)
        )
        return self.session.execute(statement).rowcount


class PlanContextRepository:
    """What a draft needs from the database, as plain rows: the project, the team, everyone's
    names (to hide them) and the project's tasks. `app/ai/context.py` turns them into a context."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def project(self, project_id: int) -> Project | None:
        """The project, or None if it was deleted."""
        return self.session.get(Project, project_id)

    def assignable(self) -> list[tuple[int, str, int, float]]:
        """(id, job role, weekly hours, hours in open tasks) of every active employee: the people
        a plan may assign, with the work they already have on any ongoing project (a paused or
        completed project's tasks aren't current work)."""
        open_hours = func.coalesce(
            func.sum(Task.estimate_hours).filter(
                Task.status != TaskStatus.COMPLETED, Project.ongoing
            ),
            0,
        )
        query = (
            select(User.id, User.job_role, User.weekly_capacity_hours, open_hours)
            .outerjoin(Task, Task.assignee_id == User.id)
            .outerjoin(Project, Project.id == Task.project_id)
            .where(User.role == Role.EMPLOYEE, User.is_active, User.job_role.is_not(None))
            .group_by(User.id)
            .order_by(User.id)
        )
        return [
            (i, role, hours, float(queued))
            for i, role, hours, queued in self.session.execute(query)
        ]

    def people(self) -> list[tuple[int, str, str]]:
        """(id, name, email) of everyone, active or not and admins too: anyone's name may be in
        the text."""
        query = select(User.id, User.name, User.email).order_by(User.id)
        return [tuple(row) for row in self.session.execute(query)]  # type: ignore[misc]

    def tasks(self, project_id: int) -> list[tuple[int, str]]:
        """(id, title) of every task on the project, finished ones too."""
        query = select(Task.id, Task.title).where(Task.project_id == project_id).order_by(Task.id)
        return [tuple(row) for row in self.session.execute(query)]  # type: ignore[misc]
