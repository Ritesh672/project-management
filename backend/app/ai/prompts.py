"""The requests the planner sends: instructions, the project facts and the JSON schema.

Three requests:
- `scope_request` with `steps=None`: the model decides 2-6 steps and the tasks in each.
- `scope_request` with the admin's steps: tasks for each given step.
- `transcript_part_request`: the work agreed in one part of a meeting transcript, with its order.

Everything personal goes through the redactor first, and the team is described by job role and
hours only. Answers are checked by `app/ai/checks.py`; a request can be sent again with the
problems found (`PlanRequest.with_problems`).
"""

import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from app.ai.context import PlanContext
from app.ai.limits import CHARS_PER_TOKEN, MAX_SCOPE_TASKS, RETRY_NOTE_CHARS, RETRY_PROBLEMS_CHARS
from app.ai.redact import Redactor

MIN_STEPS, MAX_STEPS = 2, 6
PROJECT_DESCRIPTION_CHARS = 500  # enough context; the scope is what matters

_TASK_RULES = """\
Each task:
- title: what to do, starting with a verb, under 100 characters.
- description: one to three sentences saying what done looks like.
- job_role: exactly one of the team's roles listed below.
- estimate_hours: 0.5 to 80, in half hours; a working day is 8 hours, half a day 4 and a week 40.
  Split anything bigger.
- priority: high for work that others wait on or that is risky, low for nice-to-haves, otherwise
  medium.
People may appear as stand-ins such as [[P1]] or [[G1]]. Keep a stand-in exactly as written if
you mention that person, and never invent names.
Answer with one JSON object that matches the schema, and nothing else."""

SCOPE_SYSTEM = f"""\
You plan projects for a small team. From the project's scope, draft the work as tasks one person
can each finish, grouped into {MIN_STEPS} to {MAX_STEPS} steps in the order they happen (for
example Design, Build, Test, Launch). Each task names its step by number, starting at 1. At most
{MAX_SCOPE_TASKS} tasks: prefer fewer, larger tasks over many tiny ones. Cover the whole scope and
add nothing it doesn't ask for.
{_TASK_RULES}"""

STEPS_SYSTEM = f"""\
You plan projects for a small team. The admin has set the steps; draft the tasks for each one,
from the project's scope. Each task names its step by number, starting at 1, and every step gets
at least one task. At most {MAX_SCOPE_TASKS} tasks: prefer fewer, larger tasks over many tiny
ones. Cover the whole scope and add nothing it doesn't ask for.
{_TASK_RULES}"""

TRANSCRIPT_SYSTEM = """\
You read part of a meeting transcript and list the work agreed: tasks someone took on or was asked
to do, and work said to be needed even if no one took it on. Not ideas turned down or put off,
updates on work done, or questions. For each task give the words that show it (quote), copied
exactly, at least 4 words. owner: the stand-in (such as [[P1]]) or the name as said of the person
named; if the speaker takes it themselves ("I'll do it"), that line's speaker stand-in; if no one
took it on, null. If a date was set, the exact words that set it (due_said) and the date they
mean (due_date, YYYY-MM-DD) from the calendar given; otherwise null for both. Number your tasks
starting at 1. after: the numbers of tasks that must be done first, when the meeting says so
("once everything is in"); otherwise [].
Lines look like "[hh:mm:ss] Speaker: text". No agreed tasks: an empty list.
Each task:
- title: what to do, starting with a verb, under 100 characters.
- description: one or two sentences of context from the meeting.
- job_role: exactly one of the team's roles listed below.
- estimate_hours: 0.5 to 80, in half hours; a working day is 8 hours, half a day 4 and a week 40.
- priority: high, medium or low, as the meeting suggests (medium if it doesn't say).
Keep stand-ins such as [[P1]] exactly as written, and never invent names.
Answer with one JSON object that matches the schema, and nothing else."""


