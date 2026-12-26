"""The API reference kept in the repository, made from the app's own OpenAPI description.

    python -m app.cli export-api     # writes docs/api/openapi.json and docs/API.md

The reference is built from the app with its default settings and no database, so the same code
always gives the same files, whichever machine runs it; tests/api/test_api_reference.py fails when
the committed files differ from a fresh export.
"""

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.core.config import Settings

REPO = Path(__file__).resolve().parents[3]
JSON_PATH = REPO / "docs" / "api" / "openapi.json"
MARKDOWN_PATH = REPO / "docs" / "API.md"

INTRO = """\
# {title} reference

Generated from the app's own OpenAPI description by `python -m app.cli export-api` (in `backend/`);
don't edit it by hand. A running server shows the same description interactively at `/docs`
(Swagger UI) and `/redoc`. [`docs/api/openapi.json`](api/openapi.json) is the raw file: Postman
imports it (Import, then the file) as a ready collection.

{description}

**Signing in.** `POST /api/auth/login` sets an httpOnly session cookie (12 hours); send it with
every other request. Each operation says who may call it:

| Access | Who |
|---|---|
| public | anyone |
| signed in | any signed-in person; employees see and change only their own tasks and projects |
| admin | admins only; anyone else gets 403 |

**Errors.** Every error has one shape, whatever its status: `{{"error": {{"code", "message",
"details", "request_id"}}}}` (see [ErrorResponse](#errorresponse)). `details` lists the fields
that failed validation (422); `request_id` matches the `X-Request-ID` header and the server's log.
"""


def build_spec() -> dict[str, Any]:
    """The app's OpenAPI with `x-access`, from its default settings (not this machine's).

    `model_construct` skips validation and the environment: right while create_app reads only
    plain defaults (the title's app_name, log_level). A setting whose default came from a
    validator would make this export differ from the live description.
    """
    from app.main import create_app  # here, so importing this module doesn't build an app

    return create_app(Settings.model_construct()).openapi()


def to_json(spec: dict[str, Any]) -> str:
    """The description as committed: keys sorted, so a diff shows only real changes."""
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def to_markdown(spec: dict[str, Any]) -> str:
    """One section per group of endpoints, then the schemas they use."""
    schemas = spec.get("components", {}).get("schemas", {})
    groups: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            group = (operation.get("tags") or ["other"])[0]
            groups.setdefault(group, []).append((method, path, operation))

    lines = [INTRO.format(title=spec["info"]["title"], description=spec["info"]["description"])]
    lines.append("## Contents\n")
    for group, operations in groups.items():
        count = len(operations)
        lines.append(f"- [{group}](#{_anchor(group)}): {count} endpoint{'' if count == 1 else 's'}")
    lines.append("- [Schemas](#schemas)\n")
    for group, operations in groups.items():
        lines.append(f"## {group}\n")
        for method, path, operation in operations:
            lines.extend(_operation(method, path, operation, schemas))
    lines.append("## Schemas\n")
    for name, schema in schemas.items():
        lines.extend(_schema(name, schema))
    return "\n".join(lines).rstrip() + "\n"


# endpoints


def _operation(
    method: str, path: str, operation: dict[str, Any], schemas: dict[str, Any]
) -> list[str]:
    lines = [f"### `{method.upper()} {path}`\n"]
    lines.append(f"**{operation.get('summary', '')}** · **Access:** {operation['x-access']}\n")
    if description := operation.get("description"):
        lines.append(f"{_text(description)}\n")
    parameters = operation.get("parameters", [])
    for where, title in (("path", "Path parameters"), ("query", "Query parameters")):
        rows = [p for p in parameters if p["in"] == where]
        if rows:
            lines.append(f"{title}:\n")
            lines.extend(_table(["Name", "Type", "Required", "Notes"], _parameter_rows(rows)))
    if body := operation.get("requestBody"):
        lines.extend(_body(body, schemas))
    lines.append("Responses:\n")
    lines.extend(_table(["Status", "Meaning", "Body"], _response_rows(operation["responses"])))
    return lines


