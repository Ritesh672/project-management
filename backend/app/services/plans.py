"""Plan with AI over the API: ask, follow, re-plan, approve, retry, discard.

The worker drafts (app/worker); this service only queues plans and handles the review. Every
change locks the plan row first, so a double click or two admins can't apply a plan twice, and
applying share-locks the chosen people so a deactivation can't slip in between check and insert.
"""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.ai.allocator import allocate_draft
from app.ai.context import load_context
from app.ai.plan_errors import MESSAGES
from app.ai.transcript import normalise
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import (
    AIUnavailableError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
)
from app.models import AIPlan, Project, Task, User
from app.models.enums import PlanSource, PlanStatus, ProjectStatus, Role, TaskSource, TaskStatus
from app.repositories.ai_plans import AIPlanRepository
from app.repositories.projects import ProjectRepository
from app.repositories.tasks import TaskRepository
from app.schemas.plans import DraftEdits, PlanApplied, PlanCreate, PlanDraft, PlanRead
from app.services.common import unique_or_conflict
from app.services.inbox import InboxService
from app.services.projects import ensure_not_archived

PLANNABLE = (ProjectStatus.PLANNING, ProjectStatus.ACTIVE)
DESCRIPTION_CHARS = 5_000  # tasks.description
TRANSCRIPT_TIDY_CHARS = 100_000  # a normalised transcript (about two hours of talk)
NO_KEY = "AI planning is off on this server. You can still add tasks by hand."
_EDITABLE = ("title", "description", "job_role", "estimate_hours", "priority", "include")


def prepare_text(source: PlanSource, text: str) -> str:
    """The text as stored and sent: a transcript in one tidy format (app/ai/transcript.py)."""
    return normalise(text) if source == PlanSource.TRANSCRIPT else text


