"""nginx sends the security headers on every response (CI has no nginx, so this reads the files).

The rules that are easy to break without noticing: a `location` with an `add_header` of its own
drops the server's, so every location includes the headers snippet; `add_header` without `always`
skips 4xx and 5xx replies; and the snippet's HSTS reads `$hsts`, which each server must set.
"""

import json
import re
from pathlib import Path

from app.services.attachments import TOO_LARGE

NGINX = Path(__file__).resolve().parents[2] / "frontend" / "nginx"
SNIPPET = "/etc/nginx/snippets/taskflow-headers.conf"
CSP = (
    "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
    "object-src 'none'"
)


def _blocks(text: str, keyword: str) -> list[tuple[str, str]]:
    """(what follows the keyword, the block's body) for each `keyword ... { ... }`."""
    found = []
    for match in re.finditer(rf"^\s*{keyword}\b([^{{]*)\{{", text, re.M):
        depth, start = 1, match.end()
        for end in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            if depth == 0:
                found.append((match.group(1).strip(), text[start:end]))
                break
    return found


def _confs() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(NGINX.glob("*.conf"))}


def test_every_location_includes_the_headers() -> None:
    locations = [
        (name, where, body)
        for name, text in _confs().items()
        for where, body in _blocks(text, "location")
    ]

    assert locations
    missing = [
        f"{name}: location {where}"
        for name, where, body in locations
        if f"include {SNIPPET};" not in body
    ]
    assert missing == []


def test_every_server_includes_the_headers_too() -> None:
    """Errors nginx makes before it picks a location (a bad request line, a URI too long) get
    the server's headers, and no version in the Server header or the error page."""
    servers = [
        (name, body) for name, text in _confs().items() for _, body in _blocks(text, "server")
    ]

    assert len(servers) == 3
    for name, body in servers:
        outside_locations = re.sub(r"location\b[^{]*\{[^}]*\}", "", body)
        assert f"include {SNIPPET};" in outside_locations, name


def test_every_add_header_says_always() -> None:
    lines = [line.strip() for text in _confs().values() for line in text.splitlines()]
    headers = [line for line in lines if line.startswith("add_header")]

    assert headers
    assert [line for line in headers if not line.endswith(" always;")] == []


def test_the_snippet_sends_the_headers_and_hsts_from_the_server() -> None:
    snippet = (NGINX / "headers.conf").read_text(encoding="utf-8")

    for header in (
        'X-Content-Type-Options "nosniff"',
        'Referrer-Policy "same-origin"',
        'X-Frame-Options "DENY"',
    ):
        assert f"add_header {header} always;" in snippet
    assert "add_header Strict-Transport-Security $hsts always;" in snippet
    assert "server_tokens off;" in snippet


def test_each_server_sets_hsts_empty_on_http_and_a_year_on_https() -> None:
    confs = _confs()
    servers = {
        (name, re.search(r"listen\s+(\d+)", body).group(1)): body  # type: ignore[union-attr]
        for name in ("http.conf", "https.conf")
        for _, body in _blocks(confs[name], "server")
    }

    assert set(servers) == {("http.conf", "80"), ("https.conf", "80"), ("https.conf", "443")}
    for (name, port), body in servers.items():
        expected = '"max-age=31536000"' if port == "443" else '""'
        assert f"set $hsts {expected};" in body, f"{name}, port {port}"


def test_only_the_app_gets_the_content_security_policy() -> None:
    """Swagger UI and ReDoc load from a CDN, so /docs, /redoc and /openapi.json go without it."""
    locations = dict(_blocks(_confs()["locations.conf"], "location"))

    assert f'add_header Content-Security-Policy "{CSP}" always;' in locations["/"]
    assert "Content-Security-Policy" not in locations["/api/"]
    assert "Content-Security-Policy" not in locations["~ ^/(docs|redoc|openapi.json)$"]


def test_the_image_carries_the_snippet() -> None:
    dockerfile = (NGINX.parent / "Dockerfile").read_text(encoding="utf-8")

    assert f"COPY nginx/headers.conf {SNIPPET}" in dockerfile


def test_login_is_rate_limited_in_http_and_https_and_only_at_the_login_route() -> None:
    confs = _confs()
    assert "limit_req_zone $binary_remote_addr zone=login:10m rate=10r/m;" in confs["http.conf"]
    assert "limit_req_zone $binary_remote_addr zone=login:10m rate=10r/m;" in confs["https.conf"]
    locations = dict(_blocks(confs["locations.conf"], "location"))
    login = locations["= /api/auth/login"]
    assert "limit_req zone=login burst=5 nodelay;" in login
    assert "limit_req_status 429;" in login
    assert "limit_req" not in locations["/api/"]


def test_a_rate_limited_login_gets_the_apps_json_error_shape() -> None:
    """nginx's own 429 page is HTML; the login screen reads `error.message` from JSON."""
    locations = dict(_blocks(_confs()["locations.conf"], "location"))
    assert "error_page 429 = @login_limited;" in locations["= /api/auth/login"]

    limited = locations["@login_limited"]
    assert "default_type application/json;" in limited
    body = re.search(r"return 429 '(.+)';", limited)
    assert body is not None
    error = json.loads(body.group(1).replace("$request_id", "abc"))["error"]
    assert error["code"] == "rate_limited"
    assert error["message"] == "Too many sign-in attempts. Wait a minute and try again."
    assert error["details"] is None
    assert error["request_id"] == "abc"


def test_the_api_takes_uploads_and_only_the_api() -> None:
    """12 MB leaves room for the form around a 10 MB file; elsewhere nginx's own 1 MB is plenty."""
    limited = {
        where: body
        for text in _confs().values()
        for where, body in _blocks(text, "location")
        if "client_max_body_size" in body
    }

    assert list(limited) == ["/api/"]
    assert "client_max_body_size 12m;" in limited["/api/"]


def test_a_far_too_large_upload_gets_the_apis_own_error() -> None:
    """nginx's own 413 page is HTML; the person reads the same sentence from either."""
    locations = dict(_blocks(_confs()["locations.conf"], "location"))
    assert "error_page 413 = @too_large;" in locations["/api/"]

    refused = locations["@too_large"]
    assert "default_type application/json;" in refused
    body = re.search(r"return 413 '(.+)';", refused)
    assert body is not None
    assert json.loads(body.group(1).replace("$request_id", "abc")) == {
        "error": {
            "code": "file_too_large",
            "message": TOO_LARGE,
            "details": None,
            "request_id": "abc",
        }
    }


def test_nosniff_is_sent_once_on_a_file() -> None:
    """The API sends its own with a file, for when nothing is in front of it."""
    locations = dict(_blocks(_confs()["locations.conf"], "location"))

    assert "proxy_hide_header X-Content-Type-Options;" in locations["/api/"]
