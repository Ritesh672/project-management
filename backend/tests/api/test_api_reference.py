"""The API reference in docs/ is the app's own description, kept current, with who may call what."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.reference import JSON_PATH, MARKDOWN_PATH, build_spec, to_json, to_markdown

REFRESH = (
    "out of date: run `python -m app.cli export-api` in backend/ "
    "and commit docs/API.md and docs/api/openapi.json"
)
ARCHITECTURE = Path(__file__).resolve().parents[3] / "docs" / "ARCHITECTURE.md"
ACCESS = {"public", "signed in", "admin"}


@pytest.fixture(scope="module")
def spec() -> dict:
    return build_spec()


def test_the_committed_json_matches_the_app(spec: dict) -> None:
    assert JSON_PATH.read_text(encoding="utf-8") == to_json(spec), (
        f"docs/api/openapi.json is {REFRESH}"
    )


def test_the_committed_reference_page_matches_the_app(spec: dict) -> None:
    assert MARKDOWN_PATH.read_text(encoding="utf-8") == to_markdown(spec), (
        f"docs/API.md is {REFRESH}"
    )


def _operations(spec: dict) -> list[tuple[str, str, dict]]:
    return [
        (path, method, op) for path, item in spec["paths"].items() for method, op in item.items()
    ]


def test_every_operation_says_who_may_call_it(spec: dict) -> None:
    access = {(path, method): op.get("x-access") for path, method, op in _operations(spec)}

    assert access and set(access.values()) <= ACCESS
    assert access[("/api/health", "get")] == "public"
    assert access[("/api/auth/login", "post")] == "public"
    assert access[("/api/auth/me", "get")] == "signed in"
    assert access[("/api/projects", "get")] == "signed in"
    assert access[("/api/projects", "post")] == "admin"
    assert access[("/api/users", "get")] == "admin"
    assert access[("/api/tasks/{task_id}", "patch")] == "signed in"  # employees change their own


def test_the_live_description_carries_the_same_access() -> None:
    from app.main import create_app

    live = TestClient(create_app()).get("/openapi.json").json()

    assert live["paths"]["/api/dashboard"]["get"]["x-access"] == "admin"


def test_the_export_ignores_this_machines_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_NAME", "Somebody's fork")

    assert build_spec()["info"]["title"] == "TaskFlow API"


def _section(page: str, heading: str) -> str:
    return page.split(f"### `{heading}`", 1)[1].split("\n### ", 1)[0]


def test_the_page_shows_access_parameters_body_and_errors(spec: dict) -> None:
    page = to_markdown(spec)

    create = _section(page, "POST /api/projects")
    assert "**Access:** admin" in create
    assert re.search(r"\| `name` \| string \| yes \| 1–120 characters", create)
    assert "| 409 |" in create and "| 403 |" in create and "| 201 |" in create

    listing = _section(page, "GET /api/projects/{project_id}/tasks")
    assert "**Access:** signed in" in listing
    assert "| `status` | list of [TaskStatus](#taskstatus) | no |" in listing
    assert "| `project_id` | integer | yes |" in listing

    assert "## Schemas" in page and "### TaskStatus" in page


def _table_routes() -> set[tuple[str, str, str]]:
    """(method, path with its parameters blanked, access) for each /api row of the API table."""
    api = ARCHITECTURE.read_text(encoding="utf-8").split("\n## API\n", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `(GET|POST|PATCH|PUT|DELETE) (/api/[^`]*)` \| ([^|]+) \|", api, re.M)
    return {(m.lower(), re.sub(r"\{[^}]*\}", "{}", p), a.strip()) for m, p, a in rows}


def test_the_architecture_table_lists_the_same_routes_with_the_same_access(spec: dict) -> None:
    served = {
        (method, re.sub(r"\{[^}]*\}", "{}", path), op["x-access"])
        for path, method, op in _operations(spec)
    }

    table = _table_routes()
    assert table - served == set(), "rows in docs/ARCHITECTURE.md's API table the app doesn't serve"
    assert served - table == set(), "routes missing from docs/ARCHITECTURE.md's API table"
