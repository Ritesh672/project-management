"""Transcripts: one tidy format from any export, parts that overlap, and quotes found by words."""

import time
from pathlib import Path

import pytest

from app.ai.redact import Person, Redactor
from app.ai.transcript import TranscriptIndex, normalise, split_parts

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "transcripts"


def test_a_teams_vtt_becomes_one_line_per_turn() -> None:
    text = normalise((FIXTURES / "kickoff.vtt").read_text(encoding="utf-8"))

    lines = text.split("\n")
    assert lines[0] == (
        "[00:00:05] Meera Rao: Thanks for joining. This is the kickoff for the store launch. "
        "We need the onboarding screens done first, they block everything else."
    )
    assert lines[1].startswith("[00:00:17] Ravi Kumar: I'll take the onboarding screens")
    assert "WEBVTT" not in text and "-->" not in text and "<v" not in text and "NOTE" not in text


def test_an_srt_keeps_times_and_reads_speakers_from_the_text() -> None:
    text = normalise((FIXTURES / "same_first_name.srt").read_text(encoding="utf-8"))

    assert text.split("\n") == [
        "[00:01:00] Meera Rao: Ravi, can you fix the portal search before Friday?",
        "[00:01:06] Ravi Kumar: Sure, I'll fix the portal search.",
    ]


def test_a_plain_text_export_is_already_tidy() -> None:
    raw = (FIXTURES / "weekly_sync.txt").read_text(encoding="utf-8")

    assert normalise(raw) == raw.strip()


@pytest.mark.parametrize(
    ("raw", "tidy"),
    [
        ("Asha: hello\nAsha: again\nRavi: hi", "Asha: hello again\nRavi: hi"),
        ("00:01:02 Asha Rao: hello", "[00:01:02] Asha Rao: hello"),
        (
            "Asha Rao   0:05\nhello there\n\nRavi Kumar 1:10\nhi",
            "[00:00:05] Asha Rao: hello there\n[00:01:10] Ravi Kumar: hi",
        ),
        ("no speakers at all\njust notes", "no speakers at all\njust notes"),
        ("\r\n\r\nAsha: windows line ends\r\n", "Asha: windows line ends"),
    ],
    ids=["joined", "zoom-txt", "teams-header", "no-speakers", "crlf"],
)
def test_other_shapes(raw: str, tidy: str) -> None:
    assert normalise(raw) == tidy


def test_a_teams_export_drops_its_cue_ids_and_joins_a_split_sentence() -> None:
    tidy = normalise((FIXTURES / "teams_export.vtt").read_text(encoding="utf-8"))

    assert tidy == (
        "[00:00:04] Meera Rao: Right, the store launch. Who can take the onboarding screens?\n"
        "[00:00:08] Ravi Kumar: I'll take the onboarding screens and have them ready by Thursday.\n"
        "[00:00:14] Asha Rao: Great, I'll start on the push notifications."
    )
    found = TranscriptIndex(tidy).find(
        "the onboarding screens and have them ready by Thursday", min_words=4
    )
    assert found is not None and found.time == "00:00:08"


def test_a_cue_that_ends_in_a_clock_time_keeps_its_words_speaker_and_time() -> None:
    vtt = (
        "WEBVTT\n\n1\n00:00:05.000 --> 00:00:08.000\n"
        "<v Asha Rao>Let us meet again Thursday at 10:30\n\n"
        "2\n00:00:08.000 --> 00:00:10.000\n<v Ravi Kumar>Sure, I will send the invite today.\n"
    )

    assert normalise(vtt) == (
        "[00:00:05] Asha Rao: Let us meet again Thursday at 10:30\n"
        "[00:00:08] Ravi Kumar: Sure, I will send the invite today."
    )


def test_an_srt_line_ending_in_a_time_or_starting_with_one_is_just_talk() -> None:
    srt = (
        "1\n00:00:01,000 --> 00:00:03,000\nWe start at 9:30\n\n"
        "2\n00:00:03,000 --> 00:00:05,000\n10:30 works: let's do it\n"
    )

    assert normalise(srt) == "[00:00:01] We start at 9:30\n[00:00:03] 10:30 works: let's do it"


