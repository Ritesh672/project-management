"""Refuse a push unless the tester passed the exact commit being pushed.

Called by `.githooks/pre-push` (git passes the refs on stdin) and by the Claude guard with
`--refs <ref>...`. A commit passes when `.factory/test-reports/<sha>.md` ends in `VERDICT: PASS`;
`python scripts/tester.py` writes that file. Pushes to main/master are refused here too: they go
through a pull request.

This stops accidents (a forgotten test run, a push from the wrong branch), not a determined
person: `git push --no-verify` skips git hooks by design, so the Claude guard refuses that flag.
"""

import argparse
import subprocess
import sys
from pathlib import Path

NO_COMMIT = "0" * 40  # git sends this as the local sha when a branch is deleted
PROTECTED_REFS = {"refs/heads/main", "refs/heads/master"}


def git(repo: Path, *args: str) -> str | None:
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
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
