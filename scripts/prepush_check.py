"""Refuse a push unless the tester passed the exact commit being pushed.

Called by `.githooks/pre-push` (git passes the refs on stdin) and by the Claude guard with
`--refs <ref>...`. A commit passes when `.factory/test-reports/<sha>.md` ends in `VERDICT: PASS`;
`python scripts/tester.py` writes that file. Pushes to main, master and develop are refused here
too: they change only through a pull request. The commits being pushed are also scanned for keys
and passwords (a Groq key, a private key, a real value after SECRET_KEY=, SMTP_PASSWORD= and the
like), so a secret never reaches GitHub even on a tested commit.

This stops accidents (a forgotten test run, a push from the wrong branch), not a determined
person: `git push --no-verify` skips git hooks by design, so the Claude guard refuses that flag.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

NO_COMMIT = "0" * 40  # git sends this as the local sha when a branch is deleted
PROTECTED_REFS = {"refs/heads/main", "refs/heads/master", "refs/heads/develop"}
# What a leaked secret looks like in an added line. Placeholders (`...`, `${VAR}`, `<...>`, empty)
# and the short fakes in the tests (`gsk_x`) don't match: a real Groq key is about 50 characters.
SECRET_PATTERNS = [
    (re.compile(r"gsk_[A-Za-z0-9]{32,}"), "a Groq API key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (
        re.compile(
            r"\b(SECRET_KEY|SMTP_PASSWORD|LLM_API_KEY|POSTGRES_PASSWORD)\s*=\s*"
            r"(?![.$<])['\"]?[^\s'\"]{8,}"
        ),
        "a password or key",
    ),
]


def git(repo: Path, *args: str) -> str | None:
    # UTF-8 explicitly: diffs hold characters a Windows locale codec (cp1252) can't decode
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, encoding="utf-8", errors="replace"
    )
    return result.stdout.strip() if result.returncode == 0 else None


def repo_root(start: Path) -> Path:
    """The top of the work tree, so the check works from any subfolder."""
    top = git(start, "rev-parse", "--show-toplevel")
    return Path(top) if top else start


def commit_of(repo: Path, ref: str) -> str:
    """The commit a ref, sha or annotated tag points to (tags are peeled)."""
    return git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") or ref


def report_passes(repo: Path, sha: str) -> bool:
    """True if the tester's report for `sha` exists and its last verdict is PASS."""
    report = repo / ".factory" / "test-reports" / f"{sha}.md"
    if not report.is_file():
        return False
    lines = [line.strip() for line in report.read_text(encoding="utf-8").splitlines()]
    verdicts = [line for line in lines if line.startswith("VERDICT:")]
    return bool(verdicts) and verdicts[-1] == "VERDICT: PASS"


def find_secrets(diff_text: str) -> list[str]:
    """`path:line: what` for each added line of a `git log -p` diff that looks like a secret.

    The secret itself is never repeated, so the message is safe to print.
    """
    findings, path, line_no = [], "?", 0
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
            line_no = 0
        elif line.startswith("@@"):
            hunk = re.search(r"\+(\d+)", line)
            line_no = int(hunk.group(1)) - 1 if hunk else 0
        elif line.startswith("+"):
            line_no += 1
            for pattern, what in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(f"{path}:{line_no}: {what}")
                    break
        elif line.startswith(" "):  # context; "-" lines and "\\ No newline" markers don't count
            line_no += 1
    return findings


def unpushed_diff(repo: Path, sha: str) -> str:
    """Every change in the commits up to `sha` that no remote branch has yet.

    Empty if git fails (an unknown sha): the push is still refused, since that sha has no report.
    """
    log = ["log", "-p", "--format=", "--no-color", "--no-ext-diff", sha, "--not", "--remotes"]
    return git(repo, *log) or ""


def pushed_refs(stdin_text: str) -> list[tuple[str, str]]:
    """(local sha, remote ref) per line of git's `<local ref> <sha> <remote ref> <sha>` input.

    A deletion has the all-zero sha: it has no commit to test, but still counts for main.
    """
    refs = []
    for line in stdin_text.splitlines():
        parts = line.split()
        if len(parts) == 4:
            refs.append((parts[1], parts[2]))
    return refs


def shas_from_pre_push(stdin_text: str) -> list[str]:
    """Commits being pushed (kept for readers of the hook's input format)."""
    return [sha for sha, _ in pushed_refs(stdin_text) if sha != NO_COMMIT]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--head", action="store_true", help="check HEAD instead of stdin")
    parser.add_argument("--refs", nargs="+", help="check these refs instead of stdin")
    parser.add_argument("--repo", default=".", help="any folder inside the repository")
    parser.add_argument("rest", nargs="*", help="remote name and URL (from git; unused)")
    args = parser.parse_args(argv)
    repo = repo_root(Path(args.repo).resolve())

    if args.head or args.refs:
        targets = [(ref, None) for ref in (args.refs or ["HEAD"])]
    else:
        targets = pushed_refs(sys.stdin.read())

    protected = sorted({remote for _, remote in targets if remote in PROTECTED_REFS})
    if protected:
        print(
            f"Push refused: {', '.join(protected)} changes only through a pull request.",
            file=sys.stderr,
        )
        return 1

    commits = [commit_of(repo, ref) for ref, _ in targets if ref != NO_COMMIT]
    secrets = sorted({found for sha in commits for found in find_secrets(unpushed_diff(repo, sha))})
    if secrets:
        print(
            "Push refused: these added lines look like a secret:\n  "
            + "\n  ".join(secrets)
            + "\nMove it to an environment variable (see .env.example) and rewrite the commit"
            "\nbefore pushing. If it was ever real, rotate it.",
            file=sys.stderr,
        )
        return 1

    not_passed = [sha for sha in commits if not report_passes(repo, sha)]
    if not not_passed:
        return 0
    print(
        "Push refused: the tester hasn't passed "
        + ", ".join(sha[:12] for sha in not_passed)
        + ".\nRun `python scripts/tester.py` on that commit (or ask Claude for the tester agent),"
        "\nthen push again. Reports live in .factory/test-reports/.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
