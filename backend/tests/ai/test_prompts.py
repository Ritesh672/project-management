"""What is sent to the model: facts without names, the schema, and requests that fit the limits."""

from datetime import date

from app.ai.context import PlanContext, TeamMember
from app.ai.limits import (
    MAX_REQUEST_TOKENS,
    PART_ANSWER_TOKENS,
    PART_CHARS,
    RETRY_PROBLEMS_CHARS,
)
from app.ai.prompts import (
    PROJECT_DESCRIPTION_CHARS,
    SCOPE_SYSTEM,
    STEPS_SYSTEM,
    TRANSCRIPT_SYSTEM,
    scope_request,
    transcript_part_request,
)
from app.ai.redact import Person, Redactor

PEOPLE = [Person(1, "Asha Rao", "asha@example.com"), Person(2, "Ravi Kumar", "ravi@example.com")]


def context(**overrides) -> PlanContext:  # noqa: ANN003
    values = {
        "project_name": "Website relaunch for Asha Rao",
        "project_description": "Ravi's team rebuilds the site.",
        "start_date": date(2027, 1, 4),
        "deadline": date(2027, 2, 26),
        "today": date(2027, 1, 11),
        "team": [
            TeamMember(1, "Designer", 40),
            TeamMember(2, "frontend  developer", 40),
            TeamMember(3, "Frontend developer", 20),
        ],
        "people": PEOPLE,
    }
    return PlanContext(**(values | overrides))


def test_the_team_goes_as_roles_people_and_hours_never_names() -> None:
    request = scope_request(context(), Redactor(PEOPLE), "A new landing page.", None)

    assert "- Designer (1, 40 h)" in request.user
    assert "- frontend developer (2, 60 h)" in request.user
    assert "Asha" not in request.user and "Ravi" not in request.user
    assert "Website relaunch for [[P1]]" in request.user
    assert "[[P2]]'s team rebuilds the site." in request.user


def test_the_scope_and_steps_are_redacted_too() -> None:
    request = scope_request(
        context(),
        Redactor(PEOPLE),
        "Asha Rao designs; mail asha@example.com.",
        ["Review with Ravi"],
    )

    assert "[[P1]] designs; mail [[P1]]." in request.user
    assert "1. Review with [[P2]]" in request.user
    assert "Asha" not in request.user and "Ravi" not in request.user


def test_the_job_role_must_be_one_of_the_teams() -> None:
    request = scope_request(context(), Redactor([]), "Scope", None)

    task = request.schema["properties"]["tasks"]["items"]
    assert task["properties"]["job_role"] == {
        "type": "string",
        "enum": ["Designer", "frontend developer"],
    }
    assert set(task["required"]) == {
        "step",
        "title",
        "description",
        "job_role",
        "estimate_hours",
        "priority",
    }
    assert task["additionalProperties"] is False


def test_the_model_chooses_steps_only_when_the_admin_didnt() -> None:
    choose = scope_request(context(), Redactor([]), "Scope", None)
    given = scope_request(context(), Redactor([]), "Scope", ["Design", "Build"])

    assert choose.schema["required"] == ["steps", "tasks"]
    assert given.schema["required"] == ["tasks"]
    assert "2 to 6 steps" in choose.system
    assert "1. Design\n2. Build" in given.user


def test_without_a_team_the_role_is_free_text() -> None:
    request = scope_request(context(team=[]), Redactor([]), "Scope", None)

    role = request.schema["properties"]["tasks"]["items"]["properties"]["job_role"]
    assert role == {"type": "string"}
    assert "no one yet" in request.user


def test_the_largest_scope_request_fits_in_one_call_even_when_retried() -> None:
    """Every input at its limit (a 120-character name, a long description, a 6,000-character
    scope, 12 steps of 80 characters), a team with 12 long role names, the most a retry adds, and
    the default 3,000-token answer budget: still under the 7,000 a call may use."""
    big_team = [TeamMember(i, f"Role number {i:02d} with a long name", 40) for i in range(12)]
    long_context = context(project_name="P" * 120, project_description="d" * 5000, team=big_team)
    request = scope_request(long_context, Redactor(PEOPLE), "s" * 6000, ["x" * 80] * 12)

    assert request.user.count("d") <= PROJECT_DESCRIPTION_CHARS + 50
    assert request.estimated_tokens(with_retry=True) + 3000 <= MAX_REQUEST_TOKENS


