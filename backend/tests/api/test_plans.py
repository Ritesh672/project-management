"""Plan with AI over the API: asking, following, re-planning, approving, retrying, discarding."""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import get_settings
from app.main import app
from app.models import AIPlan, Project, Task, User
from app.models.enums import PlanError, PlanSource, PlanStatus, ProjectStatus, TaskSource
from app.repositories.ai_plans import AIPlanRepository
from tests.factories import make_admin, make_plan, make_project, make_user

SCOPE = {"source": "scope", "text": "A marketing site with a pricing page."}


@pytest.fixture(autouse=True)
def ai_key() -> Iterator[None]:
    """AI planning is set up unless a test says otherwise."""
    settings = get_settings().model_copy(update={"llm_api_key": SecretStr("test-key")})
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture()
def admin(db_session: Session) -> User:
    return make_admin(db_session)


@pytest.fixture()
def asha(db_session: Session) -> User:
    return make_user(db_session, name="Asha Rao", job_role="Designer")


@pytest.fixture()
def ravi(db_session: Session) -> User:
    return make_user(db_session, name="Ravi Kumar", job_role="Frontend developer")


@pytest.fixture()
def site(db_session: Session, admin: User) -> Project:
    return make_project(
        db_session, manager=admin, name="Site", start=date(2027, 1, 4), deadline=date(2027, 2, 26)
    )


@pytest.fixture()
def as_admin(sign_in: Callable[[User], TestClient], admin: User) -> TestClient:
    return sign_in(admin)


def draft_task(
    title: str, role: str, assignee: int | None, due: str | None, **kw: Any
) -> dict[str, Any]:
    return {
        "step": 0,
        "title": title,
        "description": "What done looks like.",
        "job_role": role,
        "estimate_hours": 4,
        "priority": "medium",
        "include": True,
        "flags": [],
        "assignee_id": assignee,
        "assignee_source": "allocator" if assignee else None,
        "due_date": due,
        "due_source": "allocator" if due else None,
        "reason": "Designer free soonest: done Mon 11 Jan",
    } | kw


def save_draft(session: Session, plan: AIPlan) -> None:
    """Save a draft changed in place: a JSON column's inner change is saved only when marked,
    and the API reads the plan fresh from the database."""
    flag_modified(plan, "result")
    session.flush()


@pytest.fixture()
def ready(db_session: Session, site: Project, admin: User, asha: User, ravi: User) -> AIPlan:
    plan = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.READY)
    plan.result = {
        "version": 1,
        "steps": [{"name": "Design", "flags": []}],
        "tasks": [
            draft_task("Sketch the pages", "Designer", asha.id, "2027-01-11"),
            draft_task("Build the pricing page", "Frontend developer", ravi.id, "2027-01-11"),
        ],
        "notes": [],
        "first_day": "2027-01-11",
        "ends_on": "2027-01-11",
        "overrun_working_days": 0,
        "calls": [
            {
                "model": "m",
                "seconds": 2.0,
                "prompt_tokens": 900,
                "answer_tokens": 700,
                "finish_reason": "stop",
                "usable": True,
            }
        ],
    }
    db_session.flush()
    return plan


def edits(plan: AIPlan, **changes: dict[str, Any]) -> dict[str, Any]:
    """The draft's tasks as the review would send them, with changes by index."""
    tasks = []
    for index, task in enumerate(plan.result["tasks"]):
        row = {
            k: task[k]
            for k in (
                "title",
                "description",
                "job_role",
                "estimate_hours",
                "priority",
                "include",
                "assignee_id",
                "due_date",
            )
        }
        tasks.append(row | changes.get(str(index), {}))
    return {"tasks": tasks}


# Asking


def test_an_admin_queues_a_plan(as_admin: TestClient, site: Project, db_session: Session) -> None:
    response = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE)

    assert response.status_code == 202
    body = response.json()
    assert (body["status"], body["source"], body["has_text"], body["draft"]) == (
        "queued",
        "scope",
        True,
        None,
    )
    stored = db_session.get(AIPlan, body["id"])
    assert stored.input_text == SCOPE["text"]


