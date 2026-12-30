"""PreToolUse guard: block edits to protected files and obviously dangerous commands.

Claude Code passes the tool call as JSON on stdin. Exit code 2 blocks the call and
the stderr message is fed back to Claude so it can correct course.
Cross-platform on purpose (Windows PowerShell dev machine + Linux CI/VM).
"""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

PROTECTED_PATTERNS = [
    r"(^|/)\.env($|\.)",  # real env files (but .env.example is allowed below)
    r"(^|/)\.factory/test-reports/",  # written only by scripts/tester.py
    r"(^|/)\.claude/settings\.json$",
    r"(^|/)\.claude/hooks/",
    r"(^|/)\.github/workflows/",
]
ALLOWED_EXCEPTIONS = [r"\.env\.example$"]

DANGEROUS_COMMANDS = [
    (r"\brm\s+-rf?\s+(/|~|\*)", "Refusing destructive rm."),
    (r"(curl|wget)[^|]*\|\s*(sh|bash)", "Piping downloads into a shell is not allowed."),
    (r"\bdrop\s+(table|database)\b", "Destructive SQL must go through a reviewed migration."),
]

# git's own options that come before the subcommand (`git -C repo push ...`)
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
PROTECTED_BRANCHES = {"main", "master", "develop"}
FORCE_FLAGS = {"--force", "-f", "--force-with-lease", "--force-if-includes", "--mirror"}
SHELL_SEPARATORS = {";", "&&", "||", "|", "&", "\n"}
REPORTS_DIR = ".factory/test-reports"
REPORT_WRITES = re.compile(  # a redirect, or a writing command, aimed at the reports folder
    r"(>>?\s*['\"]?|\btee\b(\s+-a)?\s+['\"]?)\S*\.factory/test-reports"
    r"|\b(sed\s+-i|cp|mv|rm|touch|python3?|node|Set-Content|Add-Content|Out-File)\b"
    r"[^;&|]*\.factory/test-reports"
)
SEPARATOR_CHARS = set(";&|\n")
REPORTS_CD = re.compile(r"\b(cd|pushd|Set-Location)\s+['\"]?\S*\.factory/test-reports")
# heredoc bodies are data, not commands: drop them before parsing (their apostrophes would
# otherwise break the parse, and a doc that mentions "git push" isn't a push)
HEREDOC = re.compile(
    r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n.*?^[ \t]*\2[ \t]*$", re.S | re.M
)
CONTINUATION = re.compile(r"\\\r?\n")
# long options git accepts abbreviated (any unique prefix): refused in any abbreviation
BANNED_PUSH_OPTIONS = {
    "--no-verify": "pushing with --no-verify skips the tester gate.",
    "--force": "force-push is not allowed.",
    "--force-with-lease": "force-push is not allowed.",
    "--force-if-includes": "force-push is not allowed.",
    "--mirror": "force-push is not allowed (--mirror forces).",
    "--all": "push one factory branch at a time; --all is not allowed.",
    "--delete": "deleting a remote branch is not allowed.",
}

MIGRATIONS_DIR = "backend/alembic/versions/"
PREPUSH_CHECK = Path(__file__).resolve().parents[2] / "scripts" / "prepush_check.py"


def _norm(path: str) -> str:
    return str(PurePosixPath(path.replace("\\", "/")))


def _is_protected(path: str) -> bool:
    p = _norm(path)
    if any(re.search(x, p) for x in ALLOWED_EXCEPTIONS):
        return False
    return any(re.search(x, p) for x in PROTECTED_PATTERNS)


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0  # never break the session because of a malformed event

    tool = event.get("tool_name", "")
    args = event.get("tool_input", {}) or {}

    if tool in {"Edit", "Write", "MultiEdit"}:
        path = args.get("file_path", "")
        if _is_protected(path):
            print(
                f"BLOCKED: '{path}' is protected (secrets / CI / factory config). "
                "Ask the human to change it, or note the needed change in the PR description.",
                file=sys.stderr,
            )
            return 2
        # Existing migrations are immutable once committed: only allow creating new ones.
        if MIGRATIONS_DIR in _norm(path) and tool in {"Edit", "MultiEdit"}:
            print(
                "BLOCKED: do not edit an existing migration; create a new Alembic revision.",
                file=sys.stderr,
            )
            return 2

    if tool == "Bash":
        cmd = args.get("command", "")
        for pattern, message in DANGEROUS_COMMANDS:
            if re.search(pattern, cmd, flags=re.IGNORECASE):
                return _block(message)
        if _writes_reports(cmd):
            return _block(
                "tester reports are written only by `python scripts/tester.py` "
                "(read them with cat/ls from the repo root)."
            )
        try:
            return _check_git(cmd, event.get("cwd") or ".")
        except Exception as exc:  # noqa: BLE001 - a crash must not let a push through
            if re.search(r"\bgit(\.exe)?\b[\s\S]*\bpush\b", CONTINUATION.sub(" ", cmd)):
                return _block(f"the guard couldn't check this push ({type(exc).__name__}).")
            return 0

    return 0


