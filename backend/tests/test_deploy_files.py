"""Uploaded files survive a rebuild and are in the backup, and a deploy takes the version asked for
(CI starts no containers, so this reads the files that say so)."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


# deploying a version


def test_a_deploy_knows_its_version_before_it_builds_anything() -> None:
    """An unknown tag must leave the running app, and the code beside it, as they are."""
    script = _read("deploy/deploy.sh")

    steps = [
        script.index(step)
        for step in (
            "git fetch --tags",
            'git rev-parse --quiet --verify "refs/tags/$tag',
            "exit 1; }\n    git checkout",
            "up -d --build",
        )
    ]
    assert steps == sorted(steps)
    # without a tag: main, also when a tag was checked out before (a pull needs a branch)
    assert re.search(r"git checkout --quiet main\n\s+git pull --ff-only", script)


def test_a_deploy_that_cannot_start_the_containers_shows_their_logs() -> None:
    """Compose itself fails when the API never gets healthy, and `set -e` would end the script
    there, with the site down and nothing said about why."""
    script = _read("deploy/deploy.sh")

    assert re.search(r"up -d --build \|\|\n.*logs --tail=50; exit 1; }", script)


def test_a_deploy_is_read_whole_before_it_checks_out_another_version() -> None:
    """Bash reads a script as it runs, and the checkout may replace this one."""
    lines = [
        line
        for line in _read("deploy/deploy.sh").splitlines()
        if line and not line.startswith(("#", " "))
    ]

    assert lines == ["set -euo pipefail", "deploy() {", "}", 'deploy "$@"']


@pytest.mark.parametrize("script", ["deploy/deploy.sh", "deploy/backup.sh"])
def test_the_scripts_are_stored_executable(script: str) -> None:
    """Else `chmod +x` on the server counts as a change of its own there, and git won't put another
    version of the script in its place."""
    listed = subprocess.run(
        ["git", "ls-files", "--stage", script],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    assert listed.startswith("100755 ")


# uploaded files


def test_only_the_api_mounts_the_uploads_volume() -> None:
    """The worker never reads a file, so it can't lose one either."""
    compose = yaml.safe_load(_read("docker-compose.yml"))

    mounts = {name: service.get("volumes", []) for name, service in compose["services"].items()}
    assert mounts["api"] == ["uploads:/app/uploads"]
    assert [name for name, m in mounts.items() if "uploads" in str(m)] == ["api"]
    assert "uploads" in compose["volumes"]


def test_the_api_can_write_to_a_new_volume() -> None:
    """Docker gives a new volume the owner of the folder it covers, so the folder must be in the
    image and belong to appuser, who runs the app."""
    steps = _read("backend/Dockerfile")

    made, owned, user = (
        steps.index(step) for step in ("mkdir -p uploads", "chown -R appuser /app", "USER appuser")
    )
    assert steps.index("COPY . .") < made < owned < user


def test_a_developers_own_uploads_stay_out_of_the_image() -> None:
    assert "uploads" in _read("backend/.dockerignore").splitlines()


def test_the_backup_dumps_the_database_before_it_archives_the_files() -> None:
    """A file added in between is then spare; the other way round its row would lack its file."""
    script = _read("deploy/backup.sh")

    assert "set -euo pipefail" in script
    assert 0 < script.index("pg_dump") < script.index("tar -C /app -czf - uploads")


def test_the_backup_only_names_an_archive_once_it_is_whole() -> None:
    """A dump cut short is still valid gzip, so under its final name it would replace that day's
    good one and nobody would know."""
    script = _read("deploy/backup.sh")

    for backup in ("dump", "archive"):
        assert re.search(rf'> "\${backup}\.part"\nmv "\${backup}\.part" "\${backup}"', script), (
            backup
        )
    assert script.count("mv ") == 2


def test_both_kinds_of_backup_go_after_fourteen_days() -> None:
    [clean_up] = [line for line in _read("deploy/backup.sh").splitlines() if "-delete" in line]

    assert "-mtime +14" in clean_up
    assert "-maxdepth 1" in clean_up  # not copies someone put in a folder of their own
    assert "taskflow-*.sql.gz*" in clean_up  # with what a failed run left
    assert "taskflow-uploads-*.tar.gz*" in clean_up


def test_no_script_runs_the_env_file_as_shell_code() -> None:
    """Docker Compose reads it as plain text, where `SMTP_FROM=TaskFlow <a@b.c>` is fine; to a shell
    that is a syntax error, and under cron nobody would see the backup stop."""
    scripts = sorted((REPO / "deploy").glob("*.sh"))

    assert len(scripts) >= 2
    for script in scripts:
        text = script.read_text(encoding="utf-8")
        assert not re.search(r"(?:^|[;&|])\s*(?:\.|source)\s+\S*\.env\b", text, re.M), script.name


def test_the_frontends_health_check_asks_where_nginx_listens() -> None:
    """In the container `localhost` is first ::1, where nginx doesn't listen; and on a server with
    HTTPS the answer is a redirect to a certificate that isn't for this address."""
    check = _read("frontend/Dockerfile").split("\nHEALTHCHECK ")[1]  # the last instruction

    assert "http://127.0.0.1/" in check
    assert "--no-check-certificate" in check


def test_the_workers_health_check_has_time_to_start_python() -> None:
    worker = yaml.safe_load(_read("docker-compose.yml"))["services"]["worker"]

    assert worker["healthcheck"]["timeout"] == "10s"  # it takes 2 to 4 seconds
