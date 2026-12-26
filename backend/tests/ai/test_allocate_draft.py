"""Placing a stored draft: what a fresh plan gets, and what a re-plan keeps."""

from datetime import date
from typing import Any

from app.ai.allocator import allocate_draft
from app.ai.context import PlanContext, TeamMember

ASHA = TeamMember(1, "Designer", 40)
RAVI = TeamMember(2, "Frontend developer", 40)
MEERA = TeamMember(3, "Frontend developer", 40, queued_hours=40)  # busy all week
OUTSIDER = TeamMember(4, "Frontend developer", 40)  # active, not in the picked team


def context(team: list[TeamMember] | None = None, **overrides: Any) -> PlanContext:
    picked = [ASHA, RAVI, MEERA] if team is None else team
    values = {
        "project_name": "Site",
        "project_description": None,
        "start_date": date(2027, 1, 4),
        "deadline": date(2027, 1, 15),
        "today": date(2027, 1, 11),
        "team": picked,
        "assignable": [ASHA, RAVI, MEERA, OUTSIDER],
    }
    return PlanContext(**(values | overrides))


def task(
    step: int = 0, role: str = "Frontend developer", hours: float = 8, **kw: Any
) -> dict[str, Any]:
    return {
        "step": step,
        "title": "A task",
        "description": "",
        "job_role": role,
        "estimate_hours": hours,
        "priority": "medium",
        "include": True,
        "flags": [],
        "assignee_id": None,
        "assignee_source": None,
        "due_date": None,
        "due_source": None,
        "reason": None,
    } | kw


def draft(*tasks: dict[str, Any], steps: int = 1) -> dict[str, Any]:
    return {
        "version": 1,
        "steps": [{"name": f"S{n}", "flags": []} for n in range(steps)],
        "tasks": list(tasks),
        "notes": [],
    }


def test_a_fresh_draft_gets_people_dates_and_reasons() -> None:
    placed = allocate_draft(draft(task(0, "Designer", 8), task(1, hours=8), steps=2), context())

    first, second = placed["tasks"]
    assert (
        first["assignee_id"],
        first["due_date"],
        first["assignee_source"],
        first["due_source"],
    ) == (
        ASHA.id,
        "2027-01-11",
        "allocator",
        "allocator",
    )
    assert second["assignee_id"] == RAVI.id  # Meera is busy all week
    assert second["due_date"] == "2027-01-12"  # step 2 waits for step 1
    assert second["reason"] == "Frontend developer free soonest: done Tue 12 Jan"
    assert (placed["first_day"], placed["ends_on"], placed["overrun_working_days"]) == (
        "2027-01-11",
        "2027-01-12",
        0,
    )


def test_someone_outside_the_picked_team_isnt_chosen() -> None:
    placed = allocate_draft(draft(task()), context(team=[MEERA]))

    assert placed["tasks"][0]["assignee_id"] == MEERA.id  # busy, but the only one picked


def test_a_person_the_admin_chose_is_kept_even_outside_the_team() -> None:
    chosen = task(
        assignee_id=OUTSIDER.id,
        assignee_source="admin",
        due_date="2027-01-20",
        due_source="allocator",
    )

    placed = allocate_draft(draft(chosen), context())

    kept = placed["tasks"][0]
    assert (kept["assignee_id"], kept["assignee_source"], kept["reason"]) == (
        OUTSIDER.id,
        "admin",
        "Chosen by you",
    )
    assert kept["due_date"] == "2027-01-11"  # the date wasn't the admin's: decided again


def test_a_date_the_admin_set_is_kept_and_flagged_when_too_soon() -> None:
    rushed = task(hours=24, due_date="2027-01-11", due_source="admin")

    kept = allocate_draft(draft(rushed), context())["tasks"][0]

    assert (kept["due_date"], kept["due_source"]) == ("2027-01-11", "admin")
    assert [f["code"] for f in kept["flags"]] == ["cant_finish_by_date"]
    assert kept["flags"][0]["message"] == "Can't be done by this date: Wed 13 Jan at the earliest"


def test_a_person_named_in_a_meeting_is_kept_with_the_meetings_reason() -> None:
    named = task(
        assignee_id=MEERA.id, assignee_source="meeting", pin_reason="Said in the meeting (12:04)"
    )

    kept = allocate_draft(draft(named), context())["tasks"][0]

    assert (kept["assignee_id"], kept["reason"]) == (MEERA.id, "Said in the meeting (12:04)")
    assert kept["due_date"] == "2027-01-18"  # after the week of work she already has


def test_a_kept_person_who_left_is_replaced_with_a_flag_that_survives_re_plans() -> None:
    gone = task(assignee_id=99, assignee_source="admin")

    once = allocate_draft(draft(gone), context())
    twice = allocate_draft(once, context())

    placed = twice["tasks"][0]
    assert placed["assignee_id"] == RAVI.id
    assert placed["assignee_source"] == "allocator"
    assert [f["code"] for f in placed["flags"]] == ["chosen_unavailable"]


def test_flags_from_the_last_run_are_replaced_not_piled_up() -> None:
    once = allocate_draft(draft(task(role="Data analyst")), context())
    twice = allocate_draft(once, context())

    assert [f["code"] for f in twice["tasks"][0]["flags"]] == ["no_one_has_role"]
    assert twice == allocate_draft(twice, context())


