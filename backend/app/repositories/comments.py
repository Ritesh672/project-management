"""Every query on comments."""

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.models import Comment
from app.repositories.base import Repository


class CommentRepository(Repository[Comment]):
    """Data access for the comments table."""

    model = Comment

    def page(self, task_id: int, *, limit: int, offset: int) -> tuple[list[Comment], int]:
        """A task's comments with their authors, newest first, and how many there are in all."""
        where = Comment.task_id == task_id
        total = self.session.scalar(select(func.count(Comment.id)).where(where)) or 0
        rows = self.session.scalars(
            select(Comment)
            .where(where)
            .options(selectinload(Comment.author))
            .order_by(Comment.created_at.desc(), Comment.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), total