def _parameter_rows(parameters: Iterable[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for parameter in parameters:
        schema = parameter.get("schema", {})
        notes = _notes(schema, parameter.get("description"))
        rows.append(
            [f"`{parameter['name']}`", _type(schema), _yes(parameter.get("required")), notes]
        )
    return rows


def _body(body: dict[str, Any], schemas: dict[str, Any]) -> list[str]:
    """The body's fields, inline: what a caller sends is the thing they look up most."""
    content_type, media = next(iter(body["content"].items()))
    schema = media.get("schema", {})
    name = _ref_name(schema)
    fields = schemas.get(name, {}) if name else schema
    lines = [f"Body ({content_type}, {_type(schema)}):\n"]
    if fields.get("properties"):
        lines.extend(_table(["Field", "Type", "Required", "Notes"], _field_rows(fields)))
    return lines


def _response_rows(responses: dict[str, Any]) -> list[list[str]]:
    rows = []
    for status in sorted(responses):
        response = responses[status]
        content = response.get("content", {})
        schema = next(iter(content.values()), {}).get("schema") if content else None
        rows.append(
            [status, _text(response.get("description", "")), _type(schema) if schema else "—"]
        )
    return rows


# schemas


def _schema(name: str, schema: dict[str, Any]) -> list[str]:
    lines = [f"### {name}\n"]
    if description := schema.get("description"):
        lines.append(f"{_text(description)}\n")
    if "enum" in schema:
        lines.append("One of: " + ", ".join(f"`{v}`" for v in schema["enum"]) + ".\n")
        return lines
    properties = schema.get("properties", {})
    if not properties:
        lines.append(f"{_type(schema)}.\n")
        return lines
    lines.extend(_table(["Field", "Type", "Required", "Notes"], _field_rows(schema)))
    return lines


def _field_rows(schema: dict[str, Any]) -> list[list[str]]:
    required = set(schema.get("required", []))
    return [
        [f"`{name}`", _type(field), _yes(name in required), _notes(field, field.get("description"))]
        for name, field in schema.get("properties", {}).items()
    ]


# JSON Schema in words


def _type(schema: dict[str, Any] | None) -> str:
    """A schema as a reader would say it: `string or null`, `list of [Task](#task)`."""
    if not schema:
        return "any"
    if name := _ref_name(schema):
        return f"[{name}](#{_anchor(name)})"
    for key in ("anyOf", "oneOf"):
        if key in schema:
            parts = [_type(option) for option in schema[key]]
            return " or ".join(dict.fromkeys(p for p in parts if p != "null")) + (
                " or null" if "null" in parts else ""
            )
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return _type(schema["allOf"][0])
    kind = schema.get("type")
    if kind == "array":
        return f"list of {_type(schema.get('items'))}"
    if kind == "object":
        values = schema.get("additionalProperties")
        return f"object of {_type(values)}" if isinstance(values, dict) else "object"
    if "enum" in schema:
        return "one of " + ", ".join(f"`{v}`" for v in schema["enum"])
    if "const" in schema:
        return f"`{schema['const']}`"
    if isinstance(kind, str):
        return {"string": schema.get("format", "string")}.get(kind, kind)
    return "any"


def _notes(schema: dict[str, Any], description: str | None) -> str:
    """Limits and defaults of a field or parameter, then what it is."""
    found = _limits(schema)
    for option in schema.get("anyOf", []):
        found.extend(_limits(option))
    if "default" in schema and schema["default"] is not None:
        found.append(f"default `{json.dumps(schema['default'])}`")
    if description:
        found.append(_text(description))
    return "; ".join(found)


def _limits(schema: dict[str, Any]) -> list[str]:
    found = []
    low, high = schema.get("minLength"), schema.get("maxLength")
    if low is not None and high is not None:
        found.append(f"{low}–{high} characters")
    elif high is not None:
        found.append(f"at most {high} characters")
    elif low:
        found.append(f"at least {low} characters")
    found.extend(_range(schema))
    if (step := schema.get("multipleOf")) is not None:
        found.append(f"in steps of {_number(step)}")
    if schema.get("maxItems") is not None:
        found.append(f"at most {schema['maxItems']} items")
    if schema.get("minItems"):
        found.append(f"at least {schema['minItems']} items")
    return found


def _range(schema: dict[str, Any]) -> list[str]:
    """A number's bounds in words. An id's bounds (1 up to the database's limit) go unsaid."""
    low, high = schema.get("minimum"), schema.get("maximum")
    above, below = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
    if high is not None and high >= 2**31 - 1:
        high = None
    if low is not None and high is not None:
        return [f"{_number(low)}–{_number(high)}"]
    found = []
    if above is not None:
        found.append(f"more than {_number(above)}")
    elif low is not None and low != 1:
        found.append(f"at least {_number(low)}")
    if below is not None:
        found.append(f"less than {_number(below)}")
    elif high is not None:
        found.append(f"at most {_number(high)}")
    return found


def _number(value: float) -> str:
    """1.0 as 1, 0.5 as 0.5."""
    return f"{value:g}"


def _ref_name(schema: dict[str, Any]) -> str | None:
    ref = schema.get("$ref")
    return ref.rsplit("/", 1)[-1] if isinstance(ref, str) else None


def _anchor(name: str) -> str:
    """GitHub's anchor for a heading: lower case, spaces as hyphens."""
    return re.sub(r"[^a-z0-9 _-]", "", name.lower()).replace(" ", "-")


def _yes(flag: object) -> str:
    return "yes" if flag else "no"


def _text(text: str) -> str:
    """One line, safe inside a table cell."""
    return " ".join(text.split()).replace("|", "\\|")


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return [*lines, ""]


def export() -> list[Path]:
    """Write both files; returns their paths."""
    spec = build_spec()
    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    JSON_PATH.write_text(to_json(spec), encoding="utf-8")
    MARKDOWN_PATH.write_text(to_markdown(spec), encoding="utf-8")
    return [JSON_PATH, MARKDOWN_PATH]
