"""Swap the names and emails of people in the app for stand-ins before text goes to the model,
and swap them back in its answer.

For every person (active or not, admins included):
- the email, ignoring case (a first pass, so a name inside an email is never half-replaced);
- the full name, ignoring case, when it has two or more words ("asha rao" is Asha Rao), with and
  without a title ("Dr. Mayank Bansal" and "Mayank Bansal");
- the first name, matching case, when no one else has it ("Will", not "will"). Titles such as
  Dr or Mrs are skipped, and a one-word name is treated as a first name, so "Dev" is a person
  and "dev server" isn't.

A name several people share (a first name, or a whole name) becomes a group stand-in such as
`[[G1]]`. Longer names win ("Mary Ann Lee" before "Mary"). Text and names are compared in
Unicode NFC, and a name followed or preceded by a combining mark (a Devanagari vowel sign, say)
is part of a longer word, so it is left alone. Any `[[` already in the text is broken up first,
so a stand-in can only come from here.

Not caught: surnames on their own, nicknames, first names in capitals ("ASHA"), and an email
followed straight away by a hyphen ("asha@example.com-team", since domains can hold hyphens).
A first name that starts a sentence is caught even when it's an ordinary word there ("Will this
ship?").
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

_STAND_IN = re.compile(r"\[\[([PG])(\d+)\]\]")
HONORIFICS = frozenset({"dr", "mr", "mrs", "ms", "miss", "mx", "prof", "sir", "smt", "shri", "sri"})

Target = int | tuple[int, ...]  # a person's id, or several ids for a shared name


@dataclass(frozen=True)
class Person:
    """Someone whose name must not reach the model."""

    id: int
    name: str
    email: str


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _without_titles(words: list[str]) -> list[str]:
    """The name's words without titles such as Dr or Mrs (all of them, if that's all it has)."""
    return [w for w in words if w.rstrip(".").casefold() not in HONORIFICS] or words


def _target(ids: list[int]) -> Target:
    distinct = sorted(set(ids))
    return distinct[0] if len(distinct) == 1 else tuple(distinct)


def _alternation(literals: list[str], ignore_case: list[bool]) -> str:
    parts = []
    for index, (literal, insensitive) in enumerate(zip(literals, ignore_case, strict=True)):
        words = r"\s+".join(re.escape(word) for word in literal.split())
        parts.append(f"(?P<e{index}>{'(?i:' if insensitive else '(?:'}{words}))")
    return "|".join(parts)


class Redactor:
    """Stand-ins for one plan: the same person gets the same stand-in in every text."""

    def __init__(self, people: list[Person]) -> None:
        self._people = {person.id: person for person in people}
        emails: dict[str, list[int]] = defaultdict(list)
        full_names: dict[str, list[int]] = defaultdict(list)  # casefolded name -> ids
        written: dict[str, str] = {}  # casefolded name -> the name as written
        first_names: dict[str, list[int]] = defaultdict(list)
        for person in people:
            if person.email:
                emails[_nfc(person.email).casefold()].append(person.id)
            words = _nfc(person.name).split()
            given = _without_titles(words)
            for variant in {" ".join(words), " ".join(given)}:
                if len(variant.split()) >= 2:
                    full_names[variant.casefold()].append(person.id)
                    written.setdefault(variant.casefold(), variant)
            if given and len(given[0]) >= 2:
                first_names[given[0]].append(person.id)

        self._email_targets = [_target(ids) for ids in emails.values()]
        self._emails = (
            re.compile(
                r"(?<![\w.+-])(?:"
                + _alternation(list(emails), [True] * len(emails))
                + r")(?![\w-]|\.\w)"
            )
            if emails
            else None
        )

        entries: list[tuple[str, bool, Target]] = [
            (written[key], True, _target(ids)) for key, ids in full_names.items()
        ]
        entries += [(first, False, _target(ids)) for first, ids in first_names.items()]
        entries.sort(key=lambda entry: len(entry[0]), reverse=True)  # longest first
        self._name_targets = [target for _, _, target in entries]
        self._names = (
            re.compile(
                r"(?<!\w)(?:"
                + _alternation([e[0] for e in entries], [e[1] for e in entries])
                + r")(?!\w)"
            )
            if entries
            else None
        )
        self._person_tokens: dict[int, str] = {}
        self._group_tokens: dict[tuple[int, ...], str] = {}
        self._order: list[str] = []  # stand-ins in the order they were first used

    def redact(self, *texts: str) -> list[str]:
        """Each text with every name and email it holds replaced by a stand-in."""
        return [self._redact(text) for text in texts]

    def restore(self, text: str) -> str:
        """The model's text with stand-ins turned back into names ("someone" for one it made up)."""
        people = {token: pid for pid, token in self._person_tokens.items()}
        groups = {token: ids for ids, token in self._group_tokens.items()}

        def name(match: re.Match[str]) -> str:
            token = match.group(0)
            if token in people:
                return self._people[people[token]].name
            if token in groups:
                return self._shared_name(groups[token])
            return "someone"

        return _STAND_IN.sub(name, text)

    def stand_ins(self) -> dict[str, int | list[int]]:
        """Stand-in to person id (or ids, for a group), as stored with the plan: no names."""
        targets: dict[str, int | list[int]] = {t: pid for pid, t in self._person_tokens.items()}
        targets.update({t: list(ids) for ids, t in self._group_tokens.items()})
        return {token[2:-2]: targets[token] for token in self._order}

    def _redact(self, text: str) -> str:
        text = re.sub(r"\[(?=\[)", "[ ", _nfc(text))  # "[[[P1]]" can't become a stand-in
        if self._emails is not None:
            text = self._emails.sub(lambda m: self._token(m, self._email_targets), text)
        if self._names is not None:
            text = self._names.sub(lambda m: self._token(m, self._name_targets), text)
        return text

    def _token(self, match: re.Match[str], targets: list[Target]) -> str:
        text, start, end = match.string, match.start(), match.end()
        joined = (end < len(text) and unicodedata.category(text[end]).startswith("M")) or (
            start > 0 and unicodedata.category(text[start - 1]).startswith("M")
        )
        if joined:
            return match.group(0)  # part of a longer word ("अमित" inside "अमिता")
        target = targets[int(match.lastgroup[1:])]  # type: ignore[index]  # named e<n>
        if isinstance(target, tuple):
            if target not in self._group_tokens:
                self._group_tokens[target] = f"[[G{len(self._group_tokens) + 1}]]"
                self._order.append(self._group_tokens[target])
            return self._group_tokens[target]
        if target not in self._person_tokens:
            self._person_tokens[target] = f"[[P{len(self._person_tokens) + 1}]]"
            self._order.append(self._person_tokens[target])
        return self._person_tokens[target]

    def _shared_name(self, ids: tuple[int, ...]) -> str:
        """What a group stand-in reads as: the words all its people's names start with, titles
        left out ("Dr. Priya Nair" and "Priya Nair" read as "Priya Nair")."""
        names = [_without_titles(self._people[pid].name.split()) for pid in ids]
        common = []
        for words in zip(*names, strict=False):
            if len({word.casefold() for word in words}) != 1:
                break
            common.append(words[0])
        return " ".join(common) or names[0][0]
