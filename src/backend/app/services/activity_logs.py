"""Activity log service for recording and querying project activity."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog


def member_label(display_name: str | None) -> str:
    """A member's display name for an activity description, never an email address."""
    cleaned = (display_name or "").strip()
    return cleaned if cleaned and "@" not in cleaned else "a member"


def record(
    session: Session,
    *,
    project_id: int,
    user_id: int,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    description: str,
) -> ActivityLog:
    """Create an activity log entry. Commits immediately."""
    entry = ActivityLog(
        project_id=project_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        description=description,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def list_activity_logs(
    session: Session,
    project_id: int,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Return the most recent activity logs for a project, newest first."""
    stmt = (
        select(ActivityLog)
        .where(ActivityLog.project_id == project_id)
        .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
    )
    if offset:
        stmt = stmt.offset(offset)
    stmt = stmt.limit(limit)
    rows = session.execute(stmt).scalars().all()

    return [
        {
            "id": row.id,
            "project_id": row.project_id,
            "user_id": row.user_id,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "description": row.description,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


def count_activity_logs(session: Session, project_id: int) -> int:
    return int(
        session.scalar(
            select(func.count(ActivityLog.id)).where(ActivityLog.project_id == project_id)
        )
        or 0
    )