def test_the_scope_text_is_never_sent_back(as_admin: TestClient, site: Project) -> None:
    body = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE).json()

    assert SCOPE["text"] not in str(body)
    assert SCOPE["text"] not in as_admin.get(f"/api/plans/{body['id']}").text


def test_given_steps_and_a_picked_team_are_kept(
    as_admin: TestClient, site: Project, asha: User
) -> None:
    body = as_admin.post(
        f"/api/projects/{site.id}/plans",
        json=SCOPE | {"source": "steps", "steps": ["Design", "Build"], "team_ids": [asha.id]},
    ).json()

    assert (body["steps"], body["team_ids"]) == (["Design", "Build"], [asha.id])


@pytest.mark.parametrize(
    ("body", "field"),
    [
        (SCOPE | {"text": "   "}, "body.text"),
        (SCOPE | {"text": "x" * 6001}, "body.text"),
        ({"source": "steps", "text": "Scope"}, "body.steps"),
        (SCOPE | {"steps": ["Design"]}, "body.steps"),
        ({"source": "steps", "text": "S", "steps": ["Design", "design"]}, "body.steps"),
        ({"source": "steps", "text": "S", "steps": ["x" * 81]}, "body.steps.0"),
        ({"source": "steps", "text": "S", "steps": [f"S{n}" for n in range(13)]}, "body.steps"),
        ({"source": "transcript", "text": "[00:01] A: hi"}, "body.meeting_date"),
        (SCOPE | {"meeting_date": "2027-01-08"}, "body.meeting_date"),
        (SCOPE | {"team_ids": []}, "body.team_ids"),
        (SCOPE | {"team_ids": [3, 3]}, "body.team_ids"),
    ],
    ids=[
        "blank",
        "long",
        "steps-missing",
        "steps-unasked",
        "steps-same",
        "step-long",
        "steps-13",
        "date-missing",
        "date-unasked",
        "team-empty",
        "team-twice",
    ],
)
def test_input_rules(as_admin: TestClient, site: Project, body: dict[str, Any], field: str) -> None:
    response = as_admin.post(f"/api/projects/{site.id}/plans", json=body)

    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == [field]


def test_a_meeting_date_in_the_future_is_refused(as_admin: TestClient, site: Project) -> None:
    response = as_admin.post(
        f"/api/projects/{site.id}/plans",
        json={
            "source": "transcript",
            "text": "[00:00:01] A: I'll do it.",
            "meeting_date": "2027-01-12",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "meeting_date"


def test_the_team_holds_only_active_employees(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    gone = make_user(db_session, job_role="Tester", active=False)

    response = as_admin.post(
        f"/api/projects/{site.id}/plans", json=SCOPE | {"team_ids": [admin.id, gone.id]}
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "team_ids"


def test_one_open_plan_per_project(as_admin: TestClient, site: Project) -> None:
    first = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE).json()

    second = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE)

    assert second.status_code == 409
    assert second.json()["error"]["details"] == {"plan_id": first["id"]}


@pytest.mark.parametrize("state", [ProjectStatus.PAUSED, ProjectStatus.COMPLETED])
def test_a_paused_or_completed_project_cant_be_planned(
    as_admin: TestClient, site: Project, db_session: Session, state: ProjectStatus
) -> None:
    site.status = state
    site.paused_at = datetime(2027, 1, 8, tzinfo=UTC) if state == ProjectStatus.PAUSED else None
    db_session.flush()

    assert as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE).status_code == 409


def test_without_an_ai_key_planning_is_off(as_admin: TestClient, site: Project) -> None:
    settings = get_settings().model_copy(update={"llm_api_key": None})
    app.dependency_overrides[get_settings] = lambda: settings

    response = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_unavailable"
    assert (
        response.json()["error"]["message"]
        == "AI planning is off on this server. You can still add tasks by hand."
    )


def test_employees_cant_use_plans(
    sign_in: Callable[[User], TestClient], asha: User, site: Project, ready: AIPlan
) -> None:
    client = sign_in(asha)

    assert client.post(f"/api/projects/{site.id}/plans", json=SCOPE).status_code == 403
    assert client.get(f"/api/projects/{site.id}/plans").status_code == 403
    assert client.get(f"/api/plans/{ready.id}").status_code == 403
    assert client.post(f"/api/plans/{ready.id}/allocate", json=edits(ready)).status_code == 403
    assert client.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).status_code == 403
    assert client.post(f"/api/plans/{ready.id}/retry").status_code == 403
    assert client.delete(f"/api/plans/{ready.id}").status_code == 403


