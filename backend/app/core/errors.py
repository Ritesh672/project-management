"""Domain errors and the single place where every error becomes an HTTP response.

Services raise domain errors and never know about HTTP. Routes never build error JSON by hand.
Every error body has the same shape:

    {"error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}}
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("taskflow")


class DomainError(Exception):
    """Base class for errors that are the caller's fault and safe to show."""

    code = "domain_error"
    http_status = 400

    def __init__(self, message: str, details: Any = None, *, field: str | None = None) -> None:
        """`field` names the input at fault; details then use the same `[{"field", "message"}]`
        list as a validation error, so the UI shows the message next to that field."""
        super().__init__(message)
        self.message = message
        self.details = [{"field": field, "message": message}] if field else details


class InvalidTokenError(DomainError):
    """A one-time link is unknown, used or expired."""

    code = "invalid_token"
    http_status = 400


class AuthenticationError(DomainError):
    """The caller is not signed in, or the credentials are wrong."""

    code = "not_authenticated"
    http_status = 401


class PermissionDeniedError(DomainError):
    """The caller is signed in but their role may not do this."""

    code = "forbidden"
    http_status = 403


class NotFoundError(DomainError):
    """A record does not exist, or is not visible to the caller."""

    code = "not_found"
    http_status = 404


class ConflictError(DomainError):
    """The request conflicts with existing data or the record's current state."""

    code = "conflict"
    http_status = 409


class FileTooLargeError(DomainError):
    """An uploaded file is over the size limit. nginx says the same for a much larger one."""

    code = "file_too_large"
    http_status = 413


class UnsupportedFileError(DomainError):
    """An uploaded file isn't of a type we accept, or its name says it is another."""

    code = "unsupported_file_type"
    http_status = 415


class BusinessRuleError(DomainError):
    """The input is well-formed but breaks a business rule."""

    code = "business_rule_violation"
    http_status = 422


class AIUnavailableError(DomainError):
    """The AI model isn't set up or didn't answer; manual task entry still works."""

    code = "ai_unavailable"
    http_status = 503


class AIQuotaError(DomainError):
    """Every model has used its free daily limit; planning works again the next day."""

    code = "ai_quota"
    http_status = 503


_HTTP_CODES = {404: "not_found", 405: "method_not_allowed"}


def error_response(
    request: Request, status: int, code: str, message: str, details: Any = None
) -> JSONResponse:
    """Build the one error body every failure uses."""
    request_id = getattr(request.state, "request_id", None)
    body = {
        "error": {"code": code, "message": message, "details": details, "request_id": request_id}
    }
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(status_code=status, content=body, headers=headers)


def _field_errors(exc: RequestValidationError) -> list[dict[str, str]]:
    """Turn Pydantic's error list into `[{"field": "body.email", "message": "..."}]`.

    The UI shows these messages to people: a validator's own ValueError (which arrives as
    "Value error, <message>") reads as the validator wrote it, and text that is too short or too
    long says so plainly (`_message`).
    """
    return [
        {"field": ".".join(str(part) for part in error["loc"]), "message": _message(error)}
        for error in exc.errors()
    ]


def _message(error: Any) -> str:
    """ "This can't be blank." (text empty once trimmed), "At least 10 characters.", "At most
    5,000 characters."; anything else as Pydantic or the validator put it."""
    limits = error.get("ctx") or {}
    if error["type"] == "string_too_short":
        least = limits["min_length"]
        return "This can't be blank." if least == 1 else f"At least {least:,} characters."
    if error["type"] == "string_too_long":
        return f"At most {limits['max_length']:,} characters."
    return str(error["msg"]).removeprefix("Value error, ")


def register_error_handlers(app: FastAPI) -> None:
    """Attach every error-to-HTTP mapping to the app."""

    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return error_response(request, exc.http_status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return error_response(
            request, 422, "validation_error", "Some fields are invalid.", _field_errors(exc)
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        return error_response(request, exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled error request_id=%s %s %s",
            getattr(request.state, "request_id", None),
            request.method,
            request.url.path,
        )
        return error_response(
            request,
            500,
            "internal_error",
            "Something went wrong. Quote the request id if it persists.",
        )
