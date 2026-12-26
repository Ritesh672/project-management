"""Who does each task and by when: plain code, no model, no database, no clock of its own.

- Working days are Monday to Friday; a person's day holds their weekly capacity ÷ 5 hours, and
  the work they already have fills their days first.
- Steps run in order: a step's tasks start the working day after the previous step's last task
  ends. A task also waits for the tasks in its `after` (a meeting said so): it starts no earlier
  than the working day after each is done. Within a step: the task that can start soonest first,
  then pinned tasks, then high priority, then the longest.
- An unpinned task goes to the team member with its job role (or one of its candidates) who would
  finish it soonest; ties go to whoever has fewer hours in this plan, then the lower id. Its due
  date is the day it would finish.
- A fixed date (said in a meeting, or set by the admin) stays; the task still takes the person's
  time, and is flagged if they can't finish by then.
- No one with the role: unassigned and flagged.
- The plan's last day, and how many working days it runs past the deadline; each ticked task due
  after the deadline is flagged.

The same input always gives the same plan: members are taken in id order.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.ai.context import PlanContext, TeamMember, normalise_role
from app.core.workdays import working_day, working_days_after

_PRIORITY = {"high": 0, "medium": 1, "low": 2}
_EPSILON = 1e-9


@dataclass(frozen=True)
class Member:
    """Someone who can take tasks: role, weekly hours, and hours already in their open tasks.
    Someone not `on_team` takes only tasks pinned to them or naming them as a candidate."""

    id: int
    job_role: str
    weekly_hours: float
    queued_hours: float = 0
    on_team: bool = True


@dataclass(frozen=True)
class Item:
    """A task to place. `pinned_to` keeps it with one person; `candidates` limits the choice
    (people named in a meeting who share a first name); `fixed_due` keeps its date; `after` holds
    the indexes of the tasks it waits for."""

    index: int
    step: int
    job_role: str
    estimate_hours: float
    priority: str = "medium"
    include: bool = True
    pinned_to: int | None = None
    candidates: tuple[int, ...] | None = None
    pin_reason: str | None = None
    fixed_due: date | None = None
    after: tuple[int, ...] = ()


@dataclass(frozen=True)
class Assignment:
    """Where a task landed, why, and what to flag. `finishes_on` is when the person would be
    done, which can be later than a fixed `due_date`."""

    index: int
    assignee_id: int | None
    due_date: date | None
    reason: str
    flags: list[str] = field(default_factory=list)
    finishes_on: date | None = None


@dataclass(frozen=True)
class Allocation:
    """Every task's assignment, the plan's last day and its overrun past the deadline."""

    assignments: list[Assignment]
    ends_on: date | None
    overrun_working_days: int


def day_label(day: date) -> str:
    """ "Wed 13 Jan", "Mon 4 Jan"."""
    return f"{day:%a} {day.day} {day:%b}"


class _Calendar:
    """One person's days: the next day with free hours, and how many are used on it."""

    def __init__(self, member: Member, today: date) -> None:
        self.daily = member.weekly_hours / 5
        self.day = working_day(today)
        self.used = 0.0
        self.hours_in_plan = 0.0
        self.queued = member.queued_hours
        if member.queued_hours > 0:
            # Work people already have is done from today, before a project that starts later.
            self.day, self.used = self._finish(today, member.queued_hours)

    def finish(self, earliest: date, hours: float) -> date:
        """The day a task of `hours` would be done if it started no earlier than `earliest`."""
        return self._finish(earliest, hours)[0]

    def book(self, earliest: date, hours: float) -> date:
        """Take the time and return the finish day."""
        self.day, self.used = self._finish(earliest, hours)
        self.hours_in_plan += hours
        self.queued += hours
        return self.day

    def _finish(self, earliest: date, hours: float) -> tuple[date, float]:
        day, used = self.day, self.used
        if day < earliest:
            day, used = working_day(earliest), 0.0
        remaining = hours
        while True:
            free = self.daily - used
            if free > _EPSILON:
                taken = min(free, remaining)
                used += taken
                remaining -= taken
                if remaining <= _EPSILON:
                    return day, used
            day, used = working_day(day + timedelta(days=1)), 0.0


