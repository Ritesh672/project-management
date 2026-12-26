"""Every failure uses one body shape and carries the request id."""

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, ValidationError, model_validator

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.main import create_app


class Payload(BaseModel):
    """A body with one constrained field, to trigger validation errors."""

    name: str = Field(min_length=1)


class Pair(BaseModel):
    """A body with a rule across fields, like 'employees need a job role'."""

    role: str
    job_role: str | None = None

    @model_validator(mode="after")
    def employees_need_a_job_role(self) -> "Pair":
        if self.role == "employee" and not self.job_role:
            raise ValueError("Employees need a job role.")
        return self


@pytest.fixture()
def probe_client() -> TestClient:
    """A fresh app with routes that fail in each possible way."""
    app = create_app()

    @app.get("/probe/missing")
    def missing() -> None:
        raise NotFoundError("Project 7 not found")

    @app.get("/probe/conflict")
    def conflict() -> None:
        raise ConflictError("Name taken", details={"field": "name"})

    @app.post("/probe/body")
    def body(payload: Payload) -> Payload:
        return payload

    @app.post("/probe/pair")
    def pair(payload: Pair) -> Pair:
        return payload

    @app.get("/probe/crash")
    def crash() -> None:
        raise RuntimeError("secret internals")

    return TestClient(app, raise_server_exceptions=False)


def test_domain_error_has_code_message_and_request_id(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/missing")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Project 7 not found"
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_domain_error_details_are_passed_through(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/conflict")

    assert response.status_code == 409
    assert response.json()["error"]["details"] == {"field": "name"}


def test_validation_error_lists_fields_in_the_same_shape(probe_client: TestClient) -> None:
    response = probe_client.post("/probe/body", json={"name": ""})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"][0]["field"] == "body.name"


def test_validation_message_is_shown_as_written(probe_client: TestClient) -> None:
    # Pydantic prefixes a validator's ValueError with "Value error, "; the UI shows the
    # message to the user, so the prefix is dropped.
    response = probe_client.post("/probe/pair", json={"role": "employee"})

    assert response.status_code == 422
    assert response.json()["error"]["details"] == [
        {"field": "body", "message": "Employees need a job role."}
    ]


def test_unknown_route_uses_the_same_shape(probe_client: TestClient) -> None:
    response = probe_client.get("/api/nothing-here")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unexpected_error_hides_internals_but_keeps_the_request_id(
    probe_client: TestClient,
) -> None:
    response = probe_client.get("/probe/crash")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert "secret internals" not in response.text
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_safe_incoming_request_id_is_reused(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/missing", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"


def test_unsafe_incoming_request_id_is_replaced(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/missing", headers={"X-Request-ID": "<script>"})

    assert response.headers["X-Request-ID"] != "<script>"


def test_production_refuses_the_default_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production")


def test_production_accepts_a_long_random_secret() -> None:
    assert Settings(environment="production", secret_key="x" * 40).environment == "production"
