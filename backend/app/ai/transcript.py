"""Meeting transcripts: one tidy format, parts that fit a model call, and finding quotes.

`normalise` turns a pasted transcript or a .txt, .vtt or .srt export (Zoom, Teams, Meet) into one
line per turn, `[hh:mm:ss] Speaker: text` (the time when the export has one), with consecutive
cues from one speaker joined. Cue identifiers, timing lines, WEBVTT headers, NOTE blocks and tags
such as `<v Asha Rao>` go. The result is what is stored, sent (after the names are swapped) and
searched for quotes.

Inside a VTT or SRT cue the speaker comes from a `<v Name>` tag or a "Name: " prefix only, so a
line of talk that ends in a clock time ("meet again at 10:30") is never taken for a header. Outside
cues a "Name 0:05" header or "[0:05] Name: text" counts only when the name looks like one (each word
starts with a capital letter or is in a script without case); a header also needs talk without its
own speaker after it, a time that doesn't go backwards, and a speaker already seen, a blank line
before it or a time within five minutes of the last turn; its speaker holds until a blank line.
A cue's identifier, a number or any text on the line before a timing line (Teams writes
"<guid>/32-0"), goes with the timing line.

`split_parts` cuts it on line breaks into parts that overlap, so an action item isn't cut in two.
`find_quote` and `phrase_found` check that words the model copied are really there: compared on
words only (lowercase, no punctuation, filler such as "um" dropped), across line breaks, accepting
a stretch of the same number of words whose difflib similarity is 0.9 or more.
"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.ai.limits import PART_CHARS, PART_OVERLAP_CHARS

_TIMING = re.compile(
    r"^\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?\s*-->\s*(\d{1,2}:)?\d{1,2}:\d{2}([.,]\d{1,3})?.*$"
)
_START = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})")
_CUE_NUMBER = re.compile(r"^\s*\d+\s*$")
_VOICE = re.compile(r"<v(?:\.[^ <>]{0,40})?\s+([^<>]{1,100})>", re.IGNORECASE)
_TAG = re.compile(r"</?[^<>]{1,200}>")  # bounded, so a line full of "<" stays linear
_VTT_BLOCK = re.compile(r"^(NOTE|STYLE|REGION)(\s|$)")
# "[00:01:02] Asha Rao: text", "00:01:02 Asha Rao: text", "Asha Rao 00:01:02" (Teams .docx
# pasted), "Asha Rao: text"
_TIMED_SPEAKER = re.compile(r"^\s*\[?((?:\d{1,2}:)?\d{1,2}:\d{2})\]?\s+([^:\[\]]{1,60}?):\s*(.*)$")
_SPEAKER = re.compile(r"^\s*([^:\[\]\d][^:\[\]]{0,59}?):\s+(.+)$")
_SPEAKER_THEN_TIME = re.compile(
    r"^\s*([^\d:\[\]][^:\[\]]{0,59}?)\s+((?:\d{1,2}:)?\d{1,2}:\d{2})\s*$"
)
_LINE_TIME = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\] ")
# a speaker label in the tidied, redacted text the quotes are searched in: stand-ins allowed
_LABEL_PIECE = r"(?:\[\[[PG]\d+\]\]|[^:\[\]])"
_INDEX_SPEAKER = re.compile(rf"^\s*(?!\d)({_LABEL_PIECE}{{1,60}}?):\s+(.+)$")
_NAME_PARTICLES = frozenset({"de", "da", "del", "der", "van", "von", "bin", "al", "la", "le"})
_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
_FILLERS = frozenset({"um", "uh", "erm", "er", "ah", "hmm", "mm", "uhm", "like", "okay", "ok"})
_TWO_WORD_FILLERS = (("you", "know"), ("i", "mean"), ("sort", "of"), ("kind", "of"))
SIMILAR = 0.9
MIN_QUOTE_WORDS = 4


@dataclass(frozen=True)
class Turn:
    time: str | None  # hh:mm:ss
    speaker: str | None
    text: str


def _clock(raw: str) -> str:
    """ "1:02" or "01:02:03" as hh:mm:ss."""
    parts = [int(p) for p in raw.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _looks_like_a_name(text: str) -> bool:
    """1–5 words, each starting with a capital, a bracket or a letter without case (Devanagari):
    "Asha Rao", "Dr. Mayank Bansal", "Ravi (Guest)"; not "We start at" or "works"."""
    words = text.split()
    return 0 < len(words) <= 5 and all(
        not word[0].islower() or word in _NAME_PARTICLES for word in words
    )


def _plain(line: str) -> str:
    return " ".join(_TAG.sub(" ", line.strip()).split())


def _header(text: str) -> re.Match[str] | None:
    """A "Name 0:05" line, when the name looks like one."""
    match = _SPEAKER_THEN_TIME.match(text)
    return match if match and _looks_like_a_name(match.group(1)) else None


def _labelled(text: str) -> re.Match[str] | None:
    """A "Name: text" line, when the name looks like one."""
    match = _SPEAKER.match(text)
    return match if match and _looks_like_a_name(match.group(1)) else None


def turns(raw: str) -> list[Turn]:
    """The transcript's turns, whatever the export format."""
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[Turn] = []
    time: str | None = None
    speaker: str | None = None
    vtt = False  # a WEBVTT header was seen: NOTE, STYLE and REGION blocks are skipped
    in_block = False
    in_cue = False  # after a timing line, until a blank line
    heading: tuple[str, str] | None = None  # "Name 00:01:02" (Teams pasted): until a blank line
    seen: set[str] = set()  # speakers so far
    after_blank = True  # the line before was blank (or this is the first)
    for number, line in enumerate(lines):
        stripped = line.strip()
        following = lines[number + 1].strip() if number + 1 < len(lines) else ""
        if not stripped:
            in_block = in_cue = False
            heading = None
            after_blank = True
            continue
        starts_a_block, after_blank = after_blank, False
        if in_block:
            continue
        if stripped.upper().startswith("WEBVTT"):
            vtt = True
            continue
        if vtt and not in_cue and _VTT_BLOCK.match(stripped):
            in_block = True
            continue
        if _TIMING.match(stripped):
            start = _START.match(stripped)
            time = _clock(start.group(1)) if start else None
            speaker = None
            in_cue = True
            heading = None
            continue
        if not in_cue and (_CUE_NUMBER.match(stripped) or _TIMING.match(following)):
            continue  # a cue's identifier: a number, or any text (Teams: "<guid>/32-0")
        voice = _VOICE.search(stripped)
        if voice:
            speaker = voice.group(1).strip()
        text = _plain(stripped)
        if not text:
            continue
        said_by, said_at = speaker, time
        if in_cue and not voice:
            if named := _labelled(text):  # SRT and Zoom: "Name: text" in the cue
                speaker = said_by = named.group(1).strip()
                text = named.group(2)
        elif not voice:
            timed = _TIMED_SPEAKER.match(text)
            header = _header(text)
            if timed and _looks_like_a_name(timed.group(2)):
                said_at, said_by, text = (
                    _clock(timed.group(1)),
                    timed.group(2).strip(),
                    timed.group(3),
                )
                heading = None
            elif header and _starts_a_turn(header, _plain(following), out, seen, starts_a_block):
                heading = (header.group(1).strip(), _clock(header.group(2)))
                continue
            elif named := _labelled(text):
                said_by, text = named.group(1).strip(), named.group(2)
                heading = None
            elif heading is not None:
                said_by, said_at = heading
        if not text.strip():
            continue
        if said_by:
            seen.add(said_by)
        out.append(Turn(said_at, said_by, text.strip()))
    return _joined(out)


