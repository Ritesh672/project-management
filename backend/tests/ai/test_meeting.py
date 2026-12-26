"""Plans from a meeting: the model's claims checked against the transcript and the app.

The model is a script that answers from the request it gets (the redacted transcript part), so
stand-ins are whatever the redactor made; `tokens` works them out the same way.
"""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.ai.checks import AnswerProblemsError
from app.ai.client import ModelReply
from app.ai.context import ExistingTask, PlanContext, TeamMember
from app.ai.limits import MAX_REQUEST_TOKENS, PART_ANSWER_TOKENS, PART_CHARS
from app.ai.meeting import check_meeting, draft_from_transcript, parse_part, part_size
from app.ai.plan_errors import PlanFailedError
from app.ai.prompts import transcript_part_request
from app.ai.redact import Person, Redactor
from app.ai.transcript import normalise, split_parts
from app.core.errors import AIQuotaError
from app.models.enums import PlanError

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "transcripts"
MEERA, ASHA, RAVI_K, RAVI_S = 1, 2, 3, 4
PEOPLE = [
    Person(MEERA, "Meera Rao", "meera@example.com"),  # an admin
    Person(ASHA, "Asha Rao", "asha@example.com"),
    Person(RAVI_K, "Ravi Kumar", "ravi@example.com"),
    Person(RAVI_S, "Ravi Shah", "ravi.s@example.com"),
]
TEAM = [
    TeamMember(ASHA, "Backend developer", 40),
    TeamMember(RAVI_K, "Frontend developer", 40),
    TeamMember(RAVI_S, "Frontend developer", 40),
]
FRIDAY = date(2027, 1, 8)  # the meeting


def context(**overrides: Any) -> PlanContext:
    values = {
        "project_name": "Mobile app beta",
        "project_description": None,
        "start_date": date(2027, 1, 4),
        "deadline": date(2027, 3, 31),
        "today": date(2027, 1, 11),
        "team": TEAM,
        "people": PEOPLE,
        "assignable": TEAM,
        "existing_tasks": [ExistingTask(70, "Plan the store listing")],
    }
    return PlanContext(**(values | overrides))


def tokens(transcript: str) -> dict[str, str]:
    """Name (as written) to stand-in, as the planner's redactor will make them."""
    redactor = Redactor(PEOPLE)
    redactor.redact(transcript)
    by_id = {
        pid: f"[[{token}]]" for token, pid in redactor.stand_ins().items() if isinstance(pid, int)
    }
    groups = {
        f"[[{token}]]": ids for token, ids in redactor.stand_ins().items() if isinstance(ids, list)
    }
    return {person.name: by_id[person.id] for person in PEOPLE if person.id in by_id} | {
        "group": next(iter(groups), "")
    }


def task(title: str, quote: str, **kw: Any) -> dict[str, Any]:
    return {
        "title": title,
        "description": "",
        "job_role": "Frontend developer",
        "estimate_hours": 4,
        "priority": "medium",
        "owner": None,
        "due_said": None,
        "due_date": None,
        "quote": quote,
    } | kw


class Script:
    """Answers each part with the tasks whose quote it holds (or a fixed answer per call)."""

    def __init__(
        self, tasks: list[dict[str, Any]] | None = None, answers: list[Any] | None = None
    ) -> None:
        self.tasks = tasks or []
        self.answers = answers
        self.requests: list[dict[str, Any]] = []
        self.models_used = ["m"]

    def complete_json(self, **request: Any) -> ModelReply:
        self.requests.append(request)
        if self.answers is not None:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return ModelReply(answer, "m", 1.0, 100, 50)
        if "part 1 of 1:" in request["user"]:
            return ModelReply({"tasks": self.tasks}, "m", 1.0, 100, 50)  # made-up quotes too
        part = request["user"].split(":\n", 1)[-1].casefold()
        held = [t for t in self.tasks if t["quote"].split(",")[0].casefold()[:20] in part]
        return ModelReply({"tasks": held}, "m", 1.0, 100, 50)


