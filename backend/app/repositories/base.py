"""The small amount of data access every table needs."""

from sqlalchemy.orm import Session

from app.db.base import Base


class Repository[ModelT: Base]:
    """Get, add and delete by primary key; subclasses add the queries their table needs."""

    model: type[ModelT]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, record_id: int) -> ModelT | None:
        """The record with this id, or None."""
        return self.session.get(self.model, record_id)

    def add(self, record: ModelT) -> ModelT:
        """Insert and flush, so generated ids and defaults are available."""
        self.session.add(record)
        self.session.flush()
        return record

    def delete(self, record: ModelT) -> None:
        """Delete and flush, so constraint errors surface here."""
        self.session.delete(record)
        self.session.flush()


def contains_pattern(text: str) -> str:
    """An ILIKE pattern matching `text` anywhere, with `%`, `_` and `\\` taken literally.

    Use with `.ilike(pattern, escape="\\\\")`.
    """
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
