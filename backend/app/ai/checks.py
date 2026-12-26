"""Checks on the model's answer. The model suggests and code verifies, so a wrong answer is fixed,
flagged or sent back, never trusted.

- Sent back (one retry, with the problems listed): an answer that doesn't fit the schema, has no
  tasks, has the wrong number of steps or a blank step or title, or whose every task names a step
  that doesn't exist.
- Fixed, with a note: estimates rounded to half hours within 0.5-80, tasks past the cap dropped,
  tasks naming a step that doesn't exist dropped.
- Tidied without a note: spaces and NUL characters, titles and descriptions cut to the columns.
- Flagged on the task: a job role no one in the team has; a title that looks like a task already
  on the project (left out unless the admin ticks it).
- Flagged on the step: a step with no tasks.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.ai.context import ExistingTask, normalise_role
from app.ai.limits import MAX_SCOPE_TASKS
from app.ai.prompts import MAX_STEPS, MIN_STEPS

TITLE_CHARS = 200  # tasks.title
DESCRIPTION_CHARS = 5_000  # the task form's limit
STEP_CHARS = 80
MIN_HOURS, MAX_HOURS = 0.5, 80.0
SAME_TITLE = 0.6  # share of words two titles must have in common to look like the same task

_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "our",
        "the",
        "their",
        "to",
        "up",
        "with",
    ]
)
_WORD = re.compile(r"[^\W_]+")
_HYPHEN = re.compile(r"(?<=\w)-(?=\w)")


class AnswerProblemsError(Exception):
    """The answer can't be used; `problems` go back to the model in the retry."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Flag:
    """Something on a task or step for the admin to look at."""

    code: str
    message: str
    task_id: int | None = None

    def as_dict(self) -> dict[str, Any]:
        found = {"code": self.code, "message": self.message}
        return found | ({"task_id": self.task_id} if self.task_id is not None else {})


@dataclass
class DraftTask:
    """One checked task. `step` is the index of its step; `include` is the review's tick."""

    step: int
    title: str
    description: str
    job_role: str
    estimate_hours: float
    priority: str
    include: bool = True
    flags: list[Flag] = field(default_factory=list)
    # Set from a meeting (the allocator keeps a person or date whose source is "meeting"):
    assignee_id: int | None = None
    assignee_source: str | None = None
    due_date: str | None = None
    due_source: str | None = None
    quote: str | None = None
    quote_time: str | None = None
    pin_reason: str | None = None
    candidates: list[int] | None = None
    after: list[int] = field(default_factory=list)  # indexes of the tasks it waits for

    def as_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "title": self.title,
            "description": self.description,
            "job_role": self.job_role,
            "estimate_hours": self.estimate_hours,
            "priority": self.priority,
            "include": self.include,
            "flags": [flag.as_dict() for flag in self.flags],
            "assignee_id": self.assignee_id,
            "assignee_source": self.assignee_source,
            "due_date": self.due_date,
            "due_source": self.due_source,
            "reason": None,  # the allocator's
            "quote": self.quote,
            "quote_time": self.quote_time,
            "pin_reason": self.pin_reason,
            "candidates": self.candidates,
            "after": self.after,
        }


@dataclass
class Draft:
    """The checked plan: steps in order, tasks, and notes about what was fixed."""

    steps: list[str]
    tasks: list[DraftTask]
    notes: list[str] = field(default_factory=list)
    step_flags: dict[int, list[Flag]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "steps": [
                {"name": name, "flags": [f.as_dict() for f in self.step_flags.get(i, [])]}
                for i, name in enumerate(self.steps)
            ],
            "tasks": [task.as_dict() for task in self.tasks],
            "notes": self.notes,
        }


class _Task(BaseModel):
    model_config = ConfigDict(extra="ignore")

    step: int
    title: str
    description: str = ""
    job_role: str
    estimate_hours: float
    priority: Literal["low", "medium", "high"]


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    steps: list[str] | None = None
    tasks: list[_Task]


