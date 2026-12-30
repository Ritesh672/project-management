"""Archive projects: who archived one and when, both set or both empty.

Revision ID: 40e164d2dbde
Revises: 8ad43e5f7c21
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "40e164d2dbde"
down_revision: str | None = "8ad43e5f7c21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("archived_by_id", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_projects_archived_by_id"), "projects", ["archived_by_id"])
    op.create_foreign_key(
        op.f("fk_projects_archived_by_id_users"),
        "projects",
        "users",
        ["archived_by_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    # Autogenerate doesn't see CHECK constraints: added by hand.
    op.create_check_constraint(
        op.f("ck_projects_archived_together"),
        "projects",
        "(archived_at IS NULL) = (archived_by_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_projects_archived_together"), "projects", type_="check")
    op.drop_constraint(op.f("fk_projects_archived_by_id_users"), "projects", type_="foreignkey")
    op.drop_index(op.f("ix_projects_archived_by_id"), table_name="projects")
    op.drop_column("projects", "archived_by_id")
    op.drop_column("projects", "archived_at")