def draft(
    transcript: str, script: Script, ctx: PlanContext | None = None, progress=None
) -> dict[str, Any]:  # noqa: ANN001
    return draft_from_transcript(
        ctx or context(),
        transcript,
        FRIDAY,
        script,
        lambda: True,
        progress or (lambda _d, _t: None),  # type: ignore[arg-type]
    )


@pytest.fixture()
def kickoff() -> str:
    return normalise((FIXTURES / "kickoff.vtt").read_text(encoding="utf-8"))


def by_title(result: dict[str, Any], start: str) -> dict[str, Any]:
    return next(t for t in result["tasks"] if t["title"].startswith(start))


def test_the_model_sees_stand_ins_and_the_meeting_calendar(kickoff: str) -> None:
    script = Script()

    draft(kickoff, script)

    sent = script.requests[0]["user"]
    assert "Meera" not in sent and "Ravi" not in sent and "Asha" not in sent
    assert "Meeting date: Friday 2027-01-08." in sent and "Thu 2027-01-14" in sent
    assert "RK owns the store screenshots" in sent  # a nickname isn't a known name


def test_a_kickoff_becomes_checked_tasks(kickoff: str) -> None:
    t = tokens(kickoff)
    script = Script(
        [
            task(
                "Build the onboarding screens",
                "I'll take the onboarding screens, I can have them ready by Thursday",
                owner=t["Ravi Kumar"],
                due_said="by Thursday",
                due_date="2027-01-14",
                priority="high",
                estimate_hours=10,
            ),
            task(
                f"Set up push notifications ({t['Asha Rao']})",
                "I will set up the push notifications for order updates this week",
                owner=t["Asha Rao"],
                job_role="Backend developer",
            ),
            task(
                "Write the store listing copy", "Someone also needs to write the store listing copy"
            ),
            task(
                "Make the store screenshots",
                "RK owns the store screenshots, he did them last time",
                owner="RK",
                job_role="Designer",
            ),
            task(
                "Design the logo",
                "Asha will design the logo by Monday next week",
                owner=t["Asha Rao"],
            ),
        ]
    )

    result = draft(kickoff, script)

    assert [s["name"] for s in result["steps"]] == ["From the meeting on 8 Jan 2027"]
    onboarding = by_title(result, "Build the onboarding")
    assert (onboarding["assignee_id"], onboarding["assignee_source"]) == (RAVI_K, "meeting")
    assert onboarding["reason"] == "Said in the meeting (00:00:17)"
    assert (onboarding["due_date"], onboarding["due_source"]) == ("2027-01-14", "meeting")
    assert onboarding["quote_time"] == "00:00:17"
    push = by_title(result, "Set up push notifications")
    assert push["title"] == "Set up push notifications (Asha Rao)"  # names come back
    assert push["assignee_id"] == ASHA
    copy = by_title(result, "Write the store listing copy")
    assert copy["assignee_source"] == "allocator" and copy["assignee_id"] in {RAVI_K, RAVI_S}
    screenshots = by_title(result, "Make the store screenshots")
    assert {f["code"] for f in screenshots["flags"]} == {"owner_not_matched", "no_one_has_role"}
    assert (
        'Named "RK" in the meeting'
        in screenshots["flags"][0]["message"] + screenshots["flags"][1]["message"]
    )
    logo = by_title(result, "Design the logo")
    assert logo["include"] is False and logo["quote_time"] is None
    assert [f["code"] for f in logo["flags"]] == ["quote_not_found"]
    assert result["tasks"][-1]["title"] == "Design the logo"  # unfound quotes go last


def test_a_meeting_of_updates_only_is_an_empty_plan() -> None:
    weekly = normalise((FIXTURES / "weekly_sync.txt").read_text(encoding="utf-8"))

    result = draft(weekly, Script())

    assert result["tasks"] == []
    assert result["notes"] == ["No agreed tasks were found in this meeting."]


