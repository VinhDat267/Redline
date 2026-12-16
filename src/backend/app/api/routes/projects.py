from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.core.config import settings
from app.models import Project, User
from app.schemas.auth import ProjectInvitationAcceptRequest
from app.schemas.pagination import MAX_PAGE_LIMIT, build_pagination_meta
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.schemas.project_invitation import (
    ProjectInvitationLinkRead,
    ProjectInvitationLinkRotateRequest,
    ProjectInvitationRead,
)
from app.schemas.project_member import (
    ProjectMemberCreate,
    ProjectMemberCreateResultRead,
    ProjectMemberRead,
    ProjectMemberUpdate,
)
from app.services import activity_logs as activity_log_service
from app.services import analytics as analytics_service
from app.services import auth as auth_service
from app.services import auth_rate_limit
from app.services import email as email_service
from app.services import project_access as project_access_service
from app.services import project_invitations as project_invitation_service
from app.services import projects as project_service
from app.services.project_events import get_event_broker, ProjectEvent, EVENT_MEMBER_ADDED, EVENT_MEMBER_REMOVED, EVENT_INVITATION_CREATED, EVENT_INVITATION_DECLINED, EVENT_PROJECT_UPDATED, EVENT_PROJECT_DELETED


router = APIRouter(tags=["projects"], dependencies=[Depends(get_current_user)])


def _project_read_data(project: Project, document_count: int = 0, current_user_role: str | None = None) -> dict:
    data = ProjectRead.model_validate(project).model_dump(mode="json")
    data["document_count"] = document_count
    data["current_user_role"] = current_user_role
    return data


def _current_user_role(database: Session, project_id: int, user_id: int) -> str | None:
    return project_access_service.get_project_roles_for_user(database, user_id, [project_id]).get(project_id)


