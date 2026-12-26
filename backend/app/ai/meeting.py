"""Drafting a plan from a meeting transcript.

The transcript (already normalised) has every person's name swapped for a stand-in, is read in
overlapping parts, and each part is asked for the tasks agreed in it. Then code checks what the
model claims, because it can invent:
- the quote must be in the transcript (by words, across line breaks); otherwise the task is
  flagged and left out unless the admin ticks it; a found quote gives the task its time;
- a task found in two overlapping parts (same line, same-looking title, different parts) is kept
  once; two tasks agreed in one sentence both stay;
- an owner stand-in pins the task to that person if they can hold tasks; a shared first name lets
  the allocator choose among those people, marked for the admin to confirm; a name the redactor
  didn't know is flagged, and the allocator decides; work no one took on is flagged too;
- a date is kept only if the words that set it are in the transcript and it falls within six
  months after the meeting; a date already past is flagged (the allocator flags one after the
  deadline);
- `after` numbers (each part numbers its own tasks from 1) become indexes into the kept tasks; a
  number for a twin means the task kept, one that points nowhere, at the task itself or at a task
  past the cap is dropped, and one that would close a loop is dropped with a note;
- the usual checks: job roles, estimates, titles, tasks like ones already on the project;
- at most 40 tasks, in meeting order.
"""

import logging
import math
import re
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from app.ai.allocator import allocate_draft
from app.ai.asking import RESULT_VERSION, ask_and_check
from app.ai.checks import (
    DESCRIPTION_CHARS,
    TITLE_CHARS,
    AnswerProblemsError,
    Draft,
    DraftTask,
    Flag,
    clean,
    half_hours,
    looks_like,
    problems_from,
)
from app.ai.context import ExistingTask, PlanContext, normalise_role
from app.ai.limits import (
    CHARS_PER_TOKEN,
    MAX_MEETING_TASKS,
    MAX_REQUEST_TOKENS,
    PART_ANSWER_TOKENS,
    PART_CHARS,
    PART_OVERLAP_CHARS,
)
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import PlanFailedError
from app.ai.prompts import transcript_part_request
from app.ai.redact import HONORIFICS, Redactor
from app.ai.transcript import MIN_QUOTE_WORDS, Found, TranscriptIndex, split_parts
from app.core.errors import AIQuotaError, AIUnavailableError
from app.models.enums import PlanError

logger = logging.getLogger("taskflow.ai")
DATE_WINDOW = timedelta(days=183)  # about six months after the meeting
MIN_PART_CHARS = 3 * PART_OVERLAP_CHARS
# a stand-in anywhere in the owner ("Dr [[P1]]", "[[P1]] and [[P2]]"); without brackets only as
# the whole owner, after a title ("P1", "Dr P1"), so "G20 summit" names no one
_STAND_IN = re.compile(r"\[\[([PG]\d+)\]\]", re.IGNORECASE)
_TITLE = "|".join(sorted(HONORIFICS))
_BARE_STAND_IN = re.compile(rf"^(?:(?:{_TITLE})\.?\s+)?([PG]\d+)$", re.IGNORECASE)
_LOOKS_LIKE_A_STAND_IN = re.compile(r"\[\[|\b[PG]\d+\b", re.IGNORECASE)
_NOT_A_NAME = frozenset(
    {"i", "me", "we", "us", "you", "team", "everyone", "someone", "all", "nobody"}
)
# Owners that name no one in particular ("can you do it?" asks someone, but code can't tell who);
# "I" is the speaker, who did take it on. Compared without a leading "the" ("the team").
_NO_ONE = (_NOT_A_NAME - {"i", "me"}) | {"anyone", "somebody", "everybody", "they"}