def test_a_shared_first_name_lets_the_allocator_choose_among_them_to_confirm() -> None:
    portal = normalise((FIXTURES / "same_first_name.srt").read_text(encoding="utf-8"))
    t = tokens(portal)
    busy_kumar = TeamMember(RAVI_K, "Frontend developer", 40, queued_hours=40)
    team = [TEAM[0], busy_kumar, TEAM[2]]
    script = Script(
        [
            task(
                "Fix the portal search",
                "can you fix the portal search before Friday",
                owner=t["group"],
            )
        ]
    )

    result = draft(portal, script, context(team=team, assignable=team))

    fix = result["tasks"][0]
    assert fix["candidates"] == [RAVI_K, RAVI_S]
    assert fix["assignee_id"] == RAVI_S  # free sooner
    assert fix["assignee_source"] == "allocator"
    assert any(f["message"] == "One of 2 people called Ravi: confirm" for f in fix["flags"])


def test_a_named_admin_cant_hold_the_task(kickoff: str) -> None:
    t = tokens(kickoff)
    script = Script(
        [
            task(
                "Run the kickoff notes",
                "Thanks for joining. This is the kickoff",
                owner=t["Meera Rao"],
            )
        ]
    )

    fix = draft(kickoff, script)["tasks"][0]

    assert fix["assignee_source"] == "allocator"
    assert [f["code"] for f in fix["flags"]] == ["owner_unassignable"]


def test_a_stand_in_the_model_made_up_is_not_matched_and_not_shown(kickoff: str) -> None:
    script = Script([task("Onboarding", "I'll take the onboarding screens", owner="[[P99]]")])

    onboarding = draft(kickoff, script)["tasks"][0]

    assert onboarding["assignee_source"] == "allocator"
    assert [f["message"] for f in onboarding["flags"]] == [
        "Someone was named in the meeting: not matched to anyone"
    ]


def test_someone_named_outside_the_picked_team_still_gets_it_with_a_note(kickoff: str) -> None:
    t = tokens(kickoff)
    script = Script(
        [
            task(
                "Push notifications",
                "I will set up the push notifications for order updates",
                owner=t["Asha Rao"],
            )
        ]
    )

    result = draft(kickoff, script, context(team=[TEAM[1]]))

    push = result["tasks"][0]
    assert push["assignee_id"] == ASHA
    assert [f["code"] for f in push["flags"]] == ["outside_team"]


@pytest.mark.parametrize(
    ("due_said", "due_date", "code"),
    [
        ("by Monday", "2027-01-11", "date_unclear"),  # "by Monday" isn't in the transcript
        ("by Thursday", "2027-09-30", "date_unclear"),  # more than six months out
        ("by Thursday", "2027-01-07", "date_unclear"),  # before the meeting
        ("by Thursday", "not a date", "date_unclear"),
        ("by Thursday", "2027-04-15", "after_deadline"),
    ],
)
def test_dates_need_the_words_that_set_them_and_a_plausible_day(
    kickoff: str, due_said: str, due_date: str, code: str
) -> None:
    script = Script(
        [
            task(
                "Onboarding",
                "I'll take the onboarding screens",
                due_said=due_said,
                due_date=due_date,
            )
        ]
    )

    onboarding = draft(kickoff, script)["tasks"][0]

    assert code in {f["code"] for f in onboarding["flags"]}
    if code == "date_unclear":
        assert onboarding["due_source"] != "meeting"


def test_a_date_already_past_is_flagged(kickoff: str) -> None:
    script = Script(
        [
            task(
                "Onboarding",
                "I'll take the onboarding screens",
                due_said="by Thursday",
                due_date="2027-01-14",
            )
        ]
    )

    onboarding = draft(
        kickoff, script, context(today=date(2027, 1, 20), start_date=date(2027, 1, 4))
    )["tasks"][0]

    assert "date_past" in {f["code"] for f in onboarding["flags"]}


def test_a_task_like_one_already_on_the_project_is_left_out(kickoff: str) -> None:
    script = Script(
        [task("Plan the store listing", "Someone also needs to write the store listing copy")]
    )

    listed = draft(kickoff, script)["tasks"][0]

    assert listed["include"] is False
    [like] = [f for f in listed["flags"] if f["code"] == "looks_like_existing"]
    assert like["task_id"] == 70


