"""What the planner loads: the team it may assign, everyone's names, the project's tasks."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.ai.context import load_context, trial_context
from app.models.enums import ProjectStatus, Role, TaskStatus
from tests.factories import make_admin, make_project, make_task, make_user
from tests.fakes import FrozenClock


def test_the_team_is_active_employees_with_a_role_and_names_cover_everyone(
    db_session: Session, clock: FrozenClock
) -> None:
    admin = make_admin(db_session, name="Meera Iyer", job_role="Product lead")
    designer = make_user(db_session, name="Asha Rao", job_role="Designer", capacity=30)
    gone = make_user(db_session, name="Old Hand", job_role="Tester", active=False)
    project = make_project(db_session, manager=admin)
    done = make_task(db_session, project=project, title="Old work", status=TaskStatus.COMPLETED)

    context = load_context(db_session, project.id, None, clock.today())

    assert context is not None
    assert [(m.id, m.job_role, m.weekly_capacity_hours) for m in context.team] == [
        (designer.id, "Designer", 30)
    ]
    assert {p.id for p in context.people} >= {admin.id, designer.id, gone.id}
    assert [t.id for t in context.existing_tasks] == [done.id]  # finished tasks count too
    assert context.today == clock.today()


def test_only_the_picked_people_are_on_the_team(db_session: Session, clock: FrozenClock) -> None:
    admin = make_admin(db_session)
    one = make_user(db_session, job_role="Designer")
    make_user(db_session, job_role="Frontend developer")
    project = make_project(db_session, manager=admin)

    context = load_context(db_session, project.id, [one.id, admin.id], clock.today())

    assert [m.id for m in context.team] == [one.id]  # an admin picked by mistake isn't assignable


def test_an_employee_without_a_job_role_is_left_off(
    db_session: Session, clock: FrozenClock
) -> None:
    admin = make_admin(db_session)
    make_user(db_session, role=Role.ADMIN, job_role=None)
    project = make_project(db_session, manager=admin)

    assert load_context(db_session, project.id, None, clock.today()).team == []


def test_a_missing_project_has_no_context(db_session: Session, clock: FrozenClock) -> None:
    assert load_context(db_session, 999_999, None, clock.today()) is None


def test_the_trial_project_runs_six_weeks_from_today(
    db_session: Session, clock: FrozenClock
) -> None:
    make_user(db_session, job_role="Designer")

    context = trial_context(db_session, clock.today())

    assert (context.deadline - context.start_date).days == 42
    assert context.existing_tasks == []
    assert context.team


def test_assignable_people_carry_the_hours_of_their_open_tasks(
    db_session: Session, clock: FrozenClock
) -> None:
    admin = make_admin(db_session)
    busy = make_user(db_session, job_role="Designer")
    idle = make_user(db_session, job_role="Designer")
    one = make_project(db_session, manager=admin, name="One")
    two = make_project(db_session, manager=admin, name="Two")
    make_task(db_session, project=one, assignee=busy, estimate_hours=6)
    make_task(
        db_session, project=two, assignee=busy, estimate_hours=2.5, status=TaskStatus.IN_PROGRESS
    )
    make_task(
        db_session, project=two, assignee=busy, estimate_hours=40, status=TaskStatus.COMPLETED
    )

    context = load_context(db_session, one.id, [idle.id], clock.today())

    hours = {m.id: m.queued_hours for m in context.assignable}
    assert hours[busy.id] == 8.5  # open work on any project; finished work doesn't count
    assert hours[idle.id] == 0
    assert [m.id for m in context.team] == [idle.id]
    assert admin.id not in hours


def test_work_in_review_still_fills_its_assignees_days_and_is_checked_for_duplicates(
    db_session: Session, clock: FrozenClock
) -> None:
    """Work can come back from review, so the planner treats its hours as still to do."""
    asha = make_user(db_session, job_role="Designer")
    project = make_project(db_session, manager=make_admin(db_session))
    task = make_task(
        db_session, project=project, assignee=asha, estimate_hours=6, status=TaskStatus.REVIEW
    )

    context = load_context(db_session, project.id, None, clock.today())

    assert [m.queued_hours for m in context.team] == [6]
    assert [t.id for t in context.existing_tasks] == [task.id]


def test_work_in_a_paused_or_completed_project_isnt_queued_hours(
    db_session: Session, clock: FrozenClock
) -> None:
    """A project on hold isn't current work: the planner sees only ongoing projects' open hours."""
    admin = make_admin(db_session)
    held = make_user(db_session, job_role="Designer")
    only_held = make_user(db_session, job_role="Designer")
    ongoing = make_project(db_session, manager=admin, name="Ongoing")
    for status, name in [(ProjectStatus.PAUSED, "Paused"), (ProjectStatus.COMPLETED, "Done")]:
        on_hold = make_project(db_session, manager=admin, name=name, status=status)
        make_task(db_session, project=on_hold, assignee=held, estimate_hours=30)
        make_task(db_session, project=on_hold, assignee=only_held, estimate_hours=12)
    make_task(db_session, project=ongoing, assignee=held, estimate_hours=5)

    context = load_context(db_session, ongoing.id, [], clock.today())

    hours = {m.id: m.queued_hours for m in context.assignable}
    assert hours[held.id] == 5  # the ongoing project's task only
    assert hours[only_held.id] == 0  # still listed, with nothing queued


def test_work_in_an_archived_project_isnt_queued_hours(
    db_session: Session, clock: FrozenClock
) -> None:
    """An archived project is put away, whatever its status: none of its open work is queued."""
    admin = make_admin(db_session)
    shelved = make_user(db_session, job_role="Designer")
    ongoing = make_project(db_session, manager=admin, name="Ongoing")
    archived = make_project(db_session, manager=admin, name="Archived")
    make_task(db_session, project=archived, assignee=shelved, estimate_hours=20)
    archived.archived_at, archived.archived_by_id = datetime(2027, 1, 8, tzinfo=UTC), admin.id
    db_session.flush()

    context = load_context(db_session, ongoing.id, None, clock.today())

    assert context is not None
    hours = {m.id: m.queued_hours for m in context.assignable}
    assert hours[shelved.id] == 0