def allocate(
    items: Iterable[Item],
    step_count: int,
    team: Iterable[Member],
    first_day: date,
    deadline: date,
    *,
    today: date,
) -> Allocation:
    """Place every included item: person, due date and reason, step by step. People's open work
    is laid out from `today`; the plan's own work from `first_day`."""
    members = sorted(team, key=lambda m: m.id)
    calendars = {m.id: _Calendar(m, today) for m in members}
    by_role: dict[str, list[Member]] = {}
    for member in members:
        if member.on_team:
            by_role.setdefault(normalise_role(member.job_role), []).append(member)

    placed: dict[int, Assignment] = {}
    pending = list(items)
    step_start = working_day(first_day)
    for step in range(max(step_count, max((i.step for i in pending), default=-1) + 1)):
        waiting = [i for i in pending if i.step == step and i.include]
        step_end: date | None = None
        while waiting:
            task, start = _next(waiting, step_start, placed)
            waiting.remove(task)
            assignment = _place(task, start, calendars, by_role)
            placed[task.index] = assignment
            if assignment.assignee_id is not None:
                finished = calendars[assignment.assignee_id].day
                step_end = finished if step_end is None else max(step_end, finished)
        if step_end is not None:
            step_start = working_day(step_end + timedelta(days=1))

    assignments = []
    for task in pending:
        if task.index in placed:
            assignments.append(placed[task.index])
        else:
            assignments.append(Assignment(task.index, None, None, "Left out of the plan"))
    # The plan ends when its last task is done: a fixed date that can't be met doesn't hide that.
    dates = [d for a in placed.values() for d in (a.due_date, a.finishes_on) if d is not None]
    ends_on = max(dates, default=None)
    overrun = working_days_after(deadline, ends_on) if ends_on and ends_on > deadline else 0
    return Allocation(assignments, ends_on, overrun)


def _next(
    waiting: list[Item], step_start: date, placed: dict[int, Assignment]
) -> tuple[Item, date]:
    """The step's next task to place and the day it can start.

    A task is ready once nothing it waits for in this step is still waiting (if a loop leaves
    nothing ready, the order is ignored). Of the ready tasks, the one that can start soonest
    goes first, then pinned, high priority and long ones, as without any order."""
    left = {task.index for task in waiting}
    ready = [t for t in waiting if not (set(t.after) - {t.index}) & left] or waiting
    starts = {task.index: _earliest(task, step_start, placed) for task in ready}
    task = min(
        ready,
        key=lambda t: (
            starts[t.index],
            t.pinned_to is None,
            _PRIORITY.get(t.priority, 1),
            -t.estimate_hours,
            t.index,
        ),
    )
    return task, starts[task.index]


def _earliest(task: Item, step_start: date, placed: dict[int, Assignment]) -> date:
    """The step's first day, or the working day after the last task it waits for is done (its due
    date or its finish, whichever is later). A task not placed (unticked, or in a later step), or
    with neither a person nor a date, doesn't hold it back."""
    start = step_start
    for index in task.after:
        before = placed.get(index)
        done = [d for d in (before.due_date, before.finishes_on) if d] if before else []
        if done:
            start = max(start, working_day(max(done) + timedelta(days=1)))
    return start


def _place(
    task: Item,
    earliest: date,
    calendars: dict[int, _Calendar],
    by_role: dict[str, list[Member]],
) -> Assignment:
    flags: list[str] = []
    if task.pinned_to is not None and task.pinned_to in calendars:
        chosen, reason = task.pinned_to, task.pin_reason or "Chosen by you"
        finish = calendars[chosen].book(earliest, task.estimate_hours)
    else:
        people = [pid for pid in sorted(task.candidates or ()) if pid in calendars]
        named = bool(people)
        if task.candidates and not people:
            flags.append("named_unavailable")  # the people named can't be assigned: go by role
        if not people:
            people = [m.id for m in by_role.get(normalise_role(task.job_role), [])]
        if not people:
            return Assignment(
                task.index,
                None,
                task.fixed_due,
                f"No one in the team is a {task.job_role or 'person'}",
                [*flags, "no_one_has_role"],
            )
        chosen = min(
            people,
            key=lambda pid: (
                calendars[pid].finish(earliest, task.estimate_hours),
                calendars[pid].hours_in_plan,
                pid,
            ),
        )
        queued = calendars[chosen].queued
        finish = calendars[chosen].book(earliest, task.estimate_hours)
        who = task.pin_reason if named and task.pin_reason else f"{task.job_role} free soonest"
        reason = f"{who}: done {day_label(finish)}"
        if queued > 0:
            reason += f", {queued:g} h already queued"
    if task.fixed_due is not None:
        if finish > task.fixed_due:
            flags.append("cant_finish_by_date")
        return Assignment(task.index, chosen, task.fixed_due, reason, flags, finish)
    return Assignment(task.index, chosen, finish, reason, flags, finish)


# Flags the allocator owns: cleared and set again on every run.
# `chosen_unavailable` stays until the admin chooses again (T18 clears it on that edit), so a
# second re-plan doesn't lose the warning that their choice was overridden.
_ALLOCATION_FLAGS = {
    "no_one_has_role",
    "cant_finish_by_date",
    "named_unavailable",
    "after_deadline",
}
_KEPT = ("admin", "meeting")  # sources whose person or date a re-plan keeps


def _member(person: TeamMember, on_team: bool) -> Member:
    return Member(
        person.id, person.job_role, person.weekly_capacity_hours, person.queued_hours, on_team
    )