def test_a_long_meeting_is_read_in_parts_and_overlaps_are_merged() -> None:
    lines = [
        f"[00:{n // 60:02d}:{n % 60:02d}] Asha Rao: we talked about item number {n} at length"
        for n in range(400)
    ]
    meeting = "\n".join(lines)
    parts = split_parts(Redactor(PEOPLE).redact(meeting)[0])
    shared = next(
        line for line in parts[1].split("\n")[:5] if line in parts[0]
    )  # a line both parts hold
    said = shared.split(": ", 1)[1]
    seen: list[tuple[int, int]] = []
    script = Script([task("Write up the item", said)])

    result = draft(meeting, script, progress=lambda done, total: seen.append((done, total)))

    assert len(parts) >= 2 and len(script.requests) == len(parts)
    assert seen == [(n, len(parts)) for n in range(len(parts) + 1)]
    assert len(result["tasks"]) == 1
    assert "found twice where parts overlap" in result["notes"][0]
    assert len(result["calls"]) == len(parts)


def long_meeting(lines: int = 400) -> str:
    """A meeting of `lines` turns by Asha, long enough for several parts."""
    return "\n".join(
        f"[00:{n // 60:02d}:{n % 60:02d}] Asha Rao: we talked about item number {n} at length"
        for n in range(lines)
    )


