"""The allocator: who does each task and by when, decided by plain code.

Dates: Monday 11 January 2027 is the first working day in most cases.
"""

from datetime import date

import pytest

from app.ai.allocator import Item, Member, allocate
from app.core.workdays import working_days_after

MON, TUE, WED, THU, FRI = (date(2027, 1, d) for d in (11, 12, 13, 14, 15))
NEXT_MON, NEXT_TUE = date(2027, 1, 18), date(2027, 1, 19)

ASHA = Member(1, "Designer", 40)  # 8 h a day
RAVI = Member(2, "Frontend developer", 40)
MEERA = Member(3, "Frontend developer", 40)
PART_TIME = Member(4, "Frontend developer", 10)  # 2 h a day


def item(index: int, role: str = "Frontend developer", hours: float = 8, **kw) -> Item:  # noqa: ANN003
    return Item(index=index, step=kw.pop("step", 0), job_role=role, estimate_hours=hours, **kw)


def run(items, team, *, steps=1, first=MON, deadline=date(2027, 2, 26), today=None):  # noqa: ANN001, ANN202
    result = allocate(items, steps, team, first, deadline, today=today or first)
    return {a.index: a for a in result.assignments}


def test_a_task_goes_to_the_person_with_its_role() -> None:
    out = run([item(0, "Designer", 8)], [ASHA, RAVI])

    assert (out[0].assignee_id, out[0].due_date) == (ASHA.id, MON)
    assert out[0].reason == "Designer free soonest: done Mon 11 Jan"


def test_work_spreads_over_working_days_and_skips_weekends() -> None:
    out = run([item(0, hours=36)], [RAVI])  # 8+8+8+8+4

    assert out[0].due_date == FRI
    out = run([item(0, hours=41)], [RAVI])  # into the next week

    assert out[0].due_date == NEXT_MON


def test_work_people_already_have_comes_first() -> None:
    busy = Member(2, "Frontend developer", 40, queued_hours=20)

    out = run([item(0, hours=8)], [busy])

    assert out[0].due_date == THU  # 20 h fill Mon, Tue and half of Wed
    assert out[0].reason == "Frontend developer free soonest: done Thu 14 Jan, 20 h already queued"


def test_the_one_who_finishes_soonest_gets_it() -> None:
    busy_ravi = Member(2, "Frontend developer", 40, queued_hours=16)

    out = run([item(0, hours=8)], [busy_ravi, MEERA])

    assert out[0].assignee_id == MEERA.id


def test_ties_go_to_fewer_hours_in_this_plan_then_the_lower_id() -> None:
    out = run([item(0, hours=4), item(1, hours=4), item(2, hours=4)], [MEERA, RAVI])

    assert [out[i].assignee_id for i in range(3)] == [RAVI.id, MEERA.id, RAVI.id]


def test_a_part_time_person_is_picked_only_when_they_finish_sooner() -> None:
    out = run([item(0, hours=2)], [PART_TIME, Member(5, "Frontend developer", 40, queued_hours=40)])

    assert (out[0].assignee_id, out[0].due_date) == (PART_TIME.id, MON)
    assert run([item(0, hours=8)], [PART_TIME])[0].due_date == THU  # 2 h a day


def test_high_priority_then_longest_go_first_within_a_step() -> None:
    out = run(
        [
            item(0, hours=2, priority="low"),
            item(1, hours=4, priority="high"),
            item(2, hours=8, priority="medium"),
            item(3, hours=6, priority="high"),
        ],
        [RAVI],
    )

    queued_before = {i: out[i].reason.partition(", ")[2] for i in out}
    assert queued_before == {
        3: "",  # high and longest: first
        1: "6 h already queued",  # high
        2: "10 h already queued",  # medium
        0: "18 h already queued",  # low: last
    }


def test_a_step_starts_the_working_day_after_the_one_before_ends() -> None:
    out = run(
        [item(0, "Designer", 4, step=0), item(1, "Frontend developer", 4, step=1)],
        [ASHA, RAVI],
        steps=2,
    )

    assert out[0].due_date == MON
    assert out[1].due_date == TUE  # Ravi is free on Monday, but step 2 waits for step 1


def test_an_empty_step_doesnt_hold_the_next_one_back() -> None:
    out = run([item(0, hours=4, step=2)], [RAVI], steps=3)

    assert out[0].due_date == MON


def test_no_one_with_the_role_leaves_it_unassigned() -> None:
    out = run([item(0, "Data analyst")], [RAVI])

    assert (out[0].assignee_id, out[0].due_date) == (None, None)
    assert out[0].reason == "No one in the team is a Data analyst"
    assert out[0].flags == ["no_one_has_role"]


