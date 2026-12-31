"""Finding `@Name` in a comment: which of a project's members the text calls in.

The rules, so the server alone decides who is told:
- a mention is `@` and a member's full name, ignoring case and extra spaces; a first name alone
  is not one (the app's picker writes the full name);
- the longest name wins: `@Asha Rao` is Asha Rao, not a member called Asha;
- the name must end where the word does, so `@Asha Rao's` counts for Asha Rao, and
  `@Asha Raoul` and `@Asha Rao-Smith` don't;
- an `@` inside a word, as in an email address, is not a mention;
- members who share a name are all meant: the text can't tell them apart, and nobody is missed.
"""

import unicodedata
from collections import defaultdict
from collections.abc import Iterable


def mentioned(body: str, members: Iterable[tuple[int, str]]) -> set[int]:
    """Ids of the members, given as (id, name), that `body` mentions."""
    named: dict[str, set[int]] = defaultdict(set)
    for person_id, name in members:
        named[_plain(name)].add(person_id)
    longest_first = sorted(named, key=len, reverse=True)

    found: set[int] = set()
    before, *after_each_at = _plain(body).split("@")
    for text in after_each_at:
        if not _in_word(before[-1:]):
            name = next((n for n in longest_first if _starts_with_word(text, n)), None)
            if name is not None:
                found |= named[name]
        before = text
    return found


def _starts_with_word(text: str, name: str) -> bool:
    if not text.startswith(name):
        return False
    after = text[len(name) : len(name) + 2]
    # A hyphen with a letter behind it joins two names into one; any other dash ends the name.
    return not _in_word(after[1:] if after.startswith("-") else after[:1])


def _in_word(character: str) -> bool:
    """Whether a character belongs to a word: a letter, a digit, `_`, or a mark on a letter
    (a Devanagari vowel sign, say). False for none at all."""
    return bool(character) and (
        character.isalnum() or character == "_" or unicodedata.category(character).startswith("M")
    )


def _plain(text: str) -> str:
    """Text made comparable: one Unicode form, no case, single spaces."""
    folded = unicodedata.normalize("NFC", text).casefold()
    return " ".join(unicodedata.normalize("NFC", folded).split())
