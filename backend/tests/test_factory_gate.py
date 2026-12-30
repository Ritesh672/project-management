"""The push gate: no push without a tester PASS for the exact commit.

Exercises scripts/prepush_check.py (used by .githooks/pre-push) and the Claude guard on a
throwaway git repository.
"""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / ".claude" / "hooks" / "guard.py"


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepush = _load(ROOT / "scripts" / "prepush_check.py")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "Tester")
    (tmp_path / "a.txt").write_text("a")
    git("add", "a.txt")
    git("commit", "-qm", "first")
    git("switch", "-q", "-c", "factory/m3")
    git("branch", "factory/main-fixes")
    return tmp_path


def head(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def write_report(repo: Path, sha: str, verdict: str) -> None:
    reports = repo / ".factory" / "test-reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"{sha}.md").write_text(f"# report\n\nVERDICT: {verdict}\n", encoding="utf-8")


def guard(repo: Path, command: str) -> subprocess.CompletedProcess:
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo)}
    return subprocess.run(
        [sys.executable, str(GUARD)], input=json.dumps(event), capture_output=True, text=True
    )


# prepush_check


def test_only_a_pass_verdict_counts(repo: Path) -> None:
    sha = head(repo)
    assert not prepush.report_passes(repo, sha)
    write_report(repo, sha, "FAIL")
    assert not prepush.report_passes(repo, sha)
    write_report(repo, sha, "PASS")
    assert prepush.report_passes(repo, sha)


def test_the_last_verdict_wins(repo: Path) -> None:
    """The tester agent can downgrade the script's PASS after exploratory checks."""
    sha = head(repo)
    write_report(repo, sha, "PASS\n\nVERDICT: FAIL")
    assert not prepush.report_passes(repo, sha)


def test_pre_push_lines_skip_branch_deletions() -> None:
    lines = (
        f"refs/heads/a {'1' * 40} refs/heads/a {'0' * 40}\n"
        f"(delete) {'0' * 40} refs/heads/old {'2' * 40}\n"
    )
    assert prepush.shas_from_pre_push(lines) == ["1" * 40]


