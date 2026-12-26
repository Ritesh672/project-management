"""The plan table's rules hold in the database, whatever the code does."""

from collections.abc import Callable

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AIPlan, Project, User
from app.models.enums import PlanError, PlanSource, PlanStatus
from tests.factories import make_admin, make_plan, make_project


@pytest.fixture()
def owner(db_session: Session) -> tuple[Project, User]:
    admin = make_admin(db_session)
    return make_project(db_session, manager=admin), admin


def rejected(db_session: Session, change: Callable[[], None]) -> None:
    """The change breaks a constraint when it reaches the database."""
    with pytest.raises(IntegrityError):
        change()
        db_session.flush()
    db_session.rollback()


@pytest.mark.parametrize("open_status", [PlanStatus.QUEUED, PlanStatus.RUNNING, PlanStatus.READY])
def test_a_project_has_one_open_plan_at_a_time(
    db_session: Session, owner: tuple[Project, User], open_status: PlanStatus
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin, status=open_status)

    rejected(db_session, lambda: make_plan(db_session, project=project, requested_by=admin))


@pytest.mark.parametrize("closed_status", [PlanStatus.FAILED, PlanStatus.APPLIED])
def test_failed_and_applied_plans_free_the_slot(
    db_session: Session, owner: tuple[Project, User], closed_status: PlanStatus
) -> None:
    project, admin = owner
    make_plan(db_session, project=project, requested_by=admin, status=closed_status)
    make_plan(db_session, project=project, requested_by=admin, status=closed_status)

    assert make_plan(db_session, project=project, requested_by=admin).status == PlanStatus.QUEUED


def test_other_projects_have_their_own_slot(
    db_session: Session, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    other = make_project(db_session, manager=admin, name="Another project")
    make_plan(db_session, project=project, requested_by=admin)

    assert make_plan(db_session, project=other, requested_by=admin).id


def test_only_a_failed_plan_has_an_error(db_session: Session, owner: tuple[Project, User]) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)

    def queued_with_error() -> None:
        plan.error = PlanError.AI_QUOTA

    rejected(db_session, queued_with_error)


def test_a_failed_plan_says_why(db_session: Session, owner: tuple[Project, User]) -> None:
    project, admin = owner
    failed = make_plan(db_session, project=project, requested_by=admin, status=PlanStatus.FAILED)

    def failed_without_error() -> None:
        failed.error = None

    rejected(db_session, failed_without_error)


def test_steps_come_with_the_steps_source_only(
    db_session: Session, owner: tuple[Project, User]
) -> None:
    project, admin = owner

    def steps_without_a_list() -> None:
        db_session.add(
            AIPlan(project_id=project.id, requested_by_id=admin.id, source=PlanSource.STEPS)
        )

    rejected(db_session, steps_without_a_list)

    def scope_with_steps() -> None:
        db_session.add(
            AIPlan(
                project_id=project.id,
                requested_by_id=admin.id,
                source=PlanSource.SCOPE,
                steps=["Design"],
            )
        )

    rejected(db_session, scope_with_steps)


def test_a_meeting_date_comes_with_a_transcript_only(
    db_session: Session, owner: tuple[Project, User]
) -> None:
    project, admin = owner

    def transcript_without_a_date() -> None:
        db_session.add(
            AIPlan(project_id=project.id, requested_by_id=admin.id, source=PlanSource.TRANSCRIPT)
        )

    rejected(db_session, transcript_without_a_date)


def test_parts_done_stay_within_parts_in_all(
    db_session: Session, owner: tuple[Project, User]
) -> None:
    project, admin = owner
    plan = make_plan(db_session, project=project, requested_by=admin)

    def more_done_than_there_are() -> None:
        plan.parts_done, plan.parts_total = 3, 2

    rejected(db_session, more_done_than_there_are)


def test_input_text_can_be_deleted(db_session: Session, owner: tuple[Project, User]) -> None:
    project, admin = owner

    plan = make_plan(db_session, project=project, requested_by=admin, input_text=None)

    assert plan.input_text is None