def check_plan_answer(
    data: dict[str, Any],
    *,
    given_steps: list[str] | None,
    roles: list[str],
    existing: list[ExistingTask],
    restore: Callable[[str], str],
) -> Draft:
    """Check a plan from a scope (`given_steps` None: the model chose the steps)."""
    answer = _parse(data)
    problems: list[str] = []
    if given_steps is None:
        steps = [clean(step) for step in answer.steps or []]
        if not MIN_STEPS <= len(steps) <= MAX_STEPS:
            problems.append(f"steps: give {MIN_STEPS} to {MAX_STEPS} steps, not {len(steps)}")
        if any(not step for step in steps):
            problems.append("steps: a step has no name")
    else:
        steps = list(given_steps)
    if not answer.tasks:
        problems.append("tasks: there are no tasks")
    blank = [i for i, task in enumerate(answer.tasks) if not clean(task.title)]
    problems += [f"tasks[{i}].title: the title is blank" for i in blank]
    bad_hours = [i for i, t in enumerate(answer.tasks) if not math.isfinite(t.estimate_hours)]
    problems += [f"tasks[{i}].estimate_hours: not a number" for i in bad_hours]
    in_range = [t for t in answer.tasks if 1 <= t.step <= len(steps)]
    if answer.tasks and steps and not in_range:
        problems.append(f"tasks: every task's step must be a number from 1 to {len(steps)}")
    if problems:
        raise AnswerProblemsError(problems)

    notes: list[str] = []
    dropped = len(answer.tasks) - len(in_range)
    if dropped:
        notes.append(
            f"{_count(dropped, 'task')} named a step that doesn't exist and "
            f"{'was' if dropped == 1 else 'were'} left out."
        )
    if len(in_range) > MAX_SCOPE_TASKS:
        notes.append(f"The answer had {len(in_range)} tasks; the first {MAX_SCOPE_TASKS} are kept.")
        in_range = in_range[:MAX_SCOPE_TASKS]

    if given_steps is None:
        steps = [restore(step)[:STEP_CHARS] for step in steps]  # cut after the names are back
    team_roles = {normalise_role(role): role for role in roles}
    adjusted = 0
    tasks: list[DraftTask] = []
    for raw in in_range:
        hours = half_hours(raw.estimate_hours)
        adjusted += hours != raw.estimate_hours and not _is_half_hour(raw.estimate_hours)
        role = team_roles.get(normalise_role(raw.job_role))
        task = DraftTask(
            step=raw.step - 1,
            title=restore(clean(raw.title))[:TITLE_CHARS],
            description=restore(raw.description.replace("\x00", "").strip())[:DESCRIPTION_CHARS],
            job_role=role or clean(raw.job_role)[:STEP_CHARS],
            estimate_hours=hours,
            priority=raw.priority,
        )
        if role is None:
            task.flags.append(
                Flag("no_one_has_role", f"No one in the team is a {task.job_role or 'person'}")
            )
        match = looks_like(task.title, existing)
        if match is not None:
            task.include = False
            task.flags.append(
                Flag(
                    "looks_like_existing",
                    f'Looks like "{match.title}" (already on the project)',
                    match.id,
                )
            )
        tasks.append(task)
    if adjusted:
        notes.append(
            f"{_count(adjusted, 'estimate')} outside 0.5 to 80 hours or not in half hours "
            f"{'was' if adjusted == 1 else 'were'} adjusted."
        )
    step_flags = {
        index: [Flag("no_tasks", "No tasks in this step")]
        for index in range(len(steps))
        if not any(task.step == index for task in tasks)
    }
    return Draft(steps=steps, tasks=tasks, notes=notes, step_flags=step_flags)


def looks_like(title: str, existing: list[ExistingTask]) -> ExistingTask | None:
    """The existing task whose title shares the most words with `title`, if it's at least
    SAME_TITLE of the words in both (common words such as "the" don't count)."""
    words = _words(title)
    best: tuple[float, ExistingTask] | None = None
    for task in existing:
        other = _words(task.title)
        if not words or not other:
            continue
        overlap = len(words & other) / len(words | other)
        if overlap >= SAME_TITLE and (best is None or overlap > best[0]):
            best = (overlap, task)
    return best[1] if best else None


def _parse(data: dict[str, Any]) -> _Answer:
    try:
        return _Answer.model_validate(data)
    except ValidationError as invalid:
        raise AnswerProblemsError(problems_from(invalid)) from None


def problems_from(invalid: ValidationError) -> list[str]:
    """Pydantic's errors as problems for the retry, never quoting the answer."""
    return [
        f"{_where(error['loc'])}: {error['msg']}"
        for error in invalid.errors(include_input=False, include_url=False)
    ][:15]


def _where(location: tuple[int | str, ...]) -> str:
    """("tasks", 3, "title") as tasks[3].title."""
    text = ""
    for part in location:
        text += f"[{part}]" if isinstance(part, int) else (f".{part}" if text else str(part))
    return text or "answer"


def clean(text: str) -> str:
    """One line, single spaces, no NUL (PostgreSQL can't store it)."""
    return " ".join(text.replace("\x00", "").split())


def _words(title: str) -> set[str]:
    """Meaningful words, lowercase; "sign-up" and "signup" are the same word."""
    joined = _HYPHEN.sub("", title.casefold())
    return {word for word in _WORD.findall(joined) if word not in _STOP_WORDS}


def _is_half_hour(hours: float) -> bool:
    return MIN_HOURS <= hours <= MAX_HOURS and (hours * 2).is_integer()


def half_hours(hours: float) -> float:
    return min(MAX_HOURS, max(MIN_HOURS, round(hours * 2) / 2))


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")
