"""add composite filter indexes and timezone-aware timestamps

Revision ID: o9p0q1r2s3t4
Revises: n8o9p0q1r2s3
Create Date: 2026-12-15 16:15:00.000000
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "o9p0q1r2s3t4"
down_revision: str | Sequence[str] | None = "n8o9p0q1r2s3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


COMPOSITE_INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_documents_project_id_document_type", "documents", ["project_id", "document_type"]),
    ("ix_documents_project_id_updated_at", "documents", ["project_id", "updated_at"]),
    ("ix_document_versions_document_id_parse_status", "document_versions", ["document_id", "parse_status"]),
    ("ix_compare_runs_source_target", "compare_runs", ["source_version_id", "target_version_id"]),
    ("ix_compare_runs_target_status", "compare_runs", ["target_version_id", "compare_status"]),
    ("ix_change_items_compare_run_review_status", "change_items", ["compare_run_id", "review_status"]),
    ("ix_change_items_compare_run_change_type", "change_items", ["compare_run_id", "change_type"]),
    ("ix_change_items_compare_run_assignee", "change_items", ["compare_run_id", "assignee_user_id"]),
    ("ix_ai_batch_jobs_compare_run_status", "ai_batch_jobs", ["compare_run_id", "status"]),
    ("ix_ai_req_candidates_version_status", "ai_requirement_candidates", ["document_version_id", "status"]),
    ("ix_project_invitations_project_status", "project_invitations", ["project_id", "status"]),
    ("ix_project_invitations_email_status", "project_invitations", ["email", "status"]),
    ("ix_user_notifications_user_read_created", "user_notifications", ["user_id", "is_read", "created_at"]),
    ("ix_user_notifications_project_id", "user_notifications", ["project_id"]),
    ("ix_activity_logs_project_created", "activity_logs", ["project_id", "created_at"]),
    ("ix_requirements_document_status", "requirements", ["document_id", "status"]),
    ("ix_test_cases_project_status", "test_cases", ["project_id", "status"]),
)


NAIVE_DATETIME_COLUMNS: tuple[tuple[str, str, bool], ...] = (
    ("activity_logs", "created_at", False),
    ("activity_logs", "updated_at", False),
    ("ai_batch_job_items", "started_at", True),
    ("ai_batch_job_items", "completed_at", True),
    ("ai_batch_job_items", "last_heartbeat_at", True),
    ("ai_batch_job_items", "created_at", False),
    ("ai_batch_job_items", "updated_at", False),
    ("ai_batch_jobs", "started_at", True),
    ("ai_batch_jobs", "completed_at", True),
    ("ai_batch_jobs", "last_heartbeat_at", True),
    ("ai_batch_jobs", "created_at", False),
    ("ai_batch_jobs", "updated_at", False),
    ("ai_requirement_candidates", "generated_at", False),
    ("ai_requirement_candidates", "decided_at", True),
    ("ai_review_drafts", "generated_at", True),
    ("ai_review_drafts", "updated_at", False),
    ("change_item_requirement_links", "created_at", False),
    ("change_items", "created_at", False),
    ("change_items", "updated_at", False),
    ("chat_attempts", "cancel_requested_at", True),
    ("chat_attempts", "created_at", False),
    ("chat_attempts", "updated_at", False),
    ("chat_messages", "created_at", False),
    ("chat_messages", "updated_at", False),
    ("chat_sessions", "created_at", False),
    ("chat_sessions", "updated_at", False),
    ("compare_runs", "started_at", False),
    ("compare_runs", "completed_at", True),
    ("document_blocks", "embedding_generated_at", True),
    ("document_parse_runs", "started_at", False),
    ("document_parse_runs", "completed_at", True),
    ("document_versions", "uploaded_at", False),
    ("documents", "created_at", False),
    ("documents", "updated_at", False),
    ("project_invitations", "accepted_at", True),
    ("project_invitations", "created_at", False),
    ("project_invitations", "updated_at", False),
    ("project_members", "joined_at", False),
    ("projects", "created_at", False),
    ("projects", "updated_at", False),
    ("requirement_test_case_mappings", "created_at", False),
    ("requirements", "created_at", False),
    ("requirements", "updated_at", False),
    ("review_comments", "created_at", False),
    ("review_comments", "updated_at", False),
    ("test_cases", "created_at", False),
    ("test_cases", "updated_at", False),
    ("user_notifications", "read_at", True),
    ("user_notifications", "created_at", False),
    ("user_notifications", "updated_at", False),
    ("users", "created_at", False),
    ("users", "updated_at", False),
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name, column_name, nullable in NAIVE_DATETIME_COLUMNS:
            op.alter_column(
                table_name,
                column_name,
                existing_type=sa.DateTime(timezone=False),
                type_=sa.DateTime(timezone=True),
                existing_nullable=nullable,
                postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
            )

    for index_name, table_name, columns in COMPOSITE_INDEXES:
        op.create_index(index_name, table_name, columns)


def downgrade() -> None:
    for index_name, table_name, _columns in reversed(COMPOSITE_INDEXES):
        op.drop_index(index_name, table_name=table_name)

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table_name, column_name, nullable in reversed(NAIVE_DATETIME_COLUMNS):
            op.alter_column(
                table_name,
                column_name,
                existing_type=sa.DateTime(timezone=True),
                type_=sa.DateTime(timezone=False),
                existing_nullable=nullable,
                postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
            )