@pytest.mark.parametrize(
    "raw",
    [
        "Asha: Welcome.\nNOTE: Ravi will write the API docs by Friday.\nRavi: Yes.",
        "REGIONAL HEAD: we need the report\nAsha: on it",
        "Let us meet again Thursday at 10:30\nfine by me",
        "So basically: we ship on Friday",
    ],
    ids=["note-in-text", "regional-head", "ends-in-a-time", "not-a-name"],
)
def test_plain_text_keeps_lines_that_only_look_like_vtt_or_headers(raw: str) -> None:
    assert normalise(raw) == raw


@pytest.mark.parametrize(
    "raw",
    [
        "Meera Rao: shall we meet\nThursday 10:30\nRavi Kumar: fine",
        "Asha Rao: हम कल मिलेंगे\nहम कल मिलेंगे 10:30\nRavi Kumar: ठीक है",
    ],
    ids=["weekday-and-time", "devanagari-ending-in-a-time"],
)
def test_a_short_line_ending_in_a_time_before_a_named_turn_is_talk(raw: str) -> None:
    lines = normalise(raw).split("\n")

    assert lines[-1].startswith("Ravi Kumar: ")
    assert any("10:30" in line for line in lines)


def test_a_teams_heading_holds_for_every_line_until_a_blank_one() -> None:
    raw = "Asha Rao   0:05\nfirst line\nsecond line\n\nRavi Kumar 0:12\nhi"

    assert normalise(raw) == (
        "[00:00:05] Asha Rao: first line second line\n[00:00:12] Ravi Kumar: hi"
    )


def test_a_weekday_and_time_inside_a_headed_turn_is_talk() -> None:
    raw = "Meera Rao 0:05\nshall we meet\nThursday 10:30\nworks for me"

    assert normalise(raw) == "[00:00:05] Meera Rao: shall we meet Thursday 10:30 works for me"


def test_a_new_speaker_after_a_blank_line_starts_a_turn_even_much_later() -> None:
    raw = "Asha Rao 0:05\na long talk\n\nRavi Kumar 25:10\nmy turn"

    assert normalise(raw) == "[00:00:05] Asha Rao: a long talk\n[00:25:10] Ravi Kumar: my turn"


def test_a_heading_whose_time_goes_backwards_is_talk() -> None:
    raw = "Asha Rao 1:05\nfirst\n\nRavi Kumar 0:30\nback in time"

    assert "Ravi Kumar 0:30" in normalise(raw)


def test_parts_must_be_bigger_than_twice_the_overlap() -> None:
    with pytest.raises(ValueError, match="twice the overlap"):
        split_parts("Asha: hi", size=100, overlap=50)


def test_a_line_full_of_angle_brackets_is_tidied_quickly() -> None:
    started = time.monotonic()

    normalise("Asha: " + "<" * 300_000)

    assert time.monotonic() - started < 2


def test_same_speaker_srt_cues_are_joined_into_one_turn() -> None:
    srt = (
        "1\n00:00:01,000 --> 00:00:03,000\nAsha Rao: I will send the deck\n\n"
        "2\n00:00:03,000 --> 00:00:05,000\nAsha Rao: to the client by Friday.\n\n"
        "3\n00:00:05,000 --> 00:00:06,000\nRavi Kumar: Thanks.\n"
    )

    assert normalise(srt) == (
        "[00:00:01] Asha Rao: I will send the deck to the client by Friday.\n"
        "[00:00:05] Ravi Kumar: Thanks."
    )


@pytest.mark.parametrize(
    "fixture", sorted(p.name for p in FIXTURES.iterdir() if p.suffix in {".vtt", ".srt", ".txt"})
)
def test_tidying_twice_changes_nothing(fixture: str) -> None:
    once = normalise((FIXTURES / fixture).read_text(encoding="utf-8"))

    assert normalise(once) == once


def test_parts_overlap_and_stay_within_their_size() -> None:
    text = "\n".join(
        f"[00:{n // 60:02d}:{n % 60:02d}] Asha: line number {n} with some words" for n in range(400)
    )

    parts = split_parts(text, size=2000, overlap=300)

    assert all(len(part) <= 2000 for part in parts)
    assert len(parts) > 5
    for before, after in zip(parts, parts[1:], strict=False):
        assert after.split("\n")[0] in before  # each part starts inside the one before
    assert "\n".join(parts).count("line number 399 ") == 1


