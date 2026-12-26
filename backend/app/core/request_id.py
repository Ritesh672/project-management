"""Give every request an id, so a user's error message can be matched to a log line."""

import re
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response

HEADER = "X-Request-ID"
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Reuse a safe incoming id (from nginx) or create one, and echo it on the response."""
    incoming = request.headers.get(HEADER, "")
    request.state.request_id = incoming if _SAFE_ID.match(incoming) else uuid4().hex[:12]
    response = await call_next(request)
    response.headers[HEADER] = request.state.request_id
    return response
