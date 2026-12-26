"""One email to send, before it is rendered: what the services gather for `render`."""

from dataclasses import dataclass
from typing import Any


@dataclass
class Email:
    """A template, its words, and who gets it; `row_ids` are the outbox rows it carries."""

    template: str
    to_name: str
    to_address: str
    context: dict[str, Any]
    row_ids: list[int]
