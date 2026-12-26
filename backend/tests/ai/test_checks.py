"""The model suggests, code verifies: what is sent back, fixed or flagged."""

from typing import Any

import pytest

from app.ai.checks import AnswerProblemsError, check_plan_answer, looks_like
from app.ai.context import ExistingTask
from app.ai.limits import MAX_SCOPE_TASKS

ROLES = ["Backend developer", "Designer", "Frontend developer"]


def task(step: int = 1, **overrides: Any) -> dict[str, Any]:
    return {
        "step": step,
        "title": "Build the sign-up form",
        "description": "Email and password, with errors next to each field.",
        "job_role": "Frontend developer",
        "estimate_hours": 6,
        "priority": "high",
    } | overrides


def check(
    data: dict[str, Any], *, given_steps: list[str] | None = None, existing=None, restore=None
):  # noqa: ANN001
    return check_plan_answer(
        data,
        given_steps=given_steps,
        roles=ROLES,
        existing=existing or [],
        restore=restore or (lambda text: text),
    )


def problems(data: dict[str, Any], **kwargs: Any) -> list[str]:
    with pytest.raises(AnswerProblemsError) as failure:
        check(data, **kwargs)
    return failure.value.problems


def test_a_good_answer_becomes_a_draft_with_steps_and_tasks() -> None:
    draft = check(
        {
            "steps": ["Design", "Build"],
            "tasks": [
                task(1, title="Sketch the pages", job_role="Designer", estimate_hours=4),
                task(2),
            ],
        }
    )

    assert draft.steps == ["Design", "Build"]
    assert [(t.step, t.title, t.job_role) for t in draft.tasks] == [
        (0, "Sketch the pages", "Designer"),
        (1, "Build the sign-up form", "Frontend developer"),
    ]
    assert all(t.include and not t.flags for t in draft.tasks)
    assert draft.notes == [] and draft.step_flags == {}


def test_the_result_is_plain_json() -> None:
    result = check({"steps": ["Design", "Build"], "tasks": [task(1), task(2)]}).as_dict()

    assert result["steps"] == [{"name": "Design", "flags": []}, {"name": "Build", "flags": []}]
    assert result["tasks"][0] == {
        "step": 0,
        "title": "Build the sign-up form",
        "description": "Email and password, with errors next to each field.",
        "job_role": "Frontend developer",
        "estimate_hours": 6,
        "priority": "high",
        "include": True,
        "flags": [],
        "assignee_id": None,
        "assignee_source": None,
        "due_date": None,
        "due_source": None,
        "reason": None,
        "quote": None,
        "quote_time": None,
        "pin_reason": None,
        "candidates": None,
        "after": [],
    }


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"steps": ["A", "B"]}, "tasks: Field required"),
        ({"steps": ["A", "B"], "tasks": [task(priority="urgent")]}, "tasks[0].priority"),
        ({"steps": ["A", "B"], "tasks": [task(estimate_hours="a lot")]}, "tasks[0].estimate_hours"),
        ({"steps": ["A", "B"], "tasks": []}, "tasks: there are no tasks"),
        ({"steps": ["Only one"], "tasks": [task()]}, "steps: give 2 to 6 steps, not 1"),
        ({"steps": list("ABCDEFG"), "tasks": [task()]}, "steps: give 2 to 6 steps, not 7"),
        ({"steps": ["A", "  "], "tasks": [task()]}, "steps: a step has no name"),
        ({"steps": ["A", "B"], "tasks": [task(title="   ")]}, "tasks[0].title: the title is blank"),
        (
            {"steps": ["A", "B"], "tasks": [task(step=5)]},
            "every task's step must be a number from 1 to 2",
        ),
    ],
    ids=[
        "no-tasks-key",
        "bad-priority",
        "bad-hours",
        "empty",
        "one-step",
        "seven-steps",
        "blank-step",
        "blank-title",
        "all-out-of-range",
    ],
)
def test_answers_that_cant_be_used_go_back_with_the_problem(
    data: dict[str, Any], expected: str
) -> None:
    assert any(expected in problem for problem in problems(data))


def test_problems_never_quote_the_answer() -> None:
    found = problems({"steps": ["A", "B"], "tasks": [task(priority="Ask Asha Rao")]})

    assert "Asha" not in " ".join(found)


def test_every_problem_is_listed_at_once() -> None:
    found = problems({"steps": ["Only"], "tasks": [task(title=""), task(title=" ")]})

    assert len(found) == 3


def test_given_steps_are_kept_and_steps_from_the_model_ignored() -> None:
    draft = check(
        {"steps": ["Something else"], "tasks": [task(1), task(2)]}, given_steps=["Design", "Build"]
    )

    assert draft.steps == ["Design", "Build"]