def test_every_sample_scope_is_within_the_scope_limit() -> None:
    from pathlib import Path

    folder = Path(__file__).resolve().parent.parent / "fixtures" / "scopes"
    sizes = {path.name: len(path.read_text(encoding="utf-8")) for path in folder.glob("*.txt")}

    assert len(sizes) >= 4
    assert all(size <= 6000 for size in sizes.values())
    assert max(sizes.values()) >= 5000  # one sample tests the size limit for real


def test_a_retry_lists_the_problems_within_its_budget() -> None:
    request = scope_request(context(), Redactor([]), "Scope", None)

    retry = request.with_problems([f"tasks[{n}].title: the title is blank" for n in range(200)])

    assert retry.user.startswith(request.user)
    added = retry.user[len(request.user) :]
    assert "Your previous answer couldn't be used" in added
    assert len(added) <= RETRY_PROBLEMS_CHARS + 120
    assert "(more problems not listed)" in added


def test_a_transcript_part_gets_the_meeting_date_and_a_calendar() -> None:
    request = transcript_part_request(
        context(), date(2027, 1, 8), "[00:01:02] [[P1]]: I'll do it.", 2, 5
    )

    assert "Meeting date: Friday 2027-01-08." in request.user
    assert "Thu 2027-01-14" in request.user and "Fri 2027-01-22" in request.user
    assert "part 2 of 5" in request.user
    task = request.schema["properties"]["tasks"]["items"]
    assert task["properties"]["owner"] == {"type": ["string", "null"]}
    assert "step" not in task["properties"]
    assert "quote" in task["required"]


def test_the_largest_transcript_part_fits_in_one_call_even_when_retried() -> None:
    """A full part, a team with 12 long role names, the most a retry adds and the part's answer
    budget: still under the 7,000 a call may use."""
    big_team = [TeamMember(i, f"Role number {i:02d} with a long name", 40) for i in range(12)]
    request = transcript_part_request(
        context(project_name="P" * 120, team=big_team), date(2027, 1, 8), "x" * PART_CHARS, 99, 99
    )

    assert request.estimated_tokens(with_retry=True) + PART_ANSWER_TOKENS <= MAX_REQUEST_TOKENS


def test_someone_volunteering_is_the_owner() -> None:
    assert "if the speaker takes it themselves (\"I'll do it\"), that line's speaker stand-in" in (
        " ".join(TRANSCRIPT_SYSTEM.split())
    )


def test_a_meeting_task_says_which_tasks_must_be_finished_first() -> None:
    request = transcript_part_request(context(), date(2027, 1, 8), "[00:00:01] A: hi", 1, 1)

    one = request.schema["properties"]["tasks"]["items"]
    assert one["properties"]["after"] == {"type": "array", "items": {"type": "integer"}}
    assert "after" in one["required"]
    assert "after:" in TRANSCRIPT_SYSTEM and "starting at 1" in TRANSCRIPT_SYSTEM


def test_the_meeting_prompt_asks_for_work_no_one_took_on_but_not_ideas_put_off() -> None:
    assert "even if no one took it on" in TRANSCRIPT_SYSTEM
    assert "turned down or put off" in TRANSCRIPT_SYSTEM


def test_every_prompt_says_how_long_a_working_day_is() -> None:
    rule = "a working day is 8 hours, half a day 4 and a week 40"
    assert rule in TRANSCRIPT_SYSTEM and rule in SCOPE_SYSTEM and rule in STEPS_SYSTEM


def test_a_scope_task_has_no_after() -> None:
    request = scope_request(context(), Redactor(PEOPLE), "A new landing page.", None)

    assert "after" not in request.schema["properties"]["tasks"]["items"]["properties"]