def allocate_draft(result: dict[str, Any], context: PlanContext) -> dict[str, Any]:
    """Place a stored draft's tasks: each gets `assignee_id`, `due_date` (ISO), their sources and
    a `reason`; the draft gets `first_day`, `ends_on` and `overrun_working_days`.

    A person or date whose source is "admin" (edited on the review) or "meeting" (said in it)
    is kept; everything else is decided again. A kept person who can no longer be assigned
    (deactivated, made an admin) is dropped with a flag, and the allocator decides.
    """
    assignable = {person.id: person for person in context.assignable}
    tasks = [dict(task) for task in result["tasks"]]
    items: list[Item] = []
    unavailable: set[int] = set()
    for index, task in enumerate(tasks):
        task["flags"] = [f for f in task.get("flags", []) if f["code"] not in _ALLOCATION_FLAGS]
        pinned = task.get("assignee_id") if task.get("assignee_source") in _KEPT else None
        if pinned is not None and pinned not in assignable:
            unavailable.add(index)
            pinned = None
        fixed = task.get("due_date") if task.get("due_source") in _KEPT else None
        items.append(
            Item(
                index=index,
                step=task["step"],
                job_role=task["job_role"],
                estimate_hours=task["estimate_hours"],
                priority=task["priority"],
                include=task.get("include", True),
                pinned_to=pinned,
                candidates=tuple(task["candidates"]) if task.get("candidates") else None,
                pin_reason=(
                    "Chosen by you"
                    if task.get("assignee_source") == "admin"
                    else task.get("pin_reason")
                ),
                fixed_due=date.fromisoformat(fixed) if fixed else None,
                after=tuple(task.get("after") or ()),
            )
        )
    team_ids = {person.id for person in context.team}
    involved = team_ids | {i.pinned_to for i in items if i.pinned_to is not None}
    involved |= {c for i in items for c in (i.candidates or ()) if c in assignable}
    members = [
        _member(assignable[pid], pid in team_ids) for pid in sorted(involved) if pid in assignable
    ]
    first_day = working_day(context.first_day)
    allocation = allocate(
        items, len(result["steps"]), members, first_day, context.deadline, today=context.today
    )

    team_roles = {normalise_role(m.job_role) for m in members if m.on_team}
    for assignment in allocation.assignments:
        task, item = tasks[assignment.index], items[assignment.index]
        if not item.include:
            # Left out: nothing is booked, so only a person or date the admin or the meeting set
            # stays; the admin still sees a role no one has.
            if item.pinned_to is None:
                task["assignee_id"], task["assignee_source"] = None, None
            if item.fixed_due is None:
                task["due_date"], task["due_source"] = None, None
            if assignment.index in unavailable and not any(
                f["code"] == "chosen_unavailable" for f in task["flags"]
            ):
                task["flags"].append(
                    {
                        "code": "chosen_unavailable",
                        "message": "The person chosen can no longer be assigned",
                    }
                )
            task["reason"] = assignment.reason
            if normalise_role(item.job_role) not in team_roles:
                task["flags"].append(
                    {
                        "code": "no_one_has_role",
                        "message": _flag_message("no_one_has_role", task, assignment),
                    }
                )
            continue
        task["assignee_id"] = assignment.assignee_id
        if item.pinned_to is None:
            task["assignee_source"] = "allocator" if assignment.assignee_id is not None else None
        task["due_date"] = assignment.due_date.isoformat() if assignment.due_date else None
        if item.fixed_due is None:
            task["due_source"] = "allocator" if assignment.due_date else None
        task["reason"] = assignment.reason
        for code in assignment.flags:
            task["flags"].append({"code": code, "message": _flag_message(code, task, assignment)})
        if assignment.due_date and assignment.due_date > context.deadline:
            task["flags"].append(
                {
                    "code": "after_deadline",
                    "message": f"Due after the deadline ({day_label(context.deadline)})",
                }
            )
        if assignment.index in unavailable and not any(
            f["code"] == "chosen_unavailable" for f in task["flags"]
        ):
            task["flags"].append(
                {
                    "code": "chosen_unavailable",
                    "message": "The person chosen can no longer be assigned",
                }
            )
    return {
        **result,
        "tasks": tasks,
        "first_day": first_day.isoformat(),
        "ends_on": allocation.ends_on.isoformat() if allocation.ends_on else None,
        "overrun_working_days": allocation.overrun_working_days,
    }


def _flag_message(code: str, task: dict[str, Any], assignment: Assignment) -> str:
    if code == "no_one_has_role":
        return f"No one in the team is a {task['job_role'] or 'person'}"
    if code == "named_unavailable":
        return "The people named in the meeting can't be assigned"
    finish = assignment.finishes_on
    return f"Can't be done by this date: {day_label(finish)} at the earliest" if finish else ""
