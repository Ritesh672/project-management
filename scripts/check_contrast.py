"""Check the design tokens' colour pairings against WCAG AA.

    python scripts/check_contrast.py

Reads the hex colours in frontend/src/styles/tokens.css and checks every pairing the design
system uses (docs/DESIGN.md): 4.5:1 for text, 3:1 for controls and chart marks. A new
text-on-colour pairing in the UI gets a line in PAIRS. Exit code 1 lists what fails.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = ROOT / "frontend" / "src" / "styles" / "tokens.css"

TEXT = 4.5  # WCAG AA, normal text
UI = 3.0  # WCAG AA, controls, focus rings and chart marks
MARK = 2.0  # light chart marks that always carry a visible label (DESIGN.md › Colour)

# (foreground, background, minimum ratio, where it's used)
PAIRS: list[tuple[str, str, float, str]] = [
    ("ink", "surface", TEXT, "body text"),
    ("ink", "canvas", TEXT, "page text"),
    ("ink-2", "surface", TEXT, "secondary text"),
    ("ink-2", "sunken", TEXT, "table header"),
    ("ink-2", "canvas", TEXT, "secondary text on a hovered row"),
    ("attention-text", "canvas", TEXT, "overdue date on a hovered row"),
    ("attention-text", "sunken", TEXT, "Overdue tile, hovered"),
    ("ink-2", "brand-soft", TEXT, "pressed tile label"),
    ("attention-text", "brand-soft", TEXT, "pressed Overdue tile"),
    ("ink-2", "attention-soft", TEXT, "error reference"),
    ("ink-3", "surface", TEXT, "hints and timestamps"),
    ("ink-3", "canvas", TEXT, "hints on the page"),
    ("brand", "surface", TEXT, "links"),
    ("brand", "canvas", TEXT, "links on the page"),
    ("on-brand", "brand", TEXT, "primary button, unread count"),
    ("on-brand", "brand-strong", TEXT, "primary button, hover"),
    ("brand-strong", "brand-soft", TEXT, "selected nav item, chosen name in the mention list"),
    ("on-status", "todo", TEXT, "Todo pill"),
    ("todo-text", "todo-soft", TEXT, "Todo badge"),
    ("on-status", "progress", TEXT, "In progress pill"),
    ("progress-text", "progress-soft", TEXT, "In progress badge"),
    ("on-status", "review", TEXT, "Review pill"),
    ("review-text", "review-soft", TEXT, "Review badge"),
    ("on-status", "done", TEXT, "Completed pill"),
    ("done-text", "done-soft", TEXT, "On track badge"),
    ("on-status", "attention", TEXT, "Blocked pill, over capacity"),
    ("attention-text", "attention-soft", TEXT, "Overdue badge, error banner"),
    ("attention-text", "surface", TEXT, "overdue dates and counts"),
    ("on-soon", "soon", TEXT, "Due soon pill"),
    ("on-status", "todo", TEXT, "Open issue pill"),
    ("on-status", "done", TEXT, "Resolved issue pill"),
    ("ink-2", "surface", TEXT, "Closed issue pill"),
    ("line-strong", "surface", UI, "Closed issue pill's edge"),
    ("attention-text", "attention-soft", TEXT, "Critical badge on an unfinished issue"),
    ("soon-text", "soon-soft", TEXT, "At risk badge"),
    ("soon-text", "surface", TEXT, "due-soon dates and counts"),
    ("soon-text", "canvas", TEXT, "due-soon date on a hovered row"),
    ("ink-2", "soon-soft", TEXT, "Due today count label"),
    ("ink", "attention-soft", TEXT, "blocked reason"),
    ("ink", "sunken", TEXT, "board column heading"),
    ("line-strong", "surface", UI, "input borders, chart axes"),
    ("line-strong", "canvas", UI, "input borders on the page"),
    ("ink-3", "sunken", UI, "workload bar fill on its track"),
    ("ink-3", "sunken", UI, "progress fill of a paused or completed project"),
    ("done-chart", "sunken", UI, "progress fill on its track"),
    ("progress-chart", "sunken", UI, "In progress mark on a track"),
    ("attention-chart", "sunken", UI, "over-capacity fill on its track"),
    ("brand", "surface", UI, "focus ring, unread dot"),
    ("brand", "canvas", UI, "unread dot on a hovered row"),
    ("brand", "sunken", UI, "selected tab underline, hovered"),
    ("brand", "brand-soft", UI, "pressed count underline"),
    ("brand", "attention-soft", UI, "pressed Overdue or Blocked count underline"),
    ("brand", "soon-soft", UI, "pressed Due today count underline"),
    ("attention", "surface", UI, "blocked card edge"),
    ("soon-chart", "sunken", MARK, "at-risk pace fill on its track"),
    ("attention-chart", "sunken", MARK, "off-track pace fill on its track"),
    ("done", "surface", UI, "completed line and segment in charts"),
    ("todo", "surface", UI, "total scope line and todo segment in charts"),
    ("progress", "surface", UI, "in-progress segment in charts"),
    ("review", "surface", UI, "review segment in charts"),
    ("done-text", "done-soft", TEXT, "On track badge"),
    ("on-status", "done", TEXT, "count on a completed segment"),
    ("on-status", "progress", TEXT, "count on an in-progress segment"),
    ("on-status", "review", TEXT, "count on a review segment"),
    ("on-status", "todo", TEXT, "count on a todo segment"),
    ("ink-3", "surface", TEXT, "chart axis labels"),
    ("progress-chart", "surface", UI, "In progress chart mark"),
    ("review-chart", "surface", UI, "Review chart mark"),
    ("done-chart", "surface", UI, "Completed chart mark"),
    ("attention-chart", "surface", UI, "attention chart mark"),
    ("todo-chart", "surface", UI, "Todo chart mark"),
    ("soon", "surface", MARK, "amber chart mark (always labelled)"),
]

HEX = re.compile(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;")


def read_tokens(css: str) -> dict[str, str]:
    """Every `--name: #rrggbb;` in the stylesheet, by name."""
    return {name: value.lower() for name, value in HEX.findall(css)}


def luminance(hex_colour: str) -> float:
    """WCAG relative luminance of an sRGB colour."""
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    red, green, blue = linear
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(foreground: str, background: str) -> float:
    """WCAG contrast ratio, from 1 to 21."""
    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def check(tokens: dict[str, str], pairs: list[tuple[str, str, float, str]]) -> list[str]:
    """One line per pairing that fails or names a token that isn't defined."""
    problems = []
    for foreground, background, minimum, use in pairs:
        missing = [name for name in (foreground, background) if name not in tokens]
        if missing:
            problems.append(f"{use}: token {', '.join(missing)} is not defined in tokens.css")
            continue
        ratio = contrast(tokens[foreground], tokens[background])
        if ratio < minimum:
            problems.append(
                f"{use}: --{foreground} on --{background} is {ratio:.2f}:1, needs {minimum}:1"
            )
    return problems


def main() -> int:
    problems = check(read_tokens(TOKENS.read_text(encoding="utf-8")), PAIRS)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print(f"{len(PAIRS)} colour pairings pass WCAG AA.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
