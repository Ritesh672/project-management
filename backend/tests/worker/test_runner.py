"""The plan runner: claiming, handlers, outcomes, progress, discarding, restarts and clean-up.

The runner's sessions are the test's own session (commits are savepoints), and the models are a
fake client, so nothing here touches the network.
"""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.client import EndpointError, ModelEndpoint, ModelReply
from app.ai.jobs import PlanJob
from app.ai.pacer import ModelPacer
from app.ai.plan_errors import PlanDiscardedError, PlanFailedError
from app.core.errors import AIQuotaError, AIUnavailableError
from app.models import AIPlan, Project, User
from app.models.enums import PlanError, PlanSource, PlanStatus
from app.worker.runner import PlanRunner
from tests.factories import make_admin, make_plan, make_project
from tests.fakes import FrozenClock

MODEL = ModelEndpoint("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "k")


class OneModel:
    """A client with one model that always answers {"tasks": []}."""

    endpoints = [MODEL]

    def ask(self, endpoint: ModelEndpoint, **_: Any) -> ModelReply:
        return ModelReply({"tasks": []}, endpoint.label, 0.1)


@pytest.fixture()
def owner(db_session: Session) -> tuple[Project, User]:
    admin = make_admin(db_session)
    return make_project(db_session, manager=admin), admin


def runner_for(
    db_session: Session,
    clock: FrozenClock,
    handlers: dict,  # type: ignore[type-arg]
    stopping: threading.Event | None = None,
) -> PlanRunner:
    @contextmanager
    def sessions() -> Iterator[Session]:
        yield db_session  # the test's session: never closed here

    return PlanRunner(
        sessions,
        clock,
        pacers=lambda: ModelPacer(OneModel(), {}, sleep=lambda _s: None),
        handlers=handlers,
        stopping=stopping,
    )


def asks_the_model(job: PlanJob, pacer: ModelPacer) -> dict[str, Any]:
    reply = pacer.complete_json(system="s", user=job.text, schema_name="plan", schema={})
    return {"tasks": reply.data["tasks"], "saw": job.text}


def reload(db_session: Session, plan_id: int) -> AIPlan | None:
    db_session.expire_all()
    return db_session.get(AIPlan, plan_id)


def test_nothing_queued_means_nothing_to_run(db_session: Session, clock: FrozenClock) -> None:
    assert runner_for(db_session, clock, {}).run_next() is None


def test_a_plan_runs_to_ready_with_its_result_and_model(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)

    ran = runner_for(db_session, clock, {PlanSource.SCOPE: asks_the_model}).run_next()

    assert ran == plan.id
    done = reload(db_session, plan.id)
    assert done.status == PlanStatus.READY
    assert done.result == {"tasks": [], "saw": plan.input_text}
    assert done.model == "openai/gpt-oss-120b"
    assert done.error is None
    assert done.started_at == done.finished_at == clock.now()


def test_the_handler_gets_the_plans_input(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin, source=PlanSource.STEPS)
    plan.team_ids = [4, 2]
    db_session.flush()
    seen: list[PlanJob] = []

    def records(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        seen.append(job)
        return {}

    runner_for(db_session, clock, {PlanSource.STEPS: records}).run_next()

    job = seen[0]
    assert (job.id, job.project_id, job.source) == (plan.id, project.id, PlanSource.STEPS)
    assert job.text == plan.input_text
    assert job.steps == ["Design", "Build"]
    assert job.team_ids == [4, 2]
    assert job.meeting_date is None


def test_a_transcript_job_carries_the_meeting_date(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin, source=PlanSource.TRANSCRIPT)
    seen: list[PlanJob] = []

    runner_for(
        db_session, clock, {PlanSource.TRANSCRIPT: lambda job, _p: seen.append(job) or {}}
    ).run_next()

    assert seen[0].meeting_date == date(2027, 1, 8)


def test_the_oldest_queued_plan_goes_first(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    other = make_project(db_session, manager=admin, name="Second project")
    newer = make_plan(
        db_session,
        project=project,
        requested_by=admin,
        created_at=datetime(2027, 1, 11, tzinfo=UTC),
    )
    older = make_plan(  # made later in this test, so a higher id, but asked for earlier
        db_session, project=other, requested_by=admin, created_at=datetime(2027, 1, 10, tzinfo=UTC)
    )
    runner = runner_for(db_session, clock, {PlanSource.SCOPE: lambda _j, _p: {}})

    assert [runner.run_next(), runner.run_next(), runner.run_next()] == [older.id, newer.id, None]


def test_only_queued_plans_are_claimed(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    for status in (PlanStatus.READY, PlanStatus.FAILED, PlanStatus.APPLIED):
        other = make_project(db_session, manager=admin, name=f"Project {status.value}")
        make_plan(db_session, project=other, requested_by=admin, status=status)

    assert runner_for(db_session, clock, {PlanSource.SCOPE: lambda _j, _p: {}}).run_next() is None


def test_while_it_runs_the_plan_shows_as_running_and_wanted(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)
    during: dict[str, Any] = {}

    def looks(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        during["status"] = db_session.scalar(select(AIPlan.status).where(AIPlan.id == job.id))
        during["wanted"] = job.still_wanted()
        return {}

    runner_for(db_session, clock, {PlanSource.SCOPE: looks}).run_next()

    assert during == {"status": PlanStatus.RUNNING, "wanted": True}
    assert reload(db_session, plan.id).status == PlanStatus.READY


def test_progress_is_saved_as_parts_are_read(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin, source=PlanSource.TRANSCRIPT)
    seen: list[tuple[int, int]] = []

    def reads_parts(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        for done in range(1, 4):
            job.report_progress(done, 3)
            current = reload(db_session, job.id)
            seen.append((current.parts_done, current.parts_total))
        return {}

    runner_for(db_session, clock, {PlanSource.TRANSCRIPT: reads_parts}).run_next()

    assert seen == [(1, 3), (2, 3), (3, 3)]
    assert (reload(db_session, plan.id).parts_done, reload(db_session, plan.id).parts_total) == (
        3,
        3,
    )


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (PlanFailedError(PlanError.INVALID_ANSWER), PlanError.INVALID_ANSWER),
        (AIQuotaError("used up"), PlanError.AI_QUOTA),
        (AIUnavailableError("down"), PlanError.AI_UNAVAILABLE),
        (EndpointError("answer was not valid JSON", "answer"), PlanError.INVALID_ANSWER),
        (KeyError("anything"), PlanError.INTERNAL_ERROR),
    ],
    ids=["handler-says", "quota", "unavailable", "bad-answer", "crash"],
)
def test_a_failure_is_saved_with_its_code(
    db_session: Session,
    clock: FrozenClock,
    owner: tuple[Project, User],
    failure: Exception,
    code: PlanError,
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)

    def fails(_job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        raise failure

    runner_for(db_session, clock, {PlanSource.SCOPE: fails}).run_next()

    done = reload(db_session, plan.id)
    assert done.status == PlanStatus.FAILED
    assert done.error == code
    assert done.result is None
    assert done.finished_at == clock.now()


def test_a_failed_plan_frees_the_project_for_the_next_one(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin)

    def fails(_job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        raise AIQuotaError("used up")

    runner_for(db_session, clock, {PlanSource.SCOPE: fails}).run_next()

    assert make_plan(db_session, project=project, requested_by=admin).status == PlanStatus.QUEUED


def test_a_crash_is_logged_without_its_message(
    db_session: Session,
    clock: FrozenClock,
    owner: tuple[Project, User],
    caplog: pytest.LogCaptureFixture,
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin, input_text="Secret client roadmap")

    def crashes(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        raise ValueError(f"could not parse {job.text}")

    with caplog.at_level(logging.INFO, logger="taskflow.worker"):
        runner_for(db_session, clock, {PlanSource.SCOPE: crashes}).run_next()

    assert "ValueError at" in caplog.text
    assert "Secret client roadmap" not in caplog.text


def test_a_source_without_a_handler_fails_the_plan(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin, source=PlanSource.TRANSCRIPT)

    runner_for(db_session, clock, {PlanSource.SCOPE: asks_the_model}).run_next()

    assert reload(db_session, plan.id).error == PlanError.INTERNAL_ERROR


def test_a_plan_discarded_while_running_stops_and_stays_gone(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)
    plan_id = plan.id

    def discarded(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        db_session.delete(db_session.get(AIPlan, job.id))  # the admin pressed Discard
        db_session.commit()
        if not job.still_wanted():
            raise PlanDiscardedError
        return {"never": "saved"}

    assert runner_for(db_session, clock, {PlanSource.SCOPE: discarded}).run_next() == plan_id
    assert reload(db_session, plan_id) is None


def test_a_result_for_a_plan_discarded_at_the_last_moment_is_dropped(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan_id = make_plan(db_session, project=project, requested_by=admin).id

    def finishes_after_discard(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        db_session.delete(db_session.get(AIPlan, job.id))
        db_session.commit()
        return {"tasks": []}

    runner_for(db_session, clock, {PlanSource.SCOPE: finishes_after_discard}).run_next()

    assert reload(db_session, plan_id) is None


def test_on_start_plans_left_running_fail_as_restarted(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    other = make_project(db_session, manager=admin, name="Queued project")
    running = make_plan(db_session, project=project, requested_by=admin, status=PlanStatus.RUNNING)
    queued = make_plan(db_session, project=other, requested_by=admin)

    ids = runner_for(db_session, clock, {}).fail_interrupted()

    assert ids == [running.id]
    swept = reload(db_session, running.id)
    assert (swept.status, swept.error, swept.finished_at) == (
        PlanStatus.FAILED,
        PlanError.WORKER_RESTARTED,
        clock.now(),
    )
    assert reload(db_session, queued.id).status == PlanStatus.QUEUED


def test_old_input_text_is_deleted_after_seven_days(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    now = clock.now()

    def plan(status: PlanStatus, days_ago: float) -> AIPlan:
        target = make_project(db_session, manager=admin, name=f"P {status.value} {days_ago}")
        return make_plan(
            db_session,
            project=target,
            requested_by=admin,
            status=status,
            created_at=now - timedelta(days=days_ago),
        )

    old_ready = plan(PlanStatus.READY, 7.01)
    old_failed = plan(PlanStatus.FAILED, 30)
    recent = plan(PlanStatus.READY, 6.99)
    old_running = plan(PlanStatus.RUNNING, 8)

    assert runner_for(db_session, clock, {}).clear_old_inputs() == 2

    assert reload(db_session, old_ready.id).input_text is None
    assert reload(db_session, old_failed.id).input_text is None
    assert reload(db_session, recent.id).input_text is not None
    assert reload(db_session, old_running.id).input_text is not None


def test_claiming_logs_the_size_not_the_text(
    db_session: Session,
    clock: FrozenClock,
    owner: tuple[Project, User],
    caplog: pytest.LogCaptureFixture,
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin, input_text="Private scope words")

    with caplog.at_level(logging.INFO, logger="taskflow.worker"):
        runner_for(db_session, clock, {PlanSource.SCOPE: lambda _j, _p: {}}).run_next()

    assert "19 characters" in caplog.text
    assert "Private scope words" not in caplog.text


def test_a_stopping_worker_claims_nothing(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)
    stopping = threading.Event()
    stopping.set()

    ran = runner_for(db_session, clock, {PlanSource.SCOPE: asks_the_model}, stopping).run_next()

    assert ran is None
    assert reload(db_session, plan.id).status == PlanStatus.QUEUED


def test_a_plan_in_progress_goes_back_in_the_queue_when_the_worker_stops(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin, source=PlanSource.TRANSCRIPT)
    stopping = threading.Event()

    def stopped_midway(job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        job.report_progress(1, 4)
        stopping.set()  # SIGTERM arrives during part 2
        if not job.still_wanted():
            raise PlanDiscardedError
        return {"never": "saved"}

    runner = runner_for(db_session, clock, {PlanSource.TRANSCRIPT: stopped_midway}, stopping)
    assert runner.run_next() == plan.id

    back = reload(db_session, plan.id)
    assert (back.status, back.started_at, back.parts_done, back.parts_total) == (
        PlanStatus.QUEUED,
        None,
        0,
        0,
    )
    assert back.input_text is not None


def test_an_outcome_the_database_refuses_fails_the_plan_and_stays_out_of_the_logs(
    db_session: Session,
    clock: FrozenClock,
    owner: tuple[Project, User],
    caplog: pytest.LogCaptureFixture,
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)

    def answers_with_a_nul(_job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        return {"title": "Model answer text\u0000"}  # PostgreSQL can't store NUL in JSON text

    with caplog.at_level(logging.INFO, logger="taskflow.worker"):
        runner_for(db_session, clock, {PlanSource.SCOPE: answers_with_a_nul}).run_next()

    failed = reload(db_session, plan.id)
    assert (failed.status, failed.error, failed.result) == (
        PlanStatus.FAILED,
        PlanError.INTERNAL_ERROR,
        None,
    )
    assert "saving the outcome failed" in caplog.text
    assert "Model answer text" not in caplog.text


def test_a_failed_plan_keeps_the_token_counts_of_its_calls(
    db_session: Session, clock: FrozenClock, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)
    calls = [{"model": "m", "prompt_tokens": 900, "answer_tokens": 3000, "usable": False}]

    def fails_twice(_job: PlanJob, _pacer: ModelPacer) -> dict[str, Any]:
        raise PlanFailedError(PlanError.INVALID_ANSWER, calls)

    runner_for(db_session, clock, {PlanSource.SCOPE: fails_twice}).run_next()

    failed = reload(db_session, plan.id)
    assert (failed.error, failed.result) == (PlanError.INVALID_ANSWER, {"calls": calls})