class PlanService:
    """Queue plans and handle the review; admins only (enforced by the routes)."""

    def __init__(self, session: Session, clock: Clock, settings: Settings) -> None:
        self.session = session
        self.clock = clock
        self.settings = settings
        self.plans = AIPlanRepository(session)
        self.inbox = InboxService(session, clock)

    def create(self, actor: User, project_id: int, data: PlanCreate) -> PlanRead:
        """Queue a plan for the worker. One open plan per project."""
        project = self._plannable(project_id)
        self._ensure_ai()
        if data.meeting_date is not None and data.meeting_date > self.clock.today():
            raise BusinessRuleError(
                "The meeting date can't be in the future.", field="meeting_date"
            )
        if data.team_ids is not None:
            not_employees = set(data.team_ids) - self.plans.active_employee_ids(data.team_ids)
            if not_employees:
                raise BusinessRuleError(
                    "The team can only hold active employees "
                    f"(not {', '.join(map(str, sorted(not_employees)))}).",
                    field="team_ids",
                )
        text = prepare_text(data.source, data.text)
        if data.source == PlanSource.TRANSCRIPT and not text.strip():
            raise BusinessRuleError(
                "The transcript has no lines of talk in it, only timings or headers.", field="text"
            )
        if data.source == PlanSource.TRANSCRIPT and len(text) > TRANSCRIPT_TIDY_CHARS:
            raise BusinessRuleError(
                f"The transcript is too long: at most {TRANSCRIPT_TIDY_CHARS:,} characters once "
                "timing lines are removed (about two hours). Split the meeting.",
                field="text",
            )
        self._ensure_no_open_plan(project.id)
        plan = AIPlan(
            project_id=project.id,
            requested_by_id=actor.id,
            source=data.source,
            input_text=text,
            steps=data.steps,
            team_ids=data.team_ids,
            meeting_date=data.meeting_date,
        )
        with unique_or_conflict(
            self.session, "uq_ai_plans_one_open_plan", lambda: self._busy(project.id)
        ):
            self.session.add(plan)
            self.session.commit()
        return self.read(plan)

    def list(self, project_id: int) -> list[PlanRead]:
        """The project's plans, newest first."""
        self._project(project_id)
        return [self.read(plan) for plan in self.plans.for_project(project_id)]

    def get(self, plan_id: int) -> PlanRead:
        return self.read(self._plan(plan_id))

    def allocate(self, plan_id: int, edits: DraftEdits) -> PlanRead:
        """Re-plan dates: apply the admin's edits and place the draft again; saves it."""
        plan = self._locked_ready(plan_id)
        result = self._merged(plan, edits)
        context = load_context(self.session, plan.project_id, plan.team_ids, self.clock.today())
        if context is None:
            raise NotFoundError(f"Project {plan.project_id} not found.")
        plan.result = allocate_draft(result, context)
        self.session.commit()
        return self.read(plan)

    def apply(self, actor: User, plan_id: int, edits: DraftEdits) -> PlanApplied:
        """Create the ticked tasks, as edited, all or none, and tell each person once; the plan's
        text is deleted."""
        # The project before the plan, the order pause and complete lock them in (they discard
        # the open plan), so the two wait for each other instead of deadlocking.
        project = self._plannable(self._plan(plan_id).project_id)
        plan = self._locked_ready(plan_id)
        result = self._merged(plan, edits)
        chosen = [(i, t) for i, t in enumerate(result["tasks"]) if t["include"]]
        if not chosen:
            raise BusinessRuleError("Tick at least one task to create.", field="tasks")
        people = self.plans.lock_people({t["assignee_id"] for _, t in chosen if t["assignee_id"]})
        problems = [
            {"field": f"tasks.{i}.assignee_id", "message": "This person can no longer be assigned."}
            for i, t in chosen
            if t["assignee_id"] is not None and not _can_hold_tasks(people.get(t["assignee_id"]))
        ]
        if problems:
            raise BusinessRuleError(
                "Some people chosen can no longer be assigned. Choose someone else, or Re-plan "
                "dates.",
                problems,
            )
        last = TaskRepository(self.session).last_position(project.id, TaskStatus.TODO)
        created = [
            self._task(project, plan, task, position)
            for position, (_, task) in enumerate(chosen, start=last + 1)
        ]
        self.session.add_all(created)
        self.session.flush()
        self.inbox.tasks_assigned(actor, project, created)
        plan.status = PlanStatus.APPLIED
        plan.input_text = None
        plan.result = result | {"created_task_ids": [task.id for task in created]}
        self.session.commit()
        return PlanApplied(created=len(created), task_ids=[task.id for task in created])

    def retry(self, plan_id: int) -> PlanRead:
        """Try again: queue a failed plan again with its stored text."""
        self._plannable(self._plan(plan_id).project_id)  # project before plan, as in apply
        plan = self._locked(plan_id)
        if plan.status != PlanStatus.FAILED:
            raise ConflictError("Only a failed plan can be tried again.")
        if plan.input_text is None:
            raise ConflictError("This plan's text has been deleted. Start a new plan.")
        self._ensure_ai()
        self._ensure_no_open_plan(plan.project_id)
        plan.status = PlanStatus.QUEUED
        plan.error = plan.result = plan.model = None
        plan.started_at = plan.finished_at = None
        plan.parts_done = plan.parts_total = 0
        project_id = plan.project_id
        with unique_or_conflict(
            self.session, "uq_ai_plans_one_open_plan", lambda: self._busy(project_id)
        ):
            self.session.commit()
        return self.read(plan)

    def discard(self, plan_id: int) -> None:
        """Discard a plan, and its text with it (any state but applied)."""
        plan = self._locked(plan_id)
        if plan.status == PlanStatus.APPLIED:
            raise ConflictError("This plan's tasks were created; delete the tasks instead.")
        self.session.delete(plan)
        self.session.commit()

    def read(self, plan: AIPlan) -> PlanRead:
        result = plan.result or {}
        draft = PlanDraft.model_validate(result) if "tasks" in result else None
        return PlanRead(
            id=plan.id,
            project_id=plan.project_id,
            status=plan.status,
            source=plan.source,
            steps=plan.steps,
            team_ids=plan.team_ids,
            meeting_date=plan.meeting_date,
            parts_done=plan.parts_done,
            parts_total=plan.parts_total,
            model=plan.model,
            error=plan.error,
            error_message=MESSAGES[plan.error] if plan.error else None,
            has_text=plan.input_text is not None,
            draft=draft,
            calls=result.get("calls", []),
            created_at=plan.created_at,
            started_at=plan.started_at,
            finished_at=plan.finished_at,
        )

    # Helpers

    def _ensure_ai(self) -> None:
        if self.settings.llm_api_key is None:
            raise AIUnavailableError(NO_KEY)

    def _ensure_no_open_plan(self, project_id: int) -> None:
        if self.plans.open_plan_id(project_id) is not None:
            raise self._busy(project_id)

    def _busy(self, project_id: int) -> ConflictError:
        open_id = self.plans.open_plan_id(project_id)
        return ConflictError(
            "This project already has a plan in progress or waiting for review.",
            {"plan_id": open_id},
        )

    def _project(self, project_id: int) -> Project:
        project = self.session.get(Project, project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")
        return project

    def _plannable(self, project_id: int) -> Project:
        """The project, locked so a pause, completion or archive can't land before this
        transaction's tasks or plan are saved, and so nothing else places cards while a plan's
        tasks join the board. An archived project can't be planned (409)."""
        project = ProjectRepository(self.session).get_for_update(project_id)
        if project is None:
            raise NotFoundError(f"Project {project_id} not found.")
        ensure_not_archived(project)
        if project.status not in PLANNABLE:
            raise ConflictError(f"A {project.status.value} project can't be planned.")
        return project

    def _plan(self, plan_id: int) -> AIPlan:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {plan_id} not found.")
        return plan

    def _locked(self, plan_id: int) -> AIPlan:
        plan = self.plans.get_for_update(plan_id)
        if plan is None:
            raise NotFoundError(f"Plan {plan_id} not found.")
        return plan

    def _locked_ready(self, plan_id: int) -> AIPlan:
        plan = self._locked(plan_id)
        if plan.status != PlanStatus.READY or not plan.result or "tasks" not in plan.result:
            raise ConflictError(f"This plan is {plan.status.value}, not ready for review.")
        return plan

    def _merged(self, plan: AIPlan, edits: DraftEdits) -> dict[str, Any]:
        """The stored draft with the admin's edits. A person or date the admin changed becomes
        theirs (source `admin`), which Re-plan dates keeps; clearing one lets the allocator
        decide."""
        result = dict(plan.result or {})
        tasks = [dict(task) for task in result["tasks"]]
        if len(edits.tasks) != len(tasks):
            raise BusinessRuleError(
                f"Send all {len(tasks)} tasks of the draft, in order.", field="tasks"
            )
        for task, edit in zip(tasks, edits.tasks, strict=True):
            for name in _EDITABLE:
                task[name] = getattr(edit, name)
            task["priority"] = edit.priority.value
            if edit.assignee_id != task.get("assignee_id"):
                task["assignee_id"] = edit.assignee_id
                task["assignee_source"] = "admin" if edit.assignee_id is not None else None
                # a new choice settles a shared name; clearing it hands the choice back to the
                # allocator, which picks among the same people, so "confirm" stays
                settled = {"chosen_unavailable"}
                if edit.assignee_id is not None:
                    settled |= {"confirm_person", "several_owners"}
                task["flags"] = [f for f in task["flags"] if f["code"] not in settled]
            due = edit.due_date.isoformat() if edit.due_date else None
            if due != task.get("due_date"):
                task["due_date"] = due
                task["due_source"] = "admin" if due is not None else None
        result["tasks"] = tasks
        return result

    def _task(self, project: Project, plan: AIPlan, draft: dict[str, Any], position: int) -> Task:
        description = draft.get("description") or ""
        if draft.get("quote") and plan.meeting_date:
            when = f" ({draft['quote_time']})" if draft.get("quote_time") else ""
            said = f'From the meeting on {_long_date(plan.meeting_date)}{when}: "{draft["quote"]}"'
            said = said[:DESCRIPTION_CHARS]
            room = DESCRIPTION_CHARS - len(said) - 2  # the quote is kept whole; the rest is cut
            description = f"{description[: max(room, 0)]}\n\n{said}".strip()
        return Task(
            project_id=project.id,
            title=draft["title"],
            description=description[:DESCRIPTION_CHARS] or None,
            job_role=draft["job_role"] or None,
            assignee_id=draft["assignee_id"],
            status=TaskStatus.TODO,
            position=position,
            priority=draft["priority"],
            estimate_hours=draft["estimate_hours"],
            due_date=date.fromisoformat(draft["due_date"]) if draft.get("due_date") else None,
            source=TaskSource.AI,
        )


def _can_hold_tasks(user: User | None) -> bool:
    return user is not None and user.is_active and user.role == Role.EMPLOYEE


def _long_date(day: date) -> str:
    return f"{day.day} {day:%b %Y}"
