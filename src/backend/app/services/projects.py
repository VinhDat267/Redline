from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Document, DocumentVersion, Project, ProjectMember, User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.schemas.project_member import ProjectMemberCreate, ProjectMemberUpdate
from app.services import auth as auth_service
from app.services.auth import normalize_email
from app.services import notifications as notification_service
from app.services import project_access as project_access_service
from app.services import project_invitations as project_invitation_service
from app.services.notifications import NOTIF_PROJECT_INVITE, NOTIF_PROJECT_REMOVED
from app.services.upload_storage import delete_stored_upload


def list_projects(
    session: Session,
    user_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[Project]:
    return project_access_service.list_projects_for_user(session, user_id, limit=limit, offset=offset)


def count_projects(session: Session, user_id: int) -> int:
    return project_access_service.count_projects_for_user(session, user_id)


def get_project_or_404(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def count_project_documents(session: Session, project_id: int) -> int:
    return count_projects_documents(session, [project_id]).get(project_id, 0)


def count_projects_documents(session: Session, project_ids: list[int]) -> dict[int, int]:
    unique_project_ids = sorted(set(project_ids))
    if not unique_project_ids:
        return {}

    rows = session.execute(
        select(Document.project_id, func.count(Document.id).label("document_count"))
        .where(Document.project_id.in_(unique_project_ids))
        .group_by(Document.project_id)
    ).all()
    return {row.project_id: int(row.document_count) for row in rows}


def create_project(session: Session, payload: ProjectCreate, owner_user_id: int) -> Project:
    project = Project(name=payload.name, description=payload.description)
    session.add(project)
    session.flush()
    session.add(ProjectMember(project_id=project.id, user_id=owner_user_id, role="owner"))
    session.commit()
    session.refresh(project)
    return project


def update_project(session: Session, project: Project, payload: ProjectUpdate) -> Project:
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Project name cannot be null",
        )
    for field_name, value in updates.items():
        setattr(project, field_name, value)
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


def delete_project(session: Session, project: Project) -> None:
    stored_paths = list(
        dict.fromkeys(
            file_path
            for file_path in session.scalars(
                select(DocumentVersion.file_path)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(Document.project_id == project.id)
            )
            if file_path
        )
    )
    session.delete(project)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    for stored_path in stored_paths:
        delete_stored_upload(stored_path)


def list_project_members(
    session: Session,
    project_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[ProjectMember]:
    stmt = (
        select(ProjectMember)
        .where(ProjectMember.project_id == project_id)
        .options(joinedload(ProjectMember.user))
        .order_by(ProjectMember.id)
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_project_members(session: Session, project_id: int) -> int:
    return int(
        session.scalar(
            select(func.count(ProjectMember.id)).where(ProjectMember.project_id == project_id)
        )
        or 0
    )


def get_project_member_or_404(session: Session, project_id: int, member_id: int) -> ProjectMember:
    member = session.get(ProjectMember, member_id)
    if member is None or member.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project member not found")
    return member


def create_project_member(
    session: Session,
    project_id: int,
    payload: ProjectMemberCreate,
    invited_by_user_id: int | None,
) -> dict[str, object]:
    project = get_project_or_404(session, project_id)

    # Email Invitation Flow (Always creates a pending invitation requiring Accept/Decline)
    if payload.user_email is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email is required to invite a user")

    # Prevent privilege escalation: "owner" role can't be assigned via invite
    if payload.role and project_access_service.normalize_project_role(payload.role) == "owner":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot assign owner role via invitation")

    normalized_email = normalize_email(payload.user_email)

    # Check if they are already a member
    user = session.scalar(select(User).where(User.email == normalized_email))
    if user is not None:
        existing_member = session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user.id,
            )
        )
        if existing_member is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Member already exists")

    # Always create a pending ProjectInvitation
    invitation, raw_invite_token = project_invitation_service.create_or_reactivate_project_invitation(
        session,
        project_id,
        normalized_email,
        payload.role,
        invited_by_user_id,
    )

    # Send in-app notification only when the user can receive email-bound invitations
    if user is not None and auth_service.can_use_email_bound_invitations(user):
        inviter = session.get(User, invited_by_user_id) if invited_by_user_id else None
        notification_service.create_notification(
            session,
            user_id=user.id,
            notification_type=NOTIF_PROJECT_INVITE,
            title=f"You've been invited to \"{project.name}\"",
            body=f"{inviter.display_name if inviter else 'Someone'} invited you to join this project.",
            project_id=project_id,
            project_name=project.name,
            actor_display_name=inviter.display_name if inviter else None,
        )

    # Always commit — whether or not the user exists yet
    session.commit()
    session.refresh(invitation)
    return {
        "result_type": "invitation_created",
        "member": None,
        "invitation": invitation,
        "invite_token": raw_invite_token,
        "message": "Invitation sent successfully.",
    }


def update_project_member(
    session: Session,
    member: ProjectMember,
    payload: ProjectMemberUpdate,
    actor_role: str | None = None,
) -> ProjectMember:
    updates = payload.model_dump(exclude_unset=True)
    current_role = project_access_service.normalize_project_role(member.role)
    next_role = (
        project_access_service.normalize_project_role(updates["role"])
        if "role" in updates
        else current_role
    )
    if (
        (current_role == "owner" or next_role == "owner")
        and project_access_service.normalize_project_role(actor_role) != "owner"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only project owners can grant or modify owner access",
        )
    if "role" in updates and current_role == "owner" and next_role != "owner":
        _ensure_project_keeps_owner(session, member)
    for field_name, value in updates.items():
        setattr(member, field_name, value)
    session.add(member)
    session.commit()
    session.refresh(member)
    return member


def delete_project_member(
    session: Session,
    member: ProjectMember,
    actor_display_name: str | None = None,
    actor_role: str | None = None,
) -> None:
    if project_access_service.normalize_project_role(member.role) == "owner":
        if project_access_service.normalize_project_role(actor_role) != "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only project owners can remove a project owner",
            )
        _ensure_project_keeps_owner(session, member)

    # Fetch project name before delete
    project = session.get(Project, member.project_id)
    project_name = project.name if project else "a project"
    removed_user_id = member.user_id

    session.delete(member)
    session.flush()

    # Notify removed user
    notification_service.create_notification(
        session,
        user_id=removed_user_id,
        notification_type=NOTIF_PROJECT_REMOVED,
        title=f"You've been removed from \"{project_name}\"",
        body=f"{actor_display_name or 'A project admin'} removed you from this project.",
        project_id=member.project_id if project else None,
        project_name=project_name,
        actor_display_name=actor_display_name,
    )
    session.commit()


def _ensure_project_keeps_owner(session: Session, member: ProjectMember) -> None:
    session.scalar(select(Project).where(Project.id == member.project_id).with_for_update())
    owner_count = session.scalar(
        select(func.count(ProjectMember.id)).where(
            ProjectMember.project_id == member.project_id,
            func.lower(func.trim(ProjectMember.role)) == "owner",
        )
    )
    if (owner_count or 0) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Project must keep at least one owner",
        )
