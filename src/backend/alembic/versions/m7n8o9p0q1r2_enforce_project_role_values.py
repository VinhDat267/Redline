"""enforce known project roles on members and invitations

Revision ID: m7n8o9p0q1r2
Revises: l6m7n8o9p0q1
Create Date: 2026-12-14 00:00:00.000000

Roles now carry permissions (viewer < reviewer < editor < admin < owner), so the
free-text role columns are normalized and constrained. Before this revision every
member could edit content regardless of role, so legacy values (NULL, "member" or
anything unknown) become "editor" to keep those members' existing access.
"""

from __future__ import annotations

from typing import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "m7n8o9p0q1r2"
down_revision: str | Sequence[str] | None = "l6m7n8o9p0q1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROJECT_ROLES = ("owner", "admin", "editor", "reviewer", "viewer")
LEGACY_ROLE_REPLACEMENT = "editor"
ROLE_CHECK_SQL = "role IN ('owner', 'admin', 'editor', 'reviewer', 'viewer')"
SQLITE_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
}
TABLE_CONSTRAINTS = (
    ("project_members", "ck_project_members_role"),
    ("project_invitations", "ck_project_invitations_role"),
)


def _normalize_roles(table: str) -> None:
    allowed = ", ".join(f"'{role}'" for role in PROJECT_ROLES)
    op.execute(f"UPDATE {table} SET role = lower(trim(role)) WHERE role IS NOT NULL")
    op.execute(
        f"UPDATE {table} SET role = '{LEGACY_ROLE_REPLACEMENT}' "
        f"WHERE role IS NULL OR role NOT IN ({allowed})"
    )


def upgrade() -> None:
    bind = op.get_bind()
    for table, constraint_name in TABLE_CONSTRAINTS:
        _normalize_roles(table)
        if bind.dialect.name == "postgresql":
            op.alter_column(table, "role", existing_type=sa.String(length=50), nullable=False)
            op.create_check_constraint(constraint_name, table, ROLE_CHECK_SQL)
        else:
            with op.batch_alter_table(table, naming_convention=SQLITE_NAMING_CONVENTION) as batch_op:
                batch_op.alter_column("role", existing_type=sa.String(length=50), nullable=False)
                batch_op.create_check_constraint(constraint_name, ROLE_CHECK_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    for table, constraint_name in reversed(TABLE_CONSTRAINTS):
        if bind.dialect.name == "postgresql":
            op.drop_constraint(constraint_name, table, type_="check")
            op.alter_column(table, "role", existing_type=sa.String(length=50), nullable=True)
        else:
            with op.batch_alter_table(table, naming_convention=SQLITE_NAMING_CONVENTION) as batch_op:
                batch_op.drop_constraint(constraint_name, type_="check")
                batch_op.alter_column("role", existing_type=sa.String(length=50), nullable=True)