@dataclass(frozen=True)
class PlanRequest:
    """One call's worth of instructions, facts and schema."""

    system: str
    user: str
    schema_name: str
    schema: dict[str, Any]

    def with_problems(self, problems: list[str]) -> "PlanRequest":
        """The same request, plus what was wrong with the last answer (never the answer)."""
        listed = ""
        for problem in problems:
            line = f"- {problem}\n"
            if len(listed) + len(line) > RETRY_PROBLEMS_CHARS:
                listed += "- (more problems not listed)\n"
                break
            listed += line
        note = f"\n\nYour previous answer couldn't be used:\n{listed}Answer again in full."
        return replace(self, user=self.user + note)

    def estimated_tokens(self, *, with_retry: bool = False) -> int:
        """A deliberately high estimate of the prompt's size (characters ÷ 3), schema included
        (a model without strict mode gets it in the prompt); `with_retry` adds the most a retry's
        list of problems can add."""
        size = len(self.system) + len(self.user) + len(json.dumps(self.schema))
        if with_retry:
            size += RETRY_PROBLEMS_CHARS + RETRY_NOTE_CHARS
        return -(-size // CHARS_PER_TOKEN)


def task_schema(roles: list[str], *, step: bool, meeting: bool = False) -> dict[str, Any]:
    """The JSON schema of one task. With no roles, the job role is free text (every task then
    gets a "no one has this role" flag rather than failing)."""
    role: dict[str, Any] = {"type": "string", "enum": roles} if roles else {"type": "string"}
    properties: dict[str, Any] = {}
    if step:
        properties["step"] = {"type": "integer"}
    properties |= {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "job_role": role,
        "estimate_hours": {"type": "number"},
        "priority": {"type": "string", "enum": ["low", "medium", "high"]},
    }
    if meeting:
        nullable = {"type": ["string", "null"]}
        properties |= {
            "owner": nullable,
            "due_said": nullable,
            "due_date": nullable,
            "quote": {"type": "string"},
            "after": {"type": "array", "items": {"type": "integer"}},
        }
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _answer_schema(task: dict[str, Any], *, with_steps: bool) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    if with_steps:
        properties["steps"] = {"type": "array", "items": {"type": "string"}}
    properties["tasks"] = {"type": "array", "items": task}
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _facts(context: PlanContext, redactor: Redactor) -> str:
    """The project's facts, with names already swapped for stand-ins."""
    name, description = redactor.redact(
        context.project_name, (context.project_description or "")[:PROJECT_DESCRIPTION_CHARS]
    )
    lines = [f"Project: {name}"]
    if description.strip():
        lines.append(f"About the project: {description.strip()}")
    lines.append(
        f"Starts {context.start_date.isoformat()}, deadline {context.deadline.isoformat()}, "
        f"today is {context.today.isoformat()}."
    )
    if context.team:
        lines.append("The team's roles (people, weekly hours):")
        for role, people, hours in context.role_summary():
            lines.append(f"- {role} ({people}, {hours} h)")
    else:
        lines.append("The team has no one yet; use a short job role name for each task.")
    return "\n".join(lines)


def scope_request(
    context: PlanContext, redactor: Redactor, scope: str, steps: list[str] | None
) -> PlanRequest:
    """Ask for a plan from the scope: the model decides the steps when `steps` is None."""
    [scope_text] = redactor.redact(scope)
    parts = [_facts(context, redactor), "", "What the project must deliver:", scope_text.strip()]
    if steps is not None:
        named = redactor.redact(*steps)
        parts += ["", "The steps, in order:"] + [f"{n}. {s}" for n, s in enumerate(named, 1)]
    task = task_schema(context.roles, step=True)
    return PlanRequest(
        system=SCOPE_SYSTEM if steps is None else STEPS_SYSTEM,
        user="\n".join(parts),
        schema_name="plan",
        schema=_answer_schema(task, with_steps=steps is None),
    )


def transcript_part_request(
    context: PlanContext,
    meeting_date: date,
    part: str,
    number: int,
    total: int,
) -> PlanRequest:
    """Ask for the agreed tasks in one part of an already normalised and redacted transcript."""
    calendar = ", ".join(
        f"{(day := meeting_date + timedelta(days=offset)).strftime('%a')} {day.isoformat()}"
        for offset in range(15)
    )
    user = "\n".join(
        [
            f"Meeting date: {meeting_date.strftime('%A')} {meeting_date.isoformat()}.",
            f"Calendar: {calendar}.",
            "The team's roles: " + (", ".join(context.roles) or "none yet"),
            f"Transcript, part {number} of {total}:",
            part,
        ]
    )
    task = task_schema(context.roles, step=False, meeting=True)
    return PlanRequest(
        system=TRANSCRIPT_SYSTEM,
        user=user,
        schema_name="meeting_tasks",
        schema=_answer_schema(task, with_steps=False),
    )
