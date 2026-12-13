"""add phase 1 security columns and migrate pgvector to halfvec(3072) with hnsw

Revision ID: k5l6m7n8o9p0
Revises: j4k5l6m7n8o9
Create Date: 2026-12-11 00:00:00.000000

"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "k5l6m7n8o9p0"
down_revision: str | Sequence[str] | None = "j4k5l6m7n8o9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()

    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    if bind.dialect.name == "postgresql":
        op.execute("UPDATE users SET email_verified = true WHERE google_sub IS NOT NULL")
    else:
        op.execute("UPDATE users SET email_verified = 1 WHERE google_sub IS NOT NULL")

    with op.batch_alter_table("project_invitations") as batch_op:
        batch_op.add_column(
            sa.Column("invite_token_hash", sa.String(length=64), nullable=True)
        )
    op.create_index(
        "ix_project_invitations_invite_token_hash",
        "project_invitations",
        ["invite_token_hash"],
        unique=False,
    )

    with op.batch_alter_table("auth_rate_limit_buckets") as batch_op:
        batch_op.add_column(
            sa.Column("expires_at_epoch", sa.Integer(), nullable=False, server_default="0")
        )
    op.create_index(
        "ix_auth_rate_limit_buckets_expires_at_epoch",
        "auth_rate_limit_buckets",
        ["expires_at_epoch"],
        unique=False,
    )
    op.execute(
        "UPDATE auth_rate_limit_buckets SET expires_at_epoch = window_start_epoch + 300"
    )

    if bind.dialect.name == "postgresql":
        op.execute(
            "ALTER TABLE document_blocks "
            "ALTER COLUMN embedding_vector TYPE halfvec(3072) "
            "USING embedding_vector::halfvec(3072)"
        )
        op.execute("UPDATE document_blocks SET embedding_vector_json = NULL")
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_document_blocks_embedding_vector_hnsw "
            "ON document_blocks USING hnsw (embedding_vector halfvec_cosine_ops)"
        )


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_document_blocks_embedding_vector_hnsw")
        op.execute(
            "ALTER TABLE document_blocks "
            "ALTER COLUMN embedding_vector TYPE vector(3072) "
            "USING embedding_vector::vector(3072)"
        )

    op.drop_index(
        "ix_auth_rate_limit_buckets_expires_at_epoch",
        table_name="auth_rate_limit_buckets",
    )
    with op.batch_alter_table("auth_rate_limit_buckets") as batch_op:
        batch_op.drop_column("expires_at_epoch")

    op.drop_index(
        "ix_project_invitations_invite_token_hash",
        table_name="project_invitations",
    )
    with op.batch_alter_table("project_invitations") as batch_op:
        batch_op.drop_column("invite_token_hash")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("email_verified")