@router.get("/projects")
def list_projects(
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    total = project_service.count_projects(database, current_user.id)
    projects = project_service.list_projects(database, current_user.id, limit=limit, offset=offset)
    project_ids = [p.id for p in projects]
    doc_counts = project_service.count_projects_documents(database, project_ids)
    roles = project_access_service.get_project_roles_for_user(database, current_user.id, project_ids)
    return {
        "data": [
            _project_read_data(project, doc_counts.get(project.id, 0), roles.get(project.id))
            for project in projects
        ],
        "meta": build_pagination_meta(total=total, count=len(projects), limit=limit, offset=offset),
    }


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_service.create_project(database, payload, current_user.id)
    return {"data": _project_read_data(project, current_user_role="owner")}


@router.get("/projects/{project_id}")
def get_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    document_count = project_service.count_project_documents(database, project.id)
    return {
        "data": _project_read_data(
            project,
            document_count,
            _current_user_role(database, project.id, current_user.id),
        )
    }


@router.patch("/projects/{project_id}")
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    project = project_service.update_project(database, project, payload)
    document_count = project_service.count_project_documents(database, project.id)
    # Publish AFTER successful commit to avoid broadcasting stale events on DB failure
    get_event_broker().publish(ProjectEvent(
        event_type=EVENT_PROJECT_UPDATED,
        project_id=project_id,
        data={"name": project.name},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    return {
        "data": _project_read_data(
            project,
            document_count,
            _current_user_role(database, project.id, current_user.id),
        )
    }


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_owner_or_403(database, project_id, current_user.id)
    project_name = project.name  # capture before delete detaches
    project_service.delete_project(database, project)
    # Publish AFTER successful commit to avoid broadcasting stale events on DB failure
    broker = get_event_broker()
    broker.publish(ProjectEvent(
        event_type=EVENT_PROJECT_DELETED,
        project_id=project_id,
        data={"name": project_name},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    broker.disconnect_project(project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project_id}/members")
def list_project_members(
    project_id: int,
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    total = project_service.count_project_members(database, project_id)
    members = project_service.list_project_members(database, project_id, limit=limit, offset=offset)
    return {
        "data": [ProjectMemberRead.model_validate(member).model_dump(mode="json") for member in members],
        "meta": build_pagination_meta(total=total, count=len(members), limit=limit, offset=offset),
    }


@router.post("/projects/{project_id}/members", status_code=status.HTTP_201_CREATED)
def create_project_member(
    project_id: int,
    payload: ProjectMemberCreate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    project_name = project.name
    actor_user_id = current_user.id
    actor_display_name = current_user.display_name
    can_send_invite_email = auth_service.can_use_email_bound_invitations(current_user)
    result = project_service.create_project_member(database, project_id, payload, actor_user_id)
    response_model = ProjectMemberCreateResultRead.model_validate({**result, "email_sent": False})
    if result.get("result_type") == "member_added":
        member = result.get("member")
        member_name = activity_log_service.member_label(getattr(member, "user_display_name", None))
        member_role = project_access_service.normalize_project_role(
            getattr(member, "role", None) or payload.role
        )
        activity_log_service.record(
            database,
            project_id=project_id,
            user_id=actor_user_id,
            action="added",
            entity_type="member",
            entity_id=getattr(member, "id", None),
            description=f"Added {member_name} as {member_role}",
        )
        email_sent = False
    else:
        invitation = result.get("invitation")
        invitation_id = getattr(invitation, "id", None)
        invitation_email = getattr(invitation, "email", None)
        invitation_role = project_access_service.normalize_project_role(
            getattr(invitation, "role", None) or payload.role
        )
        invite_token = result.get("invite_token")
        activity_log_service.record(
            database,
            project_id=project_id,
            user_id=actor_user_id,
            action="created",
            entity_type="invitation",
            entity_id=invitation_id,
            description=f"Invited a new member as {invitation_role}",
        )
        email_sent = False
        if invitation_id is not None and invitation_email and invite_token and can_send_invite_email:
            retry_after = auth_rate_limit.check_invitation_email_rate_limit(
                database,
                actor_user_id=actor_user_id,
                project_id=project_id,
                recipient_email=invitation_email,
            )
            if retry_after is None:
                database.rollback()
                delivery = email_service.send_project_invitation_email(
                    to_email=invitation_email,
                    project_name=project_name,
                    inviter_name=actor_display_name,
                    role=invitation_role,
                    invitation_id=invitation_id,
                    invite_token=str(invite_token),
                )
                email_sent = delivery.delivered
    response_data = response_model.model_copy(update={"email_sent": email_sent}).model_dump(mode="json")
    event_type = EVENT_MEMBER_ADDED if result.get("result_type") == "member_added" else EVENT_INVITATION_CREATED
    get_event_broker().publish(ProjectEvent(
        event_type=event_type,
        project_id=project_id,
        data={"email": payload.user_email, "role": payload.role},
        actor_user_id=actor_user_id,
        actor_display_name=actor_display_name,
    ))
    return {"data": response_data}


@router.patch("/projects/{project_id}/members/{member_id}")
def update_project_member(
    project_id: int,
    member_id: int,
    payload: ProjectMemberUpdate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    actor_membership = project_access_service.get_project_membership_or_404(database, project_id, current_user.id)
    member = project_service.get_project_member_or_404(database, project_id, member_id)
    previous_role = project_access_service.normalize_project_role(member.role)
    member = project_service.update_project_member(
        database,
        member,
        payload,
        actor_role=actor_membership.role,
    )
    new_role = project_access_service.normalize_project_role(member.role)
    member_name = activity_log_service.member_label(member.user_display_name)
    response_data = ProjectMemberRead.model_validate(member).model_dump(mode="json")
    if new_role != previous_role:
        activity_log_service.record(
            database,
            project_id=project_id,
            user_id=current_user.id,
            action="role_changed",
            entity_type="member",
            entity_id=member_id,
            description=f"Changed {member_name} role from {previous_role} to {new_role}",
        )
    get_event_broker().publish(ProjectEvent(
        event_type=EVENT_MEMBER_ADDED,
        project_id=project_id,
        data={"member_id": member_id, "role": response_data["role"], "updated": True},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    return {"data": response_data}


@router.delete("/projects/{project_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project_member(
    project_id: int,
    member_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    actor_membership = project_access_service.get_project_membership_or_404(database, project_id, current_user.id)
    member = project_service.get_project_member_or_404(database, project_id, member_id)
    member_user_id = member.user_id
    member_email = getattr(member, "user_email", None)  # capture before delete detaches
    member_name = activity_log_service.member_label(member.user_display_name)
    member_role = project_access_service.normalize_project_role(member.role)
    project_service.delete_project_member(
        database,
        member,
        actor_display_name=current_user.display_name,
        actor_role=actor_membership.role,
    )
    activity_log_service.record(
        database,
        project_id=project_id,
        user_id=current_user.id,
        action="removed",
        entity_type="member",
        entity_id=member_id,
        description=f"Removed {member_name} ({member_role}) from the project",
    )
    broker = get_event_broker()
    broker.publish(ProjectEvent(
        event_type=EVENT_MEMBER_REMOVED,
        project_id=project_id,
        data={"member_id": member_id, "user_id": member_user_id, "email": member_email},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    broker.disconnect_user(member_user_id, project_id=project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project_id}/invitations")
def list_project_invitations(
    project_id: int,
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    total = project_invitation_service.count_project_invitations(database, project_id)
    invitations = project_invitation_service.list_project_invitations(
        database, project_id, limit=limit, offset=offset
    )
    return {
        "data": [
            ProjectInvitationRead.model_validate(invitation).model_dump(mode="json")
            for invitation in invitations
        ],
        "meta": build_pagination_meta(total=total, count=len(invitations), limit=limit, offset=offset),
    }


@router.post("/projects/{project_id}/invitations/{invitation_id}/link")
def regenerate_project_invitation_link(
    project_id: int,
    invitation_id: int,
    payload: ProjectInvitationLinkRotateRequest | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    """Issue a new shareable invite-link token; previously shared links stop working."""
    send_email = bool(payload.send_email) if payload is not None else False
    project = project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    project_name = project.name
    actor_user_id = current_user.id
    actor_display_name = current_user.display_name
    provider_enabled = (settings.email_provider or "disabled").strip().lower() != "disabled"
    can_send_invite_email = provider_enabled and auth_service.can_use_email_bound_invitations(current_user)
    invitation = project_invitation_service.get_project_invitation_or_404(
        database,
        project_id,
        invitation_id,
    )
    invitation_role = project_access_service.normalize_project_role(invitation.role)
    invitation_email = invitation.email
    invitation_id_val = invitation.id
    if send_email and not can_send_invite_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invitation emails are not available for this account.",
        )
    if send_email:
        auth_rate_limit.enforce_invitation_email_rate_limit(
            database,
            actor_user_id=actor_user_id,
            project_id=project_id,
            recipient_email=invitation_email,
        )
    raw_token = project_invitation_service.rotate_project_invitation_token(database, invitation)
    serialized_invitation = ProjectInvitationRead.model_validate(invitation)
    activity_log_service.record(
        database,
        project_id=project_id,
        user_id=actor_user_id,
        action="link_rotated",
        entity_type="invitation",
        entity_id=invitation_id,
        description=f"Rotated invitation link for a {invitation_role} invitation",
    )
    email_sent = False
    if send_email and can_send_invite_email:
        database.rollback()
        delivery = email_service.send_project_invitation_email(
            to_email=invitation_email,
            project_name=project_name,
            inviter_name=actor_display_name,
            role=invitation_role,
            invitation_id=invitation_id_val,
            invite_token=raw_token,
        )
        email_sent = delivery.delivered
    response_data = ProjectInvitationLinkRead(
        invitation=serialized_invitation,
        invite_token=raw_token,
        email_sent=email_sent,
    ).model_dump(mode="json")
    return {"data": response_data}


@router.delete("/projects/{project_id}/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project_invitation(
    project_id: int,
    invitation_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_admin_or_403(database, project_id, current_user.id)
    invitation = project_invitation_service.get_project_invitation_or_404(
        database,
        project_id,
        invitation_id,
    )
    invitation_email = invitation.email  # capture before mutation
    invitation_role = project_access_service.normalize_project_role(invitation.role)
    project_invitation_service.revoke_project_invitation(database, invitation)
    activity_log_service.record(
        database,
        project_id=project_id,
        user_id=current_user.id,
        action="revoked",
        entity_type="invitation",
        entity_id=invitation_id,
        description=f"Revoked pending {invitation_role} invitation",
    )
    get_event_broker().publish(ProjectEvent(
        event_type=EVENT_INVITATION_DECLINED,
        project_id=project_id,
        data={"invitation_id": invitation_id, "email": invitation_email, "action": "revoked"},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/projects/{project_id}/invitations/{invitation_id}/decline", status_code=status.HTTP_204_NO_CONTENT)
def decline_project_invitation(
    project_id: int,
    invitation_id: int,
    payload: ProjectInvitationAcceptRequest | None = None,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    """Allow the invited user themselves to decline an invitation."""
    decline_payload = auth_service.decline_pending_project_invitation(
        database,
        invitation_id,
        current_user,
        project_id=project_id,
        invite_token=payload.invite_token if payload is not None else None,
    )
    actor_name = activity_log_service.member_label(current_user.display_name)
    declined_role = project_access_service.normalize_project_role(decline_payload.get("role"))
    activity_log_service.record(
        database,
        project_id=project_id,
        user_id=current_user.id,
        action="declined",
        entity_type="invitation",
        entity_id=invitation_id,
        description=f"{actor_name} declined the {declined_role} invitation",
    )
    get_event_broker().publish(ProjectEvent(
        event_type=EVENT_INVITATION_DECLINED,
        project_id=project_id,
        data={"invitation_id": invitation_id, "email": decline_payload["email"]},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    ))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/projects/{project_id}/analytics")
def get_project_analytics(
    project_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    result = analytics_service.get_project_analytics(database, project_id)
    return {"data": result}