def test_a_missing_project_or_plan_is_404(as_admin: TestClient) -> None:
    assert as_admin.post("/api/projects/999999/plans", json=SCOPE).status_code == 404
    assert as_admin.get("/api/projects/999999/plans").status_code == 404
    assert as_admin.get("/api/plans/999999").status_code == 404


# Following


def test_a_ready_plan_shows_its_draft_and_costs(
    as_admin: TestClient, ready: AIPlan, asha: User
) -> None:
    body = as_admin.get(f"/api/plans/{ready.id}").json()

    assert body["status"] == "ready"
    assert body["draft"]["tasks"][0]["assignee_id"] == asha.id
    assert body["draft"]["ends_on"] == "2027-01-11"
    assert body["calls"][0]["prompt_tokens"] == 900


def test_a_failed_plan_says_why_in_a_sentence(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    failed = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)
    failed.error = PlanError.AI_QUOTA
    db_session.flush()

    body = as_admin.get(f"/api/plans/{failed.id}").json()

    assert body["error"] == "ai_quota"
    assert body["error_message"].startswith("The free AI limit for today is used up.")


def test_plans_are_listed_newest_first(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    old = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.APPLIED)
    new = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)

    ids = [p["id"] for p in as_admin.get(f"/api/projects/{site.id}/plans").json()]

    assert ids == [new.id, old.id]


# Re-plan dates


def test_re_plan_keeps_the_person_the_admin_chose(
    as_admin: TestClient, ready: AIPlan, asha: User, ravi: User
) -> None:
    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate", json=edits(ready, **{"1": {"assignee_id": asha.id}})
    ).json()

    task = body["draft"]["tasks"][1]
    assert (task["assignee_id"], task["assignee_source"], task["reason"]) == (
        asha.id,
        "admin",
        "Chosen by you",
    )


def test_re_plan_keeps_the_date_the_admin_set(as_admin: TestClient, ready: AIPlan) -> None:
    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate", json=edits(ready, **{"0": {"due_date": "2027-01-20"}})
    ).json()

    task = body["draft"]["tasks"][0]
    assert (task["due_date"], task["due_source"]) == ("2027-01-20", "admin")


def test_re_plan_needs_every_task_in_order(as_admin: TestClient, ready: AIPlan) -> None:
    one_short = {"tasks": edits(ready)["tasks"][:1]}

    response = as_admin.post(f"/api/plans/{ready.id}/allocate", json=one_short)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "tasks"


