"""add expires_at to project_invitations

Revision ID: n8o9p0q1r2s3
Revises: m7n8o9p0q1r2
Create Date: 2026-12-14 12:00:00.000000

Project invitations now expire after 7 days by default. Existing pending
invitations receive 7 days from migration time so active invites do not expire
unexpectedly on deploy; historical non-pending rows are backfilled to
created_at + 7 days before enforcing NOT NULL.
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "n8o9p0q1r2s3"
down_revision: str | Sequence[str] | None = "m7n8o9p0q1r2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQLITE_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "project_invitations",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )

    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE project_invitations "
            "SET expires_at = NOW() + INTERVAL '7 days' "
            "WHERE expires_at IS NULL AND status = 'pending'"
        )
        op.execute(
            "UPDATE project_invitations "
            "SET expires_at = (created_at AT TIME ZONE 'UTC') + INTERVAL '7 days' "
            "WHERE expires_at IS NULL"
        )
        op.alter_column(
            "project_invitations",
            "expires_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
    else:
        op.execute(
            "UPDATE project_invitations "
            "SET expires_at = datetime('now', '+7 days') "
            "WHERE expires_at IS NULL AND status = 'pending'"
        )
        op.execute(
            "UPDATE project_invitations "
            "SET expires_at = datetime(created_at, '+7 days') "
            "WHERE expires_at IS NULL"
        )
        with op.batch_alter_table("project_invitations", naming_convention=SQLITE_NAMING_CONVENTION) as batch_op:
            batch_op.alter_column(
                "expires_at",
                existing_type=sa.DateTime(timezone=True),
                nullable=False,
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_column("project_invitations", "expires_at")
    else:
        with op.batch_alter_table("project_invitations", naming_convention=SQLITE_NAMING_CONVENTION) as batch_op:
            batch_op.drop_column("expires_at")