HEADER_GAP_SECONDS = 300


def _seconds(clock: str) -> int:
    hours, minutes, seconds = (int(part) for part in clock.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _starts_a_turn(
    header: re.Match[str], following: str, so_far: list[Turn], seen: set[str], starts_a_block: bool
) -> bool:
    """A "Name 0:05" line is a header only when talk without its own speaker follows, its time
    doesn't go back before the last turn's, and it is believable as one: a speaker already seen,
    a line after a blank one, or within five minutes of the last turn ("Thursday 10:30" in the
    middle of someone's talk is not)."""
    if not following or _TIMING.match(following) or _header(following) or _labelled(following):
        return False
    last = next((turn.time for turn in reversed(so_far) if turn.time), None)
    if last is None:
        return True
    gap = _seconds(_clock(header.group(2))) - _seconds(last)
    if gap < 0:
        return False
    return header.group(1).strip() in seen or starts_a_block or gap <= HEADER_GAP_SECONDS


def _joined(raw_turns: list[Turn]) -> list[Turn]:
    """Consecutive turns by the same speaker become one (keeping the first time)."""
    joined: list[Turn] = []
    for turn in raw_turns:
        last = joined[-1] if joined else None
        if last and turn.speaker and last.speaker == turn.speaker:
            joined[-1] = Turn(last.time, last.speaker, f"{last.text} {turn.text}")
        else:
            joined.append(turn)
    return joined


def normalise(raw: str) -> str:
    """One line per turn: `[hh:mm:ss] Speaker: text`, time and speaker when known."""
    lines = []
    for turn in turns(raw):
        prefix = f"[{turn.time}] " if turn.time else ""
        who = f"{turn.speaker}: " if turn.speaker else ""
        lines.append(f"{prefix}{who}{turn.text}")
    return "\n".join(lines)


def split_parts(text: str, size: int = PART_CHARS, overlap: int = PART_OVERLAP_CHARS) -> list[str]:
    """Parts of at most `size` characters on line breaks, each after the first starting with up
    to `overlap` characters from the end of the one before (the last whole lines that fit, or the
    end of a long line from a word start). A line too long to fit beside an overlap is first cut
    on spaces."""
    if size <= 2 * overlap:
        raise ValueError("A part must be more than twice the overlap.")
    longest = size - overlap - 1  # a line plus a full overlap still fits in a part
    lines: list[str] = []
    for line in text.split("\n"):
        while len(line) > longest:
            cut = line.rfind(" ", 0, longest)
            if cut <= 0:
                cut = longest  # no space to cut on
            lines.append(line[:cut])
            line = line[cut:].lstrip()
        lines.append(line)
    parts: list[str] = []
    current: list[str] = []
    length = 0
    for line in lines:
        if current and length + len(line) + 1 > size:
            parts.append("\n".join(current))
            current = _tail(current, overlap)
            length = sum(len(kept) + 1 for kept in current)
        current.append(line)
        length += len(line) + 1
    if current and any(line.strip() for line in current):
        parts.append("\n".join(current))
    return parts


def _tail(lines: list[str], overlap: int) -> list[str]:
    """The end of a part to start the next with: the last whole lines within `overlap` characters,
    or, when the last line alone is longer, its last `overlap` characters from a word start."""
    tail: list[str] = []
    used = 0
    for line in reversed(lines):
        if used + len(line) + 1 <= overlap:
            tail.insert(0, line)
            used += len(line) + 1
            continue
        if not tail:
            end = line[-(overlap - 1) :]
            space = end.find(" ")
            if 0 <= space < len(end) - 1:
                end = end[space + 1 :]
            tail = [end]
        break
    return tail


def _words_of(text: str) -> list[str]:
    words = [w for w in _WORD.findall(text.casefold()) if w not in _FILLERS]
    out: list[str] = []
    i = 0
    while i < len(words):
        if i + 1 < len(words) and (words[i], words[i + 1]) in _TWO_WORD_FILLERS:
            i += 2
            continue
        out.append(words[i])
        i += 1
    return out


@dataclass(frozen=True)
class Found:
    line: int  # index of the transcript line the quote starts on
    time: str | None


class TranscriptIndex:
    """The transcript's words with the line each came from, for finding quotes and phrases."""

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.words: list[str] = []
        self.line_of: list[int] = []
        for number, line in enumerate(self.lines):
            body = _LINE_TIME.sub("", line)
            speaker = _INDEX_SPEAKER.match(body)
            if speaker:
                body = speaker.group(2)  # quotes are what was said, not who said it
            for word in _words_of(body):
                self.words.append(word)
                self.line_of.append(number)
        self.joined = " ".join(self.words)

    def find(self, phrase: str, *, min_words: int = 0) -> Found | None:
        """Where `phrase` is in the transcript, by the word comparison, or None."""
        wanted = _words_of(phrase)
        if not wanted or len(wanted) < min_words:
            return None
        n = len(wanted)
        target = " ".join(wanted)
        exact = f" {self.joined} ".find(f" {target} ")
        if exact >= 0:
            return self._at(self.joined[:exact].count(" ") if exact else 0)
        matcher = SequenceMatcher(autojunk=False)
        matcher.set_seq2(target)
        anchors = set(wanted[: min(3, n)])
        best: tuple[float, int] | None = None
        for start in range(0, max(1, len(self.words) - n + 1)):
            nearby = self.words[start : start + 2]
            if not anchors.intersection(nearby):
                continue
            window = " ".join(self.words[start : start + n])
            matcher.set_seq1(window)
            if matcher.real_quick_ratio() < SIMILAR or matcher.quick_ratio() < SIMILAR:
                continue
            ratio = matcher.ratio()
            if ratio >= SIMILAR and (best is None or ratio > best[0]):
                best = (ratio, start)
        return self._at(best[1]) if best else None

    def _at(self, word_index: int) -> Found:
        line = self.line_of[word_index] if self.line_of else 0
        match = _LINE_TIME.match(self.lines[line])
        return Found(line, match.group(1) if match else None)