def test_only_a_ready_plan_can_be_re_planned_or_applied(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    queued = make_plan(db_session, project=site, requested_by=admin)

    assert as_admin.post(f"/api/plans/{queued.id}/allocate", json={"tasks": []}).status_code == 409
    assert as_admin.post(f"/api/plans/{queued.id}/apply", json={"tasks": []}).status_code == 409


# Create the tasks


def test_applying_creates_the_ticked_tasks_as_edited(
    as_admin: TestClient, ready: AIPlan, site: Project, asha: User, db_session: Session
) -> None:
    response = as_admin.post(
        f"/api/plans/{ready.id}/apply",
        json=edits(
            ready,
            **{
                "0": {"title": "Sketch home and pricing", "estimate_hours": 6},
                "1": {"include": False},
            },
        ),
    )

    assert response.status_code == 201
    created = response.json()
    assert created["created"] == 1
    task = db_session.get(Task, created["task_ids"][0])
    assert (task.project_id, task.title, task.estimate_hours, task.assignee_id) == (
        site.id,
        "Sketch home and pricing",
        6,
        asha.id,
    )
    assert (task.due_date, task.source, task.job_role) == (
        date(2027, 1, 11),
        TaskSource.AI,
        "Designer",
    )
    db_session.expire_all()
    applied = db_session.get(AIPlan, ready.id)
    assert (applied.status, applied.input_text) == (PlanStatus.APPLIED, None)
    assert applied.result["created_task_ids"] == created["task_ids"]


def test_applying_needs_at_least_one_ticked_task(as_admin: TestClient, ready: AIPlan) -> None:
    none = edits(ready, **{"0": {"include": False}, "1": {"include": False}})

    response = as_admin.post(f"/api/plans/{ready.id}/apply", json=none)

    assert response.status_code == 422


def test_a_person_who_left_since_blocks_the_whole_apply(
    as_admin: TestClient, ready: AIPlan, ravi: User, db_session: Session
) -> None:
    ravi.is_active = False
    db_session.flush()

    response = as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready))

    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == ["tasks.1.assignee_id"]
    assert db_session.scalars(select(Task).where(Task.project_id == ready.project_id)).all() == []


def test_a_plan_is_applied_only_once(as_admin: TestClient, ready: AIPlan) -> None:
    assert as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).status_code == 201
    assert as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).status_code == 409


def test_a_project_paused_since_the_draft_cant_take_its_tasks(
    as_admin: TestClient, ready: AIPlan, site: Project, db_session: Session
) -> None:
    site.status = ProjectStatus.PAUSED
    site.paused_at = datetime(2027, 1, 8, tzinfo=UTC)
    db_session.flush()

    assert as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).status_code == 409


def test_a_meeting_task_keeps_the_words_that_agreed_it(
    as_admin: TestClient, ready: AIPlan, db_session: Session
) -> None:
    ready.source = PlanSource.TRANSCRIPT
    ready.meeting_date = date(2027, 1, 8)
    ready.result = ready.result | {
        "tasks": [
            ready.result["tasks"][0]
            | {"quote": "Asha will sketch the pages", "quote_time": "00:12:04"},
            ready.result["tasks"][1],
        ]
    }
    db_session.flush()

    created = as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).json()

    task = db_session.get(Task, created["task_ids"][0])
    assert task.description.endswith(
        'From the meeting on 8 Jan 2027 (00:12:04): "Asha will sketch the pages"'
    )


# Try again and discard


def test_try_again_queues_a_failed_plan_with_its_text(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    failed = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)
    failed.result, failed.model = {"calls": [{"model": "m"}]}, "m"
    db_session.flush()

    body = as_admin.post(f"/api/plans/{failed.id}/retry").json()

    assert (body["status"], body["error"], body["model"], body["calls"]) == (
        "queued",
        None,
        None,
        [],
    )


def test_try_again_needs_a_failed_plan_that_still_has_its_text(
    as_admin: TestClient, site: Project, admin: User, ready: AIPlan, db_session: Session
) -> None:
    assert as_admin.post(f"/api/plans/{ready.id}/retry").status_code == 409
    other = make_project(db_session, manager=admin, name="Other")
    textless = make_plan(
        db_session, project=other, requested_by=admin, status=PlanStatus.FAILED, input_text=None
    )

    response = as_admin.post(f"/api/plans/{textless.id}/retry")

    assert response.status_code == 409
    assert "Start a new plan" in response.json()["error"]["message"]


def test_try_again_waits_for_the_open_plan(
    as_admin: TestClient, site: Project, admin: User, ready: AIPlan, db_session: Session
) -> None:
    failed = make_plan(db_session, project=site, requested_by=admin, status=PlanStatus.FAILED)

    assert as_admin.post(f"/api/plans/{failed.id}/retry").status_code == 409


