"""The OpenAPI description, with who may call each operation (`x-access`).

OpenAPI knows a route needs the session cookie, but not whether any signed-in person may call it or
only an admin. That comes from the route's dependencies: `AdminUser` (require_admin) means admin,
`CurrentUser` (get_current_user) means signed in, neither means public. Swagger UI, ReDoc and the
generated reference in docs/ all read it from here.
"""

from collections.abc import Callable, Iterator
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from app.api.deps import get_current_user, require_admin


def _calls(dependant: Dependant) -> Iterator[Callable[..., Any] | None]:
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _calls(dependency)


def access_of(route: APIRoute) -> str:
    """ "admin", "signed in" or "public", from what the route depends on."""
    calls = set(_calls(route.dependant))
    if require_admin in calls:
        return "admin"
    if get_current_user in calls:
        return "signed in"
    return "public"


def add_access(app: FastAPI) -> None:
    """Make the app's OpenAPI carry `x-access` on every operation (built once, then cached).

    Operations are matched to routes by operation id, which is the route function's name
    (`generate_unique_id_function` in app/main.py), so it holds however routers are included.
    """
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        spec = generate()
        routes = (context.original_route for context in iter_route_contexts(app.routes))
        access = {r.name: access_of(r) for r in routes if isinstance(r, APIRoute)}
        for path, item in spec["paths"].items():
            for method, operation in item.items():
                if operation["operationId"] not in access:
                    raise RuntimeError(
                        f"{method.upper()} {path}: no route named {operation['operationId']!r}, "
                        "so who may call it is unknown"
                    )
                operation["x-access"] = access[operation["operationId"]]
        return spec

    app.openapi = openapi  # type: ignore[method-assign]