def test_left_out_tasks_book_nothing_but_keep_their_role_flag() -> None:
    placed = allocate_draft(
        draft(task(role="Data analyst", include=False), task(hours=8)), context()
    )

    left_out, kept = placed["tasks"]
    assert (left_out["assignee_id"], left_out["due_date"]) == (None, None)
    assert [f["code"] for f in left_out["flags"]] == ["no_one_has_role"]
    assert kept["due_date"] == "2027-01-11"


def test_a_project_that_starts_later_is_planned_from_its_start() -> None:
    placed = allocate_draft(
        draft(task()), context(start_date=date(2027, 2, 1), deadline=date(2027, 2, 26))
    )

    assert placed["first_day"] == "2027-02-01"
    assert placed["tasks"][0]["due_date"] == "2027-02-01"


def test_running_past_the_deadline_is_counted() -> None:
    placed = allocate_draft(draft(task(hours=80)), context(team=[RAVI]))  # 10 working days

    assert placed["ends_on"] == "2027-01-22"
    assert placed["overrun_working_days"] == 5


def test_unticking_a_task_clears_the_person_and_date_the_allocator_gave_it() -> None:
    placed = allocate_draft(draft(task(), task(hours=4)), context())
    placed["tasks"][0]["include"] = False

    replanned = allocate_draft(placed, context())["tasks"][0]

    assert (replanned["assignee_id"], replanned["assignee_source"]) == (None, None)
    assert (replanned["due_date"], replanned["due_source"]) == (None, None)


def test_unticking_keeps_what_the_admin_set() -> None:
    chosen = task(
        include=False,
        assignee_id=RAVI.id,
        assignee_source="admin",
        due_date="2027-01-14",
        due_source="admin",
    )

    kept = allocate_draft(draft(chosen), context())["tasks"][0]

    assert (kept["assignee_id"], kept["due_date"]) == (RAVI.id, "2027-01-14")


def test_the_admins_choice_reads_as_theirs_even_over_a_meetings_reason() -> None:
    chosen = task(
        assignee_id=RAVI.id, assignee_source="admin", pin_reason="Said in the meeting (12:04)"
    )

    assert allocate_draft(draft(chosen), context())["tasks"][0]["reason"] == "Chosen by you"


def test_open_work_counts_from_today_when_the_project_starts_later() -> None:
    busy = TeamMember(3, "Frontend developer", 40, queued_hours=40)
    later = context(
        team=[busy], assignable=[busy], start_date=date(2027, 2, 1), deadline=date(2027, 2, 26)
    )

    assert allocate_draft(draft(task()), later)["tasks"][0]["due_date"] == "2027-02-01"


def test_the_first_day_stored_is_a_working_day() -> None:
    weekend = context(today=date(2027, 1, 9))  # a Saturday

    assert allocate_draft(draft(task()), weekend)["first_day"] == "2027-01-11"


def test_an_unticked_task_whose_chosen_person_left_says_so() -> None:
    gone = task(include=False, assignee_id=99, assignee_source="admin")

    flagged = allocate_draft(draft(gone), context())["tasks"][0]

    assert flagged["assignee_id"] is None
    assert [f["code"] for f in flagged["flags"]] == ["chosen_unavailable"]


def test_a_task_waits_for_the_tasks_in_its_after() -> None:
    placed = allocate_draft(
        draft(task(role="Designer", hours=16), task(hours=8, after=[0])), context()
    )

    design, build = placed["tasks"]
    assert design["due_date"] == "2027-01-12"
    assert build["due_date"] == "2027-01-13"  # Ravi was free on Monday, but waits for the design
    assert build["after"] == [0]


def test_a_draft_stored_before_after_existed_is_placed_as_before() -> None:
    old = task()

    assert "after" not in old
    assert allocate_draft(draft(old), context())["tasks"][0]["due_date"] == "2027-01-11"


def test_a_date_after_the_deadline_is_flagged_and_the_flag_goes_once_it_moves() -> None:
    late = task(due_date="2027-01-20", due_source="admin")  # the deadline is Fri 15 Jan

    flagged = allocate_draft(draft(late), context())
    moved = dict(flagged, tasks=[dict(flagged["tasks"][0], due_date="2027-01-14")])
    replanned = allocate_draft(moved, context())

    assert [(f["code"], f["message"]) for f in flagged["tasks"][0]["flags"]] == [
        ("after_deadline", "Due after the deadline (Fri 15 Jan)")
    ]
    assert replanned["tasks"][0]["flags"] == []


def test_a_date_the_allocator_puts_after_the_deadline_is_flagged_too() -> None:
    placed = allocate_draft(draft(task(hours=80)), context(team=[RAVI]))  # done Fri 22 Jan

    assert [f["code"] for f in placed["tasks"][0]["flags"]] == ["after_deadline"]


def test_an_unticked_task_past_the_deadline_isnt_flagged() -> None:
    kept = task(include=False, due_date="2027-01-20", due_source="admin")

    assert allocate_draft(draft(kept), context())["tasks"][0]["flags"] == []