def test_at_most_forty_tasks_kept_in_meeting_order_unfound_quotes_first_to_go() -> None:
    meeting = "\n".join(
        f"[00:00:{n:02d}] Asha Rao: I will finish item {word} today" for n, word in enumerate(WORDS)
    )
    found = [task(f"Finish item {word}", f"I will finish item {word} today") for word in WORDS]
    made_up = [task(f"Invent {word}", f"nobody ever said {word} at all") for word in WORDS[:3]]
    answer = list(reversed(found)) + made_up  # the model's order is not the meeting's
    redactor = Redactor(PEOPLE)

    result = check_meeting(
        [(1, t) for t in parse_part({"tasks": answer})],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert [t.title for t in result.tasks] == [f"Finish item {word}" for word in WORDS[:40]]
    assert result.notes == [
        "The meeting had 48 tasks; the first 40 are kept. Split the meeting for the rest."
    ]


WORDS = [f"{a}{b}" for a in "abcdefg" for b in ("ab", "cd", "ef", "gh", "ij", "kl", "mn")][:45]


def test_two_tasks_agreed_in_one_sentence_both_stay() -> None:
    meeting = (
        "[00:00:05] Asha Rao: Ravi will write unit tests for the login page "
        "and unit tests for the signup page"
    )
    script = Script(
        [
            task("Write unit tests for login page", "write unit tests for the login page"),
            task("Write unit tests for signup page", "unit tests for the signup page"),
        ]
    )

    result = draft(meeting, script)

    assert [t["title"] for t in result["tasks"]] == [
        "Write unit tests for login page",
        "Write unit tests for signup page",
    ]
    assert result["notes"] == []


def test_a_part_that_fails_twice_fails_the_plan_keeping_every_calls_counts() -> None:
    script = Script(answers=[{"tasks": []}, {"nonsense": 1}, {"tasks": [{"title": ""}]}])

    with pytest.raises(PlanFailedError) as failure:
        draft(long_meeting(), script)

    assert failure.value.code == PlanError.INVALID_ANSWER
    assert [call["usable"] for call in failure.value.calls] == [True, False, False]


def test_running_out_of_quota_in_a_later_part_keeps_the_earlier_parts_counts() -> None:
    script = Script(answers=[{"tasks": []}, AIQuotaError("used up")])

    with pytest.raises(PlanFailedError) as failure:
        draft(long_meeting(), script)

    assert failure.value.code == PlanError.AI_QUOTA
    assert len(failure.value.calls) == 1


def test_a_fake_answer_with_a_made_up_quote_is_flagged_and_left_out(kickoff: str) -> None:
    answer = json.loads((FIXTURES / "made_up_quote.json").read_text(encoding="utf-8"))

    result = draft(kickoff, Script(answers=[answer]))

    real, invented = result["tasks"]
    assert real["include"] is True and real["quote_time"] == "00:00:17"
    assert invented["include"] is False
    assert [f["code"] for f in invented["flags"]] == ["quote_not_found"]


@pytest.mark.parametrize(
    ("owner", "pinned", "codes"),
    [
        ("Dr [[RAVI]]", RAVI_K, []),
        ("RAVI", RAVI_K, []),
        ("[[RAVI]] and [[ASHA]]", RAVI_K, ["several_owners"]),
        ("I", None, []),
        ("we", None, ["nobody_took_it"]),  # no one in particular took it on
        ("you", None, ["nobody_took_it"]),  # someone was asked, but code can't tell who
        ("the team", None, ["nobody_took_it"]),
        ("Anyone", None, ["nobody_took_it"]),
    ],
    ids=["title", "no-brackets", "two-people", "i", "we", "you", "the-team", "anyone"],
)
def test_owners_as_the_model_may_write_them(
    kickoff: str, owner: str, pinned: int | None, codes: list[str]
) -> None:
    t = tokens(kickoff)
    written = owner.replace("RAVI", t["Ravi Kumar"][2:-2]).replace("ASHA", t["Asha Rao"][2:-2])
    script = Script([task("Onboarding", "I'll take the onboarding screens", owner=written)])

    onboarding = draft(kickoff, script)["tasks"][0]

    if pinned:
        assert (onboarding["assignee_id"], onboarding["assignee_source"]) == (pinned, "meeting")
    else:
        assert onboarding["assignee_source"] == "allocator"
    assert [f["code"] for f in onboarding["flags"]] == codes
    assert "[[" not in json.dumps(onboarding["flags"])


def test_a_shared_first_name_no_one_can_hold_is_flagged() -> None:
    portal = normalise((FIXTURES / "same_first_name.srt").read_text(encoding="utf-8"))
    t = tokens(portal)
    script = Script(
        [
            task(
                "Fix the portal search",
                "can you fix the portal search before Friday",
                owner=t["group"],
            )
        ]
    )

    fix = draft(portal, script, context(assignable=[TEAM[0]]))["tasks"][0]

    assert fix["candidates"] is None
    messages = [f["message"] for f in fix["flags"]]
    assert "No one called Ravi can hold tasks; the planner chose" in messages


def test_a_shared_first_name_only_one_can_hold_says_so() -> None:
    portal = normalise((FIXTURES / "same_first_name.srt").read_text(encoding="utf-8"))
    t = tokens(portal)
    script = Script(
        [
            task(
                "Fix the portal search",
                "can you fix the portal search before Friday",
                owner=t["group"],
            )
        ]
    )

    fix = draft(portal, script, context(assignable=[TEAM[0], TEAM[2]]))["tasks"][0]

    assert fix["candidates"] == [RAVI_S] and fix["assignee_id"] == RAVI_S
    assert (
        fix["flags"][0]["message"]
        == "One of 2 people called Ravi, 1 of whom can hold tasks: confirm"
    )


@pytest.mark.parametrize(
    ("days", "kept"),
    [(0, True), (183, True), (184, False)],
    ids=["the-meeting-day", "six-months", "a-day-more"],
)
def test_a_date_is_kept_from_the_meeting_day_to_six_months_after(
    kickoff: str, days: int, kept: bool
) -> None:
    due = (FRIDAY + timedelta(days=days)).isoformat()
    script = Script(
        [
            task(
                "Onboarding",
                "I'll take the onboarding screens",
                due_said="by Thursday",
                due_date=due,
            )
        ]
    )

    onboarding = draft(kickoff, script)["tasks"][0]

    assert (onboarding["due_source"] == "meeting") is kept
    assert ("date_unclear" in {f["code"] for f in onboarding["flags"]}) is not kept


def test_an_answer_with_no_tasks_is_fine_but_a_blank_title_isnt() -> None:
    assert parse_part({"tasks": []}) == []
    with pytest.raises(Exception, match="title is blank"):
        parse_part({"tasks": [task("  ", "some quote words here")]})


def test_a_usual_team_gets_full_parts_and_a_huge_one_smaller_parts_that_still_fit() -> None:
    huge = [
        TeamMember(i, f"Role number {i:02d} with a much longer name than most", 40)
        for i in range(40)
    ]
    roomy = context(team=huge, assignable=huge)

    size = part_size(roomy, FRIDAY)
    request = transcript_part_request(roomy, FRIDAY, "x" * size, 999, 999)

    assert part_size(context(), FRIDAY) == PART_CHARS
    assert size < PART_CHARS
    assert request.estimated_tokens(with_retry=True) + PART_ANSWER_TOKENS <= MAX_REQUEST_TOKENS


@pytest.mark.parametrize(
    ("owner", "message"),
    [
        ("[[p9]]", "Someone was named in the meeting: not matched to anyone"),
        ("[[X1]]", "Someone was named in the meeting: not matched to anyone"),
        ("G20 summit team", "Someone was named in the meeting: not matched to anyone"),
        ("P2 and P1", "Someone was named in the meeting: not matched to anyone"),
        ("[ [P2]]", "Someone was named in the meeting: not matched to anyone"),
        ("the client", 'Named "the client" in the meeting: not matched to anyone'),
    ],
    ids=["lower-case-made-up", "other-brackets", "g20", "two-bare", "spaced-brackets", "as-said"],
)
def test_text_that_only_looks_like_a_stand_in_pins_no_one(
    kickoff: str, owner: str, message: str
) -> None:
    script = Script([task("Onboarding", "I'll take the onboarding screens", owner=owner)])

    onboarding = draft(kickoff, script)["tasks"][0]

    assert onboarding["assignee_source"] == "allocator"
    assert [f["message"] for f in onboarding["flags"]] == [message]


def test_a_lower_case_stand_in_still_pins_its_person(kickoff: str) -> None:
    lower = tokens(kickoff)["Ravi Kumar"].lower()
    script = Script([task("Onboarding", "I'll take the onboarding screens", owner=lower)])

    onboarding = draft(kickoff, script)["tasks"][0]

    assert (onboarding["assignee_id"], onboarding["flags"]) == (RAVI_K, [])


def test_a_made_up_stand_in_is_skipped_for_a_real_one_after_it(kickoff: str) -> None:
    real = tokens(kickoff)["Ravi Kumar"]
    script = Script(
        [task("Onboarding", "I'll take the onboarding screens", owner=f"[[P99]] and {real}")]
    )

    onboarding = draft(kickoff, script)["tasks"][0]

    assert (onboarding["assignee_id"], onboarding["flags"]) == (RAVI_K, [])


QA = 5
TEAM_WITH_QA = [*TEAM, TeamMember(QA, "QA engineer", 40)]


def codes(task: dict[str, Any]) -> set[str]:
    return {flag["code"] for flag in task["flags"]}


@pytest.fixture()
def partner_kickoff() -> str:
    return normalise((FIXTURES / "partner_kickoff.vtt").read_text(encoding="utf-8"))


def partner_tasks(t: dict[str, str]) -> list[dict[str, Any]]:
    """The partner portal kickoff as a careful model would read it, in meeting order."""
    backend = {"job_role": "Backend developer"}
    return [
        task(  # 1
            "Build the sign-up and login screens",
            "I'll take the sign-up and login screens",
            owner=t["Ravi Kumar"],
        ),
        task(  # 2
            "Set up the partner tables and sign-up API",
            "I'll set up the partner tables in the database",
            owner=t["Asha Rao"],
            estimate_hours=16,
            **backend,
        ),
        task(  # 3
            "Build the document upload API",
            "I'll do the upload API",
            owner=t["Asha Rao"],
            estimate_hours=16,
            **backend,
        ),
        task(  # 4: no one took it, and it waits for the upload API
            "Check uploaded documents automatically",
            "Someone needs to check the documents automatically",
            after=[3],
            **backend,
        ),
        task(  # 5: no one took it
            "Write the partner FAQ page", "Someone also has to write the help page"
        ),
        task(  # 6
            "Set up error logging on the server",
            "please also set up error logging on the server",
            owner=t["Asha Rao"],
            **backend,
        ),
        task(  # 7: once everything is in
            "Test the whole flow with three partners",
            "we need a full test of the whole flow",
            job_role="QA engineer",
            priority="high",
            after=[1, 2, 3, 4, 5, 6],
        ),
    ]


def test_a_meeting_sets_the_order_and_keeps_work_no_one_took_on(partner_kickoff: str) -> None:
    script = Script(partner_tasks(tokens(partner_kickoff)))

    result = draft(partner_kickoff, script, context(team=TEAM_WITH_QA, assignable=TEAM_WITH_QA))

    test = by_title(result, "Test the whole flow")
    others = [t for t in result["tasks"] if t is not test]
    assert test["assignee_id"] == QA
    assert test["after"] == [0, 1, 2, 3, 4, 6]  # the logging was asked for after the test
    assert test["due_date"] > max(t["due_date"] for t in others)  # last, though QA was free
    check = by_title(result, "Check uploaded documents")
    assert check["after"] == [2]
    assert check["due_date"] > by_title(result, "Build the document upload API")["due_date"]
    assert "nobody_took_it" in codes(check)
    assert "nobody_took_it" in codes(by_title(result, "Write the partner FAQ page"))
    assert "nobody_took_it" not in codes(by_title(result, "Build the document upload API"))
    assert by_title(result, "Build the sign-up")["after"] == []


def test_after_numbers_follow_the_answers_order_not_the_meetings(partner_kickoff: str) -> None:
    in_meeting_order = partner_tasks(tokens(partner_kickoff))
    answer = list(reversed(in_meeting_order))  # the test is now 1, the upload API 5
    answer[0] = answer[0] | {"after": [7, 6, 5, 4, 3, 2]}
    answer[3] = answer[3] | {"after": [5]}  # the check waits for the upload API

    result = draft(
        partner_kickoff, Script(answer), context(team=TEAM_WITH_QA, assignable=TEAM_WITH_QA)
    )

    assert by_title(result, "Test the whole flow")["after"] == [0, 1, 2, 3, 4, 6]
    assert by_title(result, "Check uploaded documents")["after"] == [2]


def test_after_links_to_nowhere_to_itself_or_round_in_a_circle_are_dropped() -> None:
    meeting = "\n".join(
        f"[00:00:0{n}] Asha Rao: I will finish item {word} today"
        for n, word in enumerate(["aa", "bb", "cc"])
    )
    answer = [
        task("Finish item aa", "I will finish item aa today", after=[1, 9, 2]),  # self, nowhere
        task("Finish item bb", "I will finish item bb today", after=[3]),
        task("Finish item cc", "I will finish item cc today", after=[1]),  # closes a circle
    ]
    redactor = Redactor(PEOPLE)

    result = check_meeting(
        [(1, t) for t in parse_part({"tasks": answer})],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert [t.after for t in result.tasks] == [[1], [2], []]
    assert result.notes == ["1 order between tasks went round in a circle and was dropped."]


def test_a_number_pointing_at_a_twin_from_another_part_means_the_task_kept() -> None:
    meeting = "\n".join(
        [
            "[00:00:01] Asha Rao: I will draw the wireframes today",
            "[00:00:02] Asha Rao: I will build the screens after the wireframes",
            "[00:00:03] Asha Rao: I will test the screens on Friday",
        ]
    )
    wireframes = task("Draw the wireframes", "I will draw the wireframes today")
    screens = task("Build the screens", "I will build the screens after the wireframes")
    test = task("Test the screens", "I will test the screens on Friday", after=[1])
    redactor = Redactor(PEOPLE)
    parsed = parse_part({"tasks": [wireframes, screens]}) + parse_part(
        {"tasks": [screens, test]}  # part 2 starts where part 1 ended: the screens again
    )

    result = check_meeting(
        [(1, parsed[0]), (1, parsed[1]), (2, parsed[2]), (2, parsed[3])],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert [t.title for t in result.tasks] == [
        "Draw the wireframes",
        "Build the screens",
        "Test the screens",
    ]
    assert result.tasks[2].after == [1]  # part 2's first task is the twin of the screens kept


def test_a_number_pointing_at_a_task_cut_by_the_cap_is_dropped() -> None:
    words = WORDS[:41]
    meeting = "\n".join(
        f"[00:00:{n:02d}] Asha Rao: I will finish item {word} today" for n, word in enumerate(words)
    )
    found = [task(f"Finish item {word}", f"I will finish item {word} today") for word in words]
    found[0] = found[0] | {"after": [41]}  # the 41st is cut
    redactor = Redactor(PEOPLE)

    result = check_meeting(
        [(1, t) for t in parse_part({"tasks": found})],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert len(result.tasks) == 40 and result.tasks[0].after == []


def test_a_task_someone_was_named_for_isnt_marked_as_no_one_took_it(kickoff: str) -> None:
    script = Script(
        [
            task("Store screenshots", "RK owns the store screenshots", owner="RK"),
            task("Store copy", "Someone also needs to write the store listing copy", owner="we"),
        ]
    )

    result = draft(kickoff, script)

    assert "nobody_took_it" not in codes(by_title(result, "Store screenshots"))
    assert "nobody_took_it" in codes(by_title(result, "Store copy"))  # "we" is no one


def test_a_link_seen_only_on_the_twin_in_the_later_part_is_kept() -> None:
    meeting = "\n".join(
        [
            "[00:00:01] Asha Rao: I will build the upload API this week",
            "[00:00:02] Asha Rao: someone needs to check the documents automatically",
            "[00:00:03] Asha Rao: only once the upload API is done",
        ]
    )
    upload = task("Build the upload API", "I will build the upload API this week")
    check = task("Check the documents", "someone needs to check the documents automatically")
    redactor = Redactor(PEOPLE)
    parsed = parse_part({"tasks": [upload, check]}) + parse_part(
        {"tasks": [upload, check | {"after": [1]}]}  # only part 2 heard "once the upload API"
    )

    result = check_meeting(
        [(1, parsed[0]), (1, parsed[1]), (2, parsed[2]), (2, parsed[3])],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert [t.title for t in result.tasks] == ["Build the upload API", "Check the documents"]
    assert result.tasks[1].after == [0]
    assert "nobody_took_it" in {f.code for f in result.tasks[1].flags}
    assert result.tasks[1].include is True


def test_a_link_both_twins_carry_is_kept_once() -> None:
    meeting = "\n".join(
        [
            "[00:00:01] Asha Rao: I will build the upload API this week",
            "[00:00:02] Asha Rao: then I will check the documents once the API is done",
        ]
    )
    upload = task("Build the upload API", "I will build the upload API this week")
    check = task(
        "Check the documents", "I will check the documents once the API is done", after=[1]
    )
    redactor = Redactor(PEOPLE)
    parsed = parse_part({"tasks": [upload, check]}) + parse_part({"tasks": [upload, check]})

    result = check_meeting(
        [(1, parsed[0]), (1, parsed[1]), (2, parsed[2]), (2, parsed[3])],
        redactor.redact(meeting)[0],
        redactor,
        context(),
        FRIDAY,
    )

    assert [t.after for t in result.tasks] == [[], [0]]


@pytest.mark.parametrize("after", [[1.5], ["2"], None, [True]])
def test_after_must_be_a_list_of_whole_numbers_or_left_out(after: Any) -> None:
    with pytest.raises(AnswerProblemsError):
        parse_part({"tasks": [task("Do it", "I will do it today", after=after)]})


def test_a_task_with_no_after_waits_for_nothing() -> None:
    raw = task("Do it", "I will do it today")  # a model without strict mode may leave it out

    assert "after" not in raw
    assert parse_part({"tasks": [raw]})[0].after == []