def test_long_lines_still_overlap_and_no_part_is_too_big() -> None:
    turns = [f"[00:0{n}:00] Asha: " + " ".join(f"w{n}x{i}" for i in range(700)) for n in range(4)]

    parts = split_parts("\n".join(turns), size=12_000, overlap=1_000)

    assert len(parts) >= 2
    assert all(len(part) <= 12_000 for part in parts)
    for before, after in zip(parts, parts[1:], strict=False):
        start = after.split("\n")[0][:200]
        assert start in before  # the next part starts with the end of this one
        assert len(after.split("\n")[0]) <= 1_000 or after.split("\n")[0] in before


def test_a_short_line_then_a_long_one_stays_within_the_size() -> None:
    text = "a" * 899 + "\n" + " ".join(["word"] * 2299) + " end"

    parts = split_parts(text, size=12_000, overlap=1_000)

    assert all(len(part) <= 12_000 for part in parts)


def test_a_monologue_is_cut_with_words_shared_between_parts() -> None:
    words = [f"w{i}" for i in range(6000)]

    parts = split_parts(" ".join(words), size=12_000, overlap=1_000)

    assert len(parts) >= 3 and all(len(part) <= 12_000 for part in parts)
    for before, after in zip(parts, parts[1:], strict=False):
        shared = after.split("\n")[0].split()
        assert len(shared) > 50 and before.endswith(" ".join(shared))


def test_a_short_transcript_is_one_part() -> None:
    assert split_parts("Asha: hi", size=2000, overlap=300) == ["Asha: hi"]


def test_one_very_long_line_is_cut_on_spaces() -> None:
    parts = split_parts("word " * 1000, size=500, overlap=50)

    assert all(len(part) <= 500 for part in parts)


@pytest.fixture()
def index() -> TranscriptIndex:
    return TranscriptIndex(normalise((FIXTURES / "kickoff.vtt").read_text(encoding="utf-8")))


def test_an_exact_quote_is_found_with_its_time(index: TranscriptIndex) -> None:
    found = index.find("I will set up the push notifications", min_words=4)

    assert found is not None and found.time == "00:00:25"


def test_a_quote_without_the_filler_and_punctuation_is_found(index: TranscriptIndex) -> None:
    found = index.find(
        "I'll take the onboarding screens I can have them ready by Thursday", min_words=4
    )

    assert found is not None and found.time == "00:00:17"


def test_a_quote_across_a_joined_cue_is_found(index: TranscriptIndex) -> None:
    # Meera's two cues were joined into one turn; the quote runs across the join
    found = index.find("start of the store launch we need the onboarding screens", min_words=4)

    assert found is None  # "start of" isn't what was said
    found = index.find("kickoff for the store launch. We need the onboarding screens", min_words=4)
    assert found is not None and found.time == "00:00:05"


def test_a_quote_with_a_small_slip_is_found(index: TranscriptIndex) -> None:
    assert (
        index.find("I will set up push notifications for the order updates", min_words=4)
        is not None
    )


def test_a_made_up_quote_is_not_found(index: TranscriptIndex) -> None:
    assert index.find("Asha will design the store screenshots by Monday", min_words=4) is None


def test_a_quote_shorter_than_four_words_doesnt_count(index: TranscriptIndex) -> None:
    assert index.find("by Thursday", min_words=4) is None
    assert index.find("by Thursday") is not None  # a date phrase has no minimum


def test_speaker_names_arent_part_of_what_was_said(index: TranscriptIndex) -> None:
    assert index.find("Ravi Kumar I'll take the onboarding screens", min_words=4) is None
    assert index.find("I'll take the onboarding screens", min_words=4) is not None


def test_a_stand_in_speaker_label_isnt_part_of_what_was_said() -> None:
    tidy = normalise((FIXTURES / "kickoff.vtt").read_text(encoding="utf-8"))
    [redacted] = Redactor([Person(3, "Ravi Kumar", "ravi@example.com")]).redact(tidy)
    index = TranscriptIndex(redacted)

    assert "[[P1]]: I'll take the onboarding" in redacted
    assert index.find("[[P1]] I'll take the", min_words=4) is None
    assert index.find("I'll take the onboarding screens", min_words=4) is not None


def test_a_long_line_without_spaces_is_cut_at_the_size() -> None:
    parts = split_parts("x" * 1200, size=500, overlap=50)

    assert all(len(part) <= 500 for part in parts)
    assert "".join(part.replace("\n", "") for part in parts).count("x") >= 1200
