"""Who a comment's `@Name` means: full names of project members, matched on the server."""

import pytest

from app.services.mentions import mentioned

ASHA, ASHA_RAO, RAVI, OTHER_RAVI, JOSE, AASHA = 1, 2, 3, 4, 5, 6
MEMBERS = [
    (ASHA, "Asha"),
    (ASHA_RAO, "Asha Rao"),
    (RAVI, "Ravi Kumar"),
    (OTHER_RAVI, "Ravi  kumar"),  # the same name, typed carelessly
    (JOSE, "Jose\u0301 Diaz"),  # decomposed: e and a combining accent
    (AASHA, "\u0906\u0936"),  # a Devanagari name that begins a longer one
]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("@Asha Rao can you look?", {ASHA_RAO}),
        ("can you look, @asha RAO", {ASHA_RAO}),  # case doesn't matter
        ("@Asha   Rao\u00a0look", {ASHA_RAO}),  # nor how it is spaced
        ("(@Asha Rao), @Asha Rao! @Asha Rao's", {ASHA_RAO}),  # punctuation; each once
        ("Done.@Asha Rao", {ASHA_RAO}),
        ("@Asha look", {ASHA}),  # a shorter name stands alone
        ("@Asha Raoul", {ASHA}),  # "Asha Rao" would end mid-word, "Asha" doesn't
        ("@Asha Rao-Smith", {ASHA}),  # likewise: a hyphen joins two names into one
        ("@Asha Rao - look, @Asha Rao-", {ASHA_RAO}),  # but a dash ends one
        ("@Asha and @Asha Rao", {ASHA, ASHA_RAO}),
        ("@Ravi Kumar", {RAVI, OTHER_RAVI}),  # a shared name means everyone who has it
        ("@Jos\u00e9 Diaz", {JOSE}),  # composed or not, the same letters
        ("@\u0906\u0936", {AASHA}),
        ("@\u0906\u0936\u093e", set()),  # a vowel sign makes it another word
    ],
)
def test_a_members_full_name_after_an_at_sign_is_a_mention(body: str, expected: set[int]) -> None:
    assert mentioned(body, MEMBERS) == expected


@pytest.mark.parametrize(
    "body",
    [
        "",
        "@",
        "@ Asha Rao",
        "Asha Rao",
        "@Ravi",  # a first name isn't a full name
        "@Ashaa",
        "@Asha_Rao",
        "@Meera Rao",  # not a member
        "write to someone@asha please",
        "someone.else1@Asha Rao",
    ],
)
def test_anything_else_mentions_nobody(body: str) -> None:
    assert mentioned(body, MEMBERS) == set()


def test_a_project_nobody_can_be_mentioned_in() -> None:
    assert mentioned("@Asha Rao", []) == set()
