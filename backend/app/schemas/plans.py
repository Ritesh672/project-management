"""AI plans over the API: asking for one, the draft for review, edits, and approving it."""

from datetime import date, datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
)

from app.models.enums import PlanError, PlanSource, PlanStatus, TaskPriority
from app.schemas.common import Id, JobRole, SafeText, VisibleText
from app.schemas.tasks import Estimate, TaskDescription, Title

SCOPE_CHARS = 6_000
TRANSCRIPT_CHARS = 300_000  # as sent: a raw .vtt carries timing lines; 100,000 once tidied
MAX_STEPS = 12
MAX_DRAFT_TASKS = 40

StepName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
    SafeText,
    VisibleText,
]


class PlanCreate(BaseModel):
    """Ask for a plan: from a scope (`scope`: the AI decides the steps; `steps`: the admin gives
    them) or from a meeting transcript (`transcript`). Each rule names its own field."""

    model_config = ConfigDict(extra="forbid")

    source: PlanSource
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1), SafeText, VisibleText
    ]
    steps: list[StepName] | None = Field(default=None, max_length=MAX_STEPS, validate_default=True)
    meeting_date: date | None = Field(default=None, validate_default=True)
    team_ids: list[Id] | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def _text_fits_its_source(cls, text: str, info: ValidationInfo) -> str:
        source = info.data.get("source")
        limit = TRANSCRIPT_CHARS if source == PlanSource.TRANSCRIPT else SCOPE_CHARS
        if len(text) > limit:
            raise ValueError(f"At most {limit:,} characters.")
        return text

    @field_validator("steps")
    @classmethod
    def _steps_for_their_source(
        cls, steps: list[str] | None, info: ValidationInfo
    ) -> list[str] | None:
        wanted = info.data.get("source") == PlanSource.STEPS
        if wanted and not steps:
            raise ValueError("Give the steps, in order.")
        if not wanted and steps is not None:
            raise ValueError("Steps are only for a plan with the admin's steps.")
        if steps and len({s.casefold() for s in steps}) != len(steps):
            raise ValueError("Two steps have the same name.")
        return steps

    @field_validator("meeting_date")
    @classmethod
    def _date_for_a_meeting(cls, meeting_date: date | None, info: ValidationInfo) -> date | None:
        wanted = info.data.get("source") == PlanSource.TRANSCRIPT
        if wanted and meeting_date is None:
            raise ValueError("Give the meeting's date.")
        if not wanted and meeting_date is not None:
            raise ValueError("A meeting date is only for a plan from a transcript.")
        return meeting_date

    @field_validator("team_ids")
    @classmethod
    def _each_person_once(cls, team_ids: list[int] | None) -> list[int] | None:
        if team_ids is not None and len(set(team_ids)) != len(team_ids):
            raise ValueError("A person is listed twice.")
        return team_ids


class DraftFlag(BaseModel):
    """Something on a task or step for the admin to look at."""

    code: str
    message: str
    task_id: int | None = None


class DraftStep(BaseModel):
    name: str
    flags: list[DraftFlag] = []


class DraftTask(BaseModel):
    """A drafted task as the review shows it. Sources say where the person and date came from:
    `allocator`, `admin` (edited on the review) or `meeting` (said in it)."""

    step: int
    title: str
    description: str
    job_role: str
    estimate_hours: float
    priority: TaskPriority
    include: bool
    flags: list[DraftFlag] = []
    assignee_id: int | None = None
    assignee_source: str | None = None
    due_date: date | None = None
    due_source: str | None = None
    reason: str | None = None
    quote: str | None = None  # from a meeting: the words that show it was agreed
    quote_time: str | None = None
    candidates: list[int] | None = None  # people named in a meeting who share a first name
    after: list[int] = []  # indexes of the tasks it waits for (a meeting said so)


class PlanDraft(BaseModel):
    steps: list[DraftStep]
    tasks: list[DraftTask]
    notes: list[str] = []
    first_day: date | None = None
    ends_on: date | None = None
    overrun_working_days: int = 0


class PlanCall(BaseModel):
    """One model call's cost: counts only."""

    model: str | None = None
    seconds: float | None = None
    prompt_tokens: int | None = None
    answer_tokens: int | None = None
    finish_reason: str | None = None
    usable: bool | None = None


class PlanRead(BaseModel):
    """A plan request and, once ready, its draft. The scope or transcript itself is never sent
    back; `has_text` says whether Try again can reuse it."""

    id: int
    project_id: int
    status: PlanStatus
    source: PlanSource
    steps: list[str] | None
    team_ids: list[int] | None
    meeting_date: date | None
    parts_done: int
    parts_total: int
    model: str | None
    error: PlanError | None
    error_message: str | None
    has_text: bool
    draft: PlanDraft | None
    calls: list[PlanCall]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class DraftTaskEdit(BaseModel):
    """One task as the admin left it on the review, in the draft's order."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    description: TaskDescription = ""
    job_role: JobRole
    estimate_hours: Estimate
    priority: TaskPriority
    include: bool
    assignee_id: Id | None = None
    due_date: date | None = None


class DraftEdits(BaseModel):
    """Every task of the draft, edited: for Re-plan dates and for Create tasks."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[DraftTaskEdit] = Field(max_length=MAX_DRAFT_TASKS)


class PlanApplied(BaseModel):
    """What Create tasks made."""

    created: int
    task_ids: list[int]
