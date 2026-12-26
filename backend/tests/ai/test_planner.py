"""Drafting from a scope: what the model sees, the retry, the checks and what is stored.

The model is a scripted fake pacer; the database is the test's own session.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.ai.client import EndpointError, ModelReply
from app.ai.jobs import PlanJob
from app.ai.plan_errors import PlanDiscardedError, PlanFailedError
from app.ai.planner import Planner
from app.ai.transcript import normalise
from app.cli import try_meeting, try_plan
from app.models import AIPlan, Project
from app.models.enums import PlanError, PlanSource, PlanStatus
from app.worker.runner import PlanRunner
from tests.factories import make_admin, make_plan, make_project, make_task, make_user
from tests.fakes import FrozenClock


class ScriptedModel:
    """Stands in for the pacer: answers from a script and remembers every request."""

    def __init__(self, *answers: dict[str, Any] | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []
        self.models_used = ["openai/gpt-oss-120b"]
        self.client = type("Client", (), {"endpoints": ["one model"]})()

    def complete_json(self, **request: Any) -> ModelReply:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return ModelReply(answer, "api.groq.com · openai/gpt-oss-120b", 1.5, 1200, 800)


def good_answer(**overrides: Any) -> dict[str, Any]:
    return {
        "steps": ["Design", "Build"],
        "tasks": [
            {
                "step": 1,
                "title": "Sketch the pages with [[P1]]",
                "description": "Wireframes for home and pricing.",
                "job_role": "Designer",
                "estimate_hours": 6,
                "priority": "high",
            },
            {
                "step": 2,
                "title": "Build the pricing page",
                "description": "Three plans and a monthly/yearly switch.",
                "job_role": "frontend developer",
                "estimate_hours": 10,
                "priority": "medium",
            },
        ],
    } | overrides


@pytest.fixture()
def world(db_session: Session) -> dict[str, Any]:
    admin = make_admin(db_session, name="Meera Iyer")
    designer = make_user(db_session, name="Asha Rao", job_role="Designer")
    frontend = make_user(db_session, name="Ravi Kumar", job_role="Frontend developer")
    make_user(db_session, name="Old Hand", job_role="Tester", active=False)
    project = make_project(db_session, manager=admin, name="Website relaunch")
    project.description = "Meera Iyer sponsors it; Old Hand wrote the first version."
    db_session.flush()
    make_task(db_session, project=project, title="Build the pricing page")
    return {"admin": admin, "designer": designer, "frontend": frontend, "project": project}


def sessions_for(db_session: Session):  # noqa: ANN201
    @contextmanager
    def sessions() -> Iterator[Session]:
        yield db_session

    return sessions


def job_for(project: Project, **overrides: Any) -> PlanJob:
    values: dict[str, Any] = {
        "id": 1,
        "project_id": project.id,
        "source": PlanSource.SCOPE,
        "text": (
            "Marketing site: home and pricing pages. Asha Rao signs off the design, Ravi Kumar "
            "builds it, Meera approves the copy and Old Hand hands over the old site."
        ),
        "steps": None,
        "team_ids": None,
        "meeting_date": None,
        "report_progress": lambda _done, _total: None,
        "still_wanted": lambda: True,
    }
    return PlanJob(**(values | overrides))


def planner(db_session: Session, clock: FrozenClock) -> Planner:
    return Planner(sessions_for(db_session), clock, 3000)


def test_the_model_sees_roles_and_stand_ins_never_names(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer())

    planner(db_session, clock).scope(job_for(world["project"]), model)  # type: ignore[arg-type]

    sent = model.requests[0]
    everything = sent["system"] + sent["user"] + json.dumps(sent["schema"])
    for name in ("Asha", "Ravi", "Meera", "Iyer", "Old Hand"):  # admin and ex-employee included
        assert name not in everything
    assert "[[P1]] signs off the design, [[P2]] builds it, [[P3]] approves" in sent["user"]
    assert "[[P3]] sponsors it; [[P4]] wrote the first version." in sent["user"]
    roles = sent["schema"]["properties"]["tasks"]["items"]["properties"]["job_role"]["enum"]
    assert roles == ["Designer", "Frontend developer"]  # the inactive tester isn't on the team
    assert sent["max_tokens"] == 3000


def test_the_draft_is_stored_with_names_back_flags_and_token_counts(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer())

    result = planner(db_session, clock).scope(job_for(world["project"]), model)  # type: ignore[arg-type]

    assert result["version"] == 1
    assert [step["name"] for step in result["steps"]] == ["Design", "Build"]
    first, second = result["tasks"]
    assert second["job_role"] == "Frontend developer"
    assert second["include"] is False  # already on the project
    assert second["flags"][0]["code"] == "looks_like_existing"
    assert result["stand_ins"]["P1"] == world["designer"].id
    assert result["stand_ins"]["P3"] == world["admin"].id
    assert result["tasks"][0]["title"] == "Sketch the pages with Asha Rao"
    assert result["calls"] == [
        {
            "model": "api.groq.com · openai/gpt-oss-120b",
            "seconds": 1.5,
            "prompt_tokens": 1200,
            "answer_tokens": 800,
            "finish_reason": None,
            "usable": True,
        }
    ]


def test_the_admins_steps_are_used(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer(steps=["ignored"]))
    job = job_for(world["project"], source=PlanSource.STEPS, steps=["Plan", "Make"])

    result = planner(db_session, clock).steps(job, model)  # type: ignore[arg-type]

    assert [step["name"] for step in result["steps"]] == ["Plan", "Make"]
    assert "1. Plan\n2. Make" in model.requests[0]["user"]
    assert "steps" not in model.requests[0]["schema"]["properties"]


def test_only_the_picked_team_is_described(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer())
    job = job_for(world["project"], team_ids=[world["designer"].id])

    result = planner(db_session, clock).scope(job, model)  # type: ignore[arg-type]

    roles = model.requests[0]["schema"]["properties"]["tasks"]["items"]["properties"]["job_role"]
    assert roles["enum"] == ["Designer"]
    assert "no_one_has_role" in {flag["code"] for flag in result["tasks"][1]["flags"]}


def test_an_unusable_answer_is_asked_for_again_with_its_problems(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer(steps=["Only one"]), good_answer())

    result = planner(db_session, clock).scope(job_for(world["project"]), model)  # type: ignore[arg-type]

    first, retry = model.requests
    assert retry["user"].startswith(first["user"])
    assert "steps: give 2 to 6 steps, not 1" in retry["user"]
    assert [call["usable"] for call in result["calls"]] == [False, True]


def test_an_answer_that_isnt_json_is_asked_for_again_and_still_counted(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    cut_off = EndpointError("answer was cut off (output token limit)", "answer")
    cut_off.usage = {
        "model": "m",
        "seconds": 9.0,
        "prompt_tokens": 1500,
        "answer_tokens": 3000,
        "finish_reason": "length",
    }
    model = ScriptedModel(cut_off, good_answer())

    result = planner(db_session, clock).scope(job_for(world["project"]), model)  # type: ignore[arg-type]

    assert "cut off before it ended: use fewer, larger tasks" in model.requests[1]["user"]
    assert result["calls"][0] == cut_off.usage | {"usable": False}


def test_two_unusable_answers_fail_the_plan(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel({"tasks": []}, {"nonsense": True})

    with pytest.raises(PlanFailedError) as failure:
        planner(db_session, clock).scope(job_for(world["project"]), model)  # type: ignore[arg-type]

    assert failure.value.code == PlanError.INVALID_ANSWER
    assert len(model.requests) == 2
    assert [call["usable"] for call in failure.value.calls] == [False, False]


def test_a_plan_no_longer_wanted_asks_nothing(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    model = ScriptedModel(good_answer())

    with pytest.raises(PlanDiscardedError):
        planner(db_session, clock).scope(
            job_for(world["project"], still_wanted=lambda: False), model
        )  # type: ignore[arg-type]

    assert model.requests == []


def test_a_deleted_project_stops_the_plan(db_session: Session, clock: FrozenClock) -> None:
    gone = Project(id=999_999, name="Gone", start_date=date(2027, 1, 4), deadline=date(2027, 2, 1))

    with pytest.raises(PlanDiscardedError):
        planner(db_session, clock).scope(job_for(gone), ScriptedModel())  # type: ignore[arg-type]


def test_a_queued_scope_plan_runs_to_ready_in_the_worker(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    plan = make_plan(db_session, project=world["project"], requested_by=world["admin"])
    plans = Planner(sessions_for(db_session), clock, 3000)
    runner = PlanRunner(
        sessions_for(db_session),
        clock,
        pacers=lambda: ScriptedModel(good_answer()),  # type: ignore[arg-type,return-value]
        handlers={PlanSource.SCOPE: plans.scope, PlanSource.STEPS: plans.steps},
    )

    runner.run_next()

    db_session.expire_all()
    done = db_session.get(AIPlan, plan.id)
    assert done.status == PlanStatus.READY
    assert done.model == "openai/gpt-oss-120b"
    assert len(done.result["tasks"]) == 2
    assert "Asha" not in json.dumps(done.result["stand_ins"])


def test_try_plan_prints_the_cost_and_the_draft(
    db_session: Session,
    clock: FrozenClock,
    world: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = try_plan(db_session, ScriptedModel(good_answer()), clock, "A marketing site.", None)  # type: ignore[arg-type]

    out = capsys.readouterr().out
    assert code == 0
    assert "prompt 1200 tokens, answer 800 tokens" in out
    assert "2 steps, 2 tasks, 16 hours" in out
    assert "Ends " in out
    assert (
        "1. Design" in out
        and "- Build the pricing page (Frontend developer, 10 h, medium, due " in out
    )


def test_try_plan_refuses_a_scope_over_the_limit(
    db_session: Session, clock: FrozenClock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert try_plan(db_session, ScriptedModel(), clock, "x" * 6001, None) == 1  # type: ignore[arg-type]
    assert "1 to 6000 characters" in capsys.readouterr().out


def test_try_plan_reports_a_failed_draft(
    db_session: Session,
    clock: FrozenClock,
    world: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    model = ScriptedModel({"tasks": []}, {"tasks": []})

    assert try_plan(db_session, model, clock, "A site.", None) == 1  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "FAIL invalid_answer" in out
    assert out.count("prompt 1200 tokens, answer 800 tokens") == 2
    assert "(not usable)" in out


def test_the_draft_comes_with_people_due_dates_and_reasons(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    result = planner(db_session, clock).scope(
        job_for(world["project"]), ScriptedModel(good_answer())
    )  # type: ignore[arg-type]

    design, build = result["tasks"]
    assert (design["assignee_id"], design["assignee_source"]) == (world["designer"].id, "allocator")
    assert design["due_date"] == clock.today().isoformat()
    assert design["reason"].startswith("Designer free soonest")
    assert build["include"] is False and build["assignee_id"] is None  # left out: looks existing
    assert result["first_day"] == clock.today().isoformat()
    assert result["overrun_working_days"] == 0


MEETING = (
    "WEBVTT\n\n1\n00:00:12.000 --> 00:00:15.000\n<v Ravi Kumar>I'll build the pricing table by "
    "Thursday.\n\n2\n00:00:15.000 --> 00:00:18.000\n<v Meera Iyer>Thanks Ravi, that works.\n"
)


def meeting_answer() -> dict[str, Any]:
    return {
        "tasks": [
            {
                "title": "Build the pricing table",
                "description": "",
                "job_role": "Frontend developer",
                "estimate_hours": 6,
                "priority": "high",
                "owner": "[[P2]]",
                "due_said": "by Thursday",
                "due_date": "2027-01-14",
                "quote": "I'll build the pricing table by Thursday",
            }
        ]
    }


def test_a_queued_transcript_plan_runs_to_ready_in_the_worker(
    db_session: Session, clock: FrozenClock, world: dict[str, Any]
) -> None:
    plan = make_plan(
        db_session,
        project=world["project"],
        requested_by=world["admin"],
        source=PlanSource.TRANSCRIPT,
        input_text=normalise(MEETING),
    )
    model = ScriptedModel(meeting_answer())
    plans = Planner(sessions_for(db_session), clock, 3000)
    runner = PlanRunner(
        sessions_for(db_session),
        clock,
        pacers=lambda: model,  # type: ignore[arg-type,return-value]
        handlers={PlanSource.TRANSCRIPT: plans.transcript},
    )

    runner.run_next()

    db_session.expire_all()
    done = db_session.get(AIPlan, plan.id)
    assert done.status == PlanStatus.READY
    assert (done.parts_done, done.parts_total) == (1, 1)
    assert "Ravi" not in model.requests[0]["user"]
    [task] = done.result["tasks"]
    assert done.result["steps"][0]["name"] == "From the meeting on 8 Jan 2027"
    assert (task["assignee_id"], task["due_date"]) == (world["frontend"].id, "2027-01-14")
    assert task["quote_time"] == "00:00:12"


def test_try_plan_from_a_transcript_prints_parts_quotes_and_time(
    db_session: Session,
    clock: FrozenClock,
    world: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = try_meeting(
        db_session, ScriptedModel(meeting_answer()), clock, MEETING, date(2027, 1, 8)
    )  # type: ignore[arg-type]

    out = capsys.readouterr().out
    assert code == 0
    assert "characters once tidied, 1 part\n" in out
    assert "1. From the meeting on 8 Jan 2027" in out
    assert '"I\'ll build the pricing table by Thursday" 00:00:12' in out
    assert "Took " in out


def test_try_plan_refuses_a_transcript_with_no_talk(
    db_session: Session, clock: FrozenClock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert try_meeting(db_session, ScriptedModel(), clock, "WEBVTT\n\n", None) == 1  # type: ignore[arg-type]
    assert "once tidied (this one has 0)" in capsys.readouterr().out