def test_discarding_removes_the_plan_and_its_text(
    as_admin: TestClient, ready: AIPlan, db_session: Session
) -> None:
    assert as_admin.delete(f"/api/plans/{ready.id}").status_code == 204

    db_session.expire_all()
    assert db_session.get(AIPlan, ready.id) is None


def test_an_applied_plan_cant_be_discarded(as_admin: TestClient, ready: AIPlan) -> None:
    as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready))

    assert as_admin.delete(f"/api/plans/{ready.id}").status_code == 409


def test_the_largest_inputs_are_accepted(
    as_admin: TestClient, site: Project, admin: User, db_session: Session
) -> None:
    body = {"source": "steps", "text": "s" * 6000, "steps": [f"Step {n}" for n in range(12)]}

    assert as_admin.post(f"/api/projects/{site.id}/plans", json=body).status_code == 202


def test_a_transcript_too_long_once_tidied_is_refused(as_admin: TestClient, site: Project) -> None:
    body = {
        "source": "transcript",
        "text": "word " * 25_000,
        "meeting_date": "2027-01-08",
    }  # 125,000

    response = as_admin.post(f"/api/projects/{site.id}/plans", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "text"


def test_a_transcript_is_stored_tidy_one_line_per_turn(
    as_admin: TestClient, site: Project, db_session: Session
) -> None:
    vtt = (
        "WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\n<v Asha Rao>I'll sketch the pages\n\n"
        "2\n00:00:04.000 --> 00:00:06.000\n<v Asha Rao>by Friday.\n"
    )
    body = {"source": "transcript", "text": vtt, "meeting_date": "2027-01-08"}

    response = as_admin.post(f"/api/projects/{site.id}/plans", json=body)

    assert response.status_code == 202
    stored = db_session.get(AIPlan, response.json()["id"])
    assert stored is not None
    assert stored.input_text == "[00:00:01] Asha Rao: I'll sketch the pages by Friday."


def test_a_long_raw_file_that_tidies_under_the_limit_is_taken(
    as_admin: TestClient, site: Project
) -> None:
    cues = "".join(
        f"{n}\n00:{n // 3600:02d}:{n % 60:02d}.000 --> 00:{n // 3600:02d}:{n % 60:02d}.900\nok\n\n"
        for n in range(6000)
    )  # about 233,000 characters as sent, 84,000 once tidied
    body = {"source": "transcript", "text": "WEBVTT\n\n" + cues, "meeting_date": "2027-01-08"}

    assert len(body["text"]) > 200_000
    assert as_admin.post(f"/api/projects/{site.id}/plans", json=body).status_code == 202


def test_a_transcript_with_only_timings_is_refused(as_admin: TestClient, site: Project) -> None:
    body = {
        "source": "transcript",
        "text": "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\n\n",
        "meeting_date": "2027-01-08",
    }

    response = as_admin.post(f"/api/projects/{site.id}/plans", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0] == {
        "field": "text",
        "message": "The transcript has no lines of talk in it, only timings or headers.",
    }


def test_a_plan_made_at_the_same_moment_is_a_409_naming_the_winner(
    as_admin: TestClient,
    site: Project,
    admin: User,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    winner = make_plan(db_session, project=site, requested_by=admin)
    db_session.commit()  # the other request got there first
    real = AIPlanRepository.open_plan_id
    calls = {"n": 0}

    def misses_it_first(self, project_id):  # noqa: ANN001, ANN202
        calls["n"] += 1
        return None if calls["n"] == 1 else real(self, project_id)  # the check ran before it landed

    monkeypatch.setattr(AIPlanRepository, "open_plan_id", misses_it_first)

    response = as_admin.post(f"/api/projects/{site.id}/plans", json=SCOPE)

    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"plan_id": winner.id}


def test_clearing_a_person_hands_the_task_back_to_the_planner(
    as_admin: TestClient, ready: AIPlan, db_session: Session
) -> None:
    ready.result["tasks"][0] |= {
        "assignee_source": "admin",
        "flags": [{"code": "chosen_unavailable", "message": "left"}],
    }
    save_draft(db_session, ready)

    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate", json=edits(ready, **{"0": {"assignee_id": None}})
    ).json()

    task = body["draft"]["tasks"][0]
    assert task["assignee_source"] == "allocator" and task["assignee_id"] is not None
    assert task["flags"] == []


