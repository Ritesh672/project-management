"""Names and emails of people in the app become stand-ins before text goes to the model, and
come back in the answer."""

from app.ai.redact import Person, Redactor

PEOPLE = [
    Person(1, "Asha Rao", "asha.rao@example.com"),
    Person(2, "Ravi Kumar", "ravi.k@example.com"),
    Person(3, "Ravi Shah", "ravi.s@example.com"),
    Person(4, "Will Turner", "will@example.com"),
    Person(5, "Dev", "dev@example.com"),  # a one-word name
    Person(6, "Mary Ann Lee", "mal@example.com"),
]


def redactor() -> Redactor:
    return Redactor(PEOPLE)


def test_full_names_ignore_case_and_first_names_need_their_capital() -> None:
    r = redactor()

    [text] = r.redact("asha rao leads design. Will reviews it; we will ship on Friday.")

    assert text == "[[P1]] leads design. [[P2]] reviews it; we will ship on Friday."


def test_the_same_person_gets_the_same_stand_in_everywhere() -> None:
    r = redactor()

    first, second = r.redact("Asha Rao owns it.", "Ask Asha (asha.rao@example.com).")

    assert first == "[[P1]] owns it."
    assert second == "Ask [[P1]] ([[P1]])."


def test_a_shared_first_name_becomes_a_group_and_full_names_still_tell_them_apart() -> None:
    r = redactor()

    [text] = r.redact("Ravi Shah and Ravi will pair; ravi kumar reviews.")

    assert text == "[[P1]] and [[G1]] will pair; [[P2]] reviews."
    assert r.stand_ins() == {"P1": 3, "G1": [2, 3], "P2": 2}


def test_a_one_word_name_is_treated_like_a_first_name() -> None:
    r = redactor()

    [text] = r.redact("Dev sets up the dev server.")

    assert text == "[[P1]] sets up the dev server."


def test_the_longest_name_wins() -> None:
    r = redactor()

    [text] = r.redact("Mary Ann Lee and Mary meet.")

    assert text == "[[P1]] and [[P1]] meet."


def test_possessives_and_punctuation_around_names() -> None:
    r = redactor()

    [text] = r.redact("Asha's draft, (Will) and ASHA RAO.")

    assert text == "[[P1]]'s draft, ([[P2]]) and [[P1]]."


def test_names_inside_other_words_are_left_alone() -> None:
    r = redactor()

    [text] = r.redact("Williams and Devon from the client; Ashanti too.")

    assert text == "Williams and Devon from the client; Ashanti too."


def test_text_that_already_looks_like_a_stand_in_is_broken_up() -> None:
    r = redactor()

    [text] = r.redact("Ticket [[P1]] is about Asha.")

    assert text == "Ticket [ [P1]] is about [[P1]]."
    assert r.restore(text) == "Ticket [ [P1]] is about Asha Rao."


def test_stand_ins_come_back_as_names() -> None:
    r = redactor()
    r.redact("Asha Rao and Ravi and Will.")

    assert r.restore("[[P1]] reviews [[G1]]'s work, then [[P2]].") == (
        "Asha Rao reviews Ravi's work, then Will Turner."
    )


def test_a_stand_in_the_model_made_up_comes_back_as_someone() -> None:
    r = redactor()
    r.redact("Asha Rao builds it.")

    assert r.restore("[[P1]] and [[P7]] build it.") == "Asha Rao and someone build it."


def test_nobody_in_the_app_means_nothing_changes() -> None:
    r = Redactor([])

    assert r.redact("Asha builds it.") == ["Asha builds it."]
    assert r.stand_ins() == {}


def test_regex_characters_in_names_and_emails_are_literal() -> None:
    r = Redactor([Person(9, "Zoë O'Neil (QA)", "z+qa@example.com")])

    [text] = r.redact("Zoë O'Neil (QA) is z+qa@example.com, not zxqa@example.com.")

    assert text == "[[P1]] is [[P1]], not zxqa@example.com."


def test_any_run_of_brackets_is_broken_up() -> None:
    r = redactor()

    [text] = r.redact("[[[P1]] and [[[[G1]]]] and Asha")

    assert text == "[ [ [P1]] and [ [ [ [G1]]]] and [[P1]]"  # only the last is a stand-in


def test_names_next_to_at_signs_hyphens_and_honorifics_are_caught() -> None:
    r = redactor()

    [text] = r.redact("@Asha Rao to review; an Asha Rao-led review; thanks Asha-ji.")

    assert text == "@[[P1]] to review; an [[P1]]-led review; thanks [[P1]]-ji."


def test_emails_are_replaced_before_names() -> None:
    r = Redactor([Person(1, "Asha Rao", "asha@example.com")])

    [text] = r.redact("Write to asha@example.com. Not asha@example.com.au though.")

    assert text == "Write to [[P1]]. Not asha@example.com.au though."


def test_a_name_inside_a_longer_devanagari_word_is_left_alone() -> None:
    r = Redactor([Person(1, "अमित शर्मा", "amit@example.com")])

    [text] = r.redact("अमिता आज आएँगी, अमित कल।")

    assert text == "अमिता आज आएँगी, [[P1]] कल।"


def test_names_match_however_their_accents_are_encoded() -> None:
    import unicodedata

    r = Redactor([Person(1, "José Silva", "jose@example.com")])

    [text] = r.redact(unicodedata.normalize("NFD", "José joins later."))

    assert text == "[[P1]] joins later."


def test_two_people_with_the_same_full_name_share_a_group() -> None:
    r = Redactor(
        [
            Person(7, "Asha Rao", "old.asha@example.com"),  # deactivated, replaced by:
            Person(9, "Asha Rao", "asha@example.com"),
        ]
    )

    [text] = r.redact("Asha Rao reviews.")

    assert text == "[[G1]] reviews."
    assert r.stand_ins() == {"G1": [7, 9]}
    assert r.restore(text) == "Asha Rao reviews."


def test_titles_are_not_first_names() -> None:
    r = Redactor(
        [Person(1, "Dr. Mayank Bansal", "mb@example.com"), Person(2, "Asha Rao", "a@example.com")]
    )

    [text] = r.redact("Dr. Rao met Mayank; Dr. Mayank Bansal and Mayank Bansal agreed.")

    assert text == "Dr. Rao met [[P1]]; [[P1]] and [[P1]] agreed."


def test_known_limits_surnames_nicknames_and_capitals() -> None:
    r = redactor()

    [text] = r.redact("Rao and ASHA: will Will this ship?")

    assert text == "Rao and ASHA: will [[P1]] this ship?"


def test_a_group_with_a_titled_person_reads_back_without_the_title() -> None:
    r = Redactor(
        [
            Person(1, "Dr. Mayank Bansal", "mb@example.com"),
            Person(2, "Mayank Shah", "ms@example.com"),
            Person(3, "Dr. Priya Nair", "pn1@example.com"),
            Person(4, "Priya Nair", "pn2@example.com"),
        ]
    )

    [text] = r.redact("Mayank and Priya Nair review.")

    assert text == "[[G1]] and [[G2]] review."
    assert r.restore(text) == "Mayank and Priya Nair review."
