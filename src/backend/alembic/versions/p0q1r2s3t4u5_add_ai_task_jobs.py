"""add ai_task_jobs background queue table

Revision ID: p0q1r2s3t4u5
Revises: o9p0q1r2s3t4
Create Date: 2026-12-15 23:45:00.000000
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "p0q1r2s3t4u5"
down_revision: str | Sequence[str] | None = "o9p0q1r2s3t4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_task_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_type", sa.String(length=60), nullable=False),
        sa.Column("target_type", sa.String(length=60), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="queued"),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.Column("result_json", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_task_jobs_project_id", "ai_task_jobs", ["project_id"])
    op.create_index("ix_ai_task_jobs_status", "ai_task_jobs", ["status"])
    op.create_index("ix_ai_task_jobs_requested_by_user_id", "ai_task_jobs", ["requested_by_user_id"])
    op.create_index("ix_ai_task_jobs_status_created", "ai_task_jobs", ["status", "created_at"])
    op.create_index("ix_ai_task_jobs_project_status", "ai_task_jobs", ["project_id", "status"])
    op.create_index(
        "ix_ai_task_jobs_target_active",
        "ai_task_jobs",
        ["task_type", "target_type", "target_id"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued','running')"),
        postgresql_where=sa.text("status IN ('queued','running')"),
    )


def downgrade() -> None:
    op.drop_index("ix_ai_task_jobs_target_active", table_name="ai_task_jobs")
    op.drop_index("ix_ai_task_jobs_project_status", table_name="ai_task_jobs")
    op.drop_index("ix_ai_task_jobs_status_created", table_name="ai_task_jobs")
    op.drop_index("ix_ai_task_jobs_requested_by_user_id", table_name="ai_task_jobs")
    op.drop_index("ix_ai_task_jobs_status", table_name="ai_task_jobs")
    op.drop_index("ix_ai_task_jobs_project_id", table_name="ai_task_jobs")
    op.drop_table("ai_task_jobs")