class _MeetingTask(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str
    description: str = ""
    job_role: str
    estimate_hours: float
    priority: Literal["low", "medium", "high"]
    owner: str | None = None
    due_said: str | None = None
    due_date: str | None = None
    quote: str = ""
    after: list[StrictInt] = Field(default_factory=list)  # missing reads as []; 1.5 or "2" don't


class _MeetingAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tasks: list[_MeetingTask]


def parse_part(data: dict[str, Any]) -> list[_MeetingTask]:
    """One part's answer, or the problems to send back. No tasks is a fine answer."""
    try:
        answer = _MeetingAnswer.model_validate(data)
    except ValidationError as invalid:
        raise AnswerProblemsError(problems_from(invalid)) from None
    problems = [
        f"tasks[{i}].title: the title is blank"
        for i, t in enumerate(answer.tasks)
        if not clean(t.title)
    ]
    problems += [
        f"tasks[{i}].estimate_hours: not a number"
        for i, t in enumerate(answer.tasks)
        if not math.isfinite(t.estimate_hours)
    ]
    if problems:
        raise AnswerProblemsError(problems)
    return answer.tasks


def draft_from_transcript(
    context: PlanContext,
    transcript: str,
    meeting_date: date,
    pacer: ModelPacer,
    still_wanted: Callable[[], bool],
    report_progress: Callable[[int, int], None],
) -> dict[str, Any]:
    """The checked and placed draft for a meeting, as stored in the plan's `result`."""
    redactor = Redactor(context.people)
    [redacted] = redactor.redact(transcript)
    parts = split_parts(redacted, part_size(context, meeting_date))
    report_progress(0, len(parts))
    found: list[tuple[int, _MeetingTask]] = []
    calls: list[dict[str, Any]] = []
    for number, part in enumerate(parts, 1):
        request = transcript_part_request(context, meeting_date, part, number, len(parts))
        try:
            tasks, part_calls = ask_and_check(
                pacer, request, still_wanted, parse_part, PART_ANSWER_TOKENS
            )
        except PlanFailedError as failed:
            raise PlanFailedError(failed.code, calls + failed.calls) from None
        except AIQuotaError:  # keep what the earlier parts cost, for measuring
            raise PlanFailedError(PlanError.AI_QUOTA, calls) from None
        except AIUnavailableError:
            raise PlanFailedError(PlanError.AI_UNAVAILABLE, calls) from None
        found += [(number, task) for task in tasks]
        calls += part_calls
        report_progress(number, len(parts))
    draft = check_meeting(found, redacted, redactor, context, meeting_date)
    result = {
        "version": RESULT_VERSION,
        **draft.as_dict(),
        "stand_ins": redactor.stand_ins(),
        "calls": calls,
    }
    return allocate_draft(result, context)


def part_size(context: PlanContext, meeting_date: date) -> int:
    """The largest part that, with this team's request around it, the most a retry adds and the
    answer budget, stays within MAX_REQUEST_TOKENS: PART_CHARS for a usual team, less for one
    with many long role names."""
    around = transcript_part_request(context, meeting_date, "", 999, 999)
    room = (
        MAX_REQUEST_TOKENS - PART_ANSWER_TOKENS - around.estimated_tokens(with_retry=True)
    ) * CHARS_PER_TOKEN
    if room < MIN_PART_CHARS:
        logger.warning("meeting parts are at their smallest; requests may pass the token limit")
    return max(MIN_PART_CHARS, min(PART_CHARS, room))


def check_meeting(
    found: list[tuple[int, _MeetingTask]],
    redacted: str,
    redactor: Redactor,
    context: PlanContext,
    meeting_date: date,
) -> Draft:
    """Check every task the parts returned (with the number of the part it came from) against the
    transcript and the app."""
    index = TranscriptIndex(redacted)
    stand_ins = redactor.stand_ins()
    assignable = {person.id for person in context.assignable}
    team = {person.id for person in context.team}
    team_roles = {normalise_role(role): role for role in context.roles}
    placed: list[tuple[float, int, DraftTask]] = []
    merged = 0
    counted: dict[int, int] = {}  # tasks seen so far in each part
    numbered: dict[tuple[int, int], DraftTask] = {}  # (part, number in it) to the task kept
    # each task, the part it came from and the numbers it waits for
    wanted: list[tuple[DraftTask, int, list[int]]] = []
    for part, raw in found:
        counted[part] = counted.get(part, 0) + 1
        number = counted[part]
        where = index.find(raw.quote, min_words=MIN_QUOTE_WORDS)
        title = redactor.restore(clean(raw.title))[:TITLE_CHARS]
        twin = next(
            (
                other
                for line, other_part, other in placed
                if where is not None
                and line == where.line
                and other_part != part
                and looks_like(title, [ExistingTask(0, other.title)])
            ),
            None,
        )
        if twin is not None:
            merged += 1  # the same task, seen in two overlapping parts
            numbered[(part, number)] = twin
            wanted.append((twin, part, raw.after))
            continue
        role = team_roles.get(normalise_role(raw.job_role))
        task = DraftTask(
            step=0,
            title=title,
            description=redactor.restore(raw.description.replace("\x00", "").strip())[
                :DESCRIPTION_CHARS
            ],
            job_role=role or clean(raw.job_role)[:80],
            estimate_hours=half_hours(raw.estimate_hours),
            priority=raw.priority,
            quote=redactor.restore(clean(raw.quote)) or None,
            quote_time=where.time if where else None,
        )
        if role is None:
            task.flags.append(
                Flag("no_one_has_role", f"No one in the team is a {task.job_role or 'person'}")
            )
        if where is None:
            task.include = False
            task.flags.append(
                Flag("quote_not_found", "The quote isn't in the transcript: check before adding")
            )
        _owner(task, (raw.owner or "").strip(), stand_ins, assignable, team, redactor, where)
        _date(task, raw, index, context, meeting_date)
        match = looks_like(task.title, context.existing_tasks)
        if match is not None:
            task.include = False
            task.flags.append(
                Flag(
                    "looks_like_existing",
                    f'Looks like "{match.title}" (already on the project)',
                    match.id,
                )
            )
        placed.append((where.line if where else math.inf, part, task))
        numbered[(part, number)] = task
        wanted.append((task, part, raw.after))
    placed.sort(key=lambda kept: kept[0])  # stable: unfound quotes last, in the order found
    notes: list[str] = []
    if merged:
        notes.append(
            f"{merged} {'task was' if merged == 1 else 'tasks were'} found twice where parts "
            "overlap and kept once."
        )
    if len(placed) > MAX_MEETING_TASKS:
        notes.append(
            f"The meeting had {len(placed)} tasks; the first {MAX_MEETING_TASKS} are kept. "
            "Split the meeting for the rest."
        )
        placed = placed[:MAX_MEETING_TASKS]
    if not placed:
        notes.append("No agreed tasks were found in this meeting.")
    tasks = [task for _, _, task in placed]
    circles = _order(tasks, numbered, wanted)
    if circles:
        notes.append(
            f"{circles} {'order' if circles == 1 else 'orders'} between tasks went round in a "
            f"circle and {'was' if circles == 1 else 'were'} dropped."
        )
    step = f"From the meeting on {meeting_date.day} {meeting_date:%b %Y}"
    return Draft(steps=[step], tasks=tasks, notes=notes)


def _order(
    tasks: list[DraftTask],
    numbered: dict[tuple[int, int], DraftTask],
    wanted: list[tuple[DraftTask, int, list[int]]],
) -> int:
    """Turn each task's `after` numbers into indexes of `tasks`, in meeting order; returns how many
    links were dropped because they would close a loop."""
    position = {id(task): i for i, task in enumerate(tasks)}
    circles = 0
    for task, part, numbers in sorted(wanted, key=lambda w: position.get(id(w[0]), math.inf)):
        me = position.get(id(task))
        if me is None:
            continue  # cut by the cap
        for number in numbers:
            before = numbered.get((part, number))
            other = position.get(id(before)) if before is not None else None
            if other is None or other == me or other in task.after:
                continue
            if _waits_for(tasks, other, me):
                circles += 1
                continue
            task.after.append(other)
    for task in tasks:
        task.after.sort()
    return circles


def _waits_for(tasks: list[DraftTask], start: int, target: int) -> bool:
    """Whether task `start` already waits for task `target`, directly or through others."""
    seen: set[int] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current not in seen:
            seen.add(current)
            stack.extend(tasks[current].after)
    return False


def _owner(
    task: DraftTask,
    owner: str,
    stand_ins: dict[str, int | list[int]],
    assignable: set[int],
    team: set[int],
    redactor: Redactor,
    where: Found | None,
) -> None:
    """Pin the task to the person named, or let the allocator choose among those sharing a
    first name; flag what can't be matched."""
    when = f" ({where.time})" if where and where.time else ""
    bare = _BARE_STAND_IN.match(owner)
    found = [bare.group(1)] if bare else _STAND_IN.findall(owner)
    # known stand-ins, first mention first; made-up ones are skipped
    named = [t for t in dict.fromkeys(token.upper() for token in found) if t in stand_ins]
    if not named:
        if _LOOKS_LIKE_A_STAND_IN.search(owner):  # stand-in-like text: never shown
            task.flags.append(
                Flag("owner_not_matched", "Someone was named in the meeting: not matched to anyone")
            )
        elif owner and owner.casefold() not in _NOT_A_NAME and not _names_no_one(owner):
            said = owner[:40]
            task.flags.append(
                Flag("owner_not_matched", f'Named "{said}" in the meeting: not matched to anyone')
            )
        elif where is not None and (not owner or _names_no_one(owner)):
            task.flags.append(
                Flag(
                    "nobody_took_it", "No one was named for this in the meeting; the planner chose"
                )
            )
        return
    target = stand_ins.get(named[0])
    if isinstance(target, int):
        if target in assignable:
            task.assignee_id, task.assignee_source = target, "meeting"
            task.pin_reason = f"Said in the meeting{when}"
            if target not in team:
                task.flags.append(
                    Flag("outside_team", "Named in the meeting, but not in the team you picked")
                )
        else:
            task.flags.append(
                Flag("owner_unassignable", "The person named can't hold tasks; the planner chose")
            )
    else:  # a shared first name
        ids = [pid for pid in target if pid in assignable]
        name = redactor.restore(f"[[{named[0]}]]")
        if ids:
            task.candidates = ids
            task.pin_reason = f"Named in the meeting{when}"
            can = "" if len(ids) == len(target) else f", {len(ids)} of whom can hold tasks"
            task.flags.append(
                Flag("confirm_person", f"One of {len(target)} people called {name}{can}: confirm")
            )
        else:
            task.flags.append(
                Flag(
                    "owner_unassignable", f"No one called {name} can hold tasks; the planner chose"
                )
            )
    if len(named) > 1:
        task.flags.append(Flag("several_owners", "More than one person was named: check who"))


def _names_no_one(owner: str) -> bool:
    """ "we", "you", "the team": words that point at no one in particular."""
    return owner.casefold().removeprefix("the ").strip() in _NO_ONE


def _date(
    task: DraftTask,
    raw: _MeetingTask,
    index: TranscriptIndex,
    context: PlanContext,
    meeting_date: date,
) -> None:
    """Keep a date only when the words that set it are in the transcript and it is plausible."""
    if not raw.due_said and not raw.due_date:
        return
    try:
        day = date.fromisoformat(raw.due_date) if raw.due_date else None
    except ValueError:
        day = None
    backed = raw.due_said and index.find(raw.due_said) is not None
    if day is None or not backed or not meeting_date <= day <= meeting_date + DATE_WINDOW:
        task.flags.append(
            Flag("date_unclear", "A date was mentioned but couldn't be confirmed: set it")
        )
        return
    task.due_date, task.due_source = day.isoformat(), "meeting"
    if day < context.today:
        task.flags.append(Flag("date_past", "The date said in the meeting has passed"))
