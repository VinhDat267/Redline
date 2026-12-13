"""phase 2 foreign key ondelete policies

Revision ID: l6m7n8o9p0q1
Revises: k5l6m7n8o9p0
Create Date: 2026-12-13 00:00:00.000000

"""

from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple, Sequence

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "l6m7n8o9p0q1"
down_revision: str | Sequence[str] | None = "k5l6m7n8o9p0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQLITE_FK_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


class ForeignKeyPolicySpec(NamedTuple):
    table: str
    column: str
    referred_table: str
    ondelete: str
    explicit_name: str | None = None

    @property
    def pg_name(self) -> str:
        return self.explicit_name or f"{self.table}_{self.column}_fkey"

    @property
    def sqlite_name(self) -> str:
        return self.explicit_name or f"fk_{self.table}_{self.column}_{self.referred_table}"


_FK_SPECS: tuple[ForeignKeyPolicySpec, ...] = (
    ForeignKeyPolicySpec("documents", "project_id", "projects", "CASCADE"),
    ForeignKeyPolicySpec("project_members", "project_id", "projects", "CASCADE"),
    ForeignKeyPolicySpec("project_members", "user_id", "users", "CASCADE"),
    ForeignKeyPolicySpec("project_invitations", "project_id", "projects", "CASCADE"),
    ForeignKeyPolicySpec("project_invitations", "invited_by_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec("test_cases", "project_id", "projects", "CASCADE"),
    ForeignKeyPolicySpec("document_versions", "document_id", "documents", "CASCADE"),
    ForeignKeyPolicySpec("document_versions", "uploaded_by_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec(
        "document_versions",
        "active_parse_run_id",
        "document_parse_runs",
        "SET NULL",
        explicit_name="fk_document_versions_active_parse_run_id",
    ),
    ForeignKeyPolicySpec("requirements", "document_id", "documents", "CASCADE"),
    ForeignKeyPolicySpec("document_parse_runs", "document_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("document_surfaces", "parse_run_id", "document_parse_runs", "CASCADE"),
    ForeignKeyPolicySpec("document_blocks", "document_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec(
        "document_blocks",
        "parse_run_id",
        "document_parse_runs",
        "CASCADE",
        explicit_name="fk_document_blocks_parse_run_id",
    ),
    ForeignKeyPolicySpec(
        "document_blocks",
        "surface_id",
        "document_surfaces",
        "CASCADE",
        explicit_name="fk_document_blocks_surface_id",
    ),
    ForeignKeyPolicySpec("document_tables", "document_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("document_tables", "parse_run_id", "document_parse_runs", "CASCADE"),
    ForeignKeyPolicySpec("document_tables", "surface_id", "document_surfaces", "CASCADE"),
    ForeignKeyPolicySpec("document_table_columns", "table_id", "document_tables", "CASCADE"),
    ForeignKeyPolicySpec("document_table_rows", "table_id", "document_tables", "CASCADE"),
    ForeignKeyPolicySpec("document_table_rows", "document_block_id", "document_blocks", "CASCADE"),
    ForeignKeyPolicySpec("document_table_cells", "row_id", "document_table_rows", "CASCADE"),
    ForeignKeyPolicySpec("document_table_cells", "column_id", "document_table_columns", "SET NULL"),
    ForeignKeyPolicySpec("compare_runs", "source_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("compare_runs", "target_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec(
        "compare_runs",
        "source_parse_run_id",
        "document_parse_runs",
        "CASCADE",
        explicit_name="fk_compare_runs_source_parse_run_id",
    ),
    ForeignKeyPolicySpec(
        "compare_runs",
        "target_parse_run_id",
        "document_parse_runs",
        "CASCADE",
        explicit_name="fk_compare_runs_target_parse_run_id",
    ),
    ForeignKeyPolicySpec("compare_runs", "triggered_by_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec("requirement_test_case_mappings", "requirement_id", "requirements", "CASCADE"),
    ForeignKeyPolicySpec("requirement_test_case_mappings", "test_case_id", "test_cases", "CASCADE"),
    ForeignKeyPolicySpec("change_items", "compare_run_id", "compare_runs", "CASCADE"),
    ForeignKeyPolicySpec("change_items", "source_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("change_items", "target_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("change_items", "source_block_id", "document_blocks", "SET NULL"),
    ForeignKeyPolicySpec("change_items", "target_block_id", "document_blocks", "SET NULL"),
    ForeignKeyPolicySpec("change_items", "assignee_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec("ai_review_drafts", "change_item_id", "change_items", "CASCADE"),
    ForeignKeyPolicySpec("ai_review_drafts", "suggested_assignee_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec("change_item_requirement_links", "change_item_id", "change_items", "CASCADE"),
    ForeignKeyPolicySpec("change_item_requirement_links", "requirement_id", "requirements", "CASCADE"),
    ForeignKeyPolicySpec("review_comments", "change_item_id", "change_items", "CASCADE"),
    ForeignKeyPolicySpec("ai_batch_jobs", "compare_run_id", "compare_runs", "CASCADE"),
    ForeignKeyPolicySpec("ai_batch_jobs", "requested_by_user_id", "users", "SET NULL"),
    ForeignKeyPolicySpec("ai_batch_job_items", "job_id", "ai_batch_jobs", "CASCADE"),
    ForeignKeyPolicySpec("ai_batch_job_items", "change_item_id", "change_items", "CASCADE"),
    ForeignKeyPolicySpec("ai_requirement_candidates", "document_version_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("ai_requirement_candidates", "parse_run_id", "document_parse_runs", "CASCADE"),
    ForeignKeyPolicySpec("ai_requirement_candidates", "document_block_id", "document_blocks", "SET NULL"),
    ForeignKeyPolicySpec("ai_requirement_candidates", "accepted_requirement_id", "requirements", "SET NULL"),
    ForeignKeyPolicySpec("chat_sessions", "contract_id", "documents", "CASCADE"),
    ForeignKeyPolicySpec("chat_sessions", "draft_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec(
        "chat_sessions",
        "compare_run_id",
        "compare_runs",
        "CASCADE",
        explicit_name="fk_chat_sessions_compare_run_id_compare_runs",
    ),
    ForeignKeyPolicySpec("chat_messages", "session_id", "chat_sessions", "CASCADE"),
    ForeignKeyPolicySpec("chat_attempts", "session_id", "chat_sessions", "CASCADE"),
    ForeignKeyPolicySpec("chat_attempts", "draft_id", "document_versions", "CASCADE"),
    ForeignKeyPolicySpec("chat_attempts", "user_message_id", "chat_messages", "CASCADE"),
    ForeignKeyPolicySpec("chat_attempts", "supersedes_attempt_id", "chat_attempts", "SET NULL"),
)


def _group_specs_by_table(specs: Sequence[ForeignKeyPolicySpec]) -> list[tuple[str, list[ForeignKeyPolicySpec]]]:
    grouped: dict[str, list[ForeignKeyPolicySpec]] = defaultdict(list)
    for spec in specs:
        grouped[spec.table].append(spec)
    return list(grouped.items())


def _apply_policies(*, apply_ondelete: bool) -> None:
    bind = op.get_bind()
    specs = _FK_SPECS if apply_ondelete else tuple(reversed(_FK_SPECS))

    if bind.dialect.name == "postgresql":
        for spec in specs:
            op.execute(f'ALTER TABLE "{spec.table}" DROP CONSTRAINT IF EXISTS "{spec.pg_name}"')
            op.create_foreign_key(
                spec.pg_name,
                spec.table,
                spec.referred_table,
                [spec.column],
                ["id"],
                ondelete=spec.ondelete if apply_ondelete else None,
            )
        return

    for table, table_specs in _group_specs_by_table(specs):
        with op.batch_alter_table(
            table,
            recreate="always",
            naming_convention=SQLITE_FK_NAMING_CONVENTION,
        ) as batch_op:
            for spec in table_specs:
                batch_op.drop_constraint(spec.sqlite_name, type_="foreignkey")
                batch_op.create_foreign_key(
                    spec.sqlite_name,
                    spec.referred_table,
                    [spec.column],
                    ["id"],
                    ondelete=spec.ondelete if apply_ondelete else None,
                )


def upgrade() -> None:
    """Apply explicit ON DELETE CASCADE / SET NULL foreign key policies."""
    _apply_policies(apply_ondelete=True)


def downgrade() -> None:
    """Revert foreign key policies to default NO ACTION."""
    _apply_policies(apply_ondelete=False)
