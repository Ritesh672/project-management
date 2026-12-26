"""The contract between the worker and a plan handler: what a handler gets and returns."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.ai.pacer import ModelPacer
from app.models.enums import PlanSource

SessionScope = Callable[[], AbstractContextManager[Session]]


@dataclass(frozen=True)
class PlanJob:
    """What a handler gets: the plan's input, and ways to report progress and check it's wanted."""

    id: int
    project_id: int
    source: PlanSource
    text: str
    steps: list[str] | None
    team_ids: list[int] | None
    meeting_date: date | None
    report_progress: Callable[[int, int], None]  # (parts done, parts in all)
    still_wanted: Callable[[], bool]  # False once discarded, or when the worker is stopping


# A handler drafts the plan and returns the result to store, or raises PlanFailedError /
# PlanDiscardedError (app/ai/plan_errors.py).
PlanHandler = Callable[[PlanJob, ModelPacer], dict[str, Any]]
