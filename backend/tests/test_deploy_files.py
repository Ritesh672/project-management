"""Uploaded files survive a rebuild and are in the backup (CI starts no containers, so this reads
the files that say so)."""

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (REPO / path).read_text(encoding="utf-8")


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
    script = _read("deploy/backup.sh")

    assert re.search(r'> "\$archive\.part"\nmv "\$archive\.part" "\$archive"', script)


def test_both_kinds_of_backup_go_after_fourteen_days() -> None:
    [clean_up] = [line for line in _read("deploy/backup.sh").splitlines() if "-delete" in line]

    assert "-mtime +14" in clean_up
    assert "taskflow-*.sql.gz" in clean_up
    assert "taskflow-uploads-*.tar.gz*" in clean_up  # with what a failed run left
