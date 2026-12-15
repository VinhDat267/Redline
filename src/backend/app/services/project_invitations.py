from datetime import datetime, timedelta
import hashlib
import secrets

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models import ProjectInvitation, ProjectMember
from app.models.mixins import utcnow


def build_invitation_expires_at(now: datetime | None = None) -> datetime:
    return (now or utcnow()) + timedelta(days=settings.invitation_ttl_days)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def list_project_invitations(
    session: Session,
    project_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[ProjectInvitation]:
    stmt = (
        select(ProjectInvitation)
        .where(
            ProjectInvitation.project_id == project_id,
            ProjectInvitation.status == "pending",
        )
        .options(
            joinedload(ProjectInvitation.project),
            joinedload(ProjectInvitation.invited_by),
        )
        .order_by(ProjectInvitation.id)
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_project_invitations(session: Session, project_id: int) -> int:
    return int(
        session.scalar(
            select(func.count(ProjectInvitation.id)).where(
                ProjectInvitation.project_id == project_id,
                ProjectInvitation.status == "pending",
            )
        )
        or 0
    )


def get_project_invitation_or_404(
    session: Session,
    project_id: int,
    invitation_id: int,
) -> ProjectInvitation:
    invitation = session.get(ProjectInvitation, invitation_id)
    if invitation is None or invitation.project_id != project_id or invitation.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project invitation not found")
    return invitation


def get_project_invitation_by_email(
    session: Session,
    project_id: int,
    email: str,
) -> ProjectInvitation | None:
    return session.scalar(
        select(ProjectInvitation).where(
            ProjectInvitation.project_id == project_id,
            ProjectInvitation.email == normalize_email(email),
        )
    )


def create_or_reactivate_project_invitation(
    session: Session,
    project_id: int,
    email: str,
    role: str | None,
    invited_by_user_id: int | None,
) -> tuple[ProjectInvitation, str]:
    normalized_email = normalize_email(email)
    existing_invitation = get_project_invitation_by_email(session, project_id, normalized_email)

    if (
        existing_invitation is not None
        and existing_invitation.status == "pending"
        and not existing_invitation.is_expired
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Pending invitation already exists")

    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_invite_token(raw_token)
    expires_at = build_invitation_expires_at()

    if existing_invitation is None:
        invitation = ProjectInvitation(
            project_id=project_id,
            email=normalized_email,
            role=role,
            status="pending",
            invite_token_hash=token_hash,
            invited_by_user_id=invited_by_user_id,
            accepted_at=None,
            expires_at=expires_at,
        )
    else:
        invitation = existing_invitation
        invitation.role = role
        invitation.status = "pending"
        invitation.invite_token_hash = token_hash
        invitation.invited_by_user_id = invited_by_user_id
        invitation.accepted_at = None
        invitation.expires_at = expires_at

    session.add(invitation)
    session.flush()
    return invitation, raw_token


def rotate_project_invitation_token(session: Session, invitation: ProjectInvitation) -> str:
    """Issue a fresh invite-link token for a pending invitation.

    The raw token is returned once and only its hash is stored, so a lost link cannot be
    recovered; it can only be replaced. Rotating invalidates every previously shared link.
    Invitations created before invite tokens existed have no hash and need this to be usable
    by accounts without a verified email.
    """
    raw_token = secrets.token_urlsafe(32)
    invitation.invite_token_hash = hash_invite_token(raw_token)
    invitation.expires_at = build_invitation_expires_at()
    session.add(invitation)
    session.commit()
    session.refresh(invitation)
    return raw_token


def revoke_project_invitation(session: Session, invitation: ProjectInvitation) -> None:
    invitation.status = "revoked"
    invitation.invite_token_hash = None
    session.add(invitation)
    session.commit()


def decline_project_invitation(session: Session, invitation: ProjectInvitation) -> None:
    invitation.status = "declined"
    invitation.invite_token_hash = None
    session.add(invitation)
    session.commit()


def list_pending_invitations_for_email(session: Session, email: str) -> list[ProjectInvitation]:
    normalized_email = normalize_email(email)
    now = utcnow()
    return list(
        session.scalars(
            select(ProjectInvitation)
            .where(
                ProjectInvitation.email == normalized_email,
                ProjectInvitation.status == "pending",
                ProjectInvitation.expires_at > now,
            )
            .options(
                joinedload(ProjectInvitation.project),
                joinedload(ProjectInvitation.invited_by),
            )
            .order_by(ProjectInvitation.id)
        )
    )


def accept_project_invitation(
    session: Session,
    invitation: ProjectInvitation,
    user_id: int,
) -> ProjectMember:
    if invitation.is_expired:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation has expired")
    existing_member = session.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == invitation.project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if existing_member is not None:
        invitation.status = "accepted"
        invitation.invite_token_hash = None
        invitation.accepted_at = invitation.accepted_at or utcnow()
        session.add(invitation)
        session.commit()
        session.refresh(existing_member)
        return existing_member

    member = ProjectMember(
        project_id=invitation.project_id,
        user_id=user_id,
        role=invitation.role,
    )
    session.add(member)
    invitation.status = "accepted"
    invitation.invite_token_hash = None
    invitation.accepted_at = utcnow()
    session.add(invitation)
    session.commit()
    session.refresh(member)
    return member
