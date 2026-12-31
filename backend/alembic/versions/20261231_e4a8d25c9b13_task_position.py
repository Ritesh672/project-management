"""Every task gets a place in its board column (its project and status).

Revision ID: e4a8d25c9b13
Revises: b61f0c7a2e94
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4a8d25c9b13"
down_revision: str | None = "b61f0c7a2e94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("position", sa.Integer(), nullable=True))
    # Existing tasks in id order, from 1, in each project and status.
    op.execute(
        """
        UPDATE tasks SET position = numbered.place
        FROM (
            SELECT id, row_number() OVER (PARTITION BY project_id, status ORDER BY id) AS place
            FROM tasks
        ) AS numbered
        WHERE tasks.id = numbered.id
        """
    )
    op.alter_column("tasks", "position", nullable=False)
    # The new index starts with the old one's columns, so it serves the same reads.
    op.create_index(
        "ix_tasks_project_status_position", "tasks", ["project_id", "status", "position"]
    )
    op.drop_index("ix_tasks_project_status", table_name="tasks")


def downgrade() -> None:
    op.create_index("ix_tasks_project_status", "tasks", ["project_id", "status"])
    op.drop_index("ix_tasks_project_status_position", table_name="tasks")
    op.drop_column("tasks", "position")
