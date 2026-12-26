"""The allocator keeps the order a meeting set: a task waits for the tasks listed in its `after`.

Dates: Monday 11 January 2027 is the first working day.
"""

from datetime import date

from app.ai.allocator import Item, Member, allocate

MON, TUE, WED, THU, FRI = (date(2027, 1, d) for d in (11, 12, 13, 14, 15))
NEXT_MON = date(2027, 1, 18)

ASHA = Member(1, "Backend developer", 40)  # 8 h a day
RAVI = Member(2, "Frontend developer", 40)
QA = Member(3, "QA engineer", 40)


def item(index: int, role: str, hours: float = 8, **kw) -> Item:  # noqa: ANN003
    return Item(index=index, step=kw.pop("step", 0), job_role=role, estimate_hours=hours, **kw)


def run(items, team, *, steps=1):  # noqa: ANN001, ANN202
    result = allocate(items, steps, team, MON, date(2027, 2, 26), today=MON)
    return {a.index: a for a in result.assignments}


def test_a_task_starts_the_working_day_after_what_it_waits_for() -> None:
    upload = item(0, "Backend developer", 24)  # Mon to Wed
    test = item(1, "QA engineer", 8, after=(0,))  # QA is free on Monday, but must wait

    out = run([upload, test], [ASHA, QA])

    assert out[0].due_date == WED
    assert out[1].due_date == THU


def test_a_chain_runs_one_after_another_across_people() -> None:
    out = run(
        [
            item(0, "Backend developer", 8),
            item(1, "Frontend developer", 8, after=(0,)),
            item(2, "QA engineer", 8, after=(1,)),
        ],
        [ASHA, RAVI, QA],
    )

    assert [out[i].due_date for i in range(3)] == [MON, TUE, WED]


def test_a_task_waiting_for_two_starts_after_the_later_one() -> None:
    out = run(
        [
            item(0, "Backend developer", 16),  # Mon, Tue
            item(1, "Frontend developer", 8),  # Mon
            item(2, "QA engineer", 8, after=(0, 1)),
        ],
        [ASHA, RAVI, QA],
    )

    assert out[2].due_date == WED


def test_an_unticked_task_holds_nothing_back() -> None:
    out = run(
        [item(0, "Backend developer", 24, include=False), item(1, "QA engineer", 8, after=(0,))],
        [ASHA, QA],
    )

    assert out[1].due_date == MON


def test_a_task_no_one_can_do_holds_nothing_back() -> None:
    out = run([item(0, "Designer", 24), item(1, "QA engineer", 8, after=(0,))], [ASHA, QA])

    assert out[0].assignee_id is None
    assert out[1].due_date == MON


def test_a_later_date_set_for_what_it_waits_for_is_waited_for() -> None:
    upload = item(0, "Backend developer", 8, fixed_due=THU)  # done Monday, due Thursday

    out = run([upload, item(1, "QA engineer", 8, after=(0,))], [ASHA, QA])

    assert out[1].due_date == FRI


def test_a_date_the_order_makes_impossible_is_flagged() -> None:
    out = run(
        [item(0, "Backend developer", 24), item(1, "QA engineer", 8, after=(0,), fixed_due=TUE)],
        [ASHA, QA],
    )

    assert out[1].due_date == TUE
    assert out[1].flags == ["cant_finish_by_date"]
    assert out[1].finishes_on == THU


def test_a_task_that_can_start_sooner_isnt_pushed_behind_one_that_waits() -> None:
    # Ravi has an urgent task that waits for Asha's two days, and an ordinary one that doesn't:
    # the ordinary one fills Monday instead of queueing behind the urgent one.
    out = run(
        [
            item(0, "Backend developer", 16),  # Mon, Tue
            item(1, "Frontend developer", 8, priority="high", after=(0,)),
            item(2, "Frontend developer", 8),
        ],
        [ASHA, RAVI],
    )

    assert out[2].due_date == MON
    assert out[1].due_date == WED


def test_a_loop_cant_stop_the_plan() -> None:
    out = run(
        [item(0, "Backend developer", 8, after=(1,)), item(1, "QA engineer", 8, after=(0,))],
        [ASHA, QA],
    )

    # nothing is ready, so the first goes ignoring its link; the second then waits for it
    assert (out[0].due_date, out[1].due_date) == (MON, TUE)


def test_waiting_for_a_task_in_a_later_step_is_ignored() -> None:
    out = run(
        [item(0, "Backend developer", 8, after=(1,)), item(1, "QA engineer", 8, step=1)],
        [ASHA, QA],
        steps=2,
    )

    assert (out[0].due_date, out[1].due_date) == (MON, TUE)


def test_a_task_in_a_later_step_still_waits_for_a_late_one_in_an_earlier_step() -> None:
    # Step 1 starts after step 0's last finish; a date the admin set later than that still holds.
    out = run(
        [
            item(0, "Backend developer", 8, fixed_due=NEXT_MON),
            item(1, "QA engineer", 8, step=1, after=(0,)),
        ],
        [ASHA, QA],
        steps=2,
    )

    assert out[1].due_date == date(2027, 1, 19)
