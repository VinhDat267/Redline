"""align feed and candidate composite indexes with query ORDER BY clauses

Revision ID: q1r2s3t4u5v6
Revises: p0q1r2s3t4u5
Create Date: 2026-12-16 00:35:00.000000
"""

from __future__ import annotations

from typing import Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "q1r2s3t4u5v6"
down_revision: str | Sequence[str] | None = "p0q1r2s3t4u5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


ALIGNED_INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_user_notifications_user_id_id", "user_notifications", ["user_id", "id"]),
    ("ix_user_notifications_user_read_id", "user_notifications", ["user_id", "is_read", "id"]),
    ("ix_ai_req_candidates_version_parse_id", "ai_requirement_candidates", ["document_version_id", "parse_run_id", "id"]),
    ("ix_activity_logs_project_created_id", "activity_logs", ["project_id", "created_at", "id"]),
)


def upgrade() -> None:
    for index_name, table_name, columns in ALIGNED_INDEXES:
        op.create_index(index_name, table_name, columns)


def downgrade() -> None:
    for index_name, table_name, _columns in reversed(ALIGNED_INDEXES):
        op.drop_index(index_name, table_name=table_name)