def test_hook_refuses_then_allows(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sha = head(repo)
    assert prepush.main(["--head", "--repo", str(repo)]) == 1
    assert "python scripts/tester.py" in capsys.readouterr().err
    write_report(repo, sha, "PASS")
    assert prepush.main(["--head", "--repo", str(repo)]) == 0


def test_a_new_commit_needs_a_new_report(repo: Path) -> None:
    write_report(repo, head(repo), "PASS")
    (repo / "b.txt").write_text("b")
    subprocess.run(["git", "add", "b.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "second"], cwd=repo, check=True)

    assert prepush.main(["--head", "--repo", str(repo)]) == 1


def test_pushing_to_main_is_refused_even_with_a_pass(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = head(repo)
    write_report(repo, sha, "PASS")
    hook_input = f"refs/heads/factory/m3 {sha} refs/heads/main {'0' * 40}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(hook_input))

    assert prepush.main(["--repo", str(repo)]) == 1
    assert "pull request" in capsys.readouterr().err


def test_annotated_tags_are_checked_by_their_commit(repo: Path) -> None:
    subprocess.run(["git", "tag", "-a", "v1", "-m", "release"], cwd=repo, check=True)
    tag_object = subprocess.run(
        ["git", "rev-parse", "v1"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    write_report(repo, head(repo), "PASS")

    assert tag_object != head(repo)
    assert prepush.main(["--repo", str(repo), "--refs", tag_object]) == 0


def test_the_check_works_from_a_subfolder(repo: Path) -> None:
    (repo / "backend").mkdir()
    write_report(repo, head(repo), "PASS")

    assert prepush.main(["--head", "--repo", str(repo / "backend")]) == 0


# the Claude guard


def test_guard_blocks_push_without_a_report_and_allows_it_after(repo: Path) -> None:
    blocked = guard(repo, "git push -u origin factory/m3")
    assert blocked.returncode == 2
    assert "tester" in blocked.stderr

    write_report(repo, head(repo), "PASS")
    assert guard(repo, "git push -u origin factory/m3").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "git -C {repo} push origin factory/m3",
        "git --no-pager push origin factory/m3",
        "git.exe push origin factory/m3",
        "cd {repo} && git push origin factory/m3",
        "echo start\ngit push origin factory/m3",
    ],
    ids=["-C", "--no-pager", "git.exe", "after &&", "second line"],
)
def test_guard_sees_every_way_of_writing_a_push(repo: Path, command: str) -> None:
    # forward slashes: in a shell command a Windows backslash is an escape, not a separator
    shell_command = command.format(repo=repo.as_posix())
    assert guard(repo, shell_command).returncode == 2  # no report yet

    write_report(repo, head(repo), "PASS")
    assert guard(repo, shell_command).returncode == 0


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("git push origin main", "main"),
        ("git -C {repo} push origin HEAD:main", "main"),
        ("git push origin factory/m3:refs/heads/master", "main"),
        ("git push origin develop", "develop"),
        ("git push origin HEAD:refs/heads/develop", "develop"),
        ("git push --no-verify origin factory/m3", "--no-verify"),
        ("git -c core.hooksPath=/dev/null push origin factory/m3", "hooksPath"),
        ("git push --force origin factory/m3", "force"),
        ("git push origin +factory/m3", "force"),
        ("git push --force-with-lease origin factory/m3", "force"),
        ("git push origin :factory/old", "deleting"),
        ("git push \\\norigin main", "main"),
        ("git -C {repo} \\\npush --no-verify origin factory/m3", "--no-verify"),
        ("git push -uf origin factory/m3", "force"),
        ("git --config-env=core.hooksPath=X push origin factory/m3", "hooksPath"),
        ('git -C "$UNSET_DIR" push origin HEAD', "which branch"),
        ("cat > /tmp/n.md <<'EOF'\ndon't\nEOF\ngit \\\npush --force origin factory/m3", "force"),
        ('"C:\\Program Files\\Git\\cmd\\git.exe" push --force origin factory/m3', "force"),
        ("echo a#b; git push --no-verify origin factory/m3", "--no-verify"),
        ("git push --no-verif origin factory/m3", "--no-verify"),
        ("git push --mirr origin", "force"),
        (
            "# Tester's down, push anyway\ngit push --no-verify origin main\n# we'll re-run it",
            "--no-verify",
        ),
        ("# it's tested\ngit push origin main\n# that's all", "main"),
        ("# Don't force\ngit push --force-with-lease origin factory/m3\n# that's it", "force"),
        ("git status  # check\ngit push origin main", "main"),
        (
            "git commit -m $'fix: don\\'t crash' && "
            "git push --no-verify origin factory/m3  # CI's flaky",
            "--no-verify",
        ),
        ("git commit -m $'fix: don\\'t crash'\ngit push origin main\n# that's the hotfix", "main"),
        ("# a comment ending in a backslash \\\ngit push origin main", "main"),
        ("cd .factory/test-reports && echo 'VERDICT: PASS' > x.md", "reports"),
        (
            "python scripts/tester.py --note ok && echo 'VERDICT: PASS' >> "
            ".factory/test-reports/x.md",
            "reports",
        ),
        ("git push --all origin", "--all"),
        ("git config core.hooksPath .", "hooksPath"),
        ("git -C {repo} reset --hard HEAD~1", "reset --hard"),
    ],
)
def test_guard_refuses_unsafe_pushes_even_with_a_pass(
    repo: Path, command: str, reason: str
) -> None:
    write_report(repo, head(repo), "PASS")

    result = guard(repo, command.format(repo=repo))

    assert result.returncode == 2
    assert reason in result.stderr


def test_a_bare_push_from_main_is_refused(repo: Path) -> None:
    subprocess.run(["git", "switch", "-q", "main"], cwd=repo, check=True)
    write_report(repo, head(repo), "PASS")

    assert guard(repo, "git push").returncode == 2
    assert guard(repo, "git push origin HEAD").returncode == 2


def test_a_branch_named_like_main_is_not_main(repo: Path) -> None:
    write_report(repo, head(repo), "PASS")
    assert guard(repo, "git push origin factory/main-fixes").returncode == 0


def test_the_pushed_branch_is_checked_not_just_head(repo: Path) -> None:
    write_report(repo, head(repo), "PASS")
    (repo / "b.txt").write_text("b")
    subprocess.run(["git", "add", "b.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "untested"], cwd=repo, check=True)
    subprocess.run(["git", "switch", "-q", "factory/main-fixes"], cwd=repo, check=True)

    assert guard(repo, "git push origin factory/m3").returncode == 2  # its tip is untested


def test_reports_are_written_only_by_the_tester(repo: Path) -> None:
    sha = head(repo)
    forged = f"echo 'VERDICT: PASS' > .factory/test-reports/{sha}.md"
    assert guard(repo, forged).returncode == 2
    assert guard(repo, f"cat .factory/test-reports/{sha}.md").returncode == 0
    assert guard(repo, "python scripts/tester.py --note 'checked the pager'").returncode == 0

    edit = {"tool_name": "Write", "tool_input": {"file_path": f".factory/test-reports/{sha}.md"}}
    result = subprocess.run(
        [sys.executable, str(GUARD)], input=json.dumps(edit), capture_output=True, text=True
    )
    assert result.returncode == 2


def test_guard_ignores_other_commands(repo: Path) -> None:
    assert guard(repo, "git status").returncode == 0
    assert guard(repo, "git log --oneline -3 > /tmp/log.txt").returncode == 0
    assert guard(repo, 'git commit -m "fix: push gate\n\nbody about main"').returncode == 0
    assert guard(repo, "git config --get core.hooksPath").returncode == 0
    assert guard(repo, "ls .factory/test-reports/ 2>/dev/null").returncode == 0
    doc = "cat > notes.md <<'EOF'\nDon't run git push origin main from here.\nEOF"
    assert guard(repo, doc).returncode == 0  # a heredoc body is data, not a command
    commit = "git commit -m \"$(cat <<'EOF'\nfix: don't push to main\nEOF\n)\""
    assert guard(repo, commit).returncode == 0
    prose = 'git commit -m "tester: --fail adds a FAIL verdict to .factory/test-reports/<sha>.md"'
    assert guard(repo, prose).returncode == 0
    note = 'python scripts/tester.py --note "checked .factory/test-reports is gitignored"'
    assert guard(repo, note).returncode == 0
    assert guard(repo, "# confirm it's set\ngit config --get core.hooksPath").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "git push -u origin factory/m3  # tester passed",
        "# Let's push the tested branch\ngit push -u origin factory/m3",
        "git status  # what's changed?\ngit push origin factory/m3",
        "git commit -m $'fix: don\\'t crash' && git push -u origin factory/m3  # CI's flaky",
        "# git push origin main is refused, so push this\ngit push -u origin factory/m3",
    ],
)
def test_comments_never_change_what_a_push_does(repo: Path, command: str) -> None:
    write_report(repo, head(repo), "PASS")
    assert guard(repo, command).returncode == 0


def test_deleting_main_is_refused_by_the_hook(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hook_input = f"(delete) {'0' * 40} refs/heads/main {head(repo)}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(hook_input))

    assert prepush.main(["--repo", str(repo)]) == 1


def test_pushing_to_develop_is_refused_even_with_a_pass(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sha = head(repo)
    write_report(repo, sha, "PASS")
    hook_input = f"refs/heads/factory/m3 {sha} refs/heads/develop {'0' * 40}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(hook_input))

    assert prepush.main(["--repo", str(repo)]) == 1
    assert "refs/heads/develop" in capsys.readouterr().err


# secret scan: built at run time, so this file never holds a key-shaped string itself
FAKE_GROQ_KEY = "gsk_" + "Ab3" * 18
FAKE_PRIVATE_KEY = "-----BEGIN " + "RSA PRIVATE KEY-----"
FAKE_ASSIGNMENT = "SMTP_PASSWORD" + "=hunter2hunter2"


def _diff(path: str, *added: str) -> str:
    lines = [f"diff --git a/{path} b/{path}", "--- /dev/null", f"+++ b/{path}"]
    return "\n".join([*lines, *(f"+{line}" for line in added)]) + "\n"


@pytest.mark.parametrize(
    ("line", "what"),
    [
        (f'KEY = "{FAKE_GROQ_KEY}"', "Groq API key"),
        (FAKE_PRIVATE_KEY, "private key"),
        (FAKE_ASSIGNMENT, "password or key"),
        ("SECRET_KEY" + "='a-long-random-value'", "password or key"),
    ],
)
def test_the_secret_scan_finds_keys_in_added_lines(line: str, what: str) -> None:
    findings = prepush.find_secrets(_diff("app/settings.py", "x = 1", line))

    assert len(findings) == 1
    assert findings[0].startswith("app/settings.py:2:")
    assert what in findings[0]
    assert line not in findings[0]  # the secret itself is never echoed


@pytest.mark.parametrize(
    "line",
    [
        'KEY = "gsk_test_secret_value"',  # the short fakes the tests already use
        "LLM_API_KEY=gsk_x",
        "SMTP_PASSWORD=...",  # documentation placeholders
        "SECRET_KEY=${SECRET_KEY}",
        "SMTP_PASSWORD=",
        "SECRET_KEY=<generate one>",
    ],
)
def test_the_secret_scan_ignores_fakes_and_placeholders(line: str) -> None:
    assert prepush.find_secrets(_diff("docs/x.md", line)) == []


def test_removed_lines_are_not_scanned() -> None:
    diff = "+++ b/a.py\n-" + FAKE_ASSIGNMENT + "\n"

    assert prepush.find_secrets(diff) == []


def test_a_tested_commit_with_a_key_is_still_refused(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "settings.py").write_text(f'KEY = "{FAKE_GROQ_KEY}"\n')
    subprocess.run(["git", "add", "settings.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "oops"], cwd=repo, check=True)
    write_report(repo, head(repo), "PASS")

    assert prepush.main(["--head", "--repo", str(repo)]) == 1
    err = capsys.readouterr().err
    assert "settings.py" in err
    assert FAKE_GROQ_KEY not in err


def test_the_gitignore_keeps_env_files_and_uploads_out() -> None:
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert {".env", ".env.*", "uploads/"} <= set(ignored)
    assert "!.env.example" in ignored


def test_the_line_number_follows_the_hunk_header() -> None:
    diff = (
        "+++ b/app/x.py\n@@ -10,3 +10,4 @@\n context\n-old\n\\ No newline at end of file\n"
        f"+new\n+{FAKE_ASSIGNMENT}\n"
    )

    assert prepush.find_secrets(diff) == ["app/x.py:12: a password or key"]


def test_non_ascii_commits_are_scanned_on_any_platform(repo: Path) -> None:
    (repo / "notes.md").write_text("Phase 2 — archive → restore\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "docs — notes"], cwd=repo, check=True)
    write_report(repo, head(repo), "PASS")

    assert prepush.main(["--head", "--repo", str(repo)]) == 0


def test_only_commits_no_remote_has_are_scanned(repo: Path, tmp_path_factory) -> None:
    remote = tmp_path_factory.mktemp("remote")
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    (repo / "old.py").write_text(f'KEY = "{FAKE_GROQ_KEY}"\n')
    for args in (["add", "old.py"], ["commit", "-qm", "already public"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=repo, check=True)
    subprocess.run(["git", "push", "-q", "origin", "factory/m3"], cwd=repo, check=True)
    (repo / "new.py").write_text("x = 1\n")
    for args in (["add", "new.py"], ["commit", "-qm", "clean change"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    write_report(repo, head(repo), "PASS")

    assert prepush.main(["--head", "--repo", str(repo)]) == 0  # the old key is not re-reported