def test_a_task_naming_a_missing_step_is_dropped_with_a_note() -> None:
    draft = check({"tasks": [task(1), task(3), task(0)]}, given_steps=["Design", "Build"])

    assert len(draft.tasks) == 1
    assert draft.notes == ["2 tasks named a step that doesn't exist and were left out."]


def test_a_step_left_without_tasks_is_flagged_not_refused() -> None:
    draft = check({"tasks": [task(1)]}, given_steps=["Design", "Build", "Launch"])

    assert {i: [f.code for f in flags] for i, flags in draft.step_flags.items()} == {
        1: ["no_tasks"],
        2: ["no_tasks"],
    }


def test_tasks_past_the_cap_are_dropped_with_a_note() -> None:
    draft = check({"steps": ["A", "B"], "tasks": [task(1)] * (MAX_SCOPE_TASKS + 4)})

    assert len(draft.tasks) == MAX_SCOPE_TASKS
    assert draft.notes == [f"The answer had 34 tasks; the first {MAX_SCOPE_TASKS} are kept."]


@pytest.mark.parametrize(
    ("given", "kept"),
    [(6, 6), (2.5, 2.5), (2.4, 2.5), (0, 0.5), (-3, 0.5), (120, 80), (0.2, 0.5)],
)
def test_estimates_become_half_hours_between_half_an_hour_and_80(given: float, kept: float) -> None:
    draft = check({"steps": ["A", "B"], "tasks": [task(estimate_hours=given)]})

    assert draft.tasks[0].estimate_hours == kept
    assert bool(draft.notes) == (given != kept)


def test_job_roles_match_ignoring_case_and_spaces() -> None:
    draft = check({"steps": ["A", "B"], "tasks": [task(job_role="  frontend   DEVELOPER ")]})

    assert draft.tasks[0].job_role == "Frontend developer"
    assert draft.tasks[0].flags == []


def test_a_role_no_one_has_is_flagged_and_kept() -> None:
    draft = check({"steps": ["A", "B"], "tasks": [task(job_role="Data analyst")]})

    assert draft.tasks[0].job_role == "Data analyst"
    assert [f.message for f in draft.tasks[0].flags] == ["No one in the team is a Data analyst"]
    assert draft.tasks[0].include


def test_a_task_like_one_already_on_the_project_is_flagged_and_left_out() -> None:
    existing = [ExistingTask(12, "Build the signup form"), ExistingTask(13, "Write the API docs")]

    draft = check(
        {"steps": ["A", "B"], "tasks": [task(title="Build the sign-up form page")]},
        existing=existing,
    )

    flagged = draft.tasks[0]
    assert flagged.include is False
    assert flagged.flags[0].as_dict() == {
        "code": "looks_like_existing",
        "message": 'Looks like "Build the signup form" (already on the project)',
        "task_id": 12,
    }


def test_names_come_back_in_titles_descriptions_and_steps() -> None:
    def restore(text: str) -> str:
        return text.replace("[[P1]]", "Asha Rao")

    draft = check(
        {
            "steps": ["Review with [[P1]]", "Build"],
            "tasks": [task(1, title="Show [[P1]] the sketches", description="[[P1]] signs off.")],
        },
        restore=restore,
    )

    assert draft.steps[0] == "Review with Asha Rao"
    assert draft.tasks[0].title == "Show Asha Rao the sketches"
    assert draft.tasks[0].description == "Asha Rao signs off."


def test_text_is_tidied_and_cut_to_the_columns() -> None:
    draft = check(
        {
            "steps": ["A", "B"],
            "tasks": [task(title="  Build\n the   form\x00 " + "x" * 300, description="y" * 6000)],
        }
    )

    assert draft.tasks[0].title.startswith("Build the form x")
    assert len(draft.tasks[0].title) == 200
    assert len(draft.tasks[0].description) == 5000


@pytest.mark.parametrize(
    ("title", "existing", "match"),
    [
        ("Write the API docs", "Write API docs", True),
        ("Set up CI", "Set up the CI pipeline", True),  # set, ci of set, ci, pipeline
        ("Set up CI", "Set up the staging server", False),  # set of set, ci, staging, server
        ("Add sign-up emails", "Add signup emails", True),
        ("Design the logo", "Design the landing page", False),
        ("The", "The", False),  # only common words: nothing to compare
    ],
)
def test_looks_like_compares_meaningful_words(title: str, existing: str, match: bool) -> None:
    assert (looks_like(title, [ExistingTask(1, existing)]) is not None) == match