def _block(message: str) -> int:
    print(f"BLOCKED: {message}", file=sys.stderr)
    return 2


def git_calls(cmd: str) -> list[dict]:
    """Every git invocation in a shell command: its subcommand, arguments, -c settings and -C dir.

    Parsed like git does, so `git -C repo push`, `git -c x=y push` and `git.exe push` are all seen
    as pushes. Raises ValueError when the command can't be parsed (unbalanced quotes).
    """
    tokens: list[str] = []
    for command in shell_commands(cmd):
        lexer = shlex.shlex(command, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""  # comments are already gone; `a#b` stays one word
        tokens += [";" if re.match(r"^\d?[<>]", tok) else tok for tok in lexer]  # redirects
        tokens.append(";")
    calls, i = [], 0
    while i < len(tokens):
        word = re.split(r"[\\/]", tokens[i])[-1].lower()  # "C:\\...\\git.exe" or /usr/bin/git
        if word not in {"git", "git.exe"} and not tokens[i].lower().endswith("git.exe"):
            i += 1
            continue
        call = {"sub": None, "args": [], "configs": [], "dir": None}
        i += 1
        while i < len(tokens) and tokens[i].startswith("-") and tokens[i] not in SHELL_SEPARATORS:
            option, _, inline = tokens[i].partition("=")
            if option in GIT_OPTIONS_WITH_VALUE and not inline:
                value = tokens[i + 1] if i + 1 < len(tokens) else ""
                i += 2
            else:
                value = inline
                i += 1
            if option in {"-c", "--config-env"}:
                call["configs"].append(value.lower())
            elif option == "-C":
                call["dir"] = str(Path(value).expanduser())
        if i < len(tokens) and tokens[i] not in SHELL_SEPARATORS:
            call["sub"] = tokens[i]
            i += 1
        while i < len(tokens) and tokens[i] not in SHELL_SEPARATORS:
            call["args"].append(tokens[i])
            i += 1
        calls.append(call)
    return calls


def _check_git(cmd: str, cwd: str) -> int:
    try:
        calls = git_calls(cmd)
    except ValueError:
        unparsed = CONTINUATION.sub(" ", _strip_heredocs(cmd))
        if re.search(r"\bgit(\.exe)?\b[\s\S]*\b(push|reset|config)\b", unparsed):
            return _block("couldn't parse this git command; write it without unbalanced quotes.")
        return 0
    for call in calls:
        repo = str(Path(cwd, call["dir"])) if call["dir"] else cwd
        if any(c.startswith("core.hookspath") for c in call["configs"]):
            return _block("changing core.hooksPath would switch off the tester gate.")
        reading = {"--get", "--get-all", "--list", "-l"} & set(call["args"])
        changes_hooks = any("core.hookspath" in a.lower() for a in call["args"])
        if call["sub"] == "config" and changes_hooks and not reading:
            return _block("core.hooksPath is set by scripts/tester.py; don't change it.")
        if call["sub"] == "reset" and "--hard" in call["args"]:
            return _block("git reset --hard can destroy work; use a new commit instead.")
        if call["sub"] == "push":
            refused = _check_push(call["args"], repo)
            if refused:
                return refused
    return 0


def _check_push(args: list[str], repo: str) -> int:
    """No force, no skipped hooks, nothing to main/master/develop, and a tester PASS for what's pushed."""
    for arg in args:
        name = arg.split("=", 1)[0]
        if name.startswith("--") and len(name) >= 4:
            for option, message in BANNED_PUSH_OPTIONS.items():
                if option.startswith(name):  # --no-verif, --mirr, --del ...
                    return _block(message)
    short_force = any(re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*", a) for a in args)  # -f, -uf, -fu
    if FORCE_FLAGS & set(args) or short_force or any(a.startswith("--force") for a in args):
        return _block("force-push is not allowed.")
    if {"--all", "--delete", "-d"} & set(args):
        return _block("push one factory branch at a time; --all and --delete are not allowed.")
    positional = [a for a in args if not a.startswith("-")]
    refspecs = positional[1:] or ["HEAD"]
    sources = []
    for spec in refspecs:
        if spec.startswith("+"):
            return _block("force-push is not allowed (a '+' refspec forces).")
        source, _, target = spec.partition(":")
        if not source:
            return _block("deleting a remote branch is not allowed.")
        branch = target or (_current_branch(repo) if source in {"HEAD", "@"} else source)
        if not branch:
            return _block(f"couldn't tell which branch '{repo}' is on; give the folder literally.")
        if branch.removeprefix("refs/heads/") in PROTECTED_BRANCHES:
            return _block(
                "never push to main, master or develop directly; push your feature branch "
                "and open a pull request."
            )
        sources.append(source)
    check = subprocess.run(
        [sys.executable, str(PREPUSH_CHECK), "--repo", repo, "--refs", *sources],
        capture_output=True,
        text=True,
    )
    if check.returncode != 0:
        return _block(
            "no passing tester report for what you're pushing. Use the `tester` agent "
            "(it runs `python scripts/tester.py` and checks the changed screens), commit any "
            "fixes, then push.\n" + check.stderr.strip()
        )
    return 0


def shell_commands(cmd: str) -> list[str]:
    """Split a shell command line into its simple commands, as bash reads it.

    Heredoc bodies are dropped; `#` starts a comment only at the start of a word and outside
    quotes, and runs to the end of its line (a backslash inside it continues nothing); a
    backslash before a newline outside quotes joins the lines; newline, `;`, `&` and `|`
    outside quotes end a command. Raises ValueError on an unterminated quote.
    """
    text = _strip_heredocs(cmd)
    commands: list[str] = []
    current: list[str] = []
    quote = ""
    i = 0

    def end_command() -> None:
        if "".join(current).strip():
            commands.append("".join(current).strip())
        current.clear()

    while i < len(text):
        char = text[i]
        if quote == "'":
            current.append(char)
            quote = "" if char == "'" else quote
        elif quote == '"':
            current.append(char)
            if char == "\\" and i + 1 < len(text):
                current.append(text[i + 1])
                i += 1
            elif char == '"':
                quote = ""
        elif char == "\\":
            following = text[i + 1 : i + 3]
            if following.startswith("\n") or following == "\r\n":
                current.append(" ")  # line continuation
                i += 2 if following.startswith("\n") else 3
                continue
            current.append(text[i : i + 2])
            i += 1
        elif char == "'" and current and current[-1] == "$":
            # $'...' (ANSI-C quoting): \' is a literal quote inside it. Decode the string and
            # re-quote it plainly, so the rest of the line is read correctly.
            current.pop()
            end, raw = i + 1, []
            while end < len(text) and text[end] != "'":
                step = 2 if text[end] == "\\" else 1
                raw.append(text[end : end + step])
                end += step
            if end >= len(text):
                raise ValueError("unterminated $'...' string")
            current.append(shlex.quote(_ansi_c("".join(raw))))
            i = end + 1
            continue
        elif char in "'\"":
            quote = char
            current.append(char)
        elif char == "#" and (not current or current[-1][-1:].isspace() or current[-1] in "()"):
            while i < len(text) and text[i] != "\n":
                i += 1
            end_command()
        elif char in ";&|\n":
            end_command()
        else:
            current.append(char)
        i += 1
    if quote:
        raise ValueError("unterminated quote")
    end_command()
    return commands


def _ansi_c(raw: str) -> str:
    """The text of a bash $'...' string (the common escapes; others stand for themselves)."""
    escapes = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"'}
    return re.sub(r"\\(.)", lambda m: escapes.get(m.group(1), m.group(1)), raw, flags=re.S)


def _writes_reports(cmd: str) -> bool:
    """True if any command in the line writes into .factory/test-reports/ other than tester.py.

    A git command (a commit message, say) only counts if it redirects into the folder, and
    `python scripts/tester.py ...` on its own is the one allowed writer.
    """
    if REPORTS_DIR not in _norm(cmd):
        return False
    try:
        commands = shell_commands(cmd)
    except ValueError:
        return bool(REPORT_WRITES.search(_norm(cmd)) or REPORTS_CD.search(_norm(cmd)))
    for command in commands:
        text = _norm(command)
        if REPORTS_DIR not in text:
            continue
        first = re.split(r"[\\/]", command.split()[0])[-1].lower()
        outside_quotes = re.sub(r"'[^']*'|\"(\\.|[^\"\\])*\"", "Q", command)
        redirects_in = re.search(r">>?\s*\S*\.factory/test-reports", _norm(outside_quotes))
        if first in {"git", "git.exe"}:
            if redirects_in:
                return True
        elif (
            re.match(r"^(py|python3?)\s+\S*scripts/tester\.py\b", text)
            and ">" not in outside_quotes
        ):
            continue
        elif REPORT_WRITES.search(text) or REPORTS_CD.search(text):
            return True
    return False


def _strip_heredocs(cmd: str) -> str:
    """Keep each heredoc's first line (`cat > f <<'EOF'`), drop its body and terminator."""
    return HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0] + "\n", cmd)


def _current_branch(repo: str) -> str:
    """The checked-out branch, or "" when the folder can't be read (the push is then refused)."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo, capture_output=True, text=True
        )
    except OSError:
        return ""
    return result.stdout.strip()


if __name__ == "__main__":
    sys.exit(main())
