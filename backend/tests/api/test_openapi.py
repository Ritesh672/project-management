"""The published API description matches what the API really returns."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def spec() -> dict:
    from app.main import create_app

    return TestClient(create_app()).get("/openapi.json").json()


def test_errors_are_documented_in_their_real_shape(spec: dict) -> None:
    create = spec["paths"]["/api/projects"]["post"]["responses"]

    assert create["422"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert create["409"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert "HTTPValidationError" not in spec["components"]["schemas"]


@pytest.mark.parametrize(
    ("path", "method"),
    [
        ("/api/projects", "get"),
        ("/api/tasks", "get"),
        ("/api/users", "get"),
        ("/api/auth/me", "get"),
    ],
)
def test_signed_in_routes_document_401(spec: dict, path: str, method: str) -> None:
    assert "401" in spec["paths"][path][method]["responses"]


def test_operation_ids_are_unique(spec: dict) -> None:
    ids = [op["operationId"] for path in spec["paths"].values() for op in path.values()]
    assert len(ids) == len(set(ids))


def test_operation_ids_are_readable(spec: dict) -> None:
    assert spec["paths"]["/api/tasks"]["get"]["operationId"] == "list_tasks"
    assert spec["paths"]["/api/projects/{project_id}"]["patch"]["operationId"] == "update_project"


def test_a_projects_tasks_take_the_project_from_the_path_only(spec: dict) -> None:
    params = spec["paths"]["/api/projects/{project_id}/tasks"]["get"]["parameters"]

    assert [p["in"] for p in params if p["name"] == "project_id"] == ["path"]
