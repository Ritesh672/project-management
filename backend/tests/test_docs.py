"""The documents a reviewer reads can't drift from the code unnoticed.

Every repository path written in backticks in them exists, and the README's settings table and
`.env.example` each name every setting the app reads.
"""

import re
from pathlib import Path

import pytest

from app.core.config import Settings

REPO = Path(__file__).resolve().parents[2]
DOCUMENTS = ["README.md", "docs/DECISIONS.md", "docs/DEMO.md"]
# commands in the documents run from these folders, so a path may be relative to any of them
BASES = [REPO, REPO / "backend", REPO / "frontend", REPO / "e2e"]
# DECISIONS.md alone also writes code and test paths from where each kind lives, as its top says
SHORT_BASES = {
    "docs/DECISIONS.md": [
        REPO / "backend" / "app",
        REPO / "backend" / "tests",
        REPO / "frontend" / "src",
        REPO / "e2e" / "specs",
    ]
}
# made at run time, never in the repository; and values that look like paths: model ids, a time zone
NOT_FILES = {".env", "backend/.env", "openai/gpt-oss-120b", "qwen/qwen3.8-27b", "Asia/Kolkata"}
MADE_FOLDERS = {".venv", "node_modules"}
# the file types this repository has, so `app.main` or `example.com` don't read as files
EXTENSIONS = {
    "md", "py", "ts", "tsx", "mjs", "js", "json", "yml", "yaml", "conf", "txt", "vtt", "srt",
    "sh", "css", "html", "png", "svg", "toml", "ini", "cfg", "example", "lock",
}  # fmt: skip
CODE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
FENCE = re.compile(r"^```.*?^```", re.M | re.S)


def looks_like_path(text: str) -> bool:
    """A path has a / or a known file extension, no spaces or shell syntax, and isn't a URL."""
    text = text.replace("\\", "/")
    if any(c in text for c in " <*=@") or text.startswith(("/", "http")):
        return False
    extension = re.search(r"\.([A-Za-z0-9]{1,7})$", text)
    return "/" in text or bool(extension and extension.group(1) in EXTENSIONS)


def written_paths(markdown: str) -> list[str]:
    """Backticked paths outside code blocks, with any #anchor or :line dropped."""
    prose = FENCE.sub("", markdown)
    found = [
        m.replace("\\", "/").removeprefix("./") for m in CODE.findall(prose) if looks_like_path(m)
    ]
    return [re.sub(r"(#.*|:\d+)$", "", path) for path in found]


def exists(path: str, document: str = "") -> bool:
    made = path.rstrip("/") in NOT_FILES or path.split("/")[0] in MADE_FOLDERS
    bases = BASES + SHORT_BASES.get(document, [])
    return made or any((base / path).exists() for base in bases)


@pytest.mark.parametrize("document", DOCUMENTS)
def test_every_path_in_the_document_exists(document: str) -> None:
    paths = written_paths((REPO / document).read_text(encoding="utf-8"))

    assert paths, f"{document} names no files at all"
    missing = [p for p in paths if not exists(p, document)]
    assert missing == [], f"paths in {document} that don't exist"


def test_the_rule_tells_paths_from_other_code() -> None:
    sample = (
        "Run `python -m app.cli seed-demo`, open `http://localhost:8025` or `/docs`, set "
        "`SMTP_HOST=mailpit`, mail `meera@example.com` about `app.main`; see `docs/API.md#tasks`, "
        "`backend\\app\\cli.py`, `scripts/verify.py:12` and `docs/NOT_THERE.md`.\n"
        "```\ncat docs/also_not_there.md\n```\n"
    )

    paths = written_paths(sample)

    assert paths == ["docs/API.md", "backend/app/cli.py", "scripts/verify.py", "docs/NOT_THERE.md"]
    assert [p for p in paths if not exists(p)] == ["docs/NOT_THERE.md"]


def settings_the_app_reads() -> set[str]:
    """The Settings fields, what backend/app reads with os.environ, and the compose variables."""
    names = {name.upper() for name in Settings.model_fields}
    read = r"os\.(?:environ(?:\.get)?\(|environ\[|getenv\()\s*[\"']([A-Z][A-Z0-9_]+)"
    for source in (REPO / "backend" / "app").rglob("*.py"):
        names |= set(re.findall(read, source.read_text(encoding="utf-8")))
    for compose in REPO.glob("docker-compose*.yml"):
        names |= set(re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", compose.read_text(encoding="utf-8")))
    return names


def test_the_readme_settings_table_names_every_setting() -> None:
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    table = set(re.findall(r"^\| `([A-Z][A-Z0-9_]+)` \|", readme, re.M))

    assert settings_the_app_reads() - table == set(), "settings missing from the README's table"


def test_env_example_names_every_setting() -> None:
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    named = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", example, re.M))

    assert settings_the_app_reads() - named == set(), "settings missing from .env.example"