def test_a_pinned_person_keeps_the_task_whatever_the_role() -> None:
    out = run(
        [item(0, "Frontend developer", 8, pinned_to=ASHA.id, pin_reason="Chosen by you")],
        [ASHA, RAVI],
    )

    assert (out[0].assignee_id, out[0].due_date, out[0].reason) == (ASHA.id, MON, "Chosen by you")


def test_pinned_tasks_take_their_place_before_the_others() -> None:
    out = run(
        [
            item(0, hours=8, priority="high"),
            item(
                1,
                hours=8,
                priority="low",
                pinned_to=RAVI.id,
                pin_reason="Said in the meeting (12:04)",
            ),
        ],
        [RAVI],
    )

    assert out[1].due_date == MON
    assert out[0].due_date == TUE


def test_a_fixed_date_stays_and_is_flagged_when_it_cant_be_made() -> None:
    out = run([item(0, hours=24, fixed_due=TUE)], [RAVI])

    assert out[0].due_date == TUE
    assert out[0].flags == ["cant_finish_by_date"]
    assert out[0].finishes_on == WED


def test_a_fixed_date_that_can_be_made_has_no_flag() -> None:
    out = run([item(0, hours=8, fixed_due=FRI)], [RAVI])

    assert (out[0].due_date, out[0].flags) == (FRI, [])


def test_candidates_limit_the_choice_to_some_people() -> None:
    busy_ravi = Member(2, "Frontend developer", 40, queued_hours=30)

    out = run(
        [item(0, "Designer", 4, candidates=(RAVI.id,), pin_reason="One of the people named")],
        [ASHA, busy_ravi],
    )

    assert out[0].assignee_id == RAVI.id  # named, even though Asha is the designer
    assert out[0].reason.startswith("One of the people named")


def test_left_out_tasks_are_not_scheduled() -> None:
    out = run([item(0, hours=8, include=False), item(1, hours=8)], [RAVI])

    assert (out[0].assignee_id, out[0].due_date) == (None, None)
    assert out[1].due_date == MON


def test_the_first_day_moves_off_a_weekend() -> None:
    out = run([item(0, hours=4)], [RAVI], first=date(2027, 1, 9))  # a Saturday

    assert out[0].due_date == MON


def test_overrun_counts_working_days_past_the_deadline() -> None:
    result = allocate([item(0, hours=56)], 1, [RAVI], MON, WED, today=MON)  # 7 working days

    assert result.ends_on == date(2027, 1, 19)
    assert result.overrun_working_days == 4  # Thu, Fri, Mon, Tue


def test_a_plan_inside_the_deadline_has_no_overrun() -> None:
    result = allocate([item(0, hours=8)], 1, [RAVI], MON, FRI, today=MON)

    assert (result.ends_on, result.overrun_working_days) == (MON, 0)


@pytest.mark.parametrize(
    ("start", "end", "days"),
    [(FRI, NEXT_MON, 1), (WED, NEXT_TUE, 4), (MON, MON, 0), (FRI, date(2027, 1, 17), 0)],
)
def test_working_days_after(start: date, end: date, days: int) -> None:
    assert working_days_after(start, end) == days


def test_the_same_input_always_gives_the_same_plan() -> None:
    items = [item(i, "Frontend developer" if i % 2 else "Designer", 3 + i) for i in range(12)]

    assert run(items, [ASHA, RAVI, MEERA]) == run(items, [MEERA, ASHA, RAVI])


def test_open_work_is_done_from_today_before_a_project_that_starts_later() -> None:
    busy = Member(2, "Frontend developer", 40, queued_hours=40)  # a week of work from today
    start = date(2027, 2, 1)

    out = run([item(0, hours=8)], [busy], first=start, today=MON)

    assert out[0].due_date == start  # the open work is done well before the start


def test_a_fixed_date_that_cant_be_met_doesnt_hide_when_the_plan_ends() -> None:
    result = allocate([item(0, hours=80, fixed_due=MON)], 1, [RAVI], MON, FRI, today=MON)

    assert result.ends_on == date(2027, 1, 22)
    assert result.overrun_working_days == 5


def test_when_every_candidate_is_gone_the_role_decides_with_a_flag() -> None:
    out = run([item(0, "Designer", 4, candidates=(99,), pin_reason="Named in the meeting")], [ASHA])

    assert out[0].assignee_id == ASHA.id
    assert out[0].flags == ["named_unavailable"]
    assert out[0].reason.startswith("Designer free soonest")


def test_a_fractional_daily_capacity_adds_up() -> None:
    seven_a_week = Member(6, "Frontend developer", 7)  # 1.4 h a day

    out = run([item(0, hours=7)], [seven_a_week])

    assert out[0].due_date == FRI  # five days of 1.4 h, no rounding drift


def test_dates_read_without_a_leading_zero() -> None:
    out = run([item(0, hours=4)], [RAVI], first=date(2027, 1, 4))

    assert out[0].reason == "Frontend developer free soonest: done Mon 4 Jan"