def test_choosing_someone_settles_a_shared_first_name(
    as_admin: TestClient, ready: AIPlan, db_session: Session, asha: User, ravi: User
) -> None:
    confirm = {"code": "confirm_person", "message": "One of 2 people called Ravi: confirm"}
    ready.result["tasks"][0] |= {"candidates": [asha.id, ravi.id], "flags": [confirm]}
    save_draft(db_session, ready)
    chosen = {"0": {"assignee_id": ravi.id}}

    body = as_admin.post(f"/api/plans/{ready.id}/allocate", json=edits(ready, **chosen)).json()

    task = body["draft"]["tasks"][0]
    assert (task["assignee_id"], task["assignee_source"]) == (ravi.id, "admin")
    assert task["flags"] == []


def test_clearing_the_person_keeps_a_shared_name_to_confirm(
    as_admin: TestClient, ready: AIPlan, db_session: Session, asha: User, ravi: User
) -> None:
    confirm = {"code": "confirm_person", "message": "One of 2 people called Ravi: confirm"}
    ready.result["tasks"][0] |= {"candidates": [asha.id, ravi.id], "flags": [confirm]}
    save_draft(db_session, ready)

    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate", json=edits(ready, **{"0": {"assignee_id": None}})
    ).json()

    task = body["draft"]["tasks"][0]
    assert task["assignee_id"] in {asha.id, ravi.id}
    assert [f["code"] for f in task["flags"]] == ["confirm_person"]


def test_a_long_description_never_cuts_off_the_meetings_words(
    as_admin: TestClient, ready: AIPlan, db_session: Session
) -> None:
    ready.source = PlanSource.TRANSCRIPT
    ready.meeting_date = date(2027, 1, 8)
    first = ready.result["tasks"][0] | {
        "description": "d" * 5000,
        "quote": "Asha will sketch the pages",
    }
    ready.result = ready.result | {"tasks": [first, ready.result["tasks"][1]]}
    db_session.flush()

    created = as_admin.post(f"/api/plans/{ready.id}/apply", json=edits(ready)).json()

    task = db_session.get(Task, created["task_ids"][0])
    assert len(task.description) <= 5000
    assert task.description.endswith('"Asha will sketch the pages"')


def test_a_draft_stored_before_after_existed_reads_as_waiting_for_nothing(
    as_admin: TestClient, ready: AIPlan
) -> None:
    body = as_admin.get(f"/api/plans/{ready.id}").json()

    assert [task["after"] for task in body["draft"]["tasks"]] == [[], []]


def test_re_plan_keeps_the_order_the_meeting_set(
    as_admin: TestClient, ready: AIPlan, db_session: Session
) -> None:
    ready.result = ready.result | {
        "tasks": [ready.result["tasks"][0], ready.result["tasks"][1] | {"after": [0]}]
    }
    db_session.flush()

    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate",
        json=edits(ready, **{"0": {"estimate_hours": 16}}),  # the sketches now take two days
    ).json()

    sketch, build = body["draft"]["tasks"]
    assert build["after"] == [0]
    assert build["due_date"] > sketch["due_date"]


def test_re_plan_flags_a_date_past_the_deadline(
    as_admin: TestClient, ready: AIPlan, site: Project
) -> None:
    late = (site.deadline + timedelta(days=3)).isoformat()

    body = as_admin.post(
        f"/api/plans/{ready.id}/allocate", json=edits(ready, **{"0": {"due_date": late}})
    ).json()

    assert [f["code"] for f in body["draft"]["tasks"][0]["flags"]] == ["after_deadline"]
    assert body["draft"]["overrun_working_days"] > 0
